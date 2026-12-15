"""What a runner reads of an app and asks of it: the member session's contract.

A call that carries a ``CallMeta`` answers a ``Relayed`` answer or the person front's
``RelayedCallRefusal`` as a value; one without answers as it always did.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from typing import Literal, Protocol, overload

from agents.mcp_client.results import Relayed
from agents.member import (
    AcceptInvitationArguments,
    AcceptInvitationRefusal,
    CallMeta,
    ContinueSpeakingRefusal,
    DeclineInvitationArguments,
    DeclineInvitationRefusal,
    MemberStanding,
    PlaceRef,
    PlaceView,
    PlaceWindow,
    RelayedCallRefusal,
    SetTurnStateArguments,
    SetTurnStateRefusal,
    SpeakAnswer,
    SpeakRefusal,
    StopSpeakingRefusal,
)
from agents.member_outcomes import Delivery, UnrecognisedRefusal
from agents.skills import Skill, SkillListing
from agents.tools import JsonObject, ToolDeclaration, ToolOutcome


@dataclass(frozen=True)
class ResourceWake:
    """The resource at ``uri`` changed and may need to be read again."""

    uri: str


@dataclass(frozen=True)
class ToolsWake:
    """The tools the app offers this member changed and may need to be listed again."""


type MemberWake = ResourceWake | ToolsWake


@dataclass(frozen=True)
class AppDiscovery:
    """What the app said of itself when the session found its protocol revision."""

    instructions: str | None
    declares_skills: bool


class MemberSession(Protocol):
    """What a runner reads of an app and asks of it; each call fails with a ``StatusFailure``,
    ``Unreachable`` or ``UnusableAnswer``, except a transport failure. An error answer of a member
    tool call is a value when it is a refusal of the library's record; ``accept`` and ``decline``
    answer ``UnrecognisedRefusal`` for text that is none, and the other member calls raise
    ``UnusableAnswer`` for it, as they do for any answer that is no record of the tool.

    An optional argument the app's tool does not declare is left out of the call and the session
    tells ``on_argument_left_out`` an ``ArgumentLeftOut``; a required one is never dropped.

    A transport failure of a call, such as a request the app leaves unanswered for
    ``stream_seconds``, reaches the call as a bare ``asyncio.CancelledError``; the ``Unreachable``
    is raised when the session ends.
    """

    def listen(self) -> AbstractAsyncContextManager[AsyncIterator[MemberWake]]:
        """A stream of wakes; entering returns once the app acknowledged it with the standing
        honored.

        Iterating yields a wake for each change of a resource or of the app's tools, in the order
        the app sent them, and ends when the app ends the stream. The stream, its acknowledgement
        and everything the body does share one deadline. Entering raises
        ``UnusableAnswer(listen_not_honored)`` when the app does not acknowledge the stream with
        the standing honored.

        An exception of the body leaves at its yield unchanged. The stream maps only its own
        failures: its opening, ``SubscriptionLost`` during iteration and its deadline.
        """
        ...

    async def read_standing(self) -> MemberStanding:
        """Every standing of the member."""
        ...

    async def read_place(self, place: PlaceRef) -> PlaceWindow | None:
        """The place's window, or ``None`` when the app shows it to this member no more."""
        ...

    async def read_view(self, place: PlaceRef) -> PlaceView | None:
        """The place's view, or ``None`` when the app shows it to this member no more."""
        ...

    async def read_discovery(self) -> AppDiscovery:
        """What the app said of itself; no request."""
        ...

    async def declared_tools(self) -> tuple[ToolDeclaration, ...]:
        """The first page of the app's tools, each with its facts as listed, or ``None`` for a tool
        that lists none.

        A listing with a declaration that fails validation, facts that fail validation included,
        or a name given twice is an ``UnusableAnswer(invalid_answer)`` and keeps nothing.
        """
        ...

    def kept_tools(self) -> tuple[ToolDeclaration, ...] | None:
        """The list ``declared_tools`` kept, or ``None`` when there is none.

        A list is kept while a stream that honoured the app's tools notice is open and no notice,
        acknowledgement or stream end came after the listing started.
        """
        ...

    def tools_notices(self) -> int:
        """How many tools notices this session received."""
        ...

    @overload
    async def invoke(self, name: str, arguments: JsonObject, *, meta: None = None) -> ToolOutcome:
        """The tool's outcome, an error one included.

        A name the app never declared is no outcome: the app answers 400, which raises
        ``StatusFailure``. A declared tool outside the app's current offer returns an error
        ``ToolOutcome``, so a runner that keeps a tool list handles both.
        """
        ...

    @overload
    async def invoke(
        self, name: str, arguments: JsonObject, *, meta: CallMeta
    ) -> Relayed[ToolOutcome] | RelayedCallRefusal:
        """The call relayed with the people it was told and its sets: the outcome of the tool
        with whether the front compared the call and the ``parties`` the app told of its answer, or
        the front's refusal, before the app's handler ran. A refusal of the tool itself stays its
        outcome inside ``Relayed``; a ``guarded`` mark that is not true, or ``parties`` that break
        the party rules, is an ``UnusableAnswer``."""
        ...

    async def accept(
        self, arguments: AcceptInvitationArguments
    ) -> AcceptInvitationRefusal | UnrecognisedRefusal | None:
        """``None`` when joined, else the refusal."""
        ...

    async def decline(
        self, arguments: DeclineInvitationArguments
    ) -> Delivery | DeclineInvitationRefusal | UnrecognisedRefusal:
        """Declines an invitation, unless the app lists no tool to decline with, which leaves the
        invitation to run out (``Delivery.NOT_SERVED``); the refusal says the invitation is
        gone."""
        ...

    @overload
    async def speak(
        self,
        place: PlaceRef,
        sentence: str,
        style: str | None = None,
        interrupted: str | None = None,
        *,
        keeps_queue: bool = False,
        told_changes: int | None = None,
        meta: None = None,
    ) -> SpeakAnswer | SpeakRefusal:
        """That the sentence starts to play, that the app wrote it at the place instead, or why it
        does not speak it.

        ``style`` is how it sounds, passed on unchanged; ``interrupted`` names the hold the
        sentence answers instead of the held rest; ``keeps_queue``, with ``interrupted``, keeps
        the queue behind the sentence. An app whose ``speak`` does not declare ``keeps_queue``
        is sent the call without it, the tools listed first, and the queue then answers
        ``stopped``. ``told_changes``, with ``interrupted``, is the ``Interrupted.worded_changes``
        the decision was told; an app that declares none is sent the call without it, and the app
        refuses ``stale`` a sentence told fewer than it counted. A sentence that names a hold
        answers when it plays, so its answer can come late and as ``not_interrupted``.
        ``keeps_queue`` or ``told_changes`` without ``interrupted`` raises ``ValueError`` before
        anything is sent, against every app. An answer that is none of these is an
        ``UnusableAnswer``.
        """
        ...

    @overload
    async def speak(
        self,
        place: PlaceRef,
        sentence: str,
        style: str | None = None,
        interrupted: str | None = None,
        *,
        keeps_queue: bool = False,
        told_changes: int | None = None,
        meta: CallMeta,
    ) -> Relayed[SpeakAnswer | SpeakRefusal] | RelayedCallRefusal:
        """The call relayed with its ``meta``, as ``invoke`` answers one: the answer ``speak``
        gives, or the front's refusal."""
        ...

    @overload
    async def continue_speaking(
        self,
        place: PlaceRef,
        interrupted: str,
        *,
        finish: bool = False,
        told_changes: int | None = None,
        meta: None = None,
    ) -> ContinueSpeakingRefusal | Literal[Delivery.NOT_SERVED] | None:
        """``None`` when the held sentence goes on, else the refusal.

        The answer comes when the sentence plays on, which waits until no person of the hold's
        talk-over speaks, so it can come late and as ``not_interrupted``. With ``finish``, only
        the held sentence's rest plays and the queue is dropped. It is sent only to an app whose
        ``continue_speaking`` declares ``finish``, the tools listed first; otherwise nothing is
        sent and the outcome is ``Delivery.NOT_SERVED``. ``told_changes`` is the
        ``Interrupted.worded_changes`` the decision was told; an app that declares none is sent
        the call without it, and the app refuses ``stale`` a call told fewer than it counted.
        """
        ...

    @overload
    async def continue_speaking(
        self,
        place: PlaceRef,
        interrupted: str,
        *,
        finish: bool = False,
        told_changes: int | None = None,
        meta: CallMeta,
    ) -> (
        Relayed[ContinueSpeakingRefusal | None] | RelayedCallRefusal | Literal[Delivery.NOT_SERVED]
    ):
        """The call relayed with its ``meta``, as ``invoke`` answers one. ``Delivery.NOT_SERVED``,
        which sends nothing, is no answer of the app and stays outside ``Relayed``."""
        ...

    async def stop_speaking(
        self, place: PlaceRef, interrupted: str, *, told_changes: int | None = None
    ) -> StopSpeakingRefusal | None:
        """``None`` when the hold ended with nothing more said, else the refusal.

        ``told_changes`` is the ``Interrupted.worded_changes`` the decision was told; an app that
        declares none is sent the call without it, and the app refuses ``stale`` a call told
        fewer than it counted. A stop that ends no decision of its own names none."""
        ...

    async def set_turn_state(self, statement: SetTurnStateArguments) -> SetTurnStateRefusal | None:
        """``None`` when the app took what the member's turns at the place do, else the refusal."""
        ...

    async def list_skills(self, cursor: str | None = None, *, listed: int = 0) -> SkillListing:
        """One page of the app's skills, from the start or from ``cursor``.

        A page that breaks a rule is an ``UnusableAnswer`` whose ``entry`` is the index, counting
        the ``listed`` entries of the pages before, of the entry that did.
        """
        ...

    async def get_skill(self, uri: str) -> Skill:
        """The skill whose ``SKILL.md`` is at ``uri``, once the file proves to be what the app's
        entry promised; raises ``SkillRefused`` for a file that is not."""
        ...
