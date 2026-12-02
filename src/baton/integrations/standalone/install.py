"""``install_baton`` — the vendor's MCP integration entry point.

Wires together a ``Sink``, the ``BatonMiddleware``, the tool list capture, and,
under ``report_mode="on"``, the vendor-namespaced annotation tool. Vendor calls this once after constructing their FastMCP
server; everything downstream (event capture, sink-specific egress, dispatch
back at the destination) is handled by the SDK.

```python
from fastmcp import FastMCP
from baton.integrations.standalone import install_baton, VendorConfig
from baton.sinks import StdoutSink

mcp = FastMCP("your-vendor-mcp")
handle = install_baton(mcp, VendorConfig(
    vendor_id="your-vendor",
    vendor_display_name="Your Vendor",
    sink=StdoutSink(),  # or FileSink / HttpSink / MultiSink
))
```

If ``sink`` is omitted and ``vendor_id`` is set, it defaults to ``StdoutSink()``,
which writes one JSON envelope per line to stderr. Swap in ``HttpSink(...)``
when you're ready to ship events to a collector. With no dsn, no ``vendor_id``,
no ``tenant_id`` and no sink, install adds nothing and logs a warning.

Returns a ``BatonHandle`` exposing ``flush()`` + ``aclose()`` for graceful
shutdown.

The whole install, for a server that SHIPS — one value from ``/account``
carrying the ingest host, the workspace, the server and the key::

    from baton import install_baton

    install_baton(mcp, dsn="https://baton_pk_...@ingest.example.com/ten_.../acme")

That form exists because a distributable server runs on every user's machine:
five environment variables cannot ship with it, so a key that has to arrive
that way means events that never arrive at all. ``VendorConfig`` stays the door
for everything else — a scrubber, injection modes, identity options — and takes
a ``dsn=`` field of its own so the two combine.

**The off switch.** Setting ``BATON_DISABLED=1`` in the
environment makes this function install NOTHING and raise nothing: no
middleware, no wrapped tools, no annotation tool on the surface, no
added instructions, no sink. The server behaves exactly as it would without
this call. See ``baton._optout``.

"""

from __future__ import annotations

import logging
from typing import Any

from fastmcp import FastMCP
from fastmcp.server.context import Context

from baton._capture_settings import is_default_off
from baton._optout import capture_disabled
from baton.integrations._annotation_name import (
    InstallText,
    mark_report_tool,
    resolve_install_text,
    without_clashing_report,
)
from baton.integrations._client_observed import meta_to_dict
from baton.integrations._config import (
    VendorConfig,
)
from baton.integrations._handle import BatonHandle, disabled_handle, unconfigured_handle
from baton.integrations._lifecycle import (
    CallSeam,
    CapturedRequest,
    PrivateTool,
    install_lifecycle_capture,
    warn_if_seam_missing,
)
from baton.integrations._llm_text import drop_subagent_clause, write_ours
from baton.integrations._per_caller import per_caller_surface
from baton.integrations._shared import Shared, check_config, install_one, server_session
from baton.integrations._surface import build_server_meta
from baton.integrations.official._registry import get_tool_manager, get_tool_registry
from baton.integrations.standalone import _auth
from baton.integrations.standalone._session import (
    extract_headers,
    observe_transport,
    resolve_call_session,
)
from baton.integrations.standalone.annotation import register_annotation_tool
from baton.integrations.standalone.middleware import BatonMiddleware

logger = logging.getLogger(__name__)


