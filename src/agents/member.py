"""What an app and an agent say to each other about a member, written once.

An app writes these records and an agent's runner reads them: where the member stands in every
place (``Standing``), the window of lines one place shows (``PlaceWindow``), the state of one
place (``PlaceView``), the arguments of accepting and declining an invitation, of speaking,
stopping and continuing in a place and of setting the framing, what accepting, declining and
setting the framing answer when they refuse, what speaking and stopping answer (a sentence voiced,
or written as a line when the voice failed), and what the window says when people talk over the
member (``TalkedOver``), when the member is held by it (``Interrupted``), when it went on by itself
(``WentOn``), whether the member's voice at the place has failed (``VoiceState``) and whether
another member keeps the place (``PlaceFloor``).
``MemberFacts`` states who a member is, owner and name, as a lease keeps them. A runner reads a
standing, window or view with ``member_resource_from_json``, which ignores a key its release does
not know. The URIs name the resources that serve them; a URI is no credential, so a guessed one
yields nothing. This module is base, so a runner parses all of it without the ``mcp-server`` extra.

``agents.member`` is the one public path of these records, for hosts and runners alike: the modules
behind it stay importable, but a host imports from here, and a test holds that it exports every
public name of its leaves. ``agents.member_outcomes`` is no record: it is the runner's vocabulary
for how a call to an app's member endpoint fails and ends, and keeps its own path. A place's window
is the resource ``place_window_uri(place)`` and its view ``place_view_uri(place)``; each
``place_ref_from_*_uri`` returns the ``PlaceRef`` for that canonical spelling only and ``None`` for
anything else.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType
from typing import Annotated, Final, Self, get_args

from pydantic import (
    AnyHttpUrl,
    AwareDatetime,
    Field,
    StringConstraints,
    ValidationInfo,
    field_validator,
    model_validator,
)

from agents.figure_vocabulary import FigureFraming, FigureGesture
from agents.member_party import (
    PARTY_FIELDS,
    AnswerParties,
    CallMeta,
    CallReference,
    Parties,
    Party,
    PartyKind,
    RelayedCallRefusal,
    RelayedCallRefused,
    refuse_unsound_parties,
    without_parties,
)
from agents.member_place import (
    STANDING_URI,
    PlaceRef,
    place_ref_from_view_uri,
    place_ref_from_window_uri,
    place_view_uri,
    place_window_uri,
)
from agents.member_presentation import (
    FigureLook,
    FigureRef,
    HttpsFileRef,
    Look,
    LookName,
    Looks,
    VideoLook,
    VoiceName,
    Voices,
)
from agents.member_speaking import (
    ChangeCount,
    ContinuedSpeaking,
    ContinueSpeakingArguments,
    ContinueSpeakingRefusal,
    ContinueSpeakingRefused,
    DroppedSpeaking,
    HoldPlace,
    HoldPoint,
    Interrupted,
    PartialSpeech,
    PlaceFloor,
    SentenceTiming,
    SpeakAnswer,
    SpeakArguments,
    SpeakRefusal,
    SpeakRefused,
    Spoken,
    SpokenLanguage,
    StoppedSpeaking,
    StopSpeakingArguments,
    StopSpeakingRefusal,
    StopSpeakingRefused,
    StopTimes,
    TalkedOver,
    VoiceState,
    VoiceStyle,
    WentOn,
    WordEnd,
    Written,
    code_points_heard,
    has_words,
    hold_place,
    require_the_hold_the_sentence_answers,
    stop_times,
    words_of,
)
from agents.tools import ToolDeclaration, ToolEffect, tool_parameters
from agents.turn import (
    JsonObject,
    MarkerTrue,
    NonEmptyUnicodeText,
    StopOutcome,
    StrictModel,
    UnicodeText,
    is_false,
    is_none,
)

__all__ = [
    "ACCEPT_INVITATION_TOOL",
    "CONTINUE_SPEAKING_TOOL",
    "DECLINE_INVITATION_TOOL",
    "GESTURE_TOOL",
    "INVITATION_SECONDS",
    "LEASE_SECONDS",
    "LISTEN_ALLOWANCE_SECONDS",
    "LISTEN_BOUND_SECONDS",
    "MEMBER_RESOURCE_RECORDS",
    "MEMBER_TOOL_ARGUMENTS",
    "MEMBER_TOOL_RESULTS",
    "PARTY_FIELDS",
    "RELAYED_CALL_RECORDS",
    "SET_FRAMING_TOOL",
    "SET_TURN_STATE_TOOL",
    "SPEAK_TOOL",
    "STANDING_URI",
    "STOP_SPEAKING_TOOL",
    "AcceptInvitationArguments",
    "AcceptInvitationRefusal",
    "AcceptInvitationRefused",
    "AnswerParties",
    "CallMeta",
    "CallReference",
    "ChangeCount",
    "ContinueSpeakingArguments",
    "ContinueSpeakingRefusal",
    "ContinueSpeakingRefused",
    "ContinuedSpeaking",
    "DeclineInvitationArguments",
    "DeclineInvitationReason",
    "DeclineInvitationRefusal",
    "DeclineInvitationRefused",
    "DroppedSpeaking",
    "FigureLook",
    "FigureRef",
    "GestureArguments",
    "GestureRefusal",
    "GestureRefused",
    "HoldPlace",
    "HoldPoint",
    "HttpsFileRef",
    "Interrupted",
    "Invitation",
    "Look",
    "LookName",
    "Looks",
    "MemberFacts",
    "MemberResourceRecord",
    "MemberStanding",
    "OptionalTraceparent",
    "ParentPlace",
    "PartialSpeech",
    "Parties",
    "Party",
    "PartyKind",
    "PlaceEntry",
    "PlaceFloor",
    "PlaceRef",
    "PlaceView",
    "PlaceWindow",
    "Relayed",
    "RelayedCallRefusal",
    "RelayedCallRefused",
    "Sense",
    "SentenceTiming",
    "SetFramingArguments",
    "SetFramingRefusal",
    "SetFramingRefused",
    "SetTurnStateArguments",
    "SetTurnStateRefusal",
    "SetTurnStateRefused",
    "SpeakAnswer",
    "SpeakArguments",
    "SpeakRefusal",
    "SpeakRefused",
    "Spoken",
    "SpokenLanguage",
    "Standing",
    "StandingState",
    "StopSpeakingArguments",
    "StopSpeakingRefusal",
    "StopSpeakingRefused",
    "StopTimes",
    "StoppedSpeaking",
    "TalkedOver",
    "VideoLook",
    "VoiceName",
    "VoiceState",
    "VoiceStyle",
    "Voices",
    "WentOn",
    "WordEnd",
    "Written",
    "code_points_heard",
    "framing_tool",
    "gesture_tool",
    "has_words",
    "hold_place",
    "member_arguments",
    "member_resource_from_json",
    "place_ref_from_view_uri",
    "place_ref_from_window_uri",
    "place_view_uri",
    "place_window_uri",
    "refuse_unsound_parties",
    "require_the_hold_the_sentence_answers",
    "stop_times",
    "without_parties",
    "words_of",
]

LEASE_SECONDS: Final = 120
"""How long a member's lease lasts; each admitted call renews it."""


