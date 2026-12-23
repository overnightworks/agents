"""Before an app's handler runs, the person front refuses and guards a relayed call.

Every refusal and failure case also asserts that no handler ran.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Sequence
from dataclasses import replace
from typing import Any

import pytest
from mcp_types import INTERNAL_ERROR, INVALID_PARAMS, CallToolResult, TextContent

from agents.mcp_server import Caller, PersonTool, RelayedOrigin
from agents.mcp_server.call_guard import CALL_META_REFUSED_TEXT
from agents.mcp_server.person import McpPersonFront
from agents.mcp_server.route_call import relayed_call, relayed_origin
from agents.mcp_wire import ANSWER_PARTIES_META_KEY, GUARDED_META_KEY
from agents.member import (
    ACCEPT_INVITATION_TOOL,
    CONTINUE_SPEAKING_TOOL,
    DECLINE_INVITATION_TOOL,
    GESTURE_TOOL,
    SET_FRAMING_TOOL,
    SET_TURN_STATE_TOOL,
    SPEAK_TOOL,
    STOP_SPEAKING_TOOL,
    AnswerParties,
    CallMeta,
    Party,
    PartyKind,
    PlaceRef,
    PlaceWindow,
    RelayedCallRefusal,
    RelayedCallRefused,
    place_window_uri,
)
from agents.tools import Principal, ToolFacts, ToolKind, ToolOutcome
from tests.support.mcp_person_support import Person, call_tool, call_tool_error
from tests.support.mcp_server_support import MemberApp, an_empty_record, drive, http_scope
from tests.support.member_session_support import MemberTools
from tests.support.member_wire import (
    ADA,
    BOB,
    THE_MEMBER,
    accept_wire,
    answer_parties,
    answer_parties_wire,
    call_meta_wire,
    continue_wire,
    decline_wire,
    framing_wire,
    gesture_wire,
    party_wire,
    principal_wire,
    speak_wire,
    stop_wire,
    turn_state_wire,
    window_from,
)
from tests.support.place_store_support import a_member
from tests.support.tool_facts import facts_of

pytestmark = pytest.mark.integration

THE_PLACE = {"kind": "room", "id": "r-1"}
THE_PLACE_URI = place_window_uri(PlaceRef(kind="room", id="r-1"))
THE_CALLER = Principal(iss=THE_MEMBER["principal"]["iss"], sub=THE_MEMBER["principal"]["sub"])
AT_THE_PLACE = {"place_argument": "table", "place_kind": "room"}
READS_STORED = facts_of(ToolKind.READS_STORED)
KEEPING = facts_of(ToolKind.AT_PLACE, keeps=True, **AT_THE_PLACE)
NOT_KEEPING = facts_of(ToolKind.AT_PLACE, **AT_THE_PLACE)
FROM_ARGUMENTS_KEEPING = facts_of(keeps=True)
ENTERS = facts_of(ToolKind.ENTERS_PLACE, **AT_THE_PLACE)
THE_TABLE = {"table": "r-1"}
TOLD = answer_parties()
TOLD_NOBODY = AnswerParties(audience=(), present=())


def window_of(*present: dict[str, Any]) -> PlaceWindow:
    return window_from({"generation": "g", "starts_at": 1, "entries": [], "present": list(present)})


HELD = window_of(ADA, THE_MEMBER)
A_PARTY_JOINED = window_of(ADA, THE_MEMBER, BOB)
A_PARTY_LEFT = window_of(THE_MEMBER)
PRESENT_UNSTATED = window_from({"generation": "g", "starts_at": 1, "entries": []})


def lacking(*keys: str) -> dict[str, Any]:
    return {key: value for key, value in call_meta_wire().items() if key not in keys}


def front_of(
    *tools: PersonTool,
    window: PlaceWindow | None = HELD,
    agent_account: bool = True,
    resources: bool = True,
    app: MemberApp | None = None,
) -> McpPersonFront:
    held = {} if window is None else {THE_PLACE_URI: window}
    served = app or MemberApp(readable={THE_CALLER: held})
    return McpPersonFront(
        list(tools),
        resolve_person=lambda _scope: Caller(THE_CALLER, agent_account=agent_account),
        resources=served if resources else None,
    )


def keeping_front(person: Person, **options: Any) -> McpPersonFront:
    return front_of(person.tool("keep_note", facts=KEEPING), **options)


def call(front: McpPersonFront, tool: str, arguments: dict[str, Any], meta: Any) -> CallToolResult:
    return asyncio.run(call_tool(front, tool, arguments, call_meta=meta))


def refusal_of(result: CallToolResult) -> RelayedCallRefusal:
    assert result.is_error
    [block] = result.content
    assert isinstance(block, TextContent)
    return RelayedCallRefused.model_validate_json(block.text).refused


def guarded(result: CallToolResult) -> object:
    return (result.meta or {}).get(GUARDED_META_KEY)


def parties_of(result: CallToolResult) -> object:
    return (result.meta or {}).get(ANSWER_PARTIES_META_KEY)


@pytest.mark.parametrize(
    ("meta", "window", "agent_account", "refusal"),
    [
        pytest.param(
            lacking("listeners"), HELD, True, RelayedCallRefusal.PEOPLE_MISSING, id="no listeners"
        ),
        pytest.param(
            lacking("concerned"), HELD, True, RelayedCallRefusal.PEOPLE_MISSING, id="no concerned"
        ),
        pytest.param(
            lacking("listeners", "concerned"),
            HELD,
            True,
            RelayedCallRefusal.PEOPLE_MISSING,
            id="neither set",
        ),
        pytest.param(
            call_meta_wire(), None, True, RelayedCallRefusal.NOT_HELD, id="no window at the place"
        ),
        pytest.param(
            call_meta_wire(),
            A_PARTY_JOINED,
            True,
            RelayedCallRefusal.AUDIENCE_CHANGED,
            id="a party joined since",
        ),
        pytest.param(
            call_meta_wire(),
            HELD,
            False,
            RelayedCallRefusal.NOT_AN_AGENT_ACCOUNT,
            id="a caller that is no agent account",
        ),
    ],
)
def test_a_relayed_keeping_call_is_refused_and_the_handler_never_runs_keep_3_5_6_7(
    person: Person,
    meta: dict[str, Any],
    window: PlaceWindow | None,
    agent_account: bool,
    refusal: RelayedCallRefusal,
) -> None:
    """HEARING-152, KEEP-3 (a set absent), KEEP-5 (no seat), KEEP-6 (a party joined), KEEP-7 (no
    account)."""
    front = keeping_front(person, window=window, agent_account=agent_account)

    result = call(front, "keep_note", THE_TABLE, meta)

    assert refusal_of(result) is refusal
    assert guarded(result) is None
    assert person.calls == []


def test_a_window_that_is_not_there_and_one_a_party_joined_are_refused_apart_keep_5_6(
    person: Person,
) -> None:
    """KEEP-5 and KEEP-6: the seat lost and the people changed are two facts with two tokens."""
    no_seat = call(keeping_front(person, window=None), "keep_note", THE_TABLE, call_meta_wire())
    joined = call(
        keeping_front(person, window=A_PARTY_JOINED), "keep_note", THE_TABLE, call_meta_wire()
    )

    assert refusal_of(no_seat) is not refusal_of(joined)


@pytest.mark.parametrize(
    ("meta", "window", "compared"),
    [
        pytest.param(call_meta_wire(), HELD, True, id="the people told are the people present"),
        pytest.param(call_meta_wire(), A_PARTY_LEFT, True, id="a party left since"),
        pytest.param(call_meta_wire(listeners=[], concerned=[]), HELD, True, id="both sets empty"),
        pytest.param(call_meta_wire(), PRESENT_UNSTATED, False, id="a window without present"),
        pytest.param(
            call_meta_wire(told_present=[], listeners=[], concerned=[]),
            PRESENT_UNSTATED,
            False,
            id="a meta that names no one names no issuer",
        ),
        pytest.param(None, HELD, False, id="a call without a meta"),
    ],
)
def test_a_call_that_passes_runs_and_is_marked_only_when_the_people_were_compared_keep_3_6_8_9(
    person: Person, meta: dict[str, Any] | None, window: PlaceWindow, compared: bool
) -> None:
    """KEEP-3, KEEP-6, KEEP-8 and KEEP-9: an empty set and a leave pass; a compare is marked.

    A meta that names no one names no issuer, so the KEEP-20 check lets it through.
    """
    result = call(keeping_front(person, window=window), "keep_note", THE_TABLE, meta)

    assert not result.is_error
    assert len(person.calls) == 1
    assert (guarded(result) is True) is compared


def test_the_guard_reads_the_window_through_the_port_with_the_resolved_caller(
    person: Person,
) -> None:
    app = MemberApp(readable={THE_CALLER: {THE_PLACE_URI: HELD}})

    call(keeping_front(person, app=app), "keep_note", THE_TABLE, call_meta_wire())

    assert app.callers == [Caller(THE_CALLER, agent_account=True)]


def test_a_compared_call_is_marked_whatever_its_result_keep_8(person: Person) -> None:
    """KEEP-8: the mark says the people were compared, not that the handler succeeded."""
    person.outcome = ToolOutcome("the store is full", is_error=True)

    result = call(keeping_front(person), "keep_note", THE_TABLE, call_meta_wire())

    assert result.is_error
    assert guarded(result) is True


@pytest.mark.parametrize("agent_account", [True, False], ids=["an agent account", "no account"])
def test_a_keeping_call_without_a_meta_runs_for_any_caller_keep_7(
    person: Person, agent_account: bool
) -> None:
    """KEEP-7: only a call with the meta is judged by it; a person's own agent sends none."""
    front = keeping_front(person, agent_account=agent_account)

    result = call(front, "keep_note", THE_TABLE, None)

    assert not result.is_error
    request = person.calls[0][1]
    assert (request.call, request.origin, relayed_origin(request.scope)) == (None, None, None)


