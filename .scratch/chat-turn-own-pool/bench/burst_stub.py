# ruff: noqa
"""stub_openai_endpoint, but the first N replies leave together: burst_stub.py PORT N"""

import itertools, sys, threading, time, types

import smoke.stub_openai_endpoint as stub

port, n = int(sys.argv[1]), int(sys.argv[2])
gate, count = threading.Barrier(n), itertools.count()


def hold(_seconds):
    if (
        next(count) % (2 * n) < n
    ):  # each turn asks twice: the tool call, then the closing text
        gate.wait(60)


stub.REPLY_DELAY_S = 1
stub.time = types.SimpleNamespace(sleep=hold, time=time.time)
stub.ThreadingHTTPServer.request_queue_size = 256
stub.ThreadingHTTPServer(("127.0.0.1", port), stub.Handler).serve_forever()
