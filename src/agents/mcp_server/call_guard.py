"""What the person front decides about a relayed call before the app's handler runs.

A runner sends a ``CallMeta`` in the call's ``_meta`` under ``CALL_META_KEY``. Only an agent
account's meta counts, and only one that names the caller's own issuer: an app keeps bare subs, and
another issuer's sub would name a stranger. The guard refuses a keeping call that lacks either set
of people, and a call at a place whose window the caller no longer reads or shows a party the
runner did not tell; a call it compared and let through is marked ``guarded``. A tool the guard
does not concern, one without ``ToolFacts`` or that carries no meta, is never refused or marked. The
place comes from the call's own arguments and the origin from the verified caller: the meta names
neither. Every decision lives here; the front only plumbs it.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from typing import Final, Protocol, cast

from mcp_types import INVALID_PARAMS, ErrorData
from pydantic import ValidationError

from agents.mcp_server.person_request import Caller
from agents.mcp_server.resources import MemberResources, failure_answer
from agents.mcp_wire import CALL_META_KEY
from agents.member import (
    CONTINUE_SPEAKING_TOOL,
    MEMBER_TOOL_ARGUMENTS,
    SPEAK_TOOL,
    CallMeta,
    PlaceRef,
    PlaceWindow,
    RelayedCallRefusal,
    RelayedCallRefused,
    member_arguments,
    place_window_uri,
)
from agents.tools import ToolDeclaration, ToolFacts, ToolKind, ToolOutcome
from agents.turn import JsonObject, StrictModel

CALL_META_REFUSED_TEXT: Final = "the call's meta does not fit"
_PLACE_REFUSED_TEXT: Final = "the call's place does not fit the tool"
_GUARDED_MEMBER_TOOLS: Final = frozenset({SPEAK_TOOL, CONTINUE_SPEAKING_TOOL})


class _AtPlace(Protocol):
    """The validated arguments of a guarded member tool: each names its place in ``place``."""

    place: PlaceRef


class _NotAWindowError(Exception):
    """The app answered a window read with a record that is no window."""


@dataclass(frozen=True)
class Guarded:
    """A call the guard lets through: its meta, if it carried one the guard concerns, and whether
    the guard compared the people at the place."""

    call: CallMeta | None = None
    compared: bool = False


type Verdict = Guarded | ToolOutcome | ErrorData


def declares_keeping_tool(declarations: Collection[ToolDeclaration]) -> bool:
    """Whether a tool says its calls keep content: such a front needs callers that say whether they
    are an agent account."""
    return any(_keeps(declaration) for declaration in declarations)


def refuse_unguardable_tools(
    declarations: Collection[ToolDeclaration], *, reads_windows: bool
) -> None:
    """Raises ``ValueError`` for an app's tool at a place that no window read could guard: the front
    has no ``MemberResources``, or the facts name no kind to build the place with. A member tool
    names its place in its own arguments; a tool that enters a place is not guarded."""
    for declaration in declarations:
        facts = _placed_facts(declaration)
        if facts is None:
            continue
        if not reads_windows or facts.place_kind is None:
            raise ValueError(
                f"the tool {declaration.name} acts at a place, so the front needs "
                "resources to read its window and the facts' place_kind to name it"
            )


async def guard_call(
    declaration: ToolDeclaration,
    arguments: JsonObject,
    member: StrictModel | None,
    meta: Mapping[str, object] | None,
    *,
    caller: Caller,
    resources: MemberResources | None,
) -> Verdict:
    """The call let through, or the refusal that answers it. ``member`` is the validated arguments
    of a member tool, ``None`` for an app's."""
    if not _takes_call_meta(declaration) or meta is None or CALL_META_KEY not in meta:
        return Guarded()
    if not caller.agent_account:
        return _refused(RelayedCallRefusal.NOT_AN_AGENT_ACCOUNT)
    try:
        call = member_arguments(CallMeta, _as_object(meta[CALL_META_KEY]))
    except ValidationError as error:
        return _meta_refusal(error)
    if call.issuer not in (None, caller.principal.iss):
        return _refused(RelayedCallRefusal.ANOTHER_ISSUER)
    if _keeps(declaration) and (call.listeners is None or call.concerned is None):
        return _refused(RelayedCallRefusal.PEOPLE_MISSING)
    place = _place_of(declaration, arguments, member)
    if isinstance(place, ErrorData):
        return place
    if place is None or resources is None:
        return Guarded(call)
    return await _compared(call, place, caller, resources)


