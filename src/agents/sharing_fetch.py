"""The reader that fetches platform's people-sharing list and keeps the last good one.

``agents.sharing`` decides over a list it is handed; this module, installed by the ``sharing``
extra, fetches it. ``SharingReader(source, issuer=...)`` does no I/O when built. Its ``current`` is
the ``Callable[[], SharingList | None]`` an app passes wherever it reads the list; the host enters
``running()`` once in its lifespan, on every pod, and decides admission only from ``current()``,
with its own ``now``. A host that never enters it reads ``None`` for ever.

``source`` is the ``SharingSource`` of the host's configuration and ``issuer`` the realm's issuer
the host verifies tokens against; the reader reads no environment variable and has no default
address. Its client verifies an ``https`` address against the source's ``ca_file`` alone, as the
gateway's does. ``every`` is the pause from the start of one round to the start of the next and
defaults to ``SHARING_POLL_INTERVAL``, which is also its maximum; a round not finished within
``every`` is cut. ``clock`` gives the time of each fetch and of ``current``; a host whose decisions
run on its own clock passes that one, so the fetch, ``current`` and the decisions read one time.

Entering ``running()`` runs the first round before the block's body does, so a pod that starts
while the list is served never answers its first call with no list. An exception outside the
failures below propagates to the host's startup. Later rounds run as a background service. Leaving
the block cancels the round in flight and closes the client, and no further request is sent.
Entering ``running()`` while it runs raises ``RuntimeError``.

A round is good only when the answer is 200, ``sharing_list_from_json`` returns the body with
``fetched_at`` taken when the body was read, the list's issuer is ``issuer`` and its
``valid_until`` lies after ``fetched_at``. Every good list replaces the held one. A round that ends
in a ``SharingRoundFailure`` keeps the held list unchanged, never raises to the host and leaves the
polling running; any other exception in a later round ends the service, writes one
``sharing_reader.stopped`` error line with its traceback and turns ``dead`` true.

``current()`` returns the held list while ``valid_sharing_list`` holds it valid and otherwise
``None``: before the first good list and from its ``valid_until`` on. So the reader fails closed
within the list's margin whatever happens to the service. ``awaits_first_list`` tells the ``None``
before the first good list from a later one: it is true until the reader has held a list and never
again after.

The reader assumes one serving pod, and holds every account's sub in memory; no line it writes
carries a sub, the issuer or a body.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from enum import Enum
from functools import partial
from typing import Final

import httpx2

from agents.background import background_service
from agents.config import SharingSource
from agents.http_client import policy_client, trust_of
from agents.sharing import (
    SHARING_POLL_INTERVAL,
    SharingList,
    SharingListError,
    SharingListRefusal,
    sharing_list_from_json,
    valid_sharing_list,
)

__all__ = ["SharingReader", "SharingRoundFailure"]

_LOG: Final = logging.getLogger(__name__)


class SharingRoundFailure(Enum):
    """Why a round kept the held list. The first three are ``SharingListRefusal``'s, by value."""

    MALFORMED = SharingListRefusal.MALFORMED.value
    UNKNOWN_VERSION = SharingListRefusal.UNKNOWN_VERSION.value
    BEYOND_MARGIN = SharingListRefusal.BEYOND_MARGIN.value
    UNREACHABLE = "unreachable"
    TIMEOUT = "timeout"
    STATUS = "status"
    OTHER_ISSUER = "other_issuer"
    EXPIRED = "expired"


# What the served bytes say is wrong, as against the network or the clock failing a round.
_WRONG_LIST: Final = frozenset(
    {
        SharingRoundFailure.MALFORMED,
        SharingRoundFailure.UNKNOWN_VERSION,
        SharingRoundFailure.BEYOND_MARGIN,
        SharingRoundFailure.OTHER_ISSUER,
    }
)


def _utc_now() -> datetime:
    return datetime.now(UTC)