def test_the_sets_a_call_carries_reach_the_handler_as_stable_person_ids_keep_12(
    person: Person,
) -> None:
    """KEEP-12: the app gets the told parties, the listeners and the concerned of the call."""
    call(keeping_front(person), "keep_note", THE_TABLE, call_meta_wire())

    reached = person.calls[0][1].call
    assert reached == CallMeta.model_validate_json(json.dumps(call_meta_wire()))
    assert reached is not None
    assert relayed_call(person.calls[0][1].scope) == reached
    assert reached.listeners == (a_member("ada", iss=THE_CALLER.iss),)
    assert reached.concerned == (a_member("bob", iss=THE_CALLER.iss),)


@pytest.mark.parametrize(
    ("meta", "reference"),
    [
        pytest.param(call_meta_wire(reference="built-1"), "built-1", id="a meta with a reference"),
        pytest.param(call_meta_wire(), None, id="a meta without a reference"),
    ],
)
def test_a_passed_call_hands_handler_and_marked_route_one_origin_keep_32(
    person: Person, meta: dict[str, Any], reference: str | None
) -> None:
    """KEEP-32: the origin is the verified caller as an agent party with the meta's reference."""
    call(keeping_front(person), "keep_note", THE_TABLE, meta)

    request = person.calls[0][1]
    origin = RelayedOrigin(Party(principal=THE_CALLER, kind=PartyKind.AGENT), reference)
    assert request.origin == origin
    assert relayed_origin(request.scope) == origin


