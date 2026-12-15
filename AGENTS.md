# agents

## Commands

- `uv sync --locked --extra dev`: install the environment; run it before any other command.
- `uv run pytest -q <test module...>`, or `-k <behaviour>`: the tests that prove a change, with no live provider. The full suite and coverage (`-n auto`) run in CI.
- `scripts/run_redis_tests.sh [pytest argument...]`: the tests of `tests/e2e` (two processes, one that waits out a claim) against a throwaway Redis; the default suite skips it. Run it under `probe-run`.
- `uv run ruff check src tests scripts`: lint `src`, `tests` and `scripts`.
- `uv run pyright`: strict type-check of `src`, `scripts` and the test modules `[tool.pyright] include` lists.
- `uvx --from "git+https://github.com/overnightworks/quality@<sha>" quality check`: the gate's local check; `<sha>` is the one `.github/workflows/ci.yml` pins.
- `uv run python scripts/generate_figure_vocabulary.py`: regenerate `src/agents/figure_vocabulary.py` from the figure release pinned in `scripts/figure_vocabulary_pin.toml`; CI requires an empty diff. `--pin <url> <integrity>` raises the pin.
- `uv run python scripts/generate_agents_vocabulary.py`: regenerate `src/agents/agents-vocabulary.json` from `StopOutcome`; CI requires an empty diff.
- `uv run python scripts/generate_member_tool_wire.py`: regenerate `scripts/member-tool-wire.json` from `MEMBER_TOOL_ARGUMENTS`, `MEMBER_TOOL_RESULTS`, `MEMBER_RESOURCE_RECORDS` and `RELAYED_CALL_RECORDS`; CI requires an empty diff.
- `uv build`: build the wheel, after `uv sync`.
- `gh workflow run release.yml -f version=X.Y.Z`: dispatch a release; the pull request before it raises `version`.

## Rules

- The turn's vocabulary has one owner, `agents.turn`; `turn_events` is the in-process event, never a wire format.
- The libraries of the `backend`, `mcp-client`, `mcp-server` and `sharing` extras are imported only in the module that needs them; `.importlinter` keeps them out of the base modules. `pytest`, the `conformance` extra's library, is imported only by `agents.conformance`, which nothing else in `agents` imports.
- `tandem` is imported only by `agents.mcp_server.redis_place_store`, which `agents.mcp_server` does not re-export; no module of `agents` imports `redis`, which tandem brings.
- `src/agents/figure_vocabulary.py`, `src/agents/agents-vocabulary.json` and `scripts/member-tool-wire.json` are generated, never edited; figure owns the gestures and moods in the first.
- Deployment facts (the gateway origin and key file, the sharing list's address) come from the host's `AgentConfig` or `SharingSource`, never from an environment variable or a module default.
- Host obligations (the app's `HandTool`s, the MCP person front's handlers) are ports passed in; the library invents none.
- Tests build their fakes with the builders in `tests/support`, not a second set.
- No host word appears in `src`, `tests` or `docs`; the "Host vocabulary" step in `.github/workflows/ci.yml` holds the list.
- A pull request that breaks a public import path, port or wire meaning carries the `Release notes (breaking):` paragraph `docs/releases.md` defines.
- A tag is never moved; a broken release gets the next patch tag.

## Documents

- `README.md`: read when you need what the library is, how a host installs it and its extras.
- `docs/VISION.md`: read when you judge whether a change belongs in this library at all.
- `docs/ARCHITECTURE.md`: read when you change the client's shape or ask why it is so.
- `docs/calling.md`: read when you build or test an app's way to call an agent to a place and send it off.
- `docs/hearing.md`: read when you build or test an app's way to let an agent hear or see a place.
- `docs/agent-kinds.md`: read when an app adds an agent surface: helper or persona, and who owns a part.
- `docs/connector.md`: read when you change what an app sees: what a host does with the turn, the tools, the person front, the routes or the log.
- `docs/keeping.md`: read when you change what a relayed call may carry or an app keeps.
- `docs/releases.md`: read when you change a release page, the vocabulary asset or the wire's growth.
