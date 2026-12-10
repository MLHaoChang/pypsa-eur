"""Reports 09: a solved, untouched H2 hub project exports its workbook after a reopen.

The e2e walk (2026-12-09): fresh H2 hub project, set the site anchor, open, solve, run the
investment case, open the project again from disk, GET /api/results/workbook.xlsx. It answered
409 `results_workbook_stale`: the project's first save seeds the network's own input series into
`user_ts` (`_backup_network_ts_to_user_ts`), and the fingerprint hashed those exact copies, so the
solve's stamp no longer matched although nothing changed (FP-COPY-1).
"""

import pypsa
import pytest

from tests.test_ic_sensitivity_e2e import _run_case, _solve
from tests.test_project_flow import _create, site  # noqa: F401

pytestmark = pytest.mark.live_solve

NAME = "wb_reopen_h2"


def test_a_solved_untouched_h2_hub_exports_after_ic_and_reopen(client, site):  # noqa: F811
    name = _create(client, "eh_h2_hub", NAME)
    anchor = client.get(f"/api/projects/{name}/site-anchor").json()
    r = client.put(
        f"/api/projects/{name}/site-anchor",
        json={
            "anchor": {
                "lat": 53.55,
                "lng": 9.99,
                "source": "manual",
                "confirmed": True,
            },
            "expected_revision": anchor["revision"],
        },
    )
    assert r.status_code == 200, r.text
    assert client.get(f"/api/projects/{name}").status_code == 200  # open
    _solve(client)
    _run_case(client)
    assert client.get("/api/results/workbook.xlsx").status_code == 200
    # The first save after the solve is where the stamp went stale.
    assert (
        client.post(f"/api/projects/{name}", params={"force": True}).status_code == 200
    )
    assert client.get("/api/results/workbook.xlsx").status_code == 200

    # A new session: another project takes the context, then this one loads from disk.
    other = pypsa.Network()
    other.add("Bus", "x")
    site(other, name=f"{name}_other")
    assert client.get(f"/api/projects/{name}").status_code == 200

    r = client.get("/api/results/workbook.xlsx")
    assert r.status_code == 200, r.text
