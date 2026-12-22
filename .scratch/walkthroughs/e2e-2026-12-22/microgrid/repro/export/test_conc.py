# ruff: noqa  (audit repro script, run by hand)
import sys
import os

sys.path.insert(0, os.path.dirname(__file__))
import pytest
from common import *


@pytest.mark.parametrize(
    "tid", os.environ.get("TIDS", "eh_concentrator_staged").split(",")
)
def test_x(client, session_ctx, tid):
    make(client, tid)
    solve(client)
    r = client.get("/api/results/workbook.xlsx", params={"all": "true"})
    print(r.status_code, r.text[:300] if r.status_code != 200 else len(r.content))
    if r.status_code == 200:
        (OUT / f"{tid}.xlsx").write_bytes(r.content)
        dump(r.content, rows=int(os.environ.get("ROWS", "45")))
    session_ctx(client).network.export_to_netcdf(str(OUT / f"{tid}.nc"))
