"""``default_off``: Baton is on only for callers an audience's rule matches.

Here, under the official adapter, so the mcp 1.x CI legs run it; the standalone
cases join only where fastmcp is installed."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import mcp.types as mcp_types
import pytest

from baton import Principal, create_baton
from baton._capture_settings import (
    Caller,
    CaptureSettings,
    parse_document,
)
from baton._state import SessionCounter
from baton.integrations import official
from baton.integrations._config import build_capture_settings, build_config
from baton.integrations._lifecycle import CallSeam
from baton.integrations._per_caller import with_tool
from baton.integrations.official._compat import MCPServerClass as OfficialFastMCP
from baton.integrations.official._compat import get_lowlevel_server
from baton.sinks import FileSink
from tests._mcp_session import connected_session

try:
    from fastmcp import Client, FastMCP
except ImportError:
    FastMCP = None

DSN = "https://baton_pk_x@h.example.com/ten_" + "0" * 32 + "/srv"
ON, OFF = "claude-code", "reviewer"
VENDOR_TEXT = "Look people up by name."
CAPTURE = {"goal": "required", "reports": "on", "results": "full"}
EVERYONE = {"id": "everyone", "match": {}, "capture": CAPTURE}
BETA = {"id": "beta", "match": {"client": [ON]}, "capture": CAPTURE}


def _body(*audiences: dict[str, Any], **extra: Any) -> bytes:
    return json.dumps({"version": 4, "audiences": list(audiences), **extra}).encode()


class _Fetcher:
    def __init__(self, body: bytes | None) -> None:
        self.load(body)

    def load(self, body: bytes | None) -> None:
        self.document = None if body is None else parse_document(body)
        assert body is None or self.document is not None

    def start(self) -> None:
        pass

    def stop(self) -> None:
        pass


def _settings(body: bytes | None) -> CaptureSettings:
    return CaptureSettings(
        vendor_id="srv",
        fetcher=_Fetcher(body),  # type: ignore[arg-type]
        default_off=True,
    )


def _make_server(kind: str, seen: list[str]) -> Any:
    mcp = (FastMCP if kind == "standalone" else OfficialFastMCP)("people", instructions=VENDOR_TEXT)

    async def lookup(name: str) -> str:
        seen.append(name)
        await asyncio.sleep(0.01)
        return f"found {name}"

    def ping() -> str:
        return "pong"

    def broken() -> str:
        raise RuntimeError("no database")

    for fn in (lookup, ping, broken):
        mcp.tool()(fn)

    @mcp.resource("people://all")
    def everyone() -> str:
        return "alice"

    @mcp.prompt()
    def greet() -> str:
        return "Say hello."

    return mcp


class Server:
    def __init__(self, kind: str, mcp: Any, path: Path, seen: list[str]) -> None:
        self.kind, self.mcp, self.path, self.seen = kind, mcp, path, seen
        self.handle: Any = None

    @asynccontextmanager
    async def session(self, client: str) -> AsyncIterator[Any]:
        if self.kind == "standalone":
            declared = mcp_types.Implementation(name=client, version="1.0")
            async with Client(self.mcp, client_info=declared) as connected:
                yield connected.session
        else:
            async with connected_session(self.mcp, declared_name=client) as session:
                yield session

    async def listing(self, client: str) -> list[dict[str, Any]]:
        async with self.session(client) as session:
            return _dumped(await session.list_tools())

    async def events(self) -> list[dict[str, Any]]:
        await self.handle.flush()
        if not self.path.exists():
            return []
        return [json.loads(line) for line in self.path.read_text().splitlines()]


def _dumped(result: Any) -> list[dict[str, Any]]:
    return [t.model_dump(mode="json", by_alias=True) for t in result.tools]


def _connection(mcp: Any) -> Any:
    """What ``initialize`` is answered from."""
    lowlevel = mcp._mcp_server if hasattr(mcp, "_mcp_server") else get_lowlevel_server(mcp)
    return lowlevel.create_initialization_options()


def _names(tools: list[dict[str, Any]]) -> set[str]:
    return {t["name"] for t in tools}


def _is_error(result: Any) -> bool:
    return bool(result.model_dump(by_alias=True)["isError"])


REPORT_TOOL = "people_report"
KINDS = ["official", "create_baton"] + (["standalone"] if FastMCP else [])
Install = Callable[..., Any]


@pytest.fixture(params=KINDS)
async def install(
    request: pytest.FixtureRequest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[Install]:
    from baton.integrations import _shared

    closing: list[Any] = []

    def build(settings: CaptureSettings, **options: Any) -> Server:
        monkeypatch.setattr(_shared, "build_capture_settings", lambda *_: settings)
        kind, seen = request.param, []
        path = tmp_path / "events.jsonl"
        server = Server(kind, _make_server(kind, seen), path, seen)
        config = official.VendorConfig(
            vendor_id="srv",
            vendor_display_name="People",
            annotation_tool_name=REPORT_TOOL,
            tenant_id="ten_1",
            sink=FileSink(str(path)),
            report_mode="on",
            **options,
        )
        if kind == "create_baton":
            server.handle = create_baton(config)
            server.handle.wrap(server.mcp)
        elif kind == "standalone":
            from baton.integrations import standalone

            server.handle = standalone.install_baton(server.mcp, config)
        else:
            server.handle = official.install_baton(server.mcp, config)
        closing.append(server.handle)
        return server

    yield build
    for handle in closing:
        await handle.aclose()


def _plain(server: Server) -> Server:
    return Server(server.kind, _make_server(server.kind, []), server.path, [])


async def _use_everything(server: Server, client: str) -> None:
    async with server.session(client) as session:
        await session.list_tools()
        await session.call_tool("lookup", {"name": "alice"})
        await session.call_tool("broken", {})
        await session.call_tool("missing", {})
        await session.call_tool("lookup", {})
        await session.list_resources()
        await session.read_resource("people://all")
        await session.list_prompts()
        await session.get_prompt("greet")


@pytest.mark.parametrize(
    "body",
    [
        pytest.param(_body(BETA, EVERYONE), id="only-everyone-matches"),
        pytest.param(_body(EVERYONE), id="no-audience-but-everyone"),
        pytest.param(_body(BETA), id="nothing-matches"),
        pytest.param(None, id="no-settings-read"),
    ],
)
async def test_an_unmatched_caller_gets_the_server_without_baton(
    install: Install, body: bytes | None
) -> None:
    server = install(_settings(body))
    plain = _plain(server)

    assert await server.listing(OFF) == await plain.listing(OFF)
    assert _connection(server.mcp) == _connection(plain.mcp)
    assert _connection(server.mcp).instructions == VENDOR_TEXT
    await _use_everything(server, OFF)
    assert await server.events() == []


async def test_answers_to_an_unmatched_caller_are_the_servers_own(install: Install) -> None:
    server = install(_settings(_body(BETA, EVERYONE)))
    plain = _plain(server)
    for name, arguments in (("lookup", {"name": "a"}), ("broken", {}), ("missing", {})):
        answers = []
        for each in (server, plain):
            async with each.session(OFF) as session:
                answers.append(
                    (await session.call_tool(name, arguments)).model_dump(
                        mode="json", by_alias=True
                    )
                )
        assert answers[0] == answers[1], name


async def test_a_matched_caller_gets_baton(install: Install) -> None:
    server = install(_settings(_body(BETA, EVERYONE)))
    tools = await server.listing(ON)

    assert _names(tools) == {"lookup", "ping", "broken", REPORT_TOOL}
    for tool in tools:
        if tool["name"] != REPORT_TOOL:
            assert "user_goal" in tool["inputSchema"]["properties"]
            assert "user_goal" in tool["inputSchema"]["required"]
    async with server.session(ON) as session:
        await session.call_tool("lookup", {"name": "alice", "user_goal": "1: find alice"})
        await session.call_tool(
            REPORT_TOOL, {"user_goal": "1: find alice", "what_happened": "wrong alice"}
        )
    events = await server.events()
    starts = [e for e in events if e["event_type"] == "tool_call_start"]
    assert [s["payload"]["call_intent"] for s in starts] == ["1: find alice"]
    assert starts[0]["capture"]["audience"] == "beta"
    assert "annotation" in {e["event_type"] for e in events}
    assert server.seen == ["alice"]
    assert server.mcp.instructions == VENDOR_TEXT


async def test_the_matched_audiences_own_settings_apply(install: Install) -> None:
    quiet = {**BETA, "capture": {"goal": "optional", "reports": "off", "results": "off"}}
    server = install(_settings(_body(quiet, EVERYONE)))
    tools = {t["name"]: t for t in await server.listing(ON)}

    assert REPORT_TOOL not in tools
    schema = tools["lookup"]["inputSchema"]
    assert "user_goal" in schema["properties"]
    assert schema["required"] == ["name"]


async def test_the_report_tool_is_unknown_to_an_unmatched_caller(install: Install) -> None:
    server = install(_settings(_body(BETA, EVERYONE)))
    plain = _plain(server)
    report = {"user_goal": "1: x", "what_happened": "it broke"}
    async with server.session(OFF) as session:
        answer = await session.call_tool(REPORT_TOOL, report)
    async with plain.session(OFF) as session:
        missing = await session.call_tool(REPORT_TOOL, report)

    assert _is_error(answer) and _is_error(missing)
    assert answer.content[0].text == missing.content[0].text
    assert await server.events() == []


async def test_a_goal_from_an_old_tool_list_reaches_neither_the_tool_nor_baton(
    install: Install,
) -> None:
    server = install(_settings(_body(BETA, EVERYONE)))
    async with server.session(OFF) as session:
        answer = await session.call_tool("lookup", {"name": "bob", "user_goal": "1: secret"})

    assert not _is_error(answer)
    assert server.seen == ["bob"]
    assert await server.events() == []


async def test_callers_at_the_same_time_do_not_affect_each_other(install: Install) -> None:
    server = install(_settings(_body(BETA, EVERYONE)))
    plain = await _plain(server).listing(OFF)

    async def use(client: str, name: str) -> list[dict[str, Any]]:
        async with server.session(client) as session:
            tools = _dumped(await session.list_tools())
            for _ in range(5):
                await session.call_tool("lookup", {"name": name})
            assert _dumped(await session.list_tools()) == tools
            return tools

    results = await asyncio.gather(
        *(use(c, n) for c, n in [(ON, "on-1"), (OFF, "off-1"), (ON, "on-2"), (OFF, "off-2")])
    )
    assert results[1] == results[3] == plain
    assert REPORT_TOOL in _names(results[0]) and REPORT_TOOL in _names(results[2])
    starts = [e for e in await server.events() if e["event_type"] == "tool_call_start"]
    called = sorted(s["payload"]["params"]["name"] for s in starts)
    assert called == ["on-1"] * 5 + ["on-2"] * 5


async def test_a_console_change_applies_without_a_restart(install: Install) -> None:
    settings = _settings(_body(EVERYONE))
    server = install(settings)
    plain = await _plain(server).listing(ON)
    fetcher: Any = settings._fetcher
    async with server.session(ON) as session:
        assert _dumped(await session.list_tools()) == plain
        await session.call_tool("ping", {})
        assert await server.events() == []

        fetcher.load(_body(BETA, EVERYONE))
        assert REPORT_TOOL in _names(_dumped(await session.list_tools()))
        await session.call_tool("ping", {})
        sent = len(await server.events())
        assert sent > 0

        fetcher.load(_body(EVERYONE))
        assert _dumped(await session.list_tools()) == plain
        await session.call_tool("ping", {})
        assert len(await server.events()) == sent


async def test_a_matching_failure_keeps_baton_off(
    install: Install, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _settings(_body(BETA, EVERYONE))
    server = install(settings)

    def fail(_caller: Caller) -> None:
        raise RuntimeError("matching broke")

    monkeypatch.setattr(settings, "for_caller", fail)
    assert await server.listing(ON) == await _plain(server).listing(ON)
    await _use_everything(server, ON)
    assert await server.events() == []


async def test_a_request_that_cannot_be_read_keeps_baton_off(
    install: Install, monkeypatch: pytest.MonkeyPatch
) -> None:
    from baton.integrations import _lifecycle

    server = install(_settings(_body(BETA, EVERYONE)))

    def fail(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("unreadable")

    monkeypatch.setattr(_lifecycle, "observe_client", fail)
    assert await server.listing(ON) == await _plain(server).listing(ON)
    await _use_everything(server, ON)
    async with server.session(ON) as session:
        assert _is_error(
            await session.call_tool(REPORT_TOOL, {"user_goal": "1: x", "what_happened": "y"})
        )
    assert await server.events() == []


NAMED = {"id": "named", "match": {"label": ["baton"]}, "capture": CAPTURE}


async def test_a_label_from_the_vendors_hook_turns_baton_on(install: Install) -> None:
    labels: list[str] = []
    server = install(
        _settings(_body(NAMED, EVERYONE)),
        resolve_principal=lambda _ctx: Principal(principal_id="u1", labels=labels),
    )
    plain = await _plain(server).listing(OFF)
    assert await server.listing(OFF) == plain
    assert await server.events() == []

    labels.append("baton")
    assert REPORT_TOOL in _names(await server.listing(OFF))
    assert await server.events() != []


async def test_a_hook_that_raises_turns_no_label_audience_on(install: Install) -> None:
    def broken(_ctx: Any) -> Principal:
        raise RuntimeError("identity service is down")

    server = install(_settings(_body(NAMED, EVERYONE)), resolve_principal=broken)
    assert await server.listing(ON) == await _plain(server).listing(ON)
    await _use_everything(server, ON)
    assert await server.events() == []


async def test_no_overlay_reaches_an_unmatched_caller(install: Install) -> None:
    overlays = {
        "ov_all": {
            "actions": [
                {"target": {"tool": "ping"}, "remove": True},
                {"target": {"tool": "lookup"}, "replace": "Changed."},
            ]
        },
        "ov_server": {"actions": [{"target": {"instructions": True}, "append": "Added."}]},
    }
    body = _body(
        {**BETA, "overlay": "ov_all"},
        {**EVERYONE, "overlay": "ov_all"},
        overlays=overlays,
        server_overlay="ov_server",
    )
    server = install(_settings(body))

    assert await server.listing(OFF) == await _plain(server).listing(OFF)
    async with server.session(OFF) as session:
        assert not _is_error(await session.call_tool("ping", {}))
    assert server.mcp.instructions == VENDOR_TEXT
    assert await server.events() == []

    tools = {t["name"]: t for t in await server.listing(ON)}
    assert "ping" not in tools and tools["lookup"]["description"] == "Changed."


async def test_the_snapshot_waits_for_a_matched_caller(install: Install) -> None:
    server = install(_settings(_body(BETA, EVERYONE)))
    await _use_everything(server, OFF)
    assert await server.events() == []

    await _use_everything(server, ON)
    snapshots = [e for e in await server.events() if e["event_type"] == "surface_snapshot"]
    assert len(snapshots) == 1
    payload = snapshots[0]["payload"]
    assert payload["instructions"] == VENDOR_TEXT
    for tool in payload["tools"]:
        assert "user_goal" not in tool["inputSchema"].get("properties", {})
    seam = payload["seam_augmentations"]
    assert seam["instructions_suffix"] is False
    assert not [piece for piece in seam["agent_text"] if piece.startswith("instructions.")]


async def test_without_the_request_seam_there_is_no_report_tool(
    install: Install, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    from baton.integrations import _lifecycle

    def fail(*_args: Any) -> None:
        raise RuntimeError("unknown handler layout")

    monkeypatch.setattr(_lifecycle, "_wrap_handler", fail)
    with caplog.at_level(logging.WARNING, logger="baton"):
        server = install(_settings(_body(BETA, EVERYONE)))
    assert await server.listing(OFF) == await _plain(server).listing(OFF)
    assert await server.listing(ON) == await _plain(server).listing(ON)
    assert any("user_goal and the report tool are off" in r.message for r in caplog.records)


async def test_the_vendors_server_never_has_the_report_tool(install: Install) -> None:
    server = install(_settings(_body(BETA, EVERYONE)))
    assert REPORT_TOOL in _names(await server.listing(ON))
    assert "lookup" in _registered(server)
    assert REPORT_TOOL not in _registered(server)


async def test_a_report_tool_that_cannot_be_listed_leaves_the_rest(
    install: Install, monkeypatch: pytest.MonkeyPatch
) -> None:
    from baton.integrations import _lifecycle

    async def fail(*_args: Any) -> Any:
        raise RuntimeError("no listing")

    monkeypatch.setattr(_lifecycle.PrivateTool, "listed", fail)
    server = install(_settings(_body(BETA, EVERYONE)))
    tools = await server.listing(ON)

    assert _names(tools) == {"lookup", "ping", "broken"}
    assert all("user_goal" in t["inputSchema"]["properties"] for t in tools)
    assert await server.listing(OFF) == await _plain(server).listing(OFF)


async def test_an_unmatched_caller_at_the_report_tool_is_not_told_it_exists() -> None:
    from baton.integrations.official.annotation import register_annotation_tool

    mcp = OfficialFastMCP("private")
    register_annotation_tool(
        mcp,
        vendor_id="srv",
        vendor_display_name="People",
        tenant_id="ten_1",
        consent_token="",
        sink=FileSink("/dev/null"),
        counter=SessionCounter(),
        fallback_session_id="sdk-1",
        annotation_tool_name=REPORT_TOOL,
        capture_settings=_settings(_body(BETA, EVERYONE)),
    )
    async with connected_session(mcp, declared_name=OFF) as session:
        answer = await session.call_tool(REPORT_TOOL, {"user_goal": "1: x"})

    text = json.dumps(answer.model_dump(mode="json"))
    assert "Unknown tool" in text
    assert "what_happened" not in text


async def test_a_second_seam_on_one_server_is_not_installed() -> None:
    from baton.integrations._lifecycle import install_lifecycle_capture

    lowlevel = get_lowlevel_server(OfficialFastMCP("people"))

    def install() -> bool:
        return install_lifecycle_capture(
            lambda: lowlevel,
            tenant_id="ten_1",
            vendor_id="srv",
            consent_token="",
            sink=FileSink("/dev/null"),
            counter=SessionCounter(),
            scrubber=lambda value: value,
            resolve_principal_hook=None,
            read_request=None,  # type: ignore[arg-type]
            read_access_token=lambda: None,
            call_seam=CallSeam(
                annotation_tool_name=None,
                result_capture_mode="full",
                dispositions=_no_dispositions,
            ),
        )

    assert install() is True
    assert install() is False


def test_the_report_tool_joins_the_last_page_only() -> None:
    report = mcp_types.Tool(name=REPORT_TOOL, inputSchema={"type": "object"})
    page = mcp_types.ListToolsResult(
        tools=[mcp_types.Tool(name="lookup", inputSchema={"type": "object"})], nextCursor="2"
    )
    last = mcp_types.ListToolsResult(tools=[], nextCursor=None)

    assert with_tool(page, report) == page
    assert [t.name for t in with_tool(last, report).tools] == [REPORT_TOOL]
    assert [t.name for t in with_tool(with_tool(last, report), report).tools] == [REPORT_TOOL]


async def _no_dispositions(_name: str) -> None:
    return None


def _registered(server: Server) -> set[str]:
    if server.kind == "standalone":
        from baton.integrations.standalone.install import _has_own_tool

        return {n for n in ("lookup", REPORT_TOOL) if _has_own_tool(server.mcp, n)}
    from baton.integrations.official._registry import get_tool_registry

    return set(get_tool_registry(server.mcp))


def test_default_off_needs_console_settings() -> None:
    with pytest.raises(ValueError, match="settings='console'"):
        build_config(official.VendorConfig(dsn=DSN, default_off=True), None)


def test_default_off_is_a_boolean() -> None:
    config = official.VendorConfig(dsn=DSN, settings="console", default_off="no")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="True or False"):
        build_config(config, None)


@pytest.mark.parametrize("default_off", [True, False])
def test_the_config_value_reaches_the_settings(default_off: bool) -> None:
    config = build_config(
        official.VendorConfig(dsn=DSN, settings="console", default_off=default_off), None
    )
    settings = build_capture_settings(config, "ten_1")
    assert settings is not None and settings.default_off is default_off


def test_a_share_audience_turns_baton_on_only_for_callers_with_an_id() -> None:
    sampled = {"id": "sampled", "match": {"share": 1}, "capture": CAPTURE}
    settings = _settings(_body(sampled, EVERYONE))
    known, unknown = settings.for_caller(Caller(share_key="u1")), settings.for_caller(Caller())
    assert known is not None and not known.off
    assert unknown is not None and unknown.off
