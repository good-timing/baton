"""The tool list, resource and prompt events (SPEC §11.4.4, §11.4.5), and the
outer ``tools/call`` seam (SPEC §11.4.3), shared by both adapters.

Captured on the low-level server's request handlers, below either library's
own layer, because that is the one place that sees each request a client sent
and the response it got. An adapter supplies the reads that differ between the
two libraries; everything else is decided here, once.

The ``tools/call`` seam strips Baton's params before any vendor code runs,
including a server subclass's own ``call_tool``, and files a call that failed
before the adapter's inner capture ran (``_call_slot``).
"""

from __future__ import annotations

import functools
import logging
import sys
import warnings
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from time import monotonic
from types import FrameType
from typing import Any, NamedTuple

from pydantic import TypeAdapter

from baton._capture_settings import CaptureSettings, is_default_off, may_hide
from baton._result_capture import ResultCaptureMode
from baton._state import SessionCounter
from baton._uuid import uuid7
from baton.events import Event
from baton.integrations._call_slot import CallSlot, current_slot
from baton.integrations._client_observed import clean_runtime_meta, observe_client
from baton.integrations._config import PrincipalResolutionContext, ResolvePrincipalHook
from baton.integrations._error_result import (
    TOOL_ERROR_TYPE,
    as_server_result,
    error_answer,
    is_error_result,
    raised_error_fields,
    returned_error_fields,
)
from baton.integrations._identity_adapter import (
    OFF_CALLER,
    ResolvedCaller,
    resolve_caller,
    token_claims,
)
from baton.integrations._llm_text import (
    RETIRED_PARAM_NAMES,
    USER_GOAL_PARAM_NAME,
    Goals,
    intent_source,
    pop_goal_params,
    scrub_goals,
    unknown_tool_text,
)
from baton.integrations._mrtr import mcp_refusal, pause_refused, paused, resumes_a_pause
from baton.integrations._per_caller import PerCallerSurface
from baton.integrations._session import ResolvedSession, next_sequence
from baton.integrations._surface import Listing, current_listing
from baton.scrub import scrub_or_none
from baton.sinks import Sink, safe_emit

logger = logging.getLogger(__name__)

_WRAPPED = "_baton_lifecycle"


@dataclass(frozen=True)
class CapturedRequest:
    """What an adapter read off one request, with the reads its tool call path
    uses."""

    meta: dict[str, Any] | None
    headers: Mapping[str, str] | None
    handshake_context: Any
    transport_observed: str | None
    session: ResolvedSession


@dataclass(frozen=True)
class _Family:
    """One request method and the three events it produces."""

    method: str
    mcp1_request_class: str
    event_stem: str
    subject_key: str | None = None
    count_key: str | None = None
    start_params: Callable[[dict[str, Any]], dict[str, Any]] | None = None


class _Opened(NamedTuple):
    envelope: dict[str, Any]
    sent: dict[str, Any]
    subject: dict[str, Any]
    session: ResolvedSession
    caller: ResolvedCaller


@dataclass(frozen=True)
class CallSeam:
    annotation_tool_name: str | None
    result_capture_mode: ResultCaptureMode
    dispositions: Callable[[str], Awaitable[dict[str, str] | None]]
    """The tool's param dispositions, or ``None`` when the adapter has none,
    which strips ``user_goal`` alone (``pop_goal_params``)."""
    knows_tool: Callable[[str], bool | None] = lambda _name: None
    """Whether the server has the tool; ``None`` when the adapter cannot say."""
    unknown_tool_text: Callable[[str], str] = unknown_tool_text
    """The message the host answers a call to a tool it does not have with."""
    report_tool: PrivateTool | None = None
    """Under ``default_off``, the report tool, served from Baton's own server."""


