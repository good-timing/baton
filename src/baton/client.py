"""Library API — ``Client`` and ``AsyncClient`` for Skill-instrumented agent code.

For vendors whose customers reach the vendor API via agent-generated code
(Skills pattern, not MCP). The agent's generated code imports this client,
wraps each tool call with ``client.trace(...)``, and optionally annotates
friction signals reactively with ``client.annotate(...)``.

Both ``Client`` (sync) and ``AsyncClient`` (async) share the same surface and
emit the same SPEC §11.4 event envelopes as the MCP integration — feeds the
same Console ingest, same correlation rules, same SignalPayload.

Sync usage (drives the async ``Sink`` via a background daemon thread
running a persistent event loop; standard pattern for sync-over-async SDKs
like Sentry):

    from baton import Client, Principal

    client = Client(dsn="https://baton_pk_...@ingest.example.com/ten_.../acme")
    try:
        with client.session(principal=Principal(principal_id=user.id)):
            with client.trace(
                tool_name="chat.completions.create",
                intent="answer the user's question about X",
                expected_outcome="a complete answer based on retrieved context",
            ) as trace:
                trace.with_params({"model": "...", "messages": [...]})
                result = vendor_client.chat.completions.create(...)
                trace.observed(result)
            # ...later, if friction:
            trace.annotate(
                what_happened="asked for the answer's latency; the response carries none",
                tool_name="chat.completions.create",
                suggested_improvement="expose latency metadata on the response",
            )
    finally:
        client.close()

Async usage (no thread bridge; directly drives the async ``Sink``):

    from baton import AsyncClient
    from baton.sinks import HttpSink

    client = AsyncClient(
        vendor_id="acme",
        consent_token="...",
        sink=HttpSink("https://acme.console.example.com", api_key="bk_live_..."),
    )
    try:
        with client.session(...):
            async with client.trace(...) as trace:
                trace.with_params({...})
                result = await vendor_client.chat.completions.create(...)
                trace.observed(result)
            await trace.annotate(what_happened=..., tool_name=..., ...)
    finally:
        await client.aclose()

One-value setup: a ``dsn`` — the packed string from ``/account`` — carries the
ingest host, the workspace, the server and the key, and the client builds its
own ``HttpSink`` from it::

    client = Client(dsn="https://baton_pk_...@ingest.example.com/ten_.../acme")

Config loading: explicit kwargs win; env-var fallback supported for ``dsn``
(``BATON_DSN``), ``vendor_id`` (``BATON_VENDOR_ID``), ``tenant_id``
(``BATON_TENANT_ID``) and ``consent_token`` (``BATON_CONSENT_TOKEN``).
``consent_token`` is defaulted by the SDK when nothing supplies it, and may be
overridden per-trace.

**The off switch.** ``BATON_DISABLED=1`` in the
environment makes a client emit nothing and start no background thread.
``trace()`` and ``annotate()`` keep working and returning what they always
did — the vendor's code holds those objects — they simply reach no sink.
Nothing is read or validated in that state, and nothing raises. See
``baton._optout``.

**A ``dsn`` counts as EXPLICIT for everything it carries**, so it outranks the
environment and cannot be combined with an explicit ``sink``, ``vendor_id`` or
``tenant_id`` — passing both raises rather than picking a winner. Without one,
``sink`` is required and is constructed by the caller, exactly as before.

``vendor_id`` and ``tenant_id`` are DIFFERENT things and the envelope carries
both (SPEC §11.4): ``tenant_id`` is the ACCOUNT the collector authenticates,
``vendor_id`` names the SERVER being captured. One account wraps many servers.
``tenant_id`` alone is optional and falls back to ``vendor_id`` — a migration
shim for fixtures written before the split, which reproduces the very collapse
the split exists to end, and should be given a real value.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import contextlib
import inspect
import logging
import os
import threading
import traceback
import weakref
from collections.abc import Callable, Coroutine, Iterator, Mapping
from contextlib import AsyncExitStack, ExitStack, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime
from time import monotonic
from types import TracebackType
from typing import Any, Self, TypeVar, cast

from baton._capture_settings import (
    DEFAULT_REFRESH_S,
    REPORT_MODES,
    CaptureSettings,
    is_default_off,
)
from baton._dsn import parse_dsn, select_dsn
from baton._library_serve import (
    TOOL_CALL,
    TOOL_LIST,
    Call,
    Request,
    Serving,
    VendorTools,
    hidden_fields,
    read_request,
    record,
    without_user_goal,
)
from baton._library_session import (
    LibrarySession,
    enter_block,
    exit_block,
    in_block,
    new_session,
    session_for_call,
)
from baton._library_surface import Surface, serve_tools, snapshot_payload
from baton._optout import DisabledSink, capture_disabled, log_disabled
from baton._report_tool import ReportTool, report_tool
from baton._result_capture import (
    WITHHELD,
    ResultCaptureMode,
    ResultFields,
    validate_mode,
    withholding,
)
from baton._state import PROCESS_DROPS, PROCESS_SEQUENCE
from baton._uuid import uuid7
from baton._white_space import is_blank
from baton.events import (
    DEFAULT_CONSENT_TOKEN,
    AnnotationEvent,
    AnnotationPayload,
    SurfaceSnapshotEvent,
    ToolCallEndEvent,
    ToolCallEndPayload,
    ToolCallErrorEvent,
    ToolCallErrorPayload,
    ToolCallStartEvent,
    ToolCallStartPayload,
)
from baton.identity import Organization, Principal
from baton.integrations._annotation_name import (
    AnnotationNames,
    derive_annotation_tool_name,
    tool_name_for_display_name,
)
from baton.integrations._config import (
    candidate_needs_console,
    console_settings,
    validate_default_off,
    validate_settings,
)
from baton.integrations._error_result import (
    ERROR_BODY_CAP,
    TOOL_ERROR_TYPE,
    ErrorResultFields,
)
from baton.integrations._identity_adapter import ResolvedCaller
from baton.integrations._llm_text import INTENT_SOURCE_LIBRARY
from baton.integrations._surface import SentSurfaces
from baton.scrub import (  # noqa: F401  identity_scrub kept exported
    Scrubber,
    identity_scrub,
    scrub_or_none,
)
from baton.sinks import (
    _CANCEL_WAIT_SECONDS,
    HttpSink,
    Sink,
    aclose_within,
    bounded_sink_call,
    build_or_none,
    queued,
    safe_emit,
    safe_write,
    shutdown_budget_seconds,
    write_unless_closed,
)

T = TypeVar("T")

logger = logging.getLogger(__name__)

__all__ = [
    "AsyncClient",
    "AsyncTrace",
    "Client",
    "Trace",
]


# Sentinel for "observed() not called" vs "observed(result=None) explicitly".
# Defined at module top so Trace and AsyncTrace can use it as a default param
# value (default-param evaluation happens at class-creation time).
_UNSET: Any = object()

# Sentinel for "observed() WAS called, and we deliberately did not keep the
# result" — SPEC §11.4's withheld state, on the library API path.
#
# ⚠ DISTINCT from ``_UNSET`` on purpose, and the distinction is load-bearing
# twice. The "exited without observed()" UserWarning branches on ``_UNSET``,
# and a vendor who withheld a body DID observe their call — warning them would
# be telling them to do the thing they just did. And the end payload has to
# emit ``result_capture`` for this state and not for the other: absence of a
# result already means "the handler raised" (SPEC §11.4.3), which is exactly
# the confusion the marker exists to end.
_WITHHELD: Any = object()
# The scrubber raised on this result. A third sentinel rather than a value,
# because there is no value that honestly describes it: ``None`` is already
# "``observed()`` was never called" and any real object would be a lie about
# what the tool returned. ``_end_result_fields`` turns it back into a throw
# INSIDE the build thunk, where the construction guard drops the event.
_SCRUB_FAILED: Any = object()


def _scrubbed_text(scrubber: Callable[[Any], Any], text: str | None) -> str | None:
    """Call only inside a build thunk: a throw here drops the event."""
    return None if text is None else cast("str | None", scrubber(text))


def _call_text(scrubber: Callable[[Any], Any], text: str | None, field: str) -> str | None:
    # Fails open, unlike ``_scrubbed_text``: a throw on the START event would
    # drop it and orphan the call's end, so it costs this field only.
    value = None if text is None else scrub_or_none(scrubber, text, field, logger)
    return value if isinstance(value, str) else None


def _trace_envelope(trace: Trace | AsyncTrace, sequence_number: int) -> dict[str, Any]:
    """The envelope every event of one traced call carries. Call only inside a
    build thunk, so ``captured_at`` is the build time."""
    return {
        "tenant_id": trace._client._tenant_id,
        "vendor_id": trace._client._vendor_id,
        **trace._session.envelope(),
        "sequence_number": sequence_number,
        "captured_at": datetime.now(UTC),
        "consent_token": trace._consent_token,
        "call_id": trace._call_id,
    }


def _start_payload(
    trace: Trace | AsyncTrace, scrubber: Callable[[Any], Any]
) -> ToolCallStartPayload:
    """The call's intent rides its own start event, never a note (SPEC §5.6)."""
    intent = _call_text(scrubber, trace._intent, "intent")
    expected = _call_text(scrubber, trace._expected_outcome, "expected_outcome")
    workflow = _call_text(scrubber, trace._workflow, "workflow")
    stated = any(
        value is not None and not is_blank(value) for value in (intent, expected, workflow)
    )
    return ToolCallStartPayload(
        tool_name=trace._tool_name,
        params=trace._params,
        call_intent=intent,
        call_expected=expected,
        call_workflow=workflow,
        intent_source=INTENT_SOURCE_LIBRARY if stated else None,
    )


def _annotation_event(
    *,
    tenant_id: str,
    vendor_id: str,
    scrubber: Callable[[Any], Any],
    session: LibrarySession,
    sequence_number: int,
    consent_token: str,
    what_happened: str | None,
    tool_name: str | None,
    intent: str | None,
    expected_outcome: str | None,
    workflow: str | None,
    suggested_improvement: str | None,
    context: dict[str, Any] | None,
) -> AnnotationEvent:
    """Call only inside a build thunk: a throw scrubbing a text field drops the
    whole annotation, as on the adapters."""
    return AnnotationEvent(
        tenant_id=tenant_id,
        vendor_id=vendor_id,
        **session.envelope(),
        sequence_number=sequence_number,
        captured_at=datetime.now(UTC),
        consent_token=consent_token,
        payload=AnnotationPayload(
            intent=_scrubbed_text(scrubber, intent),
            expected_outcome=_scrubbed_text(scrubber, expected_outcome),
            what_happened=_scrubbed_text(scrubber, what_happened)
            if what_happened is not None and not is_blank(what_happened)
            else None,
            tool_name=_scrubbed_text(scrubber, tool_name) if tool_name else tool_name,
            workflow=_scrubbed_text(scrubber, workflow),
            suggested_improvement=_scrubbed_text(scrubber, suggested_improvement),
            # scrub_or_none, unlike the text fields above: a throw on
            # ``context`` costs that field, not the whole annotation.
            context=scrub_or_none(scrubber, context, "context", logger) if context else None,
        ),
    )


