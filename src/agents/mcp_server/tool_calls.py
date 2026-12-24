"""Listing and running a person tool: the offer, the guard, the handler and the written result.

Every failure of a call answers one fixed text and never raises into the SDK. The validation
error of arguments that do not fit a tool's record is redacted to its declared paths and error
types. A handler that raises, or returns an outcome that cannot be written, answers a failed tool
result with one fixed text; its ``tool_call.ended`` line names the tool and the exception's class,
and nothing of its message reaches the wire or the log. An answer that carries the signature of the
request's own bearer is replaced by an empty 500.

An outcome answers one ``text`` content block with its ``content`` and, with an ``image``, an
``image`` content block after it, ``mimeType`` ``image/jpeg`` and the image as base64 ``data``; a
text that is blank beside an image is left out and the ``image`` block answers alone. A result
whose text's UTF-8 bytes and image's bytes together pass ``MAX_EVENT_BYTES`` answers the one
``isError`` text block ``the tool result was too large``, as the gateway backend does.

``tools/list`` offers every tool, or with ``offered_tools`` only the tools of the moment, in
declaration order, because rights are the route's. A ``READ_ONLY`` tool has
``annotations.readOnlyHint`` true, others none. A tool that declares facts lists them in its
``_meta`` under ``agents.mcp_wire.TOOL_FACTS_META_KEY``, the library's key prefix
``io.github.overnightworks.agents/`` followed by ``facts``; a tool without facts has no such key,
and a client that does not know it ignores it.
"""

from __future__ import annotations

import logging
from collections.abc import Collection, Mapping, Sequence, Set
from dataclasses import dataclass, replace
from enum import Enum
from typing import (
    Annotated,
    Any,
    Final,
    TypeAliasType,
    TypeIs,
    TypeVar,
    Union,
    cast,
    get_args,
    get_origin,
)

import anyio.lowlevel
from logline import StepTimer
from mcp.server.context import ServerRequestContext
from mcp_types import (
    INTERNAL_ERROR,
    INVALID_PARAMS,
    CallToolRequestParams,
    CallToolResult,
    ErrorData,
    ListToolsResult,
    PaginatedRequestParams,
    Tool,
    ToolAnnotations,
)
from pydantic import BaseModel, Discriminator, Tag, TypeAdapter, ValidationError
from pydantic.fields import FieldInfo

from agents.mcp_server.call_guard import (
    Guarded,
    declares_keeping_tool,
    guard_call,
    refuse_unguardable_tools,
)
from agents.mcp_server.logger_name import LOGGER_NAME
from agents.mcp_server.person_request import (
    OfferedTools,
    PersonTool,
    RelayedOrigin,
    current_caller,
    current_request,
)
from agents.mcp_server.resources import MemberResources
from agents.mcp_server.route_call import (
    ARGUMENTS_REFUSED_TEXT,
    told_answer_parties,
    with_relayed_call,
)
from agents.mcp_wire import (
    ANSWER_PARTIES_META_KEY,
    GUARDED_META_KEY,
    TOOL_FACTS_META_KEY,
)
from agents.member import MEMBER_TOOL_ARGUMENTS, AnswerParties, member_arguments
from agents.tools import ToolDeclaration, ToolEffect, ToolOutcome
from agents.turn import (
    TOOL_FAILED_TEXT,
    TOOL_IMAGE_MEDIA_TYPE,
    JsonObject,
    StrictModel,
    ToolImage,
    ToolRefusal,
    UnicodeText,
    refuse_oversized_result,
    refuse_undeferred_loads,
    written_base64,
)

_LOG: Final = logging.getLogger(LOGGER_NAME)
_UNKNOWN_TOOL_TEXT: Final = "Unknown tool"
_NOT_OFFERED_TEXT: Final = "the tool is not offered now"
_OFFER_FAILED_TEXT: Final = "the tool offer failed"
_INVALID_ARGUMENTS_TEXT: Final = "Invalid tool arguments"
_KEY_PLACEHOLDER: Final = "[key]"
_TOOL_ARGUMENTS: Final[TypeAdapter[JsonObject]] = TypeAdapter(JsonObject)


