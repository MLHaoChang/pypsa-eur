"""The island studies count line losses when the project's own solve does (E1-58)."""

from __future__ import annotations

import json

import pytest
from fastapi import HTTPException

from services import campus_electrical_service as ce
from services import project_registry, run_actions
from services.adequacy import grid_readiness, island_survival
from tests import test_campus_island_service as _service
from tests.test_island_rows import _hub

user_and_db = _service.user_and_db
OHM, KV, MW = 0.5, 20.0, 10.0


def _site(r=OHM):
    """9 MW of the load stand at the end of a long line."""
    n = _hub(load=9.0, crit=1.0, gensets=[("g", 20.0)])
    n.buses["v_nom"] = KV
    n.add("Bus", "hall", v_nom=KV)
    n.loads.loc["load", "bus"] = "hall"
    n.add("Line", "long", bus0="site", bus1="hall", r=r, x=1.0, s_nom=MW)
    return n


@pytest.fixture
def project(user_and_db):
    row = project_registry.create_root(*user_and_db, "Island With A Line")
    d = project_registry.ensure_project_dir(row)
    _site().export_to_netcdf(str(d / "network.nc"))
    ce.save_island(row, _service._config())
    return row


def _settings(project, **cfg):
    path = project_registry.project_dir(project) / "solver_config.json"
    path.write_text(json.dumps(cfg))


def _baseline(project):
    return ce.run_island_study(project)["variants"]["baseline"]["objective"]


def test_the_study_buys_the_power_that_the_line_loses(project):
    without = _baseline(project)
    _settings(project, transmission_losses=False)
    assert _baseline(project) == without
    _settings(project, transmission_losses=True)
    loss = OHM / KV**2 * 9.0**2
    # 4 hours at 10 per MWh
    assert _baseline(project) - without == pytest.approx(40.0 * loss, rel=0.05)


def test_the_study_stays_without_losses_where_the_projects_solve_has_none(project):
    without = _baseline(project)
    _settings(project, transmission_losses=True, sclopf=True)
    assert _baseline(project) == without


def test_a_line_without_a_largest_size_is_named_before_any_solve(project, monkeypatch):
    n = _site()
    n.lines["s_nom"], n.lines["s_nom_extendable"] = 0.0, True
    d = project_registry.project_dir(project)
    n.export_to_netcdf(str(d / "network.nc"))
    assert ce.run_island_study(project)["variants"]["baseline"]["status"] == "ok"
    _settings(project, transmission_losses=True)
    monkeypatch.setattr("services.solver.island.island_study", lambda *a, **k: 1 / 0)
    with pytest.raises(HTTPException) as refused:
        ce.run_island_study(project)
    assert refused.value.status_code == 422
    assert "“long” needs a “Maximum capacity”" in refused.value.detail


def test_a_study_from_before_the_losses_reads_as_not_checked(project):
    ce.run_island_study(project)
    path = ce._island_paths(project)[1]
    stored = json.loads(path.read_text())
    assert stored.pop("line_losses") is False and stored["site_balance"]
    path.write_text(json.dumps(stored))  # as an earlier version wrote it
    d = project_registry.project_dir(project)

    def seen():
        study = ce.get_island(project)["study"]
        assert (
            grid_readiness._Inputs(d, None, None, None, None, False).island_study
            == study
        )
        return study["variants"]["seamless"], study["cost_of_seamless"]

    variant, cost = seen()
    # 10 MW at 100 per MW, and 0.1 MW for the 1 % of the load the island itself loses (#3261).
    assert variant["status"] == "ok" and cost == pytest.approx(1010.0, abs=1e-4)
    _settings(project, transmission_losses=True)
    variant, cost = seen()
    assert variant["status"] == "not_checked" and cost is None
    assert variant["reason"] == (
        "this study was run without line losses, and the project now solves with them; run it again"
    )
    ce.run_island_study(project)
    assert seen()[0]["status"] == "ok"
    _settings(project, transmission_losses=False)
    assert "was run with line losses" in seen()[0]["reason"]
    _settings(project, transmission_losses=True, sclopf=True)
    assert "without them (N-1 security leaves them out); run" in seen()[0]["reason"]


def test_a_site_without_a_loss_keeps_its_study(project):
    ce.run_island_study(project)
    d = project_registry.project_dir(project)
    _settings(project, transmission_losses=True)
    _site(r=0.0).export_to_netcdf(str(d / "network.nc"))
    assert ce.get_island(project)["study"]["variants"]["seamless"]["status"] == "ok"
    ce.run_island_study(project)
    assert ce.get_island(project)["study"]["line_losses"] is False


@pytest.mark.parametrize("on", [False, True])
def test_the_survival_check_serves_what_the_line_loses(project, on):
    _settings(project, transmission_losses=on)
    d = project_registry.project_dir(project)
    n, calls = _site(), []
    solve = run_actions._mg_solve(calls, run_actions._mg_options(d))
    n.storage_units["p_nom_extendable"] = False
    assert solve(n, None) == ("ok", "optimal")
    loss = OHM / KV**2 * 9.0**2 if on else 0.0
    assert n.links_t.p0["imp"].tolist() == pytest.approx([10.0 + loss] * 4, abs=0.01)


def test_a_line_just_large_enough_without_losses_is_too_small_with_them(project):
    """The dispatch of the check has to hold the plan with the losses it really has."""
    n = _site()
    n.lines["s_nom"] = 9.0
    n.storage_units["p_nom_extendable"] = False
    assert island_survival._solve(n.copy(), None)[1] == "optimal"
    _settings(project, transmission_losses=True)
    options = run_actions._mg_options(project_registry.project_dir(project))
    assert island_survival._solve(n, None, **options)[1] != "optimal"


def test_settings_that_cannot_be_read_give_no_losses(project):
    d = project_registry.project_dir(project)
    (d / "solver_config.json").write_text("{not json")
    assert run_actions._mg_options(d) == {}
    assert ce.island_study_outdated(d, {"variants": {}}) is None


def test_a_study_from_before_the_site_balance_reads_as_not_checked(project):
    ce.run_island_study(project)
    path = ce._island_paths(project)[1]
    stored = json.loads(path.read_text())
    del stored["site_balance"]
    path.write_text(json.dumps(stored))
    variant = ce.get_island(project)["study"]["variants"]["seamless"]
    assert variant["status"] == "not_checked"
    assert variant["reason"] == ce.ISLAND_SITE_CHANGED


def test_a_study_beside_no_saved_network_is_left_as_it_is(tmp_path):
    assert ce.island_study_outdated(tmp_path, {"variants": {}}) is None
