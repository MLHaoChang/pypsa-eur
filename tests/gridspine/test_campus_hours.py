"""Every hour of a campus at once (``campus_hours``) against the hour-by-hour correction of the study."""

import copy
import json

import numpy as np
import pandas as pd
import pytest
import yaml

from gridspine.drivers import campus_study as cs
from gridspine.ingest.campus import build_campus
from gridspine.schema.campus import HOURLY_CSV, PCC_CSV
from gridspine.schema.contracts import ContractError
from gridspine.static.campus_flow import solve_cases
from gridspine.static.campus_hours import (
    DRAW,
    INVERTERS,
    LOW,
    NO_SOLUTION,
    CampusHours,
    solve_hours,
    worst_hours,
)
from gridspine.static.campus_reactive import ReactiveRequirement, reactive_need
from gridspine.templates.grid_codes import load_grid_code
from tests.gridspine.test_campus import campus_spec
from tests.gridspine.test_campus_flow import HOUR, rows


def _comp(name, kind, q, **more):
    return {
        "name": name,
        "bus": "MV1",
        "kind": kind,
        "q_mvar": {"value": q, "source": "assumed"},
        **more,
    }


BANK = _comp("CAP1", "capacitor_bank", 22.0, steps=1)
STEPS = _comp("CAP2", "capacitor_bank", 12.0, steps=4)
REACTOR = _comp("SR1", "shunt_reactor", 10.0)
STATCOM = _comp("ST1", "statcom", 6.0)


def _spec(comp=(), cable=False, pf=0.85):
    spec = copy.deepcopy(campus_spec())
    spec["campus"]["units"]["DC_LOAD"]["pf"]["value"] = pf
    if cable:  # long and charged: it feeds Mvar in at light load
        spec["campus"]["cables"]["CB1"]["c_nf_per_km"]["value"] = 4000.0
        spec["campus"]["cables"]["CB1"]["length_km"]["value"] = 20.0
    if comp:
        spec["campus"]["compensation"] = [copy.deepcopy(c) for c in comp]
    return spec


def _campus(*args):
    return build_campus(_spec(*args))


def _hours(n=24):
    """Every mix of load, charging, sun and genset, some units off."""
    r = np.random.default_rng(3)
    out = []
    for h in range(n):
        p = {
            "DC_LOAD": -r.uniform(0, 45),
            "BESS1": r.uniform(-20, 20),
            "PV1": r.choice([0.0, r.uniform(0, 15)]),
            "GEN1": r.choice([0.0, r.uniform(2, 10)]),
        }
        status = {u: 0 for u in ("BESS1", "GEN1") if r.random() < 0.3}
        for u in status:
            p[u] = 0.0
        out.append(rows(hour=p, status=status, period=2030, h=h))
    return out


@pytest.mark.parametrize("lim", [1.0, 14.0])
@pytest.mark.parametrize(
    "comp", [(), (BANK,), (STEPS, STATCOM), (REACTOR,), (BANK, STEPS, REACTOR, STATCOM)]
)
@pytest.mark.parametrize("cable", [False, True])
def test_every_hour_at_once_is_the_studys_own_correction_hour_by_hour(cable, comp, lim):
    camp, hours = _campus(comp, cable), _hours()
    req = ReactiveRequirement(lim, "c", "code")
    got = solve_hours(camp, pd.concat(hours, ignore_index=True), req)
    assert list(got.at["hour"]) == list(range(len(hours)))
    want = [reactive_need(camp, h, req, residual=False) for h in hours]
    np.testing.assert_allclose(got.q0_mvar, [w.q0_mvar for w in want], atol=1e-5)
    np.testing.assert_allclose(
        got.q_own_mvar, [w.q_final_mvar for w in want], atol=1e-4
    )
    bought = [reactive_need(camp, h, req) for h in hours]
    np.testing.assert_allclose(
        got.q_comp_mvar,
        [w.q_comp_mvar if w.converged else np.nan for w in bought],
        atol=0.02,
    )  # both stop within 0.01 Mvar of the edge
    np.testing.assert_allclose(
        got.q_inverters_mvar,
        [w.q_inverters_mvar if w.converged else np.nan for w in bought],
        atol=0.02,
    )