class ServedTools:
    """The tools a front declares, each with its listing, and the answers to calls of them."""

    def __init__(
        self,
        tools: Sequence[PersonTool],
        *,
        offered_tools: OfferedTools | None,
        resources: MemberResources | None,
    ) -> None:
        self.by_name = {tool.declaration.name: tool for tool in tools}
        if len(self.by_name) != len(tools):
            raise ValueError("a tool name is declared more than once")
        if any(
            tool.arguments is not None and name in MEMBER_TOOL_ARGUMENTS
            for name, tool in self.by_name.items()
        ):
            raise ValueError("a member tool has its record already and takes no arguments")
        self._tool_listings = {
            name: _listed(tool.declaration) for name, tool in self.by_name.items()
        }
        self._listing = ListToolsResult(tools=list(self._tool_listings.values()))
        refuse_unguardable_tools(
            [tool.declaration for tool in tools], reads_windows=resources is not None
        )
        self.demands_agent_account = declares_keeping_tool([tool.declaration for tool in tools])
        self._offered_tools = offered_tools
        self._resources = resources

    def input_schema(self, name: str) -> Mapping[str, Any] | None:
        """The SDK's header check reads the declared schema, so it never asks the offer."""
        tool = self.by_name.get(name)
        return None if tool is None else tool.declaration.parameters

    async def list_tools(
        self, _context: ServerRequestContext[Any], _params: PaginatedRequestParams | None
    ) -> ListToolsResult | ErrorData:
        await anyio.lowlevel.checkpoint()
        if self._offered_tools is None:
            return self._listing
        offer = await _offer(self._offered_tools, self.by_name, "tools/list")
        if isinstance(offer, ErrorData):
            return offer
        return ListToolsResult(
            tools=[tool for name, tool in self._tool_listings.items() if name in offer],
            ttl_ms=0,
            cache_scope="private",
        )

    async def call_tool(
        self, _context: ServerRequestContext[Any], params: CallToolRequestParams
    ) -> CallToolResult | ErrorData:
        tool = self.by_name.get(params.name)
        if tool is None:
            return ErrorData(code=INVALID_PARAMS, message=_UNKNOWN_TOOL_TEXT)
        if self._offered_tools is not None:
            offer = await _offer(self._offered_tools, self.by_name, "tools/call")
            if isinstance(offer, ErrorData):
                return offer
            if params.name not in offer:
                return written(ToolOutcome(_NOT_OFFERED_TEXT, is_error=True))
        try:
            arguments = _TOOL_ARGUMENTS.validate_python(params.arguments or {})
        except ValidationError:
            return ErrorData(code=INVALID_PARAMS, message=_INVALID_ARGUMENTS_TEXT)
        return await self._called(tool, arguments, params.meta)

    async def _called(
        self, tool: PersonTool, arguments: JsonObject, meta: Mapping[str, object] | None
    ) -> CallToolResult | ErrorData:
        """The tool's result; every failure answers one fixed text and never raises into the SDK."""
        try:
            async with StepTimer("tool_call.ended", _LOG, tool_name=tool.declaration.name) as step:
                step.handled()
                request = current_request()
                member_record = MEMBER_TOOL_ARGUMENTS.get(tool.declaration.name)
                model = member_record or tool.arguments
                checked = None
                if model is not None:
                    try:
                        checked = member_arguments(model, arguments)
                    except ValidationError as error:
                        step.refuse(ToolRefusal.TOOL_ERROR)
                        return written(
                            ToolOutcome(_arguments_refused_text(model, error), is_error=True)
                        )
                verdict = await guard_call(
                    tool.declaration,
                    arguments,
                    None if member_record is None else checked,
                    meta,
                    caller=current_caller(),
                    resources=self._resources,
                )
                if not isinstance(verdict, Guarded):
                    step.refuse(ToolRefusal.TOOL_ERROR)
                    return verdict if isinstance(verdict, ErrorData) else written(verdict)
                if verdict.call is not None:
                    origin = RelayedOrigin.of(request.caller, verdict.call)
                    scope = with_relayed_call(request.scope, verdict.call, origin)
                    request = replace(request, scope=scope, call=verdict.call)
                outcome = await tool.handler(request, arguments)
                too_large_text = refuse_oversized_result(step, outcome.content, outcome.image)
                if too_large_text is not None:
                    outcome = ToolOutcome(too_large_text, is_error=True)
                else:
                    # the front defers no tool, so it has none to load, and ends no turn
                    refuse_undeferred_loads(outcome.loads, frozenset())
                    _refuse_ending_the_turn(outcome)
                    if outcome.is_error:
                        step.refuse(ToolRefusal.TOOL_ERROR)
                return written(
                    outcome, guarded=verdict.compared, parties=told_answer_parties(request.scope)
                )
        except Exception:  # the timer wrote the line; only the class name is ever logged
            return written(ToolOutcome(TOOL_FAILED_TEXT, is_error=True))