@pytest.mark.parametrize(
    ("meta", "named"),
    [
        pytest.param(
            call_meta_wire(listeners=[principal_wire("ada")] * 2),
            ": listeners",
            id="a listener twice",
        ),
        pytest.param(
            call_meta_wire(concerned=[principal_wire("ada")]),
            ": concerned",
            id="a listener also concerned",
        ),
        pytest.param(lacking("told_present"), ": told_present", id="no party told"),
        pytest.param(call_meta_wire(origin=ADA), "", id="a key the meta does not declare"),
        pytest.param(call_meta_wire(reference=""), ": reference", id="an empty reference"),
        pytest.param(
            call_meta_wire(reference="a" * 65), ": reference", id="a reference of 65 characters"
        ),
        pytest.param(
            call_meta_wire(reference="one two"), ": reference", id="a reference with a space"
        ),
        pytest.param(
            call_meta_wire(reference="one.two"), ": reference", id="a reference with a dot"
        ),
        pytest.param(
            call_meta_wire(reference="r\u00e9f"),
            ": reference",
            id="a reference with a non-ASCII letter",
        ),
        pytest.param(
            call_meta_wire(reference="ref\n"),
            ": reference",
            id="a reference with a trailing newline",
        ),
        pytest.param(call_meta_wire(reference=7), ": reference", id="a reference that is a number"),
    ],
)
def test_a_meta_that_breaks_its_rules_is_invalid_params_naming_only_the_field_keep_2_31(
    person: Person, meta: dict[str, Any], named: str
) -> None:
    """KEEP-2, KEEP-31: the answer names a declared field and none of the ids, keys, values or
    validator text."""
    front = keeping_front(person)

    refused = asyncio.run(call_tool_error(front, "keep_note", THE_TABLE, call_meta=meta))

    assert refused.code == INVALID_PARAMS
    assert refused.message == CALL_META_REFUSED_TEXT + named
    assert person.calls == []