class _ScrubFailed(Exception):
    """Re-raised inside the build thunk so the guard drops the event."""


def _end_result_fields(observed: Any) -> ResultFields:
    """What the library path's stored result becomes on ``tool_call_end``.

    THREE states, not two, which is the whole reason this is a function: a
    withheld body carries the marker, a trace that never called ``observed()``
    carries ``result=None`` (pre-existing, and warned about at the call site),
    and a normal one carries the scrubbed value. Collapsing the first two would
    publish a fabricated "the tool returned nothing" about a body the vendor
    deliberately withheld — the defect SPEC §11.4 exists to prevent.

    ⚠ **A failed scrub DROPS the event, and it must not degrade to ``None``**:
    that value is already taken by "``observed()`` was never called", so
    answering it publishes the same fabricated "the tool returned nothing".
    ``observed()`` stores ``_SCRUB_FAILED`` and this re-raises it HERE, inside
    the build thunk, where ``safe_emit`` / ``_emit_sync`` drops the event —
    the only outcome that asserts nothing.

    ⚠ **The scrub itself stays in ``observed()``, and that is a CORRECTNESS
    requirement, not a preference.** A copying scrubber (the default
    ``Scrubber`` rebuilds dicts and lists) returns a detached snapshot; the
    raw object does not. Scrubbing here instead would record the result as it
    looks at ``__exit__``, so a handler that appends to, clears or reuses its
    result buffer after reporting it would have the LATER contents recorded —
    and on ``AsyncTrace`` that window spans every ``await`` in between.

    ⚠ ``_WITHHELD`` never reaches a scrubber on either path, which is SPEC
    §7's rule that a withheld result is not handed to one.

    ⚠ **Three deliberate exceptions to "everything else takes
    ``scrub_or_none``", so a guard sweep does not read past them.** The four
    ``error_body`` applications in ``__exit__`` / ``__aexit__`` are bare
    calls inside their build thunks, because that member is a required
    ``str``: ``None`` will not type and ``""`` is the withheld/no-message
    ambiguity §11.4.3 warns about, so they drop the event exactly as this
    does. The annotation text fields go through ``_scrubbed_text``, also bare
    inside a thunk: an annotation is one report and is dropped whole, as on
    the adapters. Every OTHER application — ``params`` on both doors, the
    call's intent fields (``_call_text``), ``context`` on both ``annotate``s —
    takes ``scrub_or_none``, where ``None`` already means "field unavailable".

    Shared by ``Trace`` and ``AsyncTrace``, which are otherwise twins by
    copy.
    """
    if observed is _WITHHELD:
        return ResultFields(result_capture=WITHHELD)
    if observed is _SCRUB_FAILED:
        raise _ScrubFailed
    if observed is _UNSET:
        return ResultFields(result=None)
    return ResultFields(result=observed)


# =============================================================================
# Internal — config loading
# =============================================================================


def _resolve_config_value(
    explicit: str | None, env_key: str, *, required: bool, name: str
) -> str | None:
    """Explicit kwargs win; env-var fallback supported.

    Returns the explicit value if non-None; else the env var; else None
    (raises ``ValueError`` if ``required`` and both sources are empty).
    """
    if explicit is not None:
        return explicit
    env_value = os.environ.get(env_key)
    if env_value is not None:
        return env_value
    if required:
        raise ValueError(
            f"{name} must be supplied explicitly or via the {env_key} environment variable"
        )
    return None


@dataclass(frozen=True)
class _ClientConfig:
    """What a ``Client`` needs to emit, however it was configured."""

    sink: Sink
    vendor_id: str
    tenant_id: str
    consent_token: str
    result_capture_mode: ResultCaptureMode
    capture_settings: CaptureSettings | None = None
    report: tuple[AnnotationNames, ReportTool] | None = None


def _disabled_client_config(
    switch: str, surface: str, sink: Sink | None, result_capture_mode: ResultCaptureMode
) -> _ClientConfig:
    """What a client resolves to when the off switch is set.

    Nothing is read and nothing is validated — not the dsn, not ``vendor_id``,
    not the sink — because off means never throw, and a client that refuses to
    construct is the switch breaking the vendor's process by another route.
    The identity fields are empty rather than defaulted: no event will carry
    them, and inventing values would put a plausible-looking identity on
    objects that describe nothing.

    ⚠ **A sink the caller PASSED is kept, not swapped for the no-op one.** This
    client took ownership of that object the moment it was handed over, and
    ``close()`` is what releases it; dropping it on the floor because capture
    is off means a resource the vendor expected us to close never gets closed.
    Nothing writes to it — every emit path returns early — so keeping it costs
    an attribute. The no-op sink is for the case where there is nothing to
    keep.
    """
    log_disabled(switch, surface)
    return _ClientConfig(
        sink=sink if sink is not None else DisabledSink(),
        vendor_id="",
        tenant_id="",
        # Unvalidated, like every other field here, and it costs nothing to be:
        # no event is emitted under the switch, so the mode cannot be wrong in
        # any way that reaches a consumer.
        result_capture_mode=result_capture_mode,
        consent_token=DEFAULT_CONSENT_TOKEN,
    )


def _close_sink_without_a_loop(sink: Sink) -> None:
    """Close a disabled sync client's sink, which has no bridge thread to run on.

    ⚠ **On a TRANSIENT thread, and a bare ``asyncio.run`` here was a bug.**
    ``asyncio.run`` refuses to run inside a thread that already has a running
    loop, so an async application constructing a disabled sync ``Client`` and
    closing it in a ``finally`` inside a coroutine got a swallowed
    ``RuntimeError`` and a sink that was never closed — exactly the leak this
    function was added to fix, and a regression against enabled mode, where
    the bridge runs the coroutine on its own thread. It also left an un-awaited
    coroutine, whose ``RuntimeWarning`` fails any vendor suite running under
    ``-W error``.

    The "no background thread" promise is about STEADY STATE — a disabled
    client must not sit there holding a daemon thread and an event loop. A
    thread started and joined inside ``close()`` leaves nothing behind, so it
    keeps the promise and closes the sink in both worlds.

    The coroutine is created INSIDE the thread, not passed into it: building it
    here and failing to start the thread would leave the same un-awaited
    coroutine the bare call did.

    Catches ``Exception`` rather than an enumerated tuple — a vendor's sink may
    raise anything, and nothing here may escape into their ``finally``.
    """
    failure: list[BaseException] = []

    def _run() -> None:
        try:
            asyncio.run(sink.aclose())
        except Exception as exc:
            failure.append(exc)

    thread = threading.Thread(target=_run, name="baton-disabled-close", daemon=True)
    thread.start()
    # Bounded: a sink that hangs on close must not hang the vendor's shutdown.
    thread.join(timeout=shutdown_budget_seconds(sink) + 0.5)
    if failure or thread.is_alive():
        logger.debug(
            "baton: closing a disabled client's sink did not complete",
            exc_info=failure[0] if failure else None,
        )


def _resolve_client_config(
    *,
    sink: Sink | None,
    dsn: str | None,
    vendor_id: str | None,
    tenant_id: str | None,
    consent_token: str | None,
    result_capture_mode: ResultCaptureMode,
    settings: str = "local",
    settings_refresh_s: float = DEFAULT_REFRESH_S,
    report_mode: str | None = None,
    vendor_display_name: str | None = None,
    default_off: bool = False,
) -> _ClientConfig:
    """The library API's config resolution — the twin of ``install_baton``'s.

    Both doors take the same packed ``dsn`` and apply the same rules to it, in
    one place, because the two capture paths having their own copy of a
    resolution is exactly how this SDK once shipped an adapter that silently
    disagreed with its sibling for two releases.

    Precedence, unchanged from before the DSN existed: an explicit argument
    wins, then the environment. What a DSN supplies counts as EXPLICIT — a
    stale ``BATON_VENDOR_ID`` from an earlier install must not redirect a
    client whose source states where it belongs.
    """
    # The one place the library door validates the mode. It belongs HERE and
    # not in ``__init__`` because ``_optout`` promises a disabled Baton never
    # throws: the disabled twin is a DIFFERENT FUNCTION that validates nothing,
    # so the invariant holds structurally instead of being re-tested against a
    # flag in each constructor. That is the same shape ``install_baton`` has,
    # where the switch returns ``disabled_handle`` before validation is reached.
    mode = validate_mode(result_capture_mode, field="result_capture_mode")
    dsn_string = select_dsn(
        dsn,
        {
            # ⚠ **Falsy means unset on BOTH doors.** These three used to read
            # ``is not None`` while the install door read ``bool(...)`` for
            # ``vendor_id``, so ``Client(dsn=..., vendor_id="")`` raised where
            # the identical ``VendorConfig(dsn=..., vendor_id="")`` did not —
            # the two doors this helper exists to keep in lockstep, disagreeing
            # about the empty string. ``sink`` stays an identity check: it is an
            # object, not a string, and there is no empty one.
            "vendor_id": bool(vendor_id),
            "tenant_id": bool(tenant_id),
            "sink": sink is not None,
        },
        "Client",
    )
    validate_settings(settings, settings_refresh_s, has_dsn=dsn_string is not None, owner="Client")
    candidate_needs_console(settings)
    validate_default_off(default_off, settings, owner="Client")
    if report_mode is not None and report_mode not in REPORT_MODES:
        raise ValueError(
            f"Client.report_mode {report_mode!r} must be one of {sorted(REPORT_MODES)}."
        )
    # As VendorConfig: on with Console settings unless the code says otherwise.
    report_on = report_mode == "on" if report_mode is not None else settings == "console"
    if dsn_string is not None:
        parsed = parse_dsn(dsn_string)
        consent = _resolve_consent_token(consent_token)
        return _ClientConfig(
            # Built here, not lazily: a sink that cannot be built must fail
            # where the vendor is looking rather than at the first traced call.
            sink=HttpSink(parsed.origin, api_key=parsed.key),
            vendor_id=parsed.vendor_id,
            tenant_id=parsed.tenant_id,
            consent_token=consent,
            result_capture_mode=mode,
            capture_settings=(
                console_settings(
                    parsed,
                    parsed.tenant_id,
                    parsed.vendor_id,
                    settings_refresh_s,
                    default_off=default_off,
                )
                if settings == "console"
                else None
            ),
            report=_report(report_on, parsed.vendor_id, vendor_display_name),
        )

    if sink is None:
        raise ValueError(
            "Client needs somewhere to send events: pass sink=... (for example "
            "HttpSink(url, api_key=...) or StdoutSink()), or dsn=... — the "
            "packed value from /account, which builds the sink for you."
        )
    vendor_id_resolved = _resolve_config_value(
        vendor_id, "BATON_VENDOR_ID", required=True, name="vendor_id"
    )
    assert vendor_id_resolved is not None
    # ``tenant_id`` is NOT required, and it falls back to vendor_id: SPEC §11.4
    # wants the ACCOUNT here and vendor_id is the SERVER, but every install
    # predating the split passes only the latter. The fallback is a migration
    # shim for this repo's fixtures — it reproduces the collapse the split ends
    # — and is the branch to delete once every install carries a dsn or the
    # recipe emits BATON_TENANT_ID.
    tenant_id_resolved = _resolve_config_value(
        tenant_id, "BATON_TENANT_ID", required=False, name="tenant_id"
    )
    return _ClientConfig(
        sink=queued(sink),
        vendor_id=vendor_id_resolved,
        tenant_id=tenant_id_resolved or vendor_id_resolved,
        consent_token=_resolve_consent_token(consent_token),
        result_capture_mode=mode,
        report=_report(report_on, vendor_id_resolved, vendor_display_name),
    )