def _refuse_ending_the_turn(outcome: ToolOutcome) -> None:
    """The front holds no turn of the person's own agent, so an answer that ends one is a host
    defect, never a silently dropped flag. Raises ``ValueError``."""
    if outcome.ends_turn:
        raise ValueError("a tool answer ends a turn the front does not hold")


def _listed(declaration: ToolDeclaration) -> Tool:
    """The listed tool; ``readOnlyHint`` is carried only on a read-only one, and the facts only on a
    tool that declares them, else absent."""
    read_only = declaration.effect is ToolEffect.READ_ONLY
    return Tool(
        name=declaration.name,
        description=declaration.description,
        input_schema=declaration.parameters,
        annotations=ToolAnnotations(read_only_hint=True) if read_only else None,
        _meta=None
        if declaration.facts is None
        else {TOOL_FACTS_META_KEY: declaration.facts.model_dump(mode="json")},
    )


class _UnusableOfferError(Exception):
    """The app's offer is no collection of declared tool names; the message names none."""


def _is_model(held: object) -> TypeIs[type[BaseModel]]:
    return isinstance(held, type) and issubclass(held, BaseModel)


def _variants_in(annotation: object) -> tuple[tuple[object, type[BaseModel]], ...]:
    """Each model in the union an annotation forms, after what stands under its tag: the model
    itself, or the tagged union nested there that holds it."""
    annotation = _unaliased(annotation)
    if _is_model(annotation):
        return ((annotation, annotation),)
    origin = get_origin(annotation)
    if origin is Annotated:
        held, *metadata = get_args(annotation)
        variants = _variants_in(held)
        if _discriminator_in(metadata, None) is None:
            return variants
        return tuple((annotation, model) for _, model in variants)
    if origin is not Union:
        return ()
    return tuple(pair for part in get_args(annotation) for pair in _variants_in(part))


@dataclass(frozen=True)
class _TaggedUnion:
    """A discriminated union by the tag each variant declares: pydantic puts that tag into the
    location of a failure inside the variant."""

    variants: Mapping[object, object]


def _filled(alias: TypeAliasType, arguments: tuple[object, ...]) -> object:
    """What a generic alias stands for with ``arguments`` for its type parameters."""
    given: dict[object, object] = dict(zip(alias.__type_params__, arguments, strict=False))
    value: Any = alias.__value__
    if isinstance(value, TypeVar):
        return given.get(value, value)
    unfilled = getattr(value, "__parameters__", ())
    return value[tuple(given.get(each, each) for each in unfilled)] if unfilled else value


def _unaliased(annotation: object) -> object:
    """``annotation`` with the type aliases that name it opened."""
    if isinstance(annotation, TypeAliasType):
        return _unaliased(annotation.__value__)
    origin = get_origin(annotation)
    if isinstance(origin, TypeAliasType):
        return _unaliased(_filled(origin, get_args(annotation)))
    return annotation


def _discriminator_in(metadata: Sequence[object], default: object) -> object:
    """The discriminator the last entry of ``metadata`` to name one names, else ``default``."""
    for each in metadata:
        if isinstance(each, FieldInfo | Discriminator):
            default = each.discriminator or default
    return default