class Sense(StrEnum):
    """What a member may sense of a speaker: hearing, and seeing as the one still picture a tool
    of the app returns."""

    HEARING = "hearing"
    SEEING = "seeing"


class MemberFacts(StrictModel):
    """Who a member is, as its verified token states it at its latest admitted call: its owner's
    subject and its own name. A lease keeps them for ``LEASE_SECONDS`` from the renewal that
    carried them."""

    owner: NonEmptyUnicodeText
    name: UnicodeText


INVITATION_SECONDS: Final = 120
"""How long an invitation stands before it expires; the app opens it with this length."""
LISTEN_BOUND_SECONDS: Final = 50
"""The longest a listen lasts before it ends with the completion result."""
LISTEN_ALLOWANCE_SECONDS: Final = 5
"""How long an ended listen still counts as one: a runner listens again at once, which takes the
connection and one call of the port (a few milliseconds plus the port's latency), so the answer
never turns no between two listens; far below ``LEASE_SECONDS``."""
LARGEST_KEEP_DAYS: Final = 2_147_483_647
"""The largest keep period, in days, an app's store can hold: a signed 32-bit integer."""
ACCEPT_INVITATION_TOOL: Final = "accept_invitation"
"""The name of the tool that accepts an open invitation."""
DECLINE_INVITATION_TOOL: Final = "decline_invitation"
"""The name of the tool that declines an open invitation."""
SPEAK_TOOL: Final = "speak"
"""The name of the tool that says one sentence aloud in a place."""
STOP_SPEAKING_TOOL: Final = "stop_speaking"
"""The name of the tool that cuts the member's current sentence and its queue, or drops a held
one."""
CONTINUE_SPEAKING_TOOL: Final = "continue_speaking"
"""The name of the tool that lets a held sentence go on."""
GESTURE_TOOL: Final = "gesture"
"""The name of the tool that makes a gesture with the member's figure at a place."""
SET_FRAMING_TOOL: Final = "set_framing"
"""The name of the tool that sets how much of the member's figure shows at a place."""
SET_TURN_STATE_TOOL: Final = "set_turn_state"
"""The name of the tool that states whether the member's turns at a place answer."""


