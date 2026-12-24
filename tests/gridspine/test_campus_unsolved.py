"""
Hours and N-1 cases without a load-flow solution, through the study driver
(WALK-FIX-1, issue 06).

One hour of the synthetic hub is loaded beyond what the campus can carry. The
check it would have failed may not read ``pass`` on the hours that are left,
and the size recommended without it says so.
"""

import copy
import dataclasses

import pandas as pd
import pytest

from gridspine.drivers import campus_study as cs
from gridspine.schema.contracts import ContractError
from gridspine.static import campus_invest
from gridspine.static.campus_flow import SizingCriteria, size_transformers, solve_cases
from gridspine.static.campus_reactive import ReactiveRequirement
from gridspine.templates.grid_codes import load_grid_code
from tests.gridspine.test_campus import campus_spec
from tests.gridspine.test_campus_flow import build_campus, rows
from tests.gridspine.test_campus_hourly import solved_hub

PEAK = 3  # the hour that is scaled


def ranked(tmp_path, *scale):
    """
    A ranked run of the hub on two weak parallel transformers; ``scale``
    multiplies the 40 MW load of hour PEAK, or of every hour when repeated.
    """
    n = solved_hub()
    load = n.loads_t.p["dc_load"].copy()
    if len(scale) == 1:
        load.iloc[PEAK] *= scale[0]
    else:
        load *= scale[0]
    n.loads_t.p["dc_load"] = load
    grid = load - n.generators_t.p["pv"] - n.storage_units_t.p["bess"]
    n.links_t.p0["grid_import"], n.links_t.p1["grid_import"] = grid / 0.99, -grid
    n.export_to_netcdf(str(tmp_path / "network.nc"))
    spec = cs.draft_from_project(tmp_path / "network.nc").spec
    for unit in spec["campus"]["units"].values():
        if unit["kind"] == "load":
            unit["pf"]["value"] = 0.98  # the hours below are picked at this power factor
    trafos = spec["campus"]["transformers"]
    name = next(iter(trafos))
    trafos[name]["sn_mva"]["value"], trafos[name]["vk_percent"]["value"] = 40.0, 16.0
    trafos["TR_B"] = copy.deepcopy(trafos[name])
    trafos["TR_B"].pop("pypsa_name", None)
    run = tmp_path / "run"
    cs.prepare_campus(run, spec, tmp_path / "network.nc")
    cs.rank_campus(run)
    return run


def sized(run):
    out = cs.size_campus(run)
    flows = pd.read_csv(run / cs.LF_PCC_CSV)
    lost = {(int(r.hour), r.case) for r in flows[~flows["converged"]].itertuples()}
    return out["compliance"].set_index("check"), out["transformers"].iloc[0], lost


def test_a_solved_peak_fails_on_its_n_minus_1_voltage(tmp_path):
    comp, sizing, lost = sized(ranked(tmp_path, 2.6))
    assert lost == set() and sizing["unconverged_hours"] == 0
    assert comp.at["campus_voltage", "status_as_is"] == "fail"
    assert (
        "2 x 125 MVA recommended (now 40 MVA)"
        == comp.at["transformer_loading", "detail"].split(": ")[1]
    )


def test_a_peak_whose_n_minus_1_cases_have_no_solution_passes_nothing_that_reads_them(
    tmp_path,
):
    comp, sizing, lost = sized(ranked(tmp_path, 3.2))
    assert lost == {(PEAK, "N-1:GRID_IMPORT"), (PEAK, "N-1:TR_B")}
    for check in ("pcc_voltage", "campus_voltage"):
        assert comp.at[check, "status_as_is"] == "unknown"
        assert (
            f"No load-flow solution in 2 cases: period 2030 hour {PEAK} N-1:GRID_IMPORT, period 2030 hour {PEAK} N-1:TR_B."
            in comp.at[check, "detail"]
        )
    assert comp.at["pcc_reactive", "status_as_is"] == "fail"  # seen, on the intact hour
    row = comp.loc["transformer_loading"]
    assert (row["status_as_is"], row["status_with_measures"]) == ("fail", "unknown")
    assert (
        "2 x 80 MVA recommended (now 40 MVA), sized without 2 unsolved cases"
        in row["detail"]
    )
    assert sizing["unconverged_hours"] == 1


