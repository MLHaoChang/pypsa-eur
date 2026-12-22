"""
Places for running chat turns, apart from the server's shared worker threads.

A turn is a sync generator that spends nearly all its time waiting: for the
model, a retry, a tool or an approval card. Starlette steps such a generator
on anyio's shared limiter (40 threads for the whole process), the same threads
every sync route needs. Here a turn takes one place for its whole life and
steps on a limiter of its own, so waiting turns never take a shared thread.

The counts are plain integers under a lock because one process can run more
than one event loop, and an anyio limiter belongs to a single loop. The
per-turn limiter is therefore made inside the response, on its own loop.
"""

from __future__ import annotations

import inspect
import logging
import os
import threading
import weakref
from collections import Counter
from collections.abc import Callable, Generator
from typing import Any

import anyio
import anyio.to_thread
from starlette.responses import StreamingResponse

logger = logging.getLogger(__name__)

# Above this a setting is a typing error, not a wish: every running turn is a thread.
_LARGEST_LIMIT = 1000


def _limit(name: str, default: int) -> int:
    """The setting `name`, or `default` with a log line when it is unusable."""
    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        value = int(raw)
    except ValueError:
        value = 0
    if 1 <= value <= _LARGEST_LIMIT:
        return value
    logger.warning(
        "%s must be a whole number from 1 to %d; using %d",
        name,
        _LARGEST_LIMIT,
        default,
    )
    return default


# Read when a turn starts, so a test can patch them on this module.
MAX_TURNS: int = _limit("PYPSA_GUI_CHAT_MAX_TURNS", 100)
MAX_TURNS_PER_USER: int = _limit("PYPSA_GUI_CHAT_MAX_TURNS_PER_USER", 20)

SERVER_FULL = (
    "The assistant is busy with other chats, so your message was not sent. "
    "Try again in a moment."
)
USER_FULL = (
    "You already have as many chats running as one user can have at once, so "
    "your message was not sent. Wait for one to finish or stop it, then try again."
)

_LOCK = threading.Lock()
_BY_USER: Counter[str | None] = Counter()


class NoPlace(Exception):
    """No place is free; `str()` is the sentence for the user."""


class Place:
    """One running turn's place. `release` may be called more than once."""

    def __init__(self, user_id: str | None) -> None:
        self._user_id = user_id
        self._held = True

    def release(self) -> None:
        with _LOCK:
            if not self._held:
                return
            self._held = False
            _BY_USER[self._user_id] -= 1
            if _BY_USER[self._user_id] <= 0:
                del _BY_USER[self._user_id]


def take(user_id: str | None, *, share: bool = True) -> Place:
    """Take a place for `user_id`, or raise `NoPlace`. `share=False`: no per-user limit."""
    with _LOCK:
        if share and _BY_USER[user_id] >= MAX_TURNS_PER_USER:
            raise NoPlace(USER_FULL)
        if _BY_USER.total() >= MAX_TURNS:
            raise NoPlace(SERVER_FULL)
        _BY_USER[user_id] += 1
    return Place(user_id)


def in_use() -> dict[str | None, int]:
    """Places held now, per user id."""
    with _LOCK:
        return {user: n for user, n in _BY_USER.items() if n}


_DONE = object()


class TurnResponse(StreamingResponse):
    """
    Streams a sync turn generator on the turn's own thread allowance and gives
    the place back once no thread runs the turn any more.

    `on_unstarted` runs when the generator never began: closing such a
    generator does not run its `finally`.
    """

    def __init__(
        self,
        turn: Generator[bytes, None, None],
        place: Place,
        *,
        on_unstarted: Callable[[], None],
        **kwargs: Any,
    ) -> None:
        # The real body is made in `__call__`: made here it would tie this
        # response into a reference cycle and delay `_abandoned`.
        super().__init__(iter(()), **kwargs)
        self._turn = turn
        self._place = place
        self._on_unstarted = on_unstarted
        # Held while a thread is inside the generator. A native task cancel
        # leaves that thread running, and closing the generator must wait for it.
        self._stepping = threading.Lock()
        self._limiter: anyio.CapacityLimiter | None = None
        # A response the server never calls has no `finally` to rely on.
        self._abandoned = weakref.finalize(self, _abandon, place, on_unstarted)
        self._abandoned.atexit = False

    def _next(self) -> Any:
        with self._stepping:
            return next(self._turn, _DONE)

    def _close(self) -> None:
        with self._stepping:
            unstarted = inspect.getgeneratorstate(self._turn) == inspect.GEN_CREATED
            self._turn.close()
        if unstarted:
            self._on_unstarted()

    async def _steps(self):
        # `run_sync` copies this task's context for every step, exactly as
        # Starlette's `iterate_in_threadpool` does.
        while True:
            item = await anyio.to_thread.run_sync(self._next, limiter=self._limiter)
            if item is _DONE:
                return
            yield item

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        self._abandoned.detach()
        self._limiter = anyio.CapacityLimiter(1)
        self.body_iterator = self._steps()
        try:
            await super().__call__(scope, receive, send)
        finally:
            with anyio.CancelScope(shield=True):
                try:
                    await anyio.to_thread.run_sync(
                        self._close, limiter=anyio.CapacityLimiter(1)
                    )
                except Exception:  # noqa: BLE001 — the response is already over
                    logger.exception("closing a chat turn failed")
                finally:
                    self._place.release()


def _abandon(place: Place, on_unstarted: Callable[[], None]) -> None:
    try:
        on_unstarted()
    finally:
        place.release()
