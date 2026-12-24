# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""Every study run end to end names the loads that are switched off
(``test_loads_in_service.py`` holds the readers one by one)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from services.solver_service import SolverConfig
from tests.test_studies_off_shared_lock import RUNNERS, _poll_url

NOTE = "Switched-off loads are not counted: “dark”."


def _with_dark(install):
    """``install`` with one more load, switched off, on the first load's bus."""

    def go(n):
        n.add("Load", "dark", bus=n.loads["bus"].iloc[0], p_set=1.0, active=False)
        return install(n)

    return go


@pytest.mark.live_solve
@pytest.mark.parametrize("which", ["margin", "coupling", "frontier"])
def test_a_planning_study_names_them_from_start_to_end(
    which, client, install_network, session_ctx
):
    setup, start, url, key = RUNNERS[which]
    setup(client, _with_dark(install_network))
    start(client)
    record = session_ctx(client).solver_state[key]
    assert record["loads_off"] == ["dark"]
    if which != "frontier":  # its warning comes with the points
        assert NOTE in record["warning"]
    body = _poll_url(client, url)
    assert body["status"] not in ("failed", "aborted"), body
    assert NOTE in body["warning"]


def test_the_monte_carlo_panel_names_them(client, install_network):
    from tests.test_adequacy_mc_endpoint import _network

    _with_dark(install_network)(_network())
    r = client.post("/api/results/mc", json={"draws": 8, "cov_target": 0.5})
    assert r.status_code == 200, r.text
    body = _poll_url(client, "/api/results/mc")
    assert body["status"] == "done", body
    assert NOTE in body["result"]["warning"]


def test_the_failure_modes_and_the_study_assumptions_name_them():
    from project_templates import eh_templates as T
    from services.adequacy.fmea_sweep_runner import build_fmeca_payload
    from services.adequacy.run_assumptions import run_assumptions

    n = T.BUILDERS["eh_datacenter"]()
    _with_dark(lambda _n: None)(n)
    cfg = SimpleNamespace(voll=5000.0)
    for rows in (
        build_fmeca_payload(n, cfg, sweep_record=None)["assumptions"],
        run_assumptions(n, SolverConfig(), None),
    ):
        assert [r["value"] for r in rows if r["key"] == "loads_off"] == [["dark"]]


@pytest.mark.live_solve
@pytest.mark.parametrize("boundary", ["eh_poc", "eh_critical", "largest load"])
def test_a_hub_study_with_every_load_off_names_them_not_the_tags(boundary):
    from models.energy_hub import default_weak_flexible_pack
    from tests.test_energy_hub_mvp_b import _weak_mvp_b_network
    from tests.test_energy_hub_study_isolation import _run

    n = _weak_mvp_b_network()
    n.loads["active"] = False
    if boundary != "eh_poc":
        n.buses["eh_role"] = ""
    if boundary == "largest load":
        n.buses["eh_critical"] = False
    report = _run(
        n,
        default_weak_flexible_pack(),
        SolverConfig(voll=3000.0),
        stages=("apply_pack", "ens_solve", "mc_certify", "assemble"),
    )
    said = str(report.model_dump())
    assert "every load is switched off" in said
    assert "wrong way" not in said and "ambiguous" not in said