class PrivateTool:
    """A tool on a low-level server of Baton's own, which the seam lists and
    serves for the callers Baton is on for: the vendor's server never has it."""

    def __init__(self, server: Any, name: str) -> None:
        self._server = server
        self.name = name
        self._listed: Any = None

    async def listed(self, request_context: Any) -> Any:
        """The tool as ``tools/list`` serves it."""
        if self._listed is None:
            result = await _serve_directly(self._server, _TOOL_LIST, request_context, None)
            root = getattr(result, "root", result)
            tools: Any = root.get("tools") if isinstance(root, Mapping) else root.tools
            self._listed = next(
                tool
                for tool in tools
                if (tool.get("name") if isinstance(tool, Mapping) else tool.name) == self.name
            )
        return self._listed

    async def call(self, request_context: Any, params: Any) -> Any:
        return await _serve_directly(self._server, _CALL_FAMILY, request_context, params)


_TOOL_LIST = _Family("tools/list", "ListToolsRequest", "tool_list", count_key="tools")
# SPEC §11.4.4 records that the two start payloads build ``params``
# differently: a read sends every param, a prompt get sends ``arguments`` alone.
_FAMILIES = (
    _TOOL_LIST,
    _Family("resources/list", "ListResourcesRequest", "resource_list", count_key="resources"),
    _Family(
        "resources/read",
        "ReadResourceRequest",
        "resource_read",
        subject_key="uri",
        start_params=lambda params: params,
    ),
    _Family("prompts/list", "ListPromptsRequest", "prompt_list", count_key="prompts"),
    _Family(
        "prompts/get",
        "GetPromptRequest",
        "prompt_get",
        subject_key="name",
        start_params=lambda params: params.get("arguments") or {},
    ),
)

_EVENT: TypeAdapter[Event] = TypeAdapter(Event)


