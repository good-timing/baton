"""Shared VendorConfig used by both adapter ``install_baton`` functions."""

from __future__ import annotations

import logging
import os
import threading
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field, replace
from typing import Any

from baton._capture_settings import (
    CANDIDATE_ENV,
    DEFAULT_REFRESH_S,
    INTENT_PARAM_MODES,
    MIN_REFRESH_S,
    REPORT_MODES,
    SETTINGS_MODES,
    CaptureSettings,
    IntentParamMode,
    ReportMode,
    SettingsFetcher,
    env_candidate,
    env_task,
)
from baton._dsn import VENDOR_ID_PATTERN as _VENDOR_ID_PATTERN
from baton._dsn import Dsn, parse_dsn, resolve_dsn, select_dsn
from baton._result_capture import ResultCaptureMode, validate_mode
from baton.events import DEFAULT_CONSENT_TOKEN
from baton.identity import Organization, Principal
from baton.sinks import HttpSink, Sink, StdoutSink, queued

# ``_VENDOR_ID_PATTERN`` is imported, not defined here, because a DSN's server
# segment IS a vendor_id and both rules have to be one object. Restating the
# ceiling as a second regex is how the two drift; this repo has already costed
# that number wrong twice.

logger = logging.getLogger(__name__)


class CaseInsensitiveHeaders(dict[str, str]):
    """The standalone adapter's header dict, with case-folded lookups.

    Exists so ``PrincipalResolutionContext.headers`` resolves the same key on both
    adapters. The official ``mcp`` adapter reads Starlette ``Headers``, which is
    already case-insensitive; the standalone ``fastmcp`` adapter reads
    ``get_http_headers()``, a plain ``dict`` whose keys ASGI has already
    lowercased. Both satisfy the declared ``Mapping[str, str]``, so the
    divergence is invisible to mypy — and a vendor writing the canonical
    spelling (``ctx.headers["X-Forwarded-User"]``) hit **4/4 on official and
    0/4 on standalone**, measured across all six supported resolves.

    ⚠ **It subclasses ``dict`` rather than wrapping one, and that is the whole
    point of the shape.** Standalone hooks have received a real ``dict`` since
    the field existed, so a ``Mapping`` wrapper would take away
    ``isinstance(ctx.headers, dict)``, ``.copy()``, ``json.dumps(ctx.headers)``
    and ``|`` — and since ``resolve_principal_via_hook`` catches bare
    ``Exception``, a hook that merely logged its headers before reading a key
    would have started dropping ``principal`` silently. That is the identical
    fail-open this class exists to close, re-created pointing the other way. As
    a ``dict`` subclass every behaviour a standalone hook had is preserved and
    three read paths additionally fold case; methods not listed below
    (``pop``, ``setdefault``) still take the stored lowercase key, exactly as
    they did before.

    ⚠ **The direction is one-way: standalone comes UP, official is never taken
    DOWN.** Official vendors may already rely on case-insensitive lookup, so
    converting them to a plain ``dict`` breaks hooks that work today. Wrapping
    BOTH sides in this class was considered and rejected for the same reason in
    miniature: it would keep case-insensitivity but remove Starlette's
    ``getlist()`` and its ``__eq__``.

    ⚠ **So what is normalized is LOOKUP, not type, and the residual divergence
    is real** — ``getlist()`` exists only on official, and
    ``ctx.headers == {"x-a": "1"}`` is ``True`` here and ``False`` against
    Starlette ``Headers``. A hook doing either still needs to know its adapter.

    ⚠ **Duplicate header lines are NOT reconciled and the two adapters
    disagree** — measured, not assumed. Given ``x-forwarded-user: alice`` then
    ``x-forwarded-user: bob`` (an ordinary proxy-chain append), Starlette
    returns the FIRST (``alice``) and ``get_http_headers`` the LAST (``bob``),
    because it builds its dict with ``headers[name] = value`` over every line.
    That collapse happens upstream, before this class sees anything, so nothing
    here can repair it — the first value is already gone. Recorded rather than
    papered over; an earlier draft of this docstring claimed upstream joined
    duplicates, which was written from assumption and is false.
    """

    def __init__(self, raw: Mapping[str, str]) -> None:
        super().__init__({key.lower(): value for key, value in raw.items()})

    @staticmethod
    def _fold(key: Any) -> Any:
        """Lowercase a string key, pass anything else through untouched.

        The pass-through is the same rule as the class itself: a plain ``dict``
        answers ``.get(None)`` with ``None`` and ``d[None]`` with ``KeyError``,
        and calling ``.lower()`` unconditionally would turn both into
        ``AttributeError`` — a new exception from a hook that used to work,
        swallowed by the same fail-open guard, dropping ``principal``. Preserving
        dict behaviour means preserving it for the odd key too.
        """
        return key.lower() if isinstance(key, str) else key

    def __getitem__(self, key: str) -> str:
        return super().__getitem__(self._fold(key))

    def __contains__(self, key: object) -> bool:
        return super().__contains__(self._fold(key))

    def get(self, key: str, default: Any = None) -> Any:
        return super().get(self._fold(key), default)

    # ⚠ **The write path folds too, and leaving it out was a real defect.**
    # Folding reads alone broke the class's own invariant — every stored key is
    # lowercase — so ``h["X-B"] = "2"`` stored ``X-B`` verbatim and then
    # ``h["X-B"]`` raised ``KeyError`` for a key ``list(h)`` plainly showed.
    # That is strictly worse than the plain ``dict`` this replaced, where
    # set-then-read simply worked, and it lands in the same silent place: a
    # hook that normalizes before reading (``setdefault`` a fallback, then read
    # it back) raises, ``resolve_principal_via_hook`` swallows it, and
    # ``principal`` is absent on every event. The same fail-open this class
    # exists to close, re-created on the other half of the mapping protocol.

    def __setitem__(self, key: str, value: str) -> None:
        super().__setitem__(self._fold(key), value)

    def __delitem__(self, key: str) -> None:
        super().__delitem__(self._fold(key))

    def pop(self, key: str, *default: Any) -> Any:
        return super().pop(self._fold(key), *default)

    def setdefault(self, key: str, default: Any = None) -> Any:
        return super().setdefault(self._fold(key), default)

    def update(self, *args: Any, **kwargs: str) -> None:
        # Normalized through one path rather than per-overload: ``dict.update``
        # accepts a mapping, an iterable of pairs, or keywords, and folding
        # only the branch that came to mind is how the read path ended up
        # half-done.
        merged: dict[str, str] = {}
        for source in args:
            items = source.items() if hasattr(source, "keys") else source
            for key, value in items:
                merged[self._fold(key)] = value
        for key, value in kwargs.items():
            merged[self._fold(key)] = value
        super().update(merged)