class StandingState(StrEnum):
    """Where the member stands at a place. A paused place is listed and a place the member left is
    absent, so a pause is told from a removal."""

    INVITED = "invited"
    ACTIVE = "active"
    PAUSED = "paused"


class Invitation(StrictModel):
    """An open invitation: its ``id``, ``epoch`` and the time it ``expires_at``.

    ``epoch`` is the place's removal epoch, so an accept after a removal is refused by the app.
    The accept and the decline name the invitation by ``id`` and ``epoch``."""

    id: NonEmptyUnicodeText
    epoch: int = Field(ge=0)
    expires_at: AwareDatetime


class ParentPlace(StrictModel):
    """The place a standing's place lies inside: ``app`` is the parent app's MCP resource URL and
    ``place`` the place there. A runner compares both with a place it holds, ``app`` as a parsed
    URL, so equal addresses in another spelling match; the record grants nothing."""

    app: AnyHttpUrl
    place: PlaceRef


class Standing(StrictModel):
    """One place, the member's state there and, exactly when invited, the invitation; any other
    combination is refused at construction.

    ``place`` is opaque to all but the app. A runner reads the invitation from here and answers it
    with ``accept_invitation`` or ``decline_invitation``.
    """

    place: PlaceRef
    state: Annotated[StandingState, Field(strict=False)]
    invitation: Invitation | None = None
    serves_view: bool = Field(default=False, exclude_if=is_false)
    """Whether the app serves this place's ``PlaceView`` beside its window; both URIs are then
    listed among the member's current resources. Unset, no pulse for the view is
    delivered, and the key is left out of the JSON."""
    parent: ParentPlace | None = Field(default=None, exclude_if=is_none)
    """The place this place lies inside, if another app's place holds it; the app sets it from
    the invitation on and keeps it while the member holds the place."""

    @model_validator(mode="after")
    def _invitation_exactly_when_invited(self) -> Self:
        if (self.state is StandingState.INVITED) != (self.invitation is not None):
            raise ValueError("an invitation is carried exactly when the state is invited")
        return self


class MemberStanding(StrictModel):
    """Every place the member is in at the moment it was read, the resource ``STANDING_URI`` answers
    with; a place left is absent. It is the whole standing, so a read after a lost, repeated or
    late notification shows today's truth."""

    standings: tuple[Standing, ...]


