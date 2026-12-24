# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
The one generator behind the solver log streams (the open project's and a
queue job's): replay, live lines, and the end.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator, Awaitable, Callable

POLL_SECONDS = 0.25
#: How long the log must stay quiet after the run has ended. The status can
#: change just before the last lines arrive.
TAIL_SECONDS = 0.5

#: The reader's sign-in or project access has ended. The app closes the stream
#: and does not reconnect.
CLOSED = "event: closed\ndata: {}\n\n"


def sse_line(text: object) -> str:
    """One SSE `data:` frame. Newlines would terminate the frame early."""
    safe = str(text).replace("\n", " ").replace("\r", "")
    return f"data: {safe}\n\n"


async def log_events(
    request,
    log_queue,
    *,
    may_send: Callable[[], Awaitable[bool]],
    has_ended: Callable[[], bool],
    done: Callable[[], str | None],
) -> AsyncIterator[str]:
    """
    Every line of `log_queue`, then `done()`.

    SUBSCRIBE BEFORE REPLAY. `subscribe()` only sees lines put after it, and
    `history()` is a copy, so the other order would lose what is put while the
    replay is written to a slow client. This order can repeat a line at the
    seam instead, which is harmless. Several readers of one run each get every
    line, and none takes lines from another.

    `may_send` is awaited before every frame; when it says no, `CLOSED` is the
    last one. A subscriber never sees the end marker of the queue, so the end
    is `has_ended()` plus `TAIL_SECONDS` without a new line. `done()` may
    return None: the stream then just ends, and the browser reconnects.
    """
    sub_id, live = log_queue.subscribe()
    try:
        for line in log_queue.history():
            if await request.is_disconnected():
                return
            if not await may_send():
                yield CLOSED
                return
            yield sse_line(line)
            await asyncio.sleep(0)  # a long replay lets other requests through

        quiet_since = None
        while True:
            if await request.is_disconnected():
                return
            if not await may_send():
                yield CLOSED
                return
            if live:
                quiet_since = None
                yield sse_line(live.popleft())
                await asyncio.sleep(0)
                continue
            if not has_ended():
                quiet_since = None
            elif quiet_since is None:
                quiet_since = time.monotonic()
            elif time.monotonic() - quiet_since >= TAIL_SECONDS:
                break
            await asyncio.sleep(POLL_SECONDS)
    finally:
        # A closed browser tab would otherwise leak the deque and its entry.
        log_queue.unsubscribe(sub_id)

    last = done()
    if last is not None:
        yield last