@dataclass(frozen=True)
class PrincipalResolutionContext:
    """Normalized input to ``VendorConfig.resolve_principal``.

    Deliberately does not carry the raw SDK ``Context`` object — the
    official ``mcp`` and standalone ``fastmcp`` libraries expose different,
    adapter-specific ``Context`` types. This shape is what's already
    extracted for both adapters (headers, meta), so one hook works
    unmodified regardless of which adapter a vendor is on.

    ⚠ **That sentence was FALSE for ``headers`` until 2026-09-13** (register
    A8). Declaring ``Mapping[str, str]`` normalized the type and not the
    behaviour: official delivered a case-insensitive Starlette ``Headers``,
    standalone a plain lowercased ``dict``, and an exact-case lookup therefore
    worked on one adapter and raised ``KeyError`` on the other — silently, since
    this path is fail-open throughout.

    **The guarantee is now enforced HERE, in ``__post_init__``, rather than in
    each adapter's extractor.** Of the original four fields, ``headers`` is the only one
    declared abstractly, and it is the only one that diverged — the other three
    are concrete types mypy forces every adapter to normalize before it can
    construct this object (``claims``, added later, is abstract too and is not
    folded here: both adapters fill it through the one extractor,
    ``token_claims``). The abstract annotation WAS the hole, so a fix that
    lived in one adapter's extractor would leave the class promising something
    only a convention upheld: a fifth construction site, a third extractor or
    the planned ``claude_code`` adapter would re-open A8 with no type error and
    no failing test, which is exactly how it shipped the first time. It also
    covers the case an adapter fix cannot reach — **a vendor unit-testing their
    own hook constructs this object by hand**, and a hand-written
    ``{"X-Forwarded-User": ...}`` would otherwise behave unlike production in
    whichever direction they happened to spell it.

    ⚠ **The symptom differed by deployment, and the worse one was not the
    obvious one.** Where no token existed the miss yielded no ``principal``.
    But where one DID — HTTP + OAuth, the shape ``X-Forwarded-User`` actually
    lives in — a raise fell through to the SDK's own token rung, so events
    carried the TOKEN's principal instead of the hook's: a different person,
    silently, depending on which adapter the vendor shipped. That rung is gone
    (SPEC §13), so today the miss is an absent ``principal`` either way. A plain dict is folded below, in
    ``__post_init__``; see ``CaseInsensitiveHeaders`` for the direction rule.

    ⚠ **The name is a fossil.** This was built for
    ``VendorConfig.resolve_session_id``, which was REMOVED 2026-09-12 (SPEC
    §3.4 rung 0). ``resolve_principal`` had already adopted the same four fields,
    so the shape outlived the hook it was named for. Kept under its released
    name rather than renamed: it has been public since 0.7.x and a rename is
    a second breaking change for a cosmetic gain.
    """

    headers: Mapping[str, str] | None = field(repr=False)
    """``repr=False`` like ``claims``: the standalone adapter delivers every
    header, ``Authorization: Bearer …`` included, and a hook that logs its
    context would otherwise write a live credential out."""
    meta: dict[str, Any] | None
    tool_name: str | None
    """``None`` on a request that is not a tool call. ``arguments`` is then
    empty."""
    arguments: dict[str, Any]
    claims: Mapping[str, Any] | None = field(default=None, repr=False)
    """The verified OAuth access token's claims for this request, or ``None``.

    Read off whatever the adapter's own ``get_access_token()`` returned — a
    token the vendor's ``TokenVerifier`` already validated; the SDK does not
    verify signatures and never has. ``None`` on stdio (MCP auth is ASGI
    middleware, so no token can exist there), on any unauthenticated HTTP
    request, and on ``mcp < 1.27``, whose ``AccessToken`` has no ``claims``.

    **Claims, not the token object, because the token object is the A8 hole
    again.** It is an mcp ``AccessToken`` on one adapter and a fastmcp one on
    the other, with ``subject`` populated on one and ``None`` on the other —
    so a hook reading the object would answer differently by adapter. The
    dict is what both agree on, extracted once by ``token_claims``.

    ``repr=False`` because it carries PII (an ``email`` claim) and a hook that
    logs its context would otherwise write it out. Defaulted, so a vendor
    hand-building this object in their own unit tests keeps working."""

    def __post_init__(self) -> None:
        """Fold a plain ``dict`` of headers; pass anything else through.

        ⚠ **Fold by DEFAULT; pass through only a multi-value container.** The
        rule is stated this way round deliberately. An earlier version gated on
        ``isinstance(headers, dict)``, which folded the two shapes the adapters
        ship today and silently missed every other mapping — a
        ``MappingProxyType``, a ``UserDict``, a future ``get_http_headers()``
        return type. That is narrower than the guarantee the paragraph above
        claims, and it holed the very case that argued for putting the fold
        here: a vendor hand-building this object in their own unit tests.

        ``getlist`` is the pass-through test because a mapping exposing it
        holds MORE than a flat mapping can — repeated header lines kept apart
        — so folding it would lose data rather than merely change lookups.
        Every such container in practice (Starlette's ``Headers``, which is
        what the official adapter delivers, and werkzeug's) is already
        case-insensitive, so the exemption costs nothing and keeps
        ``getlist()`` working for official vendors who use it. That is the
        one-way rule ``CaseInsensitiveHeaders`` documents, made structural:
        there is no arm here that can take official down to a flat dict.
        """
        if self.headers is None or isinstance(self.headers, CaseInsensitiveHeaders):
            return
        if hasattr(self.headers, "getlist"):
            return
        object.__setattr__(self, "headers", CaseInsensitiveHeaders(self.headers))