@pytest.mark.parametrize("pv, q", [(0.0, 9.0), (15.0, 3.0), (15.0, 6.0), (15.0, 1.0)])
def test_a_reactor_absorbs_what_a_long_cable_feeds_and_the_converters_leave(pv, q):
    camp = _campus((_comp("SR1", "shunt_reactor", q),), True)
    req = ReactiveRequirement(1.0, "c", "code")
    hours = [
        rows(
            hour={"DC_LOAD": -mw, "BESS1": 0.0, "PV1": pv, "GEN1": 0.0},
            status={"BESS1": 0, "PV1": int(pv > 0), "GEN1": 0},
            period=2030,
            h=h,
        )
        for h, mw in enumerate((0.0, 0.5, 1.0))
    ]
    got = solve_hours(camp, pd.concat(hours, ignore_index=True), req)
    want = [reactive_need(camp, h, req, residual=False) for h in hours]
    # more than the converters alone: the reactor is in
    assert all(
        abs(w.q0_mvar - w.q_final_mvar) > abs(w.q_inverters_mvar) + 0.5 for w in want
    )
    np.testing.assert_allclose(
        got.q_own_mvar, [w.q_final_mvar for w in want], atol=1e-4
    )
    bought = [reactive_need(camp, h, req).q_comp_mvar for h in hours]
    np.testing.assert_allclose(got.q_comp_mvar, bought, atol=0.02)


def test_every_hour_at_once_is_the_studys_own_load_flow_in_every_case():
    camp, hours = _campus((BANK,), True), _hours()
    got = solve_hours(
        camp, pd.concat(hours, ignore_index=True), ReactiveRequirement(5.0, "c", "code")
    )
    names = list(camp.net.trafo["name"])
    for i, h in enumerate(hours):
        cases = solve_cases(camp, h)
        assert set(cases) == set(got.loading) == {"intact", "N-1:TR1", "N-1:TR2"}
        flow = cases["intact"]
        if flow.converged:
            assert got.p_mw[i] == pytest.approx(flow.pcc_p_mw, abs=1e-6)
            assert got.losses_mw[i] == pytest.approx(flow.losses_mw, abs=1e-6)
        for case, flow in cases.items():
            assert flow.converged == (not np.isnan(got.highest_pu[case][0][i]))
            if not flow.converged:
                continue
            vm = flow.bus.set_index("bus")["vm_pu"]
            assert got.highest_pu[case][1][i] == pytest.approx(
                vm[["MV1", "MV2"]].max(), abs=1e-7
            )
            assert got.lowest_pu[case][1][i] == pytest.approx(
                vm[["MV1", "MV2"]].min(), abs=1e-7
            )
            s = flow.trafo.set_index("trafo")["s_mva"].reindex(names).dropna()
            tail = [x[i] for x in got.loading[case]][1 + len(s) :]
            want = list(s) + ([s.sum()] if case == "intact" else [])
            np.testing.assert_allclose(tail, want, atol=1e-5)


def test_a_unit_that_is_off_does_nothing_whatever_mw_its_row_still_has():
    camp, (on, *_) = _campus((), False), _hours(1)
    off = on.copy()
    off.loc[off["unit_id"] == "GEN1", ["p_mw", "status"]] = [9.0, 0]
    req = ReactiveRequirement(1.0, "c", "code")
    got = solve_hours(camp, off, req)
    want = solve_cases(camp, off)["intact"]
    assert got.p_mw[0] == pytest.approx(want.pcc_p_mw, abs=1e-6)
    assert got.q0_mvar[0] == pytest.approx(want.pcc_q_mvar, abs=1e-5)


