# ruff: noqa
"""What-if: main:app + per-request memo of input_digest_set (header X-Memo: 1), nothing else changed."""

import contextvars, main
from services import workflow_tools as wt
import fastapi.routing as fr

M = contextvars.ContextVar("m", default=None)
ON = contextvars.ContextVar("on", default=False)
real = wt.input_digest_set


def ids(ctx, *, exact=False):
    m = M.get()
    if m is None:
        return real(ctx, exact=exact)
    g = (id(ctx), id(ctx.network), wt._walk_guard(ctx))
    if m.get("g") != g:
        m.clear()
        m["g"] = g
    if exact not in m:
        d = wt._digest_sets(ctx, (False, True))
        m.update(d)
    return m[exact]


wt.input_digest_set = ids
rt = fr.run_in_threadpool


async def rit(fn, *a, **k):
    if not ON.get():
        return await rt(fn, *a, **k)
    t = M.set({})
    try:
        return await rt(fn, *a, **k)
    finally:
        M.reset(t)


fr.run_in_threadpool = rit


async def app(scope, receive, send):
    if scope["type"] == "http":
        ON.set(any(k == b"x-memo" for k, _ in scope["headers"]))
    await main.app(scope, receive, send)
