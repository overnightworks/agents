"""The one way a test waits for a state it does not drive: poll a condition, fail at a bound.

The bound only fails a state that never comes, so it is generous; a test asserts what the state
is, never how long it took.
"""

from __future__ import annotations

import asyncio
import inspect
import time
from collections.abc import Awaitable, Callable

WAIT_SECONDS = 10
POLL_SECONDS = 0.05


async def until(
    condition: Callable[[], bool | Awaitable[bool]], *, seconds: float = WAIT_SECONDS
) -> None:
    """Returns once ``condition`` holds, whether it answers directly or by awaiting."""
    async with asyncio.timeout(seconds):
        while True:
            held = condition()
            if await held if inspect.isawaitable(held) else held:
                return
            await asyncio.sleep(POLL_SECONDS)


def wait_until(check: Callable[[], bool], *, seconds: float = WAIT_SECONDS) -> None:
    """``until`` for a synchronous test that drives real processes."""
    deadline = time.monotonic() + seconds
    while not check():
        assert time.monotonic() < deadline, "the awaited state never came"
        time.sleep(POLL_SECONDS)