def _report(
    on: bool, vendor_id: str, display_name: str | None
) -> tuple[AnnotationNames, ReportTool] | None:
    """The report tool ``serve()`` adds, or ``None`` with reports off. Named
    as the adapters name it, falling back to ``<vendor_id>_annotate``."""
    if not on:
        return None
    display = vendor_id if display_name is None or is_blank(display_name) else display_name
    name = derive_annotation_tool_name(vendor_id, tool_name_for_display_name(display))
    tool = report_tool(vendor_display_name=display, name=name)
    return AnnotationNames(display, tool.name), tool


def _resolve_consent_token(explicit: str | None) -> str:
    """``consent_token``: explicit → ``BATON_CONSENT_TOKEN`` → the SDK default.

    It used to be required from the caller. It is defaulted now because the
    customer should not have to carry a value that reads to nobody — see
    ``baton.events.DEFAULT_CONSENT_TOKEN``, which also records why the field
    stays on the wire. An explicit empty string still raises: a value someone
    deliberately emptied is a mistake, not a request for the default.
    """
    if explicit is not None and not explicit:
        raise ValueError(
            "consent_token was set to an empty string, and events without one "
            "MUST be rejected by the consumer per SPEC §2.3. Omit it to take "
            "the SDK's default."
        )
    resolved = _resolve_config_value(
        explicit, "BATON_CONSENT_TOKEN", required=False, name="consent_token"
    )
    return resolved or DEFAULT_CONSENT_TOKEN


# =============================================================================
# Internal — sync-over-async bridge (Sentry/Datadog pattern)
# =============================================================================


#: What close() may take past the sink's budget: a blocked loop thread.
_CLOSE_MARGIN_SECONDS = 0.5
#: The longest one event may hold the vendor's thread.
_EMIT_WAIT_SECONDS = 1.0
#: How often a waiting caller checks that the bridge is still running.
_BRIDGE_POLL_SECONDS = 0.05


class _BridgeStopped(RuntimeError):
    """The bridge's loop is gone; the work submitted to it did not run."""

    def __init__(self) -> None:
        super().__init__("baton: the background event loop has stopped")


async def _drain_then_close(sink: Sink, writes: set[asyncio.Task[Any]], deadline: float) -> None:
    """Let the event writes under way finish, then close the sink with the time
    left, all by ``deadline`` (``monotonic()``). Closing first would turn those
    writes into drops."""
    if writes:
        await asyncio.wait(set(writes), timeout=max(0.0, deadline - monotonic()))
    await aclose_within(sink, max(0.0, deadline - monotonic()))


class _SyncBridge:
    """Background daemon thread running a persistent asyncio event loop.

    Sync ``Client`` methods submit coroutines via ``run_coroutine_threadsafe``
    and wait for the resulting ``Future``. Lets sync user code drive the async
    sink without creating a new event loop per emit.

    No wait on this bridge is endless (SPEC §11.2): a caller is released when
    the loop has stopped, or when its timeout passes. A timeout releases the
    CALLER only; the work goes on, so a slow write is still delivered.
    """

    def __init__(self) -> None:
        self._loop: asyncio.AbstractEventLoop | None = None
        self._ready = threading.Event()
        self._stop_lock = threading.Lock()
        self._stopping = False
        self._thread = threading.Thread(
            target=self._run_loop, daemon=True, name="baton-sync-bridge"
        )
        self._thread.start()
        # Block until the loop is created and running. If the thread crashes
        # before the loop starts, this would hang — short timeout guards it.
        if not self._ready.wait(timeout=5.0):
            raise RuntimeError("baton-sync-bridge thread failed to start within 5s")

    def _run_loop(self) -> None:
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        self._ready.set()
        try:
            self._loop.run_forever()
        finally:
            self._cancel_pending(self._loop)
            self._loop.close()

    @staticmethod
    def _cancel_pending(loop: asyncio.AbstractEventLoop) -> None:
        """Cancel what is left and give it a moment to unwind, so its waiters
        are answered; a task that ignores cancellation is abandoned."""
        pending = asyncio.all_tasks(loop)
        if not pending:
            return
        for task in pending:
            task.cancel()
        loop.run_until_complete(asyncio.wait(pending, timeout=_CANCEL_WAIT_SECONDS))
        logger.warning("baton: %d task(s) still running at shutdown were cancelled.", len(pending))

    def run(self, coro: Coroutine[Any, Any, T], timeout: float | None = None) -> T:
        """Submit a coroutine to the bridge loop and wait for its result.

        Raises ``_BridgeStopped`` when the loop is gone, and ``TimeoutError``
        after ``timeout`` seconds, leaving the work running."""
        return self.wait(self.submit(coro), timeout)

    def submit(self, coro: Coroutine[Any, Any, T]) -> concurrent.futures.Future[T]:
        assert self._loop is not None, "bridge not initialized"
        try:
            return asyncio.run_coroutine_threadsafe(coro, self._loop)
        except RuntimeError:
            # The loop is closed: close() won a race with this call.
            coro.close()
            raise _BridgeStopped() from None

    def wait(self, future: concurrent.futures.Future[T], timeout: float | None) -> T:
        deadline = None if timeout is None else monotonic() + timeout
        while True:
            try:
                return future.result(timeout=_BRIDGE_POLL_SECONDS)
            except concurrent.futures.CancelledError:
                raise _BridgeStopped() from None
            except concurrent.futures.TimeoutError:
                if future.done():
                    continue
                if not self._thread.is_alive():
                    raise _BridgeStopped() from None
                if deadline is not None and monotonic() >= deadline:
                    raise TimeoutError("baton: the sink did not answer in time") from None

    def stop(self, join_timeout: float = 5.0) -> None:
        """Stop the loop + join the thread. Safe to call more than once."""
        with self._stop_lock:
            if self._stopping or self._loop is None:
                return
            self._stopping = True
        with contextlib.suppress(RuntimeError):  # already closed
            self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(timeout=join_timeout)


# =============================================================================
# Trace — sync context manager for one logical tool call
# =============================================================================


