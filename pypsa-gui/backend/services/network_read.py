"""The one way a durable reader reads a context's network (AA 39 (a)).

A durable reader (a file export, the results workbook, a report's evidence)
must never capture a chat write that is then rolled back. Issue 39 (b) wraps
each such write in its context's `write_epoch` (odd while it runs). A reader
calls `ctx_read(ctx, fn)`, which:

1. waits, up to `WAIT_S`, for the epoch to be even and records it as `e0`;
2. resolves `ctx.network` inside that window and calls `fn(network)`;
3. compares the epoch with `e0`: if it moved, the read may hold a rolled-back
   write, so it is discarded and tried once more. A second overlap, or a
   wait that runs out, raises `NetworkBusy` (409 `network_busy`).

An exception raised by `fn` while the epoch moved is treated the same as a
moved epoch (it may be the rolled-back write's half-state), not passed on.

The wait blocks: never call this from an `async def` (use a threadpool).
"""

from __future__ import annotations

from typing import Any
from collections.abc import Callable

from fastapi import HTTPException

WAIT_S = 5.0
ATTEMPTS = 2
BUSY_MESSAGE = "The model is being changed right now. Try again in a moment."


class NetworkBusy(HTTPException):
    """A gated write overlapped the read twice, or did not end in `WAIT_S`."""

    def __init__(self) -> None:
        super().__init__(409, {"error_kind": "network_busy", "message": BUSY_MESSAGE})


def ctx_read[T](ctx: Any, fn: Callable[[Any], T], *, wait_s: float = WAIT_S) -> T:
    """`fn(ctx.network)`, read while no gated write ran on `ctx`."""
    epoch = ctx.write_epoch
    if epoch.held_here():
        # The gated write's own thread (a handler that reads durably): waiting
        # would wait on itself, and what it would read may yet be rolled back.
        raise NetworkBusy()
    for _ in range(ATTEMPTS):
        e0 = epoch.wait_even(wait_s)
        if e0 is None:
            break
        try:
            out = fn(ctx.network)
        except Exception:
            if epoch.value == e0:
                raise
            continue
        if epoch.value == e0:
            return out
    raise NetworkBusy()


def ctx_read_now[T](ctx: Any, fn: Callable[[Any], T]) -> T:
    """`ctx_read` for a status read, which must not wait: a write running now
    is `NetworkBusy` at once. A context without an epoch has no gated writes."""
    if getattr(ctx, "write_epoch", None) is None:
        return fn(ctx.network)
    return ctx_read(ctx, fn, wait_s=0)
