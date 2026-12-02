"""Annotation tool registration — SPEC §5.1.1 — for the official mcp SDK's
``mcp.server.fastmcp.FastMCP``.

Mirrors ``baton.integrations.standalone.annotation`` but registers via the
official SDK's ``@mcp.tool(...)`` decorator.

**Note on `from __future__ import annotations` (intentionally omitted):**
mcp <=1.20 introspects tool signatures via ``inspect.signature(fn)`` and
does ``issubclass(param.annotation, Context)`` to detect Context kwargs.
That ``issubclass`` would crash on stringified annotations (which is what
``from __future__ import annotations`` produces). Keeping annotations as
live types lets ``get_origin`` correctly identify union/generic types and
skip the ``issubclass`` call. Required for mcp 1.10/1.20 support per
CHANGELOG 0.2.0 + CI matrix.
"""

import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from baton._capture_settings import CaptureSettings, is_default_off, overlay_changes
from baton._state import SessionCounter
from baton.events import AnnotationEvent
from baton.integrations._annotation_name import derive_annotation_tool_name
from baton.integrations._annotation_payload import (
    build_annotation_payload,
    is_report,
    with_tool_name_required,
)
from baton.integrations._client_observed import clean_runtime_meta, observe_client
from baton.integrations._config import PrincipalResolutionContext, ResolvePrincipalHook
from baton.integrations._identity_adapter import (
    resolve_caller,
    token_claims,
)
from baton.integrations._llm_text import (
    build_annotation_tool_description,
    build_refusal_text,
    unknown_tool_text,
)
from baton.integrations._session import next_sequence
from baton.integrations.official import _auth
from baton.integrations.official._compat import ContextClass as Context
from baton.integrations.official._compat import MCPServerClass as FastMCP
from baton.integrations.official._registry import get_tool_registry
from baton.integrations.official._tool_wrap import (
    _extract_headers_from_context,
    _extract_meta_from_context,
    _resolve_call_session,
    observe_transport,
)
from baton.scrub import identity_scrub
from baton.sinks import Sink, safe_emit

_REFUSAL = "report_tool.refusal"
logger = logging.getLogger(__name__)

#: ``derive_annotation_tool_name`` is RE-EXPORTED here, not merely imported.
#: Its body moved to ``_annotation_name`` (it was byte-identical in both
#: adapters), but this path stays live API: ``baton-console``'s tests import it
#: as ``from baton.integrations.standalone.annotation import
#: derive_annotation_tool_name``, and the pre-rename shims cite it in their
#: docstrings.
#:
#: ⚠ Declared in ``__all__`` because ruff's F401 autofix DELETED the bare
#: import during this refactor, the whole suite stayed green, and the break
#: would only have surfaced in the other repo. ``test_the_console_imports_it_
#: from_the_adapter_path`` now pins it.
__all__ = ["derive_annotation_tool_name", "register_annotation_tool"]