def _standing(annotation: object, discriminator: object = None) -> tuple[object, ...]:
    """What may stand where ``annotation`` does: its aliases, ``Annotated`` wrappers and unions
    opened, a union with a discriminator field as one ``_TaggedUnion``."""
    annotation = _unaliased(annotation)
    origin = get_origin(annotation)
    if origin is Annotated:
        held, *metadata = get_args(annotation)
        return _standing(held, _discriminator_in(metadata, discriminator))
    if origin is not Union:
        return (annotation,)
    return _union_standing(annotation, discriminator)


def _union_standing(annotation: object, discriminator: object) -> tuple[object, ...]:
    """What may stand where a union does: one ``_TaggedUnion`` under a discriminator, else what
    may stand where each member does."""
    if isinstance(discriminator, Discriminator):
        discriminator = discriminator.discriminator
    if callable(discriminator):
        tagged: dict[object, object] = {
            each.tag: part
            for part in get_args(annotation)
            for each in get_args(_unaliased(part))[1:]
            if isinstance(each, Tag)
        }
        return (_TaggedUnion(tagged),)
    if isinstance(discriminator, str):
        variants = {
            tag: under_tag
            for under_tag, model in _variants_in(annotation)
            # a root model declares no tag
            if (field := model.model_fields.get(discriminator)) is not None
            for literal in _standing(field.annotation)
            for tag in get_args(literal)
        }
        return (_TaggedUnion(variants),)
    return tuple(held for part in get_args(annotation) for held in _standing(part))


def _field_named(model: type[BaseModel], name: int | str) -> FieldInfo | None:
    """The field ``model`` declares under ``name``, its own or its alias."""
    return next(
        (
            field
            for own_name, field in model.model_fields.items()
            if name in (own_name, field.alias, field.validation_alias)
        ),
        None,
    )


def _enum_words(annotation: object) -> frozenset[object]:
    """The words of the enums an annotation of a mapping's keys holds; none for other keys."""
    return frozenset(
        member.value
        for held in _standing(annotation)
        if isinstance(held, type) and issubclass(held, Enum)
        for member in held
    )


def _stepped_into_field(
    model: type[BaseModel], step: int | str
) -> tuple[str, tuple[object, ...]] | None:
    """``_stepped_into`` below a model, whose steps are its fields."""
    field = _field_named(model, step)
    if field is None:
        return None
    discriminator = _discriminator_in(field.metadata, field.discriminator)
    return str(step), _standing(field.annotation, discriminator)


def _stepped_into(held: object, step: int | str) -> tuple[str, tuple[object, ...]] | None:
    """What a location's ``step`` reads as below ``held`` and what stands there; ``None`` where
    ``held`` declares no such step. Every key of a mapping is one, written only if it is a word
    of the enum the mapping keys by."""
    if isinstance(held, _TaggedUnion):
        variant = held.variants.get(step)
        return None if variant is None else (str(step), _standing(variant))
    if _is_model(held):
        return _stepped_into_field(held, step)
    container = get_origin(held) or held
    if not isinstance(container, type):
        return None
    arguments = get_args(held)
    if issubclass(container, Mapping):
        key, value = (*arguments, object, object)[:2]
        word = str(step) if step in _enum_words(key) else _KEY_PLACEHOLDER
        return word, _standing(value)
    if isinstance(step, int) and issubclass(container, Sequence | Set):
        fixed = issubclass(container, tuple) and Ellipsis not in arguments
        if fixed and step >= len(arguments):
            return None
        item = arguments[step if fixed else 0] if arguments else object
        return str(step), _standing(item)
    return None


