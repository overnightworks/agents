# Architecture

The mental model of this repository, for an engineer who changes the client or decides how an
app builds on it. The code and its docstrings own behaviour, `docs/connector.md` is the
host contract and holds the log, `docs/keeping.md` and `docs/releases.md` own their
contracts, and `AGENTS.md` owns the checks and the release rules.

## Context

One library, `agents`, for apps that run agent turns, serve their tools to a signed-in person's
agent and let agents act as members of a place. An app ships its agents as files and declares its
tools in code. The client sends each turn to the app's LiteLLM gateway with the app's own key, runs
the tool calls in the app's process and streams the turn back as typed events; model providers are
reached only through the gateway.

```mermaid
flowchart TB
    app["an app (host)"]
    agent_file["agent_file"]
    tools["tools"]
    config["config"]
    backend["backend"]
    turn["turn, turn_events"]
    mcp["mcp_server, mcp_wire<br/>the person front"]
    member["member"]
    calling["calling"]
    sharing["sharing"]
    sharing_fetch["sharing_fetch"]
    floor["floor"]
    voice["voice"]
    place_store["redis_place_store"]
    gateway["LiteLLM gateway<br/>(external)"]
    redis["Redis<br/>(external)"]
    person["a person's agent<br/>(external)"]

    app --> agent_file
    app --> config
    app --> backend
    app --> mcp
    app --> member
    app --> calling
    app --> sharing
    app --> voice
    agent_file --> tools
    backend --> tools
    backend --> turn
    mcp --> tools
    mcp --> turn
    mcp --> member
    calling --> member
    calling --> sharing
    app -.->|"sharing extra"| sharing_fetch
    sharing_fetch --> sharing
    app -.->|"redis extra"| place_store
    place_store -->|"PlaceStore port"| mcp
    place_store --> member
    place_store --> redis
    voice --> agent_file
    voice --> backend
    voice --> floor
    voice --> member
    floor --> member
    backend -->|"a streamed completion per round"| gateway
    person -->|"MCP 2026-07-28"| mcp
```

*Which module an app reaches, and what each reaches in turn.*

## Building blocks

- **Base:** `pydantic` and `ruamel.yaml` only. The agent file and skills, the tool contract, the
  turn vocabulary, the member records, the generated `figure_vocabulary`, `member_outcomes`, and
  the pure deciders `calling`, `sharing` and `floor` on facts the app or the loop supplies. Only
  `floor` imports `talk_over`. It imports no HTTP, web or MCP library.
- **`backend` extra:** `GatewayBackend`, the port's one implementation, `fake_gateway`, its test
  transport, and `http_client`, the `httpx2` policy of the gateway and the member client: no proxy
  variable, no redirect, no cookie.
- **`mcp-server` extra:** the person front, a thin ASGI shell before the MCP SDK. The host's
  ports carry its truth (`MemberResources`, `PlaceStore`); `call_guard` decides a relayed call's
  refusals; `agents.mcp_server` re-exports only what needs logline alone.
- **`mcp-client` extra:** the runner's member session, and the token its agent account keeps for
  an app: the client-credentials grant at the realm's token endpoint, the kept token that one caller
  at a time renews, and the claims the account reads of itself. It decides when a kept token is due
  and nothing else, writes no log line, and it and `mcp_server` import each other nowhere.
- **`conformance` extra:** the host suite over the member client, against a host's own endpoint.
  It imports no `mcp_server`, and nothing in `agents` imports it.
- **`redis` extra:** `RedisPlaceStore`, the only module that imports tandem, which brings `redis`.
  It holds the wakes (an address, never content), the listen record and the leases that an app's
  pods share.
- **`sharing` extra:** `SharingReader` fetches platform's sharing list over HTTP and keeps the last
  good one.
- **`voice` extra:** the voice loop on the `AgentBackend` port, with `VoiceOut` and `WakeRule`. It
  shares `floor` with the member wire's hold, and no sound enters the library.

## Runtime

A turn runs inside the app's process.

```mermaid
sequenceDiagram
    participant App as host app
    participant Backend as GatewayBackend
    participant Gateway as LiteLLM gateway
    participant Tool as the app's HandTool
    App->>Backend: run(request, person)
    Backend->>Gateway: one streamed completion
    Gateway-->>Backend: text pieces, then tool calls
    Backend-->>App: AssistantTextEvent pieces
    Backend->>Tool: each call, once the round is judged whole
    Tool-->>Backend: ToolOutcome
    Backend->>Gateway: the next round with the results
    Gateway-->>Backend: the answer and usage
    Backend-->>App: FinalEvent
```

