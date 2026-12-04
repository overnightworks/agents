"""The member client relays a call with the people it was told and its sets: what the front's
handler receives, what the runner reads back, and what a refusal leaves of the call.

The real client runs against the real front, served as an agent account or, for a host that has
not adopted a ``Caller``, as a bare ``Principal``.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass

import pytest
from pydantic import SecretStr

from agents.mcp_client import MemberSession, Relayed
from agents.mcp_wire import GUARDED_META_KEY
from agents.member import (
    CONTINUE_SPEAKING_TOOL,
    SPEAK_TOOL,
    CallMeta,
    ContinueSpeakingRefusal,
    ContinueSpeakingRefused,
    Party,
    PartyKind,
    PlaceRef,
    PlaceWindow,
    RelayedCallRefusal,
    RelayedCallRefused,
    SpeakRefusal,
    SpeakRefused,
    Spoken,
    place_window_uri,
)
from agents.member_outcomes import INVALID_ANSWER_CODE, Delivery, UnusableAnswer
from agents.tools import ToolKind, ToolOutcome
from tests.support import member_session_support
from tests.support.mcp_server_support import MemberApp, a_member
from tests.support.member_session_support import (
    SUBJECT,
    MemberTools,
    a_window,
    opened,
    served,
    stands,
)
from tests.support.scripted_gate import CALL, ScriptedGate
from tests.support.tool_facts import facts_of

pytestmark = pytest.mark.anyio

anyio_backend = member_session_support.anyio_backend
app = member_session_support.app
bearer = member_session_support.bearer
place = member_session_support.place

KEEP_NOTE = "keep_note"
KEEPING = facts_of(ToolKind.AT_PLACE, keeps=True, place_argument="table", place_kind="call")
THE_AGENT = Party(principal=a_member(SUBJECT), kind=PartyKind.AGENT)
ADA = Party(principal=a_member("ada"), kind=PartyKind.PERSON)
BOB = Party(principal=a_member("bob"), kind=PartyKind.PERSON)

type Send = Callable[[MemberSession, PlaceRef, CallMeta | None], Awaitable[object]]


@dataclass(frozen=True)
class Relaying:
    """One call that carries a meta: the tool it reaches and what a handler that answers success
    gives back."""

    tool: str
    send: Send
    answer: object


INVOKING = Relaying(
    KEEP_NOTE,
    lambda session, place, meta: session.invoke(KEEP_NOTE, {"table": place.id}, meta=meta),
    ToolOutcome("{}", is_error=False, image=None),
)
SPEAKING = Relaying(
    SPEAK_TOOL,
    lambda session, place, meta: session.speak(place, "A sentence.", meta=meta),
    Spoken(spoken=True),
)
CONTINUING = Relaying(
    CONTINUE_SPEAKING_TOOL,
    lambda session, place, meta: session.continue_speaking(place, "hold-1", meta=meta),
    None,
)
EVERY_CALL = [
    pytest.param(INVOKING, id="invoke"),
    pytest.param(SPEAKING, id="speak"),
    pytest.param(CONTINUING, id="continue_speaking"),
]


def told(
    *present: Party, listeners: tuple[Party, ...] | None = (ADA,), concerned: tuple[Party, ...] = ()
) -> CallMeta:
    """The meta of a call whose runner was told these people were present."""
    return CallMeta(
        told_present=present or (ADA, THE_AGENT),
        listeners=None if listeners is None else tuple(party.principal for party in listeners),
        concerned=tuple(party.principal for party in concerned),
    )


META = told()


@pytest.fixture
def agent_account() -> bool:
    return True


@pytest.fixture
def window() -> PlaceWindow | None:
    return a_window(present=(ADA, THE_AGENT))


@pytest.fixture(autouse=True)
def at_the_place(app: MemberApp, place: PlaceRef, window: PlaceWindow | None) -> None:
    stands(app, **({} if window is None else {place_window_uri(place): window}))


@pytest.fixture
def tools(agent_account: bool, request: pytest.FixtureRequest) -> MemberTools:
    keeping = {KEEP_NOTE: KEEPING} if agent_account else {}
    return MemberTools(app_tools=keeping, **getattr(request, "param", {}))


@pytest.fixture
async def gate(
    app: MemberApp, tools: MemberTools, agent_account: bool, caplog: pytest.LogCaptureFixture
) -> AsyncIterator[ScriptedGate]:
    async with served(app, caplog, tools=tools.served(), agent_account=agent_account) as gate:
        yield gate


@pytest.mark.parametrize("action", EVERY_CALL)
async def test_a_call_with_meta_brings_its_people_sets_to_the_handler(
    gate: ScriptedGate, bearer: SecretStr, place: PlaceRef, tools: MemberTools, action: Relaying
) -> None:
    meta = told(listeners=(ADA,), concerned=(BOB,))

    async with opened(gate, bearer) as session:
        await action.send(session, place, meta)

    assert tools.relayed == [meta]


@pytest.mark.parametrize("action", EVERY_CALL)
async def test_a_call_the_front_compared_answers_guarded(
    gate: ScriptedGate, bearer: SecretStr, place: PlaceRef, action: Relaying
) -> None:
    async with opened(gate, bearer) as session:
        answered = await action.send(session, place, META)

    assert answered == Relayed(action.answer, guarded=True)


@pytest.mark.parametrize("action", EVERY_CALL)
@pytest.mark.parametrize("window", [a_window()], ids=["a window that states no present"])
async def test_a_call_the_front_could_not_compare_answers_unguarded(
    gate: ScriptedGate, bearer: SecretStr, place: PlaceRef, action: Relaying
) -> None:
    async with opened(gate, bearer) as session:
        answered = await action.send(session, place, META)

    assert answered == Relayed(action.answer, guarded=False)


@pytest.mark.parametrize(
    ("action", "meta", "window", "agent_account", "refusal"),
    [
        pytest.param(
            INVOKING,
            told(listeners=None),
            a_window(present=(ADA, THE_AGENT)),
            True,
            RelayedCallRefusal.PEOPLE_MISSING,
            id="a keeping call without its listeners",
        ),
        pytest.param(
            SPEAKING,
            META,
            a_window(present=(ADA, THE_AGENT, BOB)),
            True,
            RelayedCallRefusal.AUDIENCE_CHANGED,
            id="a person joined since the runner was told",
        ),
        pytest.param(
            CONTINUING,
            META,
            None,
            True,
            RelayedCallRefusal.NOT_HELD,
            id="a place the caller no longer reads",
        ),
        pytest.param(
            SPEAKING,
            META,
            a_window(present=(ADA, THE_AGENT)),
            False,
            RelayedCallRefusal.NOT_AN_AGENT_ACCOUNT,
            id="a host that resolves a bare principal",
        ),
    ],
)
async def test_a_refusal_of_the_front_is_a_value_and_the_handler_never_runs(
    gate: ScriptedGate,
    bearer: SecretStr,
    place: PlaceRef,
    tools: MemberTools,
    action: Relaying,
    meta: CallMeta,
    refusal: RelayedCallRefusal,
) -> None:
    async with opened(gate, bearer) as session:
        answered = await action.send(session, place, meta)

    assert (answered, tools.relayed) == (refusal, [])


@pytest.mark.parametrize(
    ("action", "own_error", "member_answer"),
    [
        pytest.param(
            SPEAKING,
            ToolOutcome(SpeakRefused(refused=SpeakRefusal.HELD).model_dump_json(), is_error=True),
            SpeakRefusal.HELD,
            id="speak",
        ),
        pytest.param(
            CONTINUING,
            ToolOutcome(
                ContinueSpeakingRefused(refused=ContinueSpeakingRefusal.STALE).model_dump_json(),
                is_error=True,
            ),
            ContinueSpeakingRefusal.STALE,
            id="continue_speaking",
        ),
        pytest.param(
            INVOKING,
            ToolOutcome("the note is too long", is_error=True),
            ToolOutcome("the note is too long", is_error=True),
            id="invoke",
        ),
    ],
)
async def test_an_error_of_the_tool_under_a_meta_stays_its_own_inside_the_answer(
    gate: ScriptedGate,
    bearer: SecretStr,
    place: PlaceRef,
    tools: MemberTools,
    action: Relaying,
    own_error: ToolOutcome,
    member_answer: object,
) -> None:
    tools.outcomes[action.tool] = [own_error]

    async with opened(gate, bearer) as session:
        answered = await action.send(session, place, META)

    assert answered == Relayed(member_answer, guarded=True)


REFUSAL_SHAPED = RelayedCallRefused(refused=RelayedCallRefusal.NOT_HELD).model_dump_json()


@pytest.mark.parametrize(
    ("meta", "is_error"),
    [
        pytest.param(None, True, id="an error body to a call without a meta"),
        pytest.param(META, False, id="a success body to a call with a meta"),
    ],
)
async def test_a_body_shaped_like_the_fronts_refusal_is_the_tools_own_outcome(
    gate: ScriptedGate,
    bearer: SecretStr,
    place: PlaceRef,
    tools: MemberTools,
    meta: CallMeta | None,
    is_error: bool,
) -> None:
    outcome = ToolOutcome(REFUSAL_SHAPED, is_error=is_error)
    tools.outcomes[KEEP_NOTE] = [outcome]

    async with opened(gate, bearer) as session:
        answered = await INVOKING.send(session, place, meta)

    assert answered == (outcome if meta is None else Relayed(outcome, guarded=True))


async def test_an_error_body_shaped_like_the_fronts_refusal_is_no_refusal_of_a_call_without_a_meta(
    gate: ScriptedGate, bearer: SecretStr, place: PlaceRef, tools: MemberTools
) -> None:
    tools.outcomes[SPEAK_TOOL] = [ToolOutcome(REFUSAL_SHAPED, is_error=True)]

    async with opened(gate, bearer) as session:
        with pytest.raises(UnusableAnswer) as failure:
            await SPEAKING.send(session, place, None)

    assert failure.value.code == INVALID_ANSWER_CODE


async def continuing_after_the_tools_were_listed(
    session: MemberSession, place: PlaceRef, meta: CallMeta | None
) -> object:
    await session.declared_tools()
    return await session.continue_speaking(place, "hold-1", told_changes=1, meta=meta)


OPTIONAL_ARGUMENT_CALLS = [
    pytest.param(
        Relaying(
            SPEAK_TOOL,
            lambda session, place, meta: session.speak(
                place, "A sentence.", interrupted="hold-1", told_changes=1, meta=meta
            ),
            Spoken(spoken=True),
        ),
        id="speak told the changes, no tool list asked for",
    ),
    pytest.param(
        Relaying(
            SPEAK_TOOL,
            lambda session, place, meta: session.speak(
                place, "A sentence.", interrupted="hold-1", keeps_queue=True, meta=meta
            ),
            Spoken(spoken=True),
        ),
        id="speak keeping the queue, the tool list asked for",
    ),
    pytest.param(
        Relaying(
            CONTINUE_SPEAKING_TOOL,
            lambda session, place, meta: session.continue_speaking(
                place, "hold-1", told_changes=1, meta=meta
            ),
            None,
        ),
        id="continue_speaking told the changes, no tool list asked for",
    ),
    pytest.param(
        Relaying(CONTINUE_SPEAKING_TOOL, continuing_after_the_tools_were_listed, None),
        id="continue_speaking told the changes, the tool list already read",
    ),
]


@pytest.mark.parametrize("action", OPTIONAL_ARGUMENT_CALLS)
async def test_a_call_with_an_optional_argument_brings_its_meta_to_the_handler(
    gate: ScriptedGate, bearer: SecretStr, place: PlaceRef, tools: MemberTools, action: Relaying
) -> None:
    async with opened(gate, bearer) as session:
        answered = await action.send(session, place, META)

    assert (answered, tools.relayed) == (Relayed(action.answer, guarded=True), [META])


@pytest.mark.parametrize("action", EVERY_CALL)
async def test_a_call_without_a_meta_hands_the_app_no_call_and_answers_as_before(
    gate: ScriptedGate, bearer: SecretStr, place: PlaceRef, tools: MemberTools, action: Relaying
) -> None:
    async with opened(gate, bearer) as session:
        answered = await action.send(session, place, None)

    assert (answered, tools.relayed) == (action.answer, [None])


@pytest.mark.parametrize("marked", ["yes", 1, False], ids=["a string", "a number", "false"])
async def test_a_guarded_mark_that_is_not_true_is_an_unusable_answer(
    gate: ScriptedGate, bearer: SecretStr, place: PlaceRef, marked: object
) -> None:
    gate.script(
        CALL,
        lambda reply: reply.raw_result(
            {
                "content": [{"type": "text", "text": Spoken(spoken=True).model_dump_json()}],
                "isError": False,
                "_meta": {GUARDED_META_KEY: marked},
            }
        ),
    )

    async with opened(gate, bearer) as session:
        with pytest.raises(UnusableAnswer) as failure:
            await SPEAKING.send(session, place, META)

    assert failure.value.code == INVALID_ANSWER_CODE


@pytest.mark.parametrize(
    "meta",
    [META, told(THE_AGENT)],
    ids=["a meta the front would pass", "a meta the front would refuse"],
)
@pytest.mark.parametrize("tools", [{"undeclared": frozenset({"finish"})}], indirect=True)
async def test_a_finish_the_app_does_not_declare_sends_nothing_whatever_the_meta(
    gate: ScriptedGate, bearer: SecretStr, place: PlaceRef, tools: MemberTools, meta: CallMeta
) -> None:
    async with opened(gate, bearer) as session:
        answered = await session.continue_speaking(place, "hold-1", finish=True, meta=meta)

    assert (answered, gate.count(CALL), tools.relayed) == (Delivery.NOT_SERVED, 0, [])