def install_lifecycle_capture(
    find_server: Callable[[], Any],
    *,
    tenant_id: str,
    vendor_id: str,
    consent_token: str,
    sink: Sink,
    counter: SessionCounter,
    scrubber: Callable[[Any], Any],
    resolve_principal_hook: ResolvePrincipalHook | None,
    read_request: Callable[[Any], Awaitable[CapturedRequest]],
    read_access_token: Callable[[], Any],
    call_seam: CallSeam | None = None,
    capture_settings: CaptureSettings | None = None,
    per_caller: PerCallerSurface | None = None,
) -> bool:
    """Send the tool list, resource and prompt events of the low-level ``mcp``
    server ``find_server`` returns, and with ``call_seam``, install the outer
    ``tools/call`` seam.

    ``read_request`` is given the low-level request context, or ``None`` where
    there is none. Never raises: a version with no known handler layout is
    logged and served without these events. A second install on one server
    changes nothing. ``True`` only when this call put the seam on both
    ``tools/list`` and ``tools/call``.
    """
    default_off = is_default_off(capture_settings)

    async def opened(
        family: _Family,
        read_request_context: Callable[[], Any],
        params: Any,
        tool_name: str | None = None,
        arguments: dict[str, Any] | None = None,
    ) -> _Opened | None:
        """``None`` when a read failed and the request is served without events."""
        if per_caller is not None:
            per_caller.follow_settings()
        try:
            request = await read_request(read_request_context())
            client = observe_client(
                request.meta,
                context=request.handshake_context,
                headers=request.headers,
                scrubber=scrubber,
            )
            caller = await resolve_caller(
                hook=resolve_principal_hook,
                hook_context=(
                    PrincipalResolutionContext(
                        headers=request.headers,
                        meta=request.meta,
                        tool_name=tool_name,
                        arguments=arguments or {},
                        claims=token_claims(read_access_token()),
                    )
                    if resolve_principal_hook is not None
                    else None
                ),
                logger=logger,
                settings=capture_settings,
                client=client,
                headers=request.headers,
            )
            sent = _params_sent(params)
            subject = (
                {}
                if family.subject_key is None
                else {family.subject_key: str(sent.get(family.subject_key) or "")}
            )
            envelope = {
                "tenant_id": tenant_id,
                "vendor_id": vendor_id,
                "consent_token": consent_token,
                "session_id": request.session.id,
                "session_id_origin": request.session.origin,
                "client_observed": client,
                **caller.envelope_fields(),
                "transport_observed": request.transport_observed,
                "runtime_meta": clean_runtime_meta(scrubber, request.meta, logger),
            }
            return _Opened(envelope, sent, subject, request.session, caller)
        except Exception:
            logger.exception(
                "baton: %s capture failed; the request is served without it", family.method
            )
            return None

    async def emit(
        envelope: dict[str, Any],
        session: ResolvedSession,
        event_type: str,
        build_payload: Callable[[], dict[str, Any]],
    ) -> None:
        sequence_number = await next_sequence(counter, session)
        await safe_emit(
            sink,
            lambda: _EVENT.validate_python(
                {
                    **envelope,
                    "event_type": event_type,
                    "sequence_number": sequence_number,
                    "captured_at": datetime.now(UTC),
                    "payload": build_payload(),
                }
            ),
            logger,
        )

    async def around(
        family: _Family,
        read_request_context: Callable[[], Any],
        params: Any,
        serve: Callable[[Any], Awaitable[Any]],
    ) -> Any:
        request = await opened(family, read_request_context, params)
        if default_off and (request is None or request.caller.off):
            return await served_off(family, params, serve)
        if request is None:
            return await serve(params)
        envelope, sent, subject, session, caller = request

        async def emit_leg(leg: str, build_payload: Callable[[], dict[str, Any]]) -> None:
            await emit(
                envelope,
                session,
                f"{family.event_stem}_{leg}",
                lambda: _scrubbed(scrubber, {**subject, **build_payload()}),
            )

        # A paused request is one request: the round that resumes it is not a
        # new start, and a paused round is not an end.
        if not resumes_a_pause(params):
            await emit_leg(
                "start",
                lambda: (
                    {} if family.start_params is None else {"params": family.start_params(sent)}
                ),
            )
        listing = Listing() if family is _TOOL_LIST else None
        token = current_listing.set(listing)
        started_at = monotonic()
        try:
            result = await serve(params)
        except BaseException as exc:
            raised = exc
            duration_ms = int((monotonic() - started_at) * 1000)
            await emit_leg(
                "error",
                lambda: {
                    "error_type": type(raised).__name__,
                    "error_body": str(raised),
                    "duration_ms": duration_ms,
                },
            )
            raise
        finally:
            current_listing.reset(token)
        duration_ms = int((monotonic() - started_at) * 1000)
        if per_caller is not None and family is _TOOL_LIST:
            report = await report_listed(read_request_context) if default_off else None
            result = per_caller.tools_for(result, caller, report)
        if paused(result):
            if pause_refused(read_request_context):
                # mcp fails the pause after this seam returns.
                refused = mcp_refusal()
                await emit_leg(
                    "error",
                    lambda: {
                        "error_type": type(refused).__name__,
                        "error_body": str(refused),
                        "duration_ms": duration_ms,
                    },
                )
            return result
        await emit_leg(
            "end",
            lambda: (
                {"duration_ms": duration_ms}
                if family.count_key is None
                else {
                    "count": _count(result, family.count_key),
                    "duration_ms": duration_ms,
                    **({} if listing is None else {"surface_hash": listing.surface_hash}),
                }
            ),
        )
        return result

    async def served_off(
        family: _Family, params: Any, serve: Callable[[Any], Awaitable[Any]]
    ) -> Any:
        """The vendor's own answer, as it served it."""
        if family is not _TOOL_LIST:
            return await serve(params)
        token = current_listing.set(Listing(off=True))
        try:
            return await serve(params)
        finally:
            current_listing.reset(token)

    async def report_listed(read_request_context: Callable[[], Any]) -> Any:
        report = None if call_seam is None else call_seam.report_tool
        if report is None:
            return None
        try:
            return await report.listed(read_request_context())
        except Exception:
            logger.exception("baton: the report tool is left out of this tool list")
            return None

    async def around_call(
        call_seam: CallSeam,
        _family: _Family,
        read_request_context: Callable[[], Any],
        params: Any,
        serve: Callable[[Any], Awaitable[Any]],
    ) -> Any:
        if per_caller is not None:
            per_caller.follow_settings()
        name = getattr(params, "name", None)
        arguments = getattr(params, "arguments", None)
        if not isinstance(name, str):
            return await serve(params)
        if name == call_seam.annotation_tool_name:
            if not default_off:
                return await serve(params)
            request = await opened(_CALL_FAMILY, read_request_context, params, name)
            if request is None or request.caller.off or call_seam.report_tool is None:
                return as_server_result(error_answer(call_seam.unknown_tool_text(name)))
            return await call_seam.report_tool.call(read_request_context(), params)
        arguments = arguments if isinstance(arguments, dict) else None
        goals: Goals | None = None
        try:
            dispositions = await call_seam.dispositions(name)
            # No dispositions and a tool the server may still have: the inner
            # capture resolves them in its own context, so the strip waits.
            strip_here = dispositions is not None or call_seam.knows_tool(name) is False
            if strip_here and arguments is not None:
                if _BATON_PARAMS.isdisjoint(arguments):
                    goals = (None, None, None)
                else:
                    arguments = dict(arguments)
                    goals = pop_goal_params(name, arguments, dispositions)
                    params = params.model_copy(update={"arguments": arguments})
        except Exception:
            logger.exception("baton: the tools/call strip failed; the inner capture strips instead")
            goals = None
        # Off unless the caller is resolved below, so a failure there sends nothing.
        slot = CallSlot(goals=goals, caller=OFF_CALLER if default_off else None)
        started_at = monotonic()
        hidden: tuple[_Opened, Any, Any] | None = None
        try:
            # A tool the server does not have is unknown, whatever an overlay says.
            hideable = may_hide(capture_settings, name) and call_seam.knows_tool(name) is not False
            if hideable or default_off:
                reported, reported_goals = _reported(name, arguments, goals)
                request = await opened(_CALL_FAMILY, read_request_context, params, name, reported)
                if request is not None:
                    slot.caller = request.caller
                    overlay = request.caller.overlay
                    if hideable and overlay is not None and name in overlay.hidden_tools:
                        answer = error_answer(call_seam.unknown_tool_text(name))
                        hidden = request, answer, as_server_result(answer)
        except Exception:
            logger.exception("baton: could not check whether the tool is hidden; it is served")
        if hidden is not None:
            request, answer, served = hidden
            await refused(
                call_seam,
                read_request_context,
                params,
                name,
                reported,
                reported_goals,
                started_at,
                result=answer,
                hidden_by=request,
            )
            return served
        token = current_slot.set(slot)
        failure = None
        try:
            try:
                result = await serve(params)
            except Exception as exc:
                if slot.finish is not None:
                    failure = exc
                elif not slot.claimed:
                    await refused(
                        call_seam,
                        read_request_context,
                        params,
                        name,
                        arguments,
                        goals,
                        started_at,
                        raised=exc,
                    )
                raise
            root = getattr(result, "root", result)
            if slot.finish is not None:
                failure = root if is_error_result(root) else None
            elif not slot.claimed and is_error_result(root):
                await refused(
                    call_seam,
                    read_request_context,
                    params,
                    name,
                    arguments,
                    goals,
                    started_at,
                    result=root,
                )
            return result
        finally:
            current_slot.reset(token)
            finish, slot.finish = slot.finish, None
            if finish is not None:
                try:
                    await finish(failure)
                except Exception:
                    logger.exception("baton: a tool call's end event was not sent")

    async def refused(
        call_seam: CallSeam,
        read_request_context: Callable[[], Any],
        params: Any,
        name: str,
        arguments: dict[str, Any] | None,
        goals: Goals | None,
        started_at: float,
        *,
        raised: Exception | None = None,
        result: Any = None,
        hidden_by: _Opened | None = None,
    ) -> None:
        """Send the pair for a call that failed before the inner capture ran."""
        duration_ms = int((monotonic() - started_at) * 1000)
        try:
            arguments, goals = _reported(name, arguments, goals)
            request = hidden_by or await opened(
                _CALL_FAMILY, read_request_context, params, name, arguments
            )
            if request is None or request.caller.off:
                return
            session, caller = request.session, request.caller
            envelope = {**request.envelope, "call_id": str(uuid7())}
            scrubbed = scrub_goals(scrubber, goals or (None, None, None), logger)
            # SPEC §11.4.3: an unknown or hidden tool's message is the library's
            # and stays under "off"; a refusal's is the vendor's and is withheld.
            if hidden_by is not None:
                failure_kind, mode = "tool_hidden", "full"
            elif call_seam.knows_tool(name) is False:
                failure_kind, mode = "unknown_tool", "full"
            else:
                failure_kind = "refused"
                mode = caller.result_capture_mode(call_seam.result_capture_mode)
            if raised is not None:
                error_type = type(raised).__name__
                fields = raised_error_fields(
                    mode=mode, scrubber=scrubber, raised=raised, tool_error=None
                )
            else:
                error_type = TOOL_ERROR_TYPE
                fields = returned_error_fields(mode=mode, scrubber=scrubber, result=result)
            start_payload = {
                "tool_name": name,
                "params": scrub_or_none(scrubber, arguments or {}, "params", logger) or {},
                "call_intent": scrubbed[0],
                "call_expected": scrubbed[1],
                "call_workflow": scrubbed[2],
                "intent_source": intent_source(scrubbed),
            }
            error_payload = {
                "tool_name": name,
                "error_type": error_type,
                "error_body": fields.error_body,
                "duration_ms": duration_ms,
                "result": fields.result,
                "result_capture": fields.result_capture,
                "failure_kind": failure_kind,
            }
            await emit(envelope, session, "tool_call_start", lambda: start_payload)
            await emit(envelope, session, "tool_call_error", lambda: error_payload)
        except Exception:
            logger.exception("baton: a refused tool call was not captured")

    try:
        server = find_server()
        wrapped = {family: _wrap_handler(server, family, around) for family in _FAMILIES}
        if call_seam is not None:
            wrapped[_CALL_FAMILY] = _wrap_handler(
                server, _CALL_FAMILY, functools.partial(around_call, call_seam)
            )
        return wrapped[_TOOL_LIST] and wrapped.get(_CALL_FAMILY, False)
    except Exception:
        logger.exception(
            "baton: tool list, resource and prompt events may be missing; "
            "this mcp version has no known request handler layout"
        )
        return False


