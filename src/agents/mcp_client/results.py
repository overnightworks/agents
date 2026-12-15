"""What the member session reads out of an app's answers: records, tools, pictures and refusals.

A refusal the app answers with is a value; an answer that is none of the records this release
knows is an ``UnusableAnswer`` that carries none of the app's content. A call sent with a
``CallMeta`` is read as a ``Relayed`` answer or the front's ``RelayedCallRefusal``.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Final, override

from mcp_types import (
    CallToolResult,
    ImageContent,
    ReadResourceResult,
    RequestParamsMeta,
    TextContent,
    TextResourceContents,
    Tool,
)
from pydantic import BaseModel, TypeAdapter, ValidationError

from agents.mcp_wire import (
    ANSWER_PARTIES_META_KEY,
    CALL_META_KEY,
    GUARDED_META_KEY,
    TOOL_FACTS_META_KEY,
)
from agents.member import (
    AcceptInvitationRefusal,
    AcceptInvitationRefused,
    AnswerParties,
    ContinueSpeakingRefusal,
    ContinueSpeakingRefused,
    DeclineInvitationRefusal,
    DeclineInvitationRefused,
    MemberResourceRecord,
    PlaceRef,
    RelayedCallRefusal,
    RelayedCallRefused,
    SpeakAnswer,
    SpeakRefusal,
    SpeakRefused,
    member_resource_from_json,
)
from agents.member_outcomes import INVALID_ANSWER_CODE, UnrecognisedRefusal, UnusableAnswer
from agents.tools import (
    JsonObject,
    ToolDeclaration,
    ToolEffect,
    ToolFacts,
    ToolImage,
    ToolOutcome,
)
from agents.turn import TOOL_IMAGE_MEDIA_TYPE

_SPEAK_ANSWER: Final = TypeAdapter(SpeakAnswer)


def record_of[Record: MemberResourceRecord](
    record: type[Record], result: ReadResourceResult
) -> Record:
    text = "".join(
        block.text for block in result.contents if isinstance(block, TextResourceContents)
    )
    try:
        return member_resource_from_json(record, text)
    except ValidationError:
        raise UnusableAnswer(INVALID_ANSWER_CODE) from None


def declaration_of(tool: Tool) -> ToolDeclaration:
    read_only = tool.annotations is not None and bool(tool.annotations.read_only_hint)
    listed = tool.meta or {}
    return ToolDeclaration(
        name=tool.name,
        description=tool.description or "",
        parameters=tool.input_schema,
        effect=ToolEffect.READ_ONLY if read_only else ToolEffect.SIDE_EFFECTING,
        facts=ToolFacts.model_validate(listed[TOOL_FACTS_META_KEY])
        if TOOL_FACTS_META_KEY in listed
        else None,
    )


def text_of(result: CallToolResult) -> str:
    return "".join(block.text for block in result.content if isinstance(block, TextContent))


class _UnshownToolImage(ToolImage):
    """A tool image whose representation names no byte of the picture."""

    @override
    def __repr_args__(self) -> Iterable[tuple[str | None, object]]:
        return ()


def picture_of(result: CallToolResult) -> ToolImage | None:
    """The one picture of the result, as the wire carries it; none when the result holds no image
    block.

    An image block is the wire's picture, so one that breaks the wire, a second one included, is an
    unusable answer. Audio and resource blocks are not read.
    """
    blocks = [block for block in result.content if isinstance(block, ImageContent)]
    if not blocks:
        return None
    if len(blocks) > 1 or blocks[0].mime_type != TOOL_IMAGE_MEDIA_TYPE:
        raise UnusableAnswer(INVALID_ANSWER_CODE)
    try:
        return _UnshownToolImage.model_validate({"content": blocks[0].data})
    except ValidationError:
        raise UnusableAnswer(INVALID_ANSWER_CODE) from None


def accept_refusal_of(text: str) -> AcceptInvitationRefusal | UnrecognisedRefusal:
    try:
        return AcceptInvitationRefused.model_validate_json(text).refused
    except ValidationError:
        return UnrecognisedRefusal.UNRECOGNISED


def decline_refusal_of(text: str) -> DeclineInvitationRefusal | UnrecognisedRefusal:
    try:
        return DeclineInvitationRefused.model_validate_json(text).refused
    except ValidationError:
        return UnrecognisedRefusal.UNRECOGNISED


def speak_answer_of(result: CallToolResult) -> SpeakAnswer | SpeakRefusal:
    text = text_of(result)
    try:
        if result.is_error:
            return SpeakRefused.model_validate_json(text).refused
        return _SPEAK_ANSWER.validate_json(text)
    except ValidationError:
        raise UnusableAnswer(INVALID_ANSWER_CODE) from None


def continue_speaking_answer_of(result: CallToolResult) -> ContinueSpeakingRefusal | None:
    return refusal_in(ContinueSpeakingRefused, result).refused if result.is_error else None


def outcome_of(result: CallToolResult) -> ToolOutcome:
    return ToolOutcome(text_of(result), result.is_error, picture_of(result))


def naming_hold(
    place: PlaceRef, interrupted: str, *, finish: bool = False, told_changes: int | None = None
) -> JsonObject:
    """The wire's arguments of ``continue_speaking`` and ``stop_speaking``, built unvalidated as
    ``speak``'s are; ``finish`` is the one ``continue_speaking`` takes, left out while false, and
    ``told_changes`` is left out while unset."""
    arguments: JsonObject = {"place": place.model_dump(mode="json"), "interrupted": interrupted}
    if finish:
        arguments["finish"] = True
    if told_changes is not None:
        arguments["told_changes"] = told_changes
    return arguments


def refusal_in[Refused: BaseModel](refused: type[Refused], result: CallToolResult) -> Refused:
    try:
        return refused.model_validate_json(text_of(result))
    except ValidationError:
        raise UnusableAnswer(INVALID_ANSWER_CODE) from None


@dataclass(frozen=True)
class Relayed[Reply]:
    """An answer the app sent to a call that carried a ``CallMeta``, whether the person front
    compared the call's ``told_present`` with the people at its place before the app saw it, and the
    ``AnswerParties`` the app told of the answer, ``None`` when it told none.

    ``answer`` holds only what the app sent: the ``ToolOutcome`` of ``invoke``, the ``SpeakAnswer``
    or ``SpeakRefusal`` of ``speak``, the ``ContinueSpeakingRefusal`` or ``None`` of
    ``continue_speaking``. A refusal of the tool itself stays its own inside ``Relayed``. The
    front's own refusal is a ``RelayedCallRefusal`` outside it, and the app's handler never ran;
    an app tool's own error text that is exactly such a refusal reads as the front's.

    ``guarded`` is true when the front compared the call's ``told_present`` with the people at its
    place, and false when it could not: the window states no ``present``, the tool acts at no
    place, or the front takes no meta for the tool, so the handler is handed no call. A mark that
    is neither absent nor true is ``UnusableAnswer(invalid_answer)``.

    ``parties`` is read from the result's ``_meta`` under ``ANSWER_PARTIES_META_KEY``: ``None``
    when the app told none, which a runner reads as unknown, and ``UnusableAnswer(invalid_answer)``
    when the value breaks the party rules. An app tells its parties on every answer that passed
    the guard, and tells empty sets when the answer shows no person, because a runner reads their
    absence as unknown. A call without a meta never reads the key.

    The client sends the meta wherever the runner passes it and checks no capability of the front:
    a front whose host resolves a bare ``Principal`` refuses ``not_an_agent_account`` every call it
    guards, and answers a tool it leaves alone as ``Relayed(answer, guarded=False)``.
    """

    answer: Reply
    guarded: bool
    parties: AnswerParties | None = None


def call_meta_in_request(call: JsonObject) -> RequestParamsMeta:
    """The request ``_meta`` that carries a relayed call's meta, as its wire document."""
    return {CALL_META_KEY: call}