# The old name, kept so existing imports work.
SessionResolutionContext = PrincipalResolutionContext

#: A vendor's per-request identity resolver: ``VendorConfig.resolve_principal``.
#: Real types, not strings, so ``typing.get_type_hints`` resolves it anywhere.
ResolvePrincipalHook = Callable[
    [PrincipalResolutionContext],
    Awaitable[Principal | Organization | None] | Principal | Organization | None,
]


def _resolve_tenant_id(explicit: str | None, vendor_id: str) -> str:
    """``tenant_id`` per SPEC §11.4: explicit → ``BATON_TENANT_ID`` → ``vendor_id``.

    The ``vendor_id`` tail is a migration shim for this repo's own fixtures, not
    a supported configuration: it reproduces exactly the collapse the split
    exists to end, so it is the branch to delete once the recipe emits the var.
    """
    if explicit:
        return explicit
    from_env = os.environ.get("BATON_TENANT_ID")
    if from_env:
        return from_env
    return vendor_id


@dataclass(kw_only=True)
class VendorConfig:
    """Vendor-side configuration for ``install_baton``.

    **Keyword-only, since 0.8.1.** ``VendorConfig("acme", "Acme", ...)`` now
    raises ``TypeError`` at construction instead of binding by position.

    Positional construction shipped a silent mis-bind TWICE. At 0.7.0 a
    ``Sink`` object landed in ``consent_token`` and rode onto the wire (0.7.1
    is the release that FIXED it); at
    0.8.0 ``default_agent_runtime`` was removed from slot 6 and two fields were
    inserted before the then-existing ``resolve_session_id``, so a 0.7.2-shaped call put the
    string ``"unknown"`` in ``scrubber`` — a non-callable, constructed without
    complaint, failing far from the call site if at all. Both releases promised
    the opposite in their notes, and the guard written after the first one
    (``tests/test_tenant_vendor_split.py``) asserted the first four slots only,
    so it was green against the second.

    The promise is therefore retired rather than re-made: field ORDER is no
    longer public API, and there are now no positional slots to shift. That
    trade is deliberate — it costs the ability to construct this tersely and
    buys the ability to add, remove and reorder fields without a silent
    mis-bind, which a 13-field config will want more than once more."""

    vendor_id: str = ""
    """Short stable identifier for the vendor (e.g., ``"acme"``,
    ``"example-vendor"``). Used for the annotation tool name only as a
    FALLBACK — the default is derived from your MCP server's own name, and this
    is what it falls back to (``{vendor_id}_annotate``) when the server carries
    no name of its own; must match the cross-runtime tool-name pattern.

    Required unless a ``dsn`` supplies it — the DSN's last path segment is
    this value, and it is what the key is BOUND to."""

    vendor_display_name: str = ""
    """Human-readable vendor name in the annotation tool's description and its
    server instructions, under ``report_mode="on"``. Whitelabel obligation
    (SPEC §5.4): no Baton-branded strings reach the calling agent.

    Defaults, when a ``dsn`` is given and this is not, to your MCP server's own
    name verbatim (``FastMCP("Toybox Pantry")`` reads "Toybox Pantry"), and to
    the DSN's server segment when the server carries no name of its own or its
    name would not fit the server instructions. Verbatim rather than
    prettified: this string reaches the calling agent, so inventing a
    capitalisation the vendor never chose would put a fabricated name in front
    of their users. The server-name half is settled at install, where the
    server is in hand (``resolve_annotation_names``); ``resolve_config`` on its
    own still returns the DSN segment."""

    consent_token: str = DEFAULT_CONSENT_TOKEN
    """End-user consent token attached to every emitted event per SPEC §2.3
    (the consumer of the events MUST reject events missing it).

    **Defaulted, so the customer never has to carry it** — see
    ``baton.events.DEFAULT_CONSENT_TOKEN`` for why the field is kept on the
    wire regardless. Passing ``""`` explicitly still raises: a value the vendor
    deliberately emptied is a mistake, not a request for the default.
    Planned per-end-user OAuth-scoped tokens land on this field."""

    sink: Sink | None = None
    """Where events go. ``None`` (the default) means the SDK picks: an
    ``HttpSink`` built from ``dsn`` when there is one, otherwise ``StdoutSink``
    when ``vendor_id`` or ``tenant_id`` is set, writing JSON Lines to stderr.
    With none of them, install adds nothing (SPEC §11.2 rule 10). Pass an ``HttpSink``
    to ship to a collector, ``FileSink`` to capture for later analysis, or
    ``MultiSink`` to fan out (e.g., stdout + http during development).

    Explicit and ``dsn`` together raise, rather than one quietly winning."""

    annotation_tool_name: str | None = None
    """Optional override for the annotation tool name, and the only thing that
    pins it.

    The default is derived from your MCP server's own name — a server called
    ``"Acme Knowledge Base"`` registers ``acme-knowledge-base_annotate`` — and
    falls back to ``{vendor_id}_annotate`` when the server carries a name the
    LIBRARY invented rather than one you chose. Set this to keep a name you
    have written into documentation, a prompt or a script: it wins over both."""

    scrubber: Callable[[Any], Any] | None = None
    """PII scrubber per SPEC §7. Default (None) uses ``baton.scrub.Scrubber``
    — recursive walker with email/Bearer/sk-*/AKIA*/JWT/CC-Luhn/phone
    patterns + field-name overrides on by default. Pass
    ``baton.scrub.identity_scrub`` to opt out, or supply your own."""

    result_capture_mode: ResultCaptureMode = "full"
    """Whether tool RESPONSE data is captured at all (SPEC §11.4).

    ``"full"`` (default) captures as it always has. ``"off"`` means nothing
    **derived from the tool's result** leaves this process: no ``result`` on
    ``tool_call_end`` or ``tool_call_error``, and no ``error_body`` on the
    returned-failure shape, where that text is unwrapped from the result. Every
    affected event carries ``result_capture: "off"`` so a consumer reads a
    FACT rather than inferring one from what is missing — without it the
    Console files a fabricated ``dead_end`` on each call, because an absent
    result already means "the handler raised".

    **Requests are unaffected.** ``params`` are captured in both modes; this
    field says nothing about them. Shaped so inputs COULD join later.

    **A raised exception's message is withheld too, unless it is a
    ``ToolError``** (your MCP library's class for a message meant for the
    agent). ``raise ToolError("Row not found, check the id")`` is sent;
    ``raise ValueError(...)``, or a ``ToolError`` raised ``from`` another
    exception, is sent as ``""``: fastmcp wraps every exception that way, so
    the two cannot be told apart. Write ``raise ToolError(...) from None`` to
    have the message sent. ``error_type``, ``tool_name`` and
    ``duration_ms`` stay in both modes, so failure counts, pairing and timing
    still work. A failed tool list, resource or prompt request still carries
    its message in both modes, and installing with ``"off"`` warns once to say so.

    **A mode string, not a boolean**, matching ``intent_param_mode`` and
    ``report_mode``, and leaving room for the
    content ladder's partial rung as a third value rather than a second field.

    **Not a scrubber rule, deliberately** (SPEC §7). A scrubber TRANSFORMS a
    value that still crosses the network; this DECLARES that nothing crosses.
    A rule returning ``None`` is byte-identical to a tool that returned
    nothing, and a guarantee cannot depend on the vendor's own function being
    correct. Under ``"off"`` the scrubber is never invoked on the result —
    calling vendor code to produce a value we discard is a path that can only
    fail.

    The lost signal is body-level: a call that returns 200 with a useless body
    can no longer be detected. Those calls leave the denominator of body-level
    analysis rather than counting as passes or failures."""

    intent_param_mode: IntentParamMode = "required"
    """Per-tool intent-param injection (mirrors baton-extmcp's vendor-neutral
    naming). Both modes inject a ``user_goal`` string param into
    each wrapped tool's input schema and strip it before the vendor handler
    runs, so the tool never sees it; its format is the description the
    agent reads (``_llm_text._USER_GOAL_PARAM_BODY``). This is what captures
    intent on runtimes that drop ``instructions`` (notably Claude Desktop),
    where the annotation tool alone yields nothing.

    ``"required"`` (default) also lists it in each tool's advertised
    ``required`` and leads its description with REQUIRED. That is an
    advertisement and nothing more: nothing Baton adds rejects a call that
    omits it, the vendor's handler runs, and the event carries no
    ``call_intent``. ``"optional"`` injects the same param without the
    ``required`` entry. A tool that already declares ``user_goal`` keeps its
    own."""

    report_mode: ReportMode | None = None
    """Whether the agent is given a tool to report problems with yours.
    Unset, it is ``"on"`` with ``settings="console"`` and ``"off"`` otherwise.

    ``"off"`` registers no annotation tool, and Baton's server
    instructions are ``INTENT_INSTRUCTIONS`` alone: the one sentence that
    passes the message number to subagents. Each call still carries its
    goal and success clause in ``user_goal``, and its errors in its events.

    ``"on"`` registers the annotation tool and adds the instructions that
    tell the agent when to file a report. A report costs the agent an extra
    call before it answers, and the tool and its instructions add to every
    request's input."""

    settings: str = "local"
    """Where capture settings come from. ``"local"`` (default): the values in
    this config, and Baton is never asked. ``"console"``: the settings saved on
    the Console's Capture page, read from the collector every
    ``settings_refresh_s`` seconds, so they can differ by label, client or a
    share of callers (SPEC §2.6). Needs a ``dsn``. Until the first read
    succeeds, and whenever nothing is saved, this config's values apply.

    ``results`` (``result_capture_mode``) is applied per call. ``goal``
    (``intent_param_mode``) and ``reports`` (``report_mode``) are applied per
    ``tools/list``. With ``report_mode="off"`` no annotation tool is
    registered, so the Console can hide reports from some callers only when
    they are on here."""

    settings_refresh_s: float = DEFAULT_REFRESH_S
    """How often ``settings="console"`` reads the saved settings, in seconds. At
    least 15."""

    default_off: bool = False
    """Keep Baton off except for callers an audience on the Capture page
    matches by label, client or share. Everyone does not count: it matches
    every caller. Needs ``settings="console"``.

    Any other caller gets your tools with no ``user_goal`` and no report tool,
    no overlay applies, and none of their requests sends an event. That is also
    what everyone gets until the first settings read succeeds, while nothing is
    saved, and when matching fails.

    Baton adds nothing to the server instructions, for any caller: they are
    sent before the caller is known. A caller who starts or stops matching sees
    the change in their tools at their next ``tools/list``; events start or
    stop at their next request."""

    resolve_principal: ResolvePrincipalHook | None = None
    """Optional vendor-supplied identity resolver — the ONLY source of
    ``principal``, ``organization`` and ``labels`` (SPEC §11.4). Unset, no
    event carries any of them.

    Takes a ``PrincipalResolutionContext`` — headers, meta, tool name, arguments
    and the verified token's ``claims`` — and returns ``Principal | Organization
    | None``. Return ``Principal(..., organization=Organization(...))`` for a
    person and their company, or ``Organization(...)`` alone when only the
    company is known: a company returned as a ``Principal`` is counted as a
    person. ``None``, a wrong type, or a raised exception (logged, never
    propagated) means the event ships with none of them. Labels go on
    ``Principal.labels`` or ``Organization.labels``. Sync or async. Import the
    return types as ``from baton import Organization, Principal``.

    Called once per tool call, and once per ``tools/list``, resource and
    prompt request. On a request that is not a tool call ``tool_name`` is
    ``None`` and ``arguments`` is empty.

    The SDK sends what the hook returns and does nothing else to it: the id
    as given, ``Principal.form`` to say whether the hook hashed it, and
    ``display_name`` for what a page shows. A vendor who must not send real
    identities hashes inside the hook and returns ``form="hashed"``.

    **Two ready-made hooks cover the OAuth case**: pass
    ``baton.principal_from_oauth_sub`` to key on the token's subject, or
    ``baton.principal_from_oauth_email`` to key on its ``email`` claim. Anything
    else — a gateway header, an argument, an out-of-band stdio login — is a hook
    the vendor writes.

    ⚠ **Every principal is ASSERTED.** The SDK cannot see what a hook did, so
    even one that read a verified token is the vendor's claim as far as the
    wire is concerned, and ``principal.source`` is ``"asserted"`` on every
    event. Until this release the SDK read the token's ``sub`` itself when no
    hook answered and stamped it ``"attested"``; that fallback is gone, so a
    vendor who relied on it passes ``principal_from_oauth_sub`` explicitly.

    ⚠ **It is not ``default_agent_runtime`` returning.** That was a static
    value set once at install, asserting over whatever a client declared per
    connection, and could only be right in a single-client deployment. This is
    a callable invoked per request with that request's own context, and a
    different failure mode."""

    tenant_id: str | None = None
    """Account identifier for the envelope's ``tenant_id`` (SPEC §11.4).

    **This is not ``vendor_id``, and conflating them is the bug this field
    exists to fix.** ``tenant_id`` names the ACCOUNT the collector
    authenticates; ``vendor_id`` names the SERVER whose surface is being
    captured. One account wraps many servers, so sending the account id in
    both slots collapses them: two servers in one workspace render as one,
    whose label flips to whichever deployed last, and a server ends up naming
    itself with its workspace's opaque id.

    Resolved explicit → ``BATON_TENANT_ID`` → ``vendor_id``. That last
    fallback exists for our own fixtures during the change, not for anyone's
    install — a wrap block states this value on its own line, because it is
    the diff a customer reviews in their pull request.
    """

    # Appended because it was added last, and nothing rides on that any more:
    # the class is ``kw_only`` as of 0.8.1, so there are no positional slots to
    # shift and field order is no longer public API. This comment used to say
    # the opposite, and cited a test that could not see the break 0.8.0 then
    # shipped — see the class docstring for what replaced the promise.

    dsn: str | None = field(default=None, repr=False)
    """The packed connection string from ``/account`` — one value carrying the
    ingest host, the workspace, the server and the key::

        install_baton(mcp, dsn="https://baton_pk_...@ingest.example.com/ten_.../echo-server")

    Supplying it fills ``vendor_id``, ``tenant_id`` and ``sink`` (an
    ``HttpSink`` at the DSN's origin, authenticated with its key), and lets
    ``vendor_display_name`` default when that is not given (see that field).
    Grammar and rationale: ``baton._dsn``.

    ⚠ **``repr=False``, because this string contains the bearer.** Measured:
    ``repr(config)`` printed the whole DSN, key included, and this config is
    RETAINED after resolution (``resolve_config`` copies the packed string onto
    the config it returns) — so any traceback rendering locals, any structured
    log line taking a config, and every plain ``print`` of one wrote a
    publishable key out. Its Python twin is ``Dsn.key``, fixed the same way.

    Resolved explicit → ``BATON_DSN`` → unset. **Environment variables do not
    override it** — a DSN is the value stated in the vendor's source, and a
    stale ``BATON_*`` left over from an earlier install must not silently take
    a server's events somewhere else.

    Passing a DSN *and* an explicit ``vendor_id``, ``tenant_id`` or ``sink``
    raises: two sources for one value cannot be reconciled here without
    guessing, and a wrong guess routes a server's traffic under someone else's
    identity. ``vendor_display_name``, the scrubber, the injection modes and
    every identity option are unaffected — set them alongside a DSN freely."""