class AcceptInvitationArguments(StrictModel):
    """The arguments of ``accept_invitation``: the place and the invitation's id and epoch, and
    optionally the agent's ``looks``, first choice first, and its ``voices``, the names of the
    voices it would speak with, first choice first; an absent one means the app's own default. The
    app shows the first look it can. The app passes the ``voices`` unchanged and in order to its
    speech service, which picks the voice. ``keep_days`` is how many days the agent's runner keeps
    what it remembers of its stay, at most the largest keep period an app's store can hold; the
    app shows it at the place, and an absent one says the runner names none."""

    place: PlaceRef
    invitation: NonEmptyUnicodeText
    epoch: int = Field(ge=0)
    looks: Looks | None = Field(default=None, exclude_if=is_none)
    voices: Voices | None = Field(default=None, exclude_if=is_none)
    keep_days: int | None = Field(default=None, ge=1, le=LARGEST_KEEP_DAYS, exclude_if=is_none)


class AcceptInvitationRefusal(StrEnum):
    """Why the app does not accept an invitation: ``stale_invitation`` when the invitation is no
    longer standing, has expired, or its id or epoch no longer matches, or the member holds no
    lease; ``two_seats`` when the person who brought the member does not hold exactly
    one seat in the place, the inviting one; ``sponsor_away`` when that person's seat lost its
    connection and waits to resume; ``busy`` when the place has no free seat;
    ``not_everyone_agreed`` when someone at the place is not known to share places with agents;
    ``no_sharing_list`` when the app holds no valid list of those choices, so the invitation
    stands."""

    STALE_INVITATION = "stale_invitation"
    TWO_SEATS = "two_seats"
    SPONSOR_AWAY = "sponsor_away"
    BUSY = "busy"
    NOT_EVERYONE_AGREED = "not_everyone_agreed"
    NO_SHARING_LIST = "no_sharing_list"


class AcceptInvitationRefused(StrictModel):
    """What ``accept_invitation`` answers on a refusal, as JSON in an ``is_error`` result."""

    refused: Annotated[AcceptInvitationRefusal, Field(strict=False)]


class DeclineInvitationReason(StrEnum):
    """Why the runner declines an invitation: ``busy`` when the runner is at its own limit of how
    many places it is in at once; not the app's full place, which the app
    refuses as ``busy`` too."""

    BUSY = "busy"


class DeclineInvitationArguments(StrictModel):
    """The arguments of ``decline_invitation``: the place, the invitation's id and epoch, and the
    reason; a decline needs no lease, as it seats nothing."""

    place: PlaceRef
    invitation: NonEmptyUnicodeText
    epoch: int = Field(ge=0)
    reason: Annotated[DeclineInvitationReason, Field(strict=False)]


class DeclineInvitationRefusal(StrEnum):
    """Why the app does not take a decline: ``stale_invitation`` when the invitation is not that
    member's, no longer stands, has expired, or its id or epoch no longer matches."""

    STALE_INVITATION = "stale_invitation"


class DeclineInvitationRefused(StrictModel):
    """What ``decline_invitation`` answers on a refusal, as JSON in an ``is_error`` result."""

    refused: Annotated[DeclineInvitationRefusal, Field(strict=False)]


class SetTurnStateArguments(StrictModel):
    """The arguments of ``set_turn_state``: the place and why the member's turns there stop; an
    absent ``stopped`` states that they answer. The value is a closed outcome, never free text.
    ``thinking`` states instead that a turn is running there; it does not fit with ``stopped``."""

    place: PlaceRef
    stopped: Annotated[StopOutcome, Field(strict=False)] | None = Field(
        default=None, exclude_if=is_none
    )
    thinking: bool = Field(default=False, exclude_if=is_false)

    @field_validator("thinking")
    @classmethod
    def _a_running_turn_has_no_stop(cls, thinking: bool, info: ValidationInfo) -> bool:
        """Checked here so a refusal names ``thinking``; a model-level error has no path."""
        if thinking and info.data.get("stopped") is not None:
            raise ValueError("a running turn has no stop outcome")
        return thinking