MEMBER_TOOLS = [
    pytest.param(SPEAK_TOOL, speak_wire(), id="speak"),
    pytest.param(CONTINUE_SPEAKING_TOOL, continue_wire(), id="continue speaking"),
]


ANOTHER_REALM = "https://another-realm.test"
ANOTHER_ISSUERS_PEOPLE = call_meta_wire(
    told_present=[
        party_wire("ada", iss=ANOTHER_REALM),
        party_wire("member-1", "agent", iss=ANOTHER_REALM),
    ],
    listeners=[principal_wire("ada", ANOTHER_REALM)],
    concerned=[principal_wire("bob", ANOTHER_REALM)],
)


@pytest.mark.parametrize(
    ("tool", "arguments", "facts", "meta"),
    [
        pytest.param(
            "keep_note", THE_TABLE, KEEPING, ANOTHER_ISSUERS_PEOPLE, id="a keeping app tool"
        ),
        pytest.param(
            "keep_note",
            THE_TABLE,
            KEEPING,
            lacking("listeners", "concerned")
            | {"told_present": ANOTHER_ISSUERS_PEOPLE["told_present"]},
            id="a keeping app tool with no set, before people_missing",
        ),
        pytest.param(
            "keep_note",
            THE_TABLE,
            KEEPING,
            call_meta_wire(
                told_present=[], listeners=[principal_wire("ada", ANOTHER_REALM)], concerned=[]
            ),
            id="a keeping app tool whose only other-issuer person listens",
        ),
        pytest.param(
            "keep_note",
            THE_TABLE,
            KEEPING,
            call_meta_wire(
                told_present=[], listeners=[], concerned=[principal_wire("bob", ANOTHER_REALM)]
            ),
            id="a keeping app tool whose only other-issuer person is concerned",
        ),
        pytest.param(
            SPEAK_TOOL,
            speak_wire(),
            None,
            ANOTHER_ISSUERS_PEOPLE | {"listeners": [], "concerned": []},
            id="speak with only told_present of another issuer",
        ),
    ],
)
def test_a_call_whose_meta_names_another_issuer_is_refused_and_the_handler_never_runs_keep_20(
    person: Person,
    tool: str,
    arguments: dict[str, Any],
    facts: ToolFacts | None,
    meta: dict[str, Any],
) -> None:
    """KEEP-20: the meta's issuer is the caller's, whatever the tool, before the window is read."""
    front = front_of(person.tool(tool, facts=facts))

    result = call(front, tool, arguments, meta)

    assert refusal_of(result) is RelayedCallRefusal.ANOTHER_ISSUER
    assert guarded(result) is None
    assert person.calls == []


@pytest.mark.parametrize(("tool", "arguments"), MEMBER_TOOLS)
def test_speak_and_continue_speaking_are_guarded_with_no_facts_declared_keep_10(
    person: Person, tool: str, arguments: dict[str, Any]
) -> None:
    """KEEP-10: the member tools take their place from their own arguments."""
    refused = call(
        front_of(person.tool(tool), window=A_PARTY_JOINED), tool, arguments, call_meta_wire()
    )
    passed = call(front_of(person.tool(tool)), tool, arguments, call_meta_wire())

    assert refusal_of(refused) is RelayedCallRefusal.AUDIENCE_CHANGED
    assert guarded(passed) is True
    assert len(person.calls) == 1


@pytest.mark.parametrize(("tool", "arguments"), MEMBER_TOOLS)
def test_a_member_tool_keeps_nothing_and_needs_neither_set_keep_4(
    person: Person, tool: str, arguments: dict[str, Any]
) -> None:
    """KEEP-4: the guard reads no facts for a member tool, so a call without a set still runs."""
    result = call(front_of(person.tool(tool)), tool, arguments, lacking("listeners", "concerned"))

    assert not result.is_error
    assert guarded(result) is True


def test_speak_on_a_front_without_resources_passes_unmarked_keep_9(person: Person) -> None:
    """KEEP-9: with no window to compare, the call runs and carries no mark."""
    front = front_of(person.tool(SPEAK_TOOL), resources=False)

    result = call(front, SPEAK_TOOL, speak_wire(), call_meta_wire())

    assert not result.is_error
    assert guarded(result) is None