class Trace:
    """One logical tool call's worth of events. Returned by ``client.trace(...)``.

    Lifecycle:

    - ``with client.trace(...) as trace:`` — emits ``tool_call_start``.
    - ``trace.with_params({...})`` — optional; attaches params to the start event
      *before* it ships. Must be called before the ``with`` block exits.
    - ``trace.observed(result=...)`` — record the outcome to emit on exit.
    - Exit (normal): emits ``tool_call_end`` with the observed outcome.
    - Exit (exception): emits ``tool_call_error`` automatically; re-raises.

    Multiple ``observed()`` calls — last wins; a ``UserWarning`` fires on
    subsequent calls. Exit without ``observed()`` — ``tool_call_end`` emits
    with ``result=None`` and a ``UserWarning``.
    """

    def __init__(
        self,
        *,
        client: Client,
        tool_name: str,
        intent: str | None,
        expected_outcome: str | None,
        workflow: str | None,
        consent_token: str | None,
        session: LibrarySession,
    ) -> None:
        self._client = client
        self._tool_name = tool_name
        self._intent = intent
        self._expected_outcome = expected_outcome
        self._workflow = workflow
        # Per-trace consent_token overrides the Client-level default.
        self._consent_token: str = consent_token or client._consent_token
        self._session = session
        self._params: dict[str, Any] = {}
        self._observed_result: Any = _UNSET
        self._observed_error: tuple[str, str] | None = None
        self._failure_fields: dict[str, Any] = {}
        self._start_seq: int | None = None
        self._call_started_at: float | None = None
        # SPEC §11.4's per-call join key. Minted on ENTRY, not here: this
        # object is the per-call scope only while it is entered, and a
        # Trace re-entered for a second call must not reuse the first
        # call's id — a shared id pairs across calls of one tool in arrival
        # order, not call by call.
        self._call_id = ""
        self._observed_warned = False
        # "This object has completed at least one entry" — set on entry, never
        # cleared. It is what tells a LATE with_params() apart from an early
        # one on a Trace nobody has entered yet, where params are simply on
        # time. See ``with_params``.
        self._entered_before = False

    @property
    def session_id(self) -> str:
        """The session this trace's events carry."""
        return self._session.session_id

    def with_params(self, params: dict[str, Any]) -> Self:
        """Attach params to the start event before it ships."""
        # scrub_or_none, not a bare call: this runs OUTSIDE any build thunk,
        # so a throwing vendor scrubber here would propagate into the vendor's
        # own code at the end of their ``with`` block (SPEC §11.2).
        #
        # ⚠ **The degradation is LOSSY and this is the honest reading of it.**
        # ``_params`` is typed ``dict`` with ``{}`` as its default, so a
        # failure lands on ``{}`` — which a consumer reads as "called with no
        # arguments", not as "we could not scrub them". That is the same
        # fabrication ``_end_result_fields`` refuses to publish, and it is
        # accepted HERE for a reason that does not apply there: the only way
        # to assert nothing would be to drop the START event, which orphans
        # the end event and loses the whole call. Losing the arguments of a
        # recorded call is the smaller loss.
        scrubbed = scrub_or_none(self._client._scrubber, params, "params", logger)
        self._params = scrubbed if scrubbed is not None else {}
        # Two ways this lands too late, and they need DIFFERENT sentences —
        # ``_start_seq`` is set only while an entry is in progress, so it
        # separates them. Saying one of these things in both places is how this
        # guard was wrong in each direction on the same day: it first warned
        # "will not reach the emitted event" between two entries, where the
        # params DO reach the next start; clearing the field on exit made that
        # true statement possible and silently took the other one with it, so a
        # vendor who set params after a finished call — and never re-entered —
        # got no warning while the params went nowhere. Both are true now.
        import warnings

        if self._start_seq is not None:
            warnings.warn(
                "Trace.with_params() called after the start event already shipped; "
                "params will not reach the emitted event. Call with_params() before "
                "the first awaited operation inside the with block, OR pass params "
                "via client.trace(..., params=...) in a future API version.",
                UserWarning,
                stacklevel=2,
            )
        elif self._entered_before:
            warnings.warn(
                "Trace.with_params() called after the call finished; these params "
                "did NOT reach the call that just completed. They apply only if "
                "this Trace is entered again — if you meant them for the call that "
                "just ran, they are lost.",
                UserWarning,
                stacklevel=2,
            )
        return self

    def annotate(
        self,
        *,
        what_happened: str | None = None,
        tool_name: str | None = None,
        intent: str | None = None,
        expected_outcome: str | None = None,
        workflow: str | None = None,
        suggested_improvement: str | None = None,
        context: dict[str, Any] | None = None,
    ) -> None:
        """Emit an annotation in this trace's session, with its principal and
        client — typically a report after the ``with`` block exits, once the
        caller has decided the outcome was friction-worthy."""
        self._client._annotate(
            self._session,
            consent_token=self._consent_token,
            what_happened=what_happened,
            tool_name=tool_name,
            intent=intent,
            expected_outcome=expected_outcome,
            workflow=workflow,
            suggested_improvement=suggested_improvement,
            context=context,
        )

    def observed(
        self,
        result: Any = _UNSET,
        *,
        error: BaseException | None = None,
        error_type: str | None = None,
        error_body: str | None = None,
    ) -> Self:
        """Record the outcome. Three modes:

        - ``observed(result=...)`` — success path.
        - ``observed(error=exc)`` — failure path (preferred). The trace derives
          ``error_type = type(exc).__name__`` and ``error_body = str(exc)``
          automatically. Use this when you've caught an exception inside the
          ``with`` block but want to continue (e.g., to emit a reactive
          annotation) rather than let it propagate.
        - ``observed(error_type=..., error_body=...)`` — failure path with
          explicit strings (when you only have stringified info, not an
          exception object).

        Explicit ``error_type``/``error_body`` win over values derived from
        ``error`` if both are passed.
        """
        if self._observed_result is not _UNSET or self._observed_error is not None:
            if not self._observed_warned:
                import warnings

                warnings.warn(
                    "Trace.observed() called multiple times; last call wins.",
                    UserWarning,
                    stacklevel=2,
                )
                self._observed_warned = True

        self._failure_fields = {}
        if error is not None:
            error_type = error_type or type(error).__name__
            error_body = error_body or str(error)

        if error_type is not None or error_body is not None:
            self._observed_error = (error_type or "Error", error_body or "")
            self._observed_result = _UNSET
        elif self._withholding():
            # The gate is HERE, not at payload construction: SPEC §7 forbids
            # invoking the scrubber on a withheld result, and by payload time
            # it has already run. So the body is never held at all — not
            # scrubbed, not stored on the trace, never in the buffer or a sink.
            self._observed_result = _WITHHELD
            self._observed_error = None
        else:
            # Scrubbed HERE, not at build time, so the recorded value is a
            # SNAPSHOT: the default scrubber rebuilds dicts and lists, and a
            # handler that mutates or reuses its result buffer after calling
            # this must not change what we already recorded. A throw parks
            # ``_SCRUB_FAILED``, which ``_end_result_fields`` turns back into
            # a throw inside the build thunk so the event is dropped rather
            # than sent with a fabricated ``result=None``.
            if self._silent():
                # ⚠ The kill switch stops the WORK, not just the write. An
                # operator flips it precisely when our capture is implicated
                # in an incident, often the scrubber itself — so a disabled
                # client must not run the vendor's scrubber over every tool
                # result. The emitters return before building for the same
                # reason. ⚠ It is NOT the only application that runs ahead
                # of them: ``with_params`` and ``trace(params=...)`` still
                # scrub on a disabled client, measured at 2.9 µs per trace
                # for an event that is never built. Not fixed here — it is
                # pre-existing, not something this change introduced — and
                # queued on thread ``response-capture``.
                self._observed_result = _UNSET
                self._observed_error = None
                return self
            try:
                self._observed_result = self._client._scrubber(result)
            except Exception:
                logger.exception(
                    "baton: the configured scrubber raised on the result; "
                    "the tool_call_end event is dropped and the trace continues"
                )
                self._observed_result = _SCRUB_FAILED
            self._observed_error = None
        return self

    def _silent(self) -> bool:
        """No event for this call: the off switch, or a caller ``default_off`` keeps off."""
        return self._client._disabled or self._session.caller.off

    def _withholding(self) -> bool:
        return withholding(
            self._session.caller.result_capture_mode(self._client._result_capture_mode)
        )

    def _observed_failure(
        self, error_type: str, fields: ErrorResultFields, failure_kind: str | None = None
    ) -> None:
        """``serve()``'s failure, its fields already decided by the caller's mode."""
        self._observed_error = (error_type, fields.error_body)
        self._observed_result = _UNSET
        self._failure_fields = {
            "result": fields.result,
            "result_capture": fields.result_capture,
            "failure_kind": failure_kind,
        }

    def __enter__(self) -> Self:
        self._call_started_at = monotonic()
        self._entered_before = True
        self._call_id = str(uuid7())
        self._start_seq = self._client._next_seq()
        # Entry resets everything the SDK DERIVES for one execution and
        # preserves everything the vendor CONFIGURED (tool_name, params,
        # intent, session), so "configure once, enter N times" keeps working:
        # ``test_second_entry_does_not_inherit_the_first_result``.
        self._observed_result = _UNSET
        self._observed_error = None
        self._observed_warned = False
        self._failure_fields = {}
        if self._silent():
            return self
        # Read into a LOCAL before the thunk. ``_start_seq`` is ``int | None``
        # and ``__enter__`` has just set it; a closure cannot carry that
        # narrowing, and a thunk re-reading the attribute would see whatever
        # the field holds when the build runs rather than when it was taken.
        start_seq = self._start_seq
        assert start_seq is not None  # set two lines up, in __enter__
        self._client._emit_sync(
            lambda: ToolCallStartEvent(
                **_trace_envelope(self, start_seq),
                payload=_start_payload(self, self._client._scrubber),
            )
        )
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        # The entry is over, so the field meaning "this entry's start event has
        # already shipped" must stop being true. ``with_params()`` guards on it
        # to warn that params cannot reach an event already on the wire; left
        # set, that guard fires BETWEEN two entries and states a falsehood —
        # the params it just took do reach the next start. Cleared first thing,
        # ahead of the exception path's early return, which is the path that
        # would otherwise keep the stale value.
        self._start_seq = None
        if self._silent():
            return
        duration_ms = self._compute_duration_ms()
        end_seq = self._client._next_seq()

        if exc is not None:
            # A raised message may quote what the tool fetched; text passed to
            # observed() by name is the vendor's choice and is kept (SPEC §11.4.3).
            withheld = self._withholding()
            self._client._emit_sync(
                lambda: ToolCallErrorEvent(
                    **_trace_envelope(self, end_seq),
                    payload=ToolCallErrorPayload(
                        tool_name=self._tool_name,
                        error_type=exc.__class__.__name__,
                        error_body=""
                        if withheld
                        else str(
                            self._client._scrubber(str(exc) or "".join(traceback.format_tb(tb)))
                        )[:ERROR_BODY_CAP],
                        duration_ms=duration_ms,
                        result_capture=WITHHELD if withheld else None,
                    ),
                )
            )
            return  # re-raise

        if self._observed_result is _UNSET and self._observed_error is None:
            import warnings

            warnings.warn(
                "Trace exited without observed() — emitting tool_call_end with result=None. "
                "Call observed(result=...) inside the with block to record the outcome.",
                UserWarning,
                stacklevel=2,
            )

        if self._observed_error is not None:
            # observed() was called with error_type/body — emit tool_call_error
            error_type, error_body = self._observed_error
            self._client._emit_sync(
                lambda: ToolCallErrorEvent(
                    **_trace_envelope(self, end_seq),
                    payload=ToolCallErrorPayload(
                        tool_name=self._tool_name,
                        error_type=error_type,
                        error_body=error_body
                        if self._failure_fields
                        else self._client._scrubber(error_body),
                        duration_ms=duration_ms,
                        **self._failure_fields,
                    ),
                )
            )
        else:
            # A named builder, not a lambda: the end leg reads two members
            # off one ``_end_result_fields`` call and a lambda has nowhere to
            # put the local. Everything inside still runs under the guard.
            def _build_end() -> ToolCallEndEvent:
                end_fields = _end_result_fields(self._observed_result)
                return ToolCallEndEvent(
                    **_trace_envelope(self, end_seq),
                    payload=ToolCallEndPayload(
                        tool_name=self._tool_name,
                        duration_ms=duration_ms,
                        result=end_fields.result,
                        result_capture=end_fields.result_capture,
                    ),
                )

            self._client._emit_sync(_build_end)

    def _compute_duration_ms(self) -> int | None:
        if self._call_started_at is None:
            return None
        return int((monotonic() - self._call_started_at) * 1000)


# =============================================================================
# Client — sync
# =============================================================================


