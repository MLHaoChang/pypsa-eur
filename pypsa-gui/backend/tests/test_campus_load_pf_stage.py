# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The campus run's checks at another load power factor (LOAD-PF-1): solved with the run's settings and its bought
equipment, out of date with the run, and a failure is shown with the results and never fails the run."""

import json

import pandas as pd
import pypsa
import pytest
import yaml

from gridspine.schema.contracts import ContractError
from services import campus_electrical_service as ce
from services import project_registry
from services.template_marker import MARKER_FILE
from tests.test_campus_electrical_service import hub, user_and_db  # noqa: F401 - fixtures
from tests.test_campus_scan_and_grid_code_since_run import SETTINGS


def _results(project):
    return ce.get_state(project)["results"]["load_pf"]


def test_the_run_keeps_both_cases_with_the_bought_equipment(hub, monkeypatch):  # noqa: F811
    seen = {}
    real = ce.cs.load_pf_campus
    monkeypatch.setattr(
        ce.cs,
        "load_pf_campus",
        lambda *a, **kw: seen.update(args=a[1:], **kw) or real(*a, **kw),
    )
    ce.draft(hub)
    ce.run(hub, {**SETTINGS, "invest": True, "k": 2, "pf": 0.96})
    out = _results(hub)
    assert out["equipment"] == "bought" and "error" not in out
    assert (
        {r["case"] for r in out["rows"]}
        == {"lower", "unity"}
        == {r["case"] for r in out["loads"]}
    )
    assert {r["pf"] for r in out["loads"]} == {0.95}
    assert (seen["k"], seen["args"][2]) == (2, 0.96) and seen[
        "pcc_tap_control"
    ] == "campus"
    assert not ce.get_state(hub)["stale"]


def test_a_run_that_does_not_invest_is_checked_as_described(hub):  # noqa: F811
    ce.draft(hub)
    ce.run(hub, {**SETTINGS, "invest": False})
    assert _results(hub)["equipment"] == "as described" and _results(hub)["rows"]


def test_a_given_power_factor_leaves_nothing_to_check(hub):  # noqa: F811
    ce.draft(hub)
    path = ce.campus_dir(hub) / ce.CAMPUS_FILE
    spec = yaml.safe_load(path.read_text())
    for u in spec["campus"]["units"].values():
        if u["kind"] == "load":
            u["pf"] = {"value": 0.97, "source": "user"}
    path.write_text(yaml.safe_dump(spec, sort_keys=False))
    ce.run(hub, {**SETTINGS, "invest": False})
    assert _results(hub)["rows"] == [] == _results(hub)["loads"]


def _site(project, kind):
    marker = {
        "id": "none_shipped",
        "site": {"loads": [{"component": "Load", "name": "dc_load", "kind": kind}]},
    }
    (project_registry.project_dir(project) / MARKER_FILE).write_text(json.dumps(marker))


def test_a_contradicted_kind_keeps_its_number(hub):  # noqa: F811
    _site(hub, "it")
    ce.draft(hub)
    _site(hub, "cooling")
    ce.run(hub, {**SETTINGS, "invest": False})
    (row,) = [r for r in _results(hub)["loads"] if r["case"] == "lower"]
    assert (row["load_kind"], row["project_kind"]) == ("it", "cooling")
    assert (row["pf"], row["pf_case"]) == (0.98, 0.90)


def test_kinds_that_cannot_be_read_are_said_with_the_results(hub, monkeypatch):  # noqa: F811
    ce.draft(hub)
    monkeypatch.setattr(ce, "_run_load_kinds", lambda *a: ContractError("no kinds"))
    state = ce.run(hub, {**SETTINGS, "invest": False})
    assert state["results"]["load_pf"] == {"error": "no kinds", "verdict": "error"}


@pytest.mark.parametrize(
    ("exc", "said"),
    [
        (ContractError("no such hour"), "no such hour"),
        (RuntimeError("boom"), "an unexpected error, written to the server's log"),
    ],
)
def test_a_failure_is_shown_and_never_fails_the_run(hub, monkeypatch, exc, said):  # noqa: F811
    def broken(*a, **kw):
        raise exc

    monkeypatch.setattr(ce.cs, "load_pf_campus", broken)
    ce.draft(hub)
    state = ce.run(hub, {**SETTINGS, "invest": True})
    assert state["results"]["load_pf"] == {"error": said, "verdict": "error"}
    assert state["results"]["compliance"] and state["results"]["investment"]
    assert not (ce.campus_dir(hub) / "run" / ce.cs.LOAD_PF_CSV).exists()
    monkeypatch.undo()
    ce.run(hub, {**SETTINGS, "invest": True})
    assert "error" not in _results(hub) and _results(hub)["rows"]


def test_a_reactive_demand_typed_on_the_load_reaches_the_study_and_is_not_varied(hub):  # noqa: F811
    """E2-17: the draft read no reactive demand and took the default."""
    nc = project_registry.project_dir(hub) / "network.nc"
    n = pypsa.Network(str(nc))
    peak = float(n.get_switchable_as_dense("Load", "p_set")["dc_load"].max())
    n.loads.loc["dc_load", "q_set"] = 0.75 * peak  # power factor 0.8
    n.export_to_netcdf(str(nc))
    ce.draft(hub)
    ce.run(hub, {**SETTINGS, "invest": True})
    spec = yaml.safe_load((ce.campus_dir(hub) / ce.CAMPUS_FILE).read_text())
    (u,) = [u for u in spec["campus"]["units"].values() if u["kind"] == "load"]
    assert u["pf"] == {"value": pytest.approx(0.8), "source": "project"}
    out = _results(hub)
    assert "error" not in out and {r["basis"] for r in out["loads"]} <= {"stated"}
    assert not [r for r in out["loads"] if r["case"] == "unity"]
    (d,) = out["demands"]
    assert (d["load"], d["pf"], d["pf_project"]) == (
        "dc_load",
        pytest.approx(0.8),
        pytest.approx(0.8),
    )
    state = ce.get_state(hub)
    demand = state["site_load_demands"]["dc_load"]
    assert demand["q_mvar"] == pytest.approx(0.75 * demand["p_mw"])
    assert "dc_load" not in state["site_loads_open"]
    assert demand["typed"] is False


def test_a_power_factor_cleared_after_the_draft_is_named_and_leaves_the_study(hub):  # noqa: F811
    nc = project_registry.project_dir(hub) / "network.nc"
    n = pypsa.Network(str(nc))
    n.loads["load_pf"] = pd.Series({"dc_load": 1.0}).reindex(n.loads.index)
    n.export_to_netcdf(str(nc))
    ce.draft(hub)
    state = ce.get_state(hub)
    assert "dc_load" not in state["site_loads_open"]
    assert state["site_load_demands"]["dc_load"]["typed"] is True
    n.loads["load_pf"] = float("nan")
    n.export_to_netcdf(str(nc))
    ce.run(hub, {**SETTINGS, "invest": False})
    assert "dc_load" in ce.get_state(hub)["site_loads_open"]
    ran = yaml.safe_load((ce.campus_dir(hub) / "run" / ce.cs.CAMPUS_YAML).read_text())
    (u,) = [u for u in ran["campus"]["units"].values() if u["kind"] == "load"]
    assert u["pf"]["source"] == "assumed" and u["pf"]["value"] in (0.95, 0.98)


def test_a_demand_typed_after_the_draft_is_named_with_both_values(hub):  # noqa: F811
    ce.draft(hub)
    nc = project_registry.project_dir(hub) / "network.nc"
    n = pypsa.Network(str(nc))
    p = n.get_switchable_as_dense("Load", "p_set")["dc_load"]
    n.loads_t.q_set["dc_load"] = (
        p * 0.75
    )  # follows the MW: power factor 0.8 in every hour
    n.export_to_netcdf(str(nc))
    ce.run(hub, {**SETTINGS, "invest": False})
    out = _results(hub)
    (d,) = out["demands"]
    assert (d["pf"], d["source"], d["pf_project"]) == (
        0.95,
        "assumed",
        pytest.approx(0.8),
    )
    (row,) = [r for r in out["loads"] if r["case"] == "lower"]
    assert (row["pf"], row["pf_case"], row["basis"]) == (
        0.95,
        pytest.approx(0.8),
        "stated",
    )
