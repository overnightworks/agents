"""A task that serves for as long as a block runs, and ends loud when it fails."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager

__all__ = ["background_service"]


@asynccontextmanager
async def background_service(
    serve: Callable[[], Awaitable[None]], *, on_stopped: Callable[[Exception], None]
) -> AsyncGenerator[None, None]:
    """``serve`` as a task for as long as the block runs, then cancelled and waited for.

    An ``Exception`` that ends ``serve`` is handed to ``on_stopped``, which writes the line and
    turns its owner dead; the service is never restarted. A cancellation or a normal return
    reaches no one.
    """

    async def serving() -> None:
        try:
            await serve()
        except Exception as failure:
            on_stopped(failure)

    service = asyncio.create_task(serving())
    try:
        yield
    finally:
        service.cancel()
        await asyncio.wait((service,))
