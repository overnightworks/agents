"""The words an app uses for a turn: its conversation, files, tool images and failure codes.

This module is the one owner of the turn's vocabulary, shared by the backend, the tool contract
and the MCP person front, with the field helpers the wire records share (``StrictModel``,
``MarkerTrue``, ``is_none``, ``is_false``). It imports neither ``tools`` nor ``mcp_wire``.
"""

from __future__ import annotations

import base64
import hashlib
import json
import math
import re
from collections.abc import Iterator
from datetime import UTC
from enum import StrEnum
from typing import Annotated, Final, Literal, Protocol

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    JsonValue,
    PlainSerializer,
    StrictBool,
    TypeAdapter,
    ValidationError,
    model_validator,
)


def base64_length(size: int) -> int:
    """The characters of the padded base64 of ``size`` bytes."""
    return 4 * -(-size // 3)


MAX_EVENT_BYTES: Final = 1_048_576
"""The bound of one event's payload. One tool result, its text's UTF-8 bytes and its image's bytes
together, may not pass it: the model reads a fixed ``is_error`` sentence instead, the call stays
run and the turn continues. One round's text may not pass it either, judged per piece: the
crossing piece is not shown and the round is ``failed: provider_error``. One request of a turn is
bound to 4 times it (``gateway_request.MAX_REQUEST_BYTES``) and one event line of the stream to 6
times it plus 64 KiB (``streamed_round``)."""
MAX_RUN_FILES_BYTES: Final = 33_554_432
MAX_TOOL_INPUT_DEPTH: Final = 128
MAX_AGENT_LENGTH: Final = 64
MODEL_PART_PATTERN: Final = re.compile(r"[a-z0-9.-]+")
_AGENT_PATTERN: Final = re.compile(rf"[a-z][a-z0-9-]{{0,{MAX_AGENT_LENGTH - 1}}}")


class ModelKind(StrEnum):
    """What a gateway model makes: the name's prefix, and so the kind of agent that may run it."""

    TEXT = "text"
    IMAGE = "image"


_GATEWAY_MODEL_NAME: Final = re.compile(
    rf"(?:{'|'.join(map(re.escape, ModelKind))})/{MODEL_PART_PATTERN.pattern}"
)


class FailureCode(StrEnum):
    """Why a turn ended as failed."""

    PROVIDER_UNAVAILABLE = "provider_unavailable"
    PROVIDER_ERROR = "provider_error"
    LIMIT_EXCEEDED = "limit_exceeded"


class RejectionCode(StrEnum):
    """Why a turn is refused."""

    NOT_ENABLED = "not_enabled"
    BUSY = "busy"
    BUDGET_SPENT = "budget_spent"
    FORBIDDEN = "forbidden"


class StopOutcome(StrEnum):
    """What a stopped turn means to a person; an app words only this, never the code."""

    NOT_ENABLED = "not_enabled"
    BUSY = "busy"
    BUDGET_SPENT = "budget_spent"
    UNAVAILABLE = "unavailable"


_REJECTION_OUTCOMES: Final = {
    RejectionCode.NOT_ENABLED: StopOutcome.NOT_ENABLED,
    RejectionCode.FORBIDDEN: StopOutcome.NOT_ENABLED,
    RejectionCode.BUSY: StopOutcome.BUSY,
    RejectionCode.BUDGET_SPENT: StopOutcome.BUDGET_SPENT,
}


def outcome_of_stop(code: RejectionCode | FailureCode) -> StopOutcome:
    """The one decider of what a stopped turn means to a person: every failure is unavailable.

    ``NOT_ENABLED`` (refused ``not_enabled`` or ``forbidden``) is permanent until the person's
    access changes, and ``BUDGET_SPENT`` until the budget changes: a person over budget learns
    that the budget is spent, never an outage. ``BUSY`` can pass: a retry helps after
    ``TurnStopped.retry_after_s``, which may be ``None``.
    ``UNAVAILABLE`` is every ``FailureCode``: maybe later, by the person.
    ``agents-vocabulary.json`` is generated from ``StopOutcome``.
    """
    if isinstance(code, RejectionCode):
        return _REJECTION_OUTCOMES[code]
    return StopOutcome.UNAVAILABLE


def refuse_non_json_constant(constant: str) -> object:
    """The one decider of NaN and Infinity in text being parsed: JSON has no word for them.

    Passed as ``parse_constant`` by the MCP request body reader,
    ``mcp_wire.read_strict_json``.
    """
    raise ValueError(f"{constant} is not a JSON value")


def _refuse_non_json_object(value: dict[str, JsonValue]) -> dict[str, JsonValue]:
    # pydantic has already refused a value that is no JSON value, a non-string key and a
    # self-containing value; what remains is the depth limit, which means depth never stops a
    # built input from encoding (pydantic's serializer refuses a value nested about 255 levels
    # deep), a number that is not finite and a string with a lone surrogate. The path holds each
    # open container's remaining children, so the walk's own bookkeeping never mixes with the
    # caller's values.
    path = [_children(value)]
    while path:
        for child in path[-1]:
            if isinstance(child, dict | list):
                if len(path) == MAX_TOOL_INPUT_DEPTH:
                    raise ValueError(
                        f"tool input nests deeper than {MAX_TOOL_INPUT_DEPTH} objects and arrays"
                    )
                path.append(_children(child))
                break
            _refuse_non_json_scalar(child)
        else:
            path.pop()
    return value


def _children(container: dict[str, JsonValue] | list[JsonValue]) -> Iterator[JsonValue]:
    if isinstance(container, dict):
        for key in container:
            _refuse_lone_surrogates(key)
        return iter(container.values())
    return iter(container)


def _refuse_non_json_scalar(value: str | int | float | bool | None) -> None:
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(f"{value} is not a JSON number")
    elif isinstance(value, str):
        _refuse_lone_surrogates(value)


def _refuse_lone_surrogates(text: str) -> None:
    try:
        text.encode("utf-8")
    except UnicodeEncodeError as error:
        raise ValueError("a string with a lone surrogate is not valid Unicode") from error


JsonObject = Annotated[dict[str, JsonValue], AfterValidator(_refuse_non_json_object)]
"""The one decider of a JSON object on the wire: one that survives a round trip unchanged."""

_JSON_OBJECT: Final = TypeAdapter(JsonObject)


def _refuse_non_object_text(text: str) -> str:
    try:
        _JSON_OBJECT.validate_json(text)
    except ValidationError as error:
        raise ValueError("tool arguments are not a JSON object") from error
    return text


ToolArgumentsText = Annotated[str, AfterValidator(_refuse_non_object_text)]
"""A call's arguments as the model spelled them: the text of a ``JsonObject``, kept as sent."""


def loaded_json(text: str | bytes) -> JsonValue:
    """``json.loads`` of a wire document, typed so a reader narrows it with ``isinstance``."""
    document: JsonValue = json.loads(text)
    return document


def _refuse_non_unicode_text(text: str) -> str:
    _refuse_lone_surrogates(text)
    return text


UnicodeText = Annotated[str, AfterValidator(_refuse_non_unicode_text)]
"""The one type of wire text: valid Unicode, so the body or frame it lands in encodes as JSON."""

NonEmptyUnicodeText = Annotated[UnicodeText, Field(min_length=1)]
"""The one owner of non-empty wire text.

It covers a call id, a tool's name, an assistant text and a principal's identifying
claims.
"""


def _refuse_non_agent(text: str) -> str:
    if _AGENT_PATTERN.fullmatch(text) is None:
        raise ValueError(
            f"must be 1 to {MAX_AGENT_LENGTH} characters from a-z, 0-9 and -, "
            "starting with a letter"
        )
    return text


AgentName = Annotated[str, AfterValidator(_refuse_non_agent)]
"""The one decider of an agent's name: the agent a run is started for."""

AgentRole = Literal["admin", "user"]
"""The two roles an app gives a person; the host's own role names map onto these."""


def _refuse_non_agent_roles(roles: list[AgentRole]) -> list[AgentRole]:
    if roles not in (["admin"], ["admin", "user"]):
        raise ValueError("must be exactly [admin] or [admin, user]")
    return roles


def _require_list(roles: JsonValue) -> JsonValue:
    if not isinstance(roles, list):
        raise ValueError("must be a list")
    return roles


AgentRoles = Annotated[
    list[AgentRole], BeforeValidator(_require_list), AfterValidator(_refuse_non_agent_roles)
]
"""The one decider of which roles an agent is offered to: admin alone, or admin and user."""


class StrictModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)