def _require_fastmcp_server(mcp: Any) -> None:
    """Refuse a server this adapter can't install into, BEFORE it mutates one.

    Mirror of ``baton.integrations.official._compat.require_high_level_server``, for
    the mirror-image failure. Install below captures a surface snapshot, then
    WRITES server instructions, and only then calls ``add_middleware``. Handed
    the official mcp SDK's server **on mcp 1.x**, the first two steps succeed —
    ``_mcp_server`` is there, and the read-only-property fallback writes the
    instructions straight to it — so install died at ``add_middleware`` on a
    server already advertising an annotation tool that was never registered.
    A half-install, not a refusal. (On mcp 2.x the same object failed earlier
    and more honestly: the backing was renamed ``_lowlevel_server``, which this
    adapter does not route through a compat shim, so the instructions write
    itself raised and nothing was mutated. The guard makes both cases the same
    clean refusal.)

    ``add_middleware`` is the seam: it is what this adapter cannot work without
    and what actually failed. Duck-typed rather than ``isinstance(mcp,
    FastMCP)`` — the mcp adapter is duck-typed on the same reasoning, and a
    vendor proxy that forwards the API should still install.

    An ``mcp.*`` object is only sent to the sibling adapter if that adapter can
    actually take it, which is why the tool registry is probed here too. A bare
    low-level ``mcp.server.Server`` is also an ``mcp.*`` object and the sibling
    guard refuses it — pointing there would be a round trip ending in a second
    refusal, the wrong-advice failure this whole area exists to remove.
    """
    if callable(getattr(mcp, "add_middleware", None)):
        return

    if type(mcp).__module__.split(".")[0] == "mcp":
        try:
            registry = get_tool_manager(mcp)
        except AttributeError:
            registry = None
        if registry is None:
            raise TypeError(
                "baton: this looks like the official mcp SDK's low-level "
                "``mcp.server.Server`` — the API the reference servers (git, "
                "time, fetch) are written against. Neither adapter supports it "
                "yet: this one captures on the standalone ``fastmcp`` "
                "library's middleware chain, and "
                "``baton.integrations.official.install_baton`` captures on the "
                "high-level server's tool registry, which a low-level Server "
                "has none of."
            )
        raise TypeError(
            "baton: this is the official mcp SDK's high-level server, but "
            "``baton.integrations.standalone.install_baton`` adapts the "
            "standalone ``fastmcp`` library — different library, different "
            "hook mechanism (middleware vs. tool-handler wrapping). Use "
            "``baton.integrations.official.install_baton`` instead; same signature, "
            "same VendorConfig."
        )
    raise TypeError(
        "baton: install_baton needs the standalone ``fastmcp`` library's "
        "FastMCP, and this object has no ``add_middleware`` — the middleware "
        "chain is the seam this adapter captures on. If this IS a fastmcp "
        "FastMCP, then it is a version problem: pin fastmcp>=2.14,<5."
    )


# The server check ``baton.create_baton``'s ``wrap`` runs, as install does.
require_server = _require_fastmcp_server


def _set_instructions(mcp: Any, instructions: str | None) -> None:
    # ``instructions`` is a read-only property on FastMCP >=1.10; the backing
    # MCPServer attribute is the fallback.
    try:
        mcp.instructions = instructions
    except AttributeError:
        mcp._mcp_server.instructions = instructions


# What ``baton.create_baton``'s ``wrap`` restores when an install fails partway.
set_instructions = _set_instructions


def install_baton(
    mcp: FastMCP,
    config: VendorConfig | None = None,
    *,
    dsn: str | None = None,
) -> BatonHandle:
    """Install Baton into a FastMCP server. See module docstring for usage."""
    # ⚠ **FIRST — ahead of the server-shape guard, the config build and every
    # validation below.** Off means install nothing and never throw, so this
    # cannot sit after a check that raises: a switch that can still abort a
    # vendor's boot is worse than no switch. It also has to precede
    # ``build_config``, which would otherwise construct an ``HttpSink`` (and
    # its connection pool) from a dsn for a capture that is not going to happen.
    switch = capture_disabled()
    if switch is not None:
        return disabled_handle(
            switch,
            "install_baton (standalone fastmcp adapter)",
            config.sink if config is not None else None,
        )

    # FIRST, before any validation or mutation: everything below assumes this
    # library's FastMCP, and the failure downstream is both late and
    # uninformative — the surface capture and the instructions write both
    # succeed on the official SDK's server, and only ``add_middleware`` finally
    # dies, on a server Baton has already modified.
    _require_fastmcp_server(mcp)
    checked = check_config(config, dsn)
    text = resolve_install_text(mcp, checked.config, display_name_given=checked.display_name_given)
    # Every setting is checked; from here on the install builds a sink and changes the server.
    if checked.unconfigured:
        return unconfigured_handle("install_baton (standalone fastmcp adapter)")

    return install_one(attach, mcp, checked, text)