def test_a_site_with_every_unit_at_the_connection_point_has_its_hours_too():
    spec = _spec()
    c = spec["campus"]
    c["buses"], c["cables"], c["transformers"] = {}, {}, {}
    for u in c["units"].values():
        u["bus"] = "PCC"
    camp, hours = build_campus(spec), _hours(6)
    req = ReactiveRequirement(3.0, "c", "code")
    got = solve_hours(camp, pd.concat(hours, ignore_index=True), req)
    want = [reactive_need(camp, h, req) for h in hours]
    np.testing.assert_allclose(got.q0_mvar, [w.q0_mvar for w in want], atol=1e-6)
    np.testing.assert_allclose(
        got.q_comp_mvar, [w.q_comp_mvar for w in want], atol=0.02
    )
    flows = [solve_cases(camp, h)["intact"] for h in hours]
    np.testing.assert_allclose(got.p_mw, [f.pcc_p_mw for f in flows], atol=1e-6)
    assert got.unsolved["correction"].any() == any(not w.converged for w in want)
    profile = load_grid_code(cs.DEFAULT_PROFILE)
    worst = worst_hours(got, req, profile, 50.0, 1)
    assert int(np.argmax(got.q0_mvar)) in set(worst["hour"])


def test_the_hour_with_the_most_mvar_from_the_converters_is_picked():
    hours = _hours()
    req = ReactiveRequirement(1.0, "c", "code")
    got = solve_hours(_campus(), pd.concat(hours, ignore_index=True), req)
    most = int(np.nanargmax(np.abs(got.q_inverters_mvar)))
    worst = worst_hours(got, req, load_grid_code(cs.DEFAULT_PROFILE), 50.0, 1)
    said = worst.set_index("hour")["reasons"]
    assert INVERTERS in said[most]


def _found(**told):
    """Three hours by hand; the first is the worst in everything that ``told`` does not say."""
    flat = np.array([1.0, 0.0, 0.0])
    known = {
        "at": pd.DataFrame({"period": 2030, "hour": [0, 1, 2]}),
        "need_mw": flat,
        "p_mw": np.array([10.0, 90.0, 50.0]),
        "q0_mvar": np.array([40.0, 15.0, 5.0]),
        "q_own_mvar": np.array([18.0, 15.0, 5.0]),
        "q_inverters_mvar": np.array([22.0, 0.0, 0.0]),
        "q_comp_mvar": np.zeros(3),
        "losses_mw": flat,
        "highest_pu": {"intact": [1 + flat / 10]},
        "lowest_pu": {"intact": [1 - flat / 10]},
        "loading": {"intact": [flat]},
    }
    return CampusHours(**{**known, **told})


def _reasons(hours, code):
    worst = worst_hours(hours, ReactiveRequirement(20.0, "c", "code"), code, 100.0, 1)
    return worst.set_index("hour")["reasons"].to_dict()


def test_the_hour_with_the_lowest_voltage_is_picked_in_each_case():
    low = {
        "intact": [np.array([0.99, 0.95, 0.99])],
        "N-1:T1": [np.array([0.98, 0.98, 0.93])],
    }
    high = {case: [np.array([1.1, 1.0, 1.0])] for case in low}
    flat = {case: [np.array([1.0, 0.0, 0.0])] for case in low}
    got = _reasons(_found(lowest_pu=low, highest_pu=high, loading=flat), {})
    assert got[1] == [LOW] and got[2] == [LOW] and LOW not in got[0]


def test_the_hour_furthest_outside_the_band_after_correction_is_picked():
    """
    The band narrows with the MW: +-19 Mvar at 10 MW, +-11 at 90 MW. Hour 0
    is furthest outside before the converters act (40 Mvar) and inside after (18). Hour
    1 stays at 15 Mvar, 4 outside, while the flat limit of 20 holds.
    """
    band = {"q_capability_pq": {"points": [[0.0, -0.2, 0.2], [1.0, -0.1, 0.1]]}}
    assert 1 not in _reasons(_found(), {})
    assert _reasons(_found(), band)[1] == [DRAW]


