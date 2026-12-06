# Connector reference

For the developer of an app that runs agent turns through `agents`: the turn an
app starts, the agent files it ships, the tools it declares, the gateway backend, the MCP
person front, the skills it reads and the voice loop. The standard path is that the app serves its member's standing as MCP resources and
announces a change through the standard's subscriptions; [the standard path](#the-standard-path)
says what a host wires and what a runner relies on. Each rule names the test that proves it. The
docstrings of `agent_file`, `tools`, `turn`, `backend` and `mcp_server` are exact where this file is
short; the shape of the client is in [ARCHITECTURE.md](ARCHITECTURE.md).

## The turn

An app runs a turn through `agents.backend.AgentBackend`, installed as
`src/<app>/agent/backend.py` with its tools in `src/<app>/agent/tools.py`.
`backend.run(request, person)` is an async generator of `TurnEvent`s that the app consumes inside
`contextlib.aclosing`; closing it runs the backend's cleanup. The base modules import no HTTP
library; the one implementation, `backend.gateway.GatewayBackend`, needs the `backend` extra.

A host that composes the backend once and holds it types it `agents.backend.HeldAgentBackend`,
the `AgentBackend` that also answers `admission(person)` and closes with `aclose()`; code that
only runs turns takes `AgentBackend`. `GatewayBackend` is both, and a host names it only where it
builds it. `GatewayBackend` is `@final` and derives from the port, so pyright over `src` fails on
a missing or differing member. `model_prices` is on neither port.

`request` is a `TurnRequest` (`agents.agent_file`, frozen): `agent`, `turn`, `roles`,
`tools` (the agent's selected `ToolDeclaration`s), `model`, `max_duration_seconds`,
`max_tool_calls` (`None` exactly when `tools` is empty), `picture_size` (`None` for a text
agent; the `TurnRequest` refuses a `model` that is not `image/…` with a size or not
`text/…` without) and `deferred_tools` (see "Deferred tools and tool rounds" below).
`AgentDefinition.request(messages, *, model=None, appended_system=None,
one_call_per_reply=False)` builds it; `model` overrides the file's model for that run, with a
model of the agent's kind, and `appended_system` follows the file's prompt in the system text,
after a blank line. `one_call_per_reply` (`TurnRequest.one_call_per_reply`, default `False`)
asks for one tool call per model reply; the backend serves the first call of a reply and answers
the rest as not run, as the tool loop describes, and the setting does nothing for an agent
without tools. Every further act then takes one more model round. The request's body is the same
with or without it.
Proved by `tests/test_agent_file.py`: `test_request_carries_the_files_prompt_model_roles_and_tools`,
`test_request_model_is_the_override_when_given`, `test_request_is_frozen`,
`test_request_carries_one_call_per_reply_only_when_asked`; the appended text by
`tests/test_voice_loop.py`: `test_a_spoken_line_that_wakes_sends_one_request_with_prompt_protocol_context_and_the_line`.

**Deferred tools and tool rounds.** `TurnRequest.deferred_tools` (default none) names tools of
`tools` that are sent with `"defer_loading": true`, in the order `tools` has; a tool loads when a
result names it in `ToolOutcome.loads`. The request refuses with `ValueError`, before anything is
sent: a deferred name that is not in `tools`, every tool deferred (a request with no tools is
valid), a recorded round's `loads` name that is not deferred, and a picture request that holds a
`ToolRound`. The backend validates the request again at `run`, so a `model_copy` cannot bypass
these. `Turn.messages` holds `TurnMessage`s and `ToolRound`s. A `ToolRound` is one model reply
that asked for tools: its `text` (or none) and its `RoundCall`s in reply order, each with the
`call_id`, `tool`, `arguments` (the JSON text of the object, as the model spelled it) and the
answer the model was shown (`result`, `is_error`, `image`, `loads`), the calls one call per reply did not run included as errors with the not-run text.
`FinalEvent.tool_rounds` holds every tool round of the turn, images included. A host records the
rounds of every finished turn, because leaving one out breaks the cached prefix at the first round
left out, and replays them as `Turn.messages` before the turn's answer; the next turn then sends
the last request of the one before, byte for byte, as its prefix. A tool that a round loaded stays
in `deferred_tools` when the round is replayed. Replayed rounds do not count against
`max_tool_calls`; only the calls of the turn's own rounds do. A stopped turn has no `FinalEvent`,
so its rounds are not recorded, and replay resumes at the next finished turn. `Turn` refuses a call
id that appears twice across its rounds, and a replayed id that the model reuses ends the round
`failed: provider_error`, detail `malformed_reply`. `call_id` is only non-empty, because the
gateway mints the ids of a turn; a host that writes a round mints ids from `[A-Za-z0-9_-]`, the
form the route accepts. Deferral and references need a gateway model that honours them: the adapter
sends them as they are and does not check the model. A call to a deferred tool that no result
loaded is served like any offered tool. Proved by `tests/test_backend_gateway_rounds.py`.

`person` is a `TurnPerson` (frozen, always a person): `principal` (the verified `(iss, sub)`),
`role` (the app role) and `groups`, an async callable returning the person's groups. Proved by
`tests/test_backend_port.py`: `test_a_turn_person_is_not_constructible_without_a_principal`.

A turn ends short of its answer with one exception, `TurnStopped(kind, code, retry_after_s,
detail)`: `refused` carries a `RejectionCode`, `failed` a `FailureCode`. A cancel reaches the
caller as `CancelledError`. The library never re-runs a turn: a re-run is a new turn that the app
or the person starts, and what the stopped turn already yielded stays shown. A host that re-runs
one by itself knows what its own tools did, and what it did from the events it was given, which
the library cannot know.

`TurnStopped.outcome` is what the stop means to a person, a `StopOutcome` derived from the code and
never stored beside it:

| Code | Outcome | Whether a retry can help |
| --- | --- | --- |
| `refused: not_enabled`, `refused: forbidden` | `not_enabled` | no, until the person's access changes |
| `refused: busy` | `busy` | yes, after `retry_after_s`, or after the app's own fallback when the gateway gave none |
| `refused: budget_spent` | `budget_spent` | no, until the budget changes |
| every `failed` code | `unavailable` | maybe, later, by the person |

`retry_after_s` comes only with `busy`, as the gateway gave it, on `TurnStopped` and on the voice
loop's `DecisionFailed` alike; the outcome never changes it. Proved
by `tests/test_backend_port.py`: `test_every_stop_code_has_exactly_its_outcome`,
`test_the_outcome_table_covers_every_stop_code`,
`test_a_turn_stop_and_a_failed_decision_of_one_code_give_the_same_outcome`,
`test_a_busy_refusal_is_busy_with_or_without_a_wait` and
`test_an_outcome_is_never_given_apart_from_its_code`.

Every release's wheel carries `agents/agents-vocabulary.json`, the values of `StopOutcome` in
declared order, which `scripts/generate_agents_vocabulary.py` writes from the enum. A kit that shows
outcomes pins the wheel by its release url and the sha256 digest GitHub records for the asset, and
reads that one member. Its `version` is the file's shape version: a changed token is a release, a
new set key keeps the version, only a changed shape raises it. CI fails when the file and the code
differ, and the release refuses a wheel whose member differs from the committed file.

`scripts/member-tool-wire.json` is the member-tool wire a person front declares: for each tool of
`MEMBER_TOOL_ARGUMENTS`, the schema of its arguments and of each answer record in
`MEMBER_TOOL_RESULTS`, refusals included, under `resources` the schema of each record a member
resource carries, listed in `MEMBER_RESOURCE_RECORDS`, and under `relayed_call` the schema of
each record in `RELAYED_CALL_RECORDS` (`CallMeta`, `RelayedCallRefused` and `AnswerParties`). `scripts/generate_member_tool_wire.py` writes
it and CI fails when it and the code differ. Every release note ends with a `**Member-tool wire:**`
line, made from the previous release's snapshot by `scripts/member_tool_wire_diff.py`, so a runner
that serves an app reads it there. It says `unchanged`, or names in this order: `changed:` the
tools added, removed or whose arguments or answers differ in anything but a `title` or
`description` keyword (a gained optional property included), after `resources:` the resource
records whose schema differs in anything else, and after `relayed call:` the same of the
`relayed_call` records; `descriptions only:` the tools that differ in those
prose keywords alone, which reach the model but never change what a runner sends or accepts; and
`fields added:` the resource and `relayed_call` records that only gained optional fields. The first part that is
present follows the label in lower case, each later one starts upper case (`descriptions only:` or
`Descriptions only:`, `fields added:` or `Fields added:`) and ends with a period, so a runner's
check matches the labels without regard to case. A name under `descriptions only:` changes no
shape, so a runner's check holds no release on it. The line names
no side: "Rollout order" below owns which side takes a release first, and a release that needs
another order says so there. The guard
compares schemas: a rule across fields or a validator does not show in one, so its author names it.

`AssistantTextEvent` is a piece of the assistant's text, yielded as the gateway streams it, before
its round is judged. Pieces come from every round, including a round that ends in tool calls: its
pieces come before its `ToolCallEvent`s. `FinalEvent.text` is the last round's judged text only, so
when tools ran, the turn's pieces joined need not be `FinalEvent.text`; the last round's pieces
joined are. A turn that ends with `TurnStopped` may have yielded pieces first; nothing withdraws
them. An app that shows only judged text reads `FinalEvent`. Proved by
`tests/test_backend_gateway_stream.py`:
`test_each_text_piece_comes_as_its_own_event_in_order_then_the_joined_answer`,
`test_a_piece_reaches_the_app_while_its_round_is_still_open`,
`test_a_tool_rounds_pieces_come_before_its_calls_which_run_after_it_and_echo_whole` and
`test_a_round_that_streams_text_then_fails_leaves_the_text_shown_and_runs_nothing`.

`FinalEvent.usage` is a `TurnUsage` (`agents.turn`): its non-negative token counts and
`requests`, all summed over every round of the turn. `requests` is a required positive count of the
model requests the turn made: each round counts 1, so a turn with no tool round counts 1 and one
with two tool rounds counts 3. `input_tokens` is everything the model read, cached tokens included;
`cached_input_tokens` is the part read from the provider's cache, `cache_write_tokens` the part
written to it, `output_tokens` what the model wrote. `cache_write_1h_tokens` is the part of the
writes with the one-hour lifetime (default 0, never above `cache_write_tokens`; a `TurnUsage` built
with more is refused) and `cache_write_5m_tokens` the rest, which has the provider's default
lifetime of five minutes. A round's usage is the gateway's last usage
chunk: `prompt_tokens`, `prompt_tokens_details.cached_tokens` (absent: 0),
`prompt_tokens_details.cache_write_tokens` else `cache_creation_input_tokens` else 0, and
`completion_tokens`. The one-hour part is
`prompt_tokens_details.cache_creation_token_details.ephemeral_1h_input_tokens`; no split, or a null
lifetime, counts as none sent, and the total decides the rest: a split short of the total counts
the rest as five minutes, and a split above it keeps the total and the one-hour part as sent. A
one-hour part above the total (a split with no total included), negative or not an integer leaves
the round with no usage, as any other unreadable count does. The usage is read from a chunk with `choices: []`, with `choices` absent or
null, or alongside a choice; a chunk with neither `choices` nor a non-null `usage` fails the round as
a malformed reply. A chunk whose `usage` is null carries no usage: the round's usage is the last
non-null one, and a round with none has no usage. `usage` is `None`, never a partial sum, when
any round sent none or one with a missing, negative or non-integer count, and for a picture turn;
reading usage changes nothing else the turn yields. The library passes the gateway's counts through
unchecked: it does not verify that `cached_input_tokens` is no larger than `input_tokens`.

`FinalEvent.rounds` holds one `RoundUsage` (`agents.turn`) per round of a text turn, in order:
`started_at`, the backend's `now` read as an aware time just before the round's request opened,
held in UTC, and the round's own `usage` (`None` as above). `usage` is their sum, so a host reads the
last round's `input_tokens` and start from `rounds[-1]`. A naive time from `now` fails the turn
with a validation error, and a picture turn has no rounds. A turn that ends with `TurnStopped`
reports none, though its rounds were paid. Proved by
`tests/test_backend_streamed_round.py`:
`test_a_usage_chunk_with_no_choice_gives_the_rounds_usage`,
`test_usage_on_a_chunk_that_carries_a_choice_gives_the_rounds_usage`,
`test_a_usage_chunk_without_choices_gives_the_rounds_usage`,
`test_a_later_chunk_with_null_usage_keeps_the_usage_already_read`,
`test_an_event_that_is_no_chunk_is_malformed_with_no_context` and
`test_unreadable_usage_gives_a_round_with_no_usage_and_the_same_message` and
`test_a_turns_usage_refuses_a_missing_or_non_positive_request_count`,
`test_the_split_of_the_cache_writes_is_read_beside_their_total`,
`test_a_split_the_record_cannot_hold_gives_a_round_with_no_usage`,
`test_a_turns_usage_built_without_the_one_hour_part_has_every_write_at_five_minutes`,
`test_a_turns_usage_refuses_a_one_hour_part_above_its_total_of_writes` and
`test_two_usages_add_up_in_their_total_and_in_their_one_hour_part`; and by
`tests/test_backend_gateway_usage.py`: `test_the_final_event_carries_the_usage_the_gateway_sent`,
`test_a_usage_chunk_without_choices_gives_the_turn_its_usage`,
`test_the_final_events_usage_sums_the_usage_of_every_round`,
`test_the_final_events_usage_counts_one_request_per_round`,
`test_a_turn_whose_round_has_no_readable_usage_ends_with_no_usage_and_the_same_text`,
`test_a_turn_with_a_round_that_has_no_usage_ends_with_no_usage` and
`test_a_turn_that_stops_after_a_paid_round_yields_what_it_yields_without_usage`,
`test_each_round_is_reported_with_the_start_its_request_was_opened_at_and_its_own_usage`,
`test_a_round_without_usage_is_reported_as_such_and_leaves_the_turns_usage_unset`,
`test_a_clock_that_reads_a_naive_time_fails_the_turn_with_no_naive_start` and
`test_a_clock_in_another_zone_gives_the_start_in_utc`.

The app's configuration embeds `agents.config.AgentConfig` as the `agent` section:
`gateway` and `api_group`, none with a default; any other key, a `backend` one included, is refused.
`ChatGateway` is `origin` (scheme, host and optional port; no path, query, fragment or
userinfo), `key_file` and `ca_file`, both absolute paths. `ca_file` is required for HTTPS and
forbidden for HTTP. A missing or malformed value fails loud. Proved by
`tests/test_backend_config.py`: `test_a_missing_host_fact_fails_loud`, `test_a_malformed_section_fails_loud`,
`test_a_malformed_origin_fails_loud`, `test_a_malformed_file_setting_fails_loud`.

### What every app does the same

Every app names the same files: `agent/backend.py` builds the backend, `agent/tools.py` holds
its tools, `agent/mcp.py` its MCP surface, and `agent/settings.py` its `agent` configuration
section. `agent/settings.py` is the one place that imports `agents.config`.

`TurnPerson` is always the verified person, and `principal.iss` is passed exactly as the app
bound it: two spellings of one issuer split one person's budget. `busy` may carry no
`retry_after_s`, so the app needs a defined fallback; a value that varies by app stays the
app's. An app maps only `TurnStopped.outcome` to its wording and keeps `code` and `detail` for its
logs; a person over budget learns that the budget is spent, never an outage.

Tests use a fake `HeldAgentBackend` (or `AgentBackend` where the code under test only runs
turns) that yields `TurnEvent`s and raises `TurnStopped`. A proof through the real entry point
runs `GatewayBackend` on `backend.fake_gateway.FakeGateway`, a scripted transport passed as
`transport=`.

## Agent files

An app declares its agents as Claude Code subagent files, `src/<pkg>/agents/<name>.md`, that
`agents.agent_file.load_agent` reads into an `AgentDefinition`: YAML front matter
(`name`, `description`, `tools`, `model`, `maxDurationSeconds`, `maxToolCalls`, `picture`,
`voice`, plus the extension `appRoles`, exactly `[admin]` or `[admin, user]`) and the Markdown
body as the prompt.

- `model` is a `text/<model>` name for a text agent (lower-case letters, digits, `.` and `-`)
  and `maxDurationSeconds` a positive integer; both are required. Proved by
  `tests/test_agent_file.py`: `test_a_file_without_a_required_key_is_refused_and_names_it`,
  `test_a_model_that_is_not_a_text_gateway_name_is_refused_and_named`.
- `maxToolCalls` is a positive integer, required exactly when `tools` is not empty and refused
  when it is. Proved by `test_a_missing_tool_call_bound_is_refused_when_there_are_tools` and
  `test_a_tool_call_bound_is_refused_when_there_are_no_tools` in the same file.
- `picture: {size: <width>x<height>}` (positive whole numbers, nothing else in the mapping)
  makes a picture agent: its `model` must be an `image/<model>` name, and it selects no `tools`
  and carries no `maxToolCalls`. Proved by
  `test_a_picture_file_that_does_not_fit_a_picture_agent_is_refused_and_named`.
- `voice: {windowBytes: <positive integer>}` (nothing else in the mapping) lets the agent run
  the voice loop and bounds what each of its decisions sends (see *The voice loop*);
  `AgentDefinition.voice_window_bytes` carries it, and a picture agent carries none, neither in
  its file nor in an `AgentDefinition` built by hand. Proved by
  `test_a_voice_agent_carries_its_window_and_any_other_agent_none`,
  `test_a_voice_section_that_is_not_one_positive_window_is_refused_and_named`, the picture
  test above and `test_a_definition_that_breaks_a_file_rule_is_refused_where_it_is_built`.
- A tool the file names must be declared, once. Proved by `test_undeclared_tool_is_refused_and_named`
  and `test_duplicate_tool_in_the_file_is_refused`.
- The file is read strictly: an unknown or duplicate key, malformed front matter, an unquoted
  type mismatch and a name that differs from the file's stem are refused with the file and the
  field named, never the value. Proved by `test_unknown_key_is_refused_and_named`,
  `test_duplicate_key_is_refused_and_named` and
  `test_formatted_traceback_does_not_show_file_values`.
- `offered_to(role)` is a display filter, not the security boundary. Proved by
  `test_offered_to_follows_the_app_roles`.

## The tool contract

`agents.tools.ToolDeclaration` is the one declaration of a tool: name,
description, arguments and a `ToolEffect`, `read_only` or `side_effecting`. The effect is for the
host (the person front reads it for the MCP read-only hint) and never reaches a prompt; it defaults
to side-effecting, because a tool nobody classified must be assumed to change state. Proved by
`test_the_request_carries_only_model_messages_user_stream_options_and_tools_without_the_effect` in
`tests/test_backend_gateway_tools.py`.

**Tool facts.** A declaration may carry `facts: ToolFacts | None`, which says what the tool is; a
tool without facts lists no facts key, and its calls are the same. `ToolFacts` holds:

- `kind`, a `ToolKind`: `at_place` acts at and answers about the place its `place_argument` names;
  `enters_place` takes the member to a place it does not hold and carries no free content;
  `from_arguments` answers from this call's arguments alone; `reads_stored` shows stored items or
  the member's stored state across places;
- `place_argument` and `place_kind`: the argument that holds the place and that place's kind;
- `filled`: the argument a runner must fill for each `FillKind` (`retry_key`, `view_revision`) and
  hide from its model. This release only carries the fact: `GatewayBackend` still sends a tool's
  complete parameters, the filled arguments included;
- `keeps` and `publishes`: whether the tool keeps free content of the call, and whether it
  publishes.

A declaration is refused when its facts name a place or filled argument its schema lacks, when an
`at_place` or `enters_place` tool has no place argument, and when an `enters_place` tool keeps or
publishes. Proved by `tests/test_tools_facts.py`.

`closed_arguments(parameters)` and `is_closed(declaration)` are the one reading of which arguments
carry no free content. An argument is closed when its schema is an enumeration, a single `const`, a
boolean or an integer bounded on both sides, or an `anyOf` of exactly one of these and a null
schema (an optional bounded argument), and it holds at most `CLOSED_VALUES_MAX` (256) values, null
included, so it carries at most 8 bits. The place argument and the filled arguments count as closed. A tool is closed when
its facts say that it neither keeps nor publishes, its root schema forbids every argument it does
not declare (`additionalProperties: false`, no `patternProperties`, no `$ref`) and every declared
argument is closed. A tool without facts has stated neither, so it is not closed. A declared
argument is one named by the root `properties` or by an `anyOf`, `oneOf` or `allOf` alternative,
and one open schema of a name opens that argument. The member client reads the alternatives of a
tool's schema the same way when it decides which arguments a tool declares.
`route_tools` and a strict record already forbid further arguments. Proved by
`test_a_tool_is_closed_by_what_its_facts_and_schema_say`.

A new field of `ToolFacts`, a new `ToolKind` or a new `FillKind` waits for the runner's release
(see "How the member wire grows").

`HandTool` is a declaration with the async handler `(Principal, JsonObject) -> ToolOutcome` that
serves it in the app's own process; `ToolOutcome` is `content`, `is_error`, `image`, which is
`None` unless the tool lets the agent see, and `loads`, the deferred tools the answer loads (none
by default). An answer that loads is references alone: its `content` is blank and it has no error
and no image, and it names each tool once, only tools of the request's `deferred_tools`. The next
round's `tool` message holds one `tool_reference` part per name, in order, and the host gets the
names on `ToolResultEvent.loads`. An answer that breaks these rules is a host defect: the call
ends `failed`, the model reads `Error: The tool failed.` and the turn goes on. The MCP person front answers the same texts, `The tool failed.` and `The tool result was too large to return.` (`agents.turn`), and treats an outcome with `loads` as that failure, since it defers no tool. A `ToolImage` (`agents.turn`, exported by
`agents.tools`) is one JPEG still picture: its bytes, written as canonical standard base64 in JSON,
refused when empty or when they do not start with the JPEG start-of-image marker. JPEG is the one
media type a tool sends, and an outcome without an image is sent as before. Proved by
`tests/test_turn_tool_image.py`. The module exports `Principal` and `JsonObject` too, so an app's
`agent/tools.py` imports only `agents.tools`. `JsonObject` is a `dict[str, JsonValue]` (pydantic's
`JsonValue`), so a handler narrows a nested value with `isinstance` before it reads it. The module
imports neither `mcp_wire` nor anything of the MCP extra (`.importlinter` proves it).

## The gateway backend

`GatewayBackend(config, *, tools=(), transport=None, now=None)` runs a text turn, with the app's
`HandTool`s when the agent selects any, or a picture agent's turn. `now` is the clock that dates
each round's start: it returns an aware time, and the default is the system's UTC time. A tool name given twice
raises `ValueError` at construction; a selected tool with no handler, or whose request
declaration differs from its `HandTool`'s, raises `ValueError` at `run`, before any request.
Proved by `tests/test_backend_gateway_tools.py`: `test_two_tools_with_one_name_are_refused_at_construction`,
`test_a_selected_tool_without_a_handler_raises_before_any_request`,
`test_a_request_declaration_that_differs_from_its_handler_s_raises_before_any_request`.

The backend owns one pooled `httpx2` client, built on its first request and reused across rounds,
pictures and turns, so a later request skips the TCP and TLS handshake. A pooled connection idle
longer than the keep-alive expiry of `agents.http_client` is not reused: the expiry keeps the client
below the shortest idle timeout a common server applies, so a request is not written into a
connection a common server is about to close. The host closes it: `async with GatewayBackend(...)`
or `await backend.aclose()`, the `HeldAgentBackend` member; a `run` after that raises
`RuntimeError`. A pooled connection the gateway closed while idle is dropped before reuse and a
fresh one serves the turn; the client adds no retry, so a close that lands between that check and
the write fails the turn as `provider_unavailable: connection_failed`. After `[DONE]` a round reads
the rest of the reply, up to 1 second and 64 KiB, so the connection can be reused; a longer or
slower tail closes the connection instead and costs the turn at most that second. The pooled client
belongs to the event loop of its first request, so a host drives one backend from one loop
(`asyncio.run` once) and not across several.

**Admission,** in order, before any request: a `person.role` outside `request.roles` is
`refused: forbidden`; `person.groups()` runs once and a refusal it raises reaches the app
unchanged; an `api_group` the person lacks is `refused: not_enabled`. Proved by
`tests/test_backend_gateway.py`: `test_a_role_outside_the_agents_roles_is_forbidden_and_sends_nothing`,
`test_a_group_the_person_lacks_is_not_enabled_and_sends_nothing`,
`test_a_refusal_the_groups_lookup_raises_reaches_the_app_unchanged`,
`test_groups_are_asked_once_per_turn`.

**The key** is read per turn after admission: one printable ASCII line of at most 1024 bytes,
opaque whatever its prefix; any other content is `failed: provider_unavailable`. Proved by
`test_an_unusable_key_file_is_provider_unavailable_and_sends_nothing` and
`test_a_key_with_any_prefix_is_sent_as_it_is`. No log record holds it
(`test_debug_logging_writes_the_key_into_no_record`). However the turn stops, the key and the
reply's text are in none of the frames the gateway path leaves in the `TurnStopped`'s traceback. A
stop the gateway path raises leaves `run` as a fresh exception, raised from a frame holding
neither, with no underlying error in its `__context__` or `__cause__`
(`test_a_stopped_turn_holds_neither_the_key_nor_the_reply_in_any_frame_or_chained_error`). A stop
the host raises, from a handler or the groups lookup, stays the same exception, with the gateway
path's frames (the gateway's own and the tool call's, which holds the model's arguments) cut from its
traceback
(`test_a_handlers_stop_after_a_tool_round_comes_back_the_same_and_holds_no_key_reply_or_arguments`).