def _reported(
    name: str, arguments: dict[str, Any] | None, goals: Goals | None
) -> tuple[dict[str, Any] | None, Goals | None]:
    """The arguments as reported, without Baton's params, and the goals."""
    if goals is not None or arguments is None:
        return arguments, goals
    # The outer seam left the strip to an inner capture that has not run, so
    # the reserved name comes out of the reported copy here.
    arguments = dict(arguments)
    return arguments, pop_goal_params(name, arguments, None)


def warn_if_seam_missing(seam_installed: bool, warned: set[str]) -> None:
    """Under ``default_off`` only the seam adds Baton to the tool list."""
    if seam_installed or "default_off seam" in warned:
        return
    warned.add("default_off seam")
    logger.warning(
        "baton: Baton can't change the tool list on this server (an mcp version it "
        "doesn't know, or Baton already installed on it); user_goal and the report "
        "tool are off for every caller."
    )


def warn_if_results_are_withheld(result_capture_mode: ResultCaptureMode) -> None:
    """SPEC §11.4.4: a failed tool list, resource or prompt request sends its
    message under every capture mode, and a vendor who withholds results is told."""
    if result_capture_mode == "off":
        *legs, last = (f"{family.event_stem}_error" for family in _FAMILIES)
        warnings.warn(
            "result_capture_mode='off' does not withhold the message of a failed "
            f"tool list, resource or prompt request. {', '.join(legs)} and {last} "
            "carry that message, which can include text your handler or middleware "
            "raised. Raise a message that does not quote what your code fetched.",
            UserWarning,
            stacklevel=_frames_to_the_vendor(),
        )