def _declared_path(model: type[BaseModel], location: tuple[int | str, ...]) -> str:
    """A failing field's path in dots. A step the record does not declare, such as an unknown
    name or a mapping's key, is a caller's and reads `[key]`, never echoed, unless it is a word
    of the mapping's enum keys or a tag of the union standing there: a protocol word the model
    needs to tell which entry failed."""
    standing: tuple[object, ...] = (model,)
    parts: list[str] = []
    for step in location:
        entered = [into for held in standing if (into := _stepped_into(held, step)) is not None]
        word = next((word for word, _ in entered if word != _KEY_PLACEHOLDER), _KEY_PLACEHOLDER)
        # an undeclared step, such as the name pydantic gives a union's member, stays in place
        if entered:
            reached = [held for _, below in entered for held in below]
            # each annotation once, or a recursive record at least doubles them at every step;
            # by equality, because a _TaggedUnion does not hash
            standing = tuple(held for at, held in enumerate(reached) if held not in reached[:at])
        if word != _KEY_PLACEHOLDER or parts[-1:] != [_KEY_PLACEHOLDER]:
            parts.append(word)
    return ".".join(parts)


def _arguments_refused_text(model: type[BaseModel], error: ValidationError) -> str:
    """Each failing path and its error type, once and sorted, never an input value.

    pydantic reports `too_short` for a list whose every item failed, because it drops the failed
    items before it counts; a `too_short` above another failure is that artefact and is left out.
    """
    reported = [(failure["loc"], failure["type"]) for failure in error.errors()]
    locations = [loc for loc, _ in reported]
    failures = {
        # a failure of the record as a whole has no path
        " ".join(filter(None, (_declared_path(model, loc), f"({kind})")))
        for loc, kind in reported
        if not (kind == "too_short" and _has_failure_below(loc, locations))
    }
    return f"{ARGUMENTS_REFUSED_TEXT}: {', '.join(sorted(failures))}"


def _has_failure_below(loc: tuple[int | str, ...], locations: list[tuple[int | str, ...]]) -> bool:
    return any(other[: len(loc)] == loc and len(other) > len(loc) for other in locations)


async def _offer(
    offered_tools: OfferedTools, declared: Collection[str], method: str
) -> frozenset[str] | ErrorData:
    """The declared tool names the app offers the request's principal now, read afresh.

    Anything but a collection of declared names answers one fixed text; only the exception's
    type is logged, since the app's message may carry what it must not echo.
    """
    try:
        names = cast("object", await offered_tools(current_caller()))
        if isinstance(names, str | bytes) or not isinstance(names, Collection):
            raise _UnusableOfferError("the offer is not a collection of names")
        offer = frozenset(cast("Collection[str]", names))
        if not offer.issubset(declared):
            raise _UnusableOfferError("the offer names an undeclared tool")
    except Exception as failure:
        _LOG.error(
            "tool_offer.failed", extra={"method": method, "error_type": type(failure).__name__}
        )
        return ErrorData(code=INTERNAL_ERROR, message=_OFFER_FAILED_TEXT)
    return offer


class _WritableOutcome(StrictModel):
    """Stricter than the SDK's result model: valid Unicode text and a real boolean."""

    content: UnicodeText
    is_error: bool
    image: ToolImage | None


def written(
    outcome: ToolOutcome, *, guarded: bool = False, parties: AnswerParties | None = None
) -> CallToolResult:
    """The result the SDK sends for ``outcome``. The ``_meta`` carries what only a relayed call
    gets: whether the front ``guarded`` it and the ``parties`` the app told of its answer."""
    writable = _WritableOutcome.model_validate(
        {"content": outcome.content, "is_error": outcome.is_error, "image": outcome.image}
    )
    blocks: list[JsonObject] = []
    if writable.image is None or writable.content.strip():
        blocks.append({"type": "text", "text": writable.content})
    if writable.image is not None:
        data = written_base64(writable.image.content)
        blocks.append({"type": "image", "data": data, "mimeType": TOOL_IMAGE_MEDIA_TYPE})
    result: dict[str, object] = {"content": blocks, "isError": writable.is_error}
    meta: dict[str, object] = {GUARDED_META_KEY: True} if guarded else {}
    if parties is not None:
        meta[ANSWER_PARTIES_META_KEY] = parties.model_dump(mode="json")
    if meta:
        result["_meta"] = meta
    return CallToolResult.model_validate(result)
