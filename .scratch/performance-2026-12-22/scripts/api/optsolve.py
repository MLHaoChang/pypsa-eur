# ruff: noqa
"""What-if: opt.py's memo held for the whole of run_evidence.publish_queue_run (post-solve capture)."""

import opt
from services import run_evidence as re_

real = re_.publish_queue_run


def f(*a, **k):
    t = opt.M.set({})
    try:
        return real(*a, **k)
    finally:
        opt.M.reset(t)


re_.publish_queue_run = f
app = opt.app