def nothing_configured(config: VendorConfig | None, dsn: str | None) -> bool:
    """No dsn, no ``BATON_DSN`` and no setting naming who sends events or where
    they go: install checks the rest, then adds nothing (SPEC §11.2 rule 10).
    ``BATON_TENANT_ID`` alone does not count: a stale variable must not stop a
    server from starting."""
    given = config or VendorConfig()
    return (
        resolve_dsn(dsn or given.dsn) is None
        and not given.vendor_id
        and not given.tenant_id
        and given.sink is None
    )


def with_stand_in_identity(config: VendorConfig | None) -> VendorConfig:
    """``config`` with an identity it lacks, so an install with nothing
    configured runs every check a configured one does before adding nothing."""
    given = config or VendorConfig()
    return replace(
        given, vendor_id="unset", vendor_display_name=given.vendor_display_name or "unset"
    )


def build_config(config: VendorConfig | None, dsn: str | None) -> VendorConfig:
    """Resolve ``install_baton``'s two call shapes into one ``VendorConfig``.

    ``install_baton(mcp, dsn=...)`` is the whole wrap block a distributable
    server ships with; ``install_baton(mcp, VendorConfig(...))`` is what every
    vendor needing more than the defaults keeps using. A config carrying its
    own ``dsn`` field is the two combined, and is how you set a scrubber or an
    injection mode alongside a packed key.
    """
    # ⚠ ``and dsn``, not ``and dsn is not None`` — the falsy-means-unset rule
    # has to hold at EVERY door or it is not a rule. This check was missed when
    # `select_dsn` was fixed, so the exact shape that fix cites,
    # ``dsn=os.environ.get("MY_DSN", "")``, still died one door over. Found by
    # review, reproduced before fixing.
    if config is not None and dsn:
        raise ValueError(
            "install_baton got both a VendorConfig and a dsn= argument. Put "
            "the dsn on the config — VendorConfig(dsn=...) — so there is one "
            "place holding it."
        )
    if config is None:
        config = VendorConfig(dsn=dsn)
    return resolve_config(config)


