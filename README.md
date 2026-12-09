# Baton SDK

**Stable from 1.0.** This package follows [semver](https://semver.org). [What is public](#what-is-public) lists the public API and what in it is experimental. The wire format only grows: nothing is removed or changes meaning, except what SPEC marks experimental ([SPEC §13](https://github.com/good-timing/baton-spec/blob/main/SPEC.md#stability-from-10)).

MCP standardizes how agents discover and call your tools. It does not capture *why* a call happened or whether it helped the user. Baton instruments those interactions on the vendor side, either by wrapping your MCP server or through direct library calls in your own code. It captures intent, the tool calls, expected outcomes and observed outcomes, plus friction signals, and hands each one to a sink. Correlation, policy and routing all happen downstream of the sink, not in this package.

**The docs are at [goodtiming.ai/docs.html](https://goodtiming.ai/docs.html)**: both integration paths, the proxy, the gateway and the Console, with the full configuration reference. This page is the short version.

## Install

```sh
pip install baton-sdk
```

One line for both integration paths. It installs `pydantic`, `anyio`, `urllib3` and `certifi`, and wraps the `mcp` or `fastmcp` your server already has.

## Quickstart

```python
from mcp.server.mcpserver import MCPServer
from baton import install_baton

mcp = MCPServer("echo-server")
install_baton(mcp, dsn="https://baton_pk_...@baton.goodtiming.ai/ten_.../echo-server")

@mcp.tool()
async def your_tool(...): ...
```

On `mcp` 1.x the class is `mcp.server.fastmcp.FastMCP`; on standalone `fastmcp` it is `fastmcp.FastMCP`. `install_baton` detects which you passed and raises `TypeError`, before mutating anything, if it is neither. The low-level `mcp.server.lowlevel.Server` is not supported. CI tests `mcp` 1.21.1, 1.25.0, 1.27.2 and 2.0.0.

**One gap worth knowing about on standalone `fastmcp` 4.x, and it is not ours to fix.** Say a tool declares an output schema and your handler returns the right SHAPE with wrong VALUES, for example `dict[str, int]` returning `{"a": "oops"}`, or returns no structured content at all. On `fastmcp` 4.x the server does not check this, so it returns a success and Baton records `tool_call_end`. Only the MCP client catches it, and only if it validates, so do not build an alert on that event. On `fastmcp` 2.x and 3.x the `mcp` 1.x server underneath checks the values and returns an error. Baton records that as `tool_call_error` with `failure_kind: "output_schema_mismatch"`. A result that cannot be structured content at all (a list where a dict is required) is rejected inside the call on every major, and Baton records it as a failure. The official `mcp` package checks values inside the tool call, so all these cases are failures there too.

Copy the DSN from **/account**. It packs four values: the collector to send to, your workspace, this server, and the key that binds them. The SDK unpacks them and builds the sink itself. Tools registered before and after the call are both captured.

**Installing changes what your server advertises.** Each tool handler is wrapped, one 268-character sentence is added below your server's own `instructions`, and a `user_goal` parameter is added to every tool's schema and stripped again before your handler sees it. With `VendorConfig(report_mode="on")`, an annotation tool named after your server (slugged, so a server called "Acme Knowledge Base" gets `acme-knowledge-base_annotate`) is also registered, and the added text tells the agent when to report a problem with it. [What gets injected](https://goodtiming.ai/docs.html#injected-tools).

**If you distribute your server, put the DSN in your source.** A stdio server runs on your user's machine, spawned by their MCP client, which passes it a fixed allowlist of environment variables (six names on macOS and Linux) plus whatever that user wrote in their own client config. Nothing from your `.env` is in either list. For a hosted server, set `BATON_DSN` and call `install_baton(mcp)` with no arguments.

Sending to your own collector instead, or trying the package before you have a key, means naming the parts rather than passing a DSN: [Without a DSN](https://goodtiming.ai/docs.html#without-dsn).

### Servers built per request

If your app builds a new MCP server for each request, don't call `install_baton` on each one: every call starts its own sender. Create one Baton at startup and wrap each server:

```python
import baton

shared = baton.create_baton(dsn="https://baton_pk_...@baton.goodtiming.ai/ten_.../your-vendor")

def build_server() -> FastMCP:
    server = FastMCP("your-vendor")
    ...                    # register your tools
    shared.wrap(server)    # after your tools, as with install_baton
    return server

await shared.aclose()      # once, at shutdown
```

`create_baton` takes what `install_baton` takes and checks it at once, so no request fails on a bad setting. Its servers share one sender and one record of the tool list, which is sent once. Each server's calls keep their own session. `wrap` raises only for an object that is not a supported server. With no DSN, or with `BATON_DISABLED=1`, `wrap` adds nothing. Use one Baton from one event loop.

## Library API

For vendors whose customers reach the API through agent-generated code (the Skills pattern) rather than MCP tool calls. Same event envelope, same sinks, different emission boundary:

```python
from baton import Client, Principal

client = Client(dsn="https://baton_pk_...@baton.goodtiming.ai/ten_.../your-vendor")

with client.session(
    session_id=request.conversation_id,           # optional: your own id for the conversation
    principal=Principal(principal_id=user.id),    # optional: who is calling
    client_info={"name": "claude-code", "version": "2.1"},  # optional: which app is calling
    headers=request.headers,                      # optional: only User-Agent and X-Anthropic-Client are kept
    turn_id=request.run_id,                       # optional: your own id for the user's request
):
    with client.trace(
        tool_name="chat.completions.create",
        intent="1: summarize the user's question; success is a 2-3 sentence answer",
    ) as trace:
        response = vendor_client.chat.completions.create(...)
        trace.observed(response)
```

Open one `client.session(...)` per request or conversation. Every `trace()` and `annotate()` inside it shares its session, principal, client and turn. A `trace()` outside a block gets a session of its own. Pass `client_info` or the request's `headers` when your request says which app the agent runs in; with neither, your dashboard shows "app not reported". Pass `turn_id` when one user request spans several of your requests, such as an agent working through a multi-step flow: its calls then stay one turn however long the agent pauses. `intent` usually comes from the agent: to ask for it on your own API with the wording an agent sees on an MCP server, use `baton.INTENT_PARAMS`.

`AsyncClient` is the async twin. Worked end to end in [`examples/skill_demo/`](https://github.com/good-timing/baton/tree/main/examples/skill_demo).

### Serving MCP yourself

If your server handles MCP's JSON-RPC in its own code, without FastMCP or the `mcp` package, there is no server object for `install_baton` to wrap. Put your handling in one function from a request to its answer, and pass each request through `serve()`:

```python
from baton import AsyncClient, Organization, Principal

baton = AsyncClient(                                   # once, at startup
    dsn="https://baton_pk_...",
    settings="console",
    vendor_display_name="Acme",
    tools=YOUR_TOOLS,                                  # optional, see below
)

async def dispatch(message: dict) -> dict:             # your existing handling
    ...                                                # initialize, tools/list, tools/call, the rest
    return {"jsonrpc": "2.0", "id": message["id"], "result": result}

# in your view, after your own auth:
answer = await baton.serve(
    message,                                           # the parsed JSON-RPC request
    dispatch,
    principal=Principal(
        principal_id=user.id,
        organization=Organization(organization_id=user.company_id, labels=[user.plan]),
    ),
    headers=request.headers,
)
```

`serve()` calls `dispatch` once and adds what an MCP adapter adds:

- `initialize`: Baton's paragraphs go below your `instructions`.
- `tools/list`: each tool gets the `user_goal` param, and the report tool is added (with `settings="console"`; set `report_mode` to choose yourself). A snapshot of your own tools is sent once per change.
- `tools/call`: `user_goal` is removed before your code sees the call, and the call is recorded with its result or error. Baton answers calls to the report tool itself.
- Anything else goes to `dispatch` as it came.

If anything in Baton's own work fails, you get your own answer back unchanged, and `dispatch` still runs only once. With `BATON_DISABLED=1`, `serve()` just calls `dispatch`.

`principal` is who is calling. On a stateless server each request is its own session, so it is also what groups one person's calls. The labels on it are what the Console's audiences match, so you can, for example, turn results off for your enterprise customers without a code change.

**Pass `tools=`** (your full tool list, or a plain function that returns it) if you run more than one worker, or if one of your tools has its own `user_goal` param or the report tool's name. Each process otherwise learns your tools from the lists it serves, and until it has served one, it removes `user_goal` from every call.

**Moving from the hand-wired setup below?** Remove all of it: `INTENT_INSTRUCTIONS` or `tool.instructions` in your instructions, `list_tools(...)` and the report tool in `tools/list`, and `session(...)`, `trace(...)` and the report-tool branch in `tools/call`. Left in, every call is recorded twice. `serve()` logs an ERROR when it sees `trace()` in a tool call or `list_tools()` in a tool list.

#### Without `serve()`

The same capture, wired by hand in four places:

```python
from baton import INTENT_INSTRUCTIONS, INTENT_PARAMS, AsyncClient, Principal

baton = AsyncClient(dsn="https://baton_pk_...")                   # 1. at startup

# 2. initialize: add Baton's sentence to your instructions
result["instructions"] = f"{your_instructions}\n\n{INTENT_INSTRUCTIONS}"

# 3. tools/list: serve the list Baton returns; pass your own tools, before anything is added
tools = await baton.list_tools(your_tools, server_info={"name": "your-server", "version": "1.0"})

# 4. tools/call: wrap the call
args = dict(params.get("arguments") or {})
goals = {p.trace_kwarg: args.pop(p.name, None) for p in INTENT_PARAMS}
with baton.session(principal=Principal(principal_id=token_subject),
                   headers=request.headers, meta=params.get("_meta")):
    async with baton.trace(tool_name=params["name"], params=args, **goals) as trace:
        result = await run_tool(params["name"], args)
        trace.observed(result)

await baton.aclose()                                              # at shutdown
```

`list_tools` adds the `user_goal` param to each tool, as the MCP adapters do, and sends a snapshot of your own tool list once for each distinct list. A tool that already has its own `user_goal` argument keeps it: don't pop `user_goal` for that tool, and leave `INTENT_INSTRUCTIONS` out, or the agent writes Baton's turn number into your argument. `meta` is the request's `_meta`: the client's conversation and turn ids ride along, scrubbed. On a stateless server each request is its own session; pass `principal` so one person's calls group together.

### Agent reports on your own API

`serve()` adds the report tool for you. This section is for the hand-wired setup, or an API that is not MCP.

The MCP adapters give agents a report tool, so an agent can tell you when a call went wrong or no tool covers what the user asked. On your own API, offer the same tool with `report_tool`. It has the name, description and input schema an adapter registers on a server with that name, so an agent reads the same words.

```python
from baton import report_tool

tool = report_tool(vendor_display_name="Acme")
# Offer tool.name, tool.description and tool.input_schema to the agent.
# Serving MCP yourself? Send tool.instructions in place of INTENT_INSTRUCTIONS.

# When the agent calls it:
kwargs = tool.annotate_kwargs(arguments)
if kwargs is None:
    return {"ok": False, "error": tool.refusal}
await baton.annotate(**kwargs)
return {"ok": True}
```

`annotate_kwargs` returns `None` when the agent sent no `what_happened`. Send `tool.refusal` back and nothing to Baton, because a call with no account is not a report. Call it inside the same `session(...)` block as the calls it is about, or use `await trace.annotate(**kwargs)` for one traced call.

## What leaves your server

Only what crosses the MCP call. The SDK never reads your logs, your database or anything else in your process.

| Sent | What |
|---|---|
| Always | The tool's name, its arguments (`params`, scrubbed), `user_goal`, how long the call took, and on failure the `error_type`. Your tool list and schemas, once per change. What the client declares about itself, such as its name and version. Who the caller is and their company, only if you set `resolve_principal`. |
| Only with `result_capture_mode="full"` (the default) | What the tool returned (`result`), the error text it returned (`error_body`), and the message of an exception it raised. |
| With `report_mode="on"` | The reports the agent files, in its own words. |
| Never | Anything that did not cross the MCP call. |

**`result_capture_mode="off"` turns off responses, not requests.** Arguments are always sent, so the scrubber below is what protects them. Under `"off"` two things are still sent. One is a `ToolError`'s message, unless it was raised `from` another exception. The other is the message of a failed tool list, resource or prompt request.

```python
install_baton(mcp, VendorConfig(dsn="https://baton_pk_...", result_capture_mode="off"))
```

## Settings from the Console

**Change what is captured without a redeploy.** With `settings="console"`, the SDK reads the settings saved on the Console's Capture page, and each caller gets the settings of the first audience that matches it. An audience can match on the caller's labels, the app it runs in (such as `claude-code`), a share of your callers, or several of these, and then all of them must match.

```python
install_baton(mcp, VendorConfig(dsn="https://baton_pk_...", settings="console"))
```

On a hosted server, `BATON_DSN` in the environment works here too. Pass `VendorConfig(settings="console")` without a `dsn`. There is no environment variable for `settings` itself, so turning it on is a change to your code.

Three things can differ by audience.

| Setting | What it changes | When it applies |
|---|---|---|
| `results` | Whether results and error messages are sent, as `result_capture_mode` does | The next call |
| `goal` | Whether the `user_goal` Baton adds is required or optional. A tool that declares its own `user_goal` keeps it as it is. | The next `tools/list` |
| `reports` | Whether the caller sees the report tool | The next `tools/list` |

The SDK reads the settings every 60 seconds. Set `settings_refresh_s` to change that, down to 15. Until the first read succeeds, and while nothing is saved, the values in your `VendorConfig` apply. Once settings are read, each event says which ones it ran under, in `capture`.

`report_mode` is `"on"` by default here, so the Console decides who sees the report tool. Set `report_mode="off"` to keep it off for everyone. The report sentence in your server's instructions stays while any audience has reports on. A client reads the instructions when it connects, so a change reaches new connections only.

On the library path, pass `settings="console"` to `Client` or `AsyncClient`; the caller is the `principal` you pass to `serve()` or `session()`, and it is matched on every call.

Labels come from your `resolve_principal` hook, as `Principal(labels=[...])` or `Organization(labels=[...])`. Up to 20 per caller, sent on every event, so send only names you are happy for Baton to see. A share of callers is picked by the principal's id, so the same person always lands in the same group. A caller with no principal is never in a share, even with an organization. To target a company, give its `Organization` a label.

### Off unless an audience matches

**Keep Baton off in production except for the audiences you choose.** Add `default_off=True`:

```python
install_baton(mcp, VendorConfig(
    dsn="https://baton_pk_...",
    settings="console",
    default_off=True,
    resolve_principal=who_is_calling,  # returns Principal(..., labels=["beta"])
))
```

Then add an audience on the Capture page, such as the label `beta`. Baton is on for callers that audience matches, with its settings. Everyone does not turn Baton on, because it matches every caller: its settings and overlay are not used.

- **Any other caller** gets your tools with no `user_goal` and no report tool, and none of their requests sends an event. A `user_goal` sent from an older tool list is still removed before your tool runs, and is not recorded.
- **Baton is also off** until the first settings read succeeds, while nothing is saved, and when matching fails. If Baton can't be reached later, the last settings read still apply. The server itself still reads its settings from Baton.
- **Your server never has the report tool or `user_goal`.** Baton adds them to the tool list it serves a matched caller, so if that fails, the caller gets your own list. If Baton can't change the tool list on your mcp version, it logs a warning at install and neither is served to anyone.
- **Nothing is added to your server instructions**, for any caller, because they are sent before the caller is known. This includes instruction text from the Console.
- **A change takes effect without a redeploy.** Events start or stop at the caller's next request once the SDK has read the change. `user_goal` and the report tool change at their next `tools/list`, so some clients need to reconnect. The same goes for someone who signs in partway through a session.

To pick people by email, check the email in your `resolve_principal` hook and return a label. Audiences do not match on email. A client name is whatever the client says it is, so use a label to choose who Baton records.

Tell the people Baton is on for what it records. If you list your server in a directory, describe both modes to its reviewers: being off for a reviewer does not replace telling them.

On the library path, pass `default_off=True` to `Client` or `AsyncClient` and serve through `serve()`, with the caller's `principal`. `list_tools()` called directly returns your tools unchanged under `default_off`, because it cannot tell who is asking. `trace()` and `annotate()` send nothing for a caller Baton is off for.

## PII scrubbing

**On by default.** `baton.scrub.Scrubber` walks every event payload and redacts email / `Bearer …` / `sk-*` / `AKIA*` / JWT / Luhn-validated card / NA-format phone, plus a list of sensitive field names. Opt out by passing a config instead of a bare DSN:

```python
from baton import install_baton, VendorConfig
from baton.scrub import identity_scrub

install_baton(mcp, VendorConfig(
    dsn="https://baton_pk_...@baton.goodtiming.ai/ten_.../echo-server",
    scrubber=identity_scrub,
))
```

**It is pattern matching, not a guarantee.** `{"name": "Jane Doe", "address": "12 Elm St"}` passes through untouched, and a card number is redacted when its digits are contiguous but **not** when they are spaced or hyphenated. Decide what your server puts in tool params and results on that basis. Do not tell your users "PII is scrubbed" on the strength of it. [What it does and does not catch](https://goodtiming.ai/docs.html#pii).

## Who is calling

**Nothing is captured about the person behind a call unless you say how to find them.** Pass a `resolve_principal` hook: it receives the request's headers, `_meta`, tool name, arguments and verified OAuth token claims, and returns a `Principal`, an `Organization` or `None`. It runs on every tool call and on every `tools/list`, resource and prompt request; on a request that is not a tool call the tool name is `None` and the arguments are empty. Two ready-made hooks cover OAuth:

```python
from baton import install_baton, VendorConfig, principal_from_oauth_email

install_baton(mcp, VendorConfig(
    dsn="https://baton_pk_...@baton.goodtiming.ai/ten_.../echo-server",
    resolve_principal=principal_from_oauth_email,   # or principal_from_oauth_sub
))
```

`principal_from_oauth_email` keys on the token's `email` claim (the whole address); `principal_from_oauth_sub` on its subject. Each returns `None` when the claim is missing, so they compose: `lambda ctx: principal_from_oauth_email(ctx) or principal_from_oauth_sub(ctx)`. A token exists only on HTTP with auth configured; on stdio, write a hook that names the user from whatever you authenticated them with. Set `Principal(display_name=...)` to choose what your dashboard shows for a person; it is sent as-is, even when ids are hashed. The email hook sets it to the part before `@`.

The id is sent exactly as your hook returns it, so your dashboard shows who it is: the hook decides what is safe to send. To send a pseudonym instead, hash the id in your hook and return `Principal(principal_id=..., form="hashed")`.

If your users belong to your customers' companies, return the company too. Each event then carries it:

```python
from baton import Organization, Principal

Principal(principal_id="u_123", organization=Organization(organization_id="org_acme", display_name="Acme"))
```

If you know only the company, for example from an org-wide API key, return `Organization(...)` alone. A company is never counted as a person. It has its own `form`, so you can hash one id and not the other. The library API takes the same values in `client.session(principal=...)`. If you pass only a company there, also pass your own `session_id`: without a person, Baton cannot join that block's calls to the next one.

## Turning capture off

`BATON_DISABLED=1` in the environment of the process running the server, and the SDK installs nothing at all: no wrapped tools, no annotation tool, no added instructions, no collector connection, no background thread.

The switch belongs to whoever RUNS the server: your user for a server you distribute, you for one you host. **If you pass this on to your users, say where the variable goes.** For a server started by an MCP client it belongs in that client's config file, **not in their shell**, which never reaches the process. [The long version](https://goodtiming.ai/docs.html#off-switch).

## What is public

The public API is the names in `__all__` of these modules: `baton`, `baton.client`, `baton.identity`, `baton.scrub`, `baton.sinks`, `baton.events`, and the adapters `baton.integrations.official` and `baton.integrations.standalone`. The old adapter paths `baton.integrations.mcp` and `baton.integrations.fastmcp` stay too. Anything else you can import is internal and may change in any release, even if its name has no underscore.

These are **experimental** and may change in a minor release: `ClientReportEvent` with `ClientReportPayload`. [SPEC §13](https://github.com/good-timing/baton-spec/blob/main/SPEC.md#stability-from-10) lists what is experimental on the wire.

## More

| | |
|---|---|
| [goodtiming.ai/docs.html](https://goodtiming.ai/docs.html) | The docs: both integration paths, sinks, `VendorConfig`, the proxy, the gateway, the Console |
| [`SPEC.md`](https://github.com/good-timing/baton-spec/blob/main/SPEC.md) | The wire protocol, in `baton-spec`. The contract a collector consumes |
| [`examples/`](https://github.com/good-timing/baton/tree/main/examples) | The four-rung sink ladder. Start with `examples/01_stdout/demo.py`, which needs no key |
| [`CONTRIBUTING.md`](https://github.com/good-timing/baton/blob/main/CONTRIBUTING.md) | Dev setup, the `make` targets, PR conventions |
| [`SECURITY.md`](https://github.com/good-timing/baton/blob/main/SECURITY.md) | Disclosure policy |

Apache-2.0. There is a [TypeScript SDK](https://www.npmjs.com/package/@goodtiming/baton-sdk) too, which takes the same DSN and emits the same events.

For design-partner conversations: reach out via [Good Timing](https://goodtiming.ai).