class SetTurnStateRefusal(StrEnum):
    """Why the app does not take a statement: ``not_held`` when the caller holds no seat, active or
    paused, at the place."""

    NOT_HELD = "not_held"


class SetTurnStateRefused(StrictModel):
    """What ``set_turn_state`` answers on a refusal, as JSON in an ``is_error`` result."""

    refused: Annotated[SetTurnStateRefusal, Field(strict=False)]


# The docstring is the schema's description, so it is written for the model.
class GestureArguments(StrictModel):
    """The place and the gesture your figure makes there."""

    place: PlaceRef
    gesture: Annotated[FigureGesture, Field(strict=False)]


class SetFramingArguments(StrictModel):
    """The place and the framing your figure takes there: how much of you the people see, from your
    face to your whole body. The framing stays until you set another."""

    place: PlaceRef
    framing: Annotated[FigureFraming, Field(strict=False)]


MEMBER_TOOL_ARGUMENTS: Final[Mapping[str, type[StrictModel]]] = MappingProxyType(
    {
        ACCEPT_INVITATION_TOOL: AcceptInvitationArguments,
        DECLINE_INVITATION_TOOL: DeclineInvitationArguments,
        SPEAK_TOOL: SpeakArguments,
        STOP_SPEAKING_TOOL: StopSpeakingArguments,
        CONTINUE_SPEAKING_TOOL: ContinueSpeakingArguments,
        GESTURE_TOOL: GestureArguments,
        SET_FRAMING_TOOL: SetFramingArguments,
        SET_TURN_STATE_TOOL: SetTurnStateArguments,
    }
)
"""The arguments record of each member tool by the tool's name. The person front checks a call
against it before the handler runs."""


def member_arguments[ArgumentsT: StrictModel](
    model: type[ArgumentsT], arguments: JsonObject
) -> ArgumentsT:
    """The arguments as the model, parsed as JSON as an agent sends them (a list is a ``Voices``
    tuple); a ``ValidationError`` when they do not fit it.

    The person front checks a call with it before the handler runs: a member tool's against its
    record, an app's own tool's against its ``PersonTool.arguments``.
    A call that does not fit answers an ``is_error`` result whose text is ``the arguments do not
    fit the tool: `` and each failing path in dots with its pydantic error type in parentheses,
    once each and sorted. A step of a path is written when it is an index or a word the record's
    own JSON schema declares (``agents.tools.schema_words``): a property name, such as a field, an
    ``enum`` entry, such as a gesture, or a ``const``, such as a look's ``kind``. Any other step,
    such as a key the caller made up, reads ``[key]``, neighbouring ones as one; a failure of the
    record as a whole has no path, and no input value appears. The tool-call line is ``refused``
    with reason ``tool_error``; a tool with no record is not checked."""
    return model.model_validate_json(json.dumps(arguments))


class Relayed(StrictModel):
    """What ``gesture`` answers, as JSON and without ``is_error``, when the app has handed the
    gesture to the people at the place; the field is exactly the JSON ``true``. It does not say
    that a page played it."""

    relayed: MarkerTrue


class GestureRefusal(StrEnum):
    """Why the app does not relay a gesture: ``not_active`` when the member left, was removed or
    is paused."""

    NOT_ACTIVE = "not_active"


class GestureRefused(StrictModel):
    """What ``gesture`` answers on a refusal, as JSON in an ``is_error`` result."""

    refused: Annotated[GestureRefusal, Field(strict=False)]


class SetFramingRefusal(StrEnum):
    """Why the app does not take a framing: ``not_active`` when the member left, was removed or is
    paused."""

    NOT_ACTIVE = "not_active"


class SetFramingRefused(StrictModel):
    """What ``set_framing`` answers on a refusal, as JSON in an ``is_error`` result."""

    refused: Annotated[SetFramingRefusal, Field(strict=False)]