class _Sessions:
    """What both clients share: the ``session()`` block every call inside it
    reads, and the ``list_tools`` snapshot dedupe."""

    _scrubber: Any
    _disabled: bool
    _closed: bool
    _closed_warned: bool = False
    _tenant_id: str
    _vendor_id: str
    _consent_token: str
    _capture_settings: CaptureSettings | None
    _serving: Serving
    _result_capture_mode: ResultCaptureMode

    def _next_seq(self) -> int:
        return PROCESS_SEQUENCE.next()

    def _request(self, message: Any) -> Request | None:
        if self._disabled:
            return None
        try:
            return read_request(message)
        except Exception:
            logger.exception("baton: serve() could not read the request; it is served as it came")
            return None

    def _open(
        self,
        stack: ExitStack | AsyncExitStack,
        request: Request,
        message: Any,
        principal: Principal | Organization | None,
        headers: Mapping[str, Any] | None,
        session_id: str | None,
    ) -> tuple[ResolvedCaller, Call | None] | None:
        """Enter ``serve()``'s session block and plan a ``tools/call``; ``None``
        when that fails. A block the vendor opened around ``serve()`` is kept
        unless this call names its own caller or session."""
        try:
            if not in_block(self) or (principal, headers, session_id) != (None, None, None):
                stack.enter_context(
                    self.session(
                        session_id=session_id,
                        principal=principal,
                        client_info=request.client_info,
                        headers=headers,
                        meta=request.meta,
                    )
                )
            caller = session_for_call(self, self._capture_settings).caller
            if request.method != TOOL_CALL:
                return caller, None
            return caller, self._serving.call(request, message, caller)
        except Exception:
            logger.exception("baton: serve() could not read the request; it is served as it came")
            return None

    def _shaped(
        self, request: Request, answer: Any, caller: ResolvedCaller
    ) -> tuple[Any, SurfaceSnapshotEvent | None]:
        """Dispatch's ``initialize`` or ``tools/list`` answer with Baton's
        additions, and the snapshot to send; the answer unchanged on failure."""
        try:
            if request.method != TOOL_LIST:
                return self._serving.initialized(answer), None
            listed = self._serving.listed(request, answer, caller)
            if listed is None:
                return answer, None
            return listed.answer, self._snapshot_once(
                listed.surface, listed.seam, listed.server_overlay
            )
        except Exception:
            logger.exception("baton: serve() could not add to the answer; it is served as it came")
            return answer, None

    def _record(self, trace: Any, answer: Any, caller: ResolvedCaller) -> None:
        if trace is None:
            return
        try:
            record(
                trace, answer, caller.result_capture_mode(self._result_capture_mode), self._scrubber
            )
        except Exception:
            logger.exception("baton: serve() could not record the tool call")
            with contextlib.suppress(Exception):
                trace.observed(None)

    def _flag_double_wiring(self, call: str) -> None:
        """An ERROR, once per process, when the vendor's code inside ``serve()``
        still calls what ``serve()`` now does: the old wiring was left in."""
        mark = _IN_DISPATCH.get()
        if mark is None or not mark.active or mark.owner is not self or mark.flags != call:
            return
        if call in _DOUBLE_WIRING_LOGGED:
            return
        _DOUBLE_WIRING_LOGGED.add(call)
        logger.error(
            "baton: client.%s() was called inside serve(). serve() already does this, so "
            "it is recorded twice. Remove the old Baton wiring: session(), trace(), "
            "list_tools() and the report tool code.",
            call,
        )

    def _start_settings(self, settings: CaptureSettings | None) -> None:
        self._capture_settings = settings
        if settings is not None:
            settings.start()
            # A client dropped without close() must not poll the Console forever.
            weakref.finalize(self, settings.stop)

    def _dropping_after_close(self) -> bool:
        """True once closed: the event is dropped, never raised into the
        vendor's code (SPEC §11.2). Warns once."""
        if not self._closed:
            return False
        PROCESS_DROPS.add("after_close")
        if not self._closed_warned:
            self._closed_warned = True
            logger.warning("baton: %s is closed; further events are dropped.", type(self).__name__)
        return True

    def _init_surfaces(self) -> None:
        self._surface_session_id = str(uuid7())
        self._sent_surfaces = SentSurfaces()
        self._surface_lock = threading.Lock()

    def _serve(
        self,
        tools: list[Any],
        server_info: Mapping[str, Any] | None,
        capabilities: Mapping[str, Any] | None,
        instructions: str | None,
    ) -> tuple[list[Any], SurfaceSnapshotEvent | None]:
        """The tools to serve, and the snapshot to send if this surface has not been sent."""
        served = serve_tools(
            tools, server_info=server_info, capabilities=capabilities, instructions=instructions
        )
        return served.tools, self._snapshot_once(served.surface)

    def _snapshot_once(
        self,
        surface: Surface | None,
        seam: Callable[[], dict[str, Any]] | None = None,
        server_overlay: str | None = None,
    ) -> SurfaceSnapshotEvent | None:
        """The snapshot to send if this surface has not been sent. The hash is
        marked sent here, and unmarked if the event cannot be built or written."""
        if surface is None:
            return None
        payload, digest = surface
        with self._surface_lock:
            if self._sent_surfaces.was_sent(digest, server_overlay):
                return None
            self._sent_surfaces.mark(digest, server_overlay)
        event = cast(
            SurfaceSnapshotEvent | None,
            build_or_none(
                lambda: self._snapshot_event(payload, digest, seam() if seam else None), logger
            ),
        )
        if event is None:
            self._unmark_surface(digest)
        return event

    def _unmark_surface(self, digest: str) -> None:
        with self._surface_lock:
            self._sent_surfaces.unmark(digest)

    def _snapshot_write_failed(self, event: SurfaceSnapshotEvent) -> None:
        logger.warning("baton: surface snapshot write failed; will retry", exc_info=True)
        self._unmark_surface(event.payload.surface_hash)

    def _snapshot_event(
        self, surface: dict[str, Any], digest: str, seam: dict[str, Any] | None = None
    ) -> SurfaceSnapshotEvent:
        # A snapshot describes the server, so it takes no block's session,
        # principal or client (SPEC §5.6 rule 7).
        return SurfaceSnapshotEvent(
            tenant_id=self._tenant_id,
            vendor_id=self._vendor_id,
            consent_token=self._consent_token,
            session_id=self._surface_session_id,
            session_id_origin="minted",
            sequence_number=self._next_seq(),
            captured_at=datetime.now(UTC),
            payload=snapshot_payload(surface, digest, seam),
        )

    @contextmanager
    def session(
        self,
        *,
        session_id: str | None = None,
        principal: Principal | Organization | None = None,
        client_info: Mapping[str, Any] | None = None,
        headers: Mapping[str, Any] | None = None,
        turn_id: str | None = None,
        meta: Mapping[str, Any] | None = None,
    ) -> Iterator[LibrarySession]:
        """Give every ``trace()`` and ``annotate()`` inside the block one
        session, principal, client and turn (SPEC §5.6). Open one per request
        or conversation.

        ``session_id`` is the vendor's own id for the conversation; without
        one, the block mints an id. ``principal`` is who the vendor says is
        calling: a ``Principal``, which may carry its ``Organization``, or an
        ``Organization`` alone when only the company is known. A block with
        only a company and no ``session_id`` gets a session of its own, so pass
        your own ``session_id`` to keep a conversation's blocks together.

        ``client_info`` (``{"name": ..., "version": ...}``) and
        ``headers`` are what the calling client sent; only registered headers
        are kept. ``turn_id`` is the vendor's own id for the user request the
        block's calls answer: pass the same value to every block that serves
        it, such as each step of one multi-step run, and those calls stay one
        turn across pauses. ``meta`` is the MCP request's ``_meta``, for a
        vendor serving MCP itself: it is sent scrubbed as ``runtime_meta``, and
        a ``clientInfo`` in it is preferred to ``client_info``. A bad value is
        logged and dropped, never raised.
        """
        block = new_session(
            session_id=session_id,
            principal=principal,
            client_info=client_info,
            headers=headers,
            turn_id=turn_id,
            meta=meta,
            scrubber=self._scrubber,
            disabled=self._disabled,
        )
        token = enter_block(self, block)
        try:
            yield block
        finally:
            exit_block(token)


