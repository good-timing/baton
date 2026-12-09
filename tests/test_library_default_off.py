"""``Client(default_off=True)``: Baton is on only for callers an audience's rule
matches, on ``serve()`` and on the direct calls (SPEC §5.6)."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable, Iterator
from typing import Any

import pytest

from baton import AsyncClient, Client, Principal
from baton._capture_settings import CaptureSettings
from tests.test_library_serve import (
    DSN,
    GOAL,
    REPORT,
    Harness,
    Vendor,
    _call,
    _CollectingSink,
    _Fetcher,
    _initialize,
    _list,
    _names,
    _tool,
)

CAPTURE = {"goal": "required", "reports": "on", "results": "full"}
EVERYONE = {"id": "everyone", "match": {}, "capture": CAPTURE}
BETA = {"id": "beta", "match": {"label": ["beta"]}, "capture": CAPTURE}
WITH_BETA = {"version": 4, "audiences": [BETA, EVERYONE]}
EVERYONE_ONLY = {"version": 4, "audiences": [EVERYONE]}

TESTER = Principal(principal_id="tester", labels=["beta"])
REVIEWER = Principal(principal_id="reviewer")

CLIENTS = pytest.mark.parametrize("make", [Client, AsyncClient], ids=["sync", "async"])


@pytest.fixture
def sink(monkeypatch: pytest.MonkeyPatch) -> _CollectingSink:
    collecting = _CollectingSink()
    monkeypatch.setattr("baton.client.HttpSink", lambda *_, **__: collecting)
    return collecting


@pytest.fixture
def harness(
    make: Any, sink: _CollectingSink, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Callable[..., Harness]]:
    made: list[Harness] = []

    def build(document: dict[str, Any] | None = WITH_BETA, **kwargs: Any) -> Harness:
        fetcher = _Fetcher(document)
        monkeypatch.setattr(
            "baton.client.console_settings",
            lambda _dsn, _tenant, vendor_id, _refresh, *, default_off: CaptureSettings(
                vendor_id=vendor_id,
                fetcher=fetcher,  # type: ignore[arg-type]
                default_off=default_off,
            ),
        )
        options = {
            "dsn": DSN,
            "settings": "console",
            "vendor_display_name": "Sunny",
            "default_off": True,
            **kwargs,
        }
        made.append(Harness(make, **options))
        return made[-1]

    yield build
    for h in made:
        h.close()


def _plain(vendor: Vendor, message: dict[str, Any]) -> Any:
    return Vendor(vendor.tools)(message)


# --- a caller Baton is off for --------------------------------------------------


@CLIENTS
@pytest.mark.parametrize(
    ("document", "principal"),
    [
        (WITH_BETA, REVIEWER),
        (WITH_BETA, None),
        (EVERYONE_ONLY, TESTER),
        (None, TESTER),
    ],
    ids=["unmatched", "no-principal", "everyone-only", "not-loaded"],
)
def test_an_off_caller_gets_the_plain_server_and_sends_nothing(
    harness: Any,
    sink: _CollectingSink,
    document: dict[str, Any] | None,
    principal: Principal | None,
) -> None:
    h = harness(document)
    vendor = Vendor()
    for message in (_initialize(), _list()):
        assert h.serve(message, vendor, principal=principal) == _plain(vendor, message)
    h.serve(_call("find_slots", {"day": "mon"}), vendor, principal=principal)
    assert vendor.seen[-1] == _call("find_slots", {"day": "mon"})
    assert sink.events == []


@CLIENTS
def test_an_off_caller_loses_a_stale_user_goal_unrecorded(
    harness: Any, sink: _CollectingSink
) -> None:
    h = harness()
    vendor = Vendor()
    h.serve(_list(), vendor, principal=TESTER)
    h.serve(_call("find_slots", {"day": "mon", "user_goal": GOAL}), vendor, principal=REVIEWER)
    assert vendor.seen[-1]["params"]["arguments"] == {"day": "mon"}
    assert sink.of("tool_call_start") == []


@CLIENTS
def test_an_off_caller_cannot_use_the_report_tool(harness: Any, sink: _CollectingSink) -> None:
    h = harness()
    vendor = Vendor()
    answer = h.serve(_call(REPORT, {"what_happened": "x"}), vendor, principal=REVIEWER)
    assert vendor.seen == []
    assert answer["result"]["isError"] is True
    assert sink.events == []


@CLIENTS
def test_matching_that_fails_keeps_baton_off(
    harness: Any, sink: _CollectingSink, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_: Any) -> None:
        raise RuntimeError("bad document")

    monkeypatch.setattr(CaptureSettings, "for_caller", broken)
    h = harness()
    vendor = Vendor()
    assert h.serve(_list(), vendor, principal=TESTER) == _plain(vendor, _list())
    h.serve(_call("find_slots", {"day": "mon"}), vendor, principal=TESTER)
    assert sink.events == []


# --- a caller an audience matches ------------------------------------------------


@CLIENTS
def test_a_matched_caller_gets_baton_but_no_instructions(
    harness: Any, sink: _CollectingSink
) -> None:
    h = harness()
    vendor = Vendor()
    assert h.serve(_initialize(), vendor, principal=TESTER) == _plain(vendor, _initialize())
    listed = h.serve(_list(), vendor, principal=TESTER)
    assert _names(listed) == ["find_slots", "legacy_book", REPORT]
    assert "user_goal" in _tool(listed, "find_slots")["inputSchema"]["properties"]
    h.serve(_call("find_slots", {"day": "mon", "user_goal": GOAL}), vendor, principal=TESTER)
    assert vendor.seen[-1]["params"]["arguments"] == {"day": "mon"}
    (start,) = sink.of("tool_call_start")
    assert start["payload"]["call_intent"] == GOAL
    h.serve(_call(REPORT, {"what_happened": "nothing found"}), vendor, principal=TESTER)
    assert len(sink.of("annotation")) == 1


@CLIENTS
def test_without_default_off_every_caller_gets_baton(harness: Any, sink: _CollectingSink) -> None:
    h = harness(default_off=False)
    vendor = Vendor()
    listed = h.serve(_list(), vendor, principal=REVIEWER)
    assert REPORT in _names(listed)
    h.serve(_call("find_slots", {"day": "mon"}), vendor, principal=REVIEWER)
    assert len(sink.of("tool_call_start")) == 1


# --- the direct calls -------------------------------------------------------------


def _direct(h: Harness, principal: Principal) -> list[Any]:
    """``list_tools()``, a trace and an annotation in ``principal``'s session."""
    client = h.client
    if not h.is_async:
        served = client.list_tools(Vendor().tools)
        with client.session(principal=principal):
            with client.trace(tool_name="find_slots") as trace:
                trace.observed({"slots": 1})
            client.annotate(what_happened="x")
        return served

    async def go() -> list[Any]:
        served = await client.list_tools(Vendor().tools)
        with client.session(principal=principal):
            async with client.trace(tool_name="find_slots") as trace:
                trace.observed({"slots": 1})
            await client.annotate(what_happened="x")
        return served

    assert h.loop is not None
    return h.loop.run_until_complete(go())