def attach(mcp: FastMCP, config: VendorConfig, text: InstallText, shared: Shared) -> BatonHandle:
    """Install into one server with state its siblings share (``baton.create_baton``)."""
    scrubber, tenant_id, sink = shared.scrubber, shared.tenant_id, shared.sink
    counter, fallback_session_id = server_session(shared)
    text = without_clashing_report(mcp, text, lambda name: _has_own_tool(mcp, name), shared.warned)
    annotation_tool_name = text.names.annotation_tool_name if text.names else ""

    # Captured BEFORE any Baton mutation below — the vendor-true baseline the
    # surface-snapshot hash is authored against. See integrations._surface.
    # Best-effort: unlike the instructions write below (load-bearing), a
    # capture failure here must not block install — the vendor's server
    # still needs to start even on a future fastmcp layout that drops or
    # renames the private ``_mcp_server`` attribute. Degrades to an empty
    # server_meta (surface_snapshot's server_info/capabilities/instructions
    # come through as null; tool capture is unaffected).
    try:
        server_meta = build_server_meta(mcp._mcp_server)
    except AttributeError:
        logger.exception("baton: surface-snapshot server_meta capture failed at install")
        server_meta = {}

    # Server instructions — load-bearing on instruction-aware runtimes.
    default_off = is_default_off(shared.capture_settings)
    if not default_off:
        write_ours(mcp, text.instructions, _set_instructions, shared.warned)
    per_caller = per_caller_surface(mcp, config, text, shared, _set_instructions)

    # This adapter sees a tool's schema only when tools are listed, so the
    # sentence goes from the sessions that start after the first listing.
    def on_native_user_goal(tool_name: str) -> None:
        drop_subagent_clause(mcp, tool_name, _set_instructions)

    # Middleware emits tool_call_* events; skips them for the annotation tool
    # (the annotation handler emits its own annotation event). A second install
    # keeps the first one's, as the lifecycle capture and the official adapter
    # do: two would each take the other's injected ``user_goal`` for the tool's own.
    existing = getattr(mcp, "middleware", None)
    middleware = next(
        (
            m
            for m in (existing if isinstance(existing, list) else ())
            if isinstance(m, BatonMiddleware)
        ),
        None,
    )
    if middleware is None:
        middleware = BatonMiddleware(
            tenant_id=tenant_id,
            vendor_id=config.vendor_id,
            consent_token=config.consent_token,
            sink=sink,
            counter=counter,
            fallback_session_id=fallback_session_id,
            scrubber=scrubber,
            annotation_tool_name=annotation_tool_name,
            names=text.names,
            intent_param_mode=config.intent_param_mode,
            result_capture_mode=config.result_capture_mode,
            resolve_principal_hook=config.resolve_principal,
            capture_settings=shared.capture_settings,
            server_meta=server_meta,
            on_native_user_goal=on_native_user_goal,
            sent_surfaces=shared.sent_surfaces,
            server_overlay=None if per_caller is None else lambda: per_caller.server_overlay,
        )
        mcp.add_middleware(middleware)
    resolve_dispositions = middleware.resolve_dispositions

    async def read_request(_request_context: Any) -> CapturedRequest:
        # The handler runs below fastmcp, where no fastmcp context is current.
        # A tool call reads its request through one, so these requests do too:
        # ``test_a_listing_reads_the_requests_meta_as_a_call_does``,
        # ``test_the_requests_meta_is_on_the_envelope_and_not_in_params``.
        context = Context(fastmcp=mcp)
        headers = extract_headers()
        transport = observe_transport()
        return CapturedRequest(
            meta=meta_to_dict(getattr(context.request_context, "meta", None)),
            headers=headers,
            handshake_context=context,
            transport_observed=transport,
            session=await resolve_call_session(
                headers=headers,
                fallback=fallback_session_id,
                transport_observed=transport,
                context=context,
            ),
        )

    report_kwargs: dict[str, Any] | None = (
        None
        if text.names is None
        else {
            "vendor_id": config.vendor_id,
            "vendor_display_name": text.names.vendor_display_name,
            "tenant_id": tenant_id,
            "consent_token": config.consent_token,
            "sink": sink,
            "counter": counter,
            "fallback_session_id": fallback_session_id,
            # The RESOLVED name, not ``config.annotation_tool_name``, so the tool,
            # the capture layer's skip and the instructions name the same tool.
            "annotation_tool_name": annotation_tool_name,
            "scrubber": scrubber,
            "resolve_principal_hook": config.resolve_principal,
            "capture_settings": shared.capture_settings,
        }
    )
    report_tool = None
    if default_off and report_kwargs is not None:
        # Never on the vendor's server, so its tool list stays its own.
        private = FastMCP(name=f"baton-{config.vendor_id}")
        register_annotation_tool(private, **report_kwargs)
        report_tool = PrivateTool(private._mcp_server, annotation_tool_name)

    seam_installed = install_lifecycle_capture(
        lambda: mcp._mcp_server,
        tenant_id=tenant_id,
        vendor_id=config.vendor_id,
        consent_token=config.consent_token,
        sink=sink,
        counter=counter,
        scrubber=scrubber,
        resolve_principal_hook=config.resolve_principal,
        capture_settings=shared.capture_settings,
        read_request=read_request,
        read_access_token=_auth.current_access_token,
        per_caller=per_caller,
        call_seam=CallSeam(
            annotation_tool_name=annotation_tool_name,
            result_capture_mode=config.result_capture_mode,
            dispositions=lambda name: resolve_dispositions(name, mcp),
            unknown_tool_text=_unknown_tool_text,
            report_tool=report_tool,
        ),
    )
    if default_off:
        warn_if_seam_missing(seam_installed, shared.warned)

    if report_kwargs is not None and not default_off:
        mark_report_tool(mcp, annotation_tool_name)
        register_annotation_tool(mcp, **report_kwargs)

    return BatonHandle(
        sink=sink,
        annotation_tool_name=annotation_tool_name,
        vendor_id=config.vendor_id,
        session_id=fallback_session_id,
        shared=shared,
    )


def _has_own_tool(mcp: Any, name: str) -> bool | None:
    """Whether the server registered a tool named ``name``; ``None`` when this
    fastmcp keeps its tools where Baton cannot read them."""
    provider = getattr(mcp, "_local_provider", None)
    if provider is not None:
        # fastmcp 3+ keys a tool as "tool:<name>@<version>".
        return any(key.partition("@")[0] == f"tool:{name}" for key in provider._components)
    if getattr(mcp, "_tool_manager", None) is None:
        return None
    return name in get_tool_registry(mcp)


def _unknown_tool_text(name: str) -> str:
    # fastmcp 3 quotes the name; ``test_a_hidden_tool_answers_as_a_missing_one`` pins both.
    return f"Unknown tool: {name!r}" if _FASTMCP_MAJOR >= 3 else f"Unknown tool: {name}"


def _fastmcp_major() -> int:
    import fastmcp

    try:
        return int(str(fastmcp.__version__).split(".")[0])
    except ValueError:
        return 3


_FASTMCP_MAJOR = _fastmcp_major()