def is_none(value: object) -> bool:
    return value is None


def is_false(value: bool) -> bool:
    return not value


def _refuse_false(value: bool) -> bool:
    if not value:
        raise ValueError("must be true")
    return value


MarkerTrue = Annotated[StrictBool, AfterValidator(_refuse_false)]
"""A marker field of an answer: exactly the JSON ``true``, so two answers stay distinct as JSON."""


def _read_canonical_base64(value: object) -> object:
    # Pydantic's lenient Base64Bytes accepts whitespace, the URL-safe alphabet
    # and missing padding; the wire accepts one spelling of each content.
    if not isinstance(value, str):
        return value
    try:
        content = base64.b64decode(value.encode("ascii"), validate=True)
    except ValueError:
        content = None
    if content is None or base64.b64encode(content).decode("ascii") != value:
        raise ValueError("must be canonical standard base64 with padding")
    return content


def written_base64(content: bytes) -> str:
    """The one spelling of ``content`` a JSON form and a wire part write."""
    return base64.b64encode(content).decode("ascii")


Base64Content = Annotated[
    bytes,
    BeforeValidator(_read_canonical_base64),
    PlainSerializer(written_base64, return_type=str, when_used="json"),
]


class RunFile(StrictModel):
    """One file a run returns: its name and its bytes, with no media type."""

    name: str
    content: Base64Content