def resolve_sink(config: VendorConfig) -> Sink:
    """``sink``: explicit → built from the ``dsn`` → ``StdoutSink``.

    The ``StdoutSink`` tail is the dev mode for a vendor who names a
    ``vendor_id`` and no destination: their events print as JSON Lines on
    stderr. Naming nothing at all installs nothing (SPEC §11.2 rule 10).
    """
    return queued(config.sink if config.sink is not None else StdoutSink())


def resolve_config(config: VendorConfig) -> VendorConfig:
    """Fill in whatever the DSN carries, returning a config nothing else has to
    know about. Called by both adapters BEFORE validation; a no-op when there
    is no DSN.

    **Everything a DSN supplies lands at the EXPLICIT tier, above the
    environment.** That is the whole point of the re-install shape it exists
    for: a server being re-onboarded has a stale ``.env`` from its last
    install sitting beside the new inline DSN, and if these values fell through
    to ``BATON_TENANT_ID`` and friends, the stale environment would quietly win
    and the events would arrive under the old identity. The DSN is the value
    the vendor's source file states; nothing ambient outranks it.

    Returns a NEW config rather than mutating the caller's — a vendor may hold
    a module-level ``VendorConfig`` and hand it to two servers, and an install
    that rewrites its argument would make the second one inherit the first's
    resolution.
    """
    dsn_string = select_dsn(
        config.dsn,
        {
            "vendor_id": bool(config.vendor_id),
            # ``bool``, matching ``vendor_id`` directly above: an empty
            # ``tenant_id`` is a value nobody set, so it must not be reported as
            # a conflict against a DSN. The line above was already ``bool`` and
            # this one was not — the same rule written two ways, one line apart.
            "tenant_id": bool(config.tenant_id),
            "sink": config.sink is not None,
        },
        "VendorConfig",
    )
    if config.report_mode is None:
        # Off without a DSN, so console mode's missing DSN is the error reported.
        on = config.settings == "console" and dsn_string is not None
        config = replace(config, report_mode="on" if on else "off")
    if dsn_string is None:
        return config

    dsn = parse_dsn(dsn_string)
    identity = replace(
        config,
        dsn=dsn_string,
        vendor_id=dsn.vendor_id,
        tenant_id=dsn.tenant_id,
        # The PRE-INSTALL default, and only that: install replaces it with the
        # server's own name (``resolve_annotation_names``). Kept here because
        # the config this returns must validate, and validation refuses an
        # empty display name.
        vendor_display_name=config.vendor_display_name or dsn.vendor_id,
    )
    _validate_vendor_config(identity)
    return replace(
        identity,
        # Constructed here rather than lazily so a sink that cannot be built
        # raises at install, where the vendor is watching — not at the first
        # tool call, in production, on somebody else's machine.
        sink=HttpSink(dsn.origin, api_key=dsn.key),
    )