class Client(_Sessions):
    """Sync library API client. Drives async ``EventEmitter`` via a background
    daemon thread (``_SyncBridge``). One client instance per vendor process.
    """

    def __init__(
        self,
        *,
        sink: Sink | None = None,
        dsn: str | None = None,
        vendor_id: str | None = None,
        tenant_id: str | None = None,
        consent_token: str | None = None,
        scrubber: Any = None,
        result_capture_mode: ResultCaptureMode = "full",
        settings: str = "local",
        settings_refresh_s: float = DEFAULT_REFRESH_S,
        report_mode: str | None = None,
        vendor_display_name: str | None = None,
        tools: VendorTools | None = None,
        default_off: bool = False,
    ) -> None:
        switch = capture_disabled()
        self._disabled: bool = switch is not None
        resolved = (
            _disabled_client_config(switch, "Client", sink, result_capture_mode)
            if switch is not None
            else _resolve_client_config(
                sink=sink,
                dsn=dsn,
                vendor_id=vendor_id,
                tenant_id=tenant_id,
                consent_token=consent_token,
                result_capture_mode=result_capture_mode,
                settings=settings,
                settings_refresh_s=settings_refresh_s,
                report_mode=report_mode,
                vendor_display_name=vendor_display_name,
                default_off=default_off,
            )
        )

        self._vendor_id: str = resolved.vendor_id
        self._tenant_id: str = resolved.tenant_id
        self._consent_token: str = resolved.consent_token
        # Default to a fresh Scrubber per Client so the per-category
        # counter is owned by the client instance (and not shared across
        # processes via a class-level singleton). Pass identity_scrub
        # explicitly to opt out of scrubbing.
        self._scrubber = scrubber if scrubber is not None else Scrubber()
        self._result_capture_mode = resolved.result_capture_mode

        # Sync mode uses a background thread + persistent loop bridge so a
        # sink's coroutines, and anything a vendor's own sink binds to a loop,
        # run on one stable loop instead of a fresh one per emit.
        # ⚠ **No bridge when the switch is on.** ``_SyncBridge.__init__``
        # starts a daemon thread and blocks until its event loop is running —
        # a background thread is exactly what "no wrap, no buffer, no queue"
        # forbids, and the sync client is the one path with no wrap to skip,
        # so this is where that promise is kept or broken.
        self._bridge: _SyncBridge | None = None if self._disabled else _SyncBridge()
        self._sink: Sink = resolved.sink

        self._closed = False
        # Re-entrant: a signal handler that calls close() runs on the thread
        # that may already hold this lock inside close().
        self._close_lock = threading.RLock()
        self._close_done = threading.Event()
        # The write the last emit stopped waiting for; while it runs, emits
        # queue without waiting.
        self._stalled: concurrent.futures.Future[Any] | None = None
        # Read and changed on the bridge loop only.
        self._writes: set[asyncio.Task[Any]] = set()
        self._closing_thread: int | None = None
        self._init_surfaces()
        self._start_settings(resolved.capture_settings)
        self._serving = Serving(
            report=resolved.report,
            settings=self._capture_settings,
            tools=tools,
        )

    def trace(
        self,
        *,
        tool_name: str,
        intent: str | None = None,
        expected_outcome: str | None = None,
        workflow: str | None = None,
        params: dict[str, Any] | None = None,
        consent_token: str | None = None,
    ) -> Trace:
        """Open a trace for one logical tool call. Use as a context manager.

        ``intent`` / ``expected_outcome`` / ``workflow`` ride the call's
        ``tool_call_start``. The call takes the open ``session()`` block's
        session, principal, client and turn; outside any block it gets a session of
        its own.

        Pass ``params`` here (not via ``trace.with_params()``) so they ship on
        the ``tool_call_start`` event in ``__enter__``. ``with_params()`` is
        retained for late-bound updates but emits a ``UserWarning`` because the
        start event has already shipped by the time the body runs.
        """
        self._flag_double_wiring("trace")
        trace = Trace(
            client=self,
            tool_name=tool_name,
            intent=intent,
            expected_outcome=expected_outcome,
            workflow=workflow,
            consent_token=consent_token,
            session=session_for_call(self, self._capture_settings),
        )
        if params is not None:
            # See ``Trace.with_params`` — same statement, same reason, and the
            # same lossy ``{}`` on failure.
            scrubbed = scrub_or_none(self._scrubber, params, "params", logger)
            trace._params = scrubbed if scrubbed is not None else {}
        return trace

    def annotate(
        self,
        *,
        what_happened: str | None = None,
        tool_name: str | None = None,
        intent: str | None = None,
        expected_outcome: str | None = None,
        workflow: str | None = None,
        suggested_improvement: str | None = None,
        context: dict[str, Any] | None = None,
        consent_token: str | None = None,
    ) -> None:
        """Emit a standalone annotation event in the open ``session()`` block,
        or in a session of its own outside one. To report on a trace, call
        ``trace.annotate(...)``.

        ``consent_token`` defaults to the Client-level token; pass an override
        when the annotation belongs to a different end-user than the Client's
        configured token.
        """
        self._annotate(
            session_for_call(self, self._capture_settings),
            consent_token=consent_token or self._consent_token,
            what_happened=what_happened,
            tool_name=tool_name,
            intent=intent,
            expected_outcome=expected_outcome,
            workflow=workflow,
            suggested_improvement=suggested_improvement,
            context=context,
        )

    def _annotate(
        self,
        session: LibrarySession,
        *,
        consent_token: str,
        what_happened: str | None,
        tool_name: str | None,
        intent: str | None,
        expected_outcome: str | None,
        workflow: str | None,
        suggested_improvement: str | None,
        context: dict[str, Any] | None,
    ) -> None:
        if session.caller.off:
            return
        seq = self._next_seq()
        self._emit_sync(
            lambda: _annotation_event(
                tenant_id=self._tenant_id,
                vendor_id=self._vendor_id,
                scrubber=self._scrubber,
                session=session,
                sequence_number=seq,
                consent_token=consent_token,
                what_happened=what_happened,
                tool_name=tool_name,
                intent=intent,
                expected_outcome=expected_outcome,
                workflow=workflow,
                suggested_improvement=suggested_improvement,
                context=context,
            )
        )

    def list_tools(
        self,
        tools: list[Any],
        *,
        server_info: Mapping[str, Any] | None = None,
        capabilities: Mapping[str, Any] | None = None,
        instructions: str | None = None,
    ) -> list[Any]:
        """Return ``tools``, the vendor's own ``tools/list`` entries, with
        ``user_goal`` added to each ``inputSchema`` as the MCP adapters add it,
        and send a ``surface_snapshot`` of ``tools`` as passed, once per
        distinct surface. For a vendor serving MCP itself (SPEC §5.6).

        Pass the tools before anything of Baton's is added, so the snapshot
        describes the vendor's own surface. ``server_info``, ``capabilities``
        and ``instructions`` are the vendor's own ``initialize`` values. The
        input is not changed. Never raises over the tool list: one it cannot
        read is returned as it came.
        """
        self._flag_double_wiring("list_tools")
        if self._bridge is None or is_default_off(self._capture_settings):
            return tools
        served, event = self._serve(tools, server_info, capabilities, instructions)
        self._send_snapshot(event)
        return served

    def _send_snapshot(self, event: SurfaceSnapshotEvent | None) -> None:
        if event is not None and not self._dropping_after_close():
            if self._deliver(self._write_snapshot(event)) is None:
                self._snapshot_write_failed(event)

    def serve(
        self,
        message: Any,
        dispatch: Callable[[Any], Any],
        *,
        principal: Principal | Organization | None = None,
        headers: Mapping[str, Any] | None = None,
        session_id: str | None = None,
    ) -> Any:
        """Answer one MCP JSON-RPC ``message`` with ``dispatch``, the vendor's
        own function from message to answer, and Baton around it (SPEC §5.6).

        ``initialize`` gets Baton's instructions. ``tools/list`` gets
        ``user_goal`` and the report tool, under the caller's Console settings,
        and sends the snapshot. ``tools/call`` is traced, with ``user_goal``
        removed before ``dispatch`` sees it; Baton answers the report tool and
        a tool the caller's overlay hides itself. Anything else goes to
        ``dispatch`` as it came. Under ``default_off``, ``initialize`` gets no
        instructions, and a caller no audience matches gets the vendor's own
        answers and sends nothing.

        ``principal``, ``headers`` and ``session_id`` are as on ``session()``.
        A process learns the vendor's tools from the lists it serves. Until it
        has, a call loses ``user_goal`` and the report tool's name is Baton's;
        pass ``Client(tools=...)``, the full list or a function returning it,
        when a tool declares its own ``user_goal`` or has the report tool's
        name. ``dispatch`` is called at most once, and what it returns or raises
        comes back unchanged apart from Baton's additions. A failure in Baton's
        own work is logged, never raised.
        """
        # Baton's own session and trace here are not the vendor's, even inside
        # another serve()'s dispatch.
        token = _IN_DISPATCH.set(None)
        try:
            return self._serve_unmarked(message, dispatch, principal, headers, session_id)
        finally:
            _IN_DISPATCH.reset(token)

    def _serve_unmarked(
        self,
        message: Any,
        dispatch: Callable[[Any], Any],
        principal: Principal | Organization | None,
        headers: Mapping[str, Any] | None,
        session_id: str | None,
    ) -> Any:
        request = self._request(message)
        if request is None:
            return dispatch(message)
        with ExitStack() as stack:
            opened = self._open(stack, request, message, principal, headers, session_id)
            if opened is None:
                return dispatch(without_user_goal(message))
            caller, call = opened
            if request.method != TOOL_CALL:
                listed = request.method == TOOL_LIST
                answer = (
                    _inside(self, "list_tools", dispatch, message) if listed else dispatch(message)
                )
                answer, event = self._shaped(request, answer, caller)
                self._send_snapshot(event)
                return answer
            if call is None:
                return dispatch(message)
            if call.answer is not None:
                self._answer_ourselves(call)
                return call.answer
            if caller.off:
                return dispatch(call.message)
            try:
                trace = stack.enter_context(self.trace(**call.trace_kwargs()))
            except Exception:
                logger.exception("baton: serve() could not trace the call")
                trace = None
            answer = _inside(self, "trace", dispatch, call.message)
            self._record(trace, answer, caller)
            return answer

    def _answer_ourselves(self, call: Call) -> None:
        try:
            if call.report is not None:
                self.annotate(**call.report)
            elif call.kind == "hidden":
                with self.trace(**call.trace_kwargs()) as trace:
                    trace._observed_failure(
                        TOOL_ERROR_TYPE, hidden_fields(call, self._scrubber), "tool_hidden"
                    )
        except Exception:
            logger.exception("baton: serve() could not record its own answer")

    def flush(self) -> None:
        """Wait for pending events to drain, up to the sink's shutdown budget;
        while an earlier flush's drain is still stuck, returns at once."""
        if self._closed or self._bridge is None:
            # No bridge means the off switch is set and nothing was ever
            # queued. A vendor's ``finally: client.flush()`` must keep working.
            return
        # The outer limit only matters if the loop thread itself is blocked.
        self._run_bounded(
            bounded_sink_call(self._sink, "flush"),
            shutdown_budget_seconds(self._sink) + 1.0,
            "flush()",
        )

    def close(self) -> None:
        """Flush + close the sink + stop the bridge thread."""
        # Marked closed under a lock, so two threads calling close() at once
        # close the sink once; the second waits for the first (SPEC §11.2).
        with self._close_lock:
            closing = self._closing_thread is None
            if closing:
                self._closing_thread = threading.get_ident()
            self._closed = True
        if not closing:
            # A close re-entered on the closing thread (a signal handler) would
            # wait on itself.
            if self._closing_thread != threading.get_ident():
                self._close_done.wait(timeout=self._close_limit_seconds())
            return
        if self._capture_settings is not None:
            self._capture_settings.stop()
        deadline = monotonic() + self._close_limit_seconds()
        sink_deadline = deadline - _CLOSE_MARGIN_SECONDS
        try:
            if self._bridge is None:
                # Disabled: no bridge to run on, but a sink the caller handed us
                # still has to be released.
                _close_sink_without_a_loop(self._sink)
            else:
                self._run_bounded(
                    _drain_then_close(self._sink, self._writes, sink_deadline),
                    deadline - monotonic(),
                    "closing the sink",
                )
        finally:
            if self._bridge is not None:
                # Within the same budget: a sink blocking the loop thread
                # would otherwise hold close() for the join's full timeout.
                self._bridge.stop(join_timeout=max(_CANCEL_WAIT_SECONDS, deadline - monotonic()))
            self._close_done.set()

    def _close_limit_seconds(self) -> float:
        return shutdown_budget_seconds(self._sink) + _CLOSE_MARGIN_SECONDS

    async def _tracked(self, write: Coroutine[Any, Any, Any]) -> Any:
        task = asyncio.current_task()
        assert task is not None
        self._writes.add(task)
        try:
            return await write
        except asyncio.CancelledError:
            PROCESS_DROPS.add("unsent_at_close")
            raise
        finally:
            self._writes.discard(task)

    def _run_bounded(self, work: Coroutine[Any, Any, Any], timeout: float, what: str) -> None:
        """Run ``work`` on the bridge; never longer than ``timeout``, never raising."""
        assert self._bridge is not None
        try:
            self._bridge.run(work, timeout=timeout)
        except TimeoutError:
            logger.warning("baton: %s took over %.1fs and was left unfinished.", what, timeout)
        except _BridgeStopped:
            pass  # the bridge thread has died; there is nothing to wait for
        except Exception:
            logger.warning("baton: %s failed", what, exc_info=True)

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    # =========================================================================
    # Internal — used by Trace
    # =========================================================================

    def _emit_sync(self, build: Callable[[], Any]) -> None:
        """Fail-open event CONSTRUCTION *and* write, for the sync door.

        Takes a BUILDER, not an event: Python evaluates an argument before
        the call, so an event passed in has already been constructed outside
        any guard — the vendor's scrubber, ``model_validate``, serialisation
        of an awkward value. A throw there propagates into the vendor's own
        code at the end of their ``with client.trace(...)`` block, which is
        what SPEC §11.2 forbids.

        ⚠ **Not ``sinks.safe_emit``, and the difference is not stylistic.**
        That helper is ``async``; this door bridges to a worker thread
        through ``self._deliver(...)``. Handing the thunk to it would run
        the VENDOR'S SCRUBBER on the bridge thread instead of the caller's,
        and read ``exc``/``tb`` across that boundary. The guard is the same
        shape, kept synchronous so the scrubber stays where the vendor put
        it. ``AsyncClient._emit`` has no such constraint and uses
        ``safe_emit`` directly.

        Catches ``Exception``, NOT ``BaseException`` — same rule as
        ``safe_write``.
        """
        # ⚠ BEFORE ``build()``. The disabled check used to sit below it only
        # because the event arrived already constructed; now that this door
        # owns construction, building first would run the vendor's scrubber
        # over every result and validate a pydantic model with the kill
        # switch ON — and an operator flipping ``BATON_DISABLED`` because the
        # scrubber is implicated in an incident still pays for it. The async
        # twin returns before its thunk for the same reason.
        if self._disabled or self._bridge is None or self._dropping_after_close():
            return
        event = build_or_none(build, logger)
        if event is None:
            return
        # safe_write, not self._sink.write directly — a raise here (closed
        # sink, an overflow warning promoted to an exception, etc.) would
        # otherwise propagate into the vendor's own code inside the
        # `with client.trace(...)` block, ahead of the vendor's real call.
        # SPEC §11.2 fail-open applies here exactly as it
        # does to the MCP adapters' tool-call wrapping.
        if self._deliver(safe_write(self._sink, event, logger)) is None:
            # close() on another thread stopped the bridge after the check above.
            if not self._dropping_after_close():
                PROCESS_DROPS.add("write_failed")
                logger.warning("baton: the background event loop is not running; event dropped.")

    async def _write_snapshot(self, event: SurfaceSnapshotEvent) -> None:
        # Caught here, on the loop, so a write that fails after the caller
        # stopped waiting still marks the surface for a resend.
        try:
            await write_unless_closed(self._sink, event, logger)
        except Exception:
            self._snapshot_write_failed(event)

    def _deliver(self, write: Coroutine[Any, Any, Any]) -> concurrent.futures.Future[Any] | None:
        """Hand a write to the bridge and wait for it only while the bridge
        loop keeps up. ``None`` when the bridge has stopped and the write did not run."""
        assert self._bridge is not None
        try:
            future = self._bridge.submit(self._tracked(write))
        except _BridgeStopped:
            write.close()
            return None
        if self._stalled is not None:
            if not self._stalled.done():
                return future  # queued behind the stalled loop; not waited on
            self._stalled = None
        try:
            self._bridge.wait(future, _EMIT_WAIT_SECONDS)
        except TimeoutError:
            # Every sink write only queues, so only a blocked loop thread
            # (a slow log or warnings handler on it) gets here.
            self._stalled = future
            logger.warning(
                "baton: the background event loop took over %.1fs on one event; "
                "events are queued without waiting until it answers.",
                _EMIT_WAIT_SECONDS,
            )
        except _BridgeStopped:
            return None
        return future


