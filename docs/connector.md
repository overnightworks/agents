# The host contract

For the developer of an app that runs agent turns or offers MCP tools: what an app's host wires and
owes, in the rule form where the head may decide it. What the code can state is stated in the
docstrings of the module that owns it, and the model-facing arguments and results in
`scripts/member-tool-wire.json`. The shape of the client is in [ARCHITECTURE.md](ARCHITECTURE.md); what a relayed call may keep is
[keeping.md](keeping.md); what a release page says and which side takes a release first is
[releases.md](releases.md); [the log](#the-log) lists the lines a host matches.

## Who it covers

Every fleet app that starts agent turns or offers MCP tools connects its agents as this document
says. An app that does not do so yet moves to it with its next change to its agent glue: the code
that does the job of a file in [the app layout](#the-app-layout), wherever it sits, or its MCP person
front.

## The app layout

Every app names the same files: `agent/backend.py` builds the backend, `agent/tools.py` holds its
tools, `agent/mcp.py` its MCP surface and `agent/settings.py` its `agent` configuration section,
the one place that imports `agents.config`.

## The turn

Decided by the head.

An app runs a turn through `agents.backend.AgentBackend`. This section holds what the app's host
does with the ports, the events and the stops the docstrings of `agents.backend`, `agents.turn` and
`agents.turn_events` describe.

- HOST-1: The host closes the backend it composed, with `async with` or `await backend.aclose()`,
  after its last turn; a turn or round started after that raises `RuntimeError`.

- HOST-2: A host that replays a finished turn's tool rounds writes each round as the turn sent it,
  the `arguments` text and the answers of the calls not run included, so the provider's cache
  keeps the prefix.

- HOST-3: A replayed call id that the model reuses ends the round `failed: provider_error`, detail
  `malformed_reply`, and no handler runs.

A host that wants its history cached marks, with `TurnMessage.ends_cached_prefix`, the last message
its later turns send byte-identical, never one that changes between turns.

A host that writes a round mints its call ids from `[A-Za-z0-9_-]`, the form the route accepts. A
host that replays turns records no assistant `TurnMessage` for the empty `FinalEvent.text` of a turn
that a tool answer ended: it would render as `content: ""`, a message some providers refuse. One
backend serves one event loop, so a host drives it from one `asyncio.run`.

`TurnPerson` is always the verified person, and `principal.iss` is passed exactly as the app bound
it: two spellings of one issuer split one person's budget. `busy` may carry no `retry_after_s`, so
the app needs a defined fallback; a value that varies by app stays the app's. An app maps only
`TurnStopped.outcome` to its wording and keeps `code` and `detail` for its logs; a person over
budget learns that the budget is spent, never an outage.

Tests use a fake `HeldAgentBackend` (or `AgentBackend` where the code under test only runs turns)
that yields `TurnEvent`s and raises `TurnStopped`. A proof through the real entry point runs
`GatewayBackend` on `backend.fake_gateway.FakeGateway`, a scripted transport passed as
`transport=`.

## The tool contract

Decided by the head.

`agents.tools.ToolDeclaration` is the one declaration of a tool and `HandTool` serves it in the
app's own process. An app's `agent/tools.py` imports only `agents.tools`.

The `image` of a `ToolOutcome` is `None` unless the tool lets the agent see; otherwise it is one
`ToolImage`, a JPEG still picture that the agent's own model reads in that turn. A tool's `content`
and `image` reach the model, and so the gateway and the provider the model names: a tool returns
only what that may see. A blocking tool stays the app's: its handler uses `asyncio.to_thread`.

- HOST-4: A handler's outcome that breaks the rules of `ToolOutcome` is a host defect: the call
  ends as an error that the model reads, and the turn goes on.

## The member module

Decided by the head.

A host imports the member records from `agents.member`, the one public path; its docstrings and
those of `agents.member_presentation`, `agents.member_speaking`, `agents.calling`,
`agents.sharing` and `agents.floor` are the reference of the records, the refusals and the
decisions. The mechanism the calling rules ride on is this. The app serves the member a `Standing`
for each place: its state, `invited`, `active` or `paused`, and exactly when invited an
`Invitation(id, epoch, expires_at)`, where `epoch` is the place's removal epoch. The agent answers
an invitation with `accept_invitation` or `decline_invitation`, naming its id and epoch, and the app
refuses an accept after a removal; an accept needs the member's lease ([the
lease](#the-standard-path)), a decline none. An app serves `decline_invitation` (CALLING-30); one
that does not serve `set_turn_state` answers an unknown tool. The app's part is in
[calling.md](calling.md). Who may call an agent and send it away is decided in `agents.calling`
(CALLING-19): the app hands it the person's account id and realm group paths and the agent's
`agent_owner`, and names no group of its own; an owner id that holds a `/` raises `ValueError`
where the right is decided.

An accept's `looks` and `voices` are checked for form only: the `url` of a figure, a clip
or a room is an `https` address and its `sha256` 64 lowercase hexadecimal characters, as
`HttpsFileRef` and `FigureRef` check (CALLING-41).

A handler never refuses a call that does not fit its tool's arguments record: the front checks it
before the handler runs. A member tool's record is the library's; an app gives its own tool one as
`PersonTool.arguments` and reads it in the handler with `member_arguments`. The record covers the
whole call, so a tool that takes a place declares the place there too. A tool without a record,
such as one generated from a route, is not checked there.

- HOST-9: A view listed without its place's window is a host defect, answered as a raising port; an
  open stream ends at the pulse that finds it.

## The standard path

Decided by the head.

An agent learns what changes through the standard's resources and subscriptions, never by polling a
tool: the app serves `member://standing`, one window per place and, beside it, the view of a place
that has one, and tells the agent when one changed. This section is what a host wires and what a
runner may rely on.

The host passes `resources=` (a `MemberResources`) and `changes=` (a `ResourceChanges(store)`) to
`McpPersonFront`; `offered_tools=` offers a member only the tools it can use now. The `Caller` the
port gets is always the request's verified one, and no argument names a recipient.

- HOST-8: A host that passes `changes` also passes `resources`, and one that passes `offered_tools`
  also passes `changes`; construction raises `ValueError` otherwise.

- HOST-7: The host enters `async with front.running():` once in its own lifespan, the one thing
  the SDK's session manager needs and, with `ResourceChanges`, the place store's subscription; a
  request outside it fails loud with `RuntimeError`.

A host that stops calls `changes.end_listens()` on the front's event loop when its stop begins, and
its server refuses new connections right after it, else a member can listen on this pod again at
once. Every open listen completes as at its time limit, a later one at once, and the front is not
dead by it; the end of `running()` comes too late for this, after the server's connections closed.

The host awaits `changes.changed(recipient, uri)` only after the change is visible to a read, on
the front's event loop or through `anyio.from_thread.run`; a call for a principal with no open
stream on any pod does nothing. A host whose change moves a member's offer awaits
`changes.tools_changed(recipient)` after the new offer is visible and to its end before it starts
the `changed` of the same change. A host answers its liveness probe as failed while
`changes.dead` or `leases.dead` is true, so that its platform restarts the pod; the front takes no
leases and does not read the second. A host that implements `PlaceStore` implements `following`
as `agents.mcp_server.place_store` states it.

`store` is shared by every pod: `RedisPlaceStore(redis, *, key_prefix)` of
`agents.mcp_server.redis_place_store` is the one of an app that runs more than one pod and keeps
the leases too (`AgentPlaceStore` types the pair); a host's tests give both an `InMemoryPlaceStore()`
of `agents.mcp_server.memory_place_store`. The duties on the Redis client the host passes are
`RedisPlaceStore`'s docstring; the host pins tandem at one tag itself, as it pins logline.

A host's state of who listens follows the `listening_changed` and `listening_resynced` callables it
passes to `ResourceChanges`, which the docstring of `ResourceChanges` states
([calling.md](calling.md), CALLING-1).

### The lease

Every call a member makes is an admitted call, each opening of a stream included, and the app
renews the member's lease on each with `await leases.renew(caller.principal, facts)`, where
`leases` is a `MemberLeases(store, lease_ended=...)` and `facts` the `MemberFacts` the verified
token states.

- HOST-10: A lease renews in the `admitted` hook, which a request the front refuses or a dead front
  answers never reaches.

The host never renews a lease from the synchronous `resolve_person`. A runner that calls again
within `LEASE_SECONDS` keeps its lease. The lease says nothing about listening: a call from an agent
that listens nowhere renews it too, and the listen is the offer rule only. A generation is compared
by equality only and is never shown to a person or logged, because it is a value that can end the
lease. The host enters `leases.running()` once in its lifespan, on every pod, and the lapse action
of `lease_ended(principal, generation)` is idempotent and fenced by the generation: one atomic step
in the app's own store that acts only if the generation it stored is the lapsed one. What each app
owns: its places and who stands where, the lapse action, and reconciling after a Redis restart where
`holds` is false.

## A marked route as a tool

Decided by the head.

A host turns the routes of its FastAPI app into person-front tools with `tools.agent_tool`,
`tools.not_an_agent_tool` and `agents.mcp_server.routes.route_tools`; the docstrings of those and
of `agents.mcp_server.route_call` hold the rule, the profile, the overlap check and the call. This
section holds what the host does with them.

The host wires in this order: register every route, read `app.openapi()` (FastAPI caches it), run
`route_tools`, then build the gate with the marks. The `app` it passes is its whole application,
the object its server runs, so each call passes every middleware.

- HOST-5: Marks are static, read once at start: a host that offers a route's tool only at some
  moments narrows the offer with `offered_tools` ([the standard path](#the-standard-path)),
  never the marks.

- HOST-6: Every operation of the document is decided, marked or excluded with its reason; one
  with neither is refused at start, and every such operation is named.

The document cannot show a converter, a catch-all or a second registration of one method and path,
so the overlap check and the profile do not see them: the host proves that no marked route has
one.

## The host suite

`agents.conformance` (the `conformance` extra) is the proof an app runs against its own MCP
endpoint. It drives the endpoint through the member client, in process, as a runner reaches it, and
cites the rule IDs of [hearing.md](hearing.md) and [calling.md](calling.md) each scenario proves.
Nothing loads it by itself: pytest collects tests from a host's own files only, so a host opts in
with one module and a fixture that yields its port:

```python
from agents.conformance import PlaceScenarios


class TestPlaceConformance(PlaceScenarios): ...
```

The `place_host` fixture yields a `PlaceHost`, whose members the host implements as its docstrings
state; a keeping app's `keep_host` fixture yields a `KeepHost`. `CallingScenarios` and
`TurnStateScenarios` take a `calling_host` fixture that yields a `CallingHost`: the members that
reach the endpoint and the three of `PlaceHost` that open a place, invite the agent and send it away
through the app's real person route. A host invites only an agent that listens, so each scenario, `PlaceScenarios` included,
listens before it asks for an invitation.

`CallingScenarios` proves the app's half of what `agents.calling` decides:

- that an invitation wakes the member and stands, that an accept with a wrong id is refused
  `stale_invitation` and changes nothing, that the accept with a video look no service offers makes
  the place active, and that the used invitation is neither accepted nor declined again
  (CALLING-6, CALLING-7, CALLING-41). The app's accept tool declares `looks`: the client leaves an
  undeclared argument out, and the run fails on it;
- that a decline with a wrong id changes nothing, that the decline wakes the member and leaves the
  place absent, and that the next invitation has the same epoch and can be accepted (CALLING-30,
  CALLING-31);
- that a send-away wakes the member and leaves the place absent, that the next invitation has a
  higher epoch, and that the accept from before is refused and leaves it standing (CALLING-10,
  CALLING-12).

`TurnStateScenarios`, apart because an app may serve no `set_turn_state`, proves that a statement is
refused `not_held` while the agent is only invited and after its send-away, and that `thinking`, a
stop and none are each taken while it is seated (CALLING-33, CALLING-34, CALLING-48).

The run also expects an accept to wake the member, as [the standard path](#the-standard-path) has it.
It does not prove the invitation's expiry or the owner's leaving, a wrong epoch, the owner's presence
or the free seat at an accept, which look the app shows, telling the place's people of a send-away,
the inviter's row, when a runner states what, that the tool declares `thinking`, a paused seat, or
keeping and dropping the stated value. Nor does it prove that the app changes the standing before it
wakes the member: the run reads the standing only after the call that changed it has returned.

`PlaceScenarios` proves:

- that a join and a leave move the window's `present` and wake the member, and that an entry
  written before a join lists the joiner in neither `audience` nor `present` (HEARING-34 to
  HEARING-36, HEARING-156);
- that two stays have two window `generation`s (HEARING-37);
- that the entry a relayed call wrote carries `by`, `audience`, `present` and its `origin`, and
  lists a person who joined and left before it in neither `audience` nor `present` (HEARING-34,
  HEARING-147, HEARING-155, HEARING-156, HEARING-167);
- that each of two relayed calls' entries carries its own call's `origin_reference`, and that the
  entry of a call without a `reference` carries its `origin` and none (HEARING-193);
- that a seat whose delivery is cut stays in the window's `present`, a line's `present` and the
  view's `audience` and is left out of a line's `audience` (HEARING-34, HEARING-35, HEARING-146,
  HEARING-150, HEARING-156);
- that a call told before a join is refused `audience_changed`, and that the answer to the call told
  after it tells the parties its call declares (HEARING-36, HEARING-149, HEARING-153,
  HEARING-154);
- that only the realm's agent accounts read the party fields and relay a call (HEARING-148,
  HEARING-151, HEARING-195).

It does not prove a join or a leave while a line's words run, so the app's own tests prove
HEARING-157 to HEARING-159, HEARING-170 and what HEARING-156 says of such a joiner or leaver. It
drives no `speak`, so the app's own tests prove HEARING-194 too.

The suite is for an app that stamps `audience` and `present` on its lines: the scenarios that check
the two on a relayed call's entry require both, so an app that leaves them off by HEARING-158 fails
those scenarios rather than passing them.

`KeepHost` is what a keeping app supplies: the opener of a place the agent is seated at
(`seated_place`), a `bystander()` of the agent's issuer who sits at no place, a `keep_call` of the
app's tool that keeps, and `erase(person, *, dry_run)`, the app's people erase through its own
route, which returns the sums of the counts of the body's `kinds` and `affects_others` as `Erased`
and raises unless the route answers `200`. The opener is a person whom nothing in the agent's or its
owner's activity names, never the agent's owner; an app passes such an opener and proves its
owner's erase in its own tests. `KeepScenarios` proves, from the dry-run counts alone and
never from a read of the item:

- that a keeping call whose meta lacks `concerned`, or `listeners`, is refused `people_missing` and
  keeps nothing (KEEP-25);
- that the people erase of a listener, of a person in `concerned` alone and of the agent's account
  each deletes the item a passed keeping call wrote, for the other holders too, and that a second
  erase of the same subject reads zero (KEEP-21, KEEP-26, KEEP-27, KEEP-28).

`KeepScenarios` proves the item itself; what derives from it and the trash are outside it.

## The log

Decided by the head.

The library logs through standard-library loggers named under `agents` and logline's guide
(`overnightworks-logline`, one JSON line per finished step, no content): a host calls
`logline.configure` once at its entry point and gets the lines with the running trace id; without it
the same records pass through the host's own logging setup. The host pins `overnightworks-logline`
at one tag itself. A host configures logline and matches the lines below by name and field. A field
never holds a prompt, reply, arguments, key, a handler's message or a generation; only ids and
closed codes.

### Tool calls

- LINE-1: `tool_call.ended` closes every tool call with `tool_name`, `duration_ms` and `outcome`; the gateway client adds `tool_call_id`, and the person front has none.

| ID | Case | `outcome`, `reason`, level |
|---|---|---|
| LINE-2 | a valid result | `ok`, INFO |
| LINE-3 | the handler returns `is_error` | `refused`, `tool_error`, INFO |
| LINE-4 | the handler raises | `failed`, `error_type` the class name, WARNING, no traceback |
| LINE-5 | the result is over `MAX_EVENT_BYTES` | `refused`, `result_too_large`, INFO |
| LINE-6 | a handler's `TurnStopped` refusing the turn (client only) | `refused`, its code, INFO |
| LINE-7 | a handler's `TurnStopped` failing the turn (client only) | `failed`, its code as `reason`, WARNING |
| LINE-8 | the deadline, the host's close, a client cancelling | `cancelled`, INFO |

### Requests to the gateway

- LINE-9: Each request to the gateway writes one line when it ends: `model_request.ended` per round of a turn, `picture_request.ended` and `model_prices_request.ended`, with `duration_ms`, `outcome` and the response's `status` once one came.

- LINE-10: A request that opened a new connection (TCP connect, and the TLS handshake where there is one) writes `connect_ms`, whether or not a response came, and never on a reused connection or a failed connect.

- LINE-11: A round's line carries `first_output_ms` at its first text piece, and `input_tokens`, `output_tokens`, `cached_input_tokens`, `cache_write_tokens` and `cache_write_1h_tokens` when the gateway sent a usage.

- LINE-12: A round that asked for calls under `one_call_per_reply` carries `calls_not_run`, the number of its calls left unserved (0 or more).

- LINE-13: A line carries the id of the trace it is written in, and every request to the gateway (completions, pictures) carries the host's `traceparent`, and none outside a trace.

The `reason` is the stop's detail, or its code when it has none; a failed line is a WARNING, because the turn reports the stop itself:

| ID | Case | `outcome`, `reason`, level |
|---|---|---|
| LINE-14 | answered 200 and read whole | `ok`, INFO |
| LINE-15 | 429 | `refused`, `busy`, INFO |
| LINE-16 | 422 with the `budget_exceeded` error type | `refused`, `budget_spent`, INFO |
| LINE-17 | another 4xx | `failed`, `gateway_refused`, with the `status` |
| LINE-18 | 5xx, or an error event in a 200 stream | `failed`, `gateway_failed` |
| LINE-19 | a reply that is no round or picture, or a round that is not whole | `failed`, `malformed_reply` |
| LINE-20 | a connection refused or lost | `failed`, `connection_failed`, with no `status` unless one came before |
| LINE-21 | the turn's deadline | `failed`, `limit_exceeded` |
| LINE-22 | the host's close | `cancelled` |

A round is not whole when it names a tool not offered, has an empty call id, names a call id twice or one of an earlier round (a replayed round's included), or holds a call id or text that is no valid Unicode.

### Lines of the person front

- LINE-23: The person front writes `answer.withheld` when it holds an answer back, with `method` from the served methods and `tool_name` for an offered tool.

- LINE-24: The person front writes `listen_stream.cut` when it cuts a listen stream before a frame.

- LINE-25: The person front writes `tool_offer.failed` when its offer of tools fails, with `error_type`.

- LINE-26: The person front writes `resource_lookup.failed` when a resource lookup fails, with `method` and `error_type`.

- LINE-27: The route writes `route_answer.failed`, a WARNING, with `reason` (`no_status`, `incomplete`, `too_large`, `status`, `not_text`) and `status` when the app sent one.

The inner route request carries the outer trace id under a new span id. The front sets no level on any logger: the SDK's server loggers follow the host's logging setup (`logline.configure` caps the `mcp` tree at WARNING), and the front's own logger names only the tool and the exception's class.

### The place store and the listen record

- LINE-28: The place store and the listen record write one `<noun>.ended` line per call of the store, with `duration_ms` and `outcome`; a failed call is `failed` with `error_type`, its class, and `cause_type`, the innermost cause a `PlaceStoreError` stands for.

No line carries a URI, a generation or content. The lines and their fields beside the timer's:

| ID | Line | Fields |
|---|---|---|
| LINE-29 | `place_publish.ended` | `signal_kind` (`resource` or `tools`) |
| LINE-30 | `listen_acknowledgement.ended` | `uri_count`, `turned_count` |
| LINE-31 | `listen_end.ended` | none; a failed end or one past its cap is `failed`, WARNING |
| LINE-32 | `listening_lookup.ended`, `listeners_lookup.ended` | `principal_count` on the second |

The lease writes no timed line of its own: tandem's `lease_renewal.ended`, `lease_state_read.ended` and `lease_roster_read.ended` time each renew and read, each with `lease_family`, `outcome` and, on failure, `error_type`.

### State changes and background runs

These lines carry `sub` where they name a person.

| ID | Line | When |
|---|---|---|
| LINE-33 | `listening.opened` | once for each URI an acknowledgement turned to yes, written by the pod that took it |
| LINE-34 | `listening.lapsed` | once for each URI a lapse turned to no, written by the pod that claimed the lapse |
| LINE-35 | `member_lease.opened` | a renewal started a lease |
| LINE-36 | `member_lease.lapsed` | a lapse is handed to `lease_ended`; it may repeat as the handover may |
| LINE-37 | `listen_lapse_service.stopped` | the listen lapse service ended on an exception that is no failure of the store, ERROR, `error_type` and the traceback; it is not restarted and the front turns dead |
| LINE-38 | `place_subscription.renewed` | a later confirmation of the subscription, with `stream_count` |
| LINE-39 | `place_subscription.failed` | the subscription failed for good, ERROR, `error_type` of its cause |
| LINE-40 | `place_signal.refused` | a payload on the channel that is no address: `reason` `not_an_address` and `character_count`, INFO |
| LINE-41 | `host_callback.failed` | `listening_changed` or `listening_resynced` raised: `callback` and `error_type`, ERROR |
| LINE-42 | `lease_lapse_service.stopped` | the lease lapse service ended on an exception, ERROR (a store error that escapes `serve_lapses` ends it too, though a store rides those out), `error_type` and the traceback; it is not restarted and `MemberLeases.dead` turns true |
| LINE-43 | `sharing_list.refused` | a round of the sharing reader failed after a good round, at the start, or for another reason than the previous round's: `reason`, `status` when one came, `error_type` on a transport failure |
| LINE-44 | `sharing_list.received` | a good round started the sharing reader or followed a failure, INFO |
| LINE-45 | `sharing_reader.stopped` | the sharing reader's polling ended on an unexpected exception, ERROR, `error_type` and the traceback; it is not restarted and `SharingReader.dead` turns true |

`sharing_list.refused` is ERROR for the reasons `malformed`, `unknown_version`, `beyond_margin` and `other_issuer`, and WARNING for `unreachable`, `timeout`, `status` and `expired`; a failed round keeps the held list. The three sharing lines carry no `sub`, no issuer and no body.

Tandem's `lapse_round.ended`, `deadline_round.ended` and `deadline_handling.ended` are what the two lapse services write while they serve: a round that claimed a lapse or failed on the store, and each handling, with tandem's `deadline_kind` `listen` for the listen record. An outage or a refusal of the store is ridden out and told there, never by a line of agents'.

### Levels and traces

The client sets no level on any logger and the library never changes one: a host's DEBUG logger is
its deliberate setting. At DEBUG the MCP SDK's own client trace logs each request it sends whole,
so a relayed call's `CallMeta` puts its `listeners` and `concerned` person ids on that trace; the
answer's `_meta` and its sets are in no log record of the client or the served front. The levels of
`httpx2` and `httpcore2` are in the docstring of `agents.http_client`.
