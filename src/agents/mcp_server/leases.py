"""A member's lease, kept in the place store so that it survives the pod that renewed it.

``MemberLeases`` is what a host calls: ``renew`` on every admitted call of a member, in the front's
``admitted`` hook, with the facts its verified token states, ``state``, ``live`` and ``facts`` to
read, and ``running()`` once in the host's lifespan to hand each lapse to the host's
``lease_ended``. The lease and its lapse queue live in the ``LeaseRecord`` the host passes in;
with more than one pod that is ``agents.mcp_server.redis_place_store.RedisPlaceStore``.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncGenerator, Awaitable, Callable, Collection, Mapping
from contextlib import asynccontextmanager
from functools import partial
from typing import Final

from agents.background import background_service
from agents.mcp_server.logger_name import LOGGER_NAME
from agents.mcp_server.place_store import (
    LeaseRecord,
    LeaseRenewal,
    LeaseRoster,
    LeaseStanding,
    failure_type,
)
from agents.member import MemberFacts
from agents.turn import Principal

_LOG: Final = logging.getLogger(LOGGER_NAME)


class MemberLeases:
    """How an app keeps, reads and lists a member's lease, and hears of each lapse.

    Every method raises ``PlaceStoreError`` when the store fails. ``lease_ended(principal,
    generation)`` is called on one live pod for each lapse, at least once, and again after the
    store's claim has run out when it raised, so a host fences its action by the generation in one
    atomic step of its own store and applies it idempotently. A host compares a generation by
    equality only, never shows it to a person and never logs it; no line of this class carries one.

    ``member_lease.opened`` is written when a renewal started a lease and ``member_lease.lapsed``
    for each lapse handed over, which may repeat as the handover may.
    """

    def __init__(
        self, store: LeaseRecord, *, lease_ended: Callable[[Principal, str], Awaitable[None]]
    ) -> None:
        self._store = store
        self._lease_ended = lease_ended
        self._dead = False

    async def renew(self, principal: Principal, facts: MemberFacts) -> LeaseRenewal:
        """Keeps the principal's lease and ``facts`` for another ``LEASE_SECONDS``. Async, so a
        host calls it from the front's ``admitted`` hook, never from the synchronous
        ``resolve_person``.

        ``started`` is true when a new lease began; a host treats a generation other than the one
        it stored as a start, because the store may replay a renewal as ``started=False``. An
        owner change replaces the facts and keeps the lease. Two pods renewing one member at once
        may store their facts out of order, as the last write wins; the next renewal corrects it.
        A renewal that raises may have kept the lease without its facts.
        """
        renewal = await self._store.renew(principal, facts)
        if renewal.started:
            _LOG.info("member_lease.opened", extra={"sub": principal.sub})
        return renewal

    async def state(self, principal: Principal) -> LeaseStanding:
        """The principal's lease from one snapshot, renewing nothing.

        ``holds`` is true while the lease runs and, right after the store lost its data, for
        ``LEASE_SECONDS`` with no generation: an add accepted then is caught only by the host's own
        reconcile.
        """
        return await self._store.state(principal)

    async def facts(self, principals: Collection[Principal]) -> Mapping[Principal, MemberFacts]:
        """The facts of each principal that has some, in one read whatever the count. A principal
        is left out when it never renewed, its lease lapsed, the store lost its data, or its
        latest renewal raised after the lease step. An empty batch answers ``{}`` with no store
        call.

        A stored value that cannot be read raises ``PlaceStoreError`` with a text that carries
        none of it, and fails every batch read that includes its principal until that agent
        renews. A host reads them for its roster and for the owner a person's call binds to, never
        logs them and keeps no copy of its own.
        """
        return await self._store.facts(principals)

    async def live(self) -> LeaseRoster:
        """The principals whose lease runs; while the roster is not ``settled`` a principal that
        is missing may have lost its lease with the store."""
        return await self._store.live()

    @property
    def dead(self) -> bool:
        """Whether the lapse service ended unexpectedly, so that no lease of any member lapses any
        more. A host fails its liveness probe while this is true, so that its platform restarts
        the pod."""
        return self._dead

    @asynccontextmanager
    async def running(self) -> AsyncGenerator[None, None]:
        """The lapse service as a task of its own, for as long as the block runs; the host enters
        it once in its lifespan, on every pod.

        The service rides out an outage or a refusal of the store (tandem's ``lapse_round.ended``
        line tells of it) and is never restarted: an exception that is no failure of the store ends
        it with one ``lease_lapse_service.stopped`` error line with its traceback and turns
        ``dead``, which stays true. So does any error that ends the service, a store error that
        escapes ``serve_lapses`` included, though a store rides those out and never lets one
        escape. The block's exit cancels the service and waits for it, so a
        handler still running is cut and its lapse returns after the store's claim has run out.
        """
        async with background_service(
            partial(self._store.serve_lapses, self._lapsed), on_stopped=self._stopped
        ):
            yield

    def _stopped(self, failure: Exception) -> None:
        _LOG.error(
            "lease_lapse_service.stopped",
            extra={"error_type": failure_type(failure)},
            exc_info=failure,
        )
        self._dead = True

    async def _lapsed(self, principal: Principal, generation: str) -> None:
        _LOG.info("member_lease.lapsed", extra={"sub": principal.sub})
        await self._lease_ended(principal, generation)