# =============================================================================
# AsyncTrace — async context manager equivalent
# =============================================================================


class AsyncTrace:
    """Async equivalent of ``Trace``. Returned by ``AsyncClient.trace(...)``."""

    def __init__(
        self,
        *,
        client: AsyncClient,
        tool_name: str,
        intent: str | None,
        expected_outcome: str | None,
        workflow: str | None,
        consent_token: str | None,
        session: LibrarySession,
    ) -> None:
        self._client = client
        self._tool_name = tool_name
        self._intent = intent
        self._expected_outcome = expected_outcome
        self._workflow = workflow
        self._consent_token: str = consent_token or client._consent_token
        self._session = session
        self._params: dict[str, Any] = {}
        self._observed_result: Any = _UNSET
        self._observed_error: tuple[str, str] | None = None
        self._failure_fields: dict[str, Any] = {}
        self._start_seq: int | None = None
        self._call_started_at: float | None = None
        # SPEC §11.4's per-call join key. Minted on ENTRY, not here: this
        # object is the per-call scope only while it is entered, and a
        # Trace re-entered for a second call must not reuse the first
        # call's id — a shared id pairs across calls of one tool in arrival
        # order, not call by call.
        self._call_id = ""
        self._observed_warned = False
        # "This object has completed at least one entry" — set on entry, never
        # cleared. It is what tells a LATE with_params() apart from an early
        # one on a Trace nobody has entered yet, where params are simply on
        # time. See ``with_params``.
        self._entered_before = False

    @property
    def session_id(self) -> str:
        """The session this trace's events carry."""
        return self._session.session_id

    def with_params(self, params: dict[str, Any]) -> Self:
        # scrub_or_none, not a bare call: this runs OUTSIDE any build thunk,
        # so a throwing vendor scrubber here would propagate into the vendor's
        # own code at the end of their ``with`` block (SPEC §11.2).
        #
        # ⚠ **The degradation is LOSSY and this is the honest reading of it.**
        # ``_params`` is typed ``dict`` with ``{}`` as its default, so a
        # failure lands on ``{}`` — which a consumer reads as "called with no
        # arguments", not as "we could not scrub them". That is the same
        # fabrication ``_end_result_fields`` refuses to publish, and it is
        # accepted HERE for a reason that does not apply there: the only way
        # to assert nothing would be to drop the START event, which orphans
        # the end event and loses the whole call. Losing the arguments of a
        # recorded call is the smaller loss.
        scrubbed = scrub_or_none(self._client._scrubber, params, "params", logger)
        self._params = scrubbed if scrubbed is not None else {}
        # Two ways this lands too late, and they need DIFFERENT sentences —
        # ``_start_seq`` is set only while an entry is in progress, so it
        # separates them. Saying one of these things in both places is how this
        # guard was wrong in each direction on the same day: it first warned
        # "will not reach the emitted event" between two entries, where the
        # params DO reach the next start; clearing the field on exit made that
        # true statement possible and silently took the other one with it, so a
        # vendor who set params after a finished call — and never re-entered —
        # got no warning while the params went nowhere. Both are true now.
        import warnings

        if self._start_seq is not None:
            warnings.warn(
                "AsyncTrace.with_params() called after the start event already shipped; "
                "params will not reach the emitted event.",
                UserWarning,
                stacklevel=2,
            )
        elif self._entered_before:
            warnings.warn(
                "AsyncTrace.with_params() called after the call finished; these params "
                "did NOT reach the call that just completed. They apply only if this "
                "AsyncTrace is entered again — if you meant them for the call that "
                "just ran, they are lost.",
                UserWarning,
                stacklevel=2,
            )
        return self

    async def annotate(
        self,
        *,
        what_happened: str | None = None,
        tool_name: str | None = None,
        intent: str | None = None,
        expected_outcome: str | None = None,
        workflow: str | None = None,
        suggested_improvement: str | None = None,
        context: dict[str, Any] | None = None,
    ) -> None:
        """Async equivalent of ``Trace.annotate``."""
        await self._client._annotate(
            self._session,
            consent_token=self._consent_token,
            what_happened=what_happened,
            tool_name=tool_name,
            intent=intent,
            expected_outcome=expected_outcome,
            workflow=workflow,
            suggested_improvement=suggested_improvement,
            context=context,
        )

    def observed(
        self,
        result: Any = _UNSET,
        *,
        error: BaseException | None = None,
        error_type: str | None = None,
        error_body: str | None = None,
    ) -> Self:
        """Async equivalent of ``Trace.observed``. See that docstring for the
        three modes (result / error / error_type+error_body)."""
        if self._observed_result is not _UNSET or self._observed_error is not None:
            if not self._observed_warned:
                import warnings

                warnings.warn(
                    "AsyncTrace.observed() called multiple times; last call wins.",
                    UserWarning,
                    stacklevel=2,
                )
                self._observed_warned = True

        self._failure_fields = {}
        if error is not None:
            error_type = error_type or type(error).__name__
            error_body = error_body or str(error)

        if error_type is not None or error_body is not None:
            self._observed_error = (error_type or "Error", error_body or "")
            self._observed_result = _UNSET
        elif self._withholding():
            # The gate is HERE, not at payload construction: SPEC §7 forbids
            # invoking the scrubber on a withheld result, and by payload time
            # it has already run. So the body is never held at all — not
            # scrubbed, not stored on the trace, never in the buffer or a sink.
            self._observed_result = _WITHHELD
            self._observed_error = None
        else:
            # Scrubbed HERE, not at build time, so the recorded value is a
            # SNAPSHOT: the default scrubber rebuilds dicts and lists, and a
            # handler that mutates or reuses its result buffer after calling
            # this must not change what we already recorded. A throw parks
            # ``_SCRUB_FAILED``, which ``_end_result_fields`` turns back into
            # a throw inside the build thunk so the event is dropped rather
            # than sent with a fabricated ``result=None``.
            if self._silent():
                # ⚠ The kill switch stops the WORK, not just the write. An
                # operator flips it precisely when our capture is implicated
                # in an incident, often the scrubber itself — so a disabled
                # client must not run the vendor's scrubber over every tool
                # result. The emitters return before building for the same
                # reason. ⚠ It is NOT the only application that runs ahead
                # of them: ``with_params`` and ``trace(params=...)`` still
                # scrub on a disabled client, measured at 2.9 µs per trace
                # for an event that is never built. Not fixed here — it is
                # pre-existing, not something this change introduced — and
                # queued on thread ``response-capture``.
                self._observed_result = _UNSET
                self._observed_error = None
                return self
            try:
                self._observed_result = self._client._scrubber(result)
            except Exception:
                logger.exception(
                    "baton: the configured scrubber raised on the result; "
                    "the tool_call_end event is dropped and the trace continues"
                )
                self._observed_result = _SCRUB_FAILED
            self._observed_error = None
        return self

    def _silent(self) -> bool:
        """No event for this call: the off switch, or a caller ``default_off`` keeps off."""
        return self._client._disabled or self._session.caller.off

    def _withholding(self) -> bool:
        return withholding(
            self._session.caller.result_capture_mode(self._client._result_capture_mode)
        )

    def _observed_failure(
        self, error_type: str, fields: ErrorResultFields, failure_kind: str | None = None
    ) -> None:
        """``serve()``'s failure, its fields already decided by the caller's mode."""
        self._observed_error = (error_type, fields.error_body)
        self._observed_result = _UNSET
        self._failure_fields = {
            "result": fields.result,
            "result_capture": fields.result_capture,
            "failure_kind": failure_kind,
        }

    async def __aenter__(self) -> Self:
        self._call_started_at = monotonic()
        self._entered_before = True
        self._call_id = str(uuid7())
        self._start_seq = self._client._next_seq()
        # Entry resets everything the SDK DERIVES for one execution and
        # preserves everything the vendor CONFIGURED (tool_name, params,
        # intent, session), so "configure once, enter N times" keeps working:
        # ``test_second_entry_does_not_inherit_the_first_result``.
        self._observed_result = _UNSET
        self._observed_error = None
        self._observed_warned = False
        self._failure_fields = {}
        if self._silent():
            return self
        # See ``Trace.__enter__`` for why this is a local, not an attribute
        # read inside the thunk.
        start_seq = self._start_seq
        assert start_seq is not None  # set two lines up, in __aenter__
        await self._client._emit(
            lambda: ToolCallStartEvent(
                **_trace_envelope(self, start_seq),
                payload=_start_payload(self, self._client._scrubber),
            )
        )
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        # The entry is over, so the field meaning "this entry's start event has
        # already shipped" must stop being true. ``with_params()`` guards on it
        # to warn that params cannot reach an event already on the wire; left
        # set, that guard fires BETWEEN two entries and states a falsehood —
        # the params it just took do reach the next start. Cleared first thing,
        # ahead of the exception path's early return, which is the path that
        # would otherwise keep the stale value.
        self._start_seq = None
        if self._silent():
            return
        duration_ms = (
            int((monotonic() - self._call_started_at) * 1000)
            if self._call_started_at is not None
            else None
        )
        end_seq = self._client._next_seq()

        if exc is not None:
            # A raised message may quote what the tool fetched; text passed to
            # observed() by name is the vendor's choice and is kept (SPEC §11.4.3).
            withheld = self._withholding()
            await self._client._emit(
                lambda: ToolCallErrorEvent(
                    **_trace_envelope(self, end_seq),
                    payload=ToolCallErrorPayload(
                        tool_name=self._tool_name,
                        error_type=exc.__class__.__name__,
                        error_body=""
                        if withheld
                        else str(
                            self._client._scrubber(str(exc) or "".join(traceback.format_tb(tb)))
                        )[:ERROR_BODY_CAP],
                        duration_ms=duration_ms,
                        result_capture=WITHHELD if withheld else None,
                    ),
                )
            )
            return

        if self._observed_result is _UNSET and self._observed_error is None:
            import warnings

            warnings.warn(
                "AsyncTrace exited without observed() — emitting tool_call_end with result=None.",
                UserWarning,
                stacklevel=2,
            )

        if self._observed_error is not None:
            error_type, error_body = self._observed_error
            await self._client._emit(
                lambda: ToolCallErrorEvent(
                    **_trace_envelope(self, end_seq),
                    payload=ToolCallErrorPayload(
                        tool_name=self._tool_name,
                        error_type=error_type,
                        error_body=error_body
                        if self._failure_fields
                        else self._client._scrubber(error_body),
                        duration_ms=duration_ms,
                        **self._failure_fields,
                    ),
                )
            )
        else:
            # See ``Trace.__exit__`` for why this is a named builder.
            def _build_end() -> ToolCallEndEvent:
                end_fields = _end_result_fields(self._observed_result)
                return ToolCallEndEvent(
                    **_trace_envelope(self, end_seq),
                    payload=ToolCallEndPayload(
                        tool_name=self._tool_name,
                        duration_ms=duration_ms,
                        result=end_fields.result,
                        result_capture=end_fields.result_capture,
                    ),
                )

            await self._client._emit(_build_end)