def test_an_hour_without_a_row_for_a_unit_is_refused():
    hours = pd.concat(_hours(2), ignore_index=True)
    gone = hours[(hours["unit_id"] != "PV1") | (hours["hour"] == 0)]
    with pytest.raises(ContractError, match=r"without a row for .*PV1"):
        solve_hours(_campus(), gone, ReactiveRequirement(1.0, "c", "code"))


def _run(path, spec, hours, selected=None):
    """A prepared and ranked run of these hours; ``selected`` replaces the ranking."""
    path.mkdir()
    hourly = pd.concat(hours, ignore_index=True)
    pcc = -hourly.groupby(["period", "hour"])["p_mw"].sum()
    hourly.to_csv(path / HOURLY_CSV, index=False)
    pcc.rename("import_mw").reset_index().assign(weight=1.0).to_csv(
        path / PCC_CSV, index=False
    )
    (path / cs.CAMPUS_YAML).write_text(yaml.safe_dump(spec))
    gone = {"network_path": str(path / "gone.nc"), "network_sha256": ""}
    (path / cs.CAMPUS_MANIFEST).write_text(json.dumps(gone))
    cs.rank_campus(path)
    if selected is not None:
        cs._write_selection(path, selected)
    return path


PF = {"pf_min_lagging": 0.97, "pf_min_leading": 0.99}
BAND = {"q_capability_pq": 0.3}


@pytest.mark.parametrize(
    "cable, comp, code",
    [
        (False, (), {}),
        (True, (), PF),
        (False, (), BAND),
        (True, (STEPS, REACTOR), {}),
        (False, (STEPS, REACTOR), PF),
        (True, (STEPS, REACTOR), BAND),
    ],
)
def test_the_verdicts_hold_for_every_hour(tmp_path, monkeypatch, cable, comp, code):
    """
    The study of the hours it picked says what the study of all hours says: every status, value, limit and
    worst hour, the transformer and the compensation sizes.
    """
    profile = dict(load_grid_code(cs.DEFAULT_PROFILE))
    said = {"clause": "c", "source": "assumed"}
    for key, x in code.items():
        profile[key] = (
            {**said, "value": x}
            if key != "q_capability_pq"
            else {**said, "points": [(-1.0, -x, x), (0.0, -0.05, 0.05), (1.2, -x, x)]}
        )
    monkeypatch.setattr(cs, "load_grid_code", lambda *a, **k: profile)
    hours = [h.assign(period=p) for p in (2030, 2035) for h in _hours(60)]
    if cable:  # with this cable the campus has no solution at some hours of much load
        hours = [h for h in hours if h["p_mw"].sum() > -22]
    spec = _spec(comp, cable, pf=0.93)
    every = pd.DataFrame(
        [(h["period"].iloc[0], h["hour"].iloc[0], ["all"]) for h in hours],
        columns=["period", "hour", "reasons"],
    )
    picked = cs.size_campus(_run(tmp_path / "picked", spec, hours))
    full = cs.size_campus(_run(tmp_path / "full", spec, hours, every))
    n = len(cs.selected_hours(tmp_path / "picked"))
    assert n < 0.6 * len(hours) and len(cs.selected_hours(tmp_path / "full")) == len(
        hours
    )
    assert picked["requirement"]["hours_total"] == len(hours)
    assert picked["requirement"]["hours_checked"] == n
    assert picked["requirement"]["hours_rule"] == cs.WORST_HOURS_RULE
    for out in (
        picked,
        full,
    ):  # how many of the hours it checked had too little MW for a power factor
        out["compliance"]["detail"] = out["compliance"]["detail"].str.replace(
            r"\d+ hour\(s\) with", "hours with", regex=True
        )
        # and how many hours there were beside one without a solution
        out["compensation"] = out["compensation"].replace(
            r"of \d+ hours", "of the hours", regex=True
        )
    for table in ("compliance", "transformers", "compensation"):
        pd.testing.assert_frame_equal(picked[table], full[table], atol=1e-6)


