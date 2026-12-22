# ruff: noqa
"""main:app plus a sampler of threads and connections; LIMIT env sets the thread limit."""

import asyncio, json, os, time
import anyio.to_thread
from main import app as inner
from sqlalchemy import event
from db.session import get_engine

db_out = [0]


@event.listens_for(get_engine(), "checkout")
def _o(*a):
    db_out[0] += 1


@event.listens_for(get_engine(), "checkin")
def _i(*a):
    db_out[0] -= 1


pool = get_engine().pool
waits = [0.0]
_g = pool._do_get


def _tg():
    t = time.time()
    try:
        return _g()
    finally:
        waits[0] = max(waits[0], time.time() - t)


pool._do_get = _tg


async def sample():
    lim = anyio.to_thread.current_default_thread_limiter()
    if os.environ.get("LIMIT"):
        lim.total_tokens = int(os.environ["LIMIT"])
    with open(os.environ["SAMPLES"], "w") as f:
        while True:
            s = lim.statistics()
            f.write(
                json.dumps(
                    [
                        time.time(),
                        s.borrowed_tokens,
                        s.total_tokens,
                        s.tasks_waiting,
                        db_out[0],
                        round(waits[0], 2),
                    ]
                )
                + "\n"
            )
            f.flush()
            await asyncio.sleep(0.1)


task = None


async def app(scope, receive, send):
    global task
    if task is None and scope["type"] == "http":
        task = asyncio.create_task(sample())
    await inner(scope, receive, send)
