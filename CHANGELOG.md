# Changelog

All notable changes to the Baton SDK will be documented in this file.

The format is loosely based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project follows [Semantic Versioning](https://semver.org/spec/v2.0.0.html) from 1.0.

**Spec changes** (anything affecting the wire format) are also recorded in `baton-spec`'s `SPEC.md` §13. This file is for the SDK package's user-facing changelog; SPEC §13 is the canonical wire-format change log.

---

## 1.4.0: Baton off unless an audience matches

### Added

- **`VendorConfig(default_off=True)` keeps Baton off except for callers an
  audience matches** by label, client or share. It needs
  `settings="console"`. Everyone does not count, because it matches every
  caller. Any other caller gets no `user_goal`, report tool or overlay, and
  none of their requests sends an event. Baton is also off until settings are
  read and when matching fails, and it adds nothing to the server
  instructions for any caller. The report tool is never registered on the
  vendor's server: Baton adds it to a matched caller's tool list. Without
  `default_off` nothing changes.
- **`Client(default_off=True)` and `AsyncClient(default_off=True)`** do the
  same through `serve()`, matched on the caller (principal, client). The
  direct calls follow it too: `list_tools()` returns your tools unchanged,
  since it cannot tell who is asking, and `trace()` and `annotate()` send
  nothing for a caller Baton is off for.

## 1.3.6: a call end too large to send arrives without its result

### Changed

- **A call's end or error over the 1 MiB batch cap is sent without its
  result** and with `error_body` cut to 2,000 characters, instead of being
  dropped. It carries `result_capture:
  "too_large"` and `result_size_bytes`, the result's size, so the Console
  sees the call end and how large the reply was (SPEC §11.4). An event still
  over the cap without its result is dropped as before.

## 1.3.5: the tool-list snapshot keeps titles and annotations

### Added

- **The standalone `fastmcp` adapter sends `surface_hash` on
  `tool_list_end`**: the hash of the `surface_snapshot` that describes the
  list the client was sent, so the Console knows which tools each session
  saw. Every page of a paged list names the snapshot of the whole list. The
  official `mcp` adapter still sends `null`.

### Changed

- **The official `mcp` adapter's tool-list snapshot keeps each tool's `title`
  and `annotations`** as `tools/list` sends them, so the Console can tell a
  read-only tool from one that may write. A tool without them is unchanged. A
  server whose tools have a title or annotations gets a new `surface_snapshot`
  hash on upgrade, and so one new surface in the Console.

## 1.3.4: the tool-list snapshot carries output schemas

### Added

- **`tool_list_end` has an optional `surface_hash`** (SPEC §11.4.5): the hash of the `surface_snapshot` describing that listing. This package sends it as `null` for now; `@goodtiming/baton-sdk` sends it.

### Fixed

- **The official `mcp` adapter's tool-list snapshot carries each tool's
  `outputSchema`**, as `tools/list` shows it, so the Console can show what a
  tool returns. A tool without one has no `outputSchema` key. A server whose
  tools declare output schemas gets one new snapshot version on upgrade.

## 1.3.3: your instructions kept intact, and keys in capitals hidden

### Fixed

- **Baton's paragraph in the server instructions is written once.** If you
  add text to the instructions after install, before or after Baton's
  paragraph, Baton no longer adds its paragraph a second time. Instructions
  of your own that quote Baton's sentence are left as they are.
- **A key typed in capitals is hidden in DSN errors**, as one in lower case
  already was.
- **The length limit names Baton's report sentence.** Its error says the
  limit is on Baton's own sentence, not on your instructions.
- **`serve()` warns about a report-tool name clash when the client is
  built.** With `tools=[...]` as a list, a tool with the report tool's name
  is found then, not at the first request. The list is still read in full at
  the first request, so tools you add before then are seen.
- **`report_tool()` refuses a blank `vendor_display_name`.** A client given
  one falls back to the vendor id, as for an empty one.

## 1.3.2: the test run's task id

### Added

- **The test run's task id** (experimental, SPEC §2.6). Beside a test
  change, a request's `Baton-Task: <id>` header, or `BATON_TASK=<id>` for the
  whole process, puts the id on events as `capture.task`. It is sent only
  with `capture.candidate`, and from the same place: the header's task goes
  with the header's change, the variable's with the variable's. An id that
  is not 1 to 128 characters from `A-Za-z0-9_.:-` is dropped without a
  warning. `serve(headers=...)` and `session(headers=...)` take the header
  too.

## 1.3.1: keys are never repeated in errors

### Fixed

- **A test key (`baton_tk_`) is never repeated in an error.** A DSN with a
  test key in the wrong place, or a bare test key, is refused with the key
  replaced, as for `baton_pk_` and `baton_sk_` keys. A test key gets no
  warning.
- **An older key with no type letters (`baton_` and 43 characters) is never
  repeated in an error either.** These keys were issued before `baton_pk_` and
  `baton_sk_` and still work. A server named `baton_<something>` is still
  accepted and is not mistaken for a key.

## 1.3.0: test changes by id

### Added

- **Test changes by id** (experimental, SPEC §2.6). With
  `settings="console"`, a request's `Baton-Candidate: <id>` header (HTTP
  only), or `BATON_CANDIDATE=<id>` for the whole process, serves a test
  change the Console stores under that id. Only a test key can fetch one: a
  production key gets one warning and today's settings. The variable is
  fetched at install, waiting up to 5 s, so the change reaches the server
  instructions on stdio too; a header's change is fetched in the background
  the first time its id is seen, and requests get today's settings until it
  arrives. A header's change does not change the server instructions, which
  go out once per connection; test a `server_overlay` change with the
  variable. Baton never refuses to start over a change: one it cannot load,
  or a variable set without Console settings, is logged as an ERROR and
  today's settings apply. Events served under a change carry
  `capture.candidate`. `serve(headers=...)` and `session(headers=...)` take
  the header too.

## 1.2.0: serving MCP yourself

### Added

- **`client.serve(message, dispatch, principal=..., headers=...)`** on
  `Client` and `AsyncClient`, for a vendor whose own code answers MCP
  requests. It wraps the vendor's JSON-RPC dispatch function: `initialize`
  gets Baton's instructions, `tools/list` gets `user_goal` and the report
  tool, and `tools/call` is traced with `user_goal` removed. With
  `settings="console"` the caller's audience applies: goal, reports,
  results and overlays. Baton answers a call to the report tool, and a call
  to a tool the caller's overlay hides gets `Unknown tool: <name>`. Anything
  else goes to `dispatch` unchanged, and a failure in Baton's work serves
  the vendor's own answer.
- **`Client(settings="console")`** reads the Capture page on the library
  path too. The caller's audience is matched on every call.
- **`vendor_display_name` and `report_mode`** on both clients, with the
  same meaning and defaults as on `VendorConfig`.
- **Old wiring left inside `serve()` is logged as an ERROR**, once per
  process: `trace()` in a tool call, or `list_tools()` in a tool list, that
  `serve()` already records. Nothing is raised, and the request is served
  as usual.
- **`tools=`** on both clients: the vendor's full tool list, or a plain
  (not async) function returning it. `serve()` otherwise learns the tools from the lists it serves,
  so a process that has served none removes `user_goal` from every call,
  warning once, and treats the report tool's name as Baton's. Pass it when a tool declares its
  own `user_goal` or has the report tool's name. A slow `tools=` function
  holds up a process's other first requests for at most 1 s.

### Changed

- **`result_capture_mode="off"` now withholds the message of an exception
  raised inside a library trace**, as the MCP adapters do: it may quote what
  the tool fetched. The error event keeps its `error_type` and carries
  `result_capture: "off"`. Text passed to `observed()` by name is still sent.
- **A vendor tool with the report tool's name is kept**, on both MCP
  adapters and in `serve()`. Baton adds no report tool, leaves the report
  sentence out of the instructions, and warns once. On the adapters this
  covers a tool registered on the server itself before install; a tool
  from a mounted server, or one added after install, is not checked. Before, the standalone
  adapter replaced the vendor's tool with Baton's, and the official one
  kept the vendor's but still pointed agents at it as the report tool.
- **A tool whose schema could reject an added property gets no
  `user_goal`**, on the adapters as on the library path: a `$ref` root, a
  `oneOf`/`anyOf`/`allOf` root with no `properties` beside it, or a branch
  with `additionalProperties: false`. Such a tool keeps a `user_goal` its
  schema may take (a property or a `required` name at any depth, or a
  `$ref` outside the schema); from any other, Baton removes `user_goal` and
  leaves the retired names. A tool whose schema Baton cannot read keeps
  every argument.

## 1.1.2: a share samples principals only

### Changed

- **A share samples principals only.** A caller whose `resolve_principal` returns an `Organization` and no `Principal` is no longer placed in a Console share by the organization's id. To target a company, give its `Organization` a label.

## 1.1.1: the snapshot names a server overlay only when the server can apply one

### Fixed

- **`seam_augmentations.server_overlay` is sent only when the install
  reads Console settings** (`settings="console"` with a DSN). In 1.1.0 every
  MCP adapter sent it, as null otherwise, though such a server never applies
  overlays. SPEC §11.4.2 says a producer that does not apply overlays leaves
  it out.

## 1.1.0: overlays change what each audience's agent sees

### Added

- **Overlays** (experimental, SPEC §2.6). With `settings="console"`, the
  Console can change what each audience's agent sees. An audience's overlay
  can add to or replace tool, param and Baton text, hide tools, hide params
  the tool does not require, and mark a param required (the agent sees it as
  required; calls without it still run). `server_overlay` can add to the
  server instructions and add to or replace Baton's sentences there. It
  reaches connections that start after the next request the server handles,
  so on stdio, where the one connection starts first, it does not apply. An
  overlay that can't be read is not applied, with one warning. A bad action
  is skipped on its own, with one warning.
- **`failure_kind: "tool_hidden"`** (SPEC §11.4.3). A call to a tool the
  caller's overlay hides gets the same answer as a call to a tool the server
  doesn't have, and its event records `tool_hidden`. Baton answers it before
  the vendor's own fastmcp middleware runs.
- **`capture.overlay`** on events is the id of the caller's audience
  overlay, and `seam_augmentations.server_overlay` on `surface_snapshot` is
  the server overlay's id (both experimental). A new snapshot is sent when
  the server overlay changes.

### Changed

- **The identity hook runs earlier for some calls.** When any audience
  hides a tool, every call to that tool resolves the caller in Baton's
  `tools/call` handler, before the vendor's fastmcp middleware and before
  fastmcp's per-call context exists. A `resolve_principal` that reads that
  context, or state the vendor's middleware sets, sees nothing for those
  calls.

## 1.0.1: the snapshot names the text Baton showed the agent, and Console settings are stable

### Added

- **`surface_snapshot` says what Baton's own text was** (experimental, SPEC
  §11.4.2). `seam_augmentations.agent_text` holds each piece the agent was
  shown: the instructions' sentences, the `user_goal` description, and the
  report tool's description and refusal. A piece not shown is left out. On
  the library path, the pieces the vendor serves itself are null.

### Changed

- **Console settings and labels are stable.** `VendorConfig(settings=...,
  settings_refresh_s=...)`, the `labels` of `Principal` and `Organization`,
  and the `labels` and `capture` fields on events (with `CaptureObserved`)
  now follow semver. `ClientReportEvent` stays experimental.

## 1.0.0: agent reports on your own API, and every sink written off the tool call

**Stable from 1.0.** This package follows semver: a breaking change to the
public API (README, "What is public") is a new major. The wire format only
grows (SPEC §13). The experimental items below may change in a minor.

### Added

- **`baton.report_tool()` for agent reports on your own API.** It returns the
  report tool the MCP adapters register, as data, with its name, description,
  input schema, refusal text and server instructions.
  `annotate_kwargs(arguments)` turns an agent's call into the arguments for
  `client.annotate(...)`, and returns `None` when the call is not a report.
  See "Agent reports on your own API" in the README (SPEC §5.6).

### Changed

- **Every sink is written off the tool call.**
  - `StdoutSink`, `FileSink`, `MultiSink` and your own `Sink` now sit behind
    a queue of 1000 events. Baton writes it from its own thread and event loop.
  - A slow or stuck sink no longer slows a tool call or a traced call.
  - When the queue is full, the oldest event is dropped and counted
    `buffer_full`, with one `UserWarning`.
  - A write that raises drops its event. It is counted `write_failed` and
    logged once.
  - `flush()` and `aclose()` write what is queued first, within SPEC §11.2
    rule 7's limit (3 seconds by default). Close counts what is left
    `unsent_at_close`.
  - Each event is copied when it is queued, so your later changes to a
    params or result object do not reach the sink. An event that cannot be
    copied is dropped, counted `encode_failed` and logged once.
  - A surface snapshot counts as sent once it is handed to the queue. If your
    sink then fails to write it, it is not sent again.
  - `BatonHandle.sink` is still the sink you passed. `HttpSink` is unchanged.
  - Your own tests should call `handle.flush()` (or `client.flush()`, or
    `flush()` on what `create_baton()` returns) before they read your sink,
    because events reach it after the call returns. Flush keeps the same time
    limit, so a sink slower than that can still be read short.
  - **If your own sink holds a connection made on your event loop**, such as
    an aiohttp session, open it inside `write` instead. `write` now runs on
    Baton's loop.
  - Known gap: the copy is made inside the tool call, so a large result
    adds the time of one deep copy to its call.
  - Known gap: `handle.sink.flush()` and `handle.sink.aclose()` skip the
    queue. Call `handle.flush()` and `handle.aclose()` instead.
  - Known gap: a `MultiSink` holding an `HttpSink` puts that sink behind two
    queues.
  - Known gap: a sink given to several installs or clients gets one queue for
    each. Closing one closes the sink, and the others' queued events are then
    dropped as `after_close`.
- **What is public is written down** (README, "What is public"): the names in
  `__all__` of `baton`, `baton.client`, `baton.identity`, `baton.scrub`,
  `baton.sinks`, `baton.events` and the adapter packages. `baton.identity` and
  `baton.scrub` now have an `__all__`. Everything else is internal.
- **`baton` exports `BatonHandle`, `PrincipalResolutionContext`,
  `ResolvePrincipalHook` and `ResultCaptureMode`**, so a typed hook or a
  handle needs no adapter path.
- **`SessionResolutionContext` is now `PrincipalResolutionContext`**, the name
  `baton-ts` uses: it is what `resolve_principal` receives. The old name stays,
  as the same class, on the adapter paths.
- **`ResultCaptureMode`, `VendorConfig.intent_param_mode` and `report_mode`
  are typed as `Literal`s** of the values they already accepted, and so is
  `Client(result_capture_mode=...)`.
- **Experimental:** `VendorConfig(settings=..., settings_refresh_s=...)`,
  `Principal.labels`, `Organization.labels`, the events' `labels` and
  `capture` with `CaptureObserved`, and `ClientReportEvent` with
  `ClientReportPayload`. They may change in a minor release.

### Removed

- **`baton.integrations.client_observed` and
  `baton.integrations.identity_adapter` are now `_client_observed` and
  `_identity_adapter`.** They were internal; nothing documented imported them.

## 0.9.7: the off warning names tool_list_error, and a batch takes events encoded meanwhile

### Changed

- **The `result_capture_mode="off"` warning names `tool_list_error`.** Your
  own code can run when a client lists tools, as a list handler or as fastmcp
  middleware. If it raises, its message is sent as it is, the same as for a
  failed resource or prompt request.

### Fixed

- **A batch that goes also takes the events written while the sending thread
  was encoding the ones before it.** They were left for the next request, so a
  flush right after a few writes could send two requests where one would do.
  No event was lost.

## 0.9.6: create_baton, and capture settings from the Console

### Added

- **`baton.create_baton()` for servers built per request.** Create one at
  startup, call `.wrap(server)` on each new server, and `await .aclose()` once
  at shutdown, as `baton-ts`'s `createBaton()` does. The servers share one
  sink, one sequence counter and one record of the tool surface, so the surface
  is sent once and no sender is started per request. Each server keeps its own
  session. The config is checked at
  `create_baton`. `install_baton` is unchanged for vendors; inside, it is now
  "check, then attach one server".
- **Labels on callers.** `Principal(labels=...)` and
  `Organization(labels=...)` take up to 20 names, sent on every event the
  caller makes as `labels` (SPEC §11.4). Send only names you are happy for
  Baton to see.
- **Capture settings from the Console.** With `VendorConfig(settings="console")`
  the SDK reads the settings saved on the Console's Capture page every
  `settings_refresh_s` seconds (60 by default, at least 15), and they can
  differ by label, client or a share of callers (SPEC §2.6). `results` applies
  to the next call. `goal` and `reports` apply to the next `tools/list`, where a
  caller with reports off does not see the report tool. Each event says which
  settings it ran under in `capture`. Until the first read succeeds, and when
  nothing is saved, the config's own values apply. One `create_baton()` reads
  once for all its servers.

### Changed

- **The session counter keeps at most 4096 sessions.** It forgets the least
  recently used one, so a long-lived process with very many sessions no
  longer grows without limit. A session named by the client's
  `mcp-session-id` is now numbered by the clock in microseconds, so its
  `sequence_number` keeps rising after it is forgotten; it no longer counts
  from 1. Order within a session is unchanged. Sessions the SDK minted
  still count from 1. (SPEC §11.2 rule 5.)
- **At close, the loss count is best effort.** An event still being sent
  when close runs out of time may be counted `unsent_at_close` even if it
  arrives. (SPEC §11.2 rule 8.) No code change: this is what the SDK did.
- **`report_mode` is `"on"` by default with `settings="console"`.** It stays
  `"off"` by default otherwise. Set `report_mode="off"` for no report tool. The
  Console then cannot turn reports on.

## 0.9.5: with no DSN, your server starts

### Changed

- **With no DSN, `install_baton` installs nothing and your server starts.**
  When there is no `dsn`, no `BATON_DSN`, no `vendor_id`, no `tenant_id` and
  no sink, it logs a warning and returns a handle whose `aclose()` does
  nothing (SPEC §11.2 rule 10). A `BATON_TENANT_ID` left in the environment
  does not count. Before, it raised `ValueError`, so an unset
  `BATON_DSN` on a customer's machine stopped the server. A server of the wrong
  kind, or a setting whose value is not valid, still raises. `baton.Client` is
  unchanged.

### Fixed

- **A prompt get or resource read that pauses for the client's input is one
  request** (SPEC §11.4.4), on both adapters with mcp 2.x / fastmcp 4.x, as a
  paused tool call already was. The paused round sends no `*_end`, and the
  round that resumes it sends no `*_start`. Before, each round was a request
  of its own. The end's `duration_ms` is the last round's. When the client
  speaks a protocol older than 2026-07-28 the pause fails: fastmcp raises,
  which Baton records as usual, and mcp's official server fails it after
  Baton's seam returns, so Baton sends the `*_error` with mcp's message.
- **A tool call that pauses for a client older than 2026-07-28 now ends in
  `tool_call_error`**, on both adapters. mcp or fastmcp fails such a pause after
  Baton's code returns, so before it sent a `tool_call_start` and nothing else.
  The error is the one the client gets: fastmcp's own `MCPError`, which Baton
  records from the request, or on the official server mcp's fixed message.
- **A loss report waiting for another tenant no longer shrinks batches**
  (SPEC §11.4.7). A due `client_report` holds a batch place only in a batch
  it can ride: one whose events have its `tenant_id` and `vendor_id`. Before,
  every batch kept a place for it, so batches of another tenant carried 99
  events. Such a report also no longer makes those events go early: they
  wait the usual 5 seconds, or for 100 events, instead of going one small
  batch per round trip.
- **A loss report goes first when the next event does not fit beside it**
  (SPEC §11.4.7). The report is sent alone and the event goes in the next
  batch. Before, the event went and the report waited, so a steady stream of
  events near 1 MiB could hold the report back for good.

## 0.9.4: events are sent in batches

### Changed

- `HttpSink` sends events in batches to `POST /v0/events/batch` (SPEC §2.5), up to 100 events and 1 MiB per request. A batch goes when 100 events wait, when the next event would take it over 1 MiB, or 5 seconds after the oldest waiting event was written. So an event can reach the collector up to 5 seconds later than before. `flush()` and `aclose()` still send at once, and a normal exit still sends what is waiting. A process killed without close can lose up to those 5 seconds of events. `HttpSink(flush_interval_seconds=...)` changes the wait.
- A collector without the batch endpoint (it answers 404 or 405) still works: the sink switches to one event per request to `/v0/events` for the rest of the process. On 413 the sink splits the batch in two. An event that alone is over 1 MiB is never sent and is counted `refused`. A 429 with a `Retry-After` in whole seconds makes the sink wait that long, from 1 to 60 seconds; a 429 with any other `Retry-After`, or none, is retried like a 5xx. A failed batch is retried by the timer, not only by the next write.
- `HttpSink` now sends from its own background thread with `urllib3`, so `write()` never waits on the network. No log line per request lands in your log any more: httpx wrote one at INFO for every POST, and urllib3 logs requests only at DEBUG.
- Dependencies: `httpx` is no longer a dependency. `urllib3>=1.26` and `certifi` are new ones. certifi keeps the same trusted certificates httpx used. Proxies set in the environment (`HTTPS_PROXY`, `ALL_PROXY`, `NO_PROXY`, with or without a scheme and a user and password) are still used; a proxy value that cannot be used gives one warning, and the sink sends without it. `baton-sdk[http]` now installs urllib3.

## 0.9.3: an event after close is counted as after_close

### Fixed

- An event recorded after `handle.aclose()` on the MCP install path is now counted as `after_close` and logged once, as SPEC §11.2 says. Before, it was counted as `write_failed` and logged with a traceback for every event. Baton's sinks raise the new `baton.sinks.SinkClosedError`, a `RuntimeError`, on a write after close; a vendor sink can raise it too to get the same handling. This covers surface snapshots too, and a `MultiSink` with one closed sink still delivers to the others without counting a loss.

## 0.9.2: lost events are counted and reported, and blank means White_Space

### Added

- The SDK counts every event it does not deliver, by reason: `buffer_full`, `refused`, `encode_failed`, `write_failed`, `after_close` and `unsent_at_close`. An event left unsent when the process exits without `aclose()` is warned about, not counted, because no report can follow it. The counts are internal for now. After a loss, the first event `HttpSink` delivers logs one warning naming what was lost, at most once a minute, such as "delivering again; 3 event(s) lost before this: buffer_full 1, refused 2.". A run that loses nothing logs nothing new.
- `HttpSink` sends a `client_report` event (SPEC §11.4.7) with this process's lost-event counts by reason. It is sent only after a delivery, only when the counts changed, at most once a minute, and never at close. A healthy run sends none. A lost report is not counted, and a collector that answers it with 400 or 422 gets no more reports from that sink. The report is sent beside the event queue, so it never delays an event or a close. A forked child gets its own report id and starts its counts at zero. `baton.events` has `ClientReportEvent`.

### Changed

- A `vendor_id` or `annotation_tool_name` that ends in a newline now raises `ValueError` at install, as any other invalid one does. Before, the check used `re.match` with `$`, which accepts one trailing `\n`, so the newline reached the tool name. A value read from a file or a secret may end in one; strip it before passing it in.
- `HttpSink` warns about a refused event at most once a minute for each HTTP status, so a collector that refuses every event no longer writes one warning per event. The next warning for that status says how many were refused since the last one, a new status warns at once, and `aclose()`, or the exit flush when the vendor never closes the sink, logs the count still unwarned. Every refused event is still counted as `refused`. The collector's text in the warning now has backslashes and control, format and line-separator characters written as `\u{hex}`, so it cannot break or recolour the vendor's log, as in `baton-ts`.
- The shutdown warning about work still running says how many tasks were cancelled. It used to call them event writes, which overcounted; the events among them are now counted as `unsent_at_close`.

- The scrubber's patterns use SPEC §7's fixed sets. A digit is `0`–`9`, a word boundary is ASCII, and whitespace is space, tab, LF, CR, FF and `U+00A0`. So `"éjane@example.com"` is now scrubbed, as in `baton-ts`, and a card or phone number in other digits, such as Arabic-Indic, is no longer matched. Any space outside the set, such as a thin space (`U+2009`), an em space or a vertical tab, no longer separates a phone number or a bearer token, so such a value is no longer redacted. Coordinates in `_meta` follow the same digit set.
- A closed `Client` or `AsyncClient` no longer raises `RuntimeError` when used. `trace()`, `annotate()` and `list_tools()` still work, their events are dropped, and the client logs one warning. `list_tools()` still returns the served list. Before, the raise reached the vendor's own code, which SPEC §11.2 forbids.
- A second `close()` or `aclose()` called while the first is still running now waits for it to finish. Before, it returned at once, before the sink was closed, so a caller could exit with events still unsent. (SPEC §11.2.)
- `runtime_meta`, and the `meta` a `resolve_principal` hook reads, now hold only what the client sent in `_meta`. On `mcp` 1.x every request gained `"progressToken": null` when the client sent no progress token, because the SDK filled in every field its `Meta` model declares. A `null` the client really sent is kept.

