# ruff: noqa
import sys
from lib import *

c = login(sys.argv[1], sys.argv[2])
for n in [
    "x_snap_24",
    "x_snap_168",
    "x_snap_1344",
    "x_snap_8760",
    "x_ast_1",
    "x_ast_10",
    "x_ast_40",
]:
    print(
        c.post(
            "/api/projects/from_template/eh_datacenter", params={"name": n}
        ).status_code
    )
    print(
        c.put(
            f"/api/projects/{n}/site-anchor",
            json={
                "anchor": {
                    "lat": 52.0,
                    "lng": 5.0,
                    "source": "manual",
                    "confirmed": True,
                },
                "expected_revision": 0,
            },
        ).status_code
    )