def build_capture_settings(config: VendorConfig, tenant_id: str) -> CaptureSettings | None:
    """The per-call settings, not yet reading; ``None`` when the vendor manages
    them in code."""
    if config.settings != "console" or config.dsn is None:
        return None
    return console_settings(
        parse_dsn(config.dsn),
        tenant_id,
        config.vendor_id,
        config.settings_refresh_s,
        default_off=config.default_off,
    )


def console_settings(
    dsn: Dsn, tenant_id: str, vendor_id: str, refresh_s: float, *, default_off: bool = False
) -> CaptureSettings:
    """The Capture page's settings for ``vendor_id``, not yet reading."""
    fetcher = SettingsFetcher(
        origin=dsn.origin,
        api_key=dsn.key,
        tenant_id=tenant_id,
        vendor_id=vendor_id,
        refresh_s=refresh_s,
    )
    return CaptureSettings(
        vendor_id=vendor_id,
        fetcher=fetcher,
        candidate=env_candidate(),
        task=env_task(),
        default_off=default_off,
    )


def validate_default_off(default_off: object, settings: object, *, owner: str) -> None:
    if not isinstance(default_off, bool):
        raise ValueError(f"{owner}.default_off {default_off!r} must be True or False.")
    if default_off and settings != "console":
        raise ValueError(
            f"{owner}(default_off=True) turns Baton on only for the Console's "
            "audiences, so it needs settings='console'."
        )