TOOL_IMAGE_MEDIA_TYPE: Final = "image/jpeg"
_JPEG_START: Final = b"\xff\xd8\xff"


def _refuse_non_jpeg(content: bytes) -> bytes:
    # the start-of-image marker is what the media type promises the model
    if not content.startswith(_JPEG_START):
        raise ValueError("must be a JPEG: empty, or without its start-of-image marker")
    return content


class ToolImage(StrictModel):
    """One JPEG still picture a tool hands the agent's own model, as its bytes.

    The bytes are written as canonical standard base64 in JSON and refused when empty or when they
    do not start with the JPEG start-of-image marker. JPEG is the one media type a tool sends.
    """

    content: Annotated[Base64Content, AfterValidator(_refuse_non_jpeg)]


def is_within_event_bound(text: str, image: ToolImage | None) -> bool:
    """Whether a tool result's UTF-8 text and its image's bytes together fit ``MAX_EVENT_BYTES``."""
    image_bytes = 0 if image is None else len(image.content)
    return len(text.encode("utf-8")) + image_bytes <= MAX_EVENT_BYTES


class ToolRefusal(StrEnum):
    """Why a tool call ended ``refused``: the one owner of the ``reason`` values of its line."""

    TOOL_ERROR = "tool_error"
    RESULT_TOO_LARGE = "result_too_large"


TOOL_FAILED_TEXT: Final = "The tool failed."
TOOL_RESULT_TOO_LARGE_TEXT: Final = "The tool result was too large to return."


class RefusableStep(Protocol):
    """The step of a tool call's line, which ends ``refused`` for a ``ToolRefusal`` value."""

    def refuse(self, reason: str) -> None: ...