def test_the_worst_reactive_hour_is_found_though_no_mw_criterion_names_it(tmp_path):
    """
    40 MW in hours 0 to 2 and 39 MW in the others, power factor 0.8. The battery of 31 MVA covers the need, but
    at hour 10 it discharges 30 MW and has 7.8 Mvar left. A second battery discharges less and longer, so that
    hour 10 is not the hour of any extreme MW.
    """
    spec = _spec(pf=0.8)
    units = spec["campus"]["units"]
    units["BESS1"]["p_mw"]["value"], units["BESS1"]["s_mva"]["value"] = 30.0, 31.0
    hours = []
    for h in range(24):
        p = {"DC_LOAD": -40.0 if h < 3 else -39.0, "PV1": 0.0, "GEN1": 0.0}
        p["BESS1"] = {10: 30.0}.get(h, 0.0)
        hours.append(rows(hour=p, status={"GEN1": 0}, period=2030, h=h))
    every_mw = pd.DataFrame(
        [(2030, h, ["max_import_mw"]) for h in range(3)],
        columns=["period", "hour", "reasons"],
    )
    run = _run(tmp_path / "run", spec, hours, every_mw)
    out = cs.size_campus(run)
    assert DRAW in cs.selected_hours(run).set_index("hour").at[10, "reasons"]
    need = out["compensation"].set_index("direction").loc["capacitive"]
    assert need["worst_hour"] == 10 and need["required_mvar"] > 4.0


def test_an_hour_without_a_solution_is_picked_so_the_study_says_so(tmp_path):
    hours = [rows(hour={**HOUR, "DC_LOAD": -40.0}, period=2030, h=h) for h in range(6)]
    hours[4] = rows(hour={**HOUR, "DC_LOAD": -900.0}, period=2030, h=4)
    ranked = pd.DataFrame(
        [(2030, 0, ["max_import_mw"])], columns=["period", "hour", "reasons"]
    )
    run = _run(tmp_path / "run", _spec(), hours, ranked)
    out = cs.size_campus(run)["compliance"].set_index("check")
    assert cs.selected_hours(run).set_index("hour").at[4, "reasons"] == [NO_SOLUTION]
    assert json.loads((run / cs.REQUIREMENT_JSON).read_text())["hours_unsolved"] == 1
    assert out.at["pcc_reactive", "status_with_measures"] != "pass"
    assert out.at["transformer_loading", "status_as_is"] != "pass"


def test_sizing_again_with_another_limit_forgets_the_hours_of_the_first(tmp_path):
    run = _run(tmp_path / "run", _spec(), _hours())
    ranked = cs.selected_hours(run)
    cs.size_campus(run, pf=0.9)
    first = cs.selected_hours(run)
    cs.size_campus(run, pf=0.99)
    cs.size_campus(run, pf=0.9)
    pd.testing.assert_frame_equal(cs.selected_hours(run), first)
    mw = {(r.period, r.hour) for r in ranked.itertuples()}
    assert mw < {(r.period, r.hour) for r in first.itertuples()}


def test_of_many_hours_without_a_solution_a_few_are_picked_and_all_are_counted(
    tmp_path,
):
    hours = [
        rows(hour={**HOUR, "DC_LOAD": -900.0 - h}, period=2030, h=h) for h in range(12)
    ]
    hours += [rows(hour=HOUR, period=2030, h=12)]
    run = _run(
        tmp_path / "run",
        _spec(),
        hours,
        pd.DataFrame([(2030, 12, ["x"])], columns=["period", "hour", "reasons"]),
    )
    out = cs.size_campus(run)
    assert set(cs.selected_hours(run)["hour"]) == {9, 10, 11, 12}
    assert out["requirement"]["hours_unsolved"] == 12