def answer_to[Reply](
    result: CallToolResult, answer_of: Callable[[CallToolResult], Reply], *, relayed: bool
) -> Reply | Relayed[Reply] | RelayedCallRefusal:
    """What the call answered: the answer ``answer_of`` reads, or, for a call sent with a meta, the
    front's refusal or the answer with whether the front compared the call and the parties told.

    The front's refusal is read before the tool's own, from an error body only; a body that is
    neither is the tool's own.
    """
    if not relayed:
        return answer_of(result)
    if result.is_error:
        try:
            return RelayedCallRefused.model_validate_json(text_of(result)).refused
        except ValidationError:
            pass
    return Relayed(answer_of(result), guarded=_guarded(result), parties=_parties(result))


def _guarded(result: CallToolResult) -> bool:
    meta = result.meta or {}
    if GUARDED_META_KEY not in meta:
        return False
    if meta[GUARDED_META_KEY] is not True:
        raise UnusableAnswer(INVALID_ANSWER_CODE)
    return True


def _parties(result: CallToolResult) -> AnswerParties | None:
    meta = result.meta or {}
    if ANSWER_PARTIES_META_KEY not in meta:
        return None
    try:
        return AnswerParties.model_validate_json(json.dumps(meta[ANSWER_PARTIES_META_KEY]))
    except ValidationError:
        raise UnusableAnswer(INVALID_ANSWER_CODE) from None
