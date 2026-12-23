"""The token an agent account keeps: when it is due and who asks for the next one."""

from __future__ import annotations

import asyncio
import math
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Final

from pydantic import SecretStr

RENEWAL_MARGIN_SECONDS: Final = 60.0
"""A kept token is due once this much of its lifetime or less remains. It is longer than
``agents.member.LISTEN_BOUND_SECONDS``, so a stream an app ends at its bound does not outlive the
token it began under."""


@dataclass(frozen=True)
class GrantedToken:
    """A token as its grant answered it, to live ``lifetime_seconds``."""

    value: SecretStr
    lifetime_seconds: float


class KeptToken:
    """One token, kept in memory until it is due and asked for by one caller at a time, for one
    event loop.

    ``grant`` asks for the next token. ``clock`` answers seconds on a scale that never goes back.
    One that stands still while the machine sleeps, as Linux's monotonic clock does, reads a token
    that lapsed meanwhile as fresh: the app's 401 and then ``drop`` heal it.
    """

    def __init__(
        self, grant: Callable[[], Awaitable[GrantedToken]], *, clock: Callable[[], float]
    ) -> None:
        self._grant = grant
        self._clock = clock
        self._value = SecretStr("")
        self._due_at = -math.inf
        self._asking = asyncio.Lock()

    async def renewed(self) -> None:
        """Asks for a token when the kept one is due; a caller that meets another's request waits
        for it and looks again.

        Whatever the grant raises, a cancellation included, reaches the caller that asked,
        unchanged, and stores nothing, so the next caller asks for itself.
        """
        async with self._asking:
            asked_at = self._clock()
            if asked_at < self._due_at:
                return
            granted = await self._grant()
            # The lifetime is counted from before the request: whoever granted it started later.
            self._value = granted.value
            self._due_at = asked_at + granted.lifetime_seconds - RENEWAL_MARGIN_SECONDS

    def bearer(self) -> SecretStr:
        """The kept token's value at this moment, empty before the first grant."""
        return self._value

    def drop(self) -> None:
        """Makes the token kept now due at once; its value stays readable.

        A token granted later is kept, also by a request already in flight; if that request fails,
        this one stays due.
        """
        self._due_at = -math.inf