@pytest.mark.parametrize(
    ("tool", "arguments", "facts"),
    [
        pytest.param("plain", {}, None, id="an app tool without facts"),
        pytest.param("enter", THE_TABLE, ENTERS, id="a tool that enters"),
        pytest.param(STOP_SPEAKING_TOOL, stop_wire(), None, id="stop speaking"),
        pytest.param(ACCEPT_INVITATION_TOOL, accept_wire(), None, id="accept invitation"),
        pytest.param(DECLINE_INVITATION_TOOL, decline_wire(), None, id="decline invitation"),
        pytest.param(SET_TURN_STATE_TOOL, turn_state_wire(), None, id="set turn state"),
        pytest.param(GESTURE_TOOL, gesture_wire(), None, id="gesture"),
        pytest.param(SET_FRAMING_TOOL, framing_wire(), None, id="set framing"),
    ],
)
def test_a_tool_that_takes_no_meta_is_never_refused_or_guarded_keep_11(
    person: Person, tool: str, arguments: dict[str, Any], facts: ToolFacts | None
) -> None:
    """KEEP-11: neither an account, a missing set nor a window that changed stops such a tool."""
    front = front_of(person.tool(tool, facts=facts), window=A_PARTY_JOINED, agent_account=False)

    result = call(front, tool, arguments, lacking("listeners"))

    assert not result.is_error
    assert guarded(result) is None
    request = person.calls[0][1]
    assert (request.call, request.origin, relayed_origin(request.scope)) == (None, None, None)


def test_a_call_that_does_not_keep_needs_neither_set_and_a_placeless_one_is_not_marked_keep_4_9(
    person: Person,
) -> None:
    """KEEP-4 and KEEP-9: a keeping tool needs the sets; a tool with no place has no window."""
    plain = call(
        front_of(person.tool("look", facts=NOT_KEEPING)), "look", THE_TABLE, lacking("listeners")
    )
    placeless = call(
        front_of(person.tool("sum", facts=FROM_ARGUMENTS_KEEPING)), "sum", {}, call_meta_wire()
    )

    assert guarded(plain) is True
    assert not placeless.is_error
    assert guarded(placeless) is None


@pytest.mark.parametrize(
    "app",
    [
        pytest.param(MemberApp(failure=RuntimeError("the store is down")), id="a read that raises"),
        pytest.param(MemberApp(unusable=an_empty_record()), id="a record that is no window"),
    ],
)
def test_a_window_that_cannot_be_read_fails_closed_and_the_handler_never_runs_keep_14(
    person: Person, app: MemberApp
) -> None:
    """KEEP-14: the existing failed-resource answer, and nothing runs."""
    front = keeping_front(person, app=app)

    failed = asyncio.run(call_tool_error(front, "keep_note", THE_TABLE, call_meta=call_meta_wire()))

    assert failed.code == INTERNAL_ERROR
    assert "down" not in failed.message
    assert person.calls == []


@pytest.mark.parametrize(
    "arguments",
    [{}, {"table": 5}, {"table": ""}],
    ids=["a missing place argument", "a number for the place", "an empty place"],
)
def test_a_bad_place_argument_with_a_meta_is_invalid_params_keep_15(
    person: Person, arguments: dict[str, Any]
) -> None:
    """KEEP-15: a call that names no place cannot be compared, so it is refused, not passed."""
    front = keeping_front(person)

    refused = asyncio.run(
        call_tool_error(front, "keep_note", arguments, call_meta=call_meta_wire())
    )

    assert refused.code == INVALID_PARAMS
    assert person.calls == []


def test_a_bare_principal_with_a_keeping_tool_declared_raises_at_the_first_call_keep_16(
    person: Person,
) -> None:
    """KEEP-16: a host whose gate never says agent account cannot serve a keeping tool."""
    front = McpPersonFront(
        [person.tool("keep_note", facts=KEEPING)],
        resolve_person=lambda _scope: THE_CALLER,
        resources=MemberApp(),
    )

    with pytest.raises(TypeError):
        asyncio.run(drive(front, http_scope([]), b""))


def test_a_bare_principal_is_served_while_no_keeping_tool_is_declared_keep_16(
    person: Person,
) -> None:
    """KEEP-16: the demand follows the declared tool, not the front."""
    front = McpPersonFront(
        [person.tool("look", facts=NOT_KEEPING)],
        resolve_person=lambda _scope: THE_CALLER,
        resources=MemberApp(readable={THE_CALLER: {THE_PLACE_URI: HELD}}),
    )

    assert not asyncio.run(call_tool(front, "look", THE_TABLE)).is_error