A tool answer may end the turn after its round. One deadline bounds the turn, and one renderer
writes a round for the turn and for a host's replay alike, so the provider's cache keeps the
prefix. The client holds no state between turns, except the pooled connections the host closes and
the voice loop's conversation; with the `redis` extra, leases and listen records live in Redis, the
one state outside a process.

The voice loop runs in the host's process, one decision at a time; a talk-over
with words gets a hold decision at its first word and, when new words overtake that one, another
once the talk-over is over, a wordless one goes on by itself.

The host mounts the person front behind its own authentication gate. The front resolves the person
through a port, runs the host's `admitted` hook and replays a marked route as an in-process
request. Before an app's handler runs, `call_guard` decides every refusal of a relayed call
([keeping.md](keeping.md)) from the app's truth alone.

Every answer is buffered, so a bearer reflected into it is withheld whole. The one streaming path
is `subscriptions/listen`: a change published through the place store wakes the principal's open
streams on every pod. A subscription that fails for good, or a lapse service that ends
unexpectedly, turns the front dead and it answers 503, because a pod that no change reaches would
serve stale truth; the host's liveness probe reads `ResourceChanges.dead` and `MemberLeases.dead`.

## Deployment

Every block runs inside the host app's process. The LiteLLM gateway is the one outside service of a
turn; an app with more than one pod adds Redis.

## Crosscutting concepts

**Host facts come from the host.** The gateway origin and key file are read from the app's `agent`
section; tools and MCP handlers are ports. Nothing defaults; a malformed value fails loud.

**Trust.**

- *An app holds its own gateway key.* It has its own budget, sits in a file the configuration
  names and is written to no log record.
- *The app declares what each tool is.* A tool's effect class defaults to side-effecting and never
  reaches a model; the person front shows MCP clients `readOnlyHint` and the tool's facts.
- *A person is known to the gateway only as a fingerprint* of issuer and subject, so one person
  has one budget.
- *The person front trusts the host's gate.* It carries no credential check of its own and
  withholds any answer that carries the request's own bearer.
- *A standing's parent place and a member's stated turn state grant nothing;* they only change how
  the member is shown.
- *The sharing list is platform's and fails closed.* The reader decides nothing, holds every sub
  in memory, logs none.
- *A skill is an app's own text and widens no grant.* The runner tags it with its origin and
  ignores `allowed-tools`.
- *Party fields go only to the realm's agent accounts.* The front strips them at any depth for
  every other caller; the host decides from the verified token's groups.
- *A runner reads an app's resource records ignoring unknown keys; an app reads every caller's
  arguments strictly.* A runner serves only apps its host chose; a person's agent is untrusted and
  a dropped argument would let a call succeed part-read.
- *A runner's client secret and tokens stay in memory.* The grant posts the secret to the token
  endpoint the runner names, through a client its host builds with `policy_client`, and follows no
  redirect whatever that client; no secret, token or answer of the realm is in a failure, a
  representation or a log line. The claims a runner reads from its own token are not verified: they
  say who its account is and grant nothing, since each app verifies the token itself.

**Proof strategy.** Behaviour is proven through real entry points: `GatewayBackend.run` against
`FakeGateway`, `load_agent` against files, and the person front as an ASGI app, with no live
provider. Two processes of a minimal host on real Redis prove the wake, listen record and
lease across pods (`scripts/run_redis_tests.sh`); CI measures branch coverage of both together.

**Core and adapters.** A module is an adapter when it owns IO, a socket, a process or a clock of
its own, or imports the MCP SDK or an HTTP, web or Redis library. IO through a seam the caller
passes in, logline instrumentation and the `mcp_types` protocol models make none, so
`mcp_server.call_guard`, `mcp_server.resources`, `mcp_server.skills` and `mcp_client.results` are
core. A core test imports no adapter; a test module that reaches one carries
`pytest.mark.integration`. `.importlinter`'s `core-imports-no-adapter` contract names both lists.

**Test kits.** `agents.conformance`, `agents.backend.fake_gateway` and
`agents.mcp_server.memory_place_store` are set apart for other repositories' tests; no production
module outside a kit imports it. A module joins the list only by a pull request that names it.

## Constraints and reasons

- Base modules import no HTTP library and no MCP extra, so an app that only reads agent files
  installs two dependencies; the thin ASGI person front lets a host keep its framework.
- Tool handlers run in the app's process; what a tool returns travels to the provider as
  conversation text, and the client bounds its size but not its content.