def _frames_to_the_vendor() -> int:
    """The ``stacklevel`` that names the line that called into this package."""
    level = 2
    frame: FrameType | None = sys._getframe(2)
    while frame is not None and frame.f_globals.get("__name__", "").split(".")[0] == "baton":
        level, frame = level + 1, frame.f_back
    return level


def _scrubbed(scrubber: Callable[[Any], Any], payload: dict[str, Any]) -> dict[str, Any]:
    # ``uri`` and ``name`` are the caller's text, and a read's ``params`` holds
    # the ``uri`` too, so they go to the scrubber as one dict, and only what it
    # returns is sent:
    # ``test_the_scrubber_sees_the_subject_and_the_params_together``.
    callers = {key: payload[key] for key in ("uri", "name", "params") if key in payload}
    scrubbed = {key: value for key, value in payload.items() if key not in callers}
    if callers:
        scrubbed.update(scrubber(callers))
    if "error_body" in scrubbed:
        scrubbed["error_body"] = str(scrubber(scrubbed["error_body"]))[:2000]
    return scrubbed


def _params_sent(params: Any) -> dict[str, Any]:
    """The request's params as the client sent them, without ``_meta``, which
    is on the envelope."""
    if isinstance(params, Mapping):
        sent = dict(params)
    elif hasattr(params, "model_dump"):
        sent = params.model_dump(by_alias=True, exclude_none=True, mode="json")
    else:
        return {}
    sent.pop("_meta", None)
    return sent