MEMBER_TOOL_RESULTS: Final[Mapping[str, tuple[type[StrictModel], ...]]] = MappingProxyType(
    {
        ACCEPT_INVITATION_TOOL: (AcceptInvitationRefused,),
        DECLINE_INVITATION_TOOL: (DeclineInvitationRefused,),
        SPEAK_TOOL: (Spoken, Written, SpeakRefused),
        STOP_SPEAKING_TOOL: (StoppedSpeaking, DroppedSpeaking, StopSpeakingRefused),
        CONTINUE_SPEAKING_TOOL: (ContinuedSpeaking, ContinueSpeakingRefused),
        GESTURE_TOOL: (Relayed, GestureRefused),
        SET_FRAMING_TOOL: (SetFramingRefused,),
        SET_TURN_STATE_TOOL: (SetTurnStateRefused,),
    }
)
"""The answer records each member tool may return, as JSON, by the tool's name; the keys are
those of ``MEMBER_TOOL_ARGUMENTS``. A success the app does not pin to a record (an accepted
invitation, a decline, a framing, a turn state) lists only its refusal."""


def gesture_tool() -> ToolDeclaration:
    """The declaration of ``GESTURE_TOOL`` as an agent sees it. An app offers it only while the
    seat's shown look plays gestures; its schema's enum is the gestures the agent can make."""
    return ToolDeclaration(
        name=GESTURE_TOOL,
        description="Make a gesture with your figure at a place, as a person waves.",
        parameters=tool_parameters(GestureArguments),
        effect=ToolEffect.SIDE_EFFECTING,
    )


def framing_tool() -> ToolDeclaration:
    """The declaration of ``SET_FRAMING_TOOL`` as an agent sees it. An app offers it only while the
    seat's shown look plays framings; its schema's enum is the framings the agent can take."""
    return ToolDeclaration(
        name=SET_FRAMING_TOOL,
        description="Set how much of your figure shows at a place, from your face to your body.",
        parameters=tool_parameters(SetFramingArguments),
        effect=ToolEffect.SIDE_EFFECTING,
    )


OptionalTraceparent = Annotated[
    Annotated[str, StringConstraints(max_length=256)] | None,
    Field(default=None, exclude_if=is_none),
]
"""A W3C ``traceparent`` as an app stores it, left out of the JSON when absent. Only its length is
bound here: logline's ``unit_trace`` is the one reader and starts a new trace for a value it
cannot parse."""