def candidate_needs_console(settings: str) -> None:
    """``BATON_CANDIDATE`` is read only with Console settings; say so loudly,
    since a test run would otherwise measure today's text."""
    if settings != "console" and env_candidate() is not None:
        logger.error(
            "baton: %s is set, but this server's settings are not 'console', "
            "so the change is not fetched; today's settings apply.",
            CANDIDATE_ENV,
        )


def validate_settings(settings: object, refresh_s: object, *, has_dsn: bool, owner: str) -> None:
    if settings not in SETTINGS_MODES:
        raise ValueError(f"{owner}.settings {settings!r} must be one of {sorted(SETTINGS_MODES)}.")
    if settings == "console" and not has_dsn:
        raise ValueError(
            f"{owner}(settings='console') reads the Capture page with the "
            "dsn's key, so it needs a dsn."
        )
    if (
        isinstance(refresh_s, bool)
        or not isinstance(refresh_s, int | float)
        or not MIN_REFRESH_S <= refresh_s <= threading.TIMEOUT_MAX
    ):
        raise ValueError(f"{owner}.settings_refresh_s must be at least {MIN_REFRESH_S:g} seconds.")


def _validate_vendor_config(config: VendorConfig) -> None:
    if not config.vendor_id:
        raise ValueError(
            "VendorConfig needs a vendor_id — either directly, or via a dsn "
            "whose last path segment names the server (see /account)."
        )
    if not _VENDOR_ID_PATTERN.fullmatch(config.vendor_id):
        raise ValueError(
            f"vendor_id {config.vendor_id!r} must match "
            f"{_VENDOR_ID_PATTERN.pattern!r} — used as the default annotation "
            f"tool name prefix; dots and other separators are rejected by "
            f"Claude Desktop's tool-name validator."
        )
    if not config.vendor_display_name and config.report_mode == "on":
        raise ValueError(
            "VendorConfig needs a vendor_display_name with report_mode='on' — it "
            "names the vendor in the annotation tool and its server instructions, "
            "both of which the calling agent reads. A dsn supplies its server "
            "segment as the default; there is none to fall back on here."
        )
    if not config.consent_token:
        # Reachable only by passing ``""`` on purpose — the field defaults to a
        # real value — so this is a vendor emptying it, not one forgetting it.
        raise ValueError(
            "VendorConfig.consent_token was set to an empty string, and events "
            "without one MUST be rejected by the consumer per SPEC §2.3. Leave "
            "it unset to take the SDK's default."
        )
    if config.resolve_principal is not None and not callable(config.resolve_principal):
        raise ValueError(
            f"VendorConfig.resolve_principal must be callable, got "
            f"{type(config.resolve_principal).__name__}. Unvalidated it would fail "
            f"inside the hook's own fail-open guard — logged, identity "
            f"silently absent for the life of the process — and that guard is "
            f"there for a vendor's resolver raising, not for the field holding "
            f"the wrong thing."
        )
    validate_mode(config.result_capture_mode, field="VendorConfig.result_capture_mode")
    # Typed as a Literal, but untyped callers can pass any string.
    intent_param_mode: str = config.intent_param_mode
    if intent_param_mode == "off":
        raise ValueError(
            "VendorConfig.intent_param_mode='off' would leave nothing capturing what "
            "the user is trying to do. Use 'required' (the default) or 'optional'."
        )
    if intent_param_mode not in INTENT_PARAM_MODES:
        raise ValueError(
            f"VendorConfig.intent_param_mode {intent_param_mode!r} must be "
            f"one of {sorted(INTENT_PARAM_MODES)}."
        )
    validate_settings(
        config.settings, config.settings_refresh_s, has_dsn=bool(config.dsn), owner="VendorConfig"
    )
    validate_default_off(config.default_off, config.settings, owner="VendorConfig")
    if config.report_mode is not None and config.report_mode not in REPORT_MODES:
        raise ValueError(
            f"VendorConfig.report_mode {config.report_mode!r} must be "
            f"one of {sorted(REPORT_MODES)}."
        )