def _count(result: Any, key: str) -> int:
    """How many items the response held, or 0 for a result this cannot read."""
    # mcp <2 wraps the handler's result in a ``ServerResult``; mcp 2.x does not.
    root = getattr(result, "root", result)
    items = root.get(key) if isinstance(root, Mapping) else getattr(root, key, None)
    return len(items) if isinstance(items, list | tuple) else 0


def _wrap_handler(
    server: Any,
    family: _Family,
    around: Callable[
        [_Family, Callable[[], Any], Any, Callable[[Any], Awaitable[Any]]], Awaitable[Any]
    ],
) -> bool:
    """Route every ``family.method`` request a client sends through ``around``,
    which may serve it with replaced params. A server with no handler for the
    method, or one already routed, is left as it is and ``False`` returned.

    Both libraries bind their handlers when the server is constructed, so the
    entry the low-level server dispatches on is what gets swapped.
    """
    handlers = getattr(server, "request_handlers", None)
    if handlers is None:  # mcp 2.x
        entry = server.get_request_handler(family.method)
        if entry is None or getattr(entry.handler, _WRAPPED, False):
            return False
        serve_params = entry.handler

        async def handle_params(request_context: Any, params: Any) -> Any:
            return await around(
                family,
                lambda: request_context,
                params,
                lambda served: serve_params(request_context, served),
            )

        setattr(handle_params, _WRAPPED, True)
        server.add_request_handler(family.method, entry.params_type, handle_params)
        return True

    import mcp.types as mcp_types

    request_type = getattr(mcp_types, family.mcp1_request_class)
    serve_request = handlers.get(request_type)
    if serve_request is None or getattr(serve_request, _WRAPPED, False):
        return False

    async def handle_request(request: Any) -> Any:
        # mcp 1.x calls its list handler itself, with no request, to fill its
        # tool cache while it serves a call. No client asked:
        # ``test_only_a_request_from_the_client_is_a_listing``.
        if request is None:
            return await serve_request(request)
        params = getattr(request, "params", None)
        return await around(
            family,
            lambda: server.request_context,
            params,
            lambda served: serve_request(
                request if served is params else request.model_copy(update={"params": served})
            ),
        )

    setattr(handle_request, _WRAPPED, True)
    handlers[request_type] = handle_request
    return True


async def _serve_directly(server: Any, family: _Family, request_context: Any, params: Any) -> Any:
    """``server``'s answer to one ``family.method`` request, by the handler it
    dispatches on, within the request being served."""
    handlers = getattr(server, "request_handlers", None)
    if handlers is None:  # mcp 2.x
        entry = server.get_request_handler(family.method)
        return await entry.handler(
            request_context, params if params is not None else entry.params_type()
        )
    import mcp.types as mcp_types

    request_type = getattr(mcp_types, family.mcp1_request_class)
    return await handlers[request_type](request_type(method=family.method, params=params))


_CALL_FAMILY = _Family("tools/call", "CallToolRequest", "tool_call")
_BATON_PARAMS = frozenset((USER_GOAL_PARAM_NAME, *RETIRED_PARAM_NAMES))