class PlaceEntry(StrictModel):
    """One line of a place; ``kind`` is the app's own text, ``own`` marks the member's line and
    ``spoken`` a line said aloud and heard, one finished utterance, rather than written. A line
    enters once its sentence has ended and is never changed; ``cut`` marks a spoken sentence cut
    before its end, whose ``text`` is the part heard up to the cut, or the whole sentence when the
    app cannot tell how far it played. ``act`` marks a written line that says what someone did
    rather than what someone said: it is told and never calls the member to act, and in the voice
    loop it counts no words of a talk-over and ends nobody's utterance, whoever's name it carries.
    ``continues``
    marks a spoken line whose speaker's next sentence at the place already waits to play as the
    line enters; the app copies that fact and decides nothing on it. ``language`` is the ISO 639-1
    code a spoken line was heard in; absent, the app names none. ``traceparent`` is the trace the
    line entered in, which a runner continues in the turn the line wakes. ``by`` is who said or did
    it, ``audience`` whom it reached and ``present`` who was at the place as it entered, except
    every party that came after its words began; ``origin`` is the party whose relayed call
    produced the line, and ``origin_reference`` the reference that one call carried, its runner's
    own name for what the call's words were built from, no person, place or text. A reader resolves
    it only under the line's ``origin``, and a line without ``origin`` has none. An app serves these
    five only to an agent account, and each is optional:
    ``audience`` errs only narrow, on the app's own positive evidence, and ``present`` never names
    a party that was not at the place as it entered or that came after its words began: an app
    that cannot tell who was there names fewer. A line whose ``audience`` and ``present`` the app
    does not stamp carries ``by`` alone, or none of ``by``, ``audience`` and ``present``."""

    seq: int = Field(ge=1)
    kind: NonEmptyUnicodeText
    name: NonEmptyUnicodeText
    text: NonEmptyUnicodeText
    own: bool
    spoken: bool = False
    cut: bool = Field(default=False, exclude_if=is_false)
    act: bool = Field(default=False, exclude_if=is_false)
    continues: bool = Field(default=False, exclude_if=is_false)
    language: SpokenLanguage | None = Field(default=None, exclude_if=is_none)
    traceparent: OptionalTraceparent
    by: Party | None = Field(default=None, exclude_if=is_none)
    audience: Parties | None = Field(default=None, exclude_if=is_none)
    present: Parties | None = Field(default=None, exclude_if=is_none)
    origin: Party | None = Field(default=None, exclude_if=is_none)
    origin_reference: CallReference | None = Field(default=None, exclude_if=is_none)

    @property
    def said_by_a_person(self) -> bool:
        """Whether the line says what someone else said, and so may call the member to answer."""
        return not (self.own or self.act)

    @model_validator(mode="after")
    def _its_parties_keep_the_record_rules(self) -> Self:
        refuse_unsound_parties(
            by=self.by, audience=self.audience, present=self.present, origin=self.origin
        )
        return self

    @model_validator(mode="after")
    def _only_a_line_with_an_origin_has_its_reference(self) -> Self:
        if self.origin_reference is not None and self.origin is None:
            raise ValueError("only a line with an origin has its reference")
        return self

    @model_validator(mode="after")
    def _only_a_spoken_line_is_cut(self) -> Self:
        if self.cut and not self.spoken:
            raise ValueError("only a spoken line is cut")
        return self

    @model_validator(mode="after")
    def _a_spoken_line_is_no_act(self) -> Self:
        if self.act and self.spoken:
            raise ValueError("a spoken line is no act")
        return self

    @model_validator(mode="after")
    def _only_a_spoken_line_continues(self) -> Self:
        if self.continues and not self.spoken:
            raise ValueError("only a spoken line continues")
        return self

    @model_validator(mode="after")
    def _only_a_spoken_line_has_a_language(self) -> Self:
        if self.language is not None and not self.spoken:
            raise ValueError("only a spoken line has a language")
        return self

    @model_validator(mode="after")
    def _a_cut_line_does_not_continue(self) -> Self:
        if self.continues and self.cut:
            raise ValueError("a cut line does not continue")
        return self


class PlaceWindow(StrictModel):
    """The lines of one place from ``starts_at`` on, in ascending ``seq``; ``seq`` may skip.

    ``generation`` names the run of ``seq`` numbers the window belongs to, and every stay of the
    member at the place starts a new window ``generation`` that never repeats across the member's
    stays there, so a random token or a durable count, never a count kept in memory. A stay runs
    from the member's seating at the place, by an accept or by a tool that enters a place, until
    it leaves or is sent away; a reconnect is no new stay. Inside a stay the ``generation`` may
    still change where it does today, at a new run of ``seq``. An empty window is
    valid, and its ``starts_at`` is the ``seq`` the next line will get. ``talked_over`` is set
    only while people talk over the member; a person's partial and finished line are never both
    in one read. ``interrupted`` is set exactly while the member is held, and leaves in the same
    change that ends the hold; a new ``generation`` carries none. ``went_on`` names the latest hold
    of this ``generation`` that ended by itself; it arises in the change that ends that hold and
    stays until a later one replaces it. ``voice_state`` states a failure of the member's voice at
    the place, for that member there; absent, the app states nothing. ``place_floor`` states
    whether another member keeps the place as the window is read; absent, the app states nothing.
    ``present`` is whom the member's next output at the place reaches, the member included; it
    errs only wide, and an app serves it only to an agent account.
    """

    generation: NonEmptyUnicodeText
    starts_at: int = Field(ge=1)
    entries: tuple[PlaceEntry, ...]
    talked_over: TalkedOver | None = Field(default=None, exclude_if=is_none)
    interrupted: Interrupted | None = Field(default=None, exclude_if=is_none)
    went_on: WentOn | None = Field(default=None, exclude_if=is_none)
    voice_state: Annotated[VoiceState, Field(strict=False)] | None = Field(
        default=None, exclude_if=is_none
    )
    place_floor: Annotated[PlaceFloor, Field(strict=False)] | None = Field(
        default=None, exclude_if=is_none
    )
    present: Parties | None = Field(default=None, exclude_if=is_none)

    @model_validator(mode="after")
    def _its_present_keeps_the_record_rules(self) -> Self:
        refuse_unsound_parties(present=self.present)
        return self

    @model_validator(mode="after")
    def _entries_ascend_from_the_start(self) -> Self:
        seqs = [line.seq for line in self.entries]
        if any(later <= earlier for earlier, later in zip(seqs, seqs[1:], strict=False)):
            raise ValueError("entries must have strictly ascending seq")
        if seqs and seqs[0] != self.starts_at:
            raise ValueError("a non-empty window starts at its first entry's seq")
        return self