### Fixed

- Blank means empty after removing Unicode `White_Space`, as SPEC §11.4 says, for a session or turn id, an intent, an annotation's account, a principal or organization id, an OAuth `sub` or `email`, a DSN, an error result's text and `BATON_DISABLED`. Before, `str.strip()` also removed `U+001C`–`U+001F`, which the Go SDK keeps. So a value made of those characters is no longer blank, and `BATON_DISABLED="0\x1c"` no longer reads as `0`. A server name is still read the way the Console reads it.
- Standalone `fastmcp` 2.x and 3.x: a tool result that breaks the tool's output schema is now `tool_call_error` with `failure_kind: "output_schema_mismatch"`. Before, Baton recorded `tool_call_end`, but the `mcp` 1.x server underneath checks the result after `fastmcp`'s middleware has run and sends the client an error. Baton now sends a call's end event after the server has answered. If a vendor middleware placed outside Baton's turns a success into an error result, it is recorded the same way, with the same `failure_kind`. On `fastmcp` 4.x the server still returns a success, so Baton still records one.
- Standalone `fastmcp` 4.x: if a vendor middleware placed outside Baton's raises or returns an error after the tool has returned, the call is now `tool_call_error` with no `failure_kind`. A raise is recorded like a raise from the tool. Before, Baton recorded `tool_call_end`, but the client got an error.
- The sync `Client` never holds a vendor thread for good (SPEC §11.2). `close()` and `flush()` return within the sink's shutdown budget (3 seconds by default) plus half a second, and never raise a sink's error. `close()` first lets event writes already under way finish, then closes the sink with the time left of that same budget, so `HttpSink` still logs its count of unsent events. Time a sink of the vendor's takes on a write, alone or beside `HttpSink` in a `MultiSink`, is taken from that budget; one whose write never finishes uses it up, and its own `aclose()` then gets the half second. A sink that takes over 1 second on one event costs that one wait: later events are queued without waiting until it answers, and are still delivered. A thread sending while another closes the client, and a `close()` called from a signal handler during `close()`, no longer hang.
- `AsyncClient.flush()` / `aclose()` and the adapters' `BatonHandle.flush()` / `aclose()` now have the same limit (SPEC §11.2 rule 7): the sink's shutdown budget plus a quarter second. Before, a sink that never answered held them for good, and a sink's error reached the vendor's code; now it is logged. `HttpSink`'s budget is `shutdown_flush_timeout_seconds` (3 seconds by default; a value that is not a number from 0 to about 24 days (2^31 - 1 ms, as in `baton-ts`) is replaced by 3, with a warning), and a `MultiSink` gets its longest sink's. While a collector is stuck, a later `flush()` returns at once; `aclose()` gives the stuck drain the time left, then logs how many events were left unsent.

---

## 0.9.1: organization, and a tool call refused before it runs is captured

### Added

- A tool call that fails before the tool's handler runs, such as one a server subclass's own `call_tool` refuses, is now sent as `tool_call_start` + `tool_call_error` with `failure_kind: "refused"` (or `"unknown_tool"` for an unregistered tool on the official `mcp` adapter). Before, it produced no event. `user_goal` is now stripped before any vendor code sees the call, including a subclass's `call_tool`. (SPEC §11.4.3, §13.)
- `organization`: the company or workspace the caller belongs to. A `resolve_principal` hook can return `Principal(..., organization=Organization(organization_id=..., display_name=...))`, or `Organization(...)` alone when it knows only the company. Both MCP adapters send it as a new optional envelope member beside `principal`. Either one is dropped alone when unusable. The library API's `client.session(principal=...)` takes the same values. (SPEC §11.4, §11.5.1, §13.)

---

## 0.9.0: proactive mode and intent_param_mode="off" are removed

### Removed

- `VendorConfig.proactive_mode` is removed. A `VendorConfig` that passes it now fails at construction with a `TypeError`. The annotation tool refuses a call with no `what_happened` in every configuration, as it did by default, and the text an agent reads under `report_mode="on"` and `"off"` is unchanged. (SPEC §5.1.2, §13.)
- `intent_param_mode="off"` is removed. Install now raises a `ValueError` for it, because nothing else would capture what the user is trying to do. Use `"required"` (the default) or `"optional"`. (SPEC §5.1.2, §13.)

---

## 0.8.24: shorter report text with report_mode="on"

### Changed

- With `report_mode="on"` and `proactive_mode="off"`, Baton's text is shorter: the server instructions are one sentence pointing at the annotation tool, followed by the subagent sentence, and the annotation tool's description holds when to report, how to recover after a report, and the fields. For a vendor named "Toybox Pantry" the two together are 1,694 characters, down from 2,783. `proactive_mode="on"` and the default `report_mode="off"` are unchanged. (SPEC §5.1.2.)

- The retired `expected_result` / `overall_task` are still recorded as `call_expected` / `call_workflow`. The removal planned for 0.8.24 is postponed to a later release. (SPEC §13.)

### Fixed

- The MCP adapters now remember only the last 256 tool-list snapshots they sent, as the library API already did. A tool list that differs per caller grew that memory for as long as the server ran. A snapshot that drops out is sent again; the Console stores it once. (SPEC §11.4.2.)

---

## 0.8.23: reports are opt-in; the library API serves an MCP server you built yourself

### Changed

- The MCP adapters no longer register the annotation tool by default. A new `VendorConfig.report_mode` turns it on: `"off"` (default) registers no tool, and the server instructions are `baton.INTENT_INSTRUCTIONS` alone, the sentence that passes the message number to subagents, below your own instructions. `"on"` restores 0.8.22's tool and instructions exactly. Each call's goal still reaches your dashboard through `user_goal`, which is unchanged. `proactive_mode` has no effect unless `report_mode="on"`, and warns if set without it. `intent_param_mode="off"` now needs `report_mode="on"` and `proactive_mode="on"`, or install raises. To keep receiving agent reports, set `report_mode="on"`. (SPEC §5.1, §13.)

### Added

- A server that handles MCP's JSON-RPC itself, with no FastMCP or `mcp` server object for `install_baton` to wrap, can now get what the adapters add through the library API. `client.list_tools(tools, server_info=..., capabilities=..., instructions=...)` returns your tools with `user_goal` added as the adapters add it, and sends a snapshot of your own tool list. `baton.INTENT_INSTRUCTIONS` is the sentence for your `initialize` result. `client.session(meta=...)` takes the request's `_meta`, so the client's conversation and turn ids reach your events, scrubbed. The README's "Serving MCP yourself" section shows the four places the code goes. (SPEC §5.6.)

### Fixed

- Installing Baton twice on a `fastmcp` server no longer drops the subagent sentence from the instructions after the first tool listing, and no longer records each call twice. Tool calls and listings stay with the first install's capture, as on the official `mcp` adapter.

## 0.8.22: one numbered `user_goal` instead of three injected fields

### Changed

- Both MCP adapters inject one param, `user_goal`, written as `'<n>: <what this call is for>; success is <what its result should show>'`, where `n` numbers the user's message. `expected_result` and `overall_task` are no longer injected, and the annotation tool no longer takes them. A tool call that still sends them, from a client with an old tool list, is served: they are removed from the arguments unless the tool declares them, and recorded as `call_expected` / `call_workflow` so the turn number still reaches the Console. That recording is removed in 0.8.24. The sub-agent sentence names `user_goal`. `INTENT_PARAMS` has one entry. (SPEC §13, §11.5.1 rule 2.)
- Events carry the number and success clause in `call_intent`; the MCP adapters set `call_expected` and `call_workflow` only for a client still sending the retired names.

## 0.8.21: one session per call on stateless HTTP, kept instructions, no unscrubbed deep values

### Fixed

- **On HTTP with no session to read, each request is its own session**
  (SPEC §3.4 rung 5). Stateless streamable HTTP, SSE on the official `mcp`
  adapter, and any HTTP connection on mcp 2 used to put every caller of the
  server into one install-time session. Each request now gets its own
  `sdk-` id, with `session_id_origin: "minted"`; a tool call's start and end
  share it. Its `sequence_number` comes from the clock, so the per-session
  counter no longer grows by one entry per request. stdio and in-memory
  servers keep one session per process, as before.
- **`install_baton` keeps your server instructions.** It used to write over
  them. Its own text now goes below yours, after a blank line, and it logs a
  warning when the two together pass the ~2,087 characters Claude Code
  keeps, because the runtime then cuts the end of Baton's text.
- **The scrubber no longer sends deep values unscrubbed.** A value 10 or
  more levels deep went out as is. An object or array there is now sent as
  `"[REDACTED:depth-limit]"`, counted in `Scrubber.counts["depth_limit"]`, and
  logged once per scrubber. A plain value there is scrubbed as usual.

### Changed

- **After reporting a failed call, the agent is told to carry on.** The
  instructions' error paragraph now ends: "Then keep going: work out why the
  call failed, fix the input, and try again. Do not repeat the same failing
  call. Reporting is not a substitute for recovering." Without it, an agent
  could report the error and then stop the user's task. The instructions grow
  by about 160 characters.
- **`result_capture_mode="off"` withholds a raised exception's message,
  unless it is a `ToolError`.** A tool's error message is its answer when it
  fails, and it was sent in every mode. Under `"off"` it is now `""`, with
  `result_capture: "off"` on the event. Raise your MCP library's `ToolError`
  for a message you want the agent and Baton to see. A `ToolError` raised
  `from` another exception is withheld, because fastmcp wraps every exception
  that way; write `raise ToolError(...) from None` to have it sent.
  `error_type` and timing are still sent, and `"full"` is unchanged.
- **On `fastmcp`, `error_type` names the exception your tool raised.** It was
  `"ToolError"` for every raised error, because fastmcp wraps the exception
  before the middleware sees it. It now reads the wrapped one, as the official
  `mcp` adapter already did: a `ValueError` is sent as `"ValueError"`.

---

## 0.8.20: a client closes its sink once

### Fixed

- **`Client.close()` and `AsyncClient.aclose()` close the sink once.** Two
  calls at the same time, from two threads or two tasks, used to both close
  it. The client now counts as closed from the moment the first call starts,
  so a `trace()` or `annotate()` made while it is closing raises "Client is
  closed" instead of sending into a sink that is shutting down.

## 0.8.19: a library session can name its turn

### Added

- **`client.session(turn_id=...)`**: your own id for the user request the
  block's calls answer. Every event in the block carries it as
  `runtime_meta["baton/turn_id"]` (SPEC §5.6), so a multi-step run stays one
  turn however long the agent pauses between steps. Without it the block sends
  no `runtime_meta`, as before. A bad value is logged and dropped.

## 0.8.18: the library path fills the envelope the MCP path fills

Install this only against a collector that reads a call's intent from the call
(SPEC §5.6). A collector that reads intent only from notes shows none for
library calls, and none for MCP sessions whose agent writes no note.

### Added

- **`client.session(...)`** gives every `trace()` and `annotate()` inside it
  one session, principal and client: `session_id=` (your own id for the
  conversation, sent as `"observed"`), `principal=`, `client_info=` and
  `headers=` (only the registered headers are kept). Without a `session_id`
  the block mints one. A bad value is logged and dropped, never raised. A
  call outside any block gets a session of its own.
- **`baton.INTENT_PARAMS`**: the injected params' names and the text an agent
  reads, for asking for them on your own API.

### Changed

- **A trace's `intent` / `expected_outcome` / `workflow` ride its
  `tool_call_start`** as `call_intent` / `call_expected` / `call_workflow`,
  with `intent_source: "library_arg"`. The extra note the library sent for
  them is gone.
- **Every library event says what it is**: `transport_observed: "library"`
  and `session_id_origin`. `agent_runtime` is `"unknown"`; it was
  `"python-library"`.
- **The MCP adapters no longer copy a call's intent into a note.** They sent
  one note per session built from the first call's injected params
  (`intent_source: "injected_param"`); that intent already rides every
  `tool_call_start`. A note the agent writes through the annotation tool is
  unchanged.
- **Sequence numbers come from the clock** (microseconds, one counter for the
  whole process, strictly increasing), so events of one session sent from
  several workers stay in order as far as their clocks agree. Two workers can
  send the same number; a collector must not reject that (SPEC §11.2).

### Removed

- **`trace(session_id=...)` and `annotate(session_id=...)`.** Only
  `client.session(...)` sets the session. To report on a trace, call
  `trace.annotate(...)`, or annotate inside the block.
- **`Client(agent_runtime=...)` and `AsyncClient(agent_runtime=...)`.**
  Library events send `"unknown"`, as the MCP adapters do; the consumer names
  the client from `client_observed`.
- **`intent_source` on annotations.** Only the copied note set it. The field
  stays on `tool_call_start`.

## 0.8.17: a URL no longer makes a stateless server look like SSE

### Fixed

- **A stateless server reached at a URL with a `session_id` parameter no
  longer says `"observed"`.** The standalone adapter now asks mcp whether the
  session went through `initialize`, which an SSE connection does and a
  stateless request never does, so a URL cannot make a stateless server look
  like SSE. fastmcp 4 was never affected. The mistake could only stop a collector
  joining that server's calls, never join two people's.

## 0.8.16: every event says where its session id came from

Install this only against a collector that already accepts `session_id_origin`.
A collector that refuses unknown envelope fields refuses every event.

### Added