def test_a_peak_without_any_solution_withdraws_the_exchange_too(tmp_path):
    comp, sizing, lost = sized(ranked(tmp_path, 9.0))
    assert (PEAK, "intact") in lost and sizing["unconverged_hours"] == 1
    row = comp.loc["pcc_reactive"]
    assert (row["status_as_is"], row["status_with_measures"]) == ("unknown", "unknown")
    assert (
        f"No load-flow solution in 1 case: period 2030 hour {PEAK} intact"
        in row["detail"]
    )
    assert "pass" not in set(comp["status_as_is"]) | set(comp["status_with_measures"])


def test_a_study_with_no_solved_hour_is_refused_before_it_writes(tmp_path):
    run = ranked(tmp_path, 40.0, 40.0)
    before = {p.name: p.read_bytes() for p in run.iterdir()}
    with pytest.raises(
        ContractError, match="no selected hour has a load-flow solution"
    ) as exc:
        cs.size_campus(run)
    for hour in cs.selected_hours(run)["hour"]:
        assert f"period 2030 hour {int(hour)}" in str(exc.value)
    assert {p.name: p.read_bytes() for p in run.iterdir()} == before


def test_the_invest_re_check_refuses_when_nothing_solves(tmp_path, monkeypatch):
    run = ranked(tmp_path, 1.0)
    cs.size_campus(run)
    before = {p.name: p.read_bytes() for p in run.iterdir()}
    real = campus_invest.solve_cases

    def lost(campus, hour_rows, **kw):
        cases = real(campus, hour_rows, **kw)
        empty = {
            f: getattr(cases["intact"], f).iloc[:0] for f in ("bus", "trafo", "line")
        }
        for flow in cases.values():
            flow.converged = False
            for name, frame in empty.items():
                setattr(flow, name, frame)
        return cases

    monkeypatch.setattr(campus_invest, "solve_cases", lost)
    with pytest.raises(
        ContractError, match="no selected hour has a load-flow solution"
    ) as exc:
        cs.invest_campus(run)
    for hour in cs.selected_hours(run)["hour"]:
        assert f"period 2030 hour {int(hour)}" in str(exc.value)
    assert {p.name: p.read_bytes() for p in run.iterdir()} == before


@pytest.mark.parametrize("n_minus_1, count", [(True, 1), (False, 0)])
def test_the_sizing_counts_an_unsolved_outage_only_when_it_sizes_from_it(
    n_minus_1, count
):
    camp = build_campus(campus_spec())
    cases = solve_cases(camp, rows())
    cases["N-1:TR1"].converged = False
    criteria = SizingCriteria(n_minus_1=n_minus_1)
    got = size_transformers(
        {(2030, 7): cases, (2030, 8): solve_cases(camp, rows(h=8))}, camp, criteria
    ).iloc[0]
    assert got["unconverged_hours"] == count


@pytest.mark.parametrize("case", ["N-1:TR1", "intact"])
def test_a_cable_loading_that_misses_a_case_is_unknown(case):
    camp = build_campus(campus_spec())
    light = rows(hour={"DC_LOAD": -5.0, "BESS1": 0.0, "PV1": 0.0, "GEN1": 0.0})
    req = ReactiveRequirement(1e3, "c", "code", 100.0)
    study = campus_invest._study(
        camp,
        [(2030, 7), (2030, 8)],
        {(2030, 7): light, (2030, 8): light},
        {2030: {"DC_LOAD", "BESS1", "PV1"}},
        req,
        SizingCriteria(),
        recheck=False,
    )
    profile = load_grid_code("eu_rfg_dcc_ce")

    def cable():
        return (
            campus_invest._compliance(study, req, profile)
            .set_index("check")
            .loc["cable_loading"]
        )

    assert (cable()["status_as_is"], cable()["status_with_measures"]) == (
        "pass",
        "pass",
    )
    study.flows[(2030, 7)][case].converged = False
    assert (cable()["status_as_is"], cable()["status_with_measures"]) == (
        "unknown",
        "unknown",
    )
    assert f"period 2030 hour 7 {case}." in cable()["detail"]


def test_an_hour_without_an_intact_solution_is_counted_and_never_sized_from():
    camp = build_campus(campus_spec())
    good = solve_cases(camp, rows())
    lost = dataclasses.replace(good["intact"], converged=False)
    for cases in ({**good, "intact": lost}, {"intact": lost}):
        got = size_transformers({(2030, 7): cases}, camp).iloc[0]
        assert got["unconverged_hours"] == 1
        assert pd.isna(got["worst_hour"]) and got["max_s_intact_mva"] == 0
    only = size_transformers({(2030, 7): {"intact": good["intact"]}}, camp).iloc[0]
    assert only["unconverged_hours"] == 0  # an outage that was not run is not unsolved
