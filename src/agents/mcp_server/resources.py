"""The port through which a member reads an app's current truth, and the person front's answers.

``resources/list`` answers exactly the URIs ``MemberResources.current`` lists, sorted, a view only
beside its place's window, each with the URI as its ``name`` and ``application/json``.
``resources/read`` answers one text content with the requested URI, ``application/json`` and the
record's JSON. A ``None`` answers ``-32602`` with one fixed text that does not echo the URI, so an
unknown, a foreign and a non-canonical URI look alike; a port that raises answers ``-32603`` with
one fixed text and logs only the exception's type. Both carry ``ttlMs: 0`` and
``cacheScope: "private"``, and ``resources/templates/list`` is not served. The front calls
``current`` once per ``resources/list``, per ``resources/read`` and per pulse of an open listen,
so a port keeps it cheap.

A view listed without its place's window is a host defect: the front answers that listing as it
answers a port that raised, at ``resources/list`` and at a listen's acknowledgement alike, and
ends an open stream at the pulse that finds it, logging only the type of its private exception.
"""

from __future__ import annotations

import logging
from collections.abc import Collection, Iterable
from typing import Final, Protocol

from mcp_types import (
    INTERNAL_ERROR,
    INVALID_PARAMS,
    ErrorData,
    ListResourcesResult,
    ReadResourceResult,
    Resource,
    TextResourceContents,
)

from agents.mcp_server.logger_name import LOGGER_NAME
from agents.mcp_server.person_request import Caller
from agents.mcp_wire import JSON_MEDIA_TYPE
from agents.member import (
    MemberResourceRecord,
    place_ref_from_view_uri,
    place_window_uri,
    without_parties,
)

_LOG: Final = logging.getLogger(LOGGER_NAME)
_RESOURCE_FAILED_TEXT: Final = "the resource failed"
_UNKNOWN_RESOURCE_TEXT: Final = "Unknown resource"


class MemberResources(Protocol):
    """What the app owes the person front: each member's own URIs and the truth behind them.

    The caller is the request's verified one; an app decides participation and permission
    itself, and a URI is no credential.
    """

    async def current(self, caller: Caller) -> Collection[str]:
        """Every URI this caller's principal may read now."""
        ...

    async def read(self, caller: Caller, uri: str) -> MemberResourceRecord | None:
        """The app's current truth for this URI, or ``None`` when it is not this caller's."""
        ...


class _ViewWithoutWindowError(Exception):
    """The app listed a place's view without that place's window."""


async def served_uris(resources: MemberResources, caller: Caller) -> frozenset[str]:
    """What the port lists for the caller, each listed view beside its place's window.

    Raises ``_ViewWithoutWindowError`` for a listed view whose window is not listed; the message
    names no URI.
    """
    uris = frozenset(await resources.current(caller))
    for uri in uris:
        place = place_ref_from_view_uri(uri)
        if place is not None and place_window_uri(place) not in uris:
            raise _ViewWithoutWindowError("a listed view has no listed window")
    return uris


async def list_answer(
    resources: MemberResources, caller: Caller
) -> ListResourcesResult | ErrorData:
    """Exactly the URIs the port lists for the caller, sorted."""
    try:
        return listed_resources(sorted(await served_uris(resources, caller)))
    except Exception as failure:
        return failure_answer("resources/list", failure)


def listed_resources(uris: Iterable[str]) -> ListResourcesResult:
    """The URIs as a listing the client must not cache."""
    return ListResourcesResult(
        resources=[Resource(uri=uri, name=uri, mime_type=JSON_MEDIA_TYPE) for uri in uris],
        ttl_ms=0,
        cache_scope="private",
    )


def unknown_resource_answer() -> ErrorData:
    """The one answer for a URI that is none of the caller's, echoing nothing of it."""
    return ErrorData(code=INVALID_PARAMS, message=_UNKNOWN_RESOURCE_TEXT)


async def read_answer(
    resources: MemberResources, caller: Caller, uri: str
) -> ReadResourceResult | ErrorData:
    """The port's truth for the URI, or one fixed text that echoes nothing of it. Only an agent
    account reads the party fields of a record; every other caller reads it without them."""
    try:
        record = await resources.read(caller, uri)
        if record is None:
            return unknown_resource_answer()
        served = record if caller.agent_account else without_parties(record)
        contents = TextResourceContents(
            uri=uri, mime_type=JSON_MEDIA_TYPE, text=served.model_dump_json()
        )
        return ReadResourceResult(contents=[contents], ttl_ms=0, cache_scope="private")
    except Exception as failure:
        return failure_answer("resources/read", failure)


def failure_answer(method: str, failure: Exception) -> ErrorData:
    """The fixed answer of a failed port; only the exception's type is logged."""
    _LOG.error(
        "resource_lookup.failed", extra={"method": method, "error_type": type(failure).__name__}
    )
    return ErrorData(code=INTERNAL_ERROR, message=_RESOURCE_FAILED_TEXT)