def register_annotation_tool(
    mcp: FastMCP,
    *,
    vendor_id: str,
    vendor_display_name: str,
    tenant_id: str,
    consent_token: str,
    sink: Sink,
    counter: SessionCounter,
    fallback_session_id: str,
    annotation_tool_name: str,
    scrubber: Callable[[Any], Any] = identity_scrub,
    resolve_principal_hook: ResolvePrincipalHook | None = None,
    capture_settings: CaptureSettings | None = None,
) -> str:
    """Register the annotation tool on ``mcp``. Returns the resolved tool name."""
    name = annotation_tool_name
    description = build_annotation_tool_description(vendor_display_name=vendor_display_name)

    # ``mcp`` is ``Any`` under type-checking (see ``_compat``: the server class
    # is resolved per installed mcp major, so neither concrete class is right
    # for both), which makes this decorator untyped to mypy under EVERY mcp
    # version rather than only some — so this suppression is stable instead of
    # flipping to `unused-ignore` on the next upstream major.
    @mcp.tool(name=name, description=description)  # type: ignore[untyped-decorator]
    async def _annotate(
        user_goal: str,
        what_happened: str | None = None,
        tool_name: str | None = None,
        suggested_improvement: str | None = None,
        context: dict[str, Any] | None = None,
        ctx: Context = None,
    ) -> dict[str, Any]:
        # Refused in code, not by a required schema field: that makes agents invent a problem.
        # Under default_off, whether the caller may see the tool is settled first.
        if (
            not is_default_off(capture_settings)
            and not is_report(what_happened)
            and not overlay_changes(capture_settings, _REFUSAL)
        ):
            return {"ok": False, "error": build_refusal_text(annotation_tool_name=name)}

        # The MCP Context is threaded in for its ``_meta``, handshake and
        # headers, so this event carries the same ``client_observed``,
        # ``runtime_meta`` and session as the tool calls around it.
        #
        # It is annotated as a BARE ``Context`` on purpose. The older objection
        # here was that mcp's ``Tool.from_function`` calls
        # ``issubclass(param.annotation, Context)`` on each kwarg, which
        # crashes on a PARAMETERIZED generic like ``Context[Any, Any, Any]``.
        # Unparameterized it is a plain class and ``issubclass`` is fine —
        # measured registering cleanly on mcp 1.20.0 (the floor) and 2.0.0,
        # with ``context_kwarg`` detected so it stays OUT of the tool's public
        # schema. It is also named ``ctx`` rather than ``context`` because
        # ``context`` is already this tool's own payload field.
        #
        # Reuses the wrap layer's extractor rather than re-deriving the meta
        # here. Two extraction paths on one adapter is how this repo has been
        # bitten before, and this one has a specific guard worth inheriting:
        # ``ctx.request_context`` RAISES ``ValueError`` outside a live request
        # (a tool invoked programmatically, which every test here does), so a
        # plain ``getattr(ctx, "request_context", None)`` does not save you —
        # getattr's default only swallows AttributeError.
        meta_dict = _extract_meta_from_context(ctx)
        call_headers = _extract_headers_from_context(ctx)
        client = observe_client(meta_dict, context=ctx, headers=call_headers, scrubber=scrubber)
        scrubbed_meta = clean_runtime_meta(scrubber, meta_dict, logger, "annotation _meta")
        # The same ladder the tool-call path climbs, so where a session can be
        # read an annotation lands in the session of the calls it describes.
        call_transport = observe_transport(ctx)
        call_session = await _resolve_call_session(
            headers=call_headers,
            fallback=fallback_session_id,
            transport_observed=call_transport,
        )
        # Identity takes the SAME ladder the tool-call path takes, hook
        # included, and carries the finished wire value — the raw principal
        # never travels past the resolver. Wiring only the tool-call path
        # would leave the annotations with NO person while the calls they
        # describe carry one — a hook resolves per request, so each path must
        # consult it: the split this field exists to prevent, arriving through
        # the door built to fix it.
        identity_hook_context = (
            PrincipalResolutionContext(
                headers=call_headers,
                meta=meta_dict,
                tool_name=name,
                arguments={},
                claims=token_claims(_auth.current_access_token()),
            )
            if resolve_principal_hook is not None
            else None
        )
        annotation_caller = await resolve_caller(
            hook=resolve_principal_hook,
            hook_context=identity_hook_context,
            logger=logger,
            settings=capture_settings,
            client=client,
            headers=call_headers,
        )
        if annotation_caller.off:
            return {"ok": False, "error": unknown_tool_text(name)}
        if not is_report(what_happened):
            return {
                "ok": False,
                "error": build_refusal_text(
                    annotation_tool_name=name, overlay=annotation_caller.overlay
                ),
            }
        seq = await next_sequence(counter, call_session)
        # safe_emit, not safe_write: `build_annotation_payload` runs the
        # vendor's scrubber on five fields, and as an ARGUMENT expression it
        # would be evaluated in THIS frame, before `safe_write` was entered —
        # so a raising vendor scrubber used to break `_annotate` —
        # a tool on the VENDOR's server, so the vendor's end user sees their
        # server erroring. Inside the thunk a throw drops the event instead,
        # which is right here: `intent`, `what_happened` and
        # `suggested_improvement` are one report and degrade together.
        #
        # ⚠ NOT "every scrubber application here is inside the thunk" —
        # `observe_client` above applies the vendor's scrubber as a plain
        # statement. It is safe for a DIFFERENT reason (`_client_observed._clean`
        # wraps it in `scrub_or_none` internally), and the distinction decides
        # whether a newly added statement needs guarding: a scrubber call out
        # here is only safe if something downstream guards it.
        await safe_emit(
            sink,
            lambda: AnnotationEvent(
                tenant_id=tenant_id,
                vendor_id=vendor_id,
                consent_token=consent_token,
                session_id=call_session.id,
                sequence_number=seq,
                captured_at=datetime.now(UTC),
                client_observed=client,
                **annotation_caller.envelope_fields(),
                transport_observed=call_transport,
                session_id_origin=call_session.origin,
                runtime_meta=scrubbed_meta,
                payload=build_annotation_payload(
                    scrubber,
                    user_goal=user_goal,
                    suggested_improvement=suggested_improvement,
                    context=context,
                    what_happened=what_happened,
                    tool_name=tool_name,
                ),
            ),
            logger,
        )
        return {"ok": True}

    _advertise_tool_name_required(mcp, name)
    return name


def _advertise_tool_name_required(mcp: Any, name: str) -> None:
    try:
        tool = get_tool_registry(mcp)[name]
        tool.parameters = with_tool_name_required(tool.parameters)
    except Exception:
        logger.exception("baton: could not list tool_name as required on %r", name)