def refuse_oversized_result(
    step: RefusableStep, content: str, image: ToolImage | None
) -> str | None:
    """The one decider of a tool result too large for an event: it refuses the step and answers
    the text the model reads instead, or answers ``None`` for a result within the bound."""
    if is_within_event_bound(content, image):
        return None
    step.refuse(ToolRefusal.RESULT_TOO_LARGE)
    return TOOL_RESULT_TOO_LARGE_TEXT


class TurnRole(StrEnum):
    USER = "user"
    ASSISTANT = "assistant"


class TurnMessage(StrictModel):
    """One message of the conversation.

    ``ends_cached_prefix`` marks the last message of the prefix the caller's later turns send
    byte-identical, so the provider's cache holds the tools, the system prompt and the messages up
    to it for five minutes. A ``Turn`` marks at most one message, and its text is not blank. A
    history that ends with a replayed ``ToolRound`` can mark only the message before that round.
    """

    role: Annotated[TurnRole, Field(strict=False)]
    text: UnicodeText
    ends_cached_prefix: bool = False


def refuse_unrenderable_loads(
    *, content: str, is_error: bool, image: ToolImage | None, loads: tuple[str, ...]
) -> None:
    """The one decider of an answer that loads tools: references alone, once each.

    An answer that loads carries no text, no image and no error, because the references are
    all its message holds. Raises ``ValueError``.
    """
    if not loads:
        return
    if len(set(loads)) != len(loads):
        raise ValueError("loads names a tool twice")
    if content.strip() or is_error or image is not None:
        raise ValueError("an answer that loads tools is references alone: no text, error or image")


def refuse_undeferred_loads(loads: tuple[str, ...], loadable: frozenset[str]) -> None:
    """The one decider of an answer that loads a tool not deferred. Raises ``ValueError``."""
    if not loadable.issuperset(loads):
        raise ValueError("a tool answer loads a tool that is not deferred")


class RoundCall(StrictModel):
    """One call of a tool round with the answer the model was shown.

    ``call_id`` is only non-empty, because the gateway mints the ids of a turn. ``arguments`` is
    the JSON text of the object as the model spelled it. ``result``, ``is_error``, ``image`` and
    ``loads`` are the answer the model was shown, a call that one call per reply did not run
    included, as an error with the not-run text. ``loads`` names the deferred tools the answer
    loads; it comes with no text, error or image.
    """

    call_id: NonEmptyUnicodeText
    tool: NonEmptyUnicodeText
    arguments: ToolArgumentsText
    result: UnicodeText
    is_error: bool = False
    image: ToolImage | None = None
    loads: tuple[NonEmptyUnicodeText, ...] = ()

    @model_validator(mode="after")
    def _hold_loads_to_references_alone(self) -> RoundCall:
        refuse_unrenderable_loads(
            content=self.result, is_error=self.is_error, image=self.image, loads=self.loads
        )
        return self


class ToolRound(StrictModel):
    """One model reply that asked for tools: its text and every call, in reply order.

    A call a backend did not run, because it served one call per reply, holds the answer the
    model was shown: an error that says so.

    A host that replays the tool rounds of a finished turn, images included, puts them in
    ``Turn.messages`` before the turn's answer, written as the turn sent them: the stream's
    ``ToolCallEvent`` and ``ToolResultEvent`` give each served call's id, tool, parsed ``input``
    and answer, but not the ``arguments`` text as the model spelled it, and no event for a call
    one call per reply did not run. A round written with re-serialised ``arguments``, or without
    the not-run calls, still replays, but the provider's cache keeps the prefix only up to it,
    and leaving a round out breaks the prefix at the first one left out. A turn that a tool
    answer ended has no answer message: its last round is its last message, and
    its ``FinalEvent.text`` is empty. Replayed rounds do not count against
    ``max_tool_calls``; only the calls of the turn's own rounds do.
    """

    text: NonEmptyUnicodeText | None = None
    calls: tuple[RoundCall, ...] = Field(min_length=1)