@pytest.mark.parametrize(
    ("facts", "resources"),
    [
        pytest.param(KEEPING, None, id="no resources to read the window from"),
        pytest.param(
            facts_of(ToolKind.AT_PLACE, place_argument="table"),
            MemberApp(),
            id="no kind to name the place with",
        ),
        pytest.param(
            facts_of(ToolKind.READS_STORED, **AT_THE_PLACE),
            None,
            id="a reading tool with a place and no resources",
        ),
        pytest.param(
            facts_of(place_argument="table"),
            MemberApp(),
            id="a tool of arguments with a place and no kind",
        ),
    ],
)
def test_a_tool_at_a_place_that_could_never_be_guarded_is_refused_at_construction_keep_17(
    person: Person, facts: ToolFacts, resources: MemberApp | None
) -> None:
    """KEEP-17: a placed tool needs the window to read and the kind that names the place."""
    tools: Sequence[PersonTool] = [person.tool("keep_note", facts=facts)]

    with pytest.raises(ValueError, match="keep_note"):
        McpPersonFront(tools, resolve_person=lambda _scope: THE_CALLER, resources=resources)


ANSWER = ToolOutcome("{}", is_error=False)
FAILURE = ToolOutcome("the store is full", is_error=True)


@pytest.mark.parametrize(
    ("facts", "arguments", "told", "outcome", "wire"),
    [
        pytest.param(NOT_KEEPING, THE_TABLE, TOLD, ANSWER, answer_parties_wire(), id="at a place"),
        pytest.param(
            NOT_KEEPING, THE_TABLE, TOLD, FAILURE, answer_parties_wire(), id="an error at a place"
        ),
        pytest.param(READS_STORED, {}, TOLD, ANSWER, answer_parties_wire(), id="a stored read"),
        pytest.param(
            READS_STORED, {}, TOLD, FAILURE, answer_parties_wire(), id="an error of a stored read"
        ),
        pytest.param(
            READS_STORED,
            {},
            TOLD_NOBODY,
            ANSWER,
            {"audience": [], "present": []},
            id="an answer that shows no person tells empty sets",
        ),
    ],
)
def test_a_relayed_call_answers_the_parties_its_handler_told_keep_18(
    facts: ToolFacts,
    arguments: dict[str, Any],
    told: AnswerParties,
    outcome: ToolOutcome,
    wire: dict[str, Any],
) -> None:
    """KEEP-18: the sets go back in the result's meta whatever the result; empty sets are sets."""
    tools = MemberTools(
        app_tools={"look": facts}, told={"look": told}, outcomes={"look": [outcome]}
    )

    result = call(front_of(*tools.served()), "look", arguments, call_meta_wire())

    assert result.is_error is outcome.is_error
    assert parties_of(result) == wire


def test_a_handler_that_told_parties_and_raised_answers_none_keep_18() -> None:
    """KEEP-18: the answer the front writes in place of a failed handler's carries no parties."""
    tools = MemberTools(app_tools={"look": NOT_KEEPING}, told={"look": TOLD})
    [look] = [tool for tool in tools.served() if tool.declaration.name == "look"]

    async def tells_then_raises(request: Any, arguments: Any) -> ToolOutcome:
        await look.handler(request, arguments)
        raise RuntimeError("the store is down")

    front = front_of(replace(look, handler=tells_then_raises))

    result = call(front, "look", THE_TABLE, call_meta_wire())

    assert result.is_error
    assert parties_of(result) is None


@pytest.mark.parametrize(
    ("tool", "facts", "arguments", "meta"),
    [
        pytest.param("look", NOT_KEEPING, THE_TABLE, None, id="a call without a meta"),
        pytest.param("enter", ENTERS, THE_TABLE, call_meta_wire(), id="a tool that takes no meta"),
        pytest.param(
            STOP_SPEAKING_TOOL,
            None,
            stop_wire(),
            call_meta_wire(),
            id="a member tool that takes none",
        ),
    ],
)
def test_a_call_that_is_no_relayed_call_answers_no_parties_though_its_handler_told_them_keep_19(
    tool: str, facts: ToolFacts | None, arguments: dict[str, Any], meta: dict[str, Any] | None
) -> None:
    """KEEP-19: the handler's telling changes nothing where no meta passed the guard."""
    tools = MemberTools(app_tools={} if facts is None else {tool: facts}, told={tool: TOLD})

    result = call(front_of(*tools.served()), tool, arguments, meta)

    assert not result.is_error
    assert parties_of(result) is None