async def _compared(
    call: CallMeta, place: PlaceRef, caller: Caller, resources: MemberResources
) -> Verdict:
    try:
        window = await resources.read(caller, place_window_uri(place))
        if window is not None and not isinstance(window, PlaceWindow):
            raise _NotAWindowError("the window read answered another record")
    except Exception as failure:
        return failure_answer("tools/call", failure)
    if window is None:
        return _refused(RelayedCallRefusal.NOT_HELD)
    if window.present is None:
        return Guarded(call)
    if not set(window.present).issubset(call.told_present):
        return _refused(RelayedCallRefusal.AUDIENCE_CHANGED)
    return Guarded(call, compared=True)


def _takes_call_meta(declaration: ToolDeclaration) -> bool:
    if declaration.name in _GUARDED_MEMBER_TOOLS:
        return True
    facts = _app_facts(declaration)
    return facts is not None and facts.kind is not ToolKind.ENTERS_PLACE


def _keeps(declaration: ToolDeclaration) -> bool:
    facts = _app_facts(declaration)
    return facts is not None and facts.keeps


def _app_facts(declaration: ToolDeclaration) -> ToolFacts | None:
    """The facts of an app's tool; a member tool's own arguments say what its facts would."""
    return None if declaration.name in MEMBER_TOOL_ARGUMENTS else declaration.facts


def _placed_facts(declaration: ToolDeclaration) -> ToolFacts | None:
    """The facts of an app's tool the guard compares at a place: those that name a place argument
    and are not an ``enters_place`` tool's. The one answer to whether such a tool acts at a place,
    for the construction check and for each call."""
    facts = _app_facts(declaration)
    if facts is None or facts.kind is ToolKind.ENTERS_PLACE or facts.place_argument is None:
        return None
    return facts


def _place_of(
    declaration: ToolDeclaration, arguments: JsonObject, member: StrictModel | None
) -> PlaceRef | ErrorData | None:
    """The place the call acts at; ``None`` for a tool with none, an invalid-params answer for a
    place the facts cannot build from the arguments."""
    if declaration.name in _GUARDED_MEMBER_TOOLS:
        return cast("_AtPlace", member).place
    facts = _placed_facts(declaration)
    if facts is None:
        return None
    try:
        return PlaceRef.model_validate(
            {"kind": facts.place_kind, "id": arguments.get(cast("str", facts.place_argument))}
        )
    except ValidationError:
        return ErrorData(code=INVALID_PARAMS, message=_PLACE_REFUSED_TEXT)


def _as_object(document: object) -> JsonObject:
    return cast("JsonObject", document) if isinstance(document, dict) else {}


def _meta_refusal(error: ValidationError) -> ErrorData:
    """The invalid-params answer naming each failing declared field once, nothing of the input."""
    named = {
        str(failure["loc"][0])
        for failure in error.errors()
        if failure["loc"] and failure["loc"][0] in CallMeta.model_fields
    }
    return ErrorData(
        code=INVALID_PARAMS,
        message=CALL_META_REFUSED_TEXT + (f": {', '.join(sorted(named))}" if named else ""),
    )


def _refused(refusal: RelayedCallRefusal) -> ToolOutcome:
    return ToolOutcome(RelayedCallRefused(refused=refusal).model_dump_json(), is_error=True)