class Turn(StrictModel):
    """The conversation a run answers: the system prompt and the messages so far.

    A ``ToolRound`` is a finished turn's tool round, replayed in its place; the cached prefix holds
    up to the first round whose ``arguments`` or not-run calls differ from what the turn sent.
    It names no provider, model, route, user or MCP endpoint: the backend decides those from the
    caller's identity and the app's configuration.

    At most one message ends the cached prefix, and not a blank one, or ``Turn`` is refused.
    A call id appears once across the rounds, or ``Turn`` is refused; a replayed id that the model
    reuses ends the round ``failed: provider_error``, detail ``malformed_reply``, with no handler
    run. A tool that a round loaded stays in ``TurnRequest.deferred_tools`` when the round is
    replayed.
    """

    system: UnicodeText
    messages: list[TurnMessage | ToolRound] = Field(min_length=1)

    @property
    def rounds(self) -> tuple[ToolRound, ...]:
        return tuple(message for message in self.messages if isinstance(message, ToolRound))

    @property
    def conversation(self) -> tuple[TurnMessage, ...]:
        return tuple(message for message in self.messages if isinstance(message, TurnMessage))

    @model_validator(mode="after")
    def _refuse_a_call_id_used_twice(self) -> Turn:
        call_ids = [call.call_id for each in self.rounds for call in each.calls]
        if len(set(call_ids)) != len(call_ids):
            raise ValueError("a call id appears twice across the tool rounds")
        return self

    @model_validator(mode="after")
    def _refuse_a_cached_prefix_mark_that_cannot_hold(self) -> Turn:
        marked = [message for message in self.conversation if message.ends_cached_prefix]
        if len(marked) > 1:
            raise ValueError("more than one message ends the cached prefix")
        if marked and not marked[0].text.strip():
            raise ValueError("a message that ends the cached prefix has blank text")
        return self


TokenCount = Annotated[int, Field(ge=0)]
RequestCount = Annotated[int, Field(ge=1)]


class TurnUsage(StrictModel):
    """The tokens a turn used, in the provider-neutral words of the turn.

    ``input_tokens`` is everything the model read, cached tokens included; ``cached_input_tokens``
    is the part read from the provider's cache and ``cache_write_tokens`` the part written to it.
    ``cache_write_1h_tokens`` is the part of the writes that has the one-hour lifetime, never more
    than the total; ``cache_write_5m_tokens`` is the rest, which has the provider's default
    lifetime of five minutes. ``requests`` is how many model requests made up these counts: one
    per round: a turn with no tool round counts 1, one with two tool rounds counts 3, and one whose
    last tool round a tool answer ended counts one per tool round. The counts are summed over every
    round of the turn and the library passes the gateway's through unchecked: it does not verify
    that ``cached_input_tokens`` is no larger than ``input_tokens``. A turn's usage is ``None``,
    never a partial sum, when any round sent none or one with an unreadable count, and for a
    picture turn.
    """

    input_tokens: TokenCount
    cached_input_tokens: TokenCount
    cache_write_tokens: TokenCount
    output_tokens: TokenCount
    requests: RequestCount
    cache_write_1h_tokens: TokenCount = 0

    @model_validator(mode="after")
    def _refuse_one_hour_writes_above_the_total(self) -> TurnUsage:
        if self.cache_write_1h_tokens > self.cache_write_tokens:
            raise ValueError("cache_write_1h_tokens is above cache_write_tokens")
        return self

    @property
    def cache_write_5m_tokens(self) -> int:
        return self.cache_write_tokens - self.cache_write_1h_tokens

    def __add__(self, other: TurnUsage) -> TurnUsage:
        return TurnUsage(
            input_tokens=self.input_tokens + other.input_tokens,
            cached_input_tokens=self.cached_input_tokens + other.cached_input_tokens,
            cache_write_tokens=self.cache_write_tokens + other.cache_write_tokens,
            cache_write_1h_tokens=self.cache_write_1h_tokens + other.cache_write_1h_tokens,
            output_tokens=self.output_tokens + other.output_tokens,
            requests=self.requests + other.requests,
        )