- The key is read per turn, so a rotated key needs no restart.
- A round is judged whole before anything runs, so a malformed round never runs a handler. Its text
  shows as the gateway streams it; a turn that then fails ends short, and what showed stays.
- Every heard line that is no echo enters the voice loop's conversation; only a line the wake
  rule accepts costs a model call, one decision at a time.

## Not chosen

- The MCP SDK's client-credentials provider, or an OAuth client library, as a runner's token
  source. The provider grants only after an app refused a request, asks the realm for the scope the
  app's refusal or metadata names, holds one request in flight and answers an app's 401 with a new
  grant by itself; the libraries keep the token in a plain mapping, count its life on the wall clock
  and are their own client or read the environment. Reopens if one grants ahead of a request against
  a named token endpoint with the configured scope, on a clock handed in, and leaves a 401 to its
  caller.
- Discovery of the token endpoint and RFC 8707's `resource` parameter, which the MCP authorization
  specification asks of a conforming client: the token endpoint and the scope are the host's facts,
  so no answer of an app steers where the secret goes or for which scope, and the realm writes the
  app a scope names into the token's audience. Reopens when a runner must visit an app whose token
  endpoint its host cannot name.
- The implicit skill in the person front, and `serverInfo.name` as its name: SEP-2640 forbids it
  as a server's identity.
- Skill files in `resources/list`: `skills/list` carries the digest and size. Supporting files
  reopen when an app needs one.
- A service between app and gateway: a hop and a second place for keys. Reopens if several apps
  need a budget or policy the gateway cannot hold.
- A capability front that verifies run tokens minted elsewhere: the host's gate authenticates the
  person. Reopens if a component other than the person's agent must call tools.
- A per-turn choice between buffered and streamed rounds, or a delta event beside
  `AssistantTextEvent`. Reopens if a gateway model cannot stream, or an app must tell a round's
  judged text from its pieces before the turn ends.
- The speech service owning the voice loop, a voice service between agent and app, a provider's
  realtime session behind the loop's ports, or a speech adapter in the library: each adds a hop or
  a second rights check. Reopens if the speech service gains a model, several apps need one loop, a
  realtime session can run the app's agent, or every app writes the same adapter.
- Speaking as a tool the model calls: a tool runs only after its round is judged whole. The `speak`
  tool stays for the loop. Reopens if a tool call can run while its round is still written.
- The host holding the sound on its own while the loop writes: two owners of one gate. An ending
  tool for the hold: a tool runs only after its round is judged whole. Reopens if a host must hold
  sound the loop does not know.
- The voice loop reading the member wire's hold (HEARING-30, 31): the loop holds its own answer
  from partial speech, and both share `floor`. Reopens if a member-wire runner moves into the loop
  or the loop drives a member over the wire.
- The voice loop taking a place (HEARING-162): no app seats a second agent beside a loop, so
  nothing would be refused. Reopens when an app does.
- A stated version of the member wire: a second version axis beside MCP's, with a down-converter
  per version. Reopens if a removal or a new variant must reach a reader that cannot move first.
- A one-call record of a tool round, or a host assembling rounds from events: not-run answers
  are never events, so the host would rebuild the backend's rendering. Reopens if a host needs a
  round it did not finish.
- The Messages route for inline tool changes. Reopens when a capability only `/v1/messages` gives
  is named.
- A stop kind for a turn a tool answer ends, or a host closing the stream after the round: a stop
  reads as a failure and carries no usage. The turn ends with a `FinalEvent`.
- A cap in the loop: the person's budget bounds an agent.
- Dropping one line per call at the window's bound: it would rewrite the prompt every call, so the
  window drops whole pairs until a quarter is free.

## Risks and technical debt

- Gateway replies are parsed with plain `json.loads`, while MCP request bodies go through the
  strict reader; a gateway is trusted more than a person's agent, but the paths share no rule.
- An app that stops pulling without closing holds the response open until its next pull.
- The echo rule is a stopgap that judges text alone: it misses an echo mixed with more words and
  drops what a person said when at least half of its longer words are the latest answer's. It goes,
  with `EchoDropped` and its log lines, once a measured room echo or a hearing that stops while
  the agent speaks makes it unneeded.
- An echo the app's audio path leaks holds the voice loop; the app's echo cancellation keeps it out.
- LiteLLM sends a finish reason of its own when a provider's stream ends cleanly without one, so a
  cut round reads as complete; a cut tool round lost its call and its text showed as the answer.