**The deadline.** `request.max_duration_seconds` is one deadline around the whole turn, every
round and handler included; past it the turn `failed: limit_exceeded` and a running handler is
cancelled. A stream that stalls ends at the deadline, and an app that pulls the next event after it
gets `failed: limit_exceeded` with no further read. Proved by `tests/test_backend_gateway.py`:
`test_a_transport_that_never_answers_ends_at_the_limit`; in `tests/test_backend_gateway_tools.py`,
`test_a_deadline_during_a_handler_cancels_it_and_ends_the_turn_at_the_limit`; and in
`tests/test_backend_gateway_stream.py`,
`test_a_gateway_that_stalls_after_a_piece_ends_the_turn_at_the_deadline` and
`test_an_app_that_pulls_after_the_deadline_gets_limit_exceeded_and_nothing_more_is_read`.

What the client sends for a text turn, and nothing else:

| Part | Value |
| --- | --- |
| Request | `POST <origin>/v1/chat/completions`, no redirect followed, no cookie stored or sent (the client's jar allows no domain), no proxy variable read; HTTPS trusts `ca_file` alone |
| Headers | `Authorization: Bearer <key>`, `Content-Type: application/json`, and the transport's own defaults; no `x-litellm-*` or `anthropic-*` header |
| Body | exactly `model` (the request's `text/<model>` name), `messages` (the system prompt, then the turn's messages, then the round's calls and results), `user`, `stream` (`true`), `stream_options` (`{"include_usage": true}`, on every round) and, when the agent has tools, `tools` (OpenAI function tools of each declaration's `name`, `description` and `parameters`, and `"defer_loading": true` on each deferred tool); it does not depend on `one_call_per_reply`; no `parallel_tool_calls`, `max_tokens`, `metadata`, `tags`, `fallbacks`, `num_retries`, `mock_response`, `api_key` or cache marker |
| `user` | `"fp-" + sha256(json.dumps([iss, sub], ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()`, 67 characters |

`agents.http_client` owns those rules, no proxy variable, no redirect and no cookie, and the
keep-alive expiry of a pooled connection, and builds the gateway's client; `agents.mcp_client`'s
member session sends its requests to an app on the same client, so the rules hold for a runner's
calls to an app too.

Proved by `tests/test_backend_gateway.py`: `test_the_request_is_one_post_with_the_system_prompt_and_the_messages`,
`test_no_header_beyond_the_transports_own_defaults_is_sent`, `test_no_pinned_absent_field_is_sent`,
`test_the_proxy_environment_is_ignored`
and `test_https_is_trusted_through_the_configured_ca_file_alone`; and by `tests/test_backend_gateway_pooling.py`:
`test_a_redirect_is_not_followed_and_a_cookie_is_not_kept`,
`test_a_cookie_the_gateway_sets_is_not_sent_back_over_a_pooled_connection`,
`test_consecutive_turns_share_one_connection`,
`test_a_connection_the_gateway_closed_while_idle_still_serves_the_next_turn`,
`test_a_connection_idle_past_the_keepalive_expiry_is_not_reused` and
`test_closing_the_backend_ends_its_connection_and_refuses_further_turns`; for the member session,
by `tests/test_mcp_client_session.py`:
`test_the_proxy_variables_of_the_environment_do_not_reroute_a_request`,
`test_a_redirect_is_an_unusable_answer_named_by_its_status_and_not_followed` and
`test_a_cookie_the_app_sets_is_never_sent_back`.

The same values in the same order give the same bytes, and within a turn a round's body begins
with the round before: its `model`, its `tools` and its messages up to that round's last message
are byte-identical. The library sorts nothing, so a host that wants the provider's cache to hit
across turns keeps its tool order and its schemas' key order. Proved by
`tests/test_backend_gateway_usage.py`:
`test_a_second_rounds_body_begins_with_the_first_rounds_model_tools_and_messages`.

The fingerprint's prefix, input and algorithm are one contract across apps: a change splits
every person's budget, so every caller computes it with
`agents.turn.person_fingerprint`. Proved by
`test_the_public_fingerprint_and_the_gateway_user_give_the_documented_vectors`,
`test_a_different_principal_gets_a_different_fingerprint` and
`test_a_fingerprint_is_67_characters_and_the_same_for_one_principal`.

| The gateway answers | The turn ends |
| --- | --- |
| 200, an event stream that ends with `[DONE]` after `finish_reason: stop`, non-empty text of at most `MAX_EVENT_BYTES` | one `AssistantTextEvent` per text piece as it arrives, then `FinalEvent` |
| 200, an event stream that ends with `[DONE]` after `finish_reason: tool_calls`, whole round | the calls run in order (see below), then the next request |
| 200 otherwise (a stream that ends or breaks before `[DONE]`, a `[DONE]` with no finish reason, an event that is no JSON object or no chunk, a line that is no UTF-8, empty text, another `finish_reason`, a lone surrogate, a longer reply, a round that is not whole) | `failed: provider_error`, detail `malformed_reply`; pieces already yielded stand |
| 200, an event stream with an error event (a JSON object with an `error` key), with or without a following `[DONE]` | `failed: provider_unavailable`, detail `gateway_failed`; nothing of the event is kept, its message included |
| 429 | `refused: busy`; `retry_after_s` from the `Retry-After` seconds, at most `MAX_RETRY_AFTER_S`; an HTTP-date or no header gives none |
| 422 whose error `type` is `budget_exceeded` (a spent person or app budget) | `refused: budget_spent`; decided from the status and the checked error type, never the message |
| another 4xx | `failed: provider_unavailable`, detail `gateway_refused`; a 400 or another 4xx reads no body, a 422 reads it within `MAX_EVENT_BYTES` only to find a spent budget |
| 1xx, a 2xx other than 200, 3xx or 5xx (a `Retry-After` is ignored) | `failed: provider_unavailable`, detail `gateway_failed`; no body is read |
| connection refused or reset, or lost while the stream runs, TLS failure, an origin the HTTP library refuses | `failed: provider_unavailable`, detail `connection_failed` |

Proved by `tests/test_backend_gateway.py`: `test_a_text_turn_ends_with_the_answer`,
`test_a_200_that_is_no_complete_text_is_provider_error`,
`test_busy_carries_the_standard_header_seconds_capped_or_none`,
`test_a_refusal_status_is_provider_unavailable_as_gateway_refused`,
`test_a_server_failure_is_provider_unavailable_and_ignores_retry_after`,
`test_a_lost_connection_is_provider_unavailable` and
`test_an_origin_the_http_library_refuses_is_provider_unavailable`; and by `tests/test_backend_gateway_stream.py`:
`test_a_round_that_streams_text_then_fails_leaves_the_text_shown_and_runs_nothing`,
`test_an_error_event_ends_the_turn_as_gateway_failed`,
`test_a_connection_lost_while_the_stream_runs_is_connection_failed` and
`test_a_stopped_turn_holds_no_text_from_the_wire`. A round is complete only at `[DONE]` after
`stop` or `tool_calls`; the client judges what the gateway sends, so a provider stream the
gateway cuts and closes with a finish reason of its own reads as complete. A person or app over budget reads as
`budget_spent`, no outage. `detail` is the reason of the request's line
(`tests/test_backend_gateway_refusal.py` proves `budget_spent`).

### The tool loop

The loop runs in the client, in process, over streamed rounds, each read whole before it is
judged. A round is judged whole before anything runs; its text shows as it streams. Only the
request's tool names are offered and accepted, so a call to any other name, arguments that are
not a JSON object, an empty round, a reply that names one call id twice or a call id used in an
earlier round refuses the round
(`failed: provider_error`) with no handler run. A round that would take the turn past
`max_tool_calls` ends `failed: limit_exceeded` the same way. Proved by
`tests/test_backend_gateway_tools.py`: `test_a_round_that_is_not_whole_runs_nothing_and_shows_nothing`,
`test_a_call_to_a_tool_the_agent_did_not_select_is_refused`,
`test_a_call_id_reused_in_a_later_round_refuses_that_round_after_the_first_call_ran` and
`test_crossing_max_tool_calls_fails_with_limit_exceeded`.

With `one_call_per_reply` on, a reply that carries several calls keeps all of them in its
message (ids are checked for doubles across all of them, in the round's judgement) and serves
only the first. Each other call gets an error result, `not run: one call per reply`, in the
model's messages only, after the served call's result and in reply order; the host sees no event
for it and it does not count against `max_tool_calls`. The model decides again and the turn goes
on. The backend alone holds the rule: the body never asks the provider for it, and the round's
`model_request.ended` line carries `calls_not_run`. Proved by
`tests/test_backend_gateway_one_call.py`.

Each round is rendered once, by the same function for the turn and for a replay: an assistant
message whose `content` is the round's text or `null` and whose `tool_calls` carry each call's
arguments as the text the model sent, then one `tool` message per call in reply order. A loading
answer is the `tool_reference` parts alone.

For each call, in order: `ToolCallEvent`; `await handler(principal, arguments)`; `ToolResultEvent`.
Proved by `test_two_calls_in_one_round_run_in_order_each_between_its_events`. A call, or the next
request, that the deadline has already passed when its turn comes is not started:
`failed: limit_exceeded`
(`test_a_call_event_taken_past_the_deadline_starts_no_handler_and_leaves_no_record`,
`test_a_deadline_that_passed_while_the_app_took_the_result_event_sends_no_next_request`).

A `ToolOutcome(is_error=True)` goes to the model, which reads it as `Error: ` followed by the
content, and the turn goes on (`test_an_error_outcome_reaches_the_model_and_the_turn_goes_on`,
`test_the_model_reads_an_error_outcome_differently_from_a_success_of_the_same_text`). A handler
that raises is a host defect: the client tells the model the call failed and writes its class name
only (`test_a_raising_handler_is_a_failed_call_naming_its_class_only_and_the_model_gets_an_error`).
The one exception is `TurnStopped`: it ends the turn unchanged, with no result event and no
further round (`test_a_handler_that_refuses_the_turn_ends_it_with_that_exception_and_no_further_round`). Task
cancellation reaches the caller unchanged and no later round runs
(`test_cancelling_between_a_call_and_its_result_reaches_the_caller_unchanged`). Per started call
one `tool_call.ended` line is written, as the section "The log" below says. A call
that started may have written, and a cancelled `asyncio.to_thread` write may still finish;
nothing implies it was undone. A blocking tool stays the app's: its handler uses
`asyncio.to_thread`.

A result with an `image` reaches the model in its own role-`tool` message, whose `content` is then
a list: an `image_url` part whose URL is `data:image/jpeg;base64,` followed by the image, then a
`text` part with the text (after `Error: ` for an error) unless the text is blank. Every later
round of the turn sends that message again, image included, so the model can read the picture after
its first answer too; each such round's `input_tokens` count it, since the gateway reports no
separate count. The `ToolResultEvent` carries the same `image`. Proved by
`test_an_image_result_reaches_the_model_as_an_image_part_inside_its_tool_message`,
`test_an_image_with_no_text_is_sent_as_the_image_part_alone`,
`test_an_error_outcome_with_an_image_sends_the_error_text_beside_it` and
`test_every_later_round_of_the_turn_resends_the_image`.

A tool's `content` and `image` reach the model, and so the gateway and the provider the model
names: a tool returns only what that may see.

| Bound | Value | Over it |
| --- | --- | --- |
| One tool result, its text's UTF-8 bytes and its image's bytes together | `MAX_EVENT_BYTES` | the model gets a fixed `is_error` sentence instead of the content and the image; the call stays run; the turn continues |
| One request of a turn, serialised, images as base64 | 4 × `MAX_EVENT_BYTES` | no request is sent; `failed: limit_exceeded` |
| One line, one event's data | 6 × `MAX_EVENT_BYTES` + 64 KiB | `failed: provider_error` |
| One round's text | `MAX_EVENT_BYTES`, judged per piece | `failed: provider_error`; the crossing piece is not shown |
| One assembled round | the request bound | `failed: provider_error`; no handler runs |

Proved by `test_a_tool_result_over_the_event_bound_is_replaced_and_the_call_still_ran`,
`test_repeated_large_results_stop_the_turn_before_a_request_over_the_bound`,
`test_an_image_result_over_the_event_bound_is_replaced_and_the_call_still_ran`,
`test_two_full_size_images_and_a_third_stop_the_turn_before_a_request_over_the_bound`,
`test_a_line_that_never_ends_is_cut_at_the_bound_as_provider_error` and
`test_a_round_past_the_request_bound_runs_no_handler`; the crossing piece by
`test_a_round_that_streams_text_then_fails_leaves_the_text_shown_and_runs_nothing`; the reader's
own bounds by `tests/test_backend_streamed_round.py`.

### A picture agent

A request with a `picture_size` runs after the same admission and under the same one deadline,
as one call: `POST <origin>/v1/images/generations` with a text turn's headers, client and
request bound. The body is exactly `model` (the request's `image/<model>` name), `prompt` (the
agent's prompt, a blank line, the message), `size` and `user` (the fingerprint above, so one
person has one budget in text and pictures); `n` and `response_format` are never sent. A picture
request holds exactly one user message and no tools, refused when the `TurnRequest` is built.
Proved by `tests/test_backend_gateway_pictures.py`: `test_the_call_is_one_post_to_the_images_path_with_the_headers_of_a_text_turn`,
`test_the_body_holds_exactly_model_prompt_size_and_user` and
`test_the_user_is_the_fingerprint_a_text_turn_of_the_same_person_sends`.

The reply holds exactly one `data` entry with `b64_json`. A non-null `url` is refused and never
fetched; `url: null` beside `b64_json` passes. The turn ends with
`FinalEvent(text="", files=(RunFile(name="picture", content=<the bytes>),))` and no
`AssistantTextEvent`. No media type travels: `RunFile` holds none, and the app sniffs the bytes.
Proved by `test_one_picture_ends_the_turn_as_a_file_with_no_other_event`,
`test_a_null_url_beside_the_picture_passes`, `test_a_non_null_url_is_never_fetched` and
`test_a_reply_that_is_not_exactly_one_canonical_picture_is_a_provider_error`.

| Bound or reply | Value | Over it or otherwise |
| --- | --- | --- |
| The HTTP body | `base64_length(MAX_RUN_FILES_BYTES)` plus `MAX_EVENT_BYTES` for the JSON around it | `failed: provider_error`, as a text body over its bound |
| The decoded picture | canonical base64, at most `MAX_RUN_FILES_BYTES` | `failed: provider_error` |
| 429, another status, a connection or read failure, the deadline | | as for a text turn, with the line `picture_request.ended` |

Proved by `test_a_body_one_byte_over_the_read_bound_is_a_provider_error` and
`test_a_picture_one_byte_over_its_decoded_bound_is_a_provider_error`. A vendor's moderation
refusal is a 400 and so reads as `provider_unavailable`; an app shows that it did not create a
picture. Closing the stream cancels the HTTP call, and the vendor may still bill it. Which sizes
exist is the gateway's: the client checks the size's shape only.

An app sets an agent's model with `agent.request(messages, model=name)`; without `model` the
file's model runs. A name of the wrong kind raises `ValueError` before any request
(`test_request_refuses_an_override_of_the_wrong_kind` in `tests/test_agent_file.py`). The
gateway may later withdraw a name an app stored: that turn ends `failed: provider_unavailable`
and the client does not fall back to the file's model.

Every request to the gateway (completions, pictures) carries the host's
`traceparent` through the host's `logline.configure`, and none outside a trace
(`test_a_request_inside_a_trace_carries_the_traces_id`,
`test_a_request_outside_a_trace_carries_no_traceparent`). The client sets no level on the `httpx2`
or `httpcore2` logger: `logline.configure` caps both at WARNING, so a host without it gets the
httpx2 INFO line with the gateway URL and httpcore's DEBUG response headers under its own root
level. The key stays out of the log even under DEBUG, because `httpcore2` prints a request by its
method only (`test_debug_logging_writes_the_key_into_no_record`).

### Model prices

`await backend.model_prices(model)` returns the `ModelPrices` (`agents.turn`) of a model, `model`
being the gateway's name for it (`text/<model>`): `context_window_tokens`, the input, output,
cache-read and five-minute cache-write prices per token (`input_per_token`, `output_per_token`,
`cache_read_per_token`, `cache_write_5m_per_token`), the one-hour cache-write price
(`cache_write_1h_per_token`, `None` where the model has none) and `steps`. A step is a
`PriceStep`: `above_prompt_tokens` and the five prices that hold above that many prompt tokens,
each `None` where the gateway names no price for the step. `steps` is a tuple ordered by threshold,
empty when the model has none. The record reports; a host's pure decision combines it with
`TurnUsage`, and no decision lives in the client. `model_prices` is on neither the `AgentBackend`
nor the `HeldAgentBackend` port.

The call is one `GET /v1/model/info` with the app's key over the pooled client, no query, no person
and no budget, under a deadline of 30 seconds, and it writes one `model_prices_request.ended` line
as a request of a turn does. It reads LiteLLM's answer in `backend/model_prices.py`, the one place of
its key names: the entries whose `model_name` is `model`, `max_input_tokens` and the input, output,
cache-read, five-minute and one-hour write prices of their `model_info`, and a step for each
`<price>_above_<N>k_tokens` key that holds a price (N thousand tokens; other tiers such as
`_batches` are not read). A model's answer has one price record or none:

| Case | Raises |
|---|---|
| the gateway lists no entry named `model` | `ModelPricesError`, reason `model_not_listed` |
| entries of that name that differ in any read value | `ModelPricesError`, reason `entries_differ` |
| a missing (null, absent or 0) input, output, cache-read or five-minute write price | `ModelPricesError`, reason `base_price_missing` |
| a refusal, a failing gateway, a lost connection, an unusable key, the deadline | `TurnStopped`, as for a turn |
| an answer that is not the list of entries, or an entry without its window | `TurnStopped`, `failed: provider_error`, detail `malformed_reply` |

`ModelPricesError` and its reasons (`ModelPricesFailure`) are in `agents.backend.model_prices`. It is
raised from a frame that holds neither the key nor the reply. In a host's
proof, `backend.fake_gateway.model_info(model_entry(name, prices))` is the scripted answer; a price
field named in `unpriced=` is written as the gateway writes a missing one, and a field named in
`absent=` (a price or `context_window_tokens`) has no key. A price that is not a finite number is a
malformed reply. Proved by `tests/test_backend_model_prices.py` and the `model prices` cases of
`tests/test_backend_gateway_request_lines.py`.

### Admission without a turn

`await backend.admission(person)` takes a `TurnPerson` and returns `None` when a turn of that person
would pass the group check, `RejectionCode.NOT_ENABLED` when the person lacks `AgentConfig.api_group`.
A turn and a picture request decide through the same rule. The call awaits `person.groups()` once,
runs no turn, opens no connection, reads no key file and writes no log line, so a missing key is
still reported by a turn and not by this answer; an error `groups()` raises passes through
unchanged. A host asks it where a person must learn before the click whether the gateway would serve
them. It is on the `HeldAgentBackend` port. Proved by the `admission` tests of
`tests/test_backend_gateway.py`.

### The log

The library logs through standard-library loggers named under `agents` and logline's guide
(`overnightworks-logline`, one JSON line per finished step, no content): a host calls
`logline.configure` once at its entry point and gets the lines with the running trace id. Without
`configure` the same records pass through the host's own logging setup. The host pins
`overnightworks-logline` at one tag itself; the `backend` and `mcp-server` extras declare only the
version range. A field never holds a prompt, reply, arguments, key, a handler's message or a
generation; only ids and closed codes.

`tool_call.ended` closes every tool call, with `tool_name`, `duration_ms` and `outcome`; the
gateway client adds `tool_call_id`, the person front has none
(`test_a_valid_result_is_one_ok_line`, `test_a_tool_call_writes_one_ended_line_with_its_outcome_and_the_tool_name`):

| Case | `outcome`, `reason`, level |
|---|---|
| a valid result | `ok`, INFO |
| the handler returns `is_error` | `refused`, `tool_error`, INFO |
| the handler raises | `failed`, `error_type` the class name, WARNING, no traceback |
| the result is over `MAX_EVENT_BYTES` | `refused`, `result_too_large`, INFO |
| a handler's `TurnStopped` refusing the turn (client only) | `refused`, its code, INFO |
| a handler's `TurnStopped` failing the turn (client only) | `failed`, its code as `reason`, WARNING |
| the deadline, the host's close, a client cancelling | `cancelled`, INFO |

The person front writes single lines for what it holds back: `answer.withheld` (`method` from the
served methods, and `tool_name` for an offered tool), `listen_stream.cut`, `tool_offer.failed` and
`resource_lookup.failed` (`method` and `error_type`). The route writes `route_answer.failed`, a
WARNING, with `reason` (`no_status`, `incomplete`, `too_large`, `status`, `not_text`) and `status`
when the app sent one. The inner route request carries the outer trace id under a new span id.

Each request to the gateway writes one line when it ends: `model_request.ended` per round of a
turn, `picture_request.ended` and `model_prices_request.ended`. A line carries `duration_ms`,
`outcome` and the response's `status` once one came; `connect_ms`, the time to open a new
connection (TCP connect, and the TLS handshake where there is one), only on a request that opened
one, whether or not a response came, never on a reused connection or a failed connect; a round's line also carries `first_output_ms`
at its first text piece and `input_tokens`, `output_tokens`, `cached_input_tokens`,
`cache_write_tokens` and `cache_write_1h_tokens` when the gateway sent a usage; a round that asked
for calls under `one_call_per_reply` also carries `calls_not_run`, the number of its calls left
unserved (0 or more). The `reason` is the stop's detail, or its code
when it has none; a failed line is a WARNING, because the turn reports the stop itself
(`tests/test_backend_gateway_request_lines.py`):

| Case | `outcome`, `reason`, level |
|---|---|
| answered 200 and read whole | `ok`, INFO |
| 429 | `refused`, `busy`, INFO |
| 422 with the `budget_exceeded` error type | `refused`, `budget_spent`, INFO |
| another 4xx | `failed`, `gateway_refused`, with the `status` |
| 5xx, or an error event in a 200 stream | `failed`, `gateway_failed` |
| a reply that is no round or picture, or a round that is not whole (a name not offered, an empty call id, a call id named twice or used in an earlier round, a replayed round's included, or a call id or text that is no valid Unicode) | `failed`, `malformed_reply` |
| a connection refused or lost | `failed`, `connection_failed`, with no `status` unless one came before |
| the turn's deadline | `failed`, `limit_exceeded` |
| the host's close | `cancelled` |

The place store and the listen record write one `<noun>.ended` line per call of the
store, with `duration_ms` and `outcome`; a call that fails is `failed` with `error_type`, the class
of the failure. A failed call adds `cause_type`: the type of the innermost cause a `PlaceStoreError`
stands for, such as the lost connection or the refusal the store library met.
No line carries a URI, a generation or content:

| Line | Fields beside the timer's |
|---|---|
| `place_publish.ended` | `signal_kind` (`resource` or `tools`) |
| `listen_acknowledgement.ended` | `uri_count`, `turned_count` |
| `listen_end.ended` | none; a failed end or one past its cap is `failed`, WARNING |
| `listening_lookup.ended`, `listeners_lookup.ended` | `principal_count` on the second |

The lease writes no timed line of its own: tandem's `lease_renewal.ended`, `lease_state_read.ended` and `lease_roster_read.ended` time each renew and read, each with `lease_family`, `outcome` and, on failure, `error_type`.

State changes and background runs write their own lines, carrying `sub` where they name a person:

| Line | When |
|---|---|
| `listening.opened` | once for each URI an acknowledgement turned to yes, written by the pod that took it |
| `listening.lapsed` | once for each URI a lapse turned to no, written by the pod that claimed the lapse |
| `member_lease.opened` | a renewal started a lease |
| `member_lease.lapsed` | a lapse is handed to `lease_ended`; it may repeat as the handover may |
| `listen_lapse_service.stopped` | the listen lapse service ended on an exception that is no failure of the store, ERROR, `error_type` and the traceback; it is not restarted and the front turns dead |
| `place_subscription.renewed` | a later confirmation of the subscription, with `stream_count` |
| `place_subscription.failed` | the subscription failed for good, ERROR, `error_type` of its cause |
| `place_signal.refused` | a payload on the channel that is no address: `reason` `not_an_address` and `character_count`, INFO |
| `host_callback.failed` | `listening_changed` or `listening_resynced` raised: `callback` and `error_type`, ERROR |
| `lease_lapse_service.stopped` | the lease lapse service ended on an exception, ERROR (a store error that escapes `serve_lapses` ends it too, though a store rides those out), `error_type` and the traceback; it is not restarted and `MemberLeases.dead` turns true |
| tandem's `lapse_round.ended` (LOG-11), `deadline_round.ended` (LOG-29) and `deadline_handling.ended` (LOG-28) | what the two lapse services write while they serve: a round that claimed a lapse or failed on the store, and each handling, with tandem's `deadline_kind` `listen` for the listen record. An outage or a refusal of the store is ridden out and told there, never by a line of agents' |

## The person front

`agents.mcp_server.McpPersonFront(tools, *, resolve_person, admitted=None)` is the MCP endpoint of
an app for the agent of one signed-in person. It serves MCP revision 2026-07-28 on the official
SDK and nothing older: there is no `initialize` handshake and no legacy path. `server/discover`,
`tools/list` and `tools/call` are POST only and answered in `application/json`. It is an ASGI 3 app
the host registers as the exact route `MCP_ENDPOINT_PATH` (in `agents.mcp_wire`),
never a `Mount`, which redirects `/mcp` to `/mcp/`, and behind the middleware that admits the
caller: the host's gate answers every 401 and 403 before routing, so the front answers no challenge.
The host enters `async with front.running():` once in its own lifespan, the one thing the SDK's
session manager needs and, with `ResourceChanges`, the place store's subscription; a request
outside it raises `RuntimeError`. The front runs on `asyncio`:
the allowance timer of a listen uses the running loop, which `anyio` alone does not offer. Proved by
`tests/test_mcp_server_person.py`:
`test_an_exact_starlette_route_serves_discovery_list_and_call_without_a_redirect`,
`test_a_request_outside_running_fails_loud`.

`resolve_person` is a port, `Callable[[Scope], Principal | Caller]`, and the front's one seam to the
host's authentication: the client imports no authentication library. A `Caller(principal,
agent_account)` also says whether the verified token is an agent account of the realm; the host's
gate sets `agent_account` when the token's `groups` claim holds the realm's agent group. Only an
agent account reads a record's party fields ([the party fields](#the-party-fields)), and a bare
`Principal` is a caller that is none. The front calls it first on
every request, before it reads the body. Its failure propagates to the host: no tool runs and the
front writes no answer, because a front reached without the gate's admission is a host defect. A
result that is neither a `Principal` nor a `Caller` of one raises `TypeError` the same way, as does
a `Caller` whose `agent_account` is not a bool. Proved by
`test_a_resolver_failure_reaches_the_host_before_the_origin_check_and_the_body` and
`test_a_resolver_result_that_is_not_a_person_reaches_the_host_before_the_body`.

`admitted` is an optional hook, `AdmittedCall = Callable[[Caller, Scope], Awaitable[None]]`
(exported by `agents.mcp_server`), for the async step the synchronous `resolve_person` cannot take:
an app renews the member's lease in it ([the lease](#the-lease)). The front awaits it once
for each request it dispatches, with the resolved `Caller` and the scope the front was called
with, after its own refusals (an `Origin`, a method but POST, a body past `MAX_EVENT_BYTES`, a
parse error, a request outside the served revision) and before anything is dispatched, so it runs
for a tool call, a listing, a read and the opening of a listen, and for a request the SDK then
refuses. It never runs while the front is dead, when `resolve_person` fails or outside `running()`.
A `PlaceStoreError` from it answers an empty 503 and dispatches nothing, a listen included; any
other exception propagates to the host, as a resolver failure does, and the front writes no line
of its own for either. Proved by `tests/test_mcp_server_admitted.py`.

A tool is `PersonTool(declaration, handler)`; the handler is
`PersonToolHandler = Callable[[PersonRequest, JsonObject], Awaitable[ToolOutcome]]`, and
`PersonRequest(caller, scope, call)` carries the request's `Caller` (its `principal` and
whether it is an `agent_account`, read as `request.caller`), the request's ASGI scope and, for a
call the guard passed, its `CallMeta` ([keeping from a relayed call](#keeping-from-a-relayed-call)); the scope holds the bearer, `Host` and client address a handler replays.
A handler tells whom its answer to such a call showed with `tell_answer_parties(request.scope, AnswerParties(audience, present))`
([KEEP-18](#keeping-from-a-relayed-call)); `agents.mcp_server` exports it with `relayed_call`. A name given twice raises
`ValueError` at construction. Proved by `test_a_call_hands_the_handler_the_resolved_person_and_the_request_scope`,
`test_a_call_hands_the_handler_the_caller_the_resolver_answered`, `test_concurrent_calls_each_get_the_person_and_the_scope_of_their_own_request` and
`test_two_tools_of_one_name_are_refused_at_construction`. An outcome answers one `text` content
block with its `content` and, with an `image`, an `image` content block after it, `mimeType`
`image/jpeg` and the image as base64 `data`; a text that is blank or only whitespace beside an
image is left out and the `image` block answers alone. A result whose text's UTF-8 bytes and
image's bytes together pass `MAX_EVENT_BYTES` answers the one `isError` text block `the tool result was too
large`, as the gateway backend does. Proved by
`test_the_sdk_client_gets_an_image_result_as_an_image_block_after_its_text`,
`test_the_sdk_client_gets_an_image_alone_when_its_text_is_blank` and
`test_an_image_result_over_the_event_bound_is_replaced_by_a_fixed_error`.

Resources and subscriptions, the standard's way for an agent to learn what changed, are one
more port and one more object on the front: see [the standard path](#the-standard-path). An app
serves no place window to a member who holds no seat at the place (an invited member is none),
because the front reads that absence as `not_held` (KEEP-5).

**Skills.** `McpPersonFront(..., skills=[...])` serves the app's own skills, each a `SkillFile` from
`load_skill(directory)` (`agents.skills`), so an agent can read the app's rules when it arrives. A
skill is one directory named for the skill that holds one `SKILL.md`; a second file beside it, a
name other than the directory's and front matter that is not JSON (a YAML date or alias) are
refused with a `SkillFileError` naming the file and the field. `metadata.tools` names the tools the
skill uses, `metadata.load: on-request` marks them as loaded on request (see
[Reading an app's skills](#reading-an-apps-skills)), and `allowed-tools` is kept in the front matter and ignored
(`test_an_apps_skill_directory_loads_as_the_entry_its_front_lists_and_the_bytes_it_serves`); the
refusals are proved by `test_a_skill_file_breaking_a_rule_is_refused_naming_the_file_and_the_field`.
The front declares
`io.modelcontextprotocol/skills` and resources, whether or not it has a resources port, answers
`skills/list` (every skill, one page, in the order given) and `skills/get` (`-32602` for a uri that
is no skill's `SKILL.md`), and serves each `SKILL.md` as `text/markdown` on `resources/read`; every
answer says `ttlMs` 0 and `cacheScope` private. The files are not in `resources/list`: a client
learns them from `skills/list`. Construction raises `ValueError` for two skills of one name and for
a skill whose `metadata.tools` names a tool the front does not serve; `offered_tools` never filters
a skill. A front with skills and no resources port lists no resource and answers `-32602` for an
unknown `resources/read` uri, where a front with neither skills nor port has no handler and answers
`-32601`
(`test_a_front_with_skills_and_no_port_lists_no_resource_and_refuses_an_unknown_one`). A front
without skills declares no extension and serves neither method. Proved by
`test_the_sdk_client_lists_the_skills_the_front_serves`,
`test_discovery_declares_the_skills_extension_and_resources`,
`test_the_skill_file_is_read_as_markdown_with_or_without_a_resources_port`,
`test_a_uri_that_is_no_served_skill_file_is_invalid_params_without_echoing_it`,
`test_two_skills_of_one_name_are_refused_at_construction`,
`test_a_skill_naming_a_tool_the_front_does_not_serve_is_refused_at_construction` and
`test_a_front_without_skills_declares_no_extension_and_serves_neither_method`;
`test_the_reader_lists_then_reads_each_skill_the_real_front_serves` runs
[`MemberSession`'s reader](#reading-an-apps-skills) against it. The front serves single-file
skills; a `SKILL.md` over the turn's event bound (`MAX_EVENT_BYTES`) fails at the runner's loader.

A thin ASGI shell stands before the SDK and keeps this order. A request with an `Origin` header is
403 (its clients are agents, which send none), anything but `POST` is 405 with `Allow: POST`, a
body over `MAX_EVENT_BYTES` is 413, and a body with a repeated member, `NaN`, `Infinity` or a
number that overflows is refused before dispatch with the JSON-RPC parse error. Every request that
is not explicitly revision 2026-07-28, an absent or older `MCP-Protocol-Version` and `initialize`
included, gets `-32022` naming the served version. Proved by
`test_a_request_carrying_an_origin_of_any_value_is_forbidden_and_runs_nothing`,
`test_anything_but_post_is_method_not_allowed_with_the_allowed_method_named`,
`test_a_body_one_byte_over_the_bound_is_too_large_and_runs_nothing`,
`test_a_body_with_a_repeated_member_or_a_non_json_number_is_refused_before_dispatch` and
`test_anything_but_a_request_at_the_served_revision_is_refused_naming_it`. `tools/list` offers every
tool, or with `offered_tools` only the tools of the moment ([the tools of the
moment](#the-standard-path)), in declaration order, because rights are the route's, each with
`annotations.readOnlyHint` true for a `READ_ONLY` tool and absent otherwise
(`test_tools_list_shows_every_tool_with_the_read_only_hint_only_on_a_read_only_one` and
`test_tools_list_answers_only_the_offered_tools_in_declaration_order_per_member`). A tool that
declares facts lists them in its `_meta` under `agents.mcp_wire.TOOL_FACTS_META_KEY`, the
library's own key prefix `io.github.overnightworks.agents/` followed by `facts`; a tool without
facts has no such key, and a client that does not know it ignores it
(`test_the_facts_a_tool_lists_are_the_facts_it_is_declared_with`).
The SDK answers the rest of the protocol (`Mcp-Method` mismatch `-32020`, missing `_meta` `-32602`,
unknown method 404): `test_the_sdk_ladder_answers_a_malformed_request_with_its_standard_error`.

A handler that raises, or returns an outcome that cannot be written, answers a failed tool
result with one fixed text; its `tool_call.ended` line names the tool and the exception's class,
and nothing of its message reaches the wire or the log
(`test_two_tools_failing_differently_answer_one_failed_result_without_their_messages`,
`test_an_outcome_that_cannot_be_written_answers_the_failed_result_and_leaks_nothing`). An answer
that carries the signature of the request's own bearer is replaced by an empty 500
(`test_a_result_carrying_the_request_bearer_is_withheld_and_the_log_names_no_caller_text`).

The front sets no level on any logger: the SDK's server loggers follow the host's logging setup
(`logline.configure` caps the `mcp` tree at WARNING), and
`test_running_leaves_the_level_of_every_sdk_logger_as_the_host_set_it` proves it. The front's own logger names only
the tool and the exception's class
(`test_no_credential_marker_reaches_any_log_under_debug_or_normal_logging`).

## The member client

`agents.mcp_client` (the `mcp-client` extra) is what a runner sends an app's member endpoint, the
counterpart of [the person front](#the-person-front). `open_member_session(url, bearer, *,
on_argument_left_out=None, transport=None, stream_seconds=READ_SECONDS)` opens one SDK session at
the app's protocol revision and yields a `MemberSession`:

- reads: `read_standing`, `read_place`, `read_view` (`None` for a place the app shows the member no
  more) and `read_discovery` (the app's instructions and whether it declares skills; no request);
- tools: `declared_tools`, which refuses a listing with a declaration that fails validation or a
  name given twice as `UnusableAnswer(invalid_answer)` and keeps nothing from it, and returns each
  tool's facts as listed, or `None` for a tool that lists none (facts that fail validation are such
  a declaration, so the whole listing fails; see "How the member wire grows"), `kept_tools`,
  `tools_notices` and `invoke(name, arguments, *, meta=None)`, whose
  `ToolOutcome` holds the one picture an app answers with, its representation free of any byte. A
  name the app never declared is no outcome: `invoke` raises `StatusFailure` with status 400. A
  declared tool outside the app's current offer returns an error `ToolOutcome`, so a runner that
  keeps a tool list handles both;
- `listen()`, an async context manager whose entry returns once the app acknowledged the stream with
  `STANDING_URI` honored, else it raises `UnusableAnswer(listen_not_honored)`. It yields
  `ResourceWake(uri)` and `ToolsWake()` in the order the app sent them. A tools notice moves the
  list counter, drops the kept list and counts in `tools_notices()`; the stream, its
  acknowledgement and the body share one deadline;
- the member tool calls: `accept`, `decline`, `speak`, `continue_speaking`, `stop_speaking` and
  `set_turn_state`. An error answer is a value: a refusal of the library's record. Only `accept`
  and `decline` answer `UnrecognisedRefusal` for text that is none (`decline` also answers
  `Delivery.NOT_SERVED` for an app that lists no tool to decline with, and `continue_speaking` with
  `finish` for an app whose tool declares no `finish`); the other four raise
  `UnusableAnswer` for an error answer that is no refusal of the library's record or no JSON, as
  they do for any answer that is no record of the tool;
- skills: `list_skills(cursor, listed=0)` and `get_skill(uri)`, over the requests of
  [Reading an app's skills](#reading-an-apps-skills).

The client writes no log line and decides nothing. An optional argument the app's tool does not
declare (accept's `figure`, `voices`, `looks`, `looks[].room` and `keep_days`, speak's `style`, `interrupted` and
`keeps_queue` and `told_changes`, continue_speaking's and stop_speaking's `told_changes`,
set_turn_state's `thinking`) is left out of the call, and `on_argument_left_out` is
told once per session of each `ArgumentLeftOut(tool, argument)`; a required argument is never
dropped. A `speak` with `keeps_queue` and a `continue_speaking` with `finish` list the app's tools
first when the session has no list: the first leaves `keeps_queue` out of an app whose `speak`
declares none, so the queue answers `stopped`, and a `keeps_queue` or `told_changes` without
`interrupted` raises `ValueError` before anything is sent, against every app; a call with only
`told_changes` lists nothing first; the second sends nothing to an app whose
`continue_speaking` declares no `finish` and answers `Delivery.NOT_SERVED`.

**A relayed call.** `invoke`, `speak` and `continue_speaking` take `meta=`, a `CallMeta` that the
client sends in the call's `_meta` under `CALL_META_KEY`; `accept`, `decline`, `stop_speaking`,
`set_turn_state`, `gesture` and `set_framing` take none. A runner that sends one reads
[the person front's guard](#keeping-from-a-relayed-call) back as values, never as an exception:

- `Relayed(answer, guarded, parties)` holds only an answer the app sent: the `ToolOutcome` of `invoke`, the
  `SpeakAnswer` or `SpeakRefusal` of `speak`, the `ContinueSpeakingRefusal` or `None` of
  `continue_speaking`. A refusal of the tool itself stays its own inside `Relayed`, and
  `continue_speaking`'s `Delivery.NOT_SERVED`, which sends nothing, stays outside it whatever the
  meta. `guarded` is true when the front compared the call's `told_present` with the people at its
  place, and false when it could not (the window states no `present`, the tool acts at no place, or
  the front takes no meta for the tool, [KEEP-11](#keeping-from-a-relayed-call), and the handler
  is handed no call). A mark that is neither absent nor true is `UnusableAnswer(invalid_answer)`.
  `parties` is the `AnswerParties` the app told of its answer, read from the result's `_meta` under
  `ANSWER_PARTIES_META_KEY`: `None` when the app told none, which a runner reads as unknown, and
  `UnusableAnswer(invalid_answer)` when the value breaks the party rules. `audience` is whom the
  app gave the answer to and `present` who was present with them: for an answer that shows a
  stored item, its narrow and its wide set (the listener view and the audience of an answer that
  shows the item read the narrow set alone, and that answer's present is the wide set); for a
  place's state, whom the app shows that state to and the window's `present`. An app tells its
  parties on every answer that passed the guard and tells empty sets when the answer shows no
  person, because a runner reads their absence as unknown; `AnswerParties` accepts empty sets. A
  call without a meta never reads the key.
- The front's refusal is a `RelayedCallRefusal`: `people_missing`, `audience_changed`, `not_held`,
  `not_an_agent_account` or `another_issuer`. The app's handler never ran. An app tool's own error
  text that is exactly such a refusal reads as the front's.
- Without `meta`, each answers as it always did and the app's handler is handed no call.

A client that relays a call fills both sets by their meaning: `listeners` are the people its output
reaches and `concerned` every other realm person whose words its request holds, so an agent working
for its owner alone names its owner as listener. `told_present` is the place's `present` at the
caller's latest read of its window.

The client sends the meta wherever the runner passes it and checks no capability of the front. A
front whose host resolves a bare `Principal` refuses `not_an_agent_account` every call it guards,
so each host resolves a `Caller` before a runner sends it a `CallMeta`; a tool the front leaves
alone ([KEEP-11](#keeping-from-a-relayed-call)) answers `Relayed(answer, guarded=False)` on such a
host too.

At DEBUG the MCP SDK's own client trace logs each request it sends whole, so a relayed call's
`CallMeta` puts its `listeners` and `concerned` person ids on that trace. Measured with the SDK and
HTTP library this release pins, the trace holds no answer: the answer's `_meta`, `ANSWER_PARTIES_META_KEY`
and its sets are in no log record of the client or the served front, while the library's own lines
and exception texts carry none either. A host's DEBUG logger is its deliberate setting, and the
library never changes its levels.

**What leaves a session.** A `CallFailure` (`StatusFailure`, `Unreachable` or `UnusableAnswer` of
`agents.member_outcomes`), `asyncio.CancelledError`, a defect, and anyio's late-answer errors
(`BrokenResourceError`, `ClosedResourceError`) after a cancellation nobody requested. Several
leaves leave as one `ExceptionGroup`; what the caller's own body raised stays among them as it was,
its cause kept. A task cancelled while the session discovers, runs a call or closes ends as the
cancellation. A transport failure of a call, such as a request the app leaves unanswered for
`stream_seconds`, reaches the call as a bare `CancelledError`; the `Unreachable` is raised when the
session ends.

**The HTTP policy** is the gateway's (`agents.http_client`): no proxy variable, no redirect, no
cookie, and the keep-alive expiry of a pooled connection. `bearer` is read once for each call, so a
renewed token reaches the next call; a bearer that is no header value (empty, holding a space, or
holding a control character such as a newline) fails the call before its request is sent with a
`ValueError` that names no bearer. The trace headers of the caller's trace travel with every
request. An app's member half must not rely on the sticky cookie of a router in front of several
pods: the client keeps none, so each request may reach another pod.

**Bounds.** `stream_seconds` is the read time of one HTTP answer: it bounds idle time, not a whole
call, so a caller that wants a total bound wraps the call; `listen` is the exception, whose
`stream_seconds` is a total deadline that cuts a stream even while it wakes. A request whose
complete JSON answer names another request ends as `Unreachable`; the SDK would drop that answer and
leave the request waiting; a stream reconnect inside a call that the app answers with JSON ends the
call as `Unreachable`. A 200 answer that is no JSON-RPC carries the SDK's local parse codes
`jsonrpc_-32600` or `jsonrpc_-32700`. On a 3xx the SDK writes one ERROR line, `Unexpected content
type: `, with no information of the app; the client leaves it, since silencing it would mean
changing a host's logger levels, which a library never touches. No bearer is in any representation,
message or log line of the client; the HTTP library's own trace of response headers shows what an
app echoes, and an app that echoes the bearer into a 200 body that is no JSON-RPC finds it in the
SDK's `mcp.client.streamable_http` ERROR record, which quotes a short body whole and cuts a long one
in the middle, and in the answer's exception chain, in the suppressed `__context__` and not in the
default traceback.

## The host suite

`agents.conformance` (the `conformance` extra) is the proof an app runs against its own MCP
endpoint. It drives the endpoint through the member client, in process, as a runner reaches it, and
cites the rule IDs of [hearing.md](hearing.md) each scenario proves. Nothing loads it by itself:
pytest collects tests from a host's own files only, so a host opts in with one module and a fixture
that yields its `PlaceHost`:

```python
from agents.conformance import PlaceScenarios


class TestPlaceConformance(PlaceScenarios): ...
```

- **What the host supplies.** The `place_host` fixture yields a `PlaceHost`. Through `EndpointHost`
  it hands the suite the app's whole ASGI app, the URL its gate accepts, an agent account with a
  token, and the blocking portal whose loop runs the app's lifespan, on the asyncio backend. Its
  other members move the place as the people would: open a place, invite and send the agent away,
  seat and unseat a person, cut the delivery to a seated party, seat the opener's own agent and
  prepare a call of an `at_place` tool, which declares whether its answer shows the place's state
  (`shows_place`). Each member's docstring states the host's duty. A subclass raises
  `wake_within_seconds`, the bound on a wake the host owes the member. A keeping app's `keep_host`
  fixture yields a `KeepHost`: through `EndpointHost` the same endpoint, and the people the keeping
  scenarios tell and erase.
- **The relayed call's meta.** The suite tells each relayed call from its latest read of the
  window, as a runner does: `told_present` is that read's `present`, `listeners` are the people in
  it and `concerned` is empty. The keeping scenarios tell the opener as the only listener and the
  host's `bystander()` as the only person in `concerned`, and name no person the host did not name
  or the window did not serve. A relayed call passes when the front answers it with a `Relayed`,
  whatever its tool's outcome inside.
- **The member session.** `open_portal_session(app, portal, url, bearer, *,
  wake_within_seconds)` yields the `PortalSession` the scenarios use: the member client driven from
  the test's thread, with `accept`, `window`, `view`, `invoke`, `relay`, `list_skills`,
  `get_skill` and `listening()`, whose `PortalWakes` wait for a window or the next wake, a tools
  notice included. A host's other member tests open it too, with their own bearers and no place
  port.
- **Why the scenarios are synchronous.** A host serves its app in a test client whose portal runs
  the lifespan, so its stores, its front's `running()` and its place subscriptions live on that
  loop, and its person moves are synchronous calls. The suite runs its member sessions on that
  portal and leaves the host's other tests as they are.
- **The transport.** `InProcessTransport` carries each request to the app as a task of the session's
  task group. `httpx2.ASGITransport` collects a whole response before it returns it, so a listen
  would never answer; this transport returns once the app has started its response and yields each
  body chunk in the order and with the bounds of the app's `send`. Closing the response reaches the
  app as `http.disconnect`. The scope carries no lifespan state.
- **The bound on parties.** A scenario adds at most one party of its own, seated or watching, beside
  the opener, the agent and the parties the host's preparation seats, so it asks no more than the
  host's place admits.
- **What the suite cannot see.** A path the port does not model, so a host that stamps right on the
  paths the suite drives and wrong elsewhere passes, and intent. The transport does not name an app
  that ends before it starts a response.

`PlaceScenarios` proves:

- that a join and a leave move the window's `present` and wake the member, and that an entry
  written before a join lists the joiner in neither `audience` nor `present` (HEARING-34 to
  HEARING-36);
- that two stays have two window `generation`s (HEARING-37);
- that the entry a relayed call wrote carries `by`, `audience`, `present` and its `origin`
  (HEARING-34, HEARING-35, HEARING-147, HEARING-155);
- that a seat whose delivery is cut stays in the window's `present` and the view's `audience` and
  is left out of a line's `audience` (HEARING-34, HEARING-35, HEARING-146, HEARING-150);
- that a call told before a join is refused `audience_changed`, and that the answer to the call told
  after it tells the parties its call declares (HEARING-36, HEARING-149, HEARING-153,
  HEARING-154);
- that only the realm's agent accounts read the party fields and relay a call (HEARING-148,
  HEARING-151).

A host proves the `shows_place` branch its own call has; the other branch is a gap on its item.

`KeepHost` is what a keeping app supplies: the opener of a place the agent is seated at
(`seated_place`), a `bystander()` of the agent's issuer who sits at no place, a `keep_call` of the
app's tool that keeps, and `erase(person, *, dry_run)`, the app's people erase through its own
route, which returns the sums of the counts of the body's `kinds` and `affects_others` as `Erased`
and raises unless the route answers `200`. The suite accepts no invitation for it. `KeepScenarios`
proves, from the dry-run counts alone and never from a read of the item:

- that a keeping call whose meta lacks `concerned`, or `listeners`, is refused `people_missing` and
  keeps nothing (KEEP-25);
- that the people erase of a listener, of a person in `concerned` alone and of the agent's account
  each deletes the item a passed keeping call wrote, for the other holders too, and that a second
  erase of the same subject reads zero (KEEP-21, KEEP-26, KEEP-27, KEEP-28).

`KeepScenarios` proves the item itself; what derives from it and the trash are outside it.

## Reading an app's skills

`agents.skills` reads an app's skills as SEP-2640 (the MCP skills extension, Final) defines them,
so a runner needs no parser of its own. An app declares them with the
`io.modelcontextprotocol/skills` extension (`SKILLS_EXTENSION`) in its discover answer and serves
`skills/list` and `skills/get` (`SKILLS_LIST_METHOD`, `SKILLS_GET_METHOD`). The reader does no
I/O (`load_skill` reads an app's directory, under [the person front](#the-person-front)) and
holds the params of both requests (`SkillsListParams` with an optional `cursor`,
`SkillsGetParams` with a `uri`) beside the results. With the `mcp-client` extra the runner calls
`MemberSession.list_skills(cursor, listed)`, one page as a `SkillListing`, and
`get_skill(uri)`, the `Skill` whose file proves to be what the entry promised, and writes no
`Request` subclass of its own ([The member client](#the-member-client)). A page that breaks a rule
is an `UnusableAnswer` whose `entry` is the index of the entry, counting the `listed` entries of
the pages before. The implicit skill of an app that declares no skills stays the runner's, built
from `read_discovery()` and `declared_tools()`. Paging is the runner's: it passes `next_cursor`
back until it is absent
(`test_a_listing_is_read_page_by_page_in_the_apps_order`).

**What a listing must hold.** A listing validates with unknown keys ignored at every level
(`ttlMs`, `cacheScope`, `_meta`, `resultType`), and SEP's own examples pass
(`test_the_published_listing_validates_and_keeps_each_entrys_frontmatter`,
`test_the_published_answer_validates`, `test_an_entry_at_a_github_uri_validates`,
`test_unknown_keys_at_every_level_are_ignored_and_the_next_cursor_is_kept`). `next_cursor` is the
result's `nextCursor`: a runner passes it back until it is absent, since "an entry is atomic". An
entry that breaks a rule fails the listing whole, and the error's location names the entry
(`test_an_entry_breaking_a_rule_fails_the_whole_listing_naming_the_entry`): the Agent Skills
rules for `name` (1 to 64 characters of `a-z`, `0-9` and single hyphens, none at either end; the
specification says "unicode lowercase alphanumeric", the module narrows it to ASCII),
`description` (1 to 1024), `compatibility` (at most 500) and `metadata` (string keys, string
values); "the final `<skill-path>` segment of the entry's uri MUST equal `frontmatter.name`", and
the uri ends in `/SKILL.md` under any scheme; `resources` is "an array or `dynamic`", and the array
lists the skill file exactly once with a digest of `sha256:` and 64 lowercase hex characters and a
size of zero or more. A runner treats an app whose listing fails as having no skills until the app
fixes it. `frontmatter` stays as the app sent it, so `license` and the rest are kept.
`allowed-tools` is read by nothing: "No implicit permission grants".

**What reading one skill proves.** The runner fetches a skill's `SKILL.md` only when it loads the
skill ("Hosts MUST NOT retrieve a skill's files ahead of need") and encodes a text content as
UTF-8 before `read_skill(server, entry, content)`. The function returns the `Skill` or raises
`SkillRefused` with the reason, and nothing of the file is loaded then: a `dynamic` entry
(`DYNAMIC`; "hosts MAY decline"), a length that differs from the entry's `size`
(`SIZE_MISMATCH`), a digest that differs (`DIGEST_MISMATCH`), and front matter that is not UTF-8
YAML or differs from the entry's `frontmatter` "field-by-field" in value, in JSON type (`true`
against `1`, `1` against `1.0`, a date against a string) or by a node an alias shares
(`FRONTMATTER_MISMATCH`)
(`test_a_file_that_is_not_what_its_entry_promised_is_refused`). The skill's body is the Markdown
after the front matter, trimmed as `load_agent` trims a prompt.

**Its identity.** A `Skill` is keyed on `identity`, the host's label for the server and the
entry's uri, never on the name alone: "Hosts MUST NOT assume name uniqueness" and "MUST NOT key
any of these on the uri alone". The label must identify exactly one server, as the runner's own
configuration does; the name can repeat across servers.

**Its tools.** `metadata.tools` lists the tools a skill uses as tool names separated by single
spaces (`Skill.tools`, `()` when absent); an empty name, a repeat or a gap fails the entry
(`test_a_verified_file_becomes_a_skill_keyed_on_the_label_and_uri_with_its_tools`, and the
`tools-` rows of the entry test). The runner reads them only as a selection, intersected with
that app's `tools/list` of the moment, so a name the app no longer serves loads nothing.

**When its tools load.** `metadata.load` takes the one value `on-request`: the skill's tools stay
unloaded at the join and the model loads them when the description says so. Absent, its tools load
at the join. Any other value fails the entry like a malformed `metadata.tools`, and an app's
`load_skill` raises `SkillFileError` naming the file and `metadata.load`. The parsed entry, the
listing's entries and the `Skill` carry it as `SkillLoad` (`AT_JOIN` or `ON_REQUEST`), never the
string (`test_a_skills_load_is_read_from_its_metadata_by_the_app_and_the_listing_and_the_runner`,
and the `load-` rows of the entry test); the runner decides what loading is, the app only marks
which skills wait.

**The implicit skill.** An app whose discover answer declares no skills extension still has one
skill, `implicit_skill(server, url, instructions, tools, description)`: the app's instructions as
its body, its tools in `tools/list` order and the runner's description. An empty listing from an
app that does declare the extension is no such proof ("Hosts MUST NOT treat an empty or partial
listing as proof that a server has no skills"). The name derives from the host of the app's MCP
URL, and `implicit_skill_name(url)` gives it alone, so a runner can write the description from the
name without building the skill twice and every runner gives an app the same name without a
mapping: lowercase, each run of
characters outside `a-z0-9` one hyphen, hyphens stripped at both ends, cut to 64 characters and
stripped again (`https://Notes.Example.org:8443/mcp` gives `notes-example-org`)
(`test_the_implicit_skill_name_is_derived_from_the_urls_host`,
`test_a_long_host_is_cut_to_a_valid_name_without_a_trailing_hyphen`). The name reaches the model,
and two servers on one host that differ only in port or path derive one name, which SEP allows;
only the label keeps their keys apart. The uri, `skill://<name>/SKILL.md`, is a key and is never
read, since the app serves no such resource. A URL without a host, a host with no a-z0-9
character raises `ValueError` from `implicit_skill_name`, and no message echoes the URL, which may
carry userinfo (`test_a_url_without_a_name_is_refused_without_the_url`); a repeated tool, an empty
description or an empty label raises it from `implicit_skill`.

**What the runner does.** It tags each skill with its origin, ignores `allowed-tools`, intersects
`metadata.tools` as above and offers a skill's text no more weight than the app's tool
descriptions ([Trust](ARCHITECTURE.md#crosscutting-concepts)).

## The member module

`agents.member` exports what an app and an agent say to each other about a member:
`PlaceRef` (defined in `agents.member_place`, with `STANDING_URI` and the four URI functions, and re-exported here), the speech and hold records (defined in `agents.member_speaking` and re-exported here: the arguments and answers of `speak` (with `keeps_queue`), `stop_speaking` and `continue_speaking` (with `finish`), `PartialSpeech(name, text, by, audience, present)`, `TalkedOver`, `Interrupted(id, place, wordless, worded_changes)`, `WentOn(id)`, `has_words(text)`, the place a hold stopped the member at (`HoldPoint`, `HoldPlace(at, sentence, heard_to)` and `hold_place(sentence, heard_to)`, the one mapping the loop and every app share) and `VoiceState`), `StandingState`, `Invitation`, `Standing` and its `ParentPlace(app, place)`, `MemberStanding(standings)` (what
`STANDING_URI`, `member://standing`, answers with), `PlaceWindow(generation, starts_at, entries, talked_over, interrupted, voice_state, went_on, present)`
of `PlaceEntry(seq, kind, name, text, own, spoken, cut, act, continues, language, traceparent, by, audience, present, origin)`, `LEASE_SECONDS` (120),
`INVITATION_SECONDS` (120), `LISTEN_BOUND_SECONDS` (50),
`LISTEN_ALLOWANCE_SECONDS` (5), `AcceptInvitationArguments(place, invitation, epoch, looks, figure, voices, keep_days)` for the tool
`ACCEPT_INVITATION_TOOL`, `DeclineInvitationArguments(place, invitation, epoch, reason)` for
`DECLINE_INVITATION_TOOL`, `SetTurnStateArguments(place, stopped, thinking)` for `SET_TURN_STATE_TOOL`,
`GestureArguments(place, gesture)` for `GESTURE_TOOL` with its answer `Relayed` and its refusal
`GestureRefused`, `gesture_tool()` (the finished declaration an app offers while the shown look plays gestures, whose
schema's enum is figure's gestures), `SetFramingArguments(place, framing)` for `SET_FRAMING_TOOL` with its refusal
`SetFramingRefused` (its success is no record, `{}`), `framing_tool()` (the declaration an app offers while the shown
look plays framings, whose schema's enum is figure's framings), `SpeakArguments(place, text, language, style, mood, interrupted)`,
and the records of the tools `SPEAK_TOOL`, `STOP_SPEAKING_TOOL` and `CONTINUE_SPEAKING_TOOL`
(`StopSpeakingArguments(place, interrupted)`, `DroppedSpeaking`, `StopSpeakingAnswer`,
`ContinueSpeakingArguments(place, interrupted)`, `ContinuedSpeaking`, `ContinueSpeakingRefused`
with its `ContinueSpeakingRefusal`), and of being talked over and held (`TalkedOver`,
`Interrupted`, `HoldPlace`) ([hearing and speaking](#hearing-and-speaking)), and `CallMeta(told_present, listeners,
concerned)` with `RelayedCallRefused(refused)` and its `RelayedCallRefusal` for a relayed call
([keeping from a relayed call](#keeping-from-a-relayed-call)). `spoken` is true for a line said aloud and
heard, false for a written one; every dumped entry carries it, and an entry without it reads as
written. `cut` is true only on a spoken line whose sentence was cut before its end, and a line that
is not cut dumps without the key. `act` is true only on a written line that says what someone did
rather than what someone said, and a line that is no act dumps without the key; a spoken line is
refused with `act`, so a cut line is too. `continues` is true only on a spoken
line whose speaker's next sentence at the place already waits to play as the line enters, and a line
that does not continue dumps without the key; a written line is refused with `continues`, and so is
a cut line; the library decides nothing on it. `language` is the ISO 639-1 code a spoken line was
heard in; only a spoken line carries it, absent means the app names none, and a line without it
dumps without the key; a written line is refused with `language`. Proved by
`tests/test_member_line_language.py`. An act
line is told and never calls the member to act. At a place with a view, `awaits_you` calls the
member to act. Whether a line that is no act wakes the member stays the runner's wake rule. A
window's `seq` ascends strictly and may skip; a non-empty window starts at its first `seq`; an
empty window is valid and its `starts_at` is the `seq` the next line gets. A place's window is the resource `place_window_uri(place)`,
`member://standing/places/{kind}/{id}` with each segment percent-encoded, so `/` in an opaque
`kind` or `id` stays inside its segment;
`place_ref_from_window_uri(uri)` returns the `PlaceRef` for that canonical spelling only and
`None` for anything else. A URI is no credential.

**How the member wire grows.** The member records are strict: building one with an unknown field
fails, an app refuses an unknown argument key from every caller, and a runner an unknown key in an
answer. A runner reads a standing, window or view through `member_resource_from_json`, which
ignores a key its release does not know, at any depth, and checks every field, enum value and rule
across fields it knows as before; a view's `state` is the app's document and keeps every key. A
release adds a field to a resource record without the runner taking it first only when the field
is optional, left out of the JSON while unset, and means nothing a runner that ignores it acts
wrongly on; a field that restricts what the member may do or changes the meaning of a field the
runner knows (as `act` does for a line's text) is a change. A union of two or more records inside a
resource record is told apart by a required tag, never by which keys are present, and a new
variant is a change. A runner on a release before the function, or one that parses with the
default, refuses every key it does not know, so until the deployed runner reads through the
function a change and an added field alike wait for the runner's release. The facts in a tool's
`_meta` are read strictly, so a fact, kind or fill kind the runner's release does not know makes
`declared_tools` refuse the whole listing and waits for that release too; a runner that does not
know the facts key at all ignores it.
Proved by `tests/test_member_wire_evolution.py`, `tests/test_mcp_server_resources.py` and
`tests/scripts/test_member_tool_wire_diff.py`.

**A trace on a line and on a view.** `PlaceEntry` and `PlaceView` carry an optional `traceparent`,
a W3C trace context the app set when the line entered or the view's `revision` moved: the app writes
`logline.current_traceparent()`, which is `None` outside a trace, and a record without one dumps
without the key. The only check here is a length of 256 characters at most, so a value that is no
trace context is carried, and `logline.unit_trace` is the one reader that starts a new trace for it.
The runner opens the turn a line or revision woke under `unit_trace` of that value, so the turn
runs in the trace of the change that woke it; the voice loop does so for each decision, under the
newest line that woke it, and the hearing front's `heard` writes the line's value from the trace the
utterance was heard in. Proved by
`tests/test_mcp_server_hearing.py`: `test_the_heard_line_carries_the_trace_the_utterance_was_heard_in`,
and `tests/test_voice_trace.py`: `test_each_answer_runs_in_the_trace_of_the_line_that_woke_it`.

**A place's view.** Every place serves the member a window. A place whose state is no
conversation also serves a `PlaceView(revision, awaits_you, state, traceparent, audience)` beside it: the window carries
what happened there, in lines, and the view the place's newest state. `state` is the app's JSON
object, carried untouched and never read by the library (a value that is no JSON value is
refused); `revision`, an integer from 0, changes whenever the place moves on for this member, that
is whenever what the member may do or must act on changes, while parts of `state` that say only who
is present may change without it; `awaits_you` says the place waits for this member to act, and the
app decides it from the state at that revision, so one revision has one `awaits_you`. A place may
rest its view while it wants nothing from the member: revision 0, `state` an empty object,
`awaits_you` false and no `traceparent`; what others do meanwhile reaches the member only as lines
of the window, and when the place asks for the member again, the revision moves to a value other
than 0 that the place never served before. The view is
the resource `place_view_uri(place)`, the place's window URI with the segment `view` after it;
`place_ref_from_view_uri(uri)` returns the `PlaceRef` for that canonical spelling only and `None`
for anything else. A `Standing` carries `serves_view`, false unless set and then left out of its
JSON, so a standing that does not set it dumps without the key. The listing rule: an app that sets
`serves_view` on a standing lists that place's view URI beside its window URI among the member's
current resources; otherwise no pulse for the view is delivered. A view listed without its
place's window is a host defect: the front answers that listing as it answers a port that raised,
at `resources/list` and at a listen's acknowledgement alike, and ends an open stream at the pulse
that finds it, logging only the type of its private exception.

**What happened.** An app with a view says in its window what happened at the place: each act
that moves the place on, by a person, by the member or by the app itself, becomes a line. A line
that says what someone did rather than what someone said is written (`spoken` false) and carries
`act`: its `name` is the one who acted, or the place when nobody did, its `text` the act in the
app's words, its `kind` the app's word for that sort of act, and `own` marks the member's own act.
A line shows the member no more than its view may show it. A change's lines are readable no later
than the revision they lead to; a change that adds lines and moves the revision signals both URIs,
a change of the revision alone signals the view, and a line alone the window. A runner reads the
view, then the window, so the window may already hold lines past the view's revision. It tells each
line with its `kind` and `act`, and the per-line sentence of [the member module](#the-member-module)
holds. Proved by
`test_an_act_line_survives_the_wire_with_its_marker`,
`test_a_line_that_is_no_act_dumps_without_the_key` and
`test_a_spoken_line_is_refused_with_act` in `tests/test_member_act.py`, and by
`tests/test_mcp_server_resources.py`, `tests/test_mcp_server_listen_view.py` and
`tests/test_voice_loop.py`.

An accept may name the agent's looks, `looks` as a list of `FigureLook(kind, url, sha256, gestures, room)` and
`VideoLook(kind, name)`, first choice first; its 3D figure, `figure` as `FigureRef(url, sha256, gestures)`;
and the voices it would speak with, `voices` as a list of voice names, the persona's order of
preference with the first choice first; all are optional, and an accept without them dumps without
their keys. The record checks only their form: `url` is an absolute `https` address with a host, no
user part, query or fragment, no whitespace, backslash or other non-printable character, and none of
`%`, `"`, `<`, `>`, `^`, `` ` ``, `{`, `|` or `}` in the host; a port is a number from 0 to 65535 or
empty; `sha256` is 64 lowercase hexadecimal characters; `voices` is the
`Voices` type, 1 to 8 names, none twice (a host types its own voice list with it), each 1 to 64
ASCII letters of either case, digits, `.`, `_` or `-`, and `looks` is the `Looks` type (a host types
its own look list with it): at least one `Look`, told by `kind`, at most one `FigureLook` and no
`VideoLook` name twice, a name being a `LookName`, the form of a voice name. `keep_days`, an
integer from 1 to `LARGEST_KEEP_DAYS` (2147483647, what an app's store can hold), is the agent's
keep period at the place ([CALLING-69](calling.md)) and the app shows it
([CALLING-53](calling.md)). The app decides the rest ([CALLING-41](calling.md)):

- It shows the first look of `looks` it can show; the library decides the order and the form,
  never what an app can show. A look it cannot show is skipped for the next, and with none the
  accept still stands. An accept with `figure` and no `looks` has the one figure look, and with
  both only `looks` is read; `figure` stays beside `looks` until every app reads `looks`. It offers
  `gesture_tool()` and `framing_tool()` and shows a `mood` only while the shown look plays them,
  which a figure look does and a video look does not ([CALLING-37](calling.md),
  [CALLING-38](calling.md), [CALLING-50](calling.md)). It keeps a framing per seat
  ([CALLING-51](calling.md)).
- It fetches a figure only from sources it allows, and serves only bytes whose sha256 matches. A
  video look's `name` is passed unchanged to its video service, which decides whether it offers
  that look.
- `gestures` maps a token of figure's base set (`FigureGesture`) to an `HttpsFileRef(url, sha256)`,
  the persona's own clip for that gesture on this figure only; it is left out of the JSON when
  empty, a gesture has at most one clip and a clip cannot be sent without a figure. `HttpsFileRef`
  owns the url and digest check that `FigureRef` shares, and the app treats a clip as it treats the
  figure.
- `room`, on a `FigureLook` only, is an `HttpsFileRef(url, sha256)`, the agent's own room, left out
  of the JSON when unset; `FigureRef`, so the old `figure`, has none. The app treats it as it treats
  the figure and hands its bytes to figure's `room` mount option, whose room check judges them; a
  well-formed room that is refused shows none and the accept stands; a malformed one refuses the
  accept's arguments ([CALLING-52](calling.md)).
- It passes the voices to its speech service unchanged and in order; the library folds no case and
  picks no voice, and the speech service picks the voice that speaks each sentence. A name that
  service does not offer is refused there, and the app answers with the refusal it already has; the
  library adds no refusal member for it.
- An absent field means the app's own default.

A `Standing` is a `PlaceRef(kind, id)`, opaque to all but the app, a `StandingState` (`invited`,
`active` or `paused`) and, exactly when invited, an `Invitation(id, epoch, expires_at)`; any
other combination is refused at construction. `epoch` is the place's removal epoch, so the app
refuses an accept after a removal. A paused place is listed and a place the member left is
absent, so a pause is told from a removal.

A `Standing` carries `parent` as `ParentPlace(app, place)`, absent from its JSON unless set. It
names the place this one lies inside: `app` is the parent app's MCP resource URL, parsed as an
absolute http or https URL, never fetched, so two spellings of one address compare equal as parsed
URLs; `place` is a `PlaceRef`. A malformed parent fails the parse of the standing. An app sets it
from the invitation on ([calling.md](calling.md), CALLING-27 and CALLING-28). Proved by `tests/test_member.py`.

An `accept_invitation` refusal is an `is_error` result whose content is
`AcceptInvitationRefused(refused)` as JSON, in `speak`'s shape (`SpeakRefused`), with one
`AcceptInvitationRefusal` code: `stale_invitation` (the invitation is no longer standing, has
expired, or its id or epoch no longer matches, or the member holds no lease),
`two_seats` (the person who brought the member does not hold exactly one seat in the place, the
inviting one), `sponsor_away` (that person's seat lost its connection and waits to resume), `busy`
(the place has no free seat), `not_everyone_agreed` (someone at the place is not known to share
places with agents) or `no_sharing_list` (the app holds no valid list of those choices; the
invitation stands). A code the app adds for every tool alike is its own and not part of
the record; a runner reading it gets a validation error and decides itself. Proved by
`tests/test_member.py`.

`decline_invitation` takes `DeclineInvitationArguments(place, invitation, epoch, reason)`: the same
place, invitation id and epoch as an accept, and the required `reason`, a `DeclineInvitationReason`
whose only value is `busy` (the runner is at its own limit of how many places it is in at once).
It needs no lease, as a decline seats nothing. A standing decline answers a result without
`is_error` whose content no record pins. A refusal is an `is_error` result whose
content is `DeclineInvitationRefused(refused)` as JSON with the one `DeclineInvitationRefusal` code
`stale_invitation` (the invitation is not that member's, no longer stands, has expired, or its id or
epoch no longer matches). A decline's `busy` is not an accept's `busy`: the first says the runner
is at its limit, the second that the place is full. An app that does not serve the tool answers an
unknown tool, and the runner lets the invitation run out ([calling.md](calling.md), CALLING-8); the
app's part is CALLING-29 to CALLING-31. Proved by `tests/test_member.py`.

`set_turn_state` takes `SetTurnStateArguments(place, stopped, thinking)`: the place, and `stopped`, a
`StopOutcome` of `agents.turn` that says why the member's turns there stop; an absent or null
`stopped` states that they answer, and a dump leaves it out. The value is a closed enum, never free
text. `thinking` is a bool, false when absent and left out of a dump when false: true states that
a turn is running at the seat, and the record refuses it together with `stopped`. Success is a
result without `is_error` whose content no record pins. A refusal is an `is_error` result whose
content is `SetTurnStateRefused(refused)` as JSON with the one `SetTurnStateRefusal` code `not_held`
(the caller holds no seat, active or paused, at the place). An app that does not serve the tool
answers an unknown tool, and the runner logs it and goes on. The rules for the runner and the app
are CALLING-33 to CALLING-36, CALLING-48 and CALLING-49 in [calling.md](calling.md). The outcome is
the coarse word a person sees; the fine code behind it is in the `turn_ended ... code=`
log line of the host's runner, where the operator finds it. Proved by `tests/test_member.py`.

**A malformed member-tool call.** The person front checks a call of a member tool against the tool's
arguments record before the handler runs, by the tool's name: `MEMBER_TOOL_ARGUMENTS` of `agents.member`
maps each member tool name to its record, and `member_arguments(model, arguments)` parses a call as JSON
(a `voices` list parses to its tuple) and raises a `ValidationError` when it does not fit. A call that
does not fit is an `is_error` result whose text is `the arguments do not fit the tool: ` followed by each
failing path in dots and its pydantic error type in parentheses, such as `figure.gestures.wave.url (value_error)`,
once each and sorted. A key that is a word of the vocabulary the record declares, such as a gesture, is written
out; a key the caller chose, such as a word outside that vocabulary or a field the record lacks, is written
`[key]`, and the text never carries an input value. The handler does not run, and the tool-call line is
`refused` with reason `tool_error`. It is the tool's own answer to malformed input; none of the refusal codes
above stands for it, so a host's handler never refuses a call that does not fit, and a host that types its
own arguments uses `member_arguments` instead of a copy. A call that fits and cannot be served stays the
host's refusal. A tool that is no member tool, such as one generated from a route, is not checked here.
Proved by `tests/test_mcp_server_member_arguments.py`.

### The party fields

`agents.member_party` (base, imported by `agents.member`) holds `Party(principal, kind)` and
`PartyKind` (`person`, `agent`): a person and her own agent are two parties with one principal.
These fields carry parties, all optional and left out of the JSON while unset:

- `PlaceEntry.by`, `.audience`, `.present` and `.origin`, the party whose relayed call produced
  the line;
- `PartialSpeech.by`, `.audience` and `.present`, all three or none;
- `PlaceWindow.present`, whom the member's next output at the place reaches, the member included;
- `PlaceView.audience`, whom the app shows the state to now or on their return, every seat
  included. The view has no `present`: it is one fact per place, read from the window.

The records refuse parties that break one of three rules: `by` is within `audience` and `audience`
within `present`, no party appears twice in a list, and every party of a record names one issuer.
How an app fills them is [HEARING-34 to HEARING-36, HEARING-146, HEARING-147 and
HEARING-150](hearing.md); the window's `generation` of a stay is [HEARING-37](hearing.md). Proved by
`tests/test_member_party.py`.

Only a caller that is an agent account of the realm reads them ([HEARING-148, HEARING-151 and HEARING-152](hearing.md)).
`without_parties(record)` is the
one projection that sets every party field and `origin` to none at any depth, a nested
`PartialSpeech` included, and returns the same record type; the person front runs it on every
resource a caller reads that is not an agent account, a bare `Principal` included, so a person's
own agent never learns the account ids of the people it hears. Proved by
`test_a_caller_that_is_no_agent_account_reads_a_record_without_a_party_field_or_origin` and
`test_an_agent_account_reads_a_record_with_every_party_field_and_origin` in
`tests/test_mcp_server_resources.py`. A runner on a release before the fields ignores them
(`member_resource_from_json`), so the fields are additive.

How a person calls an agent to a place and sends it away is the same in every app:
[calling.md](calling.md).

## Keeping from a relayed call

Ruled by the operator.

A runner relays a call of its agent to an app's tool, and the call may keep what the turn's words
or a model request drew from people. The person front decides, before the app's handler runs,
whether such a call may go on; the app never sees a call it refused. A person's own agent sends no
meta and its calls run as always. The meta names neither the place nor the origin: the front takes
the place from the call's arguments, and the origin is the verified caller as an agent party.
(L) marks a rule of the library and (A) a rule of each keeping app; each rule's Proved by line
names its proof.

- KEEP-1: (L) A runner sends a relayed call's `CallMeta` in its `_meta` under `CALL_META_KEY`:
  `told_present`, and `listeners` and `concerned` as stable person ids. The sets are disjoint, hold
  no one twice and share one issuer.
  Proved by `test_a_call_meta_that_breaks_its_rules_is_refused_keep_1` and
  `test_a_call_meta_that_keeps_its_rules_reads_back_unchanged_keep_1`.

- KEEP-2: (L) A meta that breaks KEEP-1 answers `-32602` with a fixed text that names only the
  declared fields that failed, never an id, an undeclared key or a validator's words.
  Proved by `test_a_meta_that_breaks_its_rules_is_invalid_params_naming_only_the_field_keep_2`.

- KEEP-3: (L) A keeping call whose meta lacks `listeners` or `concerned` is refused
  `people_missing`. An empty set is a set: only an absent one is missing.
  Proved by `test_a_relayed_keeping_call_is_refused_and_the_handler_never_runs_keep_3_5_6_7` and
  `test_a_call_that_passes_runs_and_is_marked_only_when_the_people_were_compared_keep_3_6_8_9`.

- KEEP-4: (L) A tool keeps when its facts say `keeps`; the guard reads no facts for a member tool,
  so a member tool keeps nothing. A call that does not keep needs neither set.
  Proved by `test_a_call_that_does_not_keep_needs_neither_set_and_a_placeless_one_is_not_marked_keep_4_9`
  and `test_a_member_tool_keeps_nothing_and_needs_neither_set_keep_4`.

- KEEP-5: (L) A call is refused `not_held` when the app's window read of the place, as the caller,
  is `None`: the caller holds no seat there. It is `SetTurnStateRefusal`'s `not_held` and differs
  from `audience_changed`.
  Proved by `test_a_relayed_keeping_call_is_refused_and_the_handler_never_runs_keep_3_5_6_7` and
  `test_a_window_that_is_not_there_and_one_a_party_joined_are_refused_apart_keep_5_6`.

- KEEP-6: (L) A call is refused `audience_changed` when the window's `present` holds a party
  outside `told_present`. A party that left refuses nothing, since `present` errs only wide.
  Proved by `test_a_relayed_keeping_call_is_refused_and_the_handler_never_runs_keep_3_5_6_7`,
  `test_a_window_that_is_not_there_and_one_a_party_joined_are_refused_apart_keep_5_6` and
  `test_a_call_that_passes_runs_and_is_marked_only_when_the_people_were_compared_keep_3_6_8_9`.

- KEEP-7: (L) A meta counts only from an agent account (`Caller.agent_account`); from any other
  caller the call is refused `not_an_agent_account`. A call without a meta is judged by none of
  these rules, whoever sends it.
  Proved by `test_a_relayed_keeping_call_is_refused_and_the_handler_never_runs_keep_3_5_6_7` and
  `test_a_keeping_call_without_a_meta_runs_for_any_caller_keep_7`.

- KEEP-8: (L) A call that passed after the guard compared the window's `present` with
  `told_present` answers with `_meta` `GUARDED_META_KEY` true, whatever its result.
  Proved by `test_a_call_that_passes_runs_and_is_marked_only_when_the_people_were_compared_keep_3_6_8_9`
  and `test_a_compared_call_is_marked_whatever_its_result_keep_8`.

- KEEP-9: (L) A window without `present`, a call without a meta, a tool with no place and `speak`
  on a front without `resources` pass without the mark.
  Proved by `test_a_call_that_passes_runs_and_is_marked_only_when_the_people_were_compared_keep_3_6_8_9`,
  `test_speak_on_a_front_without_resources_passes_unmarked_keep_9` and
  `test_a_call_that_does_not_keep_needs_neither_set_and_a_placeless_one_is_not_marked_keep_4_9`.

- KEEP-10: (L) `speak` and `continue_speaking` take their place from their own arguments and are
  guarded with no facts declared. An app's tool that is no `enters_place` tool takes it from its
  facts' `place_argument` and `place_kind`.
  Proved by `test_speak_and_continue_speaking_are_guarded_with_no_facts_declared_keep_10`.

- KEEP-11: (L) A tool without facts, an `enters_place` tool and the member tools `stop_speaking`,
  `accept_invitation`, `decline_invitation`, `set_turn_state`, `gesture` and `set_framing` are
  never refused or marked and hand the app no call.
  Proved by `test_a_tool_that_takes_no_meta_is_never_refused_or_guarded_keep_11`.

- KEEP-12: (L) A call that passes reaches the app's handler as `PersonRequest.call`, the
  `CallMeta` with its person ids.
  Proved by `test_the_sets_a_call_carries_reach_the_handler_as_stable_person_ids_keep_12`.

- KEEP-13: (L) A marked route reads the call's meta from its scope with `relayed_call(scope)`; the
  inner scope carries it, and a request from outside, whose scope a server builds from the
  connection, holds none.
  Proved by `test_a_marked_route_reads_the_calls_meta_from_the_scope_it_is_called_with_keep_13`,
  `test_a_marked_route_reads_none_from_the_scope_of_a_call_without_a_meta_keep_13` and
  `test_an_outside_request_can_set_no_relayed_call_keep_13`.

- KEEP-14: (L) A window read that raises, or answers a record that is no window, gives the
  failed-resource answer `-32603`; the handler does not run and only the exception's type is logged.
  Proved by `test_a_window_that_cannot_be_read_fails_closed_and_the_handler_never_runs_keep_14`.

- KEEP-15: (L) A missing or malformed place argument of a call that carries a meta answers
  `-32602`, and the handler does not run.
  Proved by `test_a_bad_place_argument_with_a_meta_is_invalid_params_keep_15`.

- KEEP-16: (L) A front with a keeping app tool needs a `Caller` from `resolve_person`: a bare
  `Principal` raises `TypeError` at the first request, a host defect.
  Proved by `test_a_bare_principal_with_a_keeping_tool_declared_raises_at_the_first_call_keep_16`
  and `test_a_bare_principal_is_served_while_no_keeping_tool_is_declared_keep_16`.

- KEEP-17: (L) An app's tool whose facts name a `place_argument` and that is no `enters_place` tool
  is refused with `ValueError` at construction when the front has no `resources` to read its
  window or its facts name no `place_kind`.
  Proved by `test_a_tool_at_a_place_that_could_never_be_guarded_is_refused_at_construction_keep_17`.

- KEEP-18: (L) A handler or marked route of a passed relayed call tells `AnswerParties` with
  `tell_answer_parties`; the front answers them in the result's `_meta` under
  `ANSWER_PARTIES_META_KEY`, whatever the result, none after a handler raised.
  Proved by `test_a_relayed_call_answers_the_parties_its_handler_told_keep_18`,
  `test_a_handler_that_told_parties_and_raised_answers_none_keep_18` and
  `test_a_marked_route_tells_its_answers_parties_through_the_relayed_call_keep_18`.

- KEEP-19: (L) A call without a meta, a tool that takes none (KEEP-11) and an outside request to the
  same marked route carry no parties; there `tell_answer_parties` changes nothing.
  Proved by `test_a_call_that_is_no_relayed_call_answers_no_parties_though_its_handler_told_them_keep_19`,
  `test_an_outside_request_to_the_same_route_answers_unchanged_and_tells_nothing_keep_19` and
  `test_telling_parties_in_a_scope_without_a_relayed_call_changes_nothing_keep_19`.

- KEEP-20: (L) A call whose meta names a party or person of an issuer other than the caller's is
  refused `another_issuer`: an app keeps bare subs, and another issuer's sub would name a stranger
  here.
  Proved by `test_a_call_whose_meta_names_another_issuer_is_refused_and_the_handler_never_runs_keep_20`.

- KEEP-21: (A) An app keeps the `listeners` and `concerned` of a keeping call that passed with the
  item the call writes, as the stable person ids the call carried.
  Proved by `test_each_keep_scenario_fails_against_a_host_that_breaks_its_rule` and `KeepScenarios`.

- KEEP-25: (A) An app's tool whose calls keep an item declares `keeps`, so a relayed call of it whose
  meta lacks either set is refused `people_missing` (KEEP-3) and keeps nothing.
  Proved by `test_each_keep_scenario_fails_against_a_host_that_breaks_its_rule` and `KeepScenarios`.

- KEEP-26: (A) An app's people erase of a person named in `listeners` or in `concerned` of a call
  that wrote an item deletes the item, past any trash.
  Proved for the item by `test_each_keep_scenario_fails_against_a_host_that_breaks_its_rule` and
  `KeepScenarios`.

- KEEP-27: (A) An app's people erase of an agent's account deletes the items that agent's calls kept,
  past any trash, whoever listened.
  Proved for the items by `test_each_keep_scenario_fails_against_a_host_that_breaks_its_rule` and
  `KeepScenarios`.

- KEEP-28: (A) A second people erase of the same subject reads zero in both lists, as the people
  contract's Idempotent rule says: what the first deleted is counted no more.
  Proved by `test_each_keep_scenario_fails_against_a_host_that_breaks_its_rule` and `KeepScenarios`.

`AnswerParties` keeps the party rules: `audience` within `present`, no party twice and one issuer;
empty sets are valid. What an `at_place` answer tells is [HEARING-149, HEARING-153 and HEARING-154](hearing.md).

The refusals are `RelayedCallRefused(refused)` as JSON in an `is_error` result, with the codes of
`RelayedCallRefusal`. A party that joins after the guard's window read and before the handler
writes is not caught; the race waits for usage evidence. `scripts/member-tool-wire.json` holds the
schemas of `CallMeta`, `RelayedCallRefused` and `AnswerParties` under `relayed_call`; all are
additive, and a runner that sends no meta sees no change. An older runner ignores the new `_meta`
key. The member client sends the meta and reads the refusals and the parties back:
[A relayed call](#the-member-client).

## The calling module

`agents.calling` decides how an agent is called to a place and sent away, by the rules of
[calling.md](calling.md), on facts the app supplies. It is pure: it holds no state, reads no clock,
store, token or realm and performs no I/O, and it imports pydantic and agents' pure modules
(`member`, `sharing`, `turn`) only, which `.importlinter` holds, so an app's core may import it. The app
passes `now` and the invitation's id, keeps one `BookEntry(epoch, invitation, ended_call)` per agent and place
in its own store, and writes the entry a decision returns in the same step as its seats. Every
binding is an opaque, non-empty text the app chooses, compared by equality only; an invitation is
open while `now < expires_at`. A missing row counts as epoch 0.

| Decision | Answers | Order and rule |
| --- | --- | --- |
| `invite(entry, CallFacts, invitation_id, now)` | `Invited(entry, invitation)` or an `InviteRefusal` | `not_present`, `not_a_member`, then the admission, `not_everyone_agreed` or `no_sharing_list` (CALLING-60, CALLING-63), then `already_there`, `not_listening`, `invited_by_another`; then an open invitation by the same inviter is returned unchanged; then `owner_absent`, `owner_away`, `owner_elsewhere`, `no_free_seat` (CALLING-1 to 6). The first that holds wins |
| `check_accept(entry, AcceptInvitationArguments, AcceptFacts, now)` | `Accepted(entry)` or `AcceptRefused(refusal, ended)` | `stale_invitation` (no open invitation, another id, epoch or owner, already seated, no lease) changes nothing; then the admission, `not_everyone_agreed` ending the call and `no_sharing_list` changing nothing (CALLING-61, CALLING-64); then `two_seats`, `sponsor_away`, `busy`, each ending the call (CALLING-7) |
| `check_decline(entry, DeclineInvitationArguments, now)` | `Ended` or `DeclineInvitationRefusal` | `stale_invitation` when no invitation is open or its id or epoch differs; otherwise the call ends busy (CALLING-30, 31) |
| `expired(entry, now)` | `Ended` or `None` | an invitation no longer open ends with `no_answer` at its `expires_at` (CALLING-8) |
| `owner_left(entry, now)` | `Ended` or `None` | an open invitation ends with `owner_away` at `now` (CALLING-6) |
| `told_outcome(entry, viewer, now, told_for)` | `ControlOutcome` or `None` | the outcome of the entry's ended call, or of an invitation that lapsed and was not yet written as ended, exactly when `viewer` is its inviter and `now` is before `told_for` after its end (CALLING-14, CALLING-8) |
| `forget_told(entry, now, told_for)` | `BookEntry` | once `told_for` has passed after the end, the entry with its epoch and neither the ended call nor the lapsed invitation; otherwise the entry itself, so the app writes only what differs |
| `control_row(offer, told)` | `ControlRowState` or `None` | `ended` when `told` is set and the offer answers `available` or is refused for the owner, the seat or the admission; otherwise the offer's own state; `available` for `not_everyone_agreed` and `no_sharing_list` (CALLING-55); no row for every other refusal (CALLING-1 to 4, CALLING-16) |
| `send_away_allowed(...)` | `bool` | present, and a fresh member of the agent-adders group, the owner or holding a right the place's own rules give (CALLING-9) |
| `after_send_away(entry)` | `BookEntry` | the epoch raised by one, no invitation and no ended call (CALLING-10) |
| `standing(entry, place, held, serves_view, parent, now)` | `Standing` or `None` | a held place is its state with no invitation, otherwise an open invitation is `invited`, otherwise none; `serves_view` and `parent` pass through (CALLING-27) |

`OwnerAt` is the app's reading of its presence rule: `AT_BINDING`, `ABSENT`, `AWAY` (its seat lost
its connection and waits to resume) or `ELSEWHERE` (present, but not on exactly that binding).
`Ended(entry, inviter, outcome, at)` tells the inviter, and only the inviter, how a call ended
without a seat (`CallOutcome`: `no_answer`, `busy`, `owner_away`, `not_everyone_agreed`); its entry
keeps the epoch, holds no invitation and keeps the call as `EndedCall(inviter, outcome, at)`, equal
to those fields. An entry holds an invitation or an ended call, never both: a new call replaces the
kept one, an accept and a send-away drop it, and `forget_told` drops it once it was told long
enough. `InviteRefusal` and `CallOutcome` are this module's own words: an app maps
them onto its own refusal tokens. Two durations stay apart: `told_for` is the app's, how long it
keeps the ended call, and so the inviter's id, for its page; how long the row shows the outcome is
the kit's (`outcomeMilliseconds`, `onOutcomeEnd`). The app keeps the ended call at least the kit's
duration plus its read interval, or its row drops the outcome early. An app stores the ended call in
its own nullable columns; the field is optional, so a stored entry without one stays valid.
`CallFacts.present_admission` and `AcceptFacts.present_admission` carry the `Admission` (re-exported by
`agents.calling`) of everyone present (`shares_with_agents`); `None` is an app that has not
adopted it and keeps the decisions without it. `offer` applies CALLING-1 to 5 before the admission:
an agent those rules do not offer is refused for that and lists no row, the viewer's own open
invitation is `inviting`, and otherwise the offer carries the admission refusal on an `available`
row; a call keeps CALLING-60's order. The control's tokens are `ControlRefusal`, `ControlOutcome`
and `ControlRowState` (the kit's `available`, `inviting`, `here`, `ended`): `control_refusal` maps
both `not_everyone_agreed` values onto `not-everyone-agreed` and both `no_sharing_list` values onto
`try-again`, and `control_outcome` maps `CallOutcome.NOT_EVERYONE_AGREED` onto `not-everyone-agreed`
(CALLING-24). Proved by `tests/test_calling.py` and `tests/test_calling_control.py`.

## The sharing module

`agents.sharing` reads platform's list of who said yes to agents, and decides over it, by the rules of
[calling.md](calling.md) (CALLING-54 to CALLING-68). The list's owner is platform's people-sharing
service, which serves `{version: 1, issuer, valid_until, agents, public, agent_accounts}`: the subs
whose choice is yes, the subs whose public switch is on and the subs of the realm's agents. The
module is pure: it parses bytes, takes `now`, and performs no I/O and no logging. The app fetches
the list, and `sharing_list_from_json` raises `SharingListError` on a malformed list or an unknown
version, after which the app holds no list; keys it does not know are ignored.

- `shares_with_agents(sharing, principals, now, *, unidentified)` answers an `Admission`.
  `ADMITTED` needs a list with `now < valid_until`, the list's `issuer` on every principal and
  every principal's `sub` in `agent_accounts` or `agents`. A person's own assistant carries her
  principal, so it counts as her. `unidentified` counts the participants the app cannot name by
  `iss` and `sub`; any above zero is `NOT_KNOWN_YES`, and a negative one raises `ValueError`.
- `NO_LIST` is an outage, not a person's no: with no valid list the answer is `NO_LIST`, and the
  app refuses and closes. It never reaches an erase path; only `NOT_KNOWN_YES` on a valid list is
  a person's no.
- `is_public(sharing, people, now)` is true only for a valid list in which every person of an
  item's wide set, which holds persons only, has the issuer and a `sub` in both `agents` and
  `public`; an empty wide set is public, and `people=None` is never public: an app stores the
  sets of `PersonRequest.call` with the item, or `None` for a call without `CallMeta`.
  `agent_accounts` makes nobody yes or public.

`Admission` is no truth value: `bool()` raises `TypeError`, so a caller compares with
`is Admission.ADMITTED`. The app knows a realm agent at its place from how it seated it, never
from the list (CALLING-57). Proved by `tests/test_sharing.py`.

## The standard path

An agent learns what changes through the standard's resources and subscriptions, never by
polling a tool: the app serves `member://standing`, one window per place and, beside it, the view
of a place that has one, and tells the agent when one changed. This section is what a host wires
and what a runner may rely on.

**The host** passes `resources=` and `changes=` to `McpPersonFront` and enters
`async with front.running():` in its lifespan (see above). `resources` is one port,
`MemberResources` (exported by `agents.mcp_server`): `current(caller)` returns
every URI that caller's principal may read now, and `read(caller, uri)` returns the app's current
`MemberStanding`, `PlaceWindow` or `PlaceView` for it, or `None` when it is not that principal's. The `Caller`
is always the request's verified one, its `agent_account` beside its principal, and no argument names a recipient. `changes` is one
`ResourceChanges(store)` (exported by `agents.mcp_server`), without the port a `ValueError`:
the host awaits `changes.changed(recipient, uri)` for the recipient's `Principal` only after the
change is visible to a read, on the front's event loop or through `anyio.from_thread.run`; a
call for a principal with no open stream on any pod does nothing. `server/discover` advertises `resources`
with the port, `resources.subscribe` true with `changes`, and `tools.listChanged` true only with
`offered_tools`; `resources.listChanged` is always false.

**The place store.** `store` is a `PlaceStore` (exported by `agents.mcp_server`) shared by every
pod of the app; `RedisPlaceStore(redis, *, key_prefix)`, imported from
`agents.mcp_server.redis_place_store` and installed with the `redis` extra, is the implementation
of an app that runs more than one pod, and is the `LeaseRecord` of [the lease](#the-lease) too.
`AgentPlaceStore` (exported by `agents.mcp_server`) names that pair: a host that hands one store to
both `ResourceChanges` and `MemberLeases` types it so, and both adapters satisfy it.
`InMemoryPlaceStore()`, exported by `agents.mcp_server`, is the one a host's tests give
`ResourceChanges` and `MemberLeases`: every one handed the same instance is a pod of one app, it
keeps its signals, its listen record, its leases and its subscriptions in the object, and it reads
time from `clock`, a constructor option that is the running loop's time by default, so a virtual
clock moves a stream's deadline and a lease's expiry. Built with
`confirms_subscription=False`, it confirms no subscription until `resubscribe()` is called, which
also confirms every subscription again as after a reconnect; `fail_subscriptions(failure)` ends them for good, and
`hold_signals()` until `release_signals()` keeps them from handling a signal or a turn. Its leases
follow [the lease](#the-lease) with no timer: a lapse reaches `serve_lapses` only when
`lapse_due()` runs, a renewal replaces a lapsed lease, or `end_lease` ends one, and
`next_lapse_at()` answers the earliest time a lapse is due (a lapse whose handler raised comes back
after a retry span), or `None`, so a host's scheduler steps its clock there and calls `lapse_due()`.
`unsettle_roster()` makes `live()` unsettled, and `state()` answer `holds=True` with no generation
for a principal without a lease, for `LEASE_SECONDS`, and `lose_leases()` drops every lease and its
facts without a lapse, after which a principal holds with no generation for `LEASE_SECONDS`.
Per-call failures stay in a host's own subclass. It imports no store library. `changed` and
`tools_changed` publish an address, never content, and every pod's front, the publishing one
included, delivers it to its open streams, which read the app's own truth; a listening turn carries
its direction as well, and the store holds the listen record that
**Whether a member listens** below describes. Pass `RedisPlaceStore` your app's
`redis.asyncio` client, the `tandem.Client` of its parameter, and its key prefix: its repository
name, the one segment (`[a-z0-9][a-z0-9-]*`) your app gives its own tandem. agents keeps everything
it stores, tandem's channel included, under `<prefix>-agents`, so its keys and wakes never meet your
app's; it refuses a prefix ending in `-agents`. A member's lease keeps its keys beside the listen
record's, `<prefix>-agents:tandem:v1:epoch` and `<prefix>-agents:tandem:v1:l:member:*`, on tandem's
leases of family `member`, and one `<prefix>-agents:v1:member-facts:*` key per member, which expires
with its lease; the `redis` extra names tandem by range only (the README's extras section owns it) and the host pins the tag itself, as it
pins logline, because uv resolves one version.
The client carries a `Retry` and sets
`socket_timeout` and `socket_connect_timeout`: without the timeouts a publish to a silent Redis
waits for ever, and without the `Retry` the first re-read after a Redis restart can fail on a
stale pooled connection (tandem's README names both duties). The client is built without
`decode_responses=True`: on a decoding client redis-py drops the connection on a payload that is no
UTF-8, so each one costs a resync (an open gap on overnightworks/tandem#2). The first `changed` or
`tools_changed` after a Redis restart may raise `PlaceStoreError` once the `Retry` gives up; the
host expects that and relies on the listen's read within `LISTEN_BOUND_SECONDS`.

**The trace across a wake.** Every wake carries its sender's trace: `publish` sends the caller's
current trace and the Lua scripts of the listen record send `logline.current_traceparent()`.
tandem's `WakeChannel.following` runs each handler inside the trace of the wake's sender, so a
`listening_changed` of a host runs in the trace of the listen request that turned the answer on
another pod, and the signals and turns the port hands over carry no trace of their own. Proved
by `test_a_wake_is_handled_in_the_trace_of_the_pod_that_sent_it` and, on two pods,
`test_a_listen_on_one_pod_reaches_the_host_of_the_other_in_the_trace_of_its_request`.

Each lapse the listen record serves is handled in a trace tandem opens for that handling
(DEADLINE-24), so tandem's `deadline_handling.ended` of it, agents' `listening.lapsed` line and the
`listening-no` wake it writes share one trace id, and a pod that hears that wake handles it in it.
An idle front writes no line of its own. Proved by
`test_the_lapsed_line_shares_the_trace_of_its_handling_and_its_wake` and
`test_the_no_a_lapse_wakes_is_heard_in_the_trace_of_its_handling`.

`running()` yields at the first confirmed subscription, so a pod turns ready only once it hears
changes. The front enters the store's `following(*, on_resync, on_signal, on_failed,
ready_within)` with `ready_within` ten seconds: a subscription the store refuses, or does not
confirm in that time (Redis unreachable, say), raises `PlaceStoreError` out of `running()`, which
fails the host's startup. A host that implements `PlaceStore` implements `following` as an async
context manager: entering returns after the first confirmation and `on_resync` returned, `on_resync`
runs at every confirmation, `on_signal` for each signal and turn after it, the handlers one at a
time in arrival order, and a subscription that cannot recover afterwards calls `on_failed` once
and leaves the context entered. At every
later confirmation each open stream receives every URI it honored, and the tool list if it
honored that, and the front writes `place_subscription.renewed`, because a change sent while the
subscription was down is lost. A publish is one send under the host's Redis client's `Retry`, so a change may arrive twice; each
handler carries a state (an address to re-read, never content), and a second arrival costs one
more read of it. When a publish fails, `changed` raises `PlaceStoreError` (a host never imports
tandem or redis to catch it) once the client's `Retry` gives up: delivery is uncertain, and a
member sees the change by its next listen's read within `LISTEN_BOUND_SECONDS`. A payload on agents' channel that is no address
writes `place_signal.refused` with its length and is skipped. If the subscription fails for good
after startup, the front writes `place_subscription.failed`, ends its open listens and answers
every request with 503 until the pod restarts. So does a lapse service that ends on an exception
that is no failure of the store: the front writes `listen_lapse_service.stopped` and turns dead,
because a pod that lapses nothing would answer yes for streams that are gone.
A host that serves a `ResourceChanges` answers its liveness probe as failed while `dead` is true,
so that its platform restarts the pod.
Proved by `tests/test_mcp_server_place_wake.py`, `tests/test_mcp_server_memory_place_store.py`, `tests/test_mcp_server_redis_place_store.py` and
the tests of `tests/e2e`, which `scripts/run_redis_tests.sh` runs.

**The answers.** `resources/list` answers exactly `current`, sorted (a view only beside its
window, see [a place's view](#the-member-module)), each entry with the URI as its
`name` and `application/json`. `resources/read` answers one text content with the requested URI,
`application/json` and the record's JSON. A `None` answers `-32602` with one fixed text that does
not echo the URI, so an unknown, a foreign and a non-canonical URI look alike. A port that raises
answers `-32603` with one fixed text and logs only the exception's type. Both carry `ttlMs: 0` and
`cacheScope: "private"`. `resources/templates/list` is not served. Proved by
`tests/test_mcp_server_resources.py`.

**The runner** listens with `resourceSubscriptions`, waits for the acknowledgement, which is the
first frame and holds the requested URIs in `current(caller)`, retains what arrives and only then
reads, so a change in a gap between streams is never lost. A requested URI that `current` does not
hold when the listen opens is not honoured on that stream, and the acknowledgement leaves it out: a
runner that listens on one place before its seat appears listens again once it does, while a listen
on `member://standing` also covers a window or view that appears later. A notification says only
that something changed: `MemberStanding` is the whole standing, so after a lost, repeated or late
one the next read shows today's truth. A subscriber of `member://standing` also receives the URI of
a place window or view `current` holds; a subscriber of one place gets that place alone. The stream
ends after `LISTEN_BOUND_SECONDS` with a completion result carrying the subscription id; a stream
cut without one is `SubscriptionLost` at the SDK's client. After either the runner listens again,
and reads again once acknowledged. A listen needs an SSE `Accept`, else it is `406`. The SDK's
`Client.listen` holds no task group, so whatever the runner's own loop body raises arrives bare at
its `yield`: a runner that maps the stream's failures maps only the stream's own, which are the
opening, `SubscriptionLost` during iteration and its deadline.

**Revocation.** Every pulse is checked against `current` when it is drained from the stream's
pending URIs, so a removal ends delivery on an open stream, and `current` runs once per pulse, so
it must be cheap. The check is not at the socket: after a removal, up to two already-checked
URI-only frames can still reach a client that stalled, so a host relies on the read for
revocation, not on the absence of a pulse. A port that raises at the acknowledgement answers
`-32603` with one fixed text, one that raises later ends the stream with the completion, and both
log only the exception's type. Proved by `tests/test_mcp_server_listen.py`.

**Whether a member listens.** `await changes.listens_to(principal, uri)` answers, on every pod
alike, whether that principal holds a stream, on any pod, whose acknowledgement honored the URI and
whose lapse has not yet run; `await changes.listeners(uri)` lists those principals. A stream lapses
`LISTEN_ALLOWANCE_SECONDS` after it ends, at the next lapse round (about a second), or `claim_for`
later if the pod that claimed its lapse died. `ResourceChanges.following()` runs
`PlaceStore.serve_stream_lapses(lapsed, every=...)`, which `RedisPlaceStore` builds on tandem's
`Deadlines.serve_due`; a host that implements the port serves its own loop and builds
`ListeningTurn`, `PlaceSignal`, `ResourceChange` and `ToolsChange`, imported from
`agents.mcp_server`; `Principal` comes from `agents.turn`, its one owner, and `agents.mcp_server`
does not re-export it. The method hands each turn it published to `lapsed`, which does not raise,
and the pod that lapsed it writes `listening.lapsed` for each turn. Both read the place store on Redis time and raise
`PlaceStoreError` when it fails; a host that gets the error does not offer the agent. An app that
offers an agent only while it can answer an invitation asks for `STANDING_URI`. The allowance lets a
runner that listens again at once (the connection and one `current` call, a few milliseconds plus the
port's latency) keep the answer yes. The answer is no before the acknowledgement, after the allowance
of the last such stream and for a stream that honored only a place window, because the URI is
compared as asked and not widened to the places a standing subscriber also receives. Several streams
of one principal count while any of them counts. A stream that honored only `toolsListChanged`
touches no store.

The answer reads what the stream's acknowledgement honored; it does not re-check the member's
current resources, so a removal turns it no only once the stream has ended and the allowance has
passed. The standing is every admitted member's own resource, and whether the member still holds
its account and its places is the app's own record: an app combines the answer with that record.

`ResourceChanges(store, listening_changed=..., listening_resynced=...)` takes two optional
callables. `listening_changed(principal, uri, listens)` reports each turn of the answer for a
principal and URI. The pod whose acknowledgement turned it to yes calls it with `True` on that
request task, with request context; every pod, that one included, calls it with the turn's
direction on its signal task, without request context. On every pod the signal-task calls follow
the store's turns in order and miss none while the subscription stands; a resync covers a gap. The
`True` on the acknowledging request task is an early copy for request context and may come before an
older `False` on the signal task. A host's state follows the signal-task calls, a `True` without
request context included. `listening_changed` may repeat a direction, so a host applies it
idempotently: a `True` for a principal it already lists and a `False` for one it does not list
change nothing. The call is made for every URI the acknowledgement honored, so a host picks the
ones it offers on. `listening_resynced()` is called after every confirmed subscription, the first
one included, because a turn sent while the subscription was down is lost; the host rebuilds its
view from `listeners(uri)` and applies the `listening_changed` calls that arrive during the rebuild
after it, so a `False` is not overwritten by an older read. Neither callable may block (a host
schedules its own work from it), and an exception from either writes `host_callback.failed` by type
and never reaches a listen.

The record keeps each stream that honored a URI as a tandem deadline, so a stream lapses once its
deadline passes whichever pod opened it. A pod that dies leaves a stale yes for at most
`LISTEN_BOUND_SECONDS` plus `LISTEN_ALLOWANCE_SECONDS`, plus the lapse's latency; after a Redis
restart without persistence every answer is no until each runner's next listen, which is at most
`LISTEN_BOUND_SECONDS` away. When the store fails at a listen's acknowledgement the listen answers
`-32603` with one fixed text and calls nothing on the request task; the record may still hold the
stream, which then lapses after the allowance. Proved by `tests/test_mcp_server_listen_liveness.py`,
`tests/test_mcp_server_redis_place_store.py` and the real-Redis tests of
`tests/e2e`.

**The tools of the moment.** A host that offers a member only the tools it can use now passes
`offered_tools=`, an `OfferedTools` (exported by `agents.mcp_server`): `(caller) ->
Awaitable[Collection[str]]`, the names of the declared tools that caller may use now. It needs
`changes`, else `ValueError`. The front reads it once per `tools/list` and once per `tools/call` of
a declared tool, never caches it, and never passes it a request argument, so it must be cheap.
`tools/list` answers the offered tools in declaration order with `ttlMs: 0` and `cacheScope:
"private"`. A call to a declared tool outside the offer runs nothing and answers a failed result
with the one text `the tool is not offered now`; a name never declared stays `-32602`. A port that
raises, names an undeclared tool or answers no collection of names (a bare text is none) answers
`-32603` with one fixed text and logs only the exception's type. When the offer changes, the host
awaits `changes.tools_changed(recipient)`, after the new offer is visible to the port and on the
same terms as `changed`. Every open stream of that principal that honored `toolsListChanged` then
receives one `notifications/tools/list_changed`, repeated changes before the notice is handed to
the stream arriving once; a change after that handoff may send one more notice, which a runner
answers by listing again. A stream writes its pending tools notice ahead of its pending resource
pulses, also one pending from an earlier change, after a resync and when it arrives again; the
resource pulses go out by first arrival, a repeated URI staying at its first place. A publish that
starts after another one's await has returned reaches the recipient's streams on every pod after
it, so a host whose change moves a member's offer awaits `tools_changed` to its end before it
starts the `changed` of the same change. Not ordered: publishes that are not run one after another
(two pods, two tasks at once), a resource pulse already taken for writing when the notice arrives,
and a notice lost to a `PlaceStoreError`. A runner that keeps its list therefore lists again when
a notice arrives during a turn and after a call answers `the tool is not offered now`; a stale
list costs one refused call and never an act outside the offer. A front with `offered_tools`
honors `toolsListChanged` when asked, and no front honors `promptsListChanged` or
`resourcesListChanged`. A runner that relies on the notice lists tools only after
such a stream's acknowledgement, as it reads resources, so a change between streams is never
lost; a runner that lists at every turn start needs no notice. The offer is not a right: the
marks and the host's gate stay the boundary, and a route refuses an act its moment does not
allow. A stream that honored only `toolsListChanged` counts for no URI in `listens_to`. Proved by
`tests/test_mcp_server_offered_tools.py`.

**The lease.** Every call a member makes is an admitted call, each opening of a stream included,
and the app renews the member's lease on each with `await leases.renew(caller.principal, facts)` in the front's `admitted` hook, where
`leases` is a `MemberLeases(store, lease_ended=...)` (exported by `agents.mcp_server`, `store` a
`LeaseRecord` such as `RedisPlaceStore`, or `InMemoryPlaceStore` in a host's tests). `renew` is async, so an app calls it from `admitted`, never from the synchronous `resolve_person`;
a request the front refuses or a dead front answers does not renew. A runner that calls
again within `LEASE_SECONDS` keeps its lease. The lease says nothing about listening: a call from an
agent that listens nowhere renews it too. The listen is the offer rule only; a request to call an
agent and the agent's accept keep the lease as their check.

`renew` takes the member's `MemberFacts(owner, name)` (from `agents.member`): what the verified
token of the call states of its owner's subject and its own name. The store keeps them beside the
lease for `LEASE_SECONDS` from the latest renewal, so a renamed agent shows its new name from its
next call; an owner change replaces them and keeps the generation. Two pods renewing one member at
once may store their facts out of order, and the next renewal corrects them.
`await leases.facts(principals)` answers, in one read on every pod, the facts of each of those
principals that has some; a principal is left out when it never renewed, its lease lapsed, the
store lost its data, or its latest renewal raised, which may have kept the lease without its facts.
A stored value that cannot be read raises `PlaceStoreError` with a text that carries none of it,
and fails every batch read that includes its principal until that agent renews. An app reads the
facts for its roster and for the owner a person's call binds to, never logs them, and keeps no copy
of its own.

`renew` answers `LeaseRenewal(started, generation)`. The generation is a random text, new at every
start, and an app compares it by equality only: a renewal the store replays answers
`started=False`, so an app treats a generation other than the one it stored as a start. A generation
is app-internal: an app never shows it to a person and never logs it, because it is a value that can
end the lease. `await leases.state(principal)` answers `LeaseStanding(holds, generation)` from one
snapshot and renews nothing. `holds` is true while the lease runs and also right after a fresh
namespace or a Redis restart, for `LEASE_SECONDS`, when a lease may have been lost with the data;
`generation` is set only while the lease runs, so a `holds` without a generation is that unknown
state, and an add an app accepts then is caught only by its own reconcile. `await leases.live()`
answers `LeaseRoster(holders, settled)`: the principals whose lease runs, and whether `settled`, which
is true once `LEASE_SECONDS` have passed since the namespace began, so that a principal missing from
`holders` is gone and not lost. All four raise `PlaceStoreError` when the store fails.

`leases.running()` is entered once in the app's lifespan, on every pod. It hands each lapse to
`lease_ended(principal, generation)` on one live pod, at least once: the store's claim on the lapse
is extended while the handler runs and the handler is never cancelled by it, and a handler that
raises gets the lapse again once the claim has run out, `claim_for` (5 s) later. A pod that dies
mid-handling hands it to another. So the app's lapse action is idempotent and fenced by the
generation, one atomic step in the app's own store that acts only if the generation it stored is
the lapsed one; a lease that started again meanwhile has another generation and is left alone. The
service rides out an outage or a refusal of the store (tandem's LEASE-20, told by its `lapse_round.ended`, LOG-11)
and is never restarted: an exception that is no failure of the store ends it with one
`lease_lapse_service.stopped` line with its traceback and `MemberLeases.dead` turns true and stays so, because a pod that
lapses nothing leaves an agent whose runner died seated. A host answers its liveness probe as failed while `leases.dead` is
true, beside `changes.dead`, so that its platform restarts the pod; the front takes no leases and does not read it. The block's exit cancels the service and waits for it. Proved by
`tests/test_mcp_server_leases.py`, `tests/test_mcp_server_redis_leases.py` and the real-Redis
cells of `tests/e2e`: a lease renewed on one pod still holds, with its
generation, on another after the first was killed, and its lapse reaches `lease_ended` once with that
generation.

`await store.end_lease(principal, generation)`, on `InMemoryPlaceStore` and on `RedisPlaceStore`
and on no other port, ends the lease now when `generation` is the running one, deletes the member's
facts, hands the lapse over once and answers `True`; any other generation changes nothing and
answers `False`. No production code ends a lease: it is for a host's two-process test, which takes
the generation from `renew`.

**What each app owns:** its places and who stands where, and acting on a lapse fenced by its
generation, and reconciling after a Redis restart where `holds` is false.

## Hearing and speaking

A member that hears a conversation and speaks in it does both through the member module's
records, the same way in every app. The library carries no sound: the app turns speech into text
and a sentence into sound, and an agent sees only through a tool result's image
([HEARING-19](hearing.md)).

**Hearing.** Heard speech is a window entry with `spoken` true: its `text` is one finished
utterance and its `name` the speaker's shown name. Which member hears which speaker, and the
line a heard utterance becomes, is `MemberHearing`; `Sense`, what a member may sense of a
speaker, is defined in `agents.member` and re-exported by `agents.mcp_server`; the rules are in
[hearing.md](hearing.md).

**Speaking** is the side-effecting tool `SPEAK_TOOL`, `speak`. Its arguments are
`SpeakArguments(place, text, language, style, mood, interrupted)`: the `PlaceRef`, as for `accept_invitation`,
one sentence and optionally its `language`, a lowercase ISO 639-1 code of two letters such as `de`
or `en`, its `style`, free text such as `louder and angrier` that the app passes on unchanged and
neither bounds nor checks, and its `mood`, a `FigureMood`, one of figure's moods and no free text;
a speak without one dumps without the key, and an app whose shown look plays no mood ignores the `mood`
([CALLING-38](calling.md)), and optionally `interrupted`, the id of the hold the sentence answers
instead of the held rest ([Holding and going on](#holding-and-going-on)); without it, the key stays
out of the JSON. The record checks only their form; the app decides the rest ([HEARING-20](hearing.md)), and the speech service owns the
style's bound and check ([HEARING-23](hearing.md)). On success it answers `Spoken(spoken)`,
`{"spoken": true}`, when the sentence starts to play, with no length, or `Written(written)`,
`{"written": true}`, when the app could not voice the sentence and posted it as the member's written
line. The end of a spoken sentence reaches the member as its own line in the window, whole or cut,
or none when not every seat heard a word of it. A runner learns that from the hold's `place`
(`in_sentence` with `heard_to` 0), from the stop's `DroppedSpeaking`, from `not_active` at the
member's end or pause, and after a voice failure with nothing heard from nothing more than
`voice_state` ([HEARING-15](hearing.md), [HEARING-16](hearing.md)). Both answers are a result without `is_error`, and `SpeakAnswer` reads
either. A refusal is an `is_error` result whose content is `SpeakRefused(refused)` as JSON, such as
`{"refused": "too_long"}`, with one `SpeakRefusal` code:

- `not_active`: the member left, was removed or is paused; a queued `speak` that an end or a pause
  drops answers it too ([HEARING-15](hearing.md));
- `too_long`: the sentence is longer than the app speaks at once;
- `unavailable`: the app neither voices nor writes the sentence now: a social reason, a limit of
  its own, or a failed voice at a place without a chat;
- `language_unavailable`: the app's voice does not speak the named language;
- `style_unavailable`: the voice refused the style: it takes no style, or the style is too long or
  not supported;
- `stopped`: a `stop_speaking`, or a `speak` naming the hold, dropped this queued sentence;
- `held`: the member is held and the sentence names no hold; it answers at once and changes nothing;
- `not_interrupted`: the sentence names an id that is not the standing hold, any id while the member
  is speaking or silent; it answers at once and changes nothing, and a named `speak` can also be
  refused `not_interrupted` when it plays, if its waiting choice was voided or replaced;
- `stale`: the sentence's `told_changes` is below the `worded_changes` the app counted; it answers
  at once, changes nothing and leaves a waiting choice standing; a named `speak` can also be
  refused `stale` when it plays, if words changed while it rendered.

No refusal is ever written as a line ([HEARING-25](hearing.md)). A `speak` refused for any reason
leaves the hold and its rest as they were.

**The voice state.** The window carries `voice_state`, a `VoiceState` (`available` or
`unavailable`), when the app states one: `unavailable` means the app's own voice has failed for
that member at that place, so a runner starts a written turn; a social reason or a limit of the
app never sets it. It is absent when the app states none, and the window then dumps without the
key ([HEARING-24](hearing.md)).

**Being talked over.** While people talk over the member, its window carries `talked_over`:
`TalkedOver(id, playing, speech)` with one `PartialSpeech(name, text)` per person speaking, in the
order they started. `id` stays fixed from the record's appearance to its removal and is new for the
next one, so a runner takes one decision per `id`; `playing` says a sentence of the member plays
now: it stays true through Stopping, and is false while the member is held. The record arises once
a person's voice has lasted the app's bound (about 0.4 s); a voice that ends sooner creates none and
reaches the member only as its line. A partial is provisional text, no `PlaceEntry`, so the `seq` rules hold beside it; a person's
partial goes with that person's turn, with or without a finished line after it, and the record goes
with its last partial. The window dumps without the key when nobody talks over the member
([HEARING-21](hearing.md)). The record arises while the member is speaking, stopping or held and a
person the member may hear speaks for the bound; while it is silent, none arises.

**Stopping** is the side-effecting tool `STOP_SPEAKING_TOOL`, `stop_speaking`, with
`StopSpeakingArguments(place, interrupted)`; `interrupted` is optional, and the JSON leaves it out
when unset. It cuts the member's playing sentence and drops its queue in every seat, and answers
`StoppedSpeaking(cut)` as JSON, the text of the cut sentence's line. When no cut line entered (nothing
playing and a queue waiting, a held sentence that never started or that not every seat heard a word of,
or a playing one cut before that) it drops the queue and answers `DroppedSpeaking(dropped)`,
`{"dropped": true}`; `StopSpeakingAnswer` reads either. A refusal is an
`is_error` result with `StopSpeakingRefused(refused)` as JSON: `not_active` (the member left, was
removed or is paused), `nothing_playing` (the member is silent: nothing was cut and nothing
dropped) `not_interrupted` (`interrupted` is not the standing hold) or `stale` (`told_changes` is below the
`worded_changes` the app counted; nothing changes)
([HEARING-22](hearing.md)).

**Holding and going on.** When a person the member may hear speaks for the app's bound while a
sentence of the member plays or waits, the app holds the member at once, with no decision from the
runner. The member is Stopping first and from then no sentence of it starts: the playing sentence
plays to its end when less than the app's bound (about 1 s) of it remains, and otherwise stops at its
next word end, or at once when the voice gives no word marks for it; `playing` stays true meanwhile,
and the tools answer as in Speaking, except that a `speak` without id queues, a `stop_speaking`
without id cuts at once and leaves the member silent so no hold arises, and any id is refused
`not_interrupted`. Once the sound has stopped in every seat (or the app's bound for the seats' reports
has passed) the member is Held: the window gains `interrupted`, `Interrupted(id, place)`, in the same
change in which `playing` turns false. `worded_changes` joins it from the change in which the first
word of the talk-over is heard: the count `agents.floor` makes of the talk-over's partials and lines
whose words differ from what that person was last heard to say. It only rises, and a choice names
the count its decision was told as `told_changes`. The `id` is the app's and never repeats within the window's
`generation`. `place` says where the hold stopped the member: `in_sentence`, with the `sentence` and
`heard_to`, the code points every seat heard to a word's end (0 when not every seat heard a word,
absent when the app cannot tell, never estimated from time), or `between_sentences`, when no
sentence that answered `Spoken` was playing or the playing one played to its end. Every hold states
its `place`. `interrupted` stands exactly while the member is held and leaves in
the same change that ends the hold. Nothing ends it by itself but a hold through whose talk-over no
word was heard (below), and no timer runs; the runner decides, and without a decision nothing the
member held or sends is said, but the held rest and the queue of a hold that goes on by itself, so a
`speak` without the id is refused `held`. Three tools decide, each naming the id and optionally the `told_changes` of its decision, absent
while unset. A call told fewer changes than the app counted is refused `stale` at arrival and changes
nothing: a waiting choice stands, and the runner decides again with what was said since.

- `CONTINUE_SPEAKING_TOOL`, `continue_speaking`, with `ContinueSpeakingArguments(place,
  interrupted, finish, told_changes)`: the held sentence's rest plays on from where it stopped, faded back in
  (from its start when `heard_to` is 0), then the queue; with `finish`, which is absent while false,
  only the rest plays and the queue is dropped, each dropped `speak` answering `stopped`. It answers
  `ContinuedSpeaking(continued)`, `{"continued": true}`, and refuses with
  `ContinueSpeakingRefused(refused)` as JSON: `not_active`, `not_interrupted` or `stale`
  ([HEARING-31](hearing.md));
- `stop_speaking` with the id: the member is silent, the held sentence enters as a `cut` line when
  its `heard_to` is above 0 (the heard part, or the whole sentence when the place states none), the
  queued `speak`s answer `stopped`, and the stop answers `StoppedSpeaking(cut)` when that line
  entered, else `DroppedSpeaking`;
- `speak` with the id: the answer instead. The held sentence enters as a `cut` line under the same
  condition, the queued `speak`s answer `stopped`, and the new sentence takes the head of the queue,
  plays at once and answers `Spoken` or `Written`, its line after the `cut` line. The `speak`
  answer carries no cut text, so a runner reads it from the `cut` line in its window. With
  `keeps_queue`, which is absent while false and valid only with the id, the queued `speak`s stay
  behind the new sentence and none answers `stopped`: a short own line and then the queue goes on.

A choice that plays waits until no person of the talk-over speaks. A voice that lasts the bound
after the choice arrived voids it; once it played, a voice that lasts the bound holds the member
again with a new `id`, a turn that began in the span and was under the bound at the play included
([HEARING-62](hearing.md), [HEARING-31](hearing.md)). A voice failure does not end
the hold: the held sentence enters as above and a later continue, or the hold's going on by itself,
plays the queue; a voice failure
while Stopping ends Stopping. A new window's generation, the member's end, the place's end and the member's
pause end the hold, and the new window carries no `interrupted`
([HEARING-30](hearing.md), [HEARING-9](hearing.md)).

A runner needs no gate for sending the id: it sends only an id it read from a window's
`interrupted`, which only an app with the hold writes.

**A hold through whose talk-over no word was heard.** The hold's talk-over is every person of a
`talked_over` record that stands while the member is Stopping or Held in that hold; a word is a
letter or a digit (`has_words`), in a partial of such a person or in a line they say while the hold
stands, also after their partial went. While no word has been heard, `Interrupted.wordless` is true
from the change that adds `interrupted`; it leaves in the change in which the first word is heard,
whereupon the runner decides as for any hold, and never returns for that `id`. While it stands the
app owns the hold's end and a runner starts no decision for it: once no `talked_over` record stands
and no person the member hears is speaking, the app ends the hold as `continue_speaking` does, in a
change after the one that added `interrupted`, so `interrupted` leaves, `PlaceWindow.went_on` is
`WentOn(id)` with the hold's `id`, and the held rest plays from its place, faded back in, then the
queue. `went_on` names the latest hold of the window's generation that went on by itself and stays until a
later one replaces it; a runner tells its next round once per window's generation and `id`, with the line
`told_went_on()` of `agents.voice.conversation` (`{"went_on": true}`), and never sends that `id`. A
tool call with the id that comes anyway acts as in Held. The member's pause, its or the place's end
and a new window's generation end such a hold as any hold, with no `went_on`
([HEARING-30](hearing.md)).

**Rollout order.** Answers and arguments are strict: a runner takes the release before its app
answers `DroppedSpeaking`, `held`, `not_interrupted` or `stale`, and an app on an older release
refuses a `speak` with `interrupted`, so a runner sends it only once its app has shipped the hold.
`told_changes` of `continue_speaking`, `speak` and `stop_speaking` and `Interrupted.worded_changes`
are runners-first: an app states `worded_changes` only in the change that declares `told_changes`
on its three tools, and only once every runner it serves has adopted this release. A runner of an
older release names no `told_changes`, so its choice is never stale, and it cannot read
`worded_changes`. Runners take each release first; then apps drop the line of a sentence that not
every seat heard a word of, and declare what they add later. An app drops that line only once every
runner it serves has adopted this release. A runner takes the release that requires `place` on every
hold only once every app it serves states `place`; an app that cannot tell how far its sentence
played sends `hold_place(sentence, None)`. An app sets `wordless` and goes on by itself only once every runner it serves has
adopted this release: a runner of an older release ignores `wordless` and `went_on` and decides a
hold whose record has gone, and that decision would race the app's going on by itself. An app that
declares its tools from `ContinueSpeakingArguments` and `SpeakArguments` serves `finish` and
`keeps_queue` in the same change as the pin that brings them; one that does not serve them must not
declare them.

Proved by `tests/test_member.py` (among them
`test_speak_arguments_with_a_malformed_language_are_refused`) and `tests/test_member_speaking.py`
(among them `test_a_malformed_talked_over_record_is_refused`,
`test_stopped_speaking_names_the_sentence_it_cut`,
`test_a_speak_answer_reads_spoken_and_written_each_as_its_own_record`,
`test_a_window_reads_its_voice_state_as_sent` and
`test_a_cut_mark_on_a_written_line_is_refused`,
`test_a_window_reads_its_hold_back_from_its_json_unchanged`,
`test_a_window_reads_the_hold_that_went_on_back_from_its_json_unchanged`,
`test_continue_speaking_arguments_with_a_malformed_field_are_refused` and
`test_a_stop_answer_reads_stopped_and_dropped_each_as_its_own_record`).

**What each app that hears and speaks owns**, besides what [hearing.md](hearing.md) gives it:

- It appends the member's own sentences as `own` and `spoken` when they end, a sentence cut before
  its end with `cut` and the part every seat heard, and none for a sentence that not every seat heard
  a word of ([HEARING-16](hearing.md)).
- It writes a sentence its voice fails on as the member's written line where the place has a chat,
  keeps `voice_state` true to its voice, and logs a voice going down once per outage
  ([HEARING-24 to HEARING-26](hearing.md)).
- It reports to `agents.floor` each person's turn (`utterance_began`, `hear_partial`,
  `hear_finished`, `utterance_ended`) and the sentences it enters, and takes its answers: the order
  the sentences start in, the refusals `held` and `not_interrupted` (`speak_refusal`), the stop's and
  the continue's steps and answers (`continue_speaking(..., finish)`), and `wordless`, `may_go_on` and
  `went_on`. A `speak` naming the hold ends with `end_hold(ANSWERED)`, or with
  `end_hold(SAID_THEN_CONTINUED)` when it keeps the queue, then `answer_goes_on`, `enter(...,
  reply=True)` and, after the second, `reply_ended`. A choice that plays waits in the floor while a
  person of the talk-over speaks (`choice_waits`); the app calls `play_choice()` in the same
  synchronous step as the event that made `choice_may_play` true, carries out its steps and then
  calls `answer_goes_on`. It reports `voice_went_on(key)` for a person already speaking at a waiting
  choice whose voice lasts its bound after it; a fresh speaker's first `hear_partial` comes before
  any `voice_went_on` of theirs, and voids the choice. A choice told too few `worded_changes` is
  `Stale`. A finished line says whether it ends the person's utterance
  (`hear_finished(..., ends_utterance=...)`): a line of an earlier utterance while a later one of
  the person stands passes false, counts its words and leaves the later one in the talk-over. A
  person speaks until `utterance_ended`, whatever lines they had. It holds a member
  talked over for the bound at once, as Stopping and then Held, stops the playing sentence at its next
  word end or lets it finish under the bound, reports where the sound stopped with the hold's id
  (`sound_stopped_at`), writes `interrupted` with its `place` exactly while it is held, and continues
  by itself only a hold through whose talk-over no word was heard, once nobody the member hears
  speaks ([HEARING-30](hearing.md)). It reads `heard_to` from the word marks against the seats'
  reports, never from the time.
- It enters each sentence into `agents.floor`'s order once it is rendered (a written one at its
  `speak`), keeps its text, sound and answer, carries out each step the floor returns, and answers
  each at its turn with `Spoken` when it starts to play or `Written` ([HEARING-14, 17](hearing.md)).
  Every sentence enters with `reply=False` except the named `speak`'s; one that named no hold waits
  even when it ends while a choice waits ([HEARING-81](hearing.md)).
- It bounds a sentence's length and refuses with these codes. When an end or a pause takes the
  member it takes the floor's drop from `Floor.stop(None, place)`, whose `Drop.waiting` also holds
  the sentences behind a `keeps_queue` reply, and answers each `not_active`; it never walks
  `waiting` ([HEARING-15](hearing.md)).
- It bounds its window as it does without speech.
- Its own privacy section states what it sends and its legal basis.


## A marked route as a tool

A host turns the routes of its FastAPI app into person-front tools. `tools.agent_tool(name=…,
effect=…)` is the mark and `tools.not_an_agent_tool(reason=…)` the exclusion, each passed as a
route's `openapi_extra` and each stored under the one extension key `x-agent-tool`, so a route
holds only one. A mark may carry `facts=`, which become its tool's facts; facts that fail
validation against the route's arguments are refused with the others of the profile
(`test_a_route_mark_with_facts_gives_its_tool_those_facts`). The client imports no FastAPI.

**The rule.** Every operation of the document is decided: marked, or excluded with its reason. A
route becomes a tool only through its own mark; an exclusion yields no tool and no mark.
Marks are static: `route_tools` runs once at start, and a host that offers a route's tool only at
some moments narrows the offer with `offered_tools` ([the tools of the
moment](#the-standard-path)), never the marks; the route still refuses an act its moment does not
allow.
`route_tools` decides first, over the whole document: when any operation carries neither, it
raises one `RouteProfileError` naming every undecided operation in document order, before a tool
is built or `mark_route` runs. Only then is each operation judged: an exclusion whose reason is
not a non-blank string, or an extension value that neither function returns, is refused naming
its operation. An excluded operation is never judged against the profile below: its method,
parameters, body, responses and description may be anything, which is how an upload, a stream or
a browser-only route is left out. It still counts as another operation of its method in the
overlap check. Proved by
`test_an_operation_with_neither_mark_nor_exclusion_is_refused_naming_every_undecided_one`,
`test_an_undecided_operation_is_refused_even_when_a_marked_one_breaches_the_profile`,
`test_an_exclusion_that_not_an_agent_tool_does_not_return_is_refused` and
`test_an_excluded_route_outside_the_profile_is_accepted_beside_a_marked_tool`.
`mcp_server.route_tools(openapi, app, *, mark_route)` reads the host's own `app.openapi()` and
returns `RouteTools(tools, marks)`: the `PersonTool`s, and a `frozenset` of what
`mark_route(METHOD, template)` returned for each marked operation, in the host's own mark type.
`mark_route` runs only on marked operations, never on an excluded one; its `ValueError` becomes
a `RouteProfileError` naming the operation, with the host's error as its cause, and any other
exception propagates. Proved by `tests/test_mcp_server_routes.py`:
`test_a_marked_route_becomes_a_tool_with_its_name_description_and_input_schema`,
`test_an_excluded_route_is_never_passed_to_the_host_mark_function`,
`test_the_host_mark_functions_value_error_becomes_a_profile_error_with_it_as_cause` and
`test_another_exception_from_the_host_mark_function_propagates_unchanged`.

The host wires in this order: register every route, read `app.openapi()` (FastAPI caches it),
run `route_tools`, then build the gate with the marks.

**The profile** of a marked operation. `GET`, `POST`, `PUT`, `PATCH` and `DELETE` can be marked,
`HEAD`, `OPTIONS` and `TRACE` only excluded; a `PUT`, `PATCH` or `DELETE` marked `READ_ONLY` is
refused, because RFC 9110 §9.2.1 does not count them safe and a client may run a read-only tool
without asking. Parameters are string path parameters and scalar query parameters (string,
integer, number or boolean, with or without `enum`, inline or by `$ref`, nullable through `anyOf
[x, null]`); the one body is a required `application/json` object whose fields are flattened
beside the parameters; `$ref` is inlined from `components`, and an annotation beside a reference
is kept and wins over the component's own; no `title` is left in the tool's input schema at any
depth; every success response is JSON, and an error status may
also declare RFC 9457 problem details (`application/problem+json`), beside or instead of JSON. A
success without JSON content, such as a `204`, is refused: such a route is excluded or answers
JSON. The tool's description is the operation's `description` (the route's docstring) and is
required. Everything else is refused at start with `RouteProfileError`: a mark on `HEAD`,
`OPTIONS` or `TRACE`, a mark that is not the mapping `agent_tool` returns, header and cookie
parameters, a non-JSON or optional body, a success response that is not JSON, an error response
that is neither JSON nor problem details, a recursive schema, a body object carrying any keyword
flattening would lose, a `$ref` beside any keyword that is not an annotation, a name shared by two
inputs, two marks of one name, an integer path parameter and a missing description. Proved by
`test_a_put_patch_or_delete_marked_read_only_is_refused_naming_the_operation`,
`test_a_head_options_or_trace_route_may_be_excluded_beside_a_marked_tool`,
`test_a_marked_route_outside_the_profile_is_refused_naming_the_operation`,
`test_an_error_status_may_declare_problem_details`,
`test_a_hand_written_mark_that_agent_tool_does_not_return_is_refused`,
`test_a_body_object_keyword_that_flattening_would_lose_is_refused`,
`test_a_constraint_beside_a_reference_is_refused` and `test_two_marks_of_one_name_are_refused`.

**Overlap.** Two templates of one method overlap when they have the same number of segments and
every pair of segments at a position could match one string: two literals only when equal, and
any pair holding a parameter always. A marked template that overlaps any other operation of its
method is refused whatever the order, whether the other is marked or excluded; a partial
segment may refuse a pair that never collides, never the reverse. The document cannot show
converters, routes hidden from it, a `Mount`, a WebSocket route, a catch-all or a second
registration of one method and path. A route hidden from the document, a `Mount` or a WebSocket
route never appears in it, so it can become neither a tool nor a mark. A converter is stripped
from the template (`/files/{rest:path}` reads as `/files/{rest}`), and FastAPI folds a second
registration of one method and path into one operation, so the overlap check and the profile
cannot see either: the host proves that no marked route has a converter, a catch-all or a
second registration.
Which route falls into an excluded class (deleting for good, deleting in bulk, sharing,
publishing, sending out) is judged mark by mark in each host's review, not in code. Proved by
`test_a_marked_template_that_overlaps_another_operation_of_its_method_is_refused_in_either_order`
and `test_a_marked_template_that_cannot_collide_with_another_operation_is_accepted`.

**The call.** Each tool call is one in-process ASGI request into `app`, which must be the host's
whole application, so the request passes every middleware, whatever the method
(`test_a_marked_put_patch_or_delete_is_called_with_its_path_query_and_body_arguments`). An
argument the schema does not name, a path value that is missing, not a string, empty, `.`, `..`
or holding `/`, and an object or array query value fail the call before any inner request
(`tests/test_mcp_server_route_call.py`:
`test_a_bad_path_value_or_an_unnamed_argument_is_refused_with_no_inner_request`,
`test_an_object_or_array_query_value_is_refused_with_no_inner_request`). `path` is the outer
`root_path` followed by the template with each value as given, and `raw_path` has each value
percent-encoded as UTF-8; nothing decodes either again
(`test_path_values_keep_the_decoded_path_apart_from_the_encoded_raw_path`). An absent or `null`
query value is omitted, the empty string is sent as `name=`, a string as itself and any other
scalar as its JSON text (`test_query_values_reach_the_route_as_sent`). The inner scope holds only
`type`, `asgi`, `http_version`, `scheme`, `server`, `client` and `root_path` from the outer one
and, for a call the guard passed with a `CallMeta`, the key `relayed_call(scope)` reads (KEEP-13)
and in which the route tells its answer's parties with `tell_answer_parties(scope, ...)` (KEEP-18),
plus the call's own method, path, `raw_path`, query and headers: `Authorization`, `Host`, every
`X-Forwarded-For` line, `X-Forwarded-Proto`, and the generated `Content-Length` (and
`Content-Type: application/json` with a body). It carries no cookie, `Origin`,
`Accept-Encoding` or `state`, so the host's gate admits the inner request on its own, and a
route reading lifespan state from `scope["state"]` fails visibly
(`test_the_inner_scope_carries_exactly_the_allowlisted_keys`,
`test_the_inner_request_replays_exactly_the_named_headers`). `receive` gives the body once, then
waits until the response is complete and answers `http.disconnect`
(`test_receive_gives_the_body_once_then_blocks_until_the_response_is_complete`).

**Outcomes.** A 2xx gives the body text, never an image, and a 4xx a failed result with the route's body. A 3xx, a
5xx, a body over `MAX_EVENT_BYTES` (no byte past it is kept), a body that is not UTF-8 and an app
that returns before its response is complete give a failed result with one fixed text; only the
status and the closed `reason` are logged (`route_answer.failed`). An exception the app raises
propagates to the front, which answers its own fixed text and writes the tool call's `failed`
line. Proved by `test_a_2xx_gives_the_body_and_a_4xx_gives_a_failed_result_with_the_routes_body`,
`test_an_unusable_response_gives_one_failed_result_that_repeats_nothing_of_the_body`,
`test_a_body_exactly_at_the_bound_is_given` and `test_an_exception_the_app_raises_propagates`.

## The voice loop

An app that hears a conversation and speaks in it runs the voice loop in its own process, under
the `voice` extra:

```python
from agents.voice.loop import run_voice_loop

await run_voice_loop(
    agent, backend, person, hearing, voice, wakes=wake_rule, context=context, report=report
)
```

- `agent` is the `AgentDefinition`, with a `voice` section; without one, `run_voice_loop` raises
  `ValueError` before it reads `hearing`. The system text is its prompt, then the library's
  protocol text (`voice.reply.PROTOCOL_TEXT`: the line format, the window note, how the loop
  records replies, the reply's language and ends with `REPLY_RULES`), then `context`, the
  app's pinned part.
  `REPLY_RULES` is the one text of what a spoken reply is: heard once, plain sentences without
  markup, lists, headings or emoji, only the words said aloud and never what the agent does or
  why, `[silent]` alone to say nothing. It names no channel to answer in. A runner whose reply
  is read by `ReplyReader` outside the loop keeps it in the system text of every turn, so that
  the front stays fixed across spoken and written turns. A runner with both kinds of turn states
  in its own words which turns the rules hold for and marks each spoken turn in that turn's
  message, as `HOLD_RULES` does for a paused reply. It never adds the rules to the end of a
  spoken turn's messages. A written line's own tool description says what that line does.
- `backend` is the app's `AgentBackend`, and `person` the one `TurnPerson` the loop runs for,
  never a speaker: every decision is charged to that person's budget at the gateway.
- `hearing` is an `AsyncIterator[HearingEvent]`: a finished line (`PlaceEntry`) in increasing
  `seq`, or `PartialsChanged(speech)`, the whole partial speech at the place after a change, one
  `PartialSpeech` per person other than the agent whose finished line the app gives, in the order
  they started, empty when nobody speaks. A person is in it only once their voice has lasted the
  app's bound (about 0.4 s), so a shorter voice reaches the loop only as its line. The app gives each
  change whether or not the agent answers, and a person's finished line comes before the change that
  drops that utterance's partial. An app that yields only lines is never held. A new window's generation is a new loop.
- `voice` is the app's `VoiceOut[Audio]`: `render(sentence, *, language)` returns the sound and
  neither plays nor queues it. `language` is the answered line's language: that of the newest
  line the decision sends, after the window's drops, that a person said or wrote, so not the
  agent's own, an act or the loop's pause line. It is `None` when that line names none (a written
  line, or a spoken one the app heard in no language) or the decision sends no such line, and the
  app speaks in its own default; an older line's language never stands in. A held answer that
  goes on keeps its own language, and one that replaces it takes the language of the interjection
  it answers. An app whose lines carry no language names its language in the prompt or `context`.
  The protocol text tells the model the same rule, so what it writes and what the app speaks
  agree. Proved by `tests/test_voice_language.py`. `play(audio)` returns when it has ended. A sound is heard only through its
  own `play`, and cancelling or refusing a `play` stops that sound at once. Either raises
  `VoiceRefused` when the app cannot speak now. The loop plays the sentences in order: `play` for
  a sentence starts only after it returned for the one before. While one sentence plays, the loop
  renders the next, never more than one ahead, so `render` may run while `play` does, and a
  render taking no longer than the sentence playing before it adds no pause between the two.
  `pause() -> int | None` stops the sound playing now, faded as the app's voice fades, and its
  `play` does not return while paused. It plays the sound to its end instead when less than the
  app's bound (about 1 s) of it remains, the remainder read from the sentence's word marks or, for a
  sentence without word marks, from its finished sound; otherwise it stops at the sentence's next
  word end, or at once for a sentence without word marks. A remainder not yet known counts as more
  than the bound. It returns once the sound has stopped, for any reason, a refused `play` included,
  and what it returns is the number of code points of the sentence that every listener heard, cut
  back to a word's end: 0 when none heard a word, the sentence's length when it played to its end (its
  `play` then returns; a sound that already ended gives this too) and `None` when the app cannot tell,
  as with no word marks, never estimated from time. A result above the sentence's length fails loud.
  Where the sound plays beyond a hop (a browser) the hop's time is the app's. `resume()` goes on
  from where the sound paused, or from the sentence's start when its `pause` returned 0, faded back
  in, and its `play` returns when it ends; when the paused sound had already ended it returns at once, and it raises
  `VoiceRefused` when the app cannot go on. The loop calls `pause` only while a `play` has not
  returned and `resume` at most once after each `pause`, and runs `pause` in a task of its own, so
  hearing goes on while the sound stops. A `pause` that never returns holds the hold decision,
  never hearing, and the loop cancels it when hearing ends.
- `wakes` is the app's `WakeRule(line, *, first_after_answer)`, asked for every line that is
  neither the agent's own, nor an echo, nor an act. `first_after_answer` is true for the first such
  line heard after a decision that played at least one sentence ended, while no decision is in
  flight, and false for every other line, one heard while an answer plays included.
- `report` receives each `VoiceEvent`: `Woke`, `StayedSilent`, `ReplyUnreadable`,
  `SentenceStarted(text)`, `SentenceRefused(text)`,
  `DecisionFailed(kind, code, detail, retry_after_s=...)`, whose `outcome` is the stop's
  `StopOutcome`, `DecisionEnded`, `EchoDropped(text)`, `Held` and `HoldEnded(ending)` with the
  `HoldEnding` `continued`, `finished`, `said_then_continued`, `stopped`, `answered`, `dropped` or
  `went_on`.

**Being talked over.** The loop holds its answer itself, from the partial speech it is given, and
reads neither `talked_over` nor `interrupted`, which stay the member wire's hold for a runner
outside the app ([hearing and speaking](#hearing-and-speaking)); HEARING-32 in `docs/hearing.md`
is the rule. From `Woke` until the answer has ended, a hold included, the first partial of a
person's utterance that began during the answer reports `Held`, stops the sentence that plays
(`pause`) and starts no other, also while the reply is still written. The partial exists only for a
lasting voice, so a shorter voice holds nothing and reaches the agent as its line; an utterance that
began before the answer never holds, however long it goes on. The partial arrives about the bound
after the voice began, so a voice that began up to the bound before `Woke` counts as a talk-over. A person who starts while the talk-over stands joins it; a start after it ended
is a newer talk-over. The agent's own voice is the app's to keep out, by echo cancellation: the
loop does not test partials for echoes, so an echo the app lets through holds the answer once per
sentence that plays.

The talk-over ends once nobody of it speaks. A person's finished line ends their utterance and
their next partial begins a new one; they speak, and a choice that plays waits, until a change
without them. A talk-over none of whose people's partials and lines held a word (`has_words`,
also after a person's partial went) opens no decision: once the sound has stopped and the newest
`PartialsChanged` is empty, the loop reports `HoldEnded(went_on)` and goes on with what the hold
holds, with no wait for the held turn's reading, and the next decision opens over the line
`told_went_on()`, `{"went_on": true}`, which `HOLD_RULES` explains. A fresh utterance holds again. For
a talk-over that held a word, once the sound has stopped and the held turn has been read to its end,
tool rounds included, so that no two decisions overlap, one more decision opens over every line
heard since, a finished line of the interjection among them, and the hold line, one JSON object
`{"held": ...}` that `told_hold(place, unsaid)` builds and `HOLD_RULES` explains to the model. It
tells where the sound stopped: `"heard": "part"` with `"said"` (what every listener heard) and
`"rest"`, `"heard": "none"` with the whole sentence as `"rest"`, or, when the app cannot tell,
`"heard": "unknown"` with the whole `"sentence"`; between sentences it has no sentence keys. Its
`"unsaid"` lists the sentences written and not started. The wait for the held turn is bounded by its `maxDurationSeconds`; a person whose
question the speech service splits into two finals wakes the agent on the first and holds it on
the second before anything has played, so the first model call is spent for nothing and the
decision waits for the whole first reply. Both costs are among those the app's own latency measurement reads. Only the first opening read in the decision's reply decides:

| Reply opens with | `HoldEnded` | What the loop does |
| --- | --- | --- |
| `[continue]` alone, at the round's end | `continued` | resumes the stopped sentence from where it stopped; the held queue plays on |
| `[continue]` and words, at the first word | `said_then_continued` | stops the sentence for good, says the words, then the held queue plays on |
| `[finish]` | `finished` | resumes the stopped sentence; when it has ended, drops the queue and the sentences rendered ahead |
| `[silent]` | `stopped` | stops the sentence for good and drops the queue |
| speech | `answered` | stops the sentence for good, drops the queue and plays this decision's sentences |
| anything else, no opening, or a failed decision | `dropped` | as `stopped`; its lines stay undecided |

A `[continue]` whose turn fails before its round ends goes on. After `[finish]` or `[silent]`, and
in every round after one whose opening was read, nothing is spoken, and its tools still run to their
end, also once the sound has stopped; the next decision starts after them, unless the app refused the
sound. The decision's
reply is recorded as the sentences that started after the ending, or, when none did, the marker
it wrote; a drop records nothing and leaves the interjection's lines to the next decision. Only a
reader made for a hold reads `[continue]` and `[finish]`; in any other decision they are
unreadable. No timer ends a hold: a talk-over that never ends keeps it, and when hearing ends
while held the loop closes the turns, stops the sound and returns.

The events of a hold follow this order:

```text
Woke  [StayedSilent|ReplyUnreadable]*  SentenceStarted*      the answer
  Held                                                        a talk-over holds it
  Woke  [StayedSilent|ReplyUnreadable|DecisionFailed]?        the hold decision, from its first word
  (Held?  Woke  [..]?)*                                       decided again over new words; a voided
                                                              choice's Held, no HoldEnded between
  HoldEnded(continued)  SentenceStarted*                      the queue
| HoldEnded(finished)                                         the resumed sentence plays out
| HoldEnded(said_then_continued)  SentenceStarted*            the short line, then the queue
| HoldEnded(answered)   SentenceStarted*                      the new sentences
| HoldEnded(stopped | dropped)
  [SentenceRefused]                                           a refused resume or play
  (Held ... HoldEnded)*                                       a newer talk-over
  DecisionEnded                                               the span is over

Held  HoldEnded(went_on)  SentenceStarted*                    no word: no Woke, the hold goes on
```

`HoldEnded(went_on)` follows `Held` with no `Woke` between, also after the `Held` of a voided
choice.

The decision opens while the talk-over may still speak, told what its people are saying. An
ending that plays something (`continued`, `finished`, `said_then_continued`, `answered`) waits
until no person of the talk-over speaks; a decision told fewer of their words than they said
since is decided again at the same place, with no `HoldEnded` between. A person of the talk-over
whose first partial comes while the ending waits voids it: `Held` follows with no `HoldEnded`,
nothing plays, and the new hold at the same place is decided as any hold, or goes on by itself
when no word was said. `HoldEnded(choice)` reports when the choice plays. An ending that plays
nothing (`stopped`) applies at once. A talk-over that starts after the ending, while its
sentences play, holds them as any answer. Proved by `tests/test_voice_hold.py`:
`test_the_first_words_of_a_talk_over_pause_the_playing_sentence_and_start_no_other`,
`test_a_partial_without_words_of_an_utterance_that_began_during_the_answer_holds_it`,
`test_an_utterance_that_began_before_the_decision_never_pauses_its_answer`,
`test_a_second_person_who_starts_during_the_answer_holds_it_while_an_earlier_speaker_goes_on`,
`test_a_talk_over_while_the_reply_is_still_written_starts_no_sentence_until_the_ending`,
`test_a_hold_decision_opens_at_the_first_word_and_is_told_what_the_talk_over_says`,
`test_the_hold_decision_waits_for_the_held_reply_to_be_written_to_its_end`,
`test_continue_resumes_the_paused_sentence_and_plays_the_rest_of_the_answer`,
`test_finish_resumes_the_paused_sentence_and_ends_the_answer_without_the_rest`,
`test_silent_stops_the_paused_sentence_and_says_nothing_more`,
`test_speech_in_the_hold_decision_replaces_the_rest_with_no_further_request`,
`test_the_tools_of_a_hold_decision_run_to_their_end_after_its_marker_ended_the_hold`;
by `tests/test_voice_hold_early_decision.py`:
`test_a_talk_over_line_that_repeats_what_the_early_decision_was_told_wakes_nothing`,
`test_a_stale_choice_plays_nothing_and_the_next_decision_opens_once_its_turn_closed` and
`test_new_words_while_a_choice_waits_void_it_and_the_hold_is_decided_again_at_the_same_place`;
by `tests/test_voice_hold_ending.py`:
`test_a_hold_reports_woke_held_woke_and_its_ending_in_this_order`,
`test_a_newer_talk_over_with_words_during_the_decision_makes_its_choice_stale_and_gets_its_own`,
`test_a_newer_talk_over_without_words_during_the_decision_delays_its_choice_until_it_ends`,
`test_a_second_hold_decision_waits_while_the_first_one_is_still_being_written`,
`test_a_talk_over_that_starts_while_an_ending_resumes_the_sound_holds_it_again`,
`test_the_next_decision_sees_what_was_said_before_and_after_the_hold`,
`test_an_utterance_that_begins_only_after_the_answer_ended_holds_nothing`
and `test_a_newer_talk_over_without_words_after_a_stopping_ending_holds_nothing_and_its_line_wakes`;
by `tests/test_voice_hold_place.py`:
`test_a_hold_is_told_in_one_of_four_shapes_beside_the_sentences_not_started`,
`test_the_hold_decision_is_told_where_the_sentence_stopped_and_its_ending_is_carried_out`,
`test_while_the_sound_stops_lines_and_partials_enter_and_the_decision_opens_once_it_has`,
`test_a_sound_that_never_stops_holds_the_decision_while_hearing_goes_on_until_it_ends`,
`test_a_stop_that_reports_more_than_the_sentence_was_long_fails_loud` and
`test_a_choice_over_words_its_decision_was_not_told_is_decided_again_at_the_same_place`; and by
`tests/test_voice_hold_without_words.py`:
`test_a_talk_over_without_words_goes_on_by_itself_and_the_rest_plays_with_no_decision`,
`test_a_talk_over_without_words_while_nothing_plays_goes_on_without_waiting_for_the_reading`,
`test_the_next_waking_decision_is_told_that_the_agent_went_on` and
`test_a_newer_talk_over_without_words_delays_the_choice_until_it_has_ended`.

Proved by `tests/test_voice_loop.py`:
`test_a_spoken_line_that_wakes_sends_one_request_with_prompt_protocol_context_and_the_line`,
`test_sentences_play_in_order_and_the_first_starts_while_the_reply_is_still_written`,
`test_the_first_line_after_an_answer_that_played_is_the_one_marked_first_after_answer` and
`test_no_line_after_a_decision_that_played_nothing_is_marked_first_after_answer`; the missing
`voice` section by `test_an_agent_without_a_voice_section_is_refused_before_hearing_is_read` in
`tests/test_voice_window.py`; the render ahead by `tests/test_voice_render_ahead.py`:
`test_the_next_sentence_renders_once_written_while_the_one_before_it_plays`,
`test_a_sentence_two_ahead_renders_only_after_the_one_playing_has_played`,
`test_sentences_play_in_written_order_each_started_after_the_one_before_it_played` and
`test_a_render_taking_no_longer_than_the_sentence_playing_before_it_adds_no_pause`.

**The echo rule.** The agent's own voice, heard back through a person's microphone, arrives as
that person's spoken line; the loop drops it so the agent does not answer itself. A spoken line
that is not the agent's own is an echo when it has counted words and at least half of them are
counted words of the agent's latest answer. A counted word is split at whitespace, stripped of
the punctuation at its edges and still longer than two characters, and is compared in lower
case; a short reply such as "Ja, ok." therefore always enters, and a word that is only
punctuation counts on neither side. The latest answer is the most recent decision that
played at least one sentence; its words are those of every sentence that started playing, the
one playing now included, never a queued one, one rendered ahead or a refused one. An echo does not
enter the conversation, is not asked of `wakes`, leaves `first_after_answer` to the next line and is
reported as `EchoDropped(text)`. It keeps its place in `seq` order like the agent's own spoken line:
an echo out of order ends the loop like any line, and it never counts in the next line's
`missed_before`. A written line is never an echo. The rule is a text-level guard, so it misses an
echo mixed with more words of a person, and it drops what a person said when at least half of its
counted words are the latest answer's; `EchoDropped` lets an app count the drops.
Proved by `tests/test_voice_echo.py`:
`test_a_spoken_line_is_an_echo_when_half_its_long_words_are_words_of_the_answer`,
`test_a_word_counts_and_compares_without_the_punctuation_at_its_edges`,
`test_only_a_spoken_line_that_is_not_the_agents_own_can_be_an_echo`,
`test_a_spoken_line_repeating_the_answer_is_dropped_never_asked_and_never_sent`,
`test_an_echo_heard_while_the_next_decision_is_read_repeats_the_answer_before_it`,
`test_a_line_repeating_only_an_older_answer_enters_while_the_latest_one_plays`,
`test_a_line_repeating_only_an_older_answer_enters_while_the_next_decision_is_read`,
`test_a_written_line_with_the_answers_words_enters_and_is_asked`,
`test_a_short_spoken_reply_to_the_agents_question_wakes_it_as_the_first_line_after`,
`test_a_sentence_still_queued_does_not_count_while_the_one_before_it_plays`,
`test_a_sentence_still_rendering_does_not_count_and_the_one_played_before_it_does`,
`test_a_refused_sentence_does_not_count_and_the_one_played_before_it_does`,
`test_after_a_decision_that_played_nothing_the_answer_before_it_is_still_the_latest`,
`test_an_echo_that_breaks_its_order_ends_the_loop_closed_and_silent` and
`test_the_line_after_an_echo_counts_only_the_lines_never_heard_as_missed`, and by
`test_a_line_repeating_only_the_sentence_rendered_ahead_is_no_echo_and_enters` in
`tests/test_voice_render_ahead.py`.

**The conversation.** Every line enters one running conversation, but an echo and the agent's
own spoken line: the loop records what it played itself. An act line enters, is never asked of
`wakes` and leaves `first_after_answer` to the next line, so a person's short reply after an
answer and an act is still the first line after it. Within the window below, a decision
sends the pairs decided so far and one user message with every line since the last decision, one
JSON object per line with `name`, `kind`, `own`, `spoken` and `text`, `act` only on an act line,
and `missed_before`, the
number of `seq` values skipped, after a gap. The assistant message is what played, or
`[silent]`; a hold decision's is what played after its ending, or its marker. The conversation lives in memory while the loop runs and is stored nowhere. Proved by
`test_a_line_that_does_not_wake_sends_nothing_and_leads_the_next_decisions_message`,
`test_an_own_spoken_line_never_enters_and_an_own_written_line_enters_but_never_wakes`,
`test_a_gap_in_seq_marks_the_next_line_with_how_many_were_missed` and
`test_a_silent_reply_speaks_nothing_runs_its_tools_and_is_recorded_as_silent`.

**The window.** Each decision sends only a window of the conversation, so a call does not cost
more the longer a talk runs. Between drops the messages only grow, so a request's prefix changes
only at a drop. Dropping decided pairs frees a quarter of the window, so a talk whose decisions
are recorded drops once per quarter it grows, never once per line. Undecided lines that alone
exceed the window lose only what they must, down to the window, because freeing more would drop
more lines the agent never saw; so while decisions give their lines back (a failed turn, an
unreadable reply, a refusal before anything played), each of them drops again and rewrites the
prompt. The bound limits the bytes sent, never whether the agent answers, and what a decision
dropped stays dropped, even when its lines stay undecided.

| Bound | Value | Over it |
| --- | --- | --- |
| One decision's messages | the agent file's `windowBytes`, in UTF-8 bytes of the messages' texts, because the library cannot count a provider's tokens; the system text does not count and never goes | the oldest whole decided pairs go until a quarter of the window is free; then, while the undecided lines alone exceed the window, the oldest of them go down to it; the newest line always stays, even when it alone exceeds the window. From the first drop on, `voice.conversation.WINDOW_NOTE` opens the first user message |

Every line that is no echo enters the conversation, and a decided pair leaves the window only
after it was sent.
The oldest undecided lines a drop takes are the one exception: they may never reach any request, and
only `WINDOW_NOTE` tells the agent that earlier parts are no longer shown.

Proved by `tests/test_voice_window.py`:
`test_a_talk_within_the_window_drops_nothing_and_each_request_extends_the_last`,
`test_a_request_beyond_the_window_drops_the_oldest_whole_pairs_until_a_quarter_is_free`,
`test_a_long_talk_drops_once_per_quarter_of_the_window_it_grows_never_once_per_line`,
`test_lines_beyond_the_window_on_their_own_lose_their_oldest_and_keep_the_newest`,
`test_a_line_larger_than_the_window_still_goes_whole_and_the_agent_answers` and
`test_pairs_a_decision_dropped_stay_dropped_and_the_note_stays_when_it_played_nothing`; the
note's sentence in the protocol text by
`test_the_protocol_text_names_the_note_that_opens_a_window_with_earlier_parts_dropped` in
`tests/test_voice_reply.py`.

**The order.** At most one decision is in flight and one answer plays. A line that wakes
meanwhile is held, and once both are done exactly one decision follows. Without a talk-over the
answer plays uncut; with one, the next decision waits until the chosen ending has played, and
the hold decision opens over every undecided line and clears a pending wake. The loop has no cap and
no rate limit; the person's budget at the gateway bounds it. Proved by
`test_two_lines_heard_while_deciding_of_which_one_wakes_get_exactly_one_more_decision`,
`test_lines_heard_while_deciding_that_do_not_wake_start_nothing_and_lead_the_next`,
`test_a_waking_line_heard_while_an_answer_plays_is_decided_after_it_plays_uncut` (which holds nothing) and
`test_two_hundred_waking_lines_each_after_the_last_answer_get_two_hundred_decisions`.

`DecisionEnded` is the last event of a decision a waking line started, its holds included: it
comes after every other event of that decision (`Woke`, `StayedSilent`, `ReplyUnreadable`,
`SentenceStarted`, `SentenceRefused`, `DecisionFailed`, `Held`, `HoldEnded`). By then its sound has
ended, each sentence it started having played to its end, been refused or been stopped, and every
turn it started, a hold decision's and their tools included, has ended: read to its end, stopped
with `TurnStopped`, or closed after a refused sound. The next `Woke` comes after it. The first
`Woke` after the loop starts or after a `DecisionEnded` opens a span; a `Woke` inside an open span is
a hold decision and gets no end of its own. `EchoDropped` is hearing's, not a decision's, and may
come before or after it. When the loop itself ends (hearing ends, an error, the app's cancel), no
`DecisionEnded` is reported; the app frees what it holds when `run_voice_loop` returns, raises or
is cancelled. Proved by `tests/test_voice_decision_end.py`:
`test_a_decision_reports_its_end_once_its_last_sentence_has_played`,
`test_a_silent_unreadable_or_failed_decision_reports_its_end_once`,
`test_a_refused_sound_reports_the_end_after_the_turn_was_closed`,
`test_a_decision_reports_its_end_only_after_its_tools_have_run`,
`test_an_answer_with_a_hold_reports_two_woke_and_one_end_after_its_ending_has_played` and
`test_a_stopping_or_dropping_hold_reports_the_end_after_the_paused_sentence_was_stopped`. The loop's
own end reports no `DecisionEnded`, proved by `test_a_voice_that_raises_another_error_closes_the_turn_and_raises_it`
in `tests/test_voice_loop.py` and by `test_when_hearing_ends_while_held_the_loop_stops_the_paused_sound_and_returns`
in `tests/test_voice_hold.py`.

**The reply** is read per round, and a tool call ends a round. Leading whitespace is skipped. A
round that opens with `[` is held until `]` closes it within 16 characters; the word between,
trimmed of spaces and folded to ASCII lower case, is the marker. `silent` speaks nothing of the
round and its tools still run; any other word, no `]` in reach or a round that ends first speaks
nothing of it and reports `ReplyUnreadable`. Any other round is speech, a `[` inside it included:
a sentence is released once content follows it, a number and its period read as a German
ordinal, and the rest when the round ends. A sentence of a speech round that is nothing but
`[silent]` (in the case and spacing the opening accepts) is dropped, the sentences before it
stay spoken, and any other bracket stays text. The reader of a hold decision also reads
`continue` and `finish` as markers that mute the round; they are the loop's, never speech.
Proved by `tests/test_voice_reply.py`:
`test_a_rounds_opening_marker_decides_whether_any_of_it_is_spoken`,
`test_a_tool_call_ends_a_round_and_the_next_round_is_read_afresh`,
`test_a_sentence_is_released_only_once_content_follows_it` and
`test_an_answer_cut_anywhere_releases_each_sentence_once_whole_and_after_content`, by
`test_a_tool_rounds_text_plays_and_its_rest_is_released_when_the_round_ends` in
`tests/test_voice_loop.py` and by `test_text_splits_into_sentences_and_an_ordinal_does_not_end_one`
in `tests/test_voice_sentences.py`.

**Failures.**

- `VoiceRefused` ends the answer: the turn is closed, the queued sentences are dropped, a
  rendered one included, and `SentenceRefused` is reported; a render refused while the sentence
  before it plays is reported once that one has played. Proved by
  `test_a_refused_render_ends_the_answer_closes_the_turn_and_keeps_what_played`,
  `test_a_render_refused_while_the_one_before_it_plays_is_reported_after_that_one_played` and
  `test_a_refused_play_never_plays_starts_or_records_the_sentence_rendered_after_it`.
- `TurnStopped` is reported as `DecisionFailed` with the stop's `retry_after_s`; the sentences
  already queued play out and the held rest is dropped. Proved by
  `test_a_turn_stopped_after_a_sentence_played_plays_out_the_queued_one_and_drops_the_rest`,
  `test_a_turn_stopped_while_a_sentence_plays_still_plays_the_one_rendered_after_it` and
  `test_a_busy_refusal_reports_its_wait_on_the_failed_decision`.
- A decision that played nothing and was not silent leaves its lines undecided, and only a new
  waking line starts the next decision, so a spent budget never makes the loop retry on its own.
  Proved by `test_a_decision_that_played_nothing_leaves_its_lines_undecided_until_a_line_wakes`.
- The turn is read to its end in its own task while the answer plays, so `maxDurationSeconds`
  bounds the writing, never the playing. Proved by
  `test_playing_longer_than_the_turns_limit_plays_every_sentence_without_a_limit_failure`.
- When hearing ends, the loop closes the turn, stops the sound and returns. Any other error of a
  port or the backend, and a `seq` not above the last, closes the turn, stops the sound and is
  raised inside an `ExceptionGroup`. On the app's cancel `CancelledError` propagates, the sound
  stops, the render ahead is cancelled and nothing more is reported; none of these ends a
  decision with `DecisionEnded`. Proved by
  `test_when_hearing_ends_the_loop_closes_the_turn_stops_the_sound_and_returns`,
  `test_a_backend_error_other_than_a_stopped_turn_is_raised`,
  `test_a_hearing_that_breaks_its_order_or_raises_ends_the_loop_closed_and_silent`,
  `test_a_voice_that_raises_another_error_closes_the_turn_and_raises_it`,
  `test_the_hosts_cancel_closes_the_turn_stops_the_sound_and_reports_nothing_more` and
  `test_the_hosts_cancel_stops_the_sentence_playing_and_the_render_after_it`.
- A hold decision that fails, opens unreadable or opens nothing ends the hold as `dropped`: the
  paused sound stops, the rest is dropped and nothing more is said. A `resume` the app refuses
  reports `SentenceRefused` for the paused sentence and ends the answer, as a refused play does.
  The decision waits for the held turn to be read to its end, which `maxDurationSeconds` bounds.
  Proved by
  `test_a_failed_unreadable_or_empty_hold_decision_drops_the_rest_and_says_nothing`,
  `test_a_resume_refused_ends_the_answer_as_a_refused_play_does` and
  `test_when_hearing_ends_while_held_the_loop_stops_the_paused_sound_and_returns`.
- A port that never returns, `pause` included, holds the answer while hearing goes on; the app
  bounds its own ports. Proved by
  `test_a_voice_that_never_returns_still_hears_lines_but_starts_no_decision_until_cancelled` and
  `test_a_sound_that_never_stops_holds_the_decision_while_hearing_goes_on_until_it_ends`.