class RoundUsage(StrictModel):
    """One model round of a text turn: when its request started and what it used.

    ``started_at`` is read from the backend's clock just before the request is opened and is
    held in UTC; a naive time from the backend's clock fails the turn with a validation error.
    ``usage`` is ``None`` when the round sent none or sent one that cannot be read. A host reads
    the last round's ``input_tokens`` and start from ``FinalEvent.rounds[-1]``; a picture turn has
    no rounds, and a turn that ends with ``TurnStopped`` reports none, though its rounds were paid.
    """

    started_at: Annotated[AwareDatetime, AfterValidator(lambda moment: moment.astimezone(UTC))]
    usage: TurnUsage | None


TokenPrice = Annotated[float, Field(ge=0, allow_inf_nan=False)]
PositivePrice = Annotated[float, Field(gt=0, allow_inf_nan=False)]


class PriceStep(StrictModel):
    """The prices per token that hold once the prompt has more than ``above_prompt_tokens`` tokens.

    The prices are per token for input, output, cache reads and the five-minute and one-hour cache
    writes. A price the gateway names no step for is ``None``: the base price holds.
    """

    above_prompt_tokens: Annotated[int, Field(gt=0)]
    input_per_token: TokenPrice | None
    output_per_token: TokenPrice | None
    cache_read_per_token: TokenPrice | None
    cache_write_5m_per_token: TokenPrice | None
    cache_write_1h_per_token: TokenPrice | None


class ModelPrices(StrictModel):
    """A model's context window and its prices per token, as the gateway reports them.

    ``context_window_tokens`` is the most prompt tokens a request may hold. ``input_per_token``,
    ``output_per_token``, ``cache_read_per_token`` and ``cache_write_5m_per_token`` are the base
    prices per token. The cache write is priced by lifetime: five minutes, and one hour, which is
    ``None`` where the model has no such price. ``steps`` lists the prices that hold above a
    prompt-token threshold, ordered by threshold and empty when the model has none. The record
    reports; a host's pure decision combines it with ``TurnUsage`` and no decision lives in the
    client.
    """

    context_window_tokens: Annotated[int, Field(gt=0)]
    input_per_token: PositivePrice
    output_per_token: PositivePrice
    cache_read_per_token: PositivePrice
    cache_write_5m_per_token: PositivePrice
    cache_write_1h_per_token: TokenPrice | None
    steps: tuple[PriceStep, ...] = ()

    @model_validator(mode="after")
    def _refuse_steps_out_of_order(self) -> ModelPrices:
        thresholds = [step.above_prompt_tokens for step in self.steps]
        if thresholds != sorted(set(thresholds)):
            raise ValueError("steps must rise by threshold, each threshold once")
        return self


class Principal(StrictModel):
    """The verified caller exactly as the app bound it: no bound, no normalization."""

    iss: NonEmptyUnicodeText
    sub: NonEmptyUnicodeText


def person_fingerprint(principal: Principal) -> str:
    """One recipe for every caller: a change splits every person's budget.

    ``"fp-"`` followed by the SHA-256 hex digest of the UTF-8 JSON ``[iss, sub]`` (not escaped to
    ASCII, compact separators), 67 characters.
    """
    identity = json.dumps([principal.iss, principal.sub], ensure_ascii=False, separators=(",", ":"))
    return "fp-" + hashlib.sha256(identity.encode("utf-8")).hexdigest()


def _refuse_non_gateway_model(text: str) -> str:
    if _GATEWAY_MODEL_NAME.fullmatch(text) is None:
        raise ValueError("must be text/<model> or image/<model>, such as text/opus")
    return text


GatewayModelName = Annotated[str, AfterValidator(_refuse_non_gateway_model)]
"""The one decider of a gateway model: its kind (``text`` or ``image``), a slash, the model part."""


def model_kind_of(name: GatewayModelName) -> ModelKind:
    """The one reading of a model name's kind; the name is already a ``GatewayModelName``."""
    return ModelKind(name.partition("/")[0])
