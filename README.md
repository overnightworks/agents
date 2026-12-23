# agents

A small client library for apps that run agent turns on a model gateway. An app ships its
agents as Markdown files and declares its tools in code. The client sends each turn to the
app's LiteLLM gateway with the app's own key, runs the tool calls in the app's process and
hands the turn back as typed events. It can also serve the app's tools to a signed-in
person's agent over MCP.

The distribution is `overnightworks-agents`, imported as `agents`.
It is a client only: no service, no provider CLI and no subscription login sit between an app
and its gateway.

## Install

The distribution is not on PyPI. A host pins the git tag:

`overnightworks-agents @ git+https://github.com/overnightworks/agents@v<version>`

The base depends on `pydantic` and `ruamel.yaml` only. Seven extras are optional:

| Extra | Adds | For |
|---|---|---|
| `backend` | `httpx2`, `overnightworks-logline` | `GatewayBackend`, the one backend, and `FakeGateway`, its scripted transport for tests |
| `mcp-server` | `anyio`, the official MCP SDK (`mcp`), `overnightworks-logline` | `agents.mcp_server`, an app's MCP endpoint on revision 2026-07-28 |
| `mcp-client` | `anyio`, `httpx2`, the official MCP SDK (`mcp`), `overnightworks-logline` | `agents.mcp_client`, what a runner sends an app's MCP endpoint, a member session that reads, tools, wakes, member tool calls and skills, and the token an agent account keeps for an app: the client-credentials grant, its renewal and the claims the account reads of itself |
| `conformance` | `mcp-client`, `pytest` | `agents.conformance`, the suite a host runs in its own tests against its own MCP endpoint, and the in-process transport that carries it |
| `redis` | `mcp-server`, `overnightworks-tandem` (which brings `redis`) | `RedisPlaceStore`, the place store and the member leases of an app that runs more than one pod |
| `sharing` | `httpx2` | `agents.sharing_fetch`, the reader that fetches platform's people-sharing list every 5 s from the address `SharingSource` names and keeps the last good list |
| `voice` | `syntok`, `overnightworks-logline` | `agents.voice`, the voice loop: an agent hears a place's lines and answers sentence by sentence, as text |

The `backend`, `mcp-server`, `mcp-client`, `conformance` and `voice` extras name `overnightworks-logline` by version range only, and it is
not on PyPI either: a host using one of them pins it by git tag itself
(`overnightworks-logline @ git+https://github.com/overnightworks/logline@v<version>`, inside the range
the extra declares), calls `logline.configure` once and ignores `overnightworks-*` in its
Dependabot entry. The library writes its steps as logline lines and sends the host's `traceparent`
to its gateway; `docs/connector.md` ("The log") lists them. The `redis` extra names
`overnightworks-tandem` by range only as well, and writes logline lines too: the host pins a tag inside that range itself.

## Use

An app loads an agent file, builds the backend from its `agent` configuration section and
consumes the turn inside `aclosing`:

```python
from contextlib import aclosing
from importlib.resources import files

from agents.agent_file import load_agent
from agents.backend.gateway import GatewayBackend

agent = load_agent(files("my_app") / "agents" / "assistant.md", declarations)

async with GatewayBackend(settings.agent, tools=hand_tools) as backend:
    async with aclosing(backend.run(agent.request(messages), person)) as events:
        async for event in events:
            ...
```

The backend keeps its gateway connections open between turns; leaving the `async with` closes them.

`person` is a `TurnPerson`, always the verified person. A turn that ends short of its answer raises
`TurnStopped`, which says whether it was refused or failed and what that means to a person. The docstrings of `agents.backend`, `agents.turn` and `agents.tools` hold the contract; [docs/connector.md](docs/connector.md) holds what a host does.

## Where to read

| You are | Read |
|---|---|
| deciding whether this fits | [docs/VISION.md](docs/VISION.md): why it exists and what it is not |
| changing the client | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): building blocks, trust, constraints |
| an app author | [docs/connector.md](docs/connector.md): the host contract: the turn, the tools, the member module, the standard path, the marked routes, the host suite, the log |
| an app author adding the control to call an agent | [docs/calling.md](docs/calling.md): the rules every app follows to call and send away an agent |
| an app author letting an agent hear the people at a place | [docs/hearing.md](docs/hearing.md): the rules every app follows when an agent hears people |
| an app author whose tool keeps what an agent's relayed call carries | [docs/keeping.md](docs/keeping.md): what the call may carry, what the app keeps and erases |
| a dependent taking a release | [docs/releases.md](docs/releases.md): what a release page says, how the member wire grows, which side takes a release first |
| an agent working here | [AGENTS.md](AGENTS.md): commands, traps, release rules |

The docstrings own the exact behaviour of each module.

## Licence

MIT - see [LICENSE](LICENSE).