class SharingReader:
    """Fetches the list at ``source`` every ``every`` and answers the last good one; see the
    module's docstring."""

    def __init__(
        self,
        source: SharingSource,
        *,
        issuer: str,
        every: timedelta = SHARING_POLL_INTERVAL,
        clock: Callable[[], datetime] = _utc_now,
    ) -> None:
        if not timedelta(0) < every <= SHARING_POLL_INTERVAL:
            raise ValueError(f"every must be above zero and at most {SHARING_POLL_INTERVAL}")
        self._url = source.url
        self._ca_file = source.ca_file
        self._issuer = issuer
        self._every = every
        self._clock = clock
        self._held: SharingList | None = None
        self._running = False
        self._dead = False
        self._rounded = False
        self._standing: SharingRoundFailure | None = None

    @property
    def dead(self) -> bool:
        """Whether the polling ended on an unexpected exception, so that no list is fetched any
        more and ``current`` ages into ``None``. A host fails its liveness probe while this is
        true, so that its platform restarts the pod."""
        return self._dead

    @property
    def awaits_first_list(self) -> bool:
        """Whether no good list has been taken yet. It never turns true again, so a ``None``
        from ``current`` while this is false means the list was lost."""
        return self._held is None

    def current(self) -> SharingList | None:
        """The held list while it is valid at ``clock()``, else ``None``."""
        return valid_sharing_list(self._held, self._clock())

    @asynccontextmanager
    async def running(self) -> AsyncGenerator[None, None]:
        """The reader's rounds for as long as the block runs; the host enters it once in its
        lifespan, on every pod."""
        if self._running:
            raise RuntimeError("the sharing reader is already running")
        self._running = True
        try:
            async with policy_client(timeout=None, verify=trust_of(self._ca_file)) as client:
                loop = asyncio.get_running_loop()
                first_started = loop.time()
                await self._round(client)
                async with background_service(
                    partial(self._poll, client, first_started), on_stopped=self._stopped
                ):
                    yield
        finally:
            self._running = False

    async def _poll(self, client: httpx2.AsyncClient, started: float) -> None:
        loop = asyncio.get_running_loop()
        every = self._every.total_seconds()
        while True:
            await asyncio.sleep(max(0.0, started + every - loop.time()))
            started = loop.time()
            await self._round(client)

    async def _round(self, client: httpx2.AsyncClient) -> None:
        try:
            async with asyncio.timeout(self._every.total_seconds()):
                response = await client.get(self._url)
        except TimeoutError:
            self._fail(SharingRoundFailure.TIMEOUT)
        except httpx2.HTTPError as error:
            self._fail(SharingRoundFailure.UNREACHABLE, error_type=type(error).__name__)
        else:
            self._take(response, self._clock())

    def _take(self, response: httpx2.Response, fetched_at: datetime) -> None:
        if response.status_code != 200:
            self._fail(SharingRoundFailure.STATUS, status=response.status_code)
            return
        try:
            received = sharing_list_from_json(response.content, fetched_at=fetched_at)
        except SharingListError as error:
            self._fail(SharingRoundFailure(error.reason.value))
            return
        if received.issuer != self._issuer:
            self._fail(SharingRoundFailure.OTHER_ISSUER)
        elif valid_sharing_list(received, fetched_at) is None:
            self._fail(SharingRoundFailure.EXPIRED)
        else:
            self._held = received
            if self._turns_to(None):
                _LOG.info("sharing_list.received")

    def _fail(self, failure: SharingRoundFailure, **fields: int | str) -> None:
        if self._turns_to(failure):
            level = logging.ERROR if failure in _WRONG_LIST else logging.WARNING
            _LOG.log(level, "sharing_list.refused", extra={"reason": failure.value, **fields})

    def _turns_to(self, failure: SharingRoundFailure | None) -> bool:
        """Records the round's outcome and says whether it differs from the previous round's, the
        first round counting as a change: only a change is written."""
        changed = not self._rounded or failure is not self._standing
        self._rounded = True
        self._standing = failure
        return changed

    def _stopped(self, failure: Exception) -> None:
        _LOG.error(
            "sharing_reader.stopped", extra={"error_type": type(failure).__name__}, exc_info=failure
        )
        self._dead = True