- **Every event from both MCP adapters says where its `session_id` came from
  (SPEC §11.4).** The new envelope field `session_id_origin` is `"observed"`
  when the id names a session the client keeps (the `mcp-session-id` header,
  or fastmcp's own id on an SSE connection), and `"minted"` when it names
  none: the id the adapter made at install, or the id fastmcp 2.x/3.x makes
  for each request on a stateless server. A collector uses `"minted"` on an
  HTTP request to recognise a stateless server and join one person's calls
  into turns. Up to 0.8.15 a
  collector could only infer this from the `sdk-` prefix of the id, and SPEC
  allows that for those versions only. The library API (`Client`, `Trace`)
  sends the field as `null`, so the collector note above applies to it too.

### Fixed

- **The official adapter's annotation tool files its event in the session of
  the calls it describes.** It used the install-time id on every request, so
  on a stateful HTTP server an annotation never joined its tool calls. It now
  reads the `mcp-session-id` header as the tool-call path does, and sends the
  request's `_meta` as `runtime_meta`, as the standalone adapter already did.

## 0.8.15: reports in the agent's own words; resource and prompt events

**Breaking, for agents and for the library API.** Install this only against a
collector that already accepts `what_happened` and tells a report from a note
by it (SPEC §11.4). An older collector either reads each report as a
note, so no report count includes it, or refuses it if it validates the
payload against the earlier schema. A refused report is not retried.

Nothing else in your code has to change. If your server has resources or prompts,
your `resolve_principal` hook is now also asked on those requests, with
`tool_name` set to `None`, as on a `tools/list` request.

### Added

- **Both adapters send the resource and prompt events (SPEC §11.4.4).** Each
  `resources/list`, `resources/read`, `prompts/list` and `prompts/get` request
  produces a start event and then an end or an error event: twelve event
  types. A list records how many items that response held. A read records the
  URI and a prompt get records the name and its arguments. No resource
  content and no rendered prompt is captured. They carry the same envelope a
  tool call does, and `principal` when you set `resolve_principal`.
  The server a client connects to sends them: a FastMCP server that is
  mounted inside another sends none of its own.

### Changed

- **An agent reports a problem in its own words; it no longer picks a
  category.** The annotation tool takes `what_happened` (what it asked for,
  what came back, why that was unusable) and `tool_name` (the tool that went
  wrong, or the word `none` when no tool exists for the request). The `signal_type`
  parameter and its eight values are gone from the tool, its description and
  the server instructions. The collector assigns the group (SPEC §11.5.5).
- **`client.annotate(...)` and `trace.annotate(...)` take `what_happened=` and
  `tool_name=`** in place of `signal_type=`.
- **A missing tool is reported once per user request.** The instructions say
  so; an agent looping over a single-item tool used to file once per call.
- `tool_name` on an annotation has three states: a name, `none` (or `""`)
  for "no tool exists", and null for not stated. The SDK sends what it was
  given.
- **A reports-only tool's description no longer mentions a note.** Two field
  lines said "omit on a proactive", which reads as if a note before a call
  were allowed. A tool that also takes notes keeps the earlier text.
- **The reports-only instructions no longer say "call … again".** No earlier
  call exists in that mode. `baton-proxy` already left the word out.
- **The refusal says what to do next.** An agent with a failed call or a
  missing tool is told to call again and say `what_happened`. Any other
  agent is told not to re-send. The text is the same in `baton-sdk`,
  `baton-proxy` and `baton-ts`.
- **A reports-only annotation tool lists `tool_name` as required** in its
  advertised schema (both adapters, `proactive_mode="off"`, the default). A
  report that leaves it out is still taken. Without the listing, agents with
  no tool to name left the field out.
- **`result_capture_mode="off"` warns once at install.** A failed
  resource or prompt request sends the message of the exception your handler
  raised, in both modes. Raise a message that names the resource, not its
  contents.

### Removed

- **`baton.SignalType`.** Nothing replaces it. `signal_type` stays in the
  event schema, never set by this SDK, so a collector can still read reports
  from older versions.

## 0.8.14: tool list events

Nothing in your code has to change unless your `resolve_principal` hook reads
`tool_name` as a string: on a `tools/list` request it is now `None`.

### Added

- **Both adapters send the tool list events (SPEC §11.4.5).** Each
  `tools/list` request a client sends produces a `tool_list_start` and then a
  `tool_list_end` with `count`, the number of tools in that response, or a
  `tool_list_error`. They carry the same envelope a tool call does:
  `client_observed`, the session id, and `principal` when you set
  `resolve_principal`. No tool name, description or schema is on them. A
  session that holds only these events is a client that connected, looked at
  your tools and called none.
  The server a client connects to sends them: a FastMCP server that is
  mounted inside another sends none of its own.

### Changed

- **`resolve_principal` now also runs on every `tools/list` request**, so a
  listing can be tied to the person's calls. On a listing
  `SessionResolutionContext.tool_name` is `None` and `arguments` is empty. If
  your hook reads `tool_name` as a string, handle `None`. The two ready-made
  OAuth hooks need no change.

## 0.8.13: the client as observed, and the turn number

Nothing in your code has to change unless you pin `mcp` to 1.20.0 or 1.21.0,
or build tool-call events by hand. Two things change around it:

- **What an agent is shown.** `tools/list` now lists `overall_task` as
  required too, its description asks for a turn number, and the server
  instructions gain one sentence.
- **What is sent.** `agent_runtime` is always `"unknown"`, and each event
  with a caller carries `client_observed`. A collector must read
  `client_observed` before it receives events from this version. The hosted
  Console does.

### Added

- **`client_observed` on every event that has a caller.** It carries what
  the client said about itself, uninterpreted: `info` is the `name` and
  `version` it declared, and `headers` holds the request's `user-agent` and
  `x-anthropic-client` when there is an HTTP request. No other header is ever
  copied. Values pass through your scrubber. It is `null` when there is
  nothing to carry.

- **Three tool list event models (SPEC §11.4.5), declared and not yet
  emitted by this SDK.** `tool_list_start`, `tool_list_end` and
  `tool_list_error` record a client's `tools/list` request. The models are
  here because the shared schema is generated from this package. No Python
  adapter sends them yet.

### Changed

- **The oldest supported `mcp` is now 1.21.1 (was 1.20).** `mcp` 1.20.0 and
  1.21.0 import a private `pydantic` function that `pydantic` 2.14 removed,
  so `import mcp` fails on a fresh install of either, with or without this
  SDK. The `[mcp]` extra now asks for `mcp>=1.21.1,<3`. If you pin `mcp` to
  1.20.0 or 1.21.0, move to 1.21.1 or later.

- **The MCP adapters no longer name the client: `agent_runtime` is always
  `"unknown"`.** It used to hold the name the client declared, or
  `claude-code` when a `claudecode/*` key was present. The collector now
  names the client from `client_observed` and `runtime_meta`, so a new client
  needs no SDK release. **A collector must read `client_observed` before it
  receives events from this version**, or every client shows as unknown. The
  hosted Console does. `baton.Client(agent_runtime=...)`, the library API, is
  unchanged.
- **`ToolCallStartEvent`, `ToolCallEndEvent` and `ToolCallErrorEvent` require
  `call_id`**, a non-empty string, and the published schema says so (SPEC
  §11.4). The SDK has sent one on every tool-call leg since 0.8.0, so nothing
  it emits changes. If you build these three events by hand, in a test or a
  custom producer, you must now pass one. The other event types are
  unchanged.
- **`overall_task` is advertised as required too, and asks for the turn
  number.** Under the default `intent_param_mode="required"`, `tools/list`
  now lists all three intent params in each wrapped tool's `required`. The
  `overall_task` description asks the agent to start the label with the
  number of the user's current message ("3: prepare campaign approval"),
  which the Console reads to cut turns. None of the three is enforced: a call
  that omits them still reaches your handler. `surface_snapshot` reports the
  names in `seam_augmentations.intent_param.required_names`.
- **The server instructions end with one sentence for a delegating agent**,
  telling it to pass the turn number to its subagents. The sentence is left
  out under `intent_param_mode="off"`, and on a server where one of your
  tools declares its own `overall_task`.

## 0.8.12: the hook states the principal, and results can be withheld

⚠ **This is a BREAKING release on a patch number.** `>=0.8.x` and `~=0.8.0`
ranges adopt it without an edit. Read "Changed" before upgrading if you
configure `resolve_principal`, relied on the OAuth `sub` default, or pin your
tools' advertised schema.

### Fixed

- **The library client now PII-scrubs annotation text** (SPEC §11.2 item 2).
  `Client.annotate`, `AsyncClient.annotate`, `Trace.annotate` and the
  annotation a `trace(intent=..., expected_outcome=..., workflow=...)` files
  on entry sent `intent`, `expected_outcome`, `workflow` and
  `suggested_improvement` to the sink as given; only `context` went through
  the scrubber. Both MCP adapters already scrubbed these fields. A scrubber
  that raises on one of them now drops that annotation (logged), as on the
  adapters; a raise on `context` still costs only `context`.
- **One event that cannot be encoded no longer stops `HttpSink` for the rest
  of the process.** The sink sends the oldest buffered event first and only
  removed it after the collector answered. An event that could not be turned
  into a request body raised before anything was sent, stayed at the front of
  the buffer, and failed the same way on every later drain — so no event after
  it was delivered, and the vendor's tool calls kept working with nothing in
  the log. The common trigger is a lone surrogate (half of an emoji) in a tool
  argument or result with `httpx>=0.28`, which raises `UnicodeEncodeError`;
  older `httpx` escapes it and sends it. Such an event is now dropped with one
  warning naming the event type and the exception type, and the events behind
  it are sent. The exit-time flush had the same gap and has the same fix.
- **A vendor scrubber that raises no longer breaks the vendor's tool call —
  on any surface** (SPEC §11.2, fail-open at the capture boundary). Previously
  a raising scrubber could turn a working call into an error, and on the
  annotation tool it errored the vendor's own MCP server. Every scrubber
  application now runs either inside the `safe_emit` build thunk — where a
  throw drops the event and the call proceeds — or through `scrub_or_none`,
  which degrades one field. ⚠ **Behaviour change a vendor will notice**: where
  a raising scrubber used to fail loudly, the affected event is now silently
  dropped (logged via `logger.exception`). If annotations or terminal events
  go missing after upgrading, check your scrubber for exceptions in the log
  rather than assuming the capture path is down.
- **`annotation.workflow` is now PII-scrubbed.** The agent-supplied
  `overall_task` text reached the sink unredacted on both adapters' annotation
  tool, though SPEC §11.2(2) lists annotation text as covered and the
  tool-call path already scrubbed the same field (`call_workflow`). Besides
  the leak, a scrubber that rewrites rather than passes through emitted two
  different values for the one key the Console groups on, splitting the group
  across the annotation and tool-call surfaces.

### Changed

- **`intent_param_mode="required"` now also advertises `expected_result` as
  required**, next to `user_goal` (SPEC §13). Each wrapped tool's advertised
  `required` list gains the name and the param's description leads with
  REQUIRED. It is still an advertisement only: a call that omits it is served
  as before and the event carries no `call_expected`. `overall_task` is never
  escalated, and a tool that declares either name itself is untouched.
  `surface_snapshot.seam_augmentations.intent_param` gains `required_names`,
  the list of params advertised as required; a consumer must read a missing
  `required_names` as unknown, not as empty. If your agents' tool-list
  snapshots or schema tests pin the advertised `required` list, they will
  change. Set `intent_param_mode="optional"` to keep both params optional.
- **BREAKING: your `resolve_principal` hook decides everything about the
  principal, and the SDK sends it as given** (SPEC §11.4, §13). `Principal`
  gains `form`: `"raw"` by default, `"hashed"` when your hook derived a
  pseudonym itself. `principal_id`, `form` and `display_name` go on the wire as
  returned, with `source: "asserted"`. ⚠ **The default is now a RAW id.**
  Before this release the SDK hashed the id with your HMAC key unless told
  otherwise; it no longer hashes anything. If you must not send real
  identities, hash inside the hook and return `form="hashed"`. An
  unregistered `form` is sent as `"raw"`. A `principal_id` that is blank, not
  a string, or holds a lone surrogate or U+0000 costs the event its
  `principal`, not the event.
- **BREAKING: the SDK no longer reads the OAuth access token on its own.
  `principal` comes ONLY from `VendorConfig.resolve_principal`** (SPEC §11.4,
  §13). Until now, with no hook configured (or a hook that returned nothing), the
  SDK read `claims["sub"]` off the verified token and emitted it as
  `source: "attested"`. Which claim names the person — or whether the token names
  a person at all rather than a gateway's service account — is the vendor's call,
  so that default is gone. **If you relied on it, pass
  `resolve_principal=principal_from_oauth_sub`**. ⚠ That hook returns the
  subject itself, unhashed, so the `id` your events carry changes from the old
  digest to the raw `sub`, and `source` changes to `"asserted"`. To keep the
  old pseudonyms, write a hook that hashes as the SDK used to and returns
  `form="hashed"`. A hook that raises or returns something
  unusable now costs the event its `principal` rather than falling back to the
  token. `"attested"` is no longer emitted.
- **`SessionResolutionContext.headers` is left out of the context's `repr`.**
  The standalone adapter delivers every request header, `Authorization:
  Bearer …` included, so a hook that logged its context wrote a live
  credential out. `repr(ctx)`, `str(ctx)` and an f-string no longer show the
  field; reading `ctx.headers` is unchanged. If your own hook's logs relied
  on seeing the headers there, log the ones you need by name.

### Removed

- **BREAKING: `VendorConfig.principal_id_mode`, `principal_id_hmac_key` and
  the `BATON_PRINCIPAL_ID_HMAC_KEY` read.** Nothing in the SDK hashes or holds
  a key. A removed field raises at install; the variable is not read, with no
  warning.
- **BREAKING: `baton.identity.hash_principal_id` and `Principal.issuer`.**

### Added

- **`principal_from_oauth_sub` and `principal_from_oauth_email` — ready-made
  `resolve_principal` hooks.** Both read `SessionResolutionContext.claims` and
  return `None` when their claim is absent, so they compose with `or`. The sub
  hook returns `sub` alone; `sub` is unique only per issuer, so with two
  identity providers write a hook that combines it with `iss`. The email hook
  returns the WHOLE address and the part before the last `@` as
  `Principal.display_name`, which IS sent (below). Both ids are sent raw. Neither
  consults `email_verified`. Both run inline, not on a hook thread.
- **`principal.display_name` on the wire** (SPEC §11.4, §13) — what a page
  shows for the principal. Your hook sets `Principal.display_name` (renamed
  from `user_name`, which was never sent) and it is sent VERBATIM whatever
  `form` says, and never through your scrubber: you choose what is
  safe to show. A non-string, blank (only Unicode whitespace), over-128-
  character, lone-surrogate or NUL-bearing name is dropped on its own; the id still ships. ⚠ **The email
  hook sends the local part** — `alice` for `alice@acme.com`; write your own
  hook if you don't want that. ⚠ Needs a collector
  that accepts the member: every principal now carries it (`null` when there
  is no name), so a strict collector that predates it rejects every event
  with a principal.
- **`SessionResolutionContext.claims`** — the verified token's claims, or `None`
  (stdio, unauthenticated HTTP, `mcp < 1.27`), extracted the same way on both
  adapters so a hook never touches the adapter-specific token object. Kept out
  of the context's `repr`. Defaulted, so hand-built contexts in your own tests
  keep working.

- **`VendorConfig.result_capture_mode` / `Client(result_capture_mode=...)` — a
  vendor can declare that tool RESPONSE data is never captured.** `"full"` is
  the default and changes nothing. Under `"off"`, nothing **derived from the
  tool's result** leaves the process: no `result` on `tool_call_end` or
  `tool_call_error`, and no `error_body` on the returned-failure shape, where
  that text is unwrapped from the result. Every affected event carries the new
  wire member `result_capture: "off"` (SPEC §11.4). Requests are unaffected —
  `params` are captured in both modes.

  **The marker is a correctness fix, not analytics.** An absent `result`
  already means "the handler raised, there was no result", so without a member
  saying otherwise a consumer reads a withheld body as an empty response and
  files a failure that never happened. Measured against the reference consumer:
  a withheld body fired a fabricated `dead_end` on **every** call to a
  `search_*` / `get_*` / `list_*` tool.

  **What survives `"off"`, and it is deliberate:** `error_type`, `tool_name`
  and `duration_ms`, so failure classification, pairing and timing all still
  work — and the message of an exception your own code RAISES, which is not
  derived from a result (SPEC §11.4.3). ⚠ Exception messages are a classic leak
  channel — a failed query echoed back, a record id in a `KeyError`. If that is
  also a problem, say so and the mode grows a stricter value.

  **What is lost:** body-level analysis. A call that returns 200 with a useless
  body can no longer be detected. Those calls leave the denominator of
  body-level analysis rather than counting as passes or failures.

  Not a scrubber rule, deliberately (SPEC §7): a scrubber TRANSFORMS a value
  that still crosses the network, and this DECLARES that nothing crosses. Under
  `"off"` the scrubber is never invoked on the result at all — on the library
  API path that means the gate is inside `Trace.observed()`, so the body is
  never scrubbed, never stored on the trace, and never reaches the bounded
  buffer or a `FileSink`.

- **`failure_kind` on `ToolCallErrorPayload` — declared here, emitted by no
  Python producer.** SPEC §11.4.3's optional member for a failure the SDK
  manufactures ABOVE the vendor's handler: `unknown_tool`, `tool_disabled`,
  `invalid_argument`, `output_schema_mismatch`. It is on the model because
  `events.schema.json` is GENERATED from these models and every payload `$defs`
  is `additionalProperties: false` — so the schema has to accept the member
  before any producer emits it, or that producer fails its own conformance
  suite. **`baton-ts` 0.5.0 is the first producer.** The Python follow-up is the
  FastMCP middleware's structured-content conversion, which today files
  `tool_call_end` for a call the caller saw fail; the official adapter already
  reports two of the three cases correctly through `Tool.run`.

- **Twelve resource and prompt lifecycle event payloads (SPEC §11.4.4) —
  likewise declared, emitted by no Python producer.** `resource_list_*`,
  `resource_read_*`, `prompt_list_*`, `prompt_get_*`. `baton-proxy` has emitted
  all twelve in production for months against no schema at all; these models are
  where they finally have one, transcribed from that producer field for field.
  None carries a body, so none carries `result_capture` and a producer MUST NOT
  add it.


## 0.8.11: a hashed principal is the bare hash

`principal.id` stops carrying a tag. A hashed value was `h1:<hex>` and is now
`<hex>`; `source` and `form` are unchanged and still REQUIRED, so the object
keeps its three members. SPEC §11.4 + §13.

**Why, and it is not a grouping fix.** Nothing groups better: the tag only ever
changed when the digest changed, so keying on the whole string and keying on the
bare hash gave the same answer in every case the contract permitted — a
production sweep on 2026-09-29 found zero principals split by a tag. It went for
two other reasons. The object exists because a fact *about* a value must not ride
*inside* it, and this tag was the last survivor of the encoding 0.8.10
dismantled. And a consumer's correctness rested on three producers honouring a
comment saying not to repurpose the tag; there is now no tag to repurpose.

⚠ **Consumer consequence — a value change on an existing member.** A consumer
comparing whole `principal.id` strings across this upgrade sees one actor become
two, for **every** hashed principal (0.8.10's `v1:`→`h1:` relabel hit only the
vendor-asserted ones). Stripping a leading `h<n>:` before comparing is
unaffected. **No backfill**: stored events keep their tag, so both spellings of
one digest coexist in a collector permanently and must not read as two people.

⚠ **No ordering constraint, unlike 0.8.6 / 0.8.9 / 0.8.10.** Nothing is added to
the envelope, so a collector with a closed schema has nothing new to reject and
does not have to be deployed first.

⚠ **`hash_principal_id`'s `scheme=` keyword and the `HASH_SCHEME` constant are
GONE**, not deprecated. A vendor recomputing a pseudonym with its own copy of the
function gets a tagged value from the old one and a bare value from this one.

⚠ **Rotation is now an unmarked discontinuity, and this is the deliberate cost.**
Nothing records which key produced a digest, so cutting the HMAC secret replaces
a tenant's whole population with no marker anywhere. A `principal.key_generation`
member was built and then dropped: it could not have re-joined a person across
the boundary — the raw value is never stored and no consumer can match new
digests to old — so it would have labelled a discontinuity it could not repair,
and nothing read it. If rotation awareness is wanted it returns as an optional
member, which is additive.

⚠ **And `identity.py`'s "do not change the message layout" rule got stricter for
the same reason.** A layout change used to be survivable by cutting a new
generation, because the tag said which derivation produced a digest. Two layouts
now produce two indistinguishable populations of hex, in a column nobody can
reverse.


## 0.8.10: a failure a tool RETURNED stops being a success, and the principal becomes an object

Two breaking wire changes under one number, because they are already inside one
artifact: the same ten commits carry both, so a single `sdk_version` dates them
jointly whatever the notes say. Two headings would have claimed a separation the
wire cannot express.

**MCP files a failed `tools/call` as a 200** whose body sets the error flag; a
JSON-RPC error means a protocol fault. Both adapters classified on exceptions
alone, so every failure a vendor returned rather than raised was emitted as
`tool_call_end`. SPEC §6.1 said "on exception" and §11.4's table said it again,
so the code was obeying the spec; the text moved first (new SPEC §11.4.3).

⚠ **For `result` — deploy order against the COLLECTOR is not a constraint,
unlike the `principal` change further down.** `result` is a *payload* field, and the collector this
is developed against forbids unknown members at the **envelope** level only,
typing `payload` as
an opaque dict — so a producer may land before the collector reads it. The
422-on-the-whole-envelope trap applies to envelope fields.

⚠ **But `baton-ts` IS blocked, and this section said otherwise until code
review caught it.** It mirrors `extra="forbid"` down to the payload
(`ToolCallErrorPayloadSchema` is `.strict()`) and its conformance suite parses
every `baton-spec` vector — so **both** error vectors are rejected, the
raise-shape one included, because it now carries `result: null`. `baton-ts`
must accept the field before it takes a `baton-spec` bump. The error was
generalising from one consumer to all of them; "payload fields are
unconstrained" is a statement about `baton-console`'s schema, not about the
distinction.

⚠ **For `principal` — deploy order is collector → SDK, and it is not
negotiable.** A collector
whose event schema forbids unknown envelope members answers an SDK emitting
`principal` with a 422 on the WHOLE envelope, so the call's `call_id`,
`runtime_meta` and payload are lost with the identity — upgrade the collector
first. The collector this is developed against has already accepted the object,
so that precondition is met; what must not happen is this reaching one that has
not. ⚠ **The refusal is no longer silent, as of this same release** (see
Fixed): the sink logs the status and the collector's own message, so a collector
that has not taken the object now says so in the vendor's log instead of
discarding every envelope without a word. The event is still dropped; what
changed is that you can see it.

### Changed

- **A returned result carrying MCP's error flag now emits `tool_call_error`**,
  in both the official-`mcp` and standalone-`fastmcp` adapters. `error_type` is
  `"tool_error"` — what `baton-extmcp` has emitted since 0.1.0, which is the
  parity this closes. A raise is unchanged and still carries the exception's
  class name.
- ⚠ **A consumer counting `tool_call_end` sees FEWER after upgrading, and one
  counting `tool_call_error` sees MORE.** No underlying behaviour changed —
  calls that were always failures stop being filed as successes. This is the
  removal of a miscount, not a reliability regression.


- **BREAKING: the flat envelope field `principal_id` becomes the object
  `principal`, carrying `id` + `source` + `form`** (`SPEC §11.4`). `source`
  records WHERE the principal came from — `"attested"` (a verified token's
  `sub`) or `"asserted"` (a vendor's own `resolve_principal` resolver). `form`
  records WHAT `id` holds — `"hashed"` or `"raw"`. **All three are required
  when the object is present**, so a producer emits the whole thing or omits
  `principal` entirely, and there is no conformant event carrying an id whose
  classification a consumer has to guess.

  The scheme prefix encoded three independent facts in one string: whether the
  value was a pseudonym, where it came from, and which HMAC key generation
  produced it. Nothing but the encoding tied them, and `"raw"` mode — which
  emits no prefix at all — dropped the first two together. So the one mode that
  puts a REAL identity on the wire was the one where no consumer could tell an
  attested subject from a vendor's assertion. `source` and `form` are members
  now, and they ride every derivation mode.

  **Consumer consequence:** a collector with a closed envelope schema MUST
  accept the object before this ships, and SHOULD keep reading the flat
  `principal_id` — and `user_id` before it — from earlier producers until none
  remain. Both registered value sets are OPEN: tolerate an unregistered value
  rather than reject the event, trust an attestation only where `source` is
  exactly `"attested"`, and treat anything but exactly `"hashed"` as personal
  data.

- **BREAKING: the scheme tag `v1:` is RETIRED.** An asserted, hashed principal
  now emits `h1:` — the same tag an attested one emits — and provenance travels
  in `principal.source`. The remaining `h<n>:` records **only the HMAC key
  generation**, which is the one of the three facts with no member of its own;
  it is kept on the value because a key rotation otherwise looks like every
  person becoming a new person with nothing on the wire saying why.

  Safe as a relabel rather than a recomputation: the scheme tag was never part
  of the HMAC message, so `v1:<hex>` and `h1:<hex>` were always the same digest
  wearing two labels. **This is still a value change** — a consumer comparing
  whole id strings across a producer's upgrade sees one actor become two, for
  every vendor that had configured `resolve_principal`. A consumer that strips
  a known prefix before comparing is unaffected; one that inferred provenance
  from the letter must stop and read `source`. No backfill: stored events keep
  the tag they were written with.

- **`VendorConfig.principal_id_mode` and `principal_id_hmac_key` are
  deliberately NOT renamed**, nor is `BATON_PRINCIPAL_ID_HMAC_KEY`. SPEC does
  not ask for it, and renaming vendor-facing configuration to chase a wire
  field breaks every existing deployment for no consumer benefit. `mode` now
  selects `principal.form`; the knob's name says what it has always said.

### Added

- **`result` on `ToolCallErrorPayload`**, optional, defaulting to null. Carries
  the full result envelope for the returned shape — PII-scrubbed and
  deliberately NOT unwrapped the way `tool_call_end.result` unwraps to the
  developer's return, because on a failure the envelope is what holds the flag
  and the reason. Null on a raise, where no result object exists. Without it,
  reclassifying would have moved a structured body into the flat `error_body`
  string.

### Fixed

- **A collector's refusal is no longer dropped in total silence.** `HttpSink`
  popped the event, recorded a circuit SUCCESS and logged nothing — no status,
  no body, no warning — so from inside a vendor's process a collector rejecting
  EVERY envelope was indistinguishable from one accepting every envelope. A
  producer emitting a shape the collector refuses lost one hundred percent of
  its capture, and the first symptom was an empty dashboard days later. Both
  paths that drop a permanent failure now log the status and the collector's own
  message, capped at 500 characters: a bare `422` sends a reader to the
  transport layer, while the body names the field that caused it. ⚠ This is what
  makes the deploy-order warning above *audible* rather than merely true.

- ⚠ **On `mcp` 2.x the error flag never reached the wire at all, and that was
  ours.** `_result_to_jsonable` unwrapped a `CallToolResult` to its content
  list, dropping the envelope and the flag. On `mcp` 1.x the same function kept
  it by accident — a returned `CallToolResult` is not the 2-tuple it unwraps.
  **Consequence for anyone reprocessing stored events:** rows produced by this
  adapter on `mcp` 2.x carry no flag under any spelling and cannot be
  reclassified retroactively, and since no envelope field names the producing
  library or its version, that population cannot even be counted.


- **`"raw"` mode no longer forfeits provenance.** It previously emitted the
  principal verbatim and untagged, so an attested subject and a vendor-asserted
  one reached the wire as indistinguishable bare strings — `SPEC §11.4`
  conceded this in its own derivation row. `source` now rides both modes.

### Notes

- **The flag's spelling depends on the library VERSION, not the producer.**
  Measured across eight (library, version) cells: `mcp` 1.20 to 1.27.x publish
  `isError`; `mcp` 2.x and `fastmcp` 3.x/4.x publish `is_error`; `fastmcp`
  2.14.7 has no such field, so that version emits `tool_call_end` as before —
  correct, since there is no flag to misread. Detection probes `is_error`
  first because it is the spelling of the current generation and therefore the
  common case; `mcp` 1.x, which has only the camelCase name, falls through to
  the second probe. ⚠ **A second justification was published here and is
  withdrawn** — that probing camel-first would emit a deprecation warning on
  every error result a `fastmcp` server produces. Probed since: the shim is on
  `mcp_types.CallToolResult`, not on `fastmcp`'s own `ToolResult`, so it is the
  official adapter that can meet it rather than the standalone one, and it warns
  once per process rather than once per result. The order is unchanged; only the
  reason for it was wrong.
- **The stored spelling is era-native and is not normalized.** Producers record
  what the library called it; SPEC §11.4.3 makes accepting both the consumer's
  contract. Normalizing would rewrite the meaning of data already stored.

---

## 0.8.9: the envelope says what was underneath the call

### Added

- **Every event carries `transport_observed`, recording what the SDK saw beneath the call.** An optional nullable string, `SPEC §11.4`: `"http"` when a live HTTP request was there, `"no-http-request"` when a live MCP request had none behind it (stdio or in-memory), `"read-failed"` when our own read of the transport raised, and absent when the SDK was not handed anything to look at. Both adapters emit it.

  It exists because `SPEC §3.4`'s session ladder ends in a process-wide fallback id, and that terminus is correct on one deployment shape and wrong on another — the two are identical on the wire. Measured in production on 2026-09-15, two clients of one HTTP server landed in one session. `no-http-request` is the only value that licenses a consumer to group on that fallback.

  **The value set is open**: tolerate an unregistered value rather than reject the event, and key any grouping rule on `no-http-request` positively, never on "not http". A read that raised becomes `"read-failed"` and never `"no-http-request"`, because handing out the grouping licence on our own bug is how a producer defect turns into two strangers in one conversation.

  **Consumer consequence:** additive and optional, so nothing has to change. A collector with a closed envelope schema must accept the field before upgrading.

### Removed

- **`correlation_mode` is gone from `SPEC §11.4`.** Implemented by no producer, carried in no schema and read by no consumer, so nothing can break. It existed to tell a deliberate per-event stream from the ladder's merge defect, and it could not: `SPEC §3.4` defines per-event mode as a fresh UUID per event, which is byte-identical to what the defect emits. The two correlation *modes* remain in §3.4 as named behaviours; what is removed is the claim that the mode travels on the wire.

### Changed

- **Coordinates in `_meta` are rounded to 1 decimal before they reach `runtime_meta`.** Any `latitude` or `longitude` key in a request's `_meta` (case-insensitive, exact, at any depth) holding a float or a plain decimal string is rounded in its own type; ints, bools, `None` and non-numeric strings are left alone. So ChatGPT's `openai/userLocation` arrives at roughly 10 km instead of metres, with city, region, country and timezone kept. Both adapters do this after runtime detection and before your scrubber, so it applies with a custom `VendorConfig(scrubber=...)` too. Tool params and results are not touched: a tool of yours that takes or returns coordinates is captured at full precision.

## 0.8.8: `pip install baton-sdk` is the whole install

### Changed

- **`httpx` is a core dependency, so `pip install baton-sdk` is the whole install.** A DSN always builds an `HttpSink`, and `mcp` 2.x and `fastmcp` 4.x depend on `httpx2`, not `httpx`. So on 0.8.7 and earlier, a fresh `pip install "baton-sdk[mcp]"` or `"baton-sdk[fastmcp]"` raised `ImportError` at `install_baton(mcp, dsn=...)`, and a bare `pip install baton-sdk` raised it at `Client(dsn=...)`. The `[http]` extra still resolves, and `[mcp]` / `[fastmcp]` still add each library's supported version range. The `ImportError` that claimed httpx is "already present in any mcp/fastmcp server's dependency tree" now names the real fix.

## 0.8.7: intent is asked for on every call, never enforced

### Changed

- **`VendorConfig.intent_param_mode` now defaults to `"required"` (was `"optional"`).** Every wrapped tool's advertised schema lists `user_goal` as required, and its description leads with `REQUIRED.`. That is an advertisement and nothing more: a `tools/call` that omits `user_goal` is never rejected by anything Baton adds. Your handler runs, the result comes back, and the event carries no `call_intent`. Measured through a real client session on both adapters, on every `mcp` and `fastmcp` version CI's matrix pins (official adapter: mcp 1.20.0, 1.25.0, 1.27.2, 1.30.0, 2.0.0, 2.2.0; standalone adapter: fastmcp 2.14.7, 3.4.2, 4.0.2, 4.0.3), and now pinned by tests that drive that session. `expected_result` and `overall_task` stay optional in every mode, and a tool that already declares its own `user_goal` keeps it. `surface_hash` does not change; `seam_augmentations.intent_param.mode` reports `required`. To keep the previous advertisement, set `VendorConfig(intent_param_mode="optional")`. This matches baton-proxy, whose default moved on 2026-09-01.

## 0.8.6: `user_id` is now `principal_id`

### Changed

- ⚠ **BREAKING — the identity field and everything that configures it are
  renamed, with no aliases.** The value is unchanged: same derivation, same
  `h1:` / `v1:` tags, and every hashed value is byte-identical, because the
  field name was never part of the HMAC.

  | was | now |
  |---|---|
  | envelope `user_id` | `principal_id` |
  | `VendorConfig(resolve_user=...)` | `resolve_principal=...` |
  | `VendorConfig(user_id_mode=...)` | `principal_id_mode=...` |
  | `VendorConfig(user_id_hmac_key=...)` | `principal_id_hmac_key=...` |
  | `BATON_USER_ID_HMAC_KEY` | `BATON_PRINCIPAL_ID_HMAC_KEY` |
  | `Principal(user_id=...)` | `Principal(principal_id=...)` |
  | `hash_user_id(...)` | `hash_principal_id(...)` |

  **Why.** The field was documented as "which person" and "which customer" at
  once. What a vendor can honestly resolve is often a service account (a
  gateway's token) or an organisation (an org-scoped key), and under the old
  name those looked like misuse. `principal_id` is whoever your verifier
  attested or your resolver asserted, at whatever grain that is. It is not an
  agent-run key: one principal commonly covers several concurrent runs.

  **What you change.** Rename the config keywords above; an old keyword now
  raises `TypeError` when `VendorConfig` is built, so nothing half-works.
  Rename the environment variable: the old one is **not read**, but if it is
  set and the new one is not, the SDK logs a WARNING saying so, because hashed
  identity fails open and would otherwise just stop appearing.

  **If you run your own collector,** accept `principal_id` before upgrading
  producers, and keep accepting `user_id` as the same field until every
  producer is on 0.8.6. SPEC §11.4 and §13 carry the definition and the
  consumer rules.

### Fixed

- **`surface_snapshot.capabilities` keeps the protocol's wire names on mcp
  2.x.** mcp 2.x names its capability fields in snake_case with the camelCase
  wire name as an alias, and the snapshot dumped them without the alias — so a
  server on mcp 2.x reported `list_changed` where the protocol says
  `listChanged`. Unchanged on mcp 1.x, byte for byte. **On mcp 2.x the hash
  changes once at this release**, so a collector keyed on it records one new
  surface per server. This fixes the key names only: one server's hash still
  differs between mcp 1.x and 2.x, because the two libraries report different
  capability fields and server versions.

---

## 0.8.5: the name agents read comes from your server, not from the DSN

### Changed

- ⚠ **With only a `dsn`, the display name is now your MCP server's own name,
  not the DSN's server segment.** `install_baton(MCPServer("toybox-pantry"),
  dsn=...)` used to write server instructions reading "This server is wrapped
  in the srv-51885073 usage and friction SDK ... when a srv-51885073 tool call
  goes wrong", and the annotation tool's description named `srv-51885073`
  too. Both now say `toybox-pantry`. 0.8.3 already took the annotation tool's
  name from the server; this takes the display name from the same place, so a
  DSN-only install names you one way everywhere an agent reads.

  **Verbatim, not slugged.** The tool name is slugged because it has a pattern
  to satisfy. The display name is your own string and reaches your users, so
  `"Toybox Pantry (beta)"` is shown as written, beside a tool called
  `toybox-pantry-beta_annotate`.

  **Where the DSN segment is kept:** in every case where the tool name keeps
  `{vendor_id}_annotate`. A name the library invented (fastmcp's
  `FastMCP-<4 hex>`, the official SDK's `FastMCP` or `mcp-server`, a server
  literally named `fastmcp`), a name that is not a string or whose read
  raises, a blank name, and a name that would push the server instructions
  past their 1500-character cap all keep the segment, exactly as before.

  **When the cap has room for only one readable name, the tool name keeps
  it.** In proactive mode a 30-character server name fits beside its
  39-character tool name with nothing to spare. At 31 characters the display
  name falls back to the segment and the tool name stays readable. So every
  install that booted on 0.8.4 keeps the tool name it had there, and none can
  stop booting because of this change.

  **You keep full control.** An explicit `vendor_display_name=` still wins,
  even one that happens to equal the segment, and so does
  `annotation_tool_name=`. Without a `dsn` nothing changes: the display name
  is still yours to give, and still required.

  **Nothing on the wire changes.** The display name reaches only the server
  instructions and the annotation tool's description, and neither is
  captured: `surface_snapshot` records the instructions as they were before
  the SDK rewrote them, and leaves the SDK's own tool out of `tools`.

  **One rule in both SDKs.** The TypeScript twin of this change is
  `fix/annotate-name` in `baton-ts`.

  Also changed here, and invisible from outside: the display name was
  settled in `resolve_config`, where no server is in hand, and the tool name
  at install. Both are now settled at install in one call each adapter makes
  once (`resolve_annotation_names`), the display name first so the tool
  name's budget check sees the real text. `resolve_config` on its own still
  fills in the segment, because the config it returns must validate.
  `resolve_annotation_tool_name` is kept with its 0.8.4 behaviour for callers
  that import it.

---

## 0.8.4 — one `resolve_user` hook reads a header the same way on both adapters

### Fixed

- ⚠ **`resolve_user`'s `ctx.headers` now ignores case on the standalone
  `fastmcp` adapter, as it always has on the official `mcp` one.** A hook
  reading a header by its canonical spelling —
  `ctx.headers["X-Forwarded-User"]`, which is how the header is written
  everywhere it is documented — resolved on the official adapter and raised
  `KeyError` on the standalone one, because that adapter passed through
  fastmcp's plain `dict` whose keys ASGI had already lowercased.

  **What it cost, and it is not the same everywhere.** This path is fail-open by
  design, so the `KeyError` was caught, logged at WARNING, and identity fell
  through to the next rung.

  - **No verified token** (stdio, or HTTP without OAuth): `user_id` was null on
    **every event**, indistinguishable from having configured no hook at all.
  - **With a verified token** (HTTP + OAuth — the shape `X-Forwarded-User`
    actually lives in): the hook is rung 0, so the miss fell through to the
    token and events carried its `h1:` pseudonym instead of your hook's `v1:`
    one. **One person therefore has two different `user_id` values depending on
    which adapter the server runs**, which splits an actor rather than dropping
    one. If you correlate on `user_id` across both adapters, expect a
    discontinuity at this release as the standalone side starts reporting `v1:`
    where it reported `h1:`.

  **No hook that worked before stops working.** Lowercased lookups keep
  resolving, the official adapter is untouched, and the declared type is still
  `Mapping[str, str]` — which is precisely why neither mypy nor any test could
  see the divergence. If your hook already lowercases the key itself, you need
  no change.

  **Two smaller consequences, stated rather than left to be discovered.** The
  folding happens in `SessionResolutionContext` itself, so (1) a hand-built
  context in *your own* hook's unit tests now folds too — a test that passed
  only because it spelled the key the way the wire does will keep passing, and
  one written in canonical case starts passing rather than failing; and (2) on
  the standalone adapter, iterating `ctx.headers` or comparing it with `==`
  reports lowercase keys. It is still a real `dict`, so `isinstance`, `.copy()`,
  `json.dumps()` and `|` behave exactly as before.

---

## 0.8.3 — the annotation tool name comes from the server; a short workspace id parses

### Changed

- ⚠ **The annotation tool's default name now comes from your MCP server's own
  name, not from `vendor_id`.** A server named `"Acme Knowledge Base"` registers
  `acme-knowledge-base_annotate` where it previously registered
  `{vendor_id}_annotate`. This is the label agents read in your tool list.

  ⚠ **One existing wire value changes with it:**
  `surface_snapshot.seam_augmentations.injected_tools` reports the tool the SDK
  added to your surface, so it now carries the new name. No new field, no new
  data (`server_info.name` already carried your server's name), and no join
  breaks — annotation events do not carry a tool name. But a consumer matching
  that list against an expected exact name will stop matching; match the
  `_annotate` suffix instead.

  **Why:** `vendor_id` is an opaque `srv-<8 hex>` the Console mints, so the old
  default composed `srv-9f2a7c31_annotate` — legal, and unreadable to every
  agent listing your tools. The server
  object you already hand `install_baton()` knows its own name, so nothing has
  to be asked of you and no wire, DSN or Console change is involved.

  **You keep full control.** An explicit `VendorConfig(annotation_tool_name=...)`
  still wins over everything, and is the way to pin a name you have written into
  documentation, a prompt or a script.

  **Where the old name is kept:** when the server carries a name the *library*
  invented rather than one you chose — fastmcp's `FastMCP-<4 hex>`, the official
  SDK's `FastMCP` (mcp 1.x) or `mcp-server` (2.x) — the default falls back to
  `{vendor_id}_annotate`. fastmcp's is minted per construction, so deriving from
  it would rename your tool on every restart.

  ⚠ **On upgrade the tool renames once** if you never set
  `annotation_tool_name=` and your `vendor_id` was already readable. MCP clients
  re-list tools on every connect, so agents follow the change by themselves; it
  only matters where the old name is written down somewhere. Set
  `annotation_tool_name=` to keep it.

  Also fixed here, though it was never reachable before this change: the name
  was derived independently at two call sites, which agreed only while both were
  pure functions of `(vendor_id, override)`. `install_baton()` now resolves it
  once and threads that value to the capture layer, the server instructions, the
  handle and the tool registration.

- **An over-long server name can no longer stop your server booting.** The
  derived name is checked against the real limit before it is used: the SDK
  renders your server instructions with the candidate name and, if they would
  exceed the 1500-character cap, keeps `{vendor_id}_annotate` instead. So
  deriving can never turn a server that starts today into one that fails at
  import.

  The limit binds because the tool name is interpolated into the instructions
  four times under `proactive_mode="on"`, so it shares a budget with
  `vendor_display_name` — a longer tool name buys a shorter legal display name.
  There is also a 30-character cap on the derived slug, but that only keeps the
  common case clear of the limit; the render check is what guarantees it.

  ⚠ **Deriving SPENDS budget rather than freeing it**, which is why the check
  above exists. Measured at `proactive_mode="on"`: the `srv-<8 hex>_annotate`
  default is 21 characters and leaves room for a 44-character
  `vendor_display_name`, while a derived name at the 30-character slug cap is 39
  and leaves 30. Where that trade would break the render, the default is kept.
  An `annotation_tool_name=` you set yourself is still yours to keep short.

### Removed

- ⚠ **`VendorConfig.resolve_session_id` — SPEC §3.4 rung 0 — is REMOVED, on
  both SDKs.** A breaking removal from the vendor-facing config surface, and
  the second pre-1.0 config removal in as many cycles (see `defaultAgentRuntime`
  below); recorded here rather than taken quietly. Nothing on the wire changes
  and `session_id` is still populated on every event by the rungs below.

  **Why:** it keyed the session on an identifier the SDK did not mint, which is
  exactly what retired rungs 1-2 on 2026-09-09. The rung differed from those
  two only in WHO supplied the value — a vendor rather than a client — and the
  join rule does not draw that line. The SDK mints `call_id` and keys on that;
  everything else is emitted as data and grouped downstream, where the choice
  can be revised and re-run against stored events.

  **What replaces it:** `VendorConfig.resolve_user`, added in this same cycle
  above. A vendor who knows who is calling says so through `user_id`, which a
  consumer can partition on — instead of pre-baking that knowledge into a
  grouping key at capture time.

  **Nothing to do on upgrade unless you passed `resolve_session_id=`,** in
  which case the keyword now raises `TypeError` at construction (the class has
  been keyword-only since 0.8.1, so this fails loudly at the call site rather
  than silently shifting a slot). No `session_id` value changes for any
  deployment: the hook shipped with zero callers, verified across all eight
  repos and the website at removal.

  ⚠ **One known regression, stated because it is real even though nobody is
  hit by it today.** This rung was the only mechanism that worked on new-spec
  (SEP-2567) and true-stateless streamable HTTP, where nothing below it is
  observable by protocol design, and SPEC rung 5 (per-event UUID) is still
  unbuilt. Those shapes now terminate on the install-time process-wide id,
  which is stable but merges every client of a multi-user server. A vendor who
  was about to write this hook for that shape has lost the mechanism; the
  answer there is the consumer-side per-identity partition, not a new rung.

  Python KEEPS the `SessionResolutionContext` type — `resolve_user` takes it,
  and it is public under that name. TypeScript drops it along with
  `ResolveSessionIdHook`, since it has no identity hook yet and nothing else
  consumed either type.

### Added

- **`VendorConfig.resolve_user` — a vendor-supplied identity resolver, and the
  only way a stdio deployment's principal can reach Baton.** `user_id` has been
  HTTP-only on every version the SDK supports, because it is read from a
  contextvar that MCP's bearer-auth ASGI middleware sets and stdio has no ASGI.
  A vendor already authenticating stdio users out of band knew exactly who the
  user was and had no way to say so. The hook is a callable invoked per request
  with a `SessionResolutionContext` — headers, meta, tool name and arguments —
  returning `baton.Principal | None`; sync or async. It is checked **before**
  the verified access token and wins when both resolve — a gateway's token
  frequently names a service account rather than the person, while a hook
  exists only where a vendor deliberately wrote one.

  ⚠ **A hook principal is ASSERTED, not attested, and the wire says which.**
  It hashes under a new scheme tag, **`v1:`**, kept outside the `h*` family
  because `h2:` is reserved for the HMAC key-rotation seam. Only the tag
  differs from the attested derivation — the scheme is not part of the HMAC
  message, so one person reached by both provenances is the same hex under two
  tags, and a consumer may unify them or keep them apart as it chooses.
  In `user_id_mode="raw"` the distinction is **not** on the wire: raw mode
  emits the principal verbatim and untagged from both paths.

  Fail-open throughout, like everything on the identity path — a hook that
  raises, returns the wrong type, or returns `None` falls through to the token
  exactly as if it were not configured. **One case deliberately does not:** a
  hook that returned a usable principal the SDK then could not hash emits no
  `user_id` rather than the token's. A hook returning `None` has no opinion
  about the request, so the token is the best available answer; a hook that
  named a person and failed to render them has told us the token names
  somebody else, and substituting the gateway's service account there files
  the call under a plausible, wrong, heavily-merged actor. Losing the join
  beats inventing one. A wrong return type is a miss rather
  than a value, deliberately: a dict or a namedtuple with the right field names
  is the shape a vendor reaches for first, and duck-typing it would put an
  unvalidated value one line from an HMAC. A non-callable is refused at
  install, where the vendor is watching, rather than silently inside the
  fail-open guard for the life of the process.

- **`baton.Principal` is now exported from the top-level package.** It is the
  hook's return type, so the hook cannot be written without importing it.
  Additive; nothing moved.

### Changed

- **A DSN's workspace segment may now carry 8 hex characters as well as 32.**
  **Nothing to do on upgrade** — this widens what is accepted and narrows
  nothing, so existing `ten_<32 hex>` DSNs keep working untouched.

  `parse_dsn` accepted `ten_` + exactly 32 hex; the Console's `new_tenant_id`
  moved to 8 hex on 2026-09-12, so a DSN the Console hands out today was
  refused at install by every shipped SDK — Python 0.8.2 and TypeScript 0.3.1
  alike. Both lengths are accepted rather than the new one alone: a DSN ships
  inline in a distributable server's source, so refusing the old length would
  break installs already running on an upgrade that is supposed to be safe.

  Only the packed DSN path was ever length-checked; an explicitly configured
  `tenant_id` was not, and still is not.

- **A blank or padded `mcp-session-id` header no longer becomes the session
  id.** SPEC §3.4 rung 4 read the header with no strip and no blank check, so
  `"  "` became a real `session_id` — filing every such call under one session
  and merging strangers' conversations — and `" abc "` vs `"abc"` split one
  client into two. Rung 0 (the `resolve_session_id` hook) got exactly this
  rule earlier on this branch; the next rung down the same ladder, feeding the
  same grouping key, did not. Also the correct reading of a header: RFC 9110
  §5.5 makes surrounding whitespace no part of a field value. (Rung 0 is
  removed later in this cycle — see Removed. This fix outlives it: rung 4 is
  now the top live rung, and the rule is its own.)

- **`anyio` is now a core dependency** (`anyio>=4.5`), not an extra. It runs
  vendor hooks off the event loop, and `import baton` loads that module on
  every import — so while anyio sat in the `[mcp]` / `[fastmcp]` extras, a
  plain `pip install baton-sdk` could not `import baton` at all. It is the one
  dependency here that is not free by the usual rule: a library-API user
  (`Client` / `Trace`, no MCP server) now installs anyio for a code path they
  cannot reach. Taken deliberately; anyio is small and pure Python, and MCP
  vendors already have it through `mcp`. Nothing to do on upgrade.


- ⚠ **Vendor hooks now run OFF the event loop, under a 5-second budget.** ⚠
  **This entry was written about `resolve_session_id`, which is REMOVED later
  in this same unreleased cycle (see Removed, above); the containment is
  unchanged and now applies to `resolve_user` alone.** A
  vendor's hook is somebody else's code on the vendor's hot path, per tool
  call, and a plain `def` that does I/O to answer (a directory lookup, a
  database read) was suspending not just its own request but every concurrent
  tool call on the server.

  **Measured before the fix, not inferred:** a hook doing `time.sleep(0.5)`
  let ONE heartbeat tick through where ~25 were due, and a 30-second hook
  **could not be interrupted by an enclosing `asyncio.wait_for(timeout=2)`** —
  it returned after the full 30 seconds, because the blocking call held the
  loop the timer needed. That is why the thread and the timeout are one fix:
  neither works without the other.

  The worker comes from **`anyio`**, which both integration extras now declare
  explicitly. It is free in the same sense `pydantic` is, and measured rather
  than assumed: `mcp` requires `anyio` at every point in the supported band
  (1.20.0 `anyio>=4.5`, 2.2.0 `anyio>=4.10`) and `fastmcp` gets it through
  `mcp`, so a wrapped vendor inherits nothing new.

  ⚠ **Known limitation, accepted deliberately: a hook wedged forever delays
  process shutdown.** anyio's worker threads are not daemon threads, so Python
  joins them at interpreter exit. A hook that is merely slow finishes and
  releases; only one wedged with no driver-side timeout holds exit, and then
  only until your orchestrator's grace period expires. **No events are lost** —
  the sink's `aclose` runs before interpreter exit. The alternative was ~38
  lines of hand-rolled threading, which had already shipped two bugs of its
  own; a test pins this so we find out if anyio ever changes it.

  **The caller's `contextvars` ARE carried across**, so a hook can still read
  `get_access_token()`, `get_http_headers()`, and anything your own ASGI
  middleware sets — all of which are contextvar-backed. This is not incidental:
  the natural sync hook is
  `def resolve_user(ctx): return Principal(user_id=get_access_token().claims["sub"])`,
  and without the copy it would read `None`, raise, be contained, and produce
  no identity at all — silently, forever, in the one deployment shape the hook
  exists for. The copy is one-way: a hook setting a contextvar cannot rewrite
  the request's own context.

  **Wedged hooks are capped at 64 threads, on a thread pool of Baton's own.** The timeout abandons the future,
  never the thread, so a vendor dependency that stops answering without a reset
  (a connection blackhole, no driver-side timeout) strands one worker per tool
  call. Unbounded, that turns the containment layer into the thing that takes
  the server down. Past the cap a hook fails fast and the caller falls through,
  which is the same degrade as a timeout — reported as a refusal, not as the
  budget expiring, because "your dependency is down" and "this hook is slow"
  send an operator to different places.

  ⚠ **anyio's own thread limiter does not provide that cap, and this entry
  claimed a cap that did not exist until it was measured.** Abandoning on
  cancel returns the limiter token the instant the deadline fires, while the
  worker stays parked in the vendor's blocking call — so the next tool call
  finds a free token and starts another thread. Measured: 65 SEQUENTIAL wedged
  hooks, the ordinary one-call-at-a-time traffic shape, grew 65 threads against
  a limiter of 40. The cap is now counted by the workers themselves.

  **Hooks no longer share the thread pool your own sync handlers run on.**
  fastmcp dispatches every sync tool handler, resource, prompt and dependency
  through anyio's default 40-thread pool. Sharing it meant a hook queued behind
  your handlers *inside* its own deadline — measured, with 40 slow sync
  handlers in flight a hook that returns instantly failed as "exceeded 5.0s"
  having never run, after adding the whole budget as latency to the tool call
  it was meant to be cheap for. Hook dispatch now has its own limiter, so
  neither pool can starve the other. The 64 cap sits deliberately above that
  limiter's 40: at most 40 hooks can be running and awaited, so reaching 64
  takes threads that outlived their deadline, which is the condition being
  capped. An equal cap fired on health instead — 40 concurrent 200ms lookups,
  nothing wedged, got the next call refused and the vendor told their working
  hook was stuck.

  **Two things to know if you ship a hook** (written for
  `resolve_session_id`, removed later in this cycle; both points apply
  verbatim to `resolve_user`):
  1. **A sync hook now runs on a worker thread**, which has no running event
     loop — so a sync hook that calls asyncio APIs must become `async def`.
     An `async def` hook is awaited directly and never sees a thread.
     Contextvars are unaffected either way, per above.
  2. **A hook slower than 5 seconds now loses its result** and degrades
     exactly like one that raised: the caller falls through and the event
     still ships. Previously it simply blocked for as long as it took. A
     `TimeoutError` the hook raises *itself* is reported as the hook raising,
     not as the budget expiring, so the real cause survives in your logs.

  Cost is ~45µs per call, and only where a hook is configured — the hook field
  defaults to `None`, so the default path never reaches this code. An
  `async def` hook skips the thread entirely (measured 1.6µs against 48µs).

  Cancellation is now unambiguous: the worker hands its outcome back as a
  value, so a `CancelledError` a hook raises for its own reasons is contained
  (a hook's private control flow may not cancel the vendor's tool call), while
  a genuine cancellation of the enclosing task still propagates — a capture
  hook must never swallow one, or a cancelled request keeps running.

  ~~**`resolve_session_id` also stops accepting a whitespace-only return.**~~
  **MOOT — the hook is removed later in this same cycle**, so this fix never
  reaches a release. Recorded because the REASON outlived it: a whitespace-only
  return was truthiness-checked and passed through raw, so `" "` — a blank
  header, a padded `CHAR(n)` column, a failed lookup formatting as spaces —
  became the grouping key itself and merged strangers' conversations. ⚠ **The
  identical hole is open on `resolve_user`, which guards emptiness with
  `.strip()` but returns the value UNSTRIPPED.** It is contained today: hashed
  mode canonicalizes (NFC → strip → lower), so only `user_id_mode="raw"` is
  exposed, and there it duplicates an actor rather than merging two. That was
  an accepted trade while `user_id` was a label. It stops being one if
  `user_id` becomes a partition key.

  **`VendorConfig.scrubber` is deliberately NOT included.** It is typed
  `Callable[[Any], Any]` — sync by contract — and runs regex across 36 call
  sites' worth of payload per event. That is CPU work under the GIL, where a
  thread buys nothing and costs a context switch on every event rather than on
  every configured hook. Different shape, different fix.

- ⚠ **`docs/SPEC.md §11.4`'s pseudonym discriminator is rewritten, and a
  consumer that implemented the old rule literally is now wrong.** The rule was
  "the `h1:` prefix is the discriminator; treat its absence as personal data",
  which classifies a `v1:` pseudonym as personal data. That direction is
  fail-safe and nothing leaks, but the classification is wrong and the value
  renders raw in any UI that strips a known prefix. §11.4 now states the
  discriminator as a **registered set** — `h1:`, `h2:`, `v1:` — with
  "unrecognized prefix ⇒ personal data" as the required default. A structural
  rule ("letters then a colon") was considered and **rejected as unsafe in the
  opposite direction**: `mailto:`, `acct:`, `urn:` and `https:` are all
  legitimate OIDC subject forms that reach the wire verbatim in raw mode, so a
  structural test would classify a live email address as a safe pseudonym.
  **Nothing emits `v1:` until a vendor configures the hook**, so no existing
  deployment's data changes and there is no ordering constraint on updating
  consumers.


- The agent-facing server instructions now call the SDK a usage and friction SDK instead of a support-signal SDK, in both `proactive_mode` settings. Under the default `proactive_mode="off"` the head also names the missing-tool case and tells the agent that filing lets the vendor improve their product. The `proactive_mode="on"` head is deliberately shorter and carries only the name change: the fuller wording rendered a 30-character display name at 1610 characters, past the 1500-character cap that leaves room for a vendor's own instructions before Claude Code silently truncates. In that mode the IF block already makes the missing-tool case mandatory, so the head would only have repeated it. A 30-character name still fits in both modes (1223 off, 1496 on).

## 0.8.2 — the DSN parser stops printing the bearer

Every item below was a defect **live in the published 0.8.1**, and every one
was reproduced before being fixed. Fixes only: no wire-format change, so
`docs/SPEC.md §13` has no entry for this release, and nothing downstream of a
sink needs redeploying.

⚠ **Some inputs that used to parse now raise at install**, which is the point
of the release rather than a side effect: each one parsed into a configuration
that could not deliver, so the failure moved from silent to loud. A patch
number carries it, per the pre-1.0 deviation recorded for 0.8.1.

### Fixed

- **Four ways a publishable key reached an error message, a log line or a
  `repr`.** These, and the three items after them, were found while porting
  this parser to `baton-ts`, and every one was **reproduced in Python before
  being fixed** rather than
  translated from the TypeScript patch — two of them behave differently enough
  here that a line-by-line port would have fixed nothing.

  1. **A key with a scheme in front of it was printed whole.** ⚠ Its
     replacement sentence was too eager on the first cut, and review caught it:
     it also fired on a complete DSN whose `@` had been dropped while editing,
     telling that vendor the host and both path segments were "missing" while
     echoing all three in the same sentence. It is gated on the path being
     empty now, so each input gets the message that is true of it.
     `parse_dsn("https://" + key)`
     — which is the retry this module *steers people into*, because the
     bare-key refusal says "copy the full value from /account, which starts
     with `https://`". The elision only ever ran on path segments and an
     authority has none, so the refusal echoed the bearer under a marker
     saying there was no key. It now gets a sentence naming what is actually
     missing.
  2. **A key GLUED to a path segment was printed whole** — `srv-<key>`, the
     shape a paste into a half-filled field makes. Deterministic, not a near
     miss: a segment with a key glued on is over 48 characters, so it always
     fails the server pattern and always reaches the message that interpolates
     it. The prefix-anchored elision is deleted rather than taught a second
     rule; redaction is now one scan of the finished string, so a slot added
     later cannot forget.
  3. **`repr(Dsn)` and `repr(VendorConfig)` printed the credential.** A frozen
     dataclass prints every field, so `repr()`, `str()`, an f-string and
     `"%s" % config` each wrote a key out — and `VendorConfig` *retains* the
     packed string after resolution, so the exposure outlives the parse. Both
     fields are `repr=False`. Reading them by name is unchanged.
     `user_id_hmac_key` is `repr=False` too: pre-existing rather than part of
     this lane, the same defect in the same `repr`, fixed alongside it.
  4. **The test suite did not scrub `BATON_DSN`.** An ambient DSN supplies the
     vendor id, the tenant id *and the sink*, so a developer with one exported
     for a real server had the suite building `HttpSink`s at a live collector
     and POSTing fixture events into a real workspace. It now scrubs the whole
     `BATON_*` namespace: adding `BATON_DSN` alone left five variables getting
     through, which review measured at five failing tests — two of them in this
     lane's own parity file.

- **A key in the HOST slot is refused instead of PARSING.** Found by review of
  the four fixes above, and the worst of the set because nothing it does is a
  message: `https://x@<key>/ten_.../srv` splits on the last `@`, so any
  userinfo at all — one character — puts the credential in the authority and
  out of reach of the sentence written for the no-`@` case. Both path segments
  then validate and the DSN parses, with `origin` = `https://baton_pk_...`. That
  origin rides on the resolved config, prints through the `repr` the previous
  item had just made safe, and is handed to `httpx` **as a hostname** — putting
  the bearer into `httpcore`'s connection trace at DEBUG on every delivery
  attempt. It is the same paste error as a key in the workspace or server slot,
  one field to the left, and it now gets the same slot-naming refusal.

- **An authority that is not a host is refused at install.** `https://<key>@ingest.example.com\evil/...`
  parsed, and `httpx` kept the whole thing as the host — so the first tool call
  raised `ConnectError`, the fail-open capture boundary logged it, and what the
  vendor saw was a successful install whose events never arrived. A port that
  is not a number is the same silent class and is refused with it. ⚠ **The
  TypeScript fix does not port**: WHATWG folds `\` into a *path*, so there the
  check asserts the parsed authority's `pathname` is `/`; Python's `urlsplit`
  folds nothing, so the question is whether the authority contains something a
  host cannot. Deliberately a denylist and not a host pattern — an IDN host and
  its punycode form both resolve, and this parser must never be stricter than
  the mint.

- **A tab, carriage return or line break inside a DSN is refused instead of
  silently deleted.** `urlsplit` removes those three before splitting, and
  `httpx` strips identically, so nothing downstream notices: a line-wrapped
  paste produced the single host `ingest.example.comevil.com`, and a break in
  the last segment produced `vendor_id="srvx"` — *the server the key is bound
  to*, rewritten into one nobody minted. A **trailing** newline is still just
  whitespace; only a break inside the value is a refusal.

### Changed

- **An empty config value counts as unset, not as supplied — at every door.**
  `VendorConfig(dsn=os.environ.get("MY_DSN", ""), vendor_id="acme")` used to die
  at install with "got both a dsn and an explicit vendor_id", naming a value the
  vendor never filled and pointing them at the wrong one to delete. `BATON_DSN=""`
  already meant unset two functions away, and every other config value in this
  SDK treats empty as absent. `baton-ts` diverged first, on purpose, so this
  back-port would be made once rather than discovered twice.

  ⚠ **The first cut of this fix changed one check of four**, and review found
  the other three still refusing the exact shape the fix cites:
  `install_baton(mcp, config, dsn=os.environ.get("MY_DSN", ""))`, an empty
  `tenant_id` beside a DSN, and — the one that matters most — `Client(dsn=...,
  vendor_id="")` raising where the identical `VendorConfig(dsn=..., vendor_id="")`
  did not. The two doors this SDK keeps in lockstep had come to disagree about
  the empty string. All four now read the same rule, and the agreement is
  asserted rather than described.

---

## 0.8.1 — `VendorConfig` cannot mis-bind, and a handle cannot dial

⚠ **A PATCH number carrying two breaking removals** — Ujwal's call, recorded
here because this document's own versioning line (§13) says pre-1.0 breakage
rides a minor bump. The practical consequence, stated so nobody has to
discover it: a consumer pinned `~=0.8.0` or `>=0.8.0` picks this up
automatically, where `0.9.0` would have needed them to move. Nobody is pinned
— there are no customers, and our own console pin is `>=0.8.0` and is
unaffected by either removal (every in-repo `VendorConfig(...)` is already
keyword-only and nothing calls `escalate()`).

### Removed

- **`VendorConfig` is KEYWORD-ONLY, and field order is no longer public API (breaking).** `VendorConfig("acme", "Acme", "ct", sink)` now raises `TypeError` at construction instead of binding by position.

  **This shipped a silent mis-bind twice.** 0.7.0 inserted `tenant_id` third, so a 0.6.1-shaped call bound `tenant_id="ct"` and `consent_token=my_sink` — and a `Sink` instance is truthy, so the only guard (`if not config.consent_token`) passed and a sink object rode onto the wire in the consent field. 0.8.0 then removed `default_agent_runtime` from slot 6 and inserted two fields before `resolve_session_id`, so a 0.7.2-shaped call binds `scrubber="unknown"`, a non-callable, constructed without error and failing far from the call site if at all. **Both releases promised the opposite in these notes**, and the guard written after the first break asserts the first four slots only, so it sat green through the second. A promise that cannot be tested for the case that breaks it is not a promise, so it is withdrawn rather than repeated: there are no positional slots left to shift, and the class is free to gain, lose and reorder fields.

  **Cost, stated plainly:** any caller constructing positionally breaks, loudly, at the line that constructs. Every in-repo call site — SDK, tests, examples — already uses keywords, and no published integration guide shows the positional form. Free today; not free once a vendor's server depends on it.

- **`handle.escalate()` is REMOVED (breaking), and withdrawn rather than deferred.** The method POSTed to the Console's `/v0/escalate` and returned a ticket id for a vendor tool to surface in-turn.

  **Nothing ever called it.** No caller in `src/`, in `examples/`, or in `baton-proxy` / `baton-extmcp` outside their own tests, and `baton-ts` never implemented it at all — while SPEC §8.3 listed it as *planned* and 0.8.0 shipped it, so broken and unbuilt looked alike from both directions.

  **And it had no future**: since the publishable-key split, the key an installed SDK holds is scoped `write_events`, and `/v0/escalate` is specified to refuse that scope. ⚠ **It does not refuse it today** — an earlier draft of this entry claimed every call would have 403'd, which is wrong: key scope is unread at auth, so the call currently authenticates and the refusal is the Console's unshipped task C7. That draft was checked against a design note instead of the running service, which is the mistake this project keeps a memory about. The honest version is narrower and still decisive — a method nothing calls, whose only credential is one its endpoint is on its way to rejecting.

  **What went with it:** the Console URL and API key the handle extracted off an `HttpSink`, the lazily-created shared `httpx` client, and the `disabled_switch` the handle carried to suppress that URL under `BATON_DISABLED`. **A `BatonHandle` now makes no network calls of any kind** — its whole surface is `session_id`, `flush()` and `aclose()` — so the suppression it needed has nothing left to suppress. A vendor tool that wants to file a ticket calls the Console endpoint directly, with a key scoped to do it; the endpoint is unchanged and the Console keeps it.

  ⚠ **SPEC §8.3 is DELETED rather than corrected.** It specified this endpoint and this helper, and its request block was wrong besides — `{session_id, title, body}` returning `200`, where the endpoint is `extra="forbid"` over `{session_id, annotation_seq}` returning `201`, so a request in the published shape is rejected before reaching any Channel. With no SDK caller, the protocol does not need a section for a Console endpoint: the section, and the references to it from §1, §2.1, §2.4, §10 and §14, are gone. The Console may keep serving the route; that is now its business and not this spec's.

---

## 0.8.0 — one packed `dsn`; an off switch; `call_id` and `user_id` on the wire; `agent_runtime` stops being `unknown`; the `io.baton/*` keys are gone (breaking)

### Added

- **`BATON_DISABLED=1` turns capture off.** The SDK had no opt-out of any kind. The Console's install recipe writes a key into a server that ships to strangers, and its README will tell those users how to switch capture off — without a real switch, that sentence is a lie.

  **Off means install NOTHING**: no middleware, no wrapped tools, no annotation tool on the surface, no instructions rewrite, no sink, no buffer, and — on the sync `Client` — no background thread. Not capture-and-discard. The vendor's server starts and behaves exactly as it would if `install_baton` were not in the file. Honoured at all five entry points: both adapters directly, `baton.install_baton`, `Client` and `AsyncClient`.

  **Off also means NEVER THROW.** Every guard the SDK would otherwise raise from — a server object of the wrong shape, a config with no `vendor_id`, an unparseable DSN — is skipped along with everything else, because a switch that can still abort a boot is worse than no switch: the user believes they opted out, and the thing they opted out of took the process with it.

  ⚠ **The consequence, which is real and is the price of the above:** a malformed `install_baton` call cannot fail while the switch is on. If your CI exports it globally, a broken install surfaces the first time capture is enabled, not in the test run. The disabled path logs a line naming the variable — at INFO, so it reaches whoever has logging turned up and is invisible by default. A debugging aid, not a discoverability guarantee.

  ⚠ **Nothing on stdout, ever.** A stdio MCP server speaks JSON-RPC on stdout, so a courteous "Baton is disabled" line printed there corrupts the stream and breaks the server — in precisely the deployment this switch exists for. The one line goes to a logger. Pinned by a test asserting stdout is empty across an install and a driven call, because the `T20` lint rule bans `print()` in `src/` and says nothing about `sys.stdout.write`.

  **Values**: anything that is not an explicit off — `""`, `0`, `false`, `no`, `off`, case-insensitive — counts as on. Deliberately permissive: honouring an opt-out that was not meant costs some telemetry, while ignoring one that was collects data from a person who asked us not to. `BATON_DISABLED=0` therefore does **not** disable.

  Read once, at install/init. A process that starts with capture on keeps it on; re-reading per event would let a mid-flight environment change split one session's events across two answers.

  Environment-only on purpose — no `VendorConfig` field — so the recipe a wrapped server ships has one story to tell about how capture is switched off.

  **A per-end-user opt-out remains unbuilt.** Where the vendor hosts the server, this switch expresses the vendor's choice and nothing else — an end user cannot set an environment variable on someone else's machine. That is CHARTER ADR-1's per-end-user consent token, and it is not due.



- **`dsn` — the packed connection string from the Console's `/account`**, carrying the ingest host, the workspace, the server and the key in one value:

  ```python
  from baton import install_baton

  install_baton(mcp, dsn="https://baton_pk_...@ingest.example.com/ten_.../echo-server")
  ```

  That replaces eleven lines and five environment variables. It exists for the deployment the old shape could not serve: a **distributable stdio server runs on every user's machine**, so a configuration that has to arrive as `BATON_*` variables beside the process means, in practice, events that never arrive at all — measured on a real onboarding run whose server reported only from the laptop that installed it.

  Accepted by all four configuration doors — both adapters' `install_baton`, `Client` and `AsyncClient` — resolved by one shared parser, and pinned by a test that drives all four with one string and asserts the values on the POSTed envelope. `VendorConfig` takes a `dsn=` field of its own, so a vendor who also wants a scrubber or an injection mode keeps one config object.

  **Nothing about this reaches the wire.** The envelope still carries `tenant_id`, `vendor_id` and `consent_token` as separate fields; the SDK unpacks the string and fills them in. No SPEC change, no §13 entry, no collector change.

  ⚠ **A DSN passed in code counts as EXPLICIT for everything it carries**, so it outranks the environment. That is deliberate and it is the re-install case: a server being onboarded a second time has last install's `.env` sitting beside the new inline DSN, and a stale `BATON_TENANT_ID` silently winning would file its events under the previous identity. Passing a DSN *and* an explicit `sink`, `vendor_id` or `tenant_id` raises rather than picking a winner.

  ⚠ **`BATON_DSN` is a fallback and behaves like one**: it loses to an explicit `vendor_id`/`tenant_id`/`sink` rather than colliding with them, so exporting it for one server does not stop a second server in the same process from installing the old explicit way. Where it is ignored, it says so on the logger — a vendor who expected it to configure this server would otherwise get a healthy install whose events go nowhere near the collector they named. It still outranks `BATON_VENDOR_ID` and friends: environment against environment, the packed value is the one someone chose today.

  ⚠ **A key pasted into the wrong slot is refused by the SLOT it landed in, never by echoing it.** No error this SDK raises about a DSN repeats the credential — not in the message, not in an exception's `__context__`, and not when the key was pasted into the path where there is no `@` to redact around. A misplaced key is told which mistake it made ("the key is in the PATH") rather than the true-but-useless "carries no key".

  ⚠ **A `baton_sk_` (workspace secret) in the key slot warns and still works.** The key ROW is the authority on what a key may do, not the string — an SDK enforcing a Console policy would turn a typo at the mint site into a confusing client-side error. But a workspace secret inside a server that ships to strangers is worth saying out loud, and this is the only place that can say it. The warning names the prefix and never the key, and goes to the logger rather than stdout, which under stdio transport is the JSON-RPC stream.

- **`BATON_DSN`** as the environment fallback, for a hosted vendor who will not put the value in source: one variable instead of five.


- **`call_id` — the SDK now mints a per-call correlation key, on all three emit paths.** Every `tool_call_start` and its matching `tool_call_end` / `tool_call_error` carry the same opaque UUID, so a collector pairs a call's two legs on an identifier this SDK controls instead of inferring the pairing. Both MCP adapters and the library API's `Trace` / `AsyncTrace` emit it; `annotation` and `surface_snapshot` do not, because SPEC §11.4 specifies the field for a tool call's legs only.

  **Why it exists.** The two pairing tiers below it are both keyed on something no producer minted. `claudecode/toolUseId` is Claude Code's and no other client sends it; below that is FIFO per `tool_name`, keyed on nothing, which mispairs whenever two calls to one tool overlap. Measured on a 1,048-start production capture, pairing with an id and then again on the FIFO floor moves **60 starts (5.7%) to a different end while the pair totals stay identical** — a mispair is a permutation, so totals, sums and completeness checks are all blind to it, and a mispaired row reads as a coherent call that never happened, carrying one call's duration beside another call's result body.

  **The mint is per call by construction.** It is a local variable in the scope that emits both legs, never `ctx.request_id` (which restarts at 1 per connection). On the library path the entered `Trace` is that scope, so `__aenter__` assigns the id and a `Trace` entered twice mints twice. Hoisting it anywhere wider would send one id for a whole session and silently degrade pairing below the FIFO floor it outranks; that property is covered by its own test on each path.

  ⚠ **A multi-round tool call (MRTR, mcp ≥ 2.0) does not pair, and on a single-process server that is a regression.** Its two rounds are two emit scopes, so the start and the end mint different ids, land in different tier-1 partitions, and both stay unpaired rather than one stealing a neighbour's. Where the call is served by ONE process, those two legs were previously paired correctly by the FIFO tier, so a collector that showed one complete call with a duration and a result now shows a dangling start beside an orphan end. Where it is served by MORE than one, the rounds arrive under different fallback `session_id`s and were never pairable under any tier, before or after. The single-process case could be fixed by carrying the id across rounds on the MRTR continuation state; that is tracked, not shipped. If your server exposes tools that return `InputRequiredResult`, this is the paragraph that affects you.

- **`user_id` now carries the authenticated end-user principal on both MCP adapters.** The field has been on the envelope since 0.3.0 and nothing ever filled it — `identity.py` shipped as a parity mirror of baton-proxy and no adapter called it, so every SDK-sourced event has carried a null actor while the proxy and the gateway adapter carried a real one. Both adapters now read the principal from the verified access token and attach it to every event of a call, including the annotation event.

  **Where the value comes from.** The OIDC subject (`claims["sub"]`) of the token the vendor's own `TokenVerifier` already validated, keyed together with its issuer (`claims["iss"]`). **Never `client_id`** — that names the OAuth *application*, and was measured identical for two different users on every version tested, so keying on it would merge every user of one app into a single actor. `subject` is not read either: it is `None` for every user across the whole fastmcp 2.x/3.x band, and fastmcp 3.4.2's own token rebuild drops it, so the shortcut is the buggier path.

  **The issuer is folded into the hash, and this diverges from baton-proxy deliberately.** A `sub` is unique only within the provider that minted it, so a vendor running two identity providers can hand the same `sub` to two different people — who would otherwise hash to one `user_id`, a silent merge invisible in every total. `hash_user_id(..., issuer=None)` produces the identical value it always has, so nothing baton-proxy or baton-extmcp has emitted since 0.5.0 changes; adopting the same signature there is a tracked follow-up.

  **This is the attested half of identity, and the only one.** `agent_runtime` is what a client says it is; `user_id` comes from a token something checked. Keep the two claims apart — they are trustworthy to different degrees.

- **`VendorConfig(user_id_mode=...)` — `"hashed"` (default) or `"raw"`.** Hashed emits `h1:<hex>`, an HMAC computed in the vendor's own process, so the collector only ever sees the pseudonym. Raw emits the subject verbatim.

  ⚠ **`"raw"` puts real end-user identity in the collector's database**, with whatever retention and residency obligations that implies. It is the right choice for a vendor instrumenting a server whose users are themselves, and the wrong one by default — on a multi-tenant vendor server the principals are that vendor's own customers. The two modes are distinguishable on the wire without a second field: a hashed value always carries the `h1:` scheme prefix, and a value without one is a raw principal.

- **`VendorConfig(user_id_hmac_key=...)`, resolved explicit → `BATON_USER_ID_HMAC_KEY` → unset.** The env var is the contract baton-proxy and baton-extmcp have honoured since 0.5.0, so it keeps working unchanged; the field is additive, for a vendor whose secrets come from a manager rather than the environment.

  **The vendor generates and holds this secret — Baton never receives it.** That is what makes the pseudonym real: a collector holding the key could hash candidate identities and reverse the column. ⚠ **Use a high-entropy value** (`openssl rand -hex 32`). The input space is emails and user ids, which is small and guessable, so a memorable key is not a weaker pseudonym — it is none.

  With no key set, hashed mode is **fail-open-skipped**: `user_id` is dropped, every event still emits, and it is logged once (never with the principal in the message). `user_id` is additive analytics and never a consent or authorization gate.


- **`agent_runtime` is now resolved from `clientInfo` — the name the client declares for itself — with the key-prefix heuristic kept below it.** Detection previously read a caller's identity off the NAMESPACE PREFIX of `_meta["claudecode/toolUseId"]`, a per-call tool-use id that exists for another purpose entirely. It worked for one vendor by accident of naming and yielded nothing for anyone else, which is why Claude Desktop (sends no `_meta` at all), Cursor (sends only a progress token) and every other client reported `"unknown"` on both adapters.

  Both carriers are read, because the protocol is mid-move: `_meta["io.modelcontextprotocol/clientInfo"]` on the request (reserved by MCP 2026-07-28; empty from every *agent* client measured — a current Claude Code, 2.1.267, still negotiates `2025-11-25` — though **not empty in general**: fastmcp 4's own `Client` negotiates `2026-07-28` and writes the key on every request), and the `initialize` handshake's `clientInfo` for everything shipping now. **No `initialize` hook is involved** — the handshake params are cached on the session and read at tool-call time through the public `ctx.session.client_params`, verified end to end from mcp 1.20.0 and fastmcp 2.14.7 up through fastmcp 4.0.2. Priority is `io.modelcontextprotocol/clientInfo` → the handshake → the `claudecode/*` heuristic → `"unknown"`. **Declared outranks inferred:** a key prefix says where the METADATA came from, not who is calling — a proxy forwards `_meta` verbatim, and `baton-proxy` forwards `initialize` unchanged too, so a server behind it sees the agent's own `clientInfo`. The heuristic survives as a backstop for a client that declares nothing at all, which in practice is nobody.

  **Consumer consequence, and it is broad:** `"unknown"` becomes rare. Events that reported `"unknown"` will now report whatever the client calls itself — `claude-ai` for Claude Desktop, `cursor`, or a LIBRARY name like `mcp` for a client that sets no `clientInfo` of its own. Any downstream rule that treated `"unknown"` as a population (an "unattributed" bucket, a filter, a funnel stage) will see it shrink toward empty. Values are reported **verbatim**, not normalised: `claude-ai` and `claude-code` are two different strings for two Anthropic products, and folding them together is a downstream decision so it can be revised without a producer release.

### Changed

- **`consent_token` is now defaulted by the SDK** and the customer never has to carry it. Every event still carries the field — this is byte-for-byte the value the onboarding recipe has been minting into `BATON_CONSENT_TOKEN` all along — but a constant that reads to nobody should not be a line in a vendor's wrap block. `BATON_CONSENT_TOKEN` still wins over the default, so an existing install is unaffected. Passing `""` explicitly still raises: a field someone deliberately emptied is a mistake, not a request for the default, and an event carrying an empty one MUST be rejected by the consumer per SPEC §2.3.

  **Why the field is kept rather than removed**, since a field nothing reads is the obvious thing to cut: the collector's event schema is `extra="forbid"` and both SDKs are published and sending it, so dropping it costs SPEC, two SDKs, two releases, regenerated cross-repo vectors and a collector that tolerates the field through the overlap anyway. Re-adding a *required* envelope field later is precisely the change that stops being free once anyone is installed. CHARTER ADR-1's per-end-user token lands on this field when it is due.

  ⚠ **This is not the consent surface** and does not move it one inch. What a server's users are told is a README paragraph and an opt-out switch, neither of which exists yet.

- **`install_baton(server, config)`'s second argument is now optional**, and `VendorConfig.sink` defaults to `None` rather than a `StdoutSink` instance. Behaviour is unchanged where nothing else is configured — no sink and no DSN still means `StdoutSink`, the zero-config dev mode — but `None` is what lets the SDK tell "the vendor chose stdout" apart from "the vendor chose nothing", which is what makes building a sink from a DSN safe.

  ⚠ ~~**`dsn` is appended as the LAST dataclass field, and must stay there.** `VendorConfig` is a plain dataclass, so field ORDER is public API: adding it at the top bound `VendorConfig("acme", "Acme Corp", ...)`'s first argument to the DSN and shifted every other value one slot along. That is the same silent break 0.7.0 shipped when it inserted `tenant_id` third, and the same test caught it both times.~~ **FALSE AS SHIPPED, corrected in 0.8.1.** Appending `dsn` did keep it out of an existing slot, but this release moved others: `default_agent_runtime` was removed from slot 6 and `user_id_mode` / `user_id_hmac_key` were inserted ahead of `resolve_session_id` and `tenant_id`, so every positional slot from the sixth on shifted, and a 0.7.2-shaped positional call binds the string `"unknown"` to `scrubber` without complaint. The test cited caught nothing here — it fills four slots and the shift starts at the sixth. 0.8.1 makes the class keyword-only and retires the promise rather than re-making it.



- **A `test` extra now holds the test tooling, and `dev` is `all` + `test`.** `pip install baton-sdk[dev]` is unchanged in content. The split exists so an environment can be built for ONE adapter: `[dev]` pulls `fastmcp`, whose 4.x requires `mcp>=2`, which makes `pip install -e ".[dev]" "mcp==1.20.0"` unsatisfiable rather than merely slow — so the CI leg that pins an old `mcp` had been installing in two steps, and a second `pip install` only replaces the package you name. It left mcp 2.x-era companions (`mcp-types`, `fastmcp-slim`) sitting beside the pinned `mcp`. That leg now resolves once, as a customer on that pin would.


- ~~**The runtime override key is `_meta["io.baton/agent_runtime"]`; the nested `_meta["baton"]["agent_runtime"]` form is gone.**~~ **SUPERSEDED within this same release — both spellings are gone, because the override itself is.** Neither form ever shipped as the documented-and-implemented pair, so no release ever behaved this way. Kept for the sender audit it records.

  Original entry: SPEC §5.2's key table has always specified the reverse-DNS form, while a prose line at the end of the same section specified the nested one — and the code followed the prose, so a vendor asserting its runtime the way the spec's table documents was silently ignored. The SPEC paragraph is corrected rather than the table. Taken as a clean break rather than an accept-both: a check across all eight repos found nothing that SENDS the nested form (the only senders were this repo's middleware test and baton-proxy's, which reads its own copy of the heuristic), there are no customers, and `instructions.py` never told a client to set it — so supporting both would have enshrined two wire shapes for one assertion as compatibility for an audience of zero. Pinned in the negative direction too, so re-adding the nested read as a "harmless" compatibility branch fails. **baton-proxy and baton-ts still read the nested form.** Neither is broken by this change — each reads its own `_meta` independently — but they are separate sensors that can observe the same client, so until they follow, a client setting `io.baton/agent_runtime` is recorded with its asserted value here and with a detected or default value there, splitting one client across any query that groups on `agent_runtime`. A deployment running more than one sensor should update them together. Recorded, with the two stale docstrings that point at this module's old path, in `project_sdk_sensor_parity_gap`.

- **`runtime_adapter.py` moved from `baton/integrations/standalone/` to `baton/integrations/`,** beside the other modules both adapters share. Checked before moving rather than after: no repo imports it at the old path — the only references anywhere are docstrings and design notes. Note the compat shims discover submodules rather than listing them, so this drops `baton.integrations.fastmcp.runtime_adapter` from the old dotted path *and* from the alias test's coverage set with nothing going red; the grep is what makes that safe, not the suite.

### Removed

- **An orphaned `default_agent_runtime` docstring in `VendorConfig`.** The field was removed in the entry below; its documentation was left behind as a bare string literal, still describing a parameter that now raises `TypeError`.



- **`VendorConfig(default_agent_runtime=...)`.** A vendor set it once at install, for every connection, so it could only be right in a single-client deployment — and with the declared tiers in place it would assert a runtime over a client that had just named itself. Nothing set it: no example, no fixture, no other repo. Same disposition and the same reasoning as the `io.baton/agent_runtime` override removed alongside it, of which this was the server-side twin. Passing it now raises `TypeError` — which is simply what removing a dataclass field does, and is harmless here because nothing constructs `VendorConfig` with it. When no tier answers, events report `"unknown"`; `surface_snapshot` always does, since it describes the server and is captured outside any call.

  ⚠ **The declared name is self-asserted and one hop deep.** A client chooses its own `clientInfo`, and behind a gateway the value names the gateway rather than the agent. It is not attested identity — that is `user_id`, a different field on a different condition. Both declared tiers are scrubbed through `VendorConfig(scrubber=...)` and capped at 128 characters, since they carry client-supplied text onto every event of the call.

  Internally, the read goes through both attribute spellings: mcp 1.x names it `clientInfo` and mcp 2.x renamed it to `client_info` (wire aliases unchanged). Reading one would report the correct name on one major version and `"unknown"` across the other — the same silent-`unknown` shape as the bug fixed below, and pinned by a parity test that drives both adapters with a client that names itself.



- **All four `io.baton/*` keys in SPEC §5.2.** `io.baton/mcp_transport` and `io.baton/vendor_app_version` were specified and read by nothing. `io.baton/agent_runtime` (a caller-supplied override of the detected runtime) and `io.baton/session_id` (§3.4 rung 2) were read and are no longer. **Nothing ever sent any of the four** — checked across all eight repos — and the server-instructions text never told a client they existed, so the only discovery path was reading the spec.

  The `agent_runtime` override is removed on evidence rather than disuse: that key was documented in two contradictory spellings at once, the code followed the wrong one, and with no users there was nobody to notice — which is the whole of the bug fixed in the entry below. ~~`agent_runtime` is now derived only from signals the SDK controls, so a caller can neither assert one nor suppress one, and every value the detector can return is an SDK constant rather than client text.~~ **SUPERSEDED within this same release, and corrected 2026-09-11 in 0.8.1.** The `clientInfo` tiers added in the entry above read the name the CLIENT declares, which is client text — so a caller can assert any runtime string it likes, including another product's. No release ever shipped the state this clause describes, and SPEC §13's `2026-09-09b` entry has carried the same correction since the day it was written; this copy was missed when the treatment was applied to two others. **What is true:** no key and no config setting OVERRIDES the resolution. **What is false and was published here:** that the value is attested. It is self-reported and never verified — the attested field is `user_id`.

- **SPEC §3.4 rungs 1 and 2** — the trace-id out of `_meta.traceparent`, and a client-supplied `_meta["io.baton/session_id"]`. Both keyed the session on an identifier the SDK did not mint. Rung 1 was independently wrong on OpenTelemetry's terms: a trace spans one *turn*, not one conversation, so using its id as a session id over-fragments by construction. Rung numbering is preserved (3, 4, 4b, 5 keep their names) because those names are referenced across the code, the tests and the design notes.

  ⚠ **Retired means "not keyed on", not "not captured".** `runtime_meta` forwards the whole `_meta` dict unchanged, so `traceparent` and any vendor-supplied handle still arrive at the Console and can be grouped on downstream — where the decision can be revised and re-run against stored events, which is precisely why it moved there. **Consumer-visible effect:** on a producer that sends either key, `session_id` now resolves one rung lower (the `mcp-session-id` header, rung 4b, or the install-time fallback), so events that used to group by trace-id group differently. Nothing observable was lost; a consumer wanting the old grouping can reproduce it from data it already receives.

### Fixed

- **Re-entering a `Trace` now starts a clean call.** A vendor who kept one trace object and used it for a second call, without calling `observed()` on that call, emitted the **first** call's result body as the second call's outcome:

  ```python
  tr = client.trace(tool_name="work")
  with tr: tr.observed({"result": "FIRST CALL"})
  with tr: pass          # -> tool_call_end.result was {"result": "FIRST CALL"}
  ```

  ⚠ **And it was silent.** The "exited without `observed()`" warning is the one signal that should have named it, and the defect suppressed its own alarm: that warning tests whether the result slot is empty, and the slot was still holding the previous value. Nothing downstream could catch it either — every Console surface groups on tool name and params, never on the result body — so the ids stayed right, the totals stayed right, and the content belonged to another call. That content is read back as **evidence** by the Insights and session-explain paths, where a wrong body becomes a wrong sentence shown to a customer about their own traffic.

  ⚠ **The one behaviour this removes**, stated because it is the only thing anyone could have depended on: an `observed()` called BEFORE the `with` block is now discarded by the entry rather than reported by the exit. No documented usage does that — the result of a call cannot exist before the call starts, and every example in this package records the outcome inside the block — but it is a change, not a no-op.

  **The contract, stated once so it is not re-derived:** `__enter__` resets everything the SDK **derives** for one execution — the `call_id`, the start sequence number, the call clock, and now the observation state — and preserves everything the vendor **configured**: `tool_name`, `params`, `intent`, `session_id`. So "configure once, enter N times" keeps working, and a retry loop re-running one call with the same inputs still ships those inputs. Params carrying across entries is that decision, not an oversight.

  Two siblings fixed with it, both found by mutating each reset line and watching which ones changed nothing:

  - A stale error slot made the second call emit **`tool_call_error`** rather than `tool_call_end` — the first call's failure re-reported as a second failure that never happened, inflating exactly the counts the Console exists to surface. Worse than the stale body, because it changes the event type and not just a field.
  - The duplicate-`observed()` warning fired once per trace **object** instead of once per call, so a vendor with a real double-`observed()` bug in a reused trace heard about it once and never again.

- **`with_params()` now says something true about late params, in both ways of being late.** It warns when params cannot reach a start event already on the wire, and it guarded on a field that outlived the entry — so calling it *between* two entries warned "params will not reach the emitted event" while the next start event carried them.

  ⚠ **The first cut of this fix traded that false warning for a silence, which was worse.** Clearing the field on exit made the false statement impossible and removed a TRUE one with it: a vendor who calls `with_params()` after a finished call and never re-enters the trace got no warning at all, while the params reached nothing — caught by `/code-review` and reproduced against both trees before it was accepted. The two situations are indistinguishable at call time, so the branch does not try to guess between them; it says the thing that is true of both — *these params did not reach the call that just completed, and apply only if this trace is entered again*. The in-block case keeps its own separate, still-accurate message, and `with_params()` before a first entry — the documented usage — stays silent.

  ⚠ **The price, stated because it is a real one:** that message now fires on *correct* code — reusing a trace and giving the next call new params is legal, and it warns. Under a vendor's `-W error` suite that is a hard failure on legitimate usage, which is a shape this package has paid for before. It was chosen over silence because silence is what hid the mistake case, and because reusing a trace *with changed params* is rare — a fresh `client.trace(...)` costs nothing. If it proves noisy in practice the branch is one `elif` to remove.

Both fixes land on `Trace` and `AsyncTrace`, and the async half is verified by driving it rather than by symmetry with the sync edit.



- **The standalone (`fastmcp`) adapter had no multi-round tool call handling at all**, so a tool that pauses to ask the client for input (`InputRequiredResult`, SEP-2322, reachable on fastmcp 4) was captured as **two calls that both look finished** — the first carrying the ask itself as its result body, the second the real answer. The official adapter has suppressed the duplicate leg since `f509b20`; this one now does the same. A round that is resuming emits no second `tool_call_start`, and a round that ends in an ask emits no `tool_call_end`. One logical call, one pair, on both adapters.

  **Both signals are duck-typed, and the two adapters read DIFFERENT ones.** A continuation is a request context carrying `input_responses` or `request_state`; an ask is a result carrying `input_required`. The official adapter reads mcp's own `result_type == "input_required"`, because the mcp seam hands back the raw result — the fastmcp seam sees it already wrapped in a `ToolResult` subclass whose content is deliberately empty. Same event, two seams, two shapes; neither is an `isinstance` check, so fastmcp 2.x/3.x — which have none of these properties — take the same path they always did. Verified inert there by running the detectors against a real `Context` on every supported version, not against a stand-in.

  ⚠ **The two rounds still carry different `call_id`s and do not pair at tier 1.** That is the documented MRTR limitation, identical on both adapters and unchanged by this fix; what changes is that a consumer now sees one call that is honestly unpaired instead of two calls that never happened. Carrying the id across rounds remains tracked, not shipped.

  ⚠ **fastmcp frames the ask as a legitimate result rather than a pause** — at the protocol level each round is a complete request/response, and its own `InputRequiredToolResult` docstring says so. That is right about the wire and wrong about the vendor's call: SPEC §11.4's legs describe one logical tool call. Adopting the protocol framing here would have left the two adapters disagreeing about what a tool call is, which costs more than either framing gains.



- **`tool_call_end.result` carried `"<fastmcp.tools.tool.ToolResult object at 0x…>"` on fastmcp 2.14.7**, the declared floor of the `[fastmcp]` extra. `ToolResult` is a pydantic model on 3.x and 4.x and a PLAIN OBJECT on 2.14.7, so the serialiser's `model_dump` branch missed it and fell through to `str()`. A vendor pinned to the floor shipped every result body as an object repr: the tool's actual output nowhere on the wire, and an address that changes on every run in its place. The middleware now rebuilds the same `content` / `structured_content` / `meta` keys `model_dump` produces, keyed on the attributes rather than the version, so one shape reaches the collector from every supported fastmcp. `is_error` is emitted only where the class has it — 2.14.7 does not, and inventing the field would be a fact about our serialiser rather than about the call.

  **The conversion is DEEP, and that is the load-bearing half.** `scrub.py` walks `dict` / `list` / `str` and returns anything else untouched, so a model left intact anywhere in the result tree — an `mcp.types` block in `content`, a vendor object nested in the free-form `meta` — carries its text straight past the vendor's scrubber, while the envelope's own pydantic dump still puts that text on the wire. The first cut of this fix converted the blocks but shallow-copied `meta`, which shipped `alice@example.com` in the clear on 2.14.7 and redacted on 3.4.2; the repr it replaced had been redacting by accident. It now runs the whole body through `to_jsonable_python` — what fastmcp 2.14.7 itself uses for `structured_content` — with `by_alias=False`, which is what makes it match `model_dump(mode="json")` key for key. (`to_jsonable_python` defaults the other way, which renamed a content block's `meta` to `_meta` on the 2.x path only; caught by diffing real payloads across versions, and now pinned.) A value nothing can serialise degrades to its repr rather than raising, because this is a capture boundary and a tool call must not fail on our serialiser. Pinned by two tests: an email in a tool's return, and an email inside a model nested in `meta`, both asserted `[REDACTED]` on the floor and above it.

  **Why no test caught it for two releases.** Every result assertion in the standalone suite was `result is not None`, which a repr satisfies, and `fastmcp-matrix` ran those same assertions against the floor without ever asking whether the body was READABLE. The new tests are positive — the value the tool returned has to be findable in the payload — because a negative check ("no `object at 0x`") passes vacuously the moment the extractor looks in the wrong place.

  ⚠ **If you are pinned to fastmcp 2.x, your `tool_call_end.result` changes shape**: from a string to the same structured body 3.x and 4.x have always sent. Anything downstream that special-cased the string is reading a bug.

  ⚠ **`is_error` is present on 3.x/4.x bodies and absent on 2.14.7 ones**, because the floor's class has no such field and this fix does not invent one. The asymmetry is inherited from `model_dump`, not introduced here, but it is now reachable by more consumers: read it with `.get`, not by indexing. SPEC §11.4 specifies `result` as opaque — `{tool_name, result, duration_ms}` — so there is no wire-contract change and no §13 entry.



- **The official `mcp` SDK adapter reported `agent_runtime: "unknown"` unconditionally, on every event, since the adapter packages were split.** `detect_agent_runtime` lived inside `baton/integrations/standalone/`, the official adapter never called it, and the `"unknown"` default was passed straight through to all five emit sites. The input was there the whole time — both adapters already forwarded the same `_meta` into `runtime_meta`; only the derivation was missing. The heuristic is now shared at `baton.integrations.runtime_adapter` and both adapters call it. ~~**This closes PARITY, not coverage:** the heuristic knows `claudecode/*` and nothing else, and Claude Desktop sends no `_meta` at all, so Desktop still reports `unknown` on both adapters — that gap needs `clientInfo`, which is tracked separately.~~ **SUPERSEDED within this same release: `clientInfo` IS read now — see the entry above — so Desktop reports `claude-ai`.** No release ever shipped the parity-without-coverage state.

  **Detection reads the RAW `_meta`, before the vendor's scrubber runs.** The default scrubber is an identity no-op, so deriving from the scrubbed dict — which is what the emitters receive — passes every test in this repo and silently reports `unknown` for any vendor whose scrubber touches meta keys. The standalone adapter already detected pre-scrub; closing the parity gap by detecting post-scrub would have shut one asymmetry by opening another, visible only at a customer.

  **Why no test caught it:** each adapter's suite runs separately, the standalone suite asserted detection worked (it did), and the official suite asserted nothing about the field at all — so a rename, a release and a four-version CI matrix all went green over it. Now pinned by `tests/functional/test_agent_runtime_parity.py`, which drives BOTH adapters with one `_meta` and asserts the expected value rather than merely that the two agree (two adapters broken identically — the exact prior state — pass an agreement-only check). Mutation-verified in both directions: breaking either adapter's detection reddens it, on the detection assertion rather than a timeout.

- **The annotation tool on the official adapter disagreed with the tool calls around it.** It took no MCP `Context`, so it had no `_meta` to detect from and emitted the install-time default while the calls it described carried a real runtime — an annotation and the failure it explains reporting different callers. It now takes the Context as a kwarg named `ctx` (not `context`, which is already that tool's own payload field) and reads the runtime through the same extractor the wrap layer uses. The kwarg is annotated as a BARE `Context`: mcp's `Tool.from_function` runs `issubclass` over kwarg annotations, which crashes on a parameterized generic like `Context[Any, Any, Any]` but is fine on a plain class. Verified registering, injecting and staying out of the agent-facing schema on mcp 1.20.0, 1.25.0, 1.27.2 and 2.0.0 — `Context` moved module with the server class in 2.0, so it now resolves through `_compat` like `MCPServerClass` does. **Still a known gap, and now the only one:** this tool does not climb SPEC §3.4's session-id ladder or consult `VendorConfig.resolve_session_id`, so a vendor's explicit reactive annotations still won't stitch to the hook-resolved session id their tool calls get. Because of that the meta is read for the runtime but deliberately NOT emitted as `runtime_meta` on this event, unlike the tool-call path: `_meta` can carry `io.baton/session_id` and `traceparent`, and emitting those beside an envelope `session_id` that ignored them would file one event under two different sessions depending on which the consumer read. Today's gap only loses a join; that would manufacture a wrong one. Emitting it becomes correct once the tool climbs the ladder, which the threaded `ctx` now unblocks.

### Security

- ~~**The client-supplied runtime override is now capped and scrubbed before it reaches the wire.**~~ **SUPERSEDED within this same release — the override was removed outright; see the entry above.** Kept because it is the evidence for that removal: the exposure below is what an undiscoverable, unused escape hatch was costing. Nothing here ships.

  Original entry: `_meta["io.baton/agent_runtime"]` is arbitrary untrusted input copied onto `agent_runtime` for every event of the call, and it previously went out verbatim and unbounded — so a client could put an email or a user id there and have it ship raw on a server whose vendor scrubber was supposed to cover it, or send a multi-megabyte string that was then copied into every `HttpSink` payload. The value is passed through `VendorConfig(scrubber=...)` and truncated at 128 characters, the same posture `error_body` already had. **Only the override value** — never the detection input (a scrubber that touches meta keys must not be able to switch detection off, which is the whole reason detection reads the raw meta) and never a value the heuristic derived itself (scrubbing our own `"claude-code"` constant would be the opposite mistake). An override scrubbed to empty falls through to the heuristic rather than becoming an empty runtime. Newly reachable on the official adapter and on the key vendors will actually send, so the exposure is wider than before this release even though the code path is older.

### Known limits of `user_id`, all measured rather than assumed

- **HTTP only.** MCP auth is ASGI middleware on every supported version, so a stdio deployment has no token to read and `user_id` is always absent there. That is the transport, not a gap in this change.
- **`mcp < 1.27` cannot carry it.** `AccessToken` gained `claims` and `subject` somewhere in (1.25, 1.27] — on 1.20 and 1.25, two of the four legs the `mcp` matrix runs, the model has neither, and pydantic's default `extra="ignore"` means a verifier passing `claims=` there has them silently discarded. The read is a `getattr`, so those versions resolve to "no identity" rather than crashing, and a vendor whose verifier returns an `AccessToken` **subclass** declaring `claims` is read correctly even on 1.20 — pinned by a test that runs on every matrix leg. The `[mcp]` floor was deliberately not raised: 1.20 and 1.25 are green, and they lack only an optional field on a feature that needs HTTP plus OAuth to do anything at all.
- **`user_id` says WHO, never which call.** That is `call_id`, a different field on a different condition.
- `surface_snapshot` never carries it — it describes the server, and is captured outside any call.

---

## 0.7.2 — adapter folders named for the adapter, not the class that fooled people

### Changed

- **The two adapter packages are renamed: `baton.integrations.mcp` → `baton.integrations.official`, `baton.integrations.fastmcp` → `baton.integrations.standalone`.** Both folders were named after the PyPI distribution they adapt, and the official `mcp` SDK names its server class `FastMCP` on 1.x — so a vendor on the official SDK scanned the folder list, matched the class name, and imported the STANDALONE library's adapter. That mixup has cost two runtime guards, three wrong docstrings and one misread diagram, and every guard exists because someone had already made it. Neither folder is named after a class now, so the class name cannot select one. Considered and rejected: `anthropic/` + `community/`, because `anthropic` is a real PyPI package (the API client) and `baton.integrations.anthropic` reads as wrapping that; and seam-based names (`middleware/` + `toolwrap/`), because 0.7.0 established the seams are not disjoint — fastmcp 2.14 has both — so the names would encode a falsehood, and the bare low-level `Server` would have no home.

- **The install extras are NOT renamed and stay `[mcp]` and `[fastmcp]`.** An extra names a PyPI distribution; a folder names our adapter for it. Those were the same string until now, which is part of why the mixup was easy, and they deliberately differ from here on.

### Deprecated

- **The old import paths keep working, silently, for one release.** `baton.integrations.mcp` and `baton.integrations.fastmcp` re-export the renamed packages' public API AND register their submodules under the old dotted names, so `from baton.integrations.mcp._compat import MCPServerClass` resolves too — and resolves to the same module object, not a second copy loaded from the same file. The submodule half was missing in the first cut of this change and `/code-review` caught it: a plain module is not a package, so the import machinery refuses to look inside one, and the shims were green while `baton-spec/scripts/generate.py` — vendored into baton, baton-proxy and baton-extmcp — would have failed at import on its next run. Submodules are discovered from the renamed package rather than listed, so one added while the shims live is covered. All of it is identity-pinned in `tests/test_import_path_aliases.py`, which green-lit the gap the first time by testing only the four top-level names; the added tests were mutation-checked by disabling the aliasing. **No `DeprecationWarning`**: there are no customers, so the only reader would be us. The aliases are not politeness to strangers — they exist because `baton-console` depends on `baton-sdk` by FLOOR rather than by pin (`backend/pyproject.toml`), so without them this release would break the console at whatever moment its next dependency resolve happened, which includes a deploy pipeline that goes red silently. With them the release is inert there and the console switches on its own schedule. The alternative considered was capping the console below this release instead, which works only if that cap lands BEFORE the release; the aliases do not depend on getting a cross-repo ordering right. **Superseded after release — do NOT act on the next clause.** It read "they are deleted in the commit that switches the console's import lines"; the console has since switched, so that trigger is now SATISFIED and acting on it breaks old-path callers in baton, baton-spec, baton-internal, baton-proxy, baton-extmcp and baton-ts that the trigger never accounted for. The shim docstrings carry the real precondition. The rest of the clause stands: the console switch must also raise `WRAP_DEPENDENCY` in `onboarding/recipes.py` to this release — the recipe emits an import path into code a stranger pastes, and a floor that permits an older SDK would hand them a module that does not exist there.

---

## 0.7.1 — `baton.install_baton` works on fastmcp 2.x, which 0.7.0 refused

### Fixed

- **`baton.install_baton` raised `TypeError` for every standalone `fastmcp` 2.x server — the whole declared `>=2.14` floor.** 0.7.0's new entry point routes on the seam each adapter installs into, and treated "both seams present" as an ambiguity to refuse rather than guess. The premise was wrong: `fastmcp` 2.14.7 exposes `add_middleware` AND keeps a `_tool_manager`, so both probes fired and the router refused before touching anything. Its message then blamed a hypothetical upstream change — *"the two seams are supposed to be disjoint, so this means an upstream release moved one"* — for a fact that predates the module. Measured against the PUBLISHED 0.7.0 wheel in a one-resolve `fastmcp==2.14.7` venv, not reasoned about. The full table, all four shapes measured: official `mcp` 1.x `FastMCP` and 2.0.0 `MCPServer` have a tool registry and no `add_middleware`; `fastmcp` 2.14.7 has both; `fastmcp` 4.0.3 has `add_middleware` only. So `add_middleware` is the exclusive signal and now decides on its own, with the registry consulted only when it is absent. **Neither signal is still an error** — a bare low-level `Server` must be refused rather than half-installed. Only the top-level entry point was affected; `baton.integrations.fastmcp.install_baton` routed correctly throughout, which is the workaround for anyone on 0.7.0.

- **The CI leg that pins fastmcp 2.x did not run the routing test, and the leg that runs it resolves fastmcp 4.x.** That intersection is why the above shipped green: `fastmcp-matrix` ran `tests/integrations/fastmcp/ tests/functional/`, and `test_entry_point_routing.py` is the only file exercising `baton.install_baton`, while `core` runs it against a fastmcp with no `_tool_manager` to trip over. Two green legs, one broken entry point, and no single leg could see it — the same shape as the `fastmcp-slim` hybrid that this job's own version guard was added for one day earlier. The matrix step now includes the routing test; verified by running the widened scope against a real 2.14.7 install (114 passed).

- **`VendorConfig.tenant_id` no longer takes a positional slot from `consent_token` and `sink`.** 0.7.0 inserted it as the third field of a plain (not `kw_only`) dataclass, so `VendorConfig("acme", "Acme", "ct", my_sink)` — valid on 0.6.1 — silently bound `tenant_id="ct"` and `consent_token=my_sink`, and validation passed because it only tests truthiness and a `Sink` is truthy. A `Sink` object then rode into the envelope's `consent_token`. The field is appended instead, restoring the field order 0.6.1 shipped and making the changelog's "purely additive" claim true. Every in-repo call site uses keywords, which is precisely why no test caught it; there is now one that constructs positionally.

- **A test fixture leaked a live HTTP server per parametrised case.** `tests/integrations/fastmcp/test_concurrent_sessions.py` started `mcp.run` on a daemon thread and never stopped it — `run` builds its own loop inside uvicorn and returns no handle — so each case left a bound port, an event loop, and its sink alive for the rest of the session. Driven through `run_async` on a loop the fixture owns, with a bounded join and outstanding tasks cancelled before close.

---

## 0.7.0 — fastmcp 4 works; one entry point; `tenant_id` is the account

### Fixed

- **The standalone `fastmcp` adapter works on fastmcp 4.x, and the `<4` cap is lifted to `<5`.** 0.6.1 capped `fastmcp` below 4 because six adapter behaviours failed there and the port was not done. It is done. All three root causes were verified first-hand against fastmcp 4.0.2 (with mcp 2.1.1 behind it), and the suite is green across fastmcp 2.14 / 3.4 / 4.0:

  - **`session_id` was minted fresh on every request, silently.** The adapter resolved it solely via fastmcp's `Context.session_id` — SPEC §3.4 rung 4 — which caches its generated id on the `ServerSession`, or on 4.x that session's `_connection`. Under MCP SDK v2 *both* of those objects are rebuilt per request, so the cache never survives and every call gets a new `uuid4`. **Reproduced on all three transports** (in-process, stdio, streamable HTTP): three calls on one client connection, three different ids. Nothing errors — events ship and 201 — but per-session sequence numbers restart at 1 on every call, the once-per-session synthesized proactive fires on every call, and an `*_annotate` lands under a different `session_id` than the tool call it describes, so the stated intent can never be joined to the failure it was about. That last one is the whole reason the sensor exists. **The fix is not a version branch:** the adapter now climbs SPEC §3.4's ladder like the official-SDK adapter does — rung 0 (`VendorConfig.resolve_session_id`), rungs 1-2 (`_meta.traceparent`, `_meta["io.baton/session_id"]`), then rung 4 read from its actual carrier, the `mcp-session-id` header, then the process-wide fallback. This adapter never had rungs 1-2 at all; design note D3 recorded that gap and deferred it. **Behaviour-preserving on fastmcp 2.x/3.x for streamable HTTP and stdio**: on old-spec streamable HTTP `Context.session_id` *returns* that header, and on stdio it returns a per-process `uuid4` — which is what the fallback already is, since one stdio process is one client. **Stateless streamable HTTP (`stateless_http=True` / `FASTMCP_STATELESS_HTTP`) is the carve-out, and it is unchanged rather than fixed**: mcp builds a fresh transport and session per request there, so no `mcp-session-id` is issued and rung 4b's `Context.session_id` mints a new id per call. 0.6.1 resolved through that same property, so a stateless deployment has always emitted per-request ids — this release neither introduces nor repairs it. A stateless server has no session by protocol design; SPEC §3.4's answer is rung 5 (per-event UUID with `correlation_mode=per-event`), unbuilt in both adapters and tracked as D2. Measured on fastmcp 3.4.2 / mcp 1.27.2 — one client, three sequential calls, three ids — and **the start/end pair still shares one id**, since both legs of a call ride one request. What a split costs is `sequence_number` continuity, the once-per-session proactive, and the cross-request `*_annotate` → call join; the call pairing itself survives. **SSE was the omitted third transport and the claim was false there**; see the rung 4b entry below, which restores it. Both capture paths — the middleware and the annotation tool — now resolve through the same function, because two ladders would let each path's tests pass while the product stayed broken.

  - **A vendor's own `user_goal` was stripped before their handler saw it.** Per-param `"injected"`/`"native"` dispositions were recorded only as a side effect of `tools/list`, and fastmcp 4.x's client resolves a `tools/call` without listing first — so the registry was cold for every tool, and the pre-existing warn-and-strip fallback ate the vendor's own argument. Dispositions are now resolved from the server's own tool registry at call time when the listing hasn't warmed them, which is also strictly better evidence: the vendor-true schema as it is now, not as it was when something last listed.

  - **`surface_snapshot.tools[]` emitted `input_schema` instead of `inputSchema` on mcp 2.x.** mcp 2.0 renamed the model fields and kept the wire names as aliases; the adapter's `to_mcp_tool().model_dump(...)` didn't pass `by_alias=True`, so the key a consumer received depended on which `mcp` resolved behind `fastmcp`. **This one is not fastmcp-4-specific** — mcp 2.0.0 has been in the `mcp-matrix` since it shipped — and it stayed invisible because the fastmcp adapter had no mcp axis at all: the matrix only exercises the official-SDK adapter, which hand-builds `inputSchema` and was never affected. Wire-format fix; see `SPEC §13`. `by_alias` also emits `_meta` rather than `meta` for a tool carrying tool-level meta, which shifts that tool's contribution to `surface_hash` — affected servers get one fresh `vendor_surfaces` row.

- **SSE clients no longer collapse onto one `session_id` (rung 4b).** Reading rung 4 from the `mcp-session-id` header alone regressed SSE: that transport never sends the header — `mcp.server.sse` carries its id as a `session_id` QUERY PARAM, and the literal string `mcp-session-id` does not appear in the module — so every rung missed and every SSE client landed on the install-time process-wide fallback. Where the pre-port code gave a real per-client id, all clients of one server became one. **The failure direction flips, which is why this blocked the release rather than joining the backlog:** the bug fixed above SPLIT one client into many and cost joins; this MERGED many clients into one and manufactured them — one user's `*_annotate` joining another user's tool call. Measured with two concurrent clients on one server before the fix: a single shared `session_id`, and 2 of 8 call pairs attributed to the wrong caller by the documented FIFO pairing. `Context.session_id` therefore returns as **rung 4b**, below the header and above the fallback, gated to the band where its cache actually survives — keyed on the **mcp** major, because mcp owns the `ServerSession` the id is cached on and rebuilds it in 2.x. Where the rung fires it changes nothing that already worked: on **stateful** streamable HTTP the header rung has already answered, and on stdio it returns what the fallback would. Stateless streamable HTTP is the third case the gate admits, and it is discussed in the carve-out above — unchanged since 0.6.1, and the survivable direction of the two, since a split costs joins where the fallback would fabricate them. An undeterminable mcp version disables the rung, because losing a join is recoverable and inventing one between two users is not. New regression test `tests/integrations/fastmcp/test_concurrent_sessions.py` drives two genuinely concurrent clients — they meet at a barrier, so a run that fails to overlap times out instead of passing — and carries strict `xfail`s for the fastmcp-4 cases that remain merged.

- **Three fastmcp-2.x test failures that predate this release.** `tests/integrations/fastmcp/test_install.py` called `FastMCP.list_tools()`, which exists on 3.x/4.x but is `get_tools()` on 2.x — so the declared floor of the `[fastmcp]` extra could not run its own suite. Test-only; the SDK was always fine there.

### Added

- **`baton.install_baton(server, config)` — one entry point for both adapters, detecting on structure.** Both libraries name their server class `FastMCP`, both take the same constructor argument, and both adapters' `install_baton` have an identical signature and share one `VendorConfig` — so the only thing separating a correct call from a wrong one was the import line. That ambiguity has already cost two runtime guards, three wrong docstrings and one misread diagram, and each guard exists because the mistake had already been made. `baton.install_baton` and `baton.VendorConfig` are now exported at the top level; **the per-adapter entry points are unchanged and remain supported** — this is purely additive. Detection is on the seam each adapter installs into, never the module path: a callable `add_middleware` (standalone `fastmcp`'s public middleware chain) or a resolvable tool registry (the official SDK's, via the same `_registry` helper the adapter itself uses, so detection cannot drift from installation). **Both seams, or neither, raises `TypeError` before mutating anything** rather than guessing — a mis-route half-installs a capture that looks healthy and emits nothing, and if an upstream release ever gives the official server a middleware chain, this fails loudly and names the two explicit entry points instead of silently picking whichever branch was tested first. A bare low-level `mcp.server.lowlevel.Server` lands in the "neither" branch with its own diagnosis, unchanged in substance from 0.6.1's guards. Adapter imports stay inside the call, so `import baton` still requires neither optional extra.

- **`tenant_id` is configurable and no longer forced to equal `vendor_id`.** `VendorConfig.tenant_id` (both adapters) and `Client`/`AsyncClient(tenant_id=...)`, resolved explicit → `BATON_TENANT_ID` → `vendor_id`. The envelope has carried both fields since 0.2.8 and every producer filled both from `vendor_id`, so the two were indistinguishable on the wire. **`tenant_id` is the ACCOUNT the collector authenticates; `vendor_id` names the SERVER whose surface is captured**, and one account wraps many servers — the proxy lane has separated them since it shipped, so this aligns the SDK with an existing design rather than inventing one. Two symptoms end, both driven by hand against a real console on 2026-09-07: the **leak**, where a server names itself with its workspace's opaque `ten_…` id, and the **collapse**, where two servers wrapped into one workspace produce two `vendor_surfaces` rows under one `vendor_id` and render as ONE server whose label flips to whichever deployed last — with the surface menu explaining the second server to the customer as a later *version* of the first. **No wire shape change**: same fields, same types; what changes is the VALUE in `tenant_id` for anyone who sets the new knob. Resolution happens once per install and is shared by both capture paths, because an annotation filed under a different tenant than its tool call is unjoinable. **The `vendor_id` fallback is a migration shim, not a supported configuration** — it reproduces exactly the collapse described above, is pinned by a test so its removal is deliberate, and is the branch to delete once the console recipe emits `BATON_TENANT_ID`. Consumers see no new field and need no change; a producer that sets nothing behaves as it did.

### Changed

- **The `[fastmcp]` extra's floor is `>=2.14`, up from `>=2.10`.** The old floor was fiction: `fastmcp` 2.10 and 2.11 cannot `import fastmcp` at all under current pydantic (upstream — "cannot specify both default and default_factory"), and 2.12/2.13 fail this suite for unrelated pre-existing reasons. 2.14 is the newest 2.x release and the only working part of that line, and it is what the `fastmcp-matrix` 2.x leg has pinned since the matrix landed. **Nothing that worked stops working** — the declaration now matches what CI actually proves, instead of promising four releases that cannot start. Upper bound `<5` is unchanged. The adapter's own "wrong object" `TypeError` was telling readers to `pin fastmcp>=2.10,<4` — stale on both ends, since the `<4` cap was lifted to `<5` earlier in this release; it now names the real range.

- **Session-id resolution moved out of `baton._state`.** `resolve_session_id` (a thin read of fastmcp's `Context.session_id`) is gone; SPEC §3.4's rungs now live with the adapters — `baton.integrations._session` for the two rungs both adapters share, `baton.integrations.fastmcp._session` and `baton.integrations.mcp._tool_wrap` for the transport-specific ones. Internal modules, no public export changed.

---

## 0.6.1 — refuse before mutating; cap fastmcp below 4

### Fixed

- **`install_baton` now refuses a server it can't install into, up front, instead of half-installing into it.** The check runs first — before any validation or mutation — and probes the tool registry, the seam install genuinely cannot proceed without. Previously the refusal came too late to be one: the low-level-server lookup that would have caught it is deliberately best-effort, so its message was swallowed into a log line; `set_server_instructions` then *succeeded*, because on a bare `mcp.server.Server` `instructions` is a plain settable attribute rather than the read-only property it is on FastMCP/MCPServer; and install died several steps later in the wrap layer on a raw `'Server' object has no attribute '_tool_manager'` — leaving the server advertising an annotation tool that was never registered. Two shapes hit this and each gets its own diagnosis, because a shared one is wrong for at least one of them: the **standalone `fastmcp` library's FastMCP** (detected by module path, no import) is told to use `baton.integrations.fastmcp.install_baton` — the likeliest mixup, since both libraries name the class `FastMCP` and both adapters' `install_baton` take the same arguments; anything else is told it looks like a bare low-level `Server` (the API the reference servers — git, time, fetch — are written against), not supported yet, with the version pin as the fallback branch. Relatedly, `get_lowlevel_server`'s message now leads with the **version** cause and keeps the shape as its second branch — the reverse of the guard's ordering, and correct for it: with the guard running first, anything still reaching that error has a tool registry, so it really is a FastMCP/MCPServer on an unrecognised layout. **Behavior change** for anyone passing either shape: previously a late `AttributeError` on a mutated server, now an immediate `TypeError` on an untouched one. Callers passing the official FastMCP/MCPServer are unaffected. Low-level-`Server` support remains separate work — the capture seam is the tool registry, which a low-level server has none of, so it needs the `list_tools`/`call_tool` handlers wrapped instead. **Both adapters guard now**, symmetrically: the reverse mixup (official `FastMCP` → `baton.integrations.fastmcp.install_baton`) used to half-install for the same reason in mirror image — on mcp 1.x the official server has `_mcp_server`, so the surface capture succeeded and the read-only-property fallback wrote the instructions onto it, and install died at `add_middleware`. (On mcp 2.x that backing is renamed `_lowlevel_server`, which this adapter doesn't route through a compat shim, so the instructions write raised and nothing was mutated — an earlier and less damaging failure, replaced by the same clean refusal.) That adapter now refuses first too, on its own seam (`add_middleware`), and names `baton.integrations.mcp.install_baton` as the one to use.

- **`fastmcp` is capped below 4.0 — the published `baton-sdk[fastmcp]` currently installs a broken adapter.** The extra declared `fastmcp>=2.10` with no upper bound, so a fresh `pip install baton-sdk[fastmcp]` resolves fastmcp 4.0.1 today, and on 4.x six adapter behaviours fail: sequence numbers repeat within a session, the once-per-session synthesized proactive fires twice, a vendor's own `user_goal` is no longer forwarded to their handler, and a `tools/list` response comes back with no `inputSchema`. Unlike the `mcp<3` cap, which guards an untested future major, this one is tested and known broken. **Anyone who installed with the `fastmcp` extra since fastmcp 4.0 shipped is affected and should pin `fastmcp<4` until this release lands.** Porting the adapter to 4.x is not done and is tracked separately. 4.x also lifted fastmcp's own `mcp<2` pin, which is how mcp 2.x reached the typecheck job and turned this into a CI failure that masked the test failures underneath it.

- **The injected `user_goal` described itself as `OPTIONAL.` while the schema advertised it as required.** `VendorConfig.intent_param_mode="required"` appends `user_goal` to a tool's advertised `required` list, but the description shipping inside that same schema still opened `OPTIONAL.` — the model reads both, and whichever it believed, the other was noise. The leading label now tracks the mode; the sentence after it is byte-identical across modes, because that text is measured and the mode is not a licence to reword it. `expected_result` and `overall_task` are never added to `required` in any mode, so their `OPTIONAL.` was true and is unchanged. Both adapters were affected and both are fixed. Text-only: same fields, same events, no consumer change — the mode was already an advertisement that nothing validates.

### Added

- **`VendorConfig.proactive_mode` — gates the pre-call annotation request. Defaults to `"off"`, which is a behavior change for every existing install.** The injected params superseded the proactive annotation: `user_goal`/`expected_result`/`overall_task` ride every `tool_call_start` as `call_intent`/`call_expected`/`call_workflow`, so a pre-call annotation carries no field the call event doesn't — while costing a full extra inference turn per tool call (measured 2×: 4 annotation calls serving 4 tool calls in one session) and capturing worse (R=0.135 coverage vs the params' 1.000, and conversation-scoped umbrella task labels where the param gives per-task ones). `"on"` restores the previous behavior verbatim. **Reactive annotation is untouched in both modes** — the tool stays registered, the AFTER/IF friction clauses of the instructions are byte-identical (pinned by test), and the SDK's own synthesized proactive still fires from the injected params with no agent turn, so `intent`/`expected_outcome`/`workflow` stay populated on the wire. Only the agent-initiated pre-call annotation goes away. Setting `intent_param_mode="off"` *and* `proactive_mode="off"` now raises at construction rather than installing a capture no-op: the two are alternative intent channels, and running both also produces two competing `workflow` labels a consumer has to arbitrate. **Enforced, not merely requested:** alongside the instruction and description changes, the annotation handler itself rejects a call that arrives with no `signal_type` while the mode is off, returning an explanatory `ok: false` and emitting no event. Text alone is only a request, and one stray proactive is enough to do damage — its umbrella `workflow` label outranks the per-call `call_workflow` in the reference consumer, merging distinct tasks. Enforcement via the handler rather than by escalating `signal_type` to required in the schema is deliberate: a required enum would let an agent satisfy it with a fabricated `failure`, corrupting the reactive signal in order to suppress a redundant one. Verified end-to-end against the toybox fixture — zero agent-initiated proactives across a 3-turn session, the synthesized proactive still firing and agreeing with `call_workflow`, and the `feature_gap` reactive still landing on a dead end.

### Changed

- **The `workflow` annotation field now asks for the user's *current task*, not "the broader task"; the `overall_task` param keeps its shipped wording.** The annotation field gains a repeat-verbatim-until-they-switch stability contract for the first time (it previously had none). Text-only: same fields, same events, no consumer change. The two surfaces are deliberately worded differently now, and the reason is measurement, not oversight — see below.

- **The same rewording was applied to the `overall_task` param and then reverted — measured, and it lost a real trade.** The candidate ("the specific task the user is working on right now — not the overall theme of the conversation") was scored against the shipped text over 40 paired live-agent sessions on 2026-08-11, scripted multi-turn conversations with known ground truth, each run served from one build (`baton-internal/spikes/overall_task_a5/`, §A5b and §A5c). The two wordings have **complementary** failure modes, and the shipped text is kept because its failure is the survivable one:

  | | misses a real task boundary | splits one task apart |
  |---|---|---|
  | shipped | yes, when the user switches topic without announcing it (boundary 0.700) | never (0.000 over-split, both corpora) |
  | candidate | never (1.000, both corpora) | yes, and inconsistently (0.200 then 0.400 on identical scripts) |

  The candidate's gain (+0.300 boundary) is smaller than its cost (0.400 over-split), and shattering a task is the failure that destroys downstream trust — so the param text is unchanged and this release carries no `overall_task` semantics change. **Do not reword without scoring against both corpora.** A v3 has a concrete target: the candidate's boundary behaviour with the shipped text's within-task stability. The two failures are independent, so this is not a granularity dial — it needs the repeat-verbatim contract hardened against *step-level* rewording.

- **Known weakness, stated for consumers.** The shipped wording under-splits when the user changes subject without saying so — agents carry the first task's label forward (one session labelled a rice lookup, a chickpea restock and a waste check all "cook dal tonight"). Boundary detection is 1.000 when the user announces the switch and 0.700 when they don't, so **`call_workflow` should not be the sole merge signal on conversational traffic**; correlators keying on it want a time or semantic band alongside. Unchanged and reconfirmed: the injected param still groups more reliably than the annotation field, which is why SPEC §11.5.2 and §13 tell consumers to treat annotation-sourced `workflow` as the weaker evidence.

---

## 0.6.0 — overall_task grouping key + vendor-neutral goal params

### Added

- **`overall_task` — a third injected param: a stable task-label grouping key, riding `tool_call_start.payload.call_workflow`.** Unlike `user_goal`/`expected_result` — call-scoped diagnostics that legitimately reword on every call — `overall_task`'s param description carries an explicit string-stability contract: the agent is asked to repeat the exact same string across every call serving one task, which makes it usable as a grouping key by a console (it feeds the existing workflow-continuity input, so task grouping no longer depends on the annotation path). Diagnostics and grouping keys deliberately do not share a field. The session's synthesised proactive annotation carries the label as `AnnotationPayload.workflow`; `seam_augmentations.intent_param.names` gains `overall_task`. The agent-facing name avoids `workflow` because a vendor tool plausibly declares a param of that name, and per-param disposition would then mark it native and never strip it — the vendor's own argument would be swallowed into capture. Same injection surface on both adapters (mcp adapter + fastmcp middleware). Additive wire change — `call_workflow` + `call_expected` on `tool_call_start`; baton-spec schema regenerated; SPEC §11.4/§11.4.2/§13.
- **Per-call `expected_result` capture: `tool_call_start.payload.call_expected`.** Previously the injected `expected_result` survived only as the session's first synthesised proactive's `expected_outcome` and was dropped on every later call; it now also rides every `tool_call_start` as `call_expected`, matching how `user_goal` rides `call_intent`.
- **`surface_snapshot` event — the SDK now captures and emits its wrapped server's tool surface, matching baton-proxy/baton-extmcp.** Previously the SDK had zero surface-capture support: no event type, no emission, even though it already had the `tools` result in hand on both adapters. Mirrors baton-proxy's `_capture_surface`: snapshots `server_info`/`capabilities`/`instructions` (captured once at `install_baton(...)` time, before Baton's own instructions suffix is applied) plus the full `tools` list with schemas (captured before Baton's `user_goal`/`expected_result` injection), hashes it (canonical JSON), and emits at most once per observed `surface_hash` per process — repeat observations of an unchanged surface are deduped. The hash deliberately excludes anything Baton itself adds (the annotation tool, the injected goal params) so it stays stable across e.g. an `intent_param_mode` change — that's the identity change specs and recipes are authored against. New shared helper module `baton.integrations._surface` (`surface_hash`, `build_server_meta`, `build_seam_augmentations`) backs both adapters. Capture mechanism differs by adapter: `baton.integrations.fastmcp` has a real `on_list_tools` middleware hook, so it captures every `tools/list`; `baton.integrations.mcp` (official SDK) has no such hook, so it builds the snapshot from data already captured during tool registration and lazily emits on the first tool call (a server that's listed but never called won't get a snapshot — a narrower version of the same limitation proxy already has). Additive wire change — see `docs/SPEC.md §11.4.2` / `§13`.
- **`VendorConfig.resolve_session_id` — a vendor-supplied session-id resolver hook, checked before each adapter's own session resolution (rung 0).** A vendor who already has their own session/auth concept can now hand Baton a real correlation key directly — the only mechanism that works on new-spec MCP HTTP (SEP-2567, which drops the `mcp-session-id` header from the wire on negotiated connections) and true-stateless HTTP, where nothing MCP-native is observable by protocol design. The hook receives a `SessionResolutionContext` (`headers`, `meta`, `tool_name`, `arguments`) — the same normalized shape on both the mcp-adapter and fastmcp-adapter paths, exported from both `baton.integrations.mcp` and `baton.integrations.fastmcp`. Sync or async; a non-empty string return wins outright, `None`/empty or a raised exception (logged, never propagated) falls through to each adapter's existing resolution unchanged. Returned values are passed through raw, not hashed — hashing/derivation is the vendor's responsibility if the raw value is sensitive. Wired into: the mcp-adapter's tool-call wrap layer, the fastmcp-adapter's middleware, and the fastmcp-adapter's annotation tool. **Known gap:** the mcp-adapter's annotation tool doesn't check the hook (or any session context at all — it's always the process-wide fallback id, a pre-existing limitation predating this change; see the comment in `mcp/annotation.py`), so on that adapter a vendor's explicit reactive annotations won't stitch to the hook-resolved session id their tool calls get. Synthesised proactives are unaffected. See `docs/design-notes/session_resolver_hook.md` for the full design (including why the schema-injected mint-back alternative was rejected).

### Fixed

- **The official-mcp-SDK adapter no longer misreports a paused multi-round-trip (MRTR) tool call as finished.** mcp>=2.0 lets a tool handler pause mid-flight and return `InputRequiredResult` to ask the client for more input before the call actually completes; the client then retries the same logical call, carrying its answers via `Context.input_responses`/`request_state`. Previously every round — paused or not — fired a `tool_call_start`/`tool_call_end` pair, so a 3-round exchange misreported as three separate completed calls. Now a paused round emits no `tool_call_end` (`_is_mrtr_pause`, detected by duck-typing the wire discriminator `result_type == "input_required"`), and a round continuing a prior pause emits no new `tool_call_start` (`_is_mrtr_continuation`) — whichever round eventually returns a real result or errors gets the one true end/error event. The injected `user_goal`/`expected_result` strip still runs unconditionally on every round regardless, so a continuation that resends the original arguments can't leak them to the vendor handler. Detection is duck-typed, not an `mcp_types` import, so it's inert (always `False`) on mcp<2.0 and the standalone `fastmcp` adapter is unaffected (that library pins `mcp<2.0` and has no `InputRequiredResult` concept — its similarly-named `"input_required"` task status is an unrelated feature of its own background-tasks/elicitation extension).
- **The official-mcp-SDK adapter now resolves a real per-call `session_id` instead of one process-wide UUID shared by every caller.** On a hosted deployment (one server process, many end users — the documented shape for vendors serving remote MCP clients), every event previously carried the same install-time fallback id, so the Console had no way to tell different users' calls apart. `_tool_wrap.py` now implements SPEC §3.4's layered fallback, in priority order: (1) `_meta.traceparent` (W3C trace context, SEP-414), (2) `_meta["io.baton/session_id"]` (vendor-supplied app-level handle), (4) the `mcp-session-id` HTTP header on stateful streamable HTTP (rung 3, a future runtime-specific `_meta` key, isn't defined for any runtime yet). Rungs 1-2 read data already extracted for `runtime_meta`, so they're free, and unlike the header they don't depend on which MCP protocol version a client negotiated — per SPEC §5.2 no runtime Baton has validated (Claude Code, Claude Desktop, Cursor) populates either key yet, but both resolve automatically the moment one does, no further SDK change needed. Rung 4 covers the documented hosted-deployment default (`stateless_http` is `False` by default on both mcp 1.x and 2.0) but is a genuine no-op on MCP protocol 2026-07-28+ (SEP-2567), which removes the session header from the wire entirely when a client negotiates that version — confirmed against the mcp 2.0.0 SDK source, not inferred. stdio is unaffected (one process really is one user there, so the fallback was always correct); true stateless HTTP (`stateless_http=True`, opt-in, no current vendor on it) still has no session-bearing signal to read by protocol design and needs a vendor-configurable resolver hook, tracked separately on the sdk-hardening thread. `SessionCounter` sequencing and the proactive-annotation dedup (`ProactiveTracker`) now key on the resolved id too, so two users' sequence numbers no longer share one counter.

### Changed

- **Intent-param injection renamed to vendor-neutral names, and now also captures an expected result.** The injected params on both adapters are now `user_goal` + `expected_result` (was the single `baton_intent`). Names are vendor-neutral because anything an instrumented customer's agent can see must speak the vendor's voice, not Baton's (white-label rule) — matches baton-extmcp's spike-proven naming, which diverged from baton-proxy's `baton_intent` for the same reason. `user_goal` still rides `tool_call_start.payload.call_intent`; `expected_result` is new and rides only the session's first synthesised proactive annotation, as `AnnotationPayload.expected_outcome` (a field that already existed in the wire schema, previously reachable only via a real annotation-tool call). `required` mode escalates only `user_goal` to the tool's `required` list — `expected_result` stays optional regardless, since forcing it on every tool is a bigger surface mutation than the signal warrants. Disposition tracking (`injected`/`native`, skip-if-the-tool-already-declares-the-name) is now per param, not per tool, so a vendor tool can own one name natively while the other is still injected. **Breaking, no dual-support**: `baton_intent` is no longer recognized by either adapter; a tool that declared it as its own param is unaffected (it was never Baton's to strip), but any caller relying on the old injected name to carry intent will stop being captured. baton-proxy and baton-extmcp are unaffected — proxy still injects `baton_intent`, a collision-safety call from when it sat in front of upstream tools it doesn't own (a constraint that doesn't apply to an SDK-wrapped vendor server); porting proxy is a separate follow-up, not done here.

---

## 0.5.0 — mcp 2.0 support

### Added

- **The official `mcp` adapter now supports mcp 2.0.** mcp 2.0 renamed the
  server class `mcp.server.fastmcp.FastMCP` → `mcp.server.mcpserver.MCPServer`
  and moved the instructions backing `_mcp_server` → `_lowlevel_server`. A new
  `baton.integrations.mcp._compat` resolves the class across both, and
  `install_baton` routes instruction-setting through it — so
  `from mcp.server.mcpserver import MCPServer` servers wrap identically to 1.x.
  The tool-registry internals the adapter depends on (`_tool_manager._tools`,
  `Tool.run`/`parameters`/`fn`/`is_async`, `add_tool`, `list_tools`) are
  preserved byte-for-byte across the rename, so injection + wrapping are
  unchanged. The `tool_call_end.result` unwrap also handles 2.0's
  `CallToolResult` return object (1.x returned a `(content, structured)` tuple).
  CI's `mcp-matrix` now tests `2.0.0` alongside 1.20/1.25/1.27. The standalone
  `fastmcp` adapter is unaffected (that library still pins `mcp<2`).

### Packaging

- **`[mcp]` extra pinned `mcp>=1.20,<3`** (was unbounded `>=1.20`). 2.x is now
  supported and CI-tested; the `<3` cap guards against an untested future major.
  This also fixes clean `pip install baton-sdk[mcp]` resolving to mcp 2.0.0
  against the pre-2.0 adapter.

---

## 0.4.0 — intent-param injection on both MCP adapters + near-zero-dep

Kept in lockstep with baton-proxy 0.3.0's intent-injection design (D1–D6).

### Added

- **Per-tool intent-param injection (both adapters).** Both adapters now
  inject a `baton_intent` string parameter into every wrapped tool's input
  schema at `tools/list` and strip it at `tools/call` before the vendor handler
  runs — so intent is captured even on runtimes that drop
  `InitializeResult.instructions` (notably Claude Desktop), where the annotation
  tool alone yields nothing. The session's first injected intent also
  synthesises one proactive annotation (deduped against a real annotation-tool
  proactive via a shared `ProactiveTracker`); every call's intent rides
  `tool_call_start.payload.call_intent` with `intent_source="injected_param"`.
  Mode via `VendorConfig.intent_param_mode`: `optional` (default at this
  release; `required` has been the default since 2026-09-15) | `required` |
  `off`. Tools that already declare `baton_intent` are left untouched (`native`
  disposition — never stripped). Ports baton-proxy 0.3.0's design (D1–D6) to the
  SDK. The FastMCP adapter (`BatonMiddleware`) injects per-request in
  `on_list_tools`; the official `mcp` adapter — which has no middleware hook —
  mutates each `Tool.parameters` schema once at install and strips in the wrapped
  `Tool.run`, reaching the same wire output. New module `baton._uuid`; new
  `baton._state.ProactiveTracker`.

### Wire format

- **`call_intent` + `intent_source` on `ToolCallStartPayload`** and
  **`intent_source` + `tool_name` on `AnnotationPayload`** — additive, nullable,
  omitted when unset (output byte-identical when the injected param is unused).
  Matches baton-proxy's emitter output; the Console already reads
  `payload.call_intent` / `intent_source`. Recorded in SPEC §13.

### Packaging

- **Dropped the `uuid6` runtime dependency.** UUIDv7 is now generated in-tree by
  `baton._uuid` (stdlib `uuid.uuid7` on 3.14+, a monotonic RFC-9562 fallback
  below), preserving same-millisecond monotonicity. One fewer dep inherited by a
  wrapped vendor.
- **`httpx` moved to an optional `[http]` extra.** Only `HttpSink` needs it;
  the stdlib `StdoutSink`/`FileSink` demo path installs nothing. Base runtime
  deps are now just `pydantic`. Both `pydantic` and `httpx` are already required
  by `mcp`/`fastmcp`, so wrapping a real MCP server adds **zero** marginal
  dependencies. `pip install baton-sdk[http]` for the Console path.

---

## 0.3.0 — end-user identity (user_id) on the wire

Wire-schema addition, kept in lockstep with baton-proxy 0.5.0.

- **`user_id` on the event envelope** (`_EventEnvelope`) — a hashed end-user
  actor (HMAC-SHA256, per-tenant, hashed at the capture edge; the raw principal
  is never transmitted). Additive and nullable, so pre-`user_id` consumers are
  unaffected. Lets the Console group by `(tenant_id, vendor_id, user_id)`.
  Recorded in SPEC §11.4 / §13.
- **`baton.identity`** module — `hash_user_id()` + `Principal` /
  `IdentityResolver`, mirroring `baton_proxy.identity` (kept as parallel copies
  until the shared package lands). Population from FastMCP context / per-trace
  kwargs is staged for a follow-up; this release lands the schema + util.
- **Scrubber** redacts the `user_name` field name (not `name`).

---

## 0.2.8 — vendor_id + scrubber-on + intent-required + trigger discipline

One tightening pass on the wire contract and the annotation surface, landing
ahead of the first real SDK consumer. Four load-bearing changes that hang
together: `vendor_id` makes every event self-attributing on the wire; the
scrubber default-on makes payloads safe to ship; `intent` becomes required
so proactives can't land empty; and the trigger discipline matches the
mechanical-trigger correction the proxy shipped in 0.1.3.

### Added

- **`vendor_id` field on `_EventEnvelope` (REQUIRED).** Every emitted event now carries the wrapped vendor's identifier in a dedicated envelope field, mirroring `baton-proxy`'s `BATON_VENDOR_ID` envelope stamping (proxy commit `ba7af35`). The Console's `IncomingEvent` ingest schema requires it — events from 0.2.7 and earlier are rejected with 422 on the upgraded Console. In SDK-mode (a vendor wrapping their own MCP server) `vendor_id == tenant_id`; the additive field exists so customer-mode proxy emitters can carry both — `tenant_id` identifying the customer paying for the dashboard, `vendor_id` identifying which wrapped vendor's events these are. Wired at every event construction site in `client.Client` / `client.AsyncClient`, `integrations.fastmcp.{middleware,annotation}`, and `integrations.mcp.{_tool_wrap,annotation}`. `BatonMiddleware.__init__` and `install_wraps` gain a required `vendor_id: str` keyword; both adapter `install.py` modules already had `VendorConfig.vendor_id` in scope and pass it through.
- **PII scrubber on by default.** `baton.scrub.Scrubber` ported from `baton-proxy` (same regex set: email / Bearer / `sk-*` / `AKIA*` / JWT / Luhn-validated CC / NA phone, plus field-name overrides on `email/phone/ssn/api_key/token/secret/password`; recursive walker with 10-level depth cap; per-instance redaction counter). `Client`, `AsyncClient`, `install_baton` (both adapters) now default to a fresh `Scrubber()` per construction site. `VendorConfig.scrubber=None` resolves to `Scrubber()`; pass `baton.scrub.identity_scrub` to opt out. Mirrors `baton-proxy/src/baton_proxy/scrub.py` so the two surfaces stay rule-equivalent until the shared package extraction lands (Persona B P2). 22 new tests in `tests/test_scrub.py` mirror the proxy's matrix.
- **Three mechanical IF triggers in the rendered server instructions** (`_llm_text.py`): in addition to "lacks a structured field", the prompt now surfaces "intent satisfied via workaround because no tool matched" and "user asked for something this server can't do". All three are observable states Claude can check at the end of a tool call — vigilance triggers ("notice X") lose to task completion. Ported from baton-proxy 0.1.3's 2026-06-12 live-Claude discipline correction.
- **`SIGNAL_TYPES` constant** in `_llm_text` so adapter schemas and rendered prose key off the same source of truth.

### Changed

- **`intent` is now required on the annotation tool schema** (both `mcp` and `fastmcp` adapters). Mirrors `baton-proxy/src/baton_proxy/proxy.py:93`'s explicit `required: ["intent"]`. Was previously optional (`intent: str | None = None`) which let agents emit payloadless annotations. The Console worker's proactive-bounded turn segmenter (per SPEC §11.5.1 step 2, since Claude Code's `runtime_meta.claudecode/sessionId` is per-session not per-turn) relies on proactives carrying intent — without this every SDK-instrumented vendor's session rendered as a single no-intent trailing turn on the dashboard.
- **`signal_type` and `suggested_improvement` marked reactive-only in the annotation tool description.** Agents were populating them on proactives just because the fields existed, inflating friction counts. Ported from baton-proxy 0.1.3.

### Wire format

Breaking for any consumer at the JSON envelope level — `vendor_id` is required. The Console rejected pre-0.2.8 envelopes from a 6afe0d4 deploy onward, so the migration is fail-loud rather than carrying a soft-shim. Per the 2026-06-14 cross-repo decision: zero live SDK consumers means a tight contract is cleaner than a multi-version optional-then-required ladder.

### Tool surface

The annotation tool's JSON Schema gains `required: ["intent"]` (was `[]`). MCP clients that previously called the tool without intent will get a `missing_argument` validation error. No live consumers known.

---

## 0.2.7 — fail-open at the capture boundary

### Fixed

- **`safe_write` makes sink failures non-fatal at the capture boundary (SPEC §11.2).** Previously every `await self._sink.write(...)` propagated up out of the middleware on a sink-side failure (closed sink, transport error, warnings-as-errors promoting a buffer-overflow `UserWarning`, `BrokenPipeError` from `StdoutSink`, etc.) — taking down the vendor's tool call so the bug looked like a vendor outage rather than Baton instrumentation. `baton.sinks.safe_write(sink, event, logger)` now wraps the seven `sink.write` call sites across both adapters (fastmcp middleware/annotation + mcp `_tool_wrap`/annotation). Catches `Exception`, not `BaseException` — `KeyboardInterrupt` / `SystemExit` still propagate for clean shutdown. Surfaced by reviewing the SDK under the same trust lens as baton-proxy (which structurally fails open).
- **`__version__` now derives from package metadata** (`importlib.metadata.version("baton-sdk")`) instead of a hand-bumped string. The hardcoded constant in `src/baton/__init__.py` had silently drifted — it was missed in both the 0.2.5 and 0.2.6 release commits, so events emitted by those releases carry a stale `sdk_version="0.2.4"` payload. After this release `pyproject.toml` is the single source of truth; the SDK version, the PyPI version, and the `sdk_version` field on every emitted event are guaranteed to agree. Any user upgrading from 0.2.5/0.2.6 will see the field jump to `"0.2.7"`.

### Changed

- **`BatonHandle` and `VendorConfig` extracted to shared modules.** Both adapter `install.py` files held identical definitions; moved to `baton.integrations._handle` (`BatonHandle` + `escalate()`) and `baton.integrations._config` (`VendorConfig` + validation). Public APIs (`from baton.integrations.{mcp,fastmcp} import VendorConfig, ...`) are preserved via re-export; no breaking changes.

### Wire format

No changes (event schema unchanged; the `sdk_version` field value corrects as noted above).

---

## 0.2.6 — fix escalate() session_id mismatch

### Fixed

- **`handle.escalate()` sent wrong `session_id` to Console.** The FastMCP
  adapter resolves the runtime MCP session UUID from `fastmcp_context` for
  every emitted event, but `handle.session_id` always held the SDK-generated
  fallback UUID. `escalate()` was therefore sending a session_id that the
  Console had no events for, resulting in 401 on every call from a live
  Claude session. Fix: `escalate()` now accepts an optional `session_id`
  keyword arg. FastMCP vendor tools should pass `ctx.session_id` from their
  tool handler's `Context`; the mcp adapter and dev mode can omit it and
  continue using the fallback.

---

## 0.2.5 — handle.escalate() + instructions shrink + session_id

### Added

- **`BatonHandle.escalate(annotation_seq=None)` (S3).** Calls `POST {console_url}/v0/escalate` synchronously and returns `{"ticket_id": ..., "ticket_url": ...}` in-turn, so vendor tools can surface the ticket URL to the user in the same response. Extracts Console URL and API key from `HttpSink` automatically. Falls back to `{"ticket_id": "queued", "ticket_url": None}` in dev mode (StdoutSink / FileSink) with a logged warning.
- **`BatonHandle.session_id` (#89).** The process-lifetime session ID is now a public attribute on the handle returned by `install_baton`. Vendor tools that need to correlate external artifacts with the Baton event stream can read it directly from the handle instead of extracting it through internal closures.
- **`HttpSink.url` and `HttpSink.api_key` properties.** Public read-only accessors for the Console URL and bearer token configured on the sink.

### Changed

- **Server-instructions template shrunk from ~2.3K chars to ~1.1K chars (#85).** Claude Code empirically truncates `InitializeResult.instructions` at ~2087 chars. Verbose field-by-field guidance and the consent-gated ticket flow scaffolding were dropped; the BEFORE/AFTER MUST/REQUIRED behavioral framing, full 8-value signal_type enum, and "annotation doesn't replace answering" guardrail remain. Headroom for vendor extensions is now ~960 chars.
- **Annotation tool description expanded** to absorb the field-level reference (intent / expected_outcome / workflow / signal_type / suggested_improvement / context keys). Tool descriptions are loaded at call time — the right place for the just-in-time field dictionary.
- **`build_server_instructions` raises `ValueError`** if the rendered output exceeds the 1500-char safety cap. Vendors with very long `vendor_display_name` values get a clear error at install time rather than silent truncation in production.
- **Canonical templates moved to `baton.integrations._llm_text`** (internal). Both adapter modules import from this shared module; per-adapter re-export shims removed.

### Wire format

No changes.

---

## 0.2.4 — Python compatibility fix (0.2.3 effectively uninstallable)

### Fixed

- **`requires-python` lowered from `>=3.14` to `>=3.11`.** The 3.14 pin was an authoring-host artifact, not a real dependency — the SDK is just `pydantic + httpx + the MCP wrapper`. 0.2.3 was effectively uninstallable in practice: 3.13 and earlier were excluded by metadata, and 3.14 itself hit native-build failures across the pyo3 ecosystem (`rpds-py`, `pydantic-core`, `jiter` — all depended on by transitive jsonschema/pydantic and didn't yet ship wheels or build against 3.14's C ABI even with `PYO3_USE_ABI3_FORWARD_COMPATIBILITY=1`). 0.2.4 ships clean install on 3.11–3.14.
- `except AttributeError, ValueError:` rewritten to the standard `except (AttributeError, ValueError):` form. The unparenthesized PEP-758 syntax was added in 3.14 — accidentally adopted; not load-bearing.
- `uuid.uuid7` (stdlib-only on 3.14+) replaced with a dependency on `uuid6>=2025.0` (pure-Python, MIT, RFC 9562). An inline polyfill was considered and rejected: it would have missed within-millisecond monotonicity (stdlib uuid7 provides this via clock-sequence; a naive bit-packed polyfill does not), and rolling UUID logic in an event-capture SDK trades a clear domain boundary for a tiny LOC win.

### CI

- **Python version matrix added to the `core` job** — was only running on 3.14, which is how 0.2.3 shipped broken. Now runs lint + typecheck + tests across 3.11 / 3.12 / 3.13 / 3.14 on every PR.

### Wire format

No changes. Drop-in replacement for 0.2.3.

---

## 0.2.3 — re-cut of 0.2.2 (CI format-check fix)

v0.2.2 was tagged but never published — GitHub Actions `core` job failed
at `ruff format --check src/ tests/` because local `make ci` wasn't
running format-check (only `ruff check`). v0.2.3 ships the formatter
fix + a Makefile correction so future `make ci` mirrors the workflow's
gate exactly.

No functional changes from what 0.2.2 should have been.

### Errata for the 0.2.2 mcp-adapter commit (see git log `9ff1bb5`)

The commit message stated that "Claude Code's tools/call requests do not include `_meta` on the wire, so the server receives None and our adapter correctly propagates that." **That observation was wrong.** It was caused by a vendor MCP server fork's venv holding a stale wheel of the SDK, not the local-source-with-new-code that the test was assumed to use. With the published 0.2.3 wheel correctly installed and the Console persisting `runtime_meta` to Postgres, Claude Code's `_meta` lands end-to-end on every `tool_call_*` event: `{"progressToken": <int>, "claudecode/toolUseId": "<toolu_...>"}`. Each tool call has a unique `toolUseId` — the per-call correlation primitive SPEC §11.5.1 calls for.

Annotation events still receive null `runtime_meta` in the mcp adapter — the annotation tool's handler doesn't take a `Context` kwarg (avoided earlier to dodge an mcp <1.20 `issubclass` bug; mcp >=1.20 is now required, so this is straightforward follow-up).

---

## 0.2.2 — runtime_meta on event envelope + mcp adapter refactor

### Added

- **Event envelope `runtime_meta: dict | None` field** per SPEC §11.4.1. Carries the raw MCP `_meta` dict from the request (PII-scrubbed via vendor's scrubber). The Console worker uses this to derive per-turn / per-cycle correlation that's more precise than `session_id` alone (which is only the SDK-process lifetime, not a conversation turn). Examples of meaningful keys captured: `claudecode/toolUseId`, `claudecode/sessionId`, `cursor/conversationId`, `progressToken`. Null when the host runtime didn't surface a meta or the adapter can't access it.
- `baton.integrations.fastmcp` (middleware + annotation): wires `runtime_meta` from `MiddlewareContext.fastmcp_context.request_context.meta` into every emitted event. Backwards-compatible: existing events that don't read the field are unaffected.

### Wire format

Additive — null default preserves backward compatibility with 0.2.x consumers that don't know about the field.

### Spec additions (informative for Console implementors)

- **SPEC §11.4.1** — `runtime_meta` field documentation + correlation hierarchy.
- **SPEC §11.5.1-3** — cycle-vs-session distinction, in-cycle annotation correlation (proactive must come from same cycle as reactive — the bug pattern that breaks ticketing Channels when they work off raw event windows), and the normative "Channels MUST consume Signals, not events" rule. Migration guidance for v0.2 Console implementations doing correlation in Channels.

---

## 0.2.1 — re-cut of 0.2.0 (yanked)

`0.2.0` was published from a stale commit due to a release-pipeline race: an
in-flight workflow run on the original `v0.2.0` tag was approved after we'd
re-tagged on the fix commit, so the original (pre-fix) wheel landed on PyPI.
`0.2.0` is yanked; `0.2.1` ships the intended 0.2.0 content (the rename,
the official-mcp-SDK adapter, the extras split, the mcp>=1.20 requirement)
with no functional changes from what 0.2.0 should have been.

Lesson and SOP follow-up: when a release tag needs to be re-cut on a fix
commit, cancel pending publish-approval workflow runs **first** — re-tagging
alone doesn't invalidate a paused run on the old tag.

---

## 0.2.0 — official `mcp` SDK adapter + rename (yanked)

### Breaking changes (pre-1.0; allowed per SPEC §13)

- **Renamed** `baton.integrations.mcp` → `baton.integrations.fastmcp`. The 0.1.x module adapted the standalone `fastmcp` library (jlowin/fastmcp); the name was misleading. It now lives at `baton.integrations.fastmcp` to match the PyPI package it targets.
- **The name `baton.integrations.mcp` is now reused** for a new adapter targeting the official Anthropic `mcp` package's `mcp.server.fastmcp.FastMCP` (see below). Vendors must update imports based on which FastMCP library they actually use.
- **Renamed pip extras**: `baton-sdk[mcp]` now installs `mcp>=1.10` (the official Anthropic library); `baton-sdk[fastmcp]` installs `fastmcp>=2.10` (the standalone library). Previously `[mcp]` installed the standalone fastmcp.

### Added

- `baton.integrations.mcp` — new adapter for the **official Anthropic `mcp` package's `FastMCP`** (`mcp.server.fastmcp.FastMCP`). The dominant production Python MCP library has no middleware system, so this adapter wraps each registered tool's handler in place. Tools added after `install_baton(...)` are also wrapped via a monkey-patched `add_tool`. Same vendor surface as the standalone-fastmcp adapter: `install_baton(mcp, VendorConfig(...))` returns a `BatonHandle`; sinks, events, scrubbing layer unchanged. Requires `mcp>=1.20` (earlier versions crash on stringified annotations from `from __future__ import annotations` due to an upstream `Tool.from_function` bug). Internal struct verified bit-stable across the supported range via CI matrix.
- `baton.integrations.mcp._registry` — single resolver for `_tool_manager._tools`. When upstream `mcp` PR #1951 lands (`FastMCP` → `MCPServer`, module path `mcp.server.fastmcp.*` → `mcp.server.mcpserver.*`), only this file needs updating.

### Fixed

- `baton.integrations.fastmcp.install_baton` falls back to `mcp._mcp_server.instructions = ...` when the public `instructions` setter raises `AttributeError`. Newer FastMCP versions (>=1.10) made `instructions` a read-only property; the fallback writes to the backing `MCPServer` instance directly so the server-instructions template still ships.
- `baton.__version__` now matches the released package version. The hardcoded value was stuck at `"0.1.0"` through the `0.1.1` release, mislabeling the `sdk_version` field on every emitted event (SPEC §11.4). Permanent fix (read from package metadata dynamically) is a follow-up.

---

## 0.1.1 — doc fixes

- Fix `pip install baton[...]` strings in `baton.integrations` and `baton.integrations.mcp` package docstrings to the correct `pip install baton-sdk[...]` form. No behavioral change; `baton` on PyPI is an unrelated project (the iRODS wrapper) and copy-pasting the old strings would install the wrong package.
- Release automation: GitHub Actions workflow (`.github/workflows/release.yml`) now publishes via PyPI Trusted Publishing (OIDC) on `v*` tag push. No API token in repo secrets.

---

## 0.1.0 — initial public release

First public release. Pre-1.0 — no API stability promise yet; expect breaking changes until v1.0, consistent with the surrounding-OSS convention.

Public surface:

### Core

- `baton.Client` — sync library API for Skill-instrumented agent code (see the "Library API" section in `README.md`).
- `baton.AsyncClient` — async equivalent.
- `baton.Trace`, `baton.AsyncTrace` — context managers returned by `client.trace(...)`; emit `tool_call_start` / `tool_call_end` / `tool_call_error` events around a wrapped call.
- `baton.SignalType` — `StrEnum` mirroring SPEC §3.1 signal types (`failure`, `retry_loop`, `dead_end`, `parameter_confusion`, `slow_performance`, `abandonment`, `feature_gap`, `other`).
- `baton.__version__` — embedded in every emitted event's `sdk_version` field.
- `consent_token` is required on every `Client` / `AsyncClient` construction and on every emitted event (per SPEC §2.3 + §11.4); missing consent raises `ValueError` at init.
- `trace.session_id` — public correlation handle.
- `trace.annotate(...)` — reactive friction-signal helper that binds the trace's `session_id` automatically.
- `trace.observed(error=...)` — exception-object shorthand for the failure path (derives `error_type` + `error_body` from the exception).

### Sinks (`baton.sinks`)

- `Sink` — async ABC. All sinks implement `write` / `flush` / `aclose`.
- `StdoutSink(stream=sys.stderr)` — zero-config JSONL to stderr.
- `FileSink(path)` — JSONL append to a file.
- `HttpSink(url, api_key=...)` — bounded buffer + retry + circuit breaker; POSTs to `{url}/v0/events` with bearer auth.
- `MultiSink([...])` — fan out to multiple sinks; failures aggregated via `ExceptionGroup`.

### Integrations

- `baton.integrations.mcp.install_baton(mcp, VendorConfig(...))` — FastMCP middleware path. Opt-in via `pip install baton-sdk[mcp]`.
- `baton.integrations.mcp.VendorConfig` — required: `vendor_id`, `vendor_display_name`, `consent_token`. Optional: `sink` (defaults to `StdoutSink()`).
- `baton.integrations.mcp.BatonHandle` — returned from `install_baton`; exposes `flush()` and `aclose()`.

### Wire format (SPEC §11.4)

- Event envelope: `event_id`, `event_type`, `tenant_id`, `session_id`, `sequence_number`, `captured_at`, `consent_token`, `sdk_version`, `agent_runtime`, `payload`.
- Event types: `tool_call_start`, `tool_call_end`, `tool_call_error`, `annotation`.
- Annotation events are discriminated proactive vs reactive via the `signal_type` field's presence (SPEC §11.4 sub-section + §11.5 correlation rules).

### Documentation

- `docs/SPEC.md` — canonical wire-protocol specification.
- `docs/CHARTER.md` — load-bearing decisions, SDK boundary rules.

### Known limitations (pre-release)

- Public API is **not yet stable**. Pre-1.0 means breaking changes can land at any minor bump. This CHANGELOG records SDK package changes (Python API, package layout, behavior); `docs/SPEC.md §13` records wire-format changes.
- PII scrubbing is currently a no-op identity function (`src/baton/scrub.py`); real scrub rules land in a subsequent release.
- Auto-detection only fires for `failure` (on exception) and `retry_loop`; the other signal types must be agent-raised via the annotation tool (per SPEC §6.4).
- Synchronous return channel (agent autopickup of vendor responses) deferred; current release uses out-of-band notification (SPEC §8.1).
- Single-static-UUID consent model; per-end-user `POST /v0/consent` issuance is deferred (SPEC §2.3).