class PlaceView(StrictModel):
    """The state of one place for the member, as the app serves it.

    ``state`` is the app's document, carried untouched and never read here. ``revision`` changes
    whenever the place moves on for this member, that is whenever what the member may do or must
    act on changes; parts of ``state`` that say only who is present may change without it.
    A place may rest its view while it wants nothing from the member, at revision 0 with an empty
    ``state``, ``awaits_you`` false and no ``traceparent``; when it asks again the revision moves to
    a value other than 0 that it never served before.
    ``awaits_you`` says the place waits for this member to act; the app decides it from the state
    at that revision, so one revision has one ``awaits_you``. ``traceparent`` is the trace the
    revision moved in, which a runner continues in the turn it wakes. ``audience`` is whom the app
    shows the state to now or on their return, every seat included; the place's ``present`` is
    read from its window alone, and an app serves ``audience`` only to an agent account.

    The window carries what happened at the place, in lines, the view the place's newest state. A
    change's lines are readable no later than the revision they lead to: a change that adds lines
    and moves the revision signals both URIs, a change of the revision alone signals the view and
    a line alone the window. A runner reads the view, then the window, so the window may already
    hold lines past the view's revision.
    """

    revision: int = Field(ge=0)
    awaits_you: bool
    state: JsonObject
    traceparent: OptionalTraceparent
    audience: Parties | None = Field(default=None, exclude_if=is_none)

    @model_validator(mode="after")
    def _its_audience_keeps_the_record_rules(self) -> Self:
        refuse_unsound_parties(audience=self.audience)
        return self


type MemberResourceRecord = MemberStanding | PlaceWindow | PlaceView
"""The records a member resource carries as JSON, the ones ``MemberResources.read`` returns."""

MEMBER_RESOURCE_RECORDS: Final[tuple[type[StrictModel], ...]] = get_args(
    MemberResourceRecord.__value__
)
"""Each of ``MemberResourceRecord``; a record they nest travels inside their schema."""


RELAYED_CALL_RECORDS: Final[tuple[type[StrictModel], ...]] = (
    CallMeta,
    RelayedCallRefused,
    AnswerParties,
)
"""What a relayed call carries on the wire: the meta a runner sends, the refusal the front answers
and the parties an app tells of its answer."""


def member_resource_from_json[RecordT: MemberResourceRecord](
    record: type[RecordT], text: str | bytes
) -> RecordT:
    """``record`` read from ``text``, a key of any depth this release does not know dropped, never
    carried; every field, enum value and rule across fields it knows is checked as the default parse
    does, and a view's ``state`` keeps every key."""
    return record.model_validate_json(text, extra="ignore")