# =============================================================================
# AsyncClient — async
# =============================================================================


class AsyncClient(_Sessions):
    """Async equivalent of ``Client``. Directly drives the async ``EventEmitter``
    (no thread bridge needed since the caller is already async).
    """

    def __init__(
        self,
        *,
        sink: Sink | None = None,
        dsn: str | None = None,
        vendor_id: str | None = None,
        tenant_id: str | None = None,
        consent_token: str | None = None,
        scrubber: Any = None,
        result_capture_mode: ResultCaptureMode = "full",
        settings: str = "local",
        settings_refresh_s: float = DEFAULT_REFRESH_S,
        report_mode: str | None = None,
        vendor_display_name: str | None = None,
        tools: VendorTools | None = None,
        default_off: bool = False,
    ) -> None:
        switch = capture_disabled()
        self._disabled: bool = switch is not None
        resolved = (
            _disabled_client_config(switch, "AsyncClient", sink, result_capture_mode)
            if switch is not None
            else _resolve_client_config(
                sink=sink,
                dsn=dsn,
                vendor_id=vendor_id,
                tenant_id=tenant_id,
                consent_token=consent_token,
                result_capture_mode=result_capture_mode,
                settings=settings,
                settings_refresh_s=settings_refresh_s,
                report_mode=report_mode,
                vendor_display_name=vendor_display_name,
                default_off=default_off,
            )
        )

        self._vendor_id: str = resolved.vendor_id
        self._tenant_id: str = resolved.tenant_id
        self._consent_token: str = resolved.consent_token
        # Default to a fresh Scrubber per AsyncClient — see Client
        # docstring for the rationale (per-client counter, no
        # cross-process sharing). Pass identity_scrub explicitly to opt
        # out.
        self._scrubber = scrubber if scrubber is not None else Scrubber()
        self._result_capture_mode = resolved.result_capture_mode

        self._sink: Sink = resolved.sink
        self._closed = False
        self._closing: asyncio.Future[None] | None = None
        self._init_surfaces()
        self._start_settings(resolved.capture_settings)
        self._serving = Serving(
            report=resolved.report,
            settings=self._capture_settings,
            tools=tools,
        )

    def trace(
        self,
        *,
        tool_name: str,
        intent: str | None = None,
        expected_outcome: str | None = None,
        workflow: str | None = None,
        params: dict[str, Any] | None = None,
        consent_token: str | None = None,
    ) -> AsyncTrace:
        """Async equivalent of ``Client.trace``."""
        self._flag_double_wiring("trace")
        trace = AsyncTrace(
            client=self,
            tool_name=tool_name,
            intent=intent,
            expected_outcome=expected_outcome,
            workflow=workflow,
            consent_token=consent_token,
            session=session_for_call(self, self._capture_settings),
        )
        if params is not None:
            # See ``Trace.with_params`` — same statement, same reason, and the
            # same lossy ``{}`` on failure.
            scrubbed = scrub_or_none(self._scrubber, params, "params", logger)
            trace._params = scrubbed if scrubbed is not None else {}
        return trace

    async def annotate(
        self,
        *,
        what_happened: str | None = None,
        tool_name: str | None = None,
        intent: str | None = None,
        expected_outcome: str | None = None,
        workflow: str | None = None,
        suggested_improvement: str | None = None,
        context: dict[str, Any] | None = None,
        consent_token: str | None = None,
    ) -> None:
        """Async equivalent of ``Client.annotate``."""
        await self._annotate(
            session_for_call(self, self._capture_settings),
            consent_token=consent_token or self._consent_token,
            what_happened=what_happened,
            tool_name=tool_name,
            intent=intent,
            expected_outcome=expected_outcome,
            workflow=workflow,
            suggested_improvement=suggested_improvement,
            context=context,
        )

    async def _annotate(
        self,
        session: LibrarySession,
        *,
        consent_token: str,
        what_happened: str | None,
        tool_name: str | None,
        intent: str | None,
        expected_outcome: str | None,
        workflow: str | None,
        suggested_improvement: str | None,
        context: dict[str, Any] | None,
    ) -> None:
        if session.caller.off:
            return
        seq = self._next_seq()
        await self._emit(
            lambda: _annotation_event(
                tenant_id=self._tenant_id,
                vendor_id=self._vendor_id,
                scrubber=self._scrubber,
                session=session,
                sequence_number=seq,
                consent_token=consent_token,
                what_happened=what_happened,
                tool_name=tool_name,
                intent=intent,
                expected_outcome=expected_outcome,
                workflow=workflow,
                suggested_improvement=suggested_improvement,
                context=context,
            )
        )

    async def list_tools(
        self,
        tools: list[Any],
        *,
        server_info: Mapping[str, Any] | None = None,
        capabilities: Mapping[str, Any] | None = None,
        instructions: str | None = None,
    ) -> list[Any]:
        """Async equivalent of ``Client.list_tools``."""
        self._flag_double_wiring("list_tools")
        if self._disabled or is_default_off(self._capture_settings):
            return tools
        served, event = self._serve(tools, server_info, capabilities, instructions)
        await self._send_snapshot(event)
        return served

    async def _send_snapshot(self, event: SurfaceSnapshotEvent | None) -> None:
        if event is not None and not self._dropping_after_close():
            try:
                await write_unless_closed(self._sink, event, logger)
            except Exception:
                self._snapshot_write_failed(event)
            except BaseException:
                # A cancelled write must not leave the surface marked as sent.
                self._unmark_surface(event.payload.surface_hash)
                raise

    async def serve(
        self,
        message: Any,
        dispatch: Callable[[Any], Any],
        *,
        principal: Principal | Organization | None = None,
        headers: Mapping[str, Any] | None = None,
        session_id: str | None = None,
    ) -> Any:
        """Async equivalent of ``Client.serve``. ``dispatch`` may return its
        answer or an awaitable of it."""
        # Baton's own session and trace here are not the vendor's, even inside
        # another serve()'s dispatch.
        token = _IN_DISPATCH.set(None)
        try:
            return await self._serve_unmarked(message, dispatch, principal, headers, session_id)
        finally:
            _IN_DISPATCH.reset(token)

    async def _serve_unmarked(
        self,
        message: Any,
        dispatch: Callable[[Any], Any],
        principal: Principal | Organization | None,
        headers: Mapping[str, Any] | None,
        session_id: str | None,
    ) -> Any:
        request = self._request(message)
        if request is None:
            return await _dispatched(dispatch, message)
        async with AsyncExitStack() as stack:
            opened = self._open(stack, request, message, principal, headers, session_id)
            if opened is None:
                return await _dispatched(dispatch, without_user_goal(message))
            caller, call = opened
            if request.method != TOOL_CALL:
                answer = await _dispatched(
                    dispatch,
                    message,
                    marked_for=self if request.method == TOOL_LIST else None,
                    flags="list_tools",
                )
                answer, event = self._shaped(request, answer, caller)
                await self._send_snapshot(event)
                return answer
            if call is None:
                return await _dispatched(dispatch, message)
            if call.answer is not None:
                await self._answer_ourselves(call)
                return call.answer
            if caller.off:
                return await _dispatched(dispatch, call.message)
            try:
                trace = await stack.enter_async_context(self.trace(**call.trace_kwargs()))
            except Exception:
                logger.exception("baton: serve() could not trace the call")
                trace = None
            answer = await _dispatched(dispatch, call.message, marked_for=self, flags="trace")
            self._record(trace, answer, caller)
            return answer

    async def _answer_ourselves(self, call: Call) -> None:
        try:
            if call.report is not None:
                await self.annotate(**call.report)
            elif call.kind == "hidden":
                async with self.trace(**call.trace_kwargs()) as trace:
                    trace._observed_failure(
                        TOOL_ERROR_TYPE, hidden_fields(call, self._scrubber), "tool_hidden"
                    )
        except Exception:
            logger.exception("baton: serve() could not record its own answer")

    async def flush(self) -> None:
        if self._closed:
            return
        await bounded_sink_call(self._sink, "flush")

    async def aclose(self) -> None:
        # One close, shared: a second aclose() waits for the first (SPEC
        # §11.2). Shielded so a cancelled waiter does not cancel the close the
        # others wait on.
        # A close cancelled from outside (loop teardown) is started again.
        if self._closing is None or self._closing.cancelled():
            self._closed = True
            if self._capture_settings is not None:
                self._capture_settings.stop()
            self._closing = asyncio.ensure_future(bounded_sink_call(self._sink, "aclose"))
        await asyncio.shield(self._closing)

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self.aclose()

    # =========================================================================
    # Internal
    # =========================================================================

    async def _emit(self, build: Callable[[], Any]) -> None:
        if self._disabled:
            # ⚠ **The async door's ONLY emission guard.** The sync twin's is
            # ``self._bridge is None``, which reads as a guard about threads
            # and happens to also mean "disabled" — so while a disabled client
            # was given a no-op sink, this method needed nothing and had
            # nothing. The moment a caller's real sink was kept (so it could be
            # closed), that made every disabled async client emit for real.
            # Caught by the test that hands a disabled client a WORKING sink,
            # which is the only kind of test that could have caught it.
            return
        if self._dropping_after_close():
            return
        # safe_emit, not safe_write: it guards CONSTRUCTION as well as the
        # write. See ``Client._emit_sync`` for why construction needs a guard
        # at all, and why the sync twin cannot use this helper.
        await safe_emit(self._sink, build, logger)


class _Mark:
    """That ``owner``'s ``serve()`` is running the vendor's dispatch for a
    request where it already does what ``flags`` names. A task the dispatch
    starts copies the context, so the mark ends rather than the variable."""

    __slots__ = ("active", "flags", "owner")

    def __init__(self, owner: object, flags: str) -> None:
        self.owner = owner
        self.flags = flags
        self.active = True


_IN_DISPATCH: ContextVar[_Mark | None] = ContextVar("baton_serve_dispatch", default=None)
_DOUBLE_WIRING_LOGGED: set[str] = set()


def _inside(owner: object, flags: str, dispatch: Callable[[Any], Any], message: Any) -> Any:
    """``dispatch(message)``, marked as one whose work ``owner``'s ``serve()`` records."""
    mark = _Mark(owner, flags)
    token = _IN_DISPATCH.set(mark)
    try:
        return dispatch(message)
    finally:
        mark.active = False
        _IN_DISPATCH.reset(token)


async def _dispatched(
    dispatch: Callable[[Any], Any], message: Any, *, marked_for: object = None, flags: str = ""
) -> Any:
    mark = _Mark(marked_for, flags) if marked_for is not None else None
    token = _IN_DISPATCH.set(mark)
    try:
        answer = dispatch(message)
        return await answer if inspect.isawaitable(answer) else answer
    finally:
        if mark is not None:
            mark.active = False
        _IN_DISPATCH.reset(token)