@CLIENTS
def test_direct_calls_send_nothing_for_an_off_caller(harness: Any, sink: _CollectingSink) -> None:
    h = harness()
    served = _direct(h, REVIEWER)
    assert served == Vendor().tools
    assert sink.events == []


@CLIENTS
def test_direct_calls_record_a_matched_caller(harness: Any, sink: _CollectingSink) -> None:
    h = harness()
    served = _direct(h, TESTER)
    assert served == Vendor().tools
    assert len(sink.of("tool_call_start")) == 1
    assert len(sink.of("tool_call_end")) == 1
    assert len(sink.of("annotation")) == 1


@CLIENTS
def test_without_default_off_list_tools_adds_user_goal(harness: Any, sink: _CollectingSink) -> None:
    h = harness(default_off=False)
    served = _direct(h, REVIEWER)
    assert "user_goal" in json.dumps(served)
    assert len(sink.of("tool_call_start")) == 1


# --- config -----------------------------------------------------------------------


@CLIENTS
def test_default_off_needs_console_settings(make: Any) -> None:
    with pytest.raises(ValueError, match="needs settings='console'"):
        make(dsn=DSN, default_off=True)
    with pytest.raises(ValueError, match="must be True or False"):
        make(dsn=DSN, settings="console", default_off="yes")


@CLIENTS
def test_the_off_switch_does_not_validate_default_off(
    make: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("BATON_DISABLED", "1")
    client = make(default_off="yes")
    if make is Client:
        client.close()
    else:
        asyncio.run(client.aclose())


@CLIENTS
def test_an_off_callers_arguments_and_results_never_reach_the_scrubber(harness: Any) -> None:
    seen: list[Any] = []

    def counting(value: Any) -> Any:
        seen.append(value)
        return value

    h = harness(scrubber=counting)
    vendor = Vendor()
    h.serve(_call("find_slots", {"day": "mon"}), vendor, principal=REVIEWER)
    vendor.call_answer = {
        "jsonrpc": "2.0",
        "id": 3,
        "result": {"content": [{"type": "text", "text": "no slots"}], "isError": True},
    }
    h.serve(_call("find_slots", {"day": "tue"}), vendor, principal=REVIEWER)
    assert seen == []


@CLIENTS
def test_a_matched_callers_snapshot_claims_no_instruction_text(
    harness: Any, sink: _CollectingSink
) -> None:
    document = {
        **WITH_BETA,
        "server_overlay": "ov_1",
        "overlays": {"ov_1": {"actions": [{"target": {"text": "instructions.subagent"}}]}},
    }
    h = harness(document)
    h.serve(_list(), Vendor(), principal=TESTER)
    (snapshot,) = sink.of("surface_snapshot")
    seam = snapshot["payload"]["seam_augmentations"]
    assert seam["server_overlay"] is None
    assert seam["instructions_suffix"] is False
    assert not any(piece.startswith("instructions.") for piece in seam["agent_text"])
    assert "report_tool.description" in seam["agent_text"]
