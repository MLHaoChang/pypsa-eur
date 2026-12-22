# ruff: noqa
import sys, time, statistics as st
from lib import *

port, data, *ps = sys.argv[1:]
c = login(port, data)
for p in ps:
    c.post(f"/api/projects/{p}/activate").raise_for_status()
    for q in [
        f"/api/projects/{p}/reports/evidence_hash",
        "/api/results/workbook/views",
        "/api/results/displayed/summary",
    ]:
        res = {}
        for i in range(5):
            for h in ({}, {"X-Memo": "1"}):
                a = time.perf_counter()
                r = c.get(q, headers=h)
                res.setdefault(bool(h), []).append(
                    ((time.perf_counter() - a) * 1000, r.content)
                )
        b, m = [round(st.median(x[0] for x in res[k])) for k in (False, True)]
        print(
            p,
            q,
            "base",
            b,
            "memo",
            m,
            "same body",
            len({x[1] for v in res.values() for x in v}) == 1,
            flush=True,
        )
