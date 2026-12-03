"""
GC-01f slice 7: the load-flow reports with a series capacitor. pandapower's
runpp keeps the capacitor's -jXc, so the cable currents carry it; the
reports must not drop the capacitor's own row.
"""

import copy
import math

import pandapower as pp
import pandas as pd
import pytest

from gridspine.ingest.campus import build_campus
from gridspine.static import series_caps as SC
from gridspine.static.campus_flow import (
    SERIES_CAP_COLUMNS,
    SERIES_CAP_NOT_EVALUATED,
    _solve,
    series_cap_flow,
)
from tests.gridspine.test_campus import campus_spec, t
from tests.gridspine.test_campus_series_capacitors import cap_spec

#: Large enough that the cable current moves well past the tolerance.
XC_OHM = 4.0


def _as_line(net):
    """
    The same net with the capacitor written by hand as a 1 km line of
    r = 0, x = -Xc, no charging: the equivalent GK A2 E4 names.
    """
    eq = copy.deepcopy(net)
    (i,) = eq.impedance.index
    a, b = int(eq.impedance.at[i, "from_bus"]), int(eq.impedance.at[i, "to_bus"])
    eq.impedance.drop(index=i, inplace=True)
    pp.create_line_from_parameters(
        eq,
        a,
        b,
        length_km=1.0,
        r_ohm_per_km=0.0,
        x_ohm_per_km=-XC_OHM,
        c_nf_per_km=0.0,
        max_i_ka=1.0,
        name="SC1_EQ",
    )
    return eq


def _cb1(net):
    flow = _solve(net)
    assert flow.converged
    return float(flow.line.set_index("cable").at["CB1", "i_ka"])


def test_the_cable_current_carries_the_capacitor_as_a_negative_reactance():
    net = build_campus(cap_spec(xc_ohm=t(XC_OHM, "datasheet"))).net
    got, ref = _cb1(net), _cb1(_as_line(net))
    assert got == pytest.approx(ref, abs=1e-6)
    # the capacitor is not a no-op here: the same campus without it gives CB1 another current
    assert abs(_cb1(build_campus(campus_spec()).net) - got) > 1e-4


# --- the capacitor's own row (GK A2 Q-7d (a), F1-F4) ---------------------------


def _solved(spec):
    net = build_campus(spec).net
    pp.runpp(net)
    return net


def test_a_capacitor_reports_its_own_current_never_judged():
    net = _solved(cap_spec(xc_ohm=t(XC_OHM, "datasheet")))
    flow = series_cap_flow(net)
    assert list(flow.columns) == list(SERIES_CAP_COLUMNS)
    (row,) = flow.to_dict("records")
    res = net.res_impedance.iloc[0]
    assert row["series_cap"] == "SC1" and row["state"] == "in_service"
    assert row["i_ka"] == pytest.approx(max(res["i_from_ka"], res["i_to_ka"]), abs=1e-9)
    # radial: the cable CB1 starts at the capacitor's far bus, so its from-end carries the same current
    cb1 = net.res_line.loc[net.line.index[net.line["name"] == "CB1"][0]]
    assert row["i_ka"] == pytest.approx(cb1["i_from_ka"], abs=1e-9)
    assert row["i_ka"] > 0.1
    assert math.isnan(row["loading_pct"])
    assert row["flag"] == SERIES_CAP_NOT_EVALUATED


def test_a_bypassed_capacitor_says_so_and_carries_about_nothing():
    net = build_campus(cap_spec(xc_ohm=t(XC_OHM, "datasheet"))).net
    SC.bypass(net, net.impedance.index[0])
    pp.runpp(net)
    (row,) = series_cap_flow(net).to_dict("records")
    assert row["state"] == "bypassed" and row["flag"].startswith("bypassed")
    assert row["i_ka"] == pytest.approx(0.0, abs=1e-9)
    assert math.isnan(row["loading_pct"])


def test_an_out_of_service_capacitor_is_listed_as_such_never_as_0_a():
    net = build_campus(cap_spec(xc_ohm=t(XC_OHM, "datasheet"))).net
    net.impedance["in_service"] = False
    pp.runpp(net)
    (row,) = series_cap_flow(net).to_dict("records")
    assert (row["state"], row["flag"]) == ("out_of_service", "out_of_service")
    assert math.isnan(row["i_ka"]) and math.isnan(row["loading_pct"])


def test_the_hour_flow_carries_the_frame_and_none_without_a_capacitor():
    assert list(_solve(build_campus(cap_spec()).net).series_cap["series_cap"]) == [
        "SC1"
    ]
    empty = _solve(build_campus(campus_spec()).net).series_cap
    assert empty.empty and list(empty.columns) == list(SERIES_CAP_COLUMNS)


# --- the campus study writes it per hour and case (F3, F4) -----------------------


def _sized_run(tmp_path, with_cap):
    from gridspine.drivers.campus_study import (
        draft_from_project,
        prepare_campus,
        rank_campus,
        size_campus,
    )
    from tests.gridspine.test_campus_hourly import solved_hub

    nc = tmp_path / "n.nc"
    solved_hub(periods=[2030, 2040]).export_to_netcdf(str(nc))
    spec = draft_from_project(nc).spec
    c = spec["campus"]
    c["buses"]["MV2"] = {"vn_kv": 20.0}
    start = "MV"
    if with_cap:
        c["buses"]["MVC"] = {"vn_kv": 20.0}
        c["series_capacitors"] = {
            "SC1": {"from_bus": "MV", "to_bus": "MVC", "xc_ohm": t(XC_OHM, "datasheet")}
        }
        start = "MVC"
    # no charging, so the cable carries the capacitor's current at both ends
    c["cables"] = {
        "CB1": {
            "from_bus": start,
            "to_bus": "MV2",
            "length_km": t(1.5),
            "r_ohm_per_km": t(0.125),
            "x_ohm_per_km": t(0.11),
            "c_nf_per_km": t(0.0),
            "max_i_ka": t(0.4),
            "parallel": 3,
        }
    }
    c["units"]["DC_LOAD"]["bus"] = "MV2"
    run = tmp_path / "run"
    prepare_campus(run, spec, nc)
    rank_campus(run, k=1)
    size_campus(run)
    return run


def test_the_study_writes_one_cap_row_per_cable_row_hour_and_case(tmp_path):
    from gridspine.drivers.campus_study import LF_LINE_CSV, LF_SERIES_CAP_CSV

    run = _sized_run(tmp_path, with_cap=True)
    lines = pd.read_csv(run / LF_LINE_CSV)
    caps = pd.read_csv(run / LF_SERIES_CAP_CSV)
    assert list(caps.columns) == ["period", "hour", "case", *SERIES_CAP_COLUMNS]
    key = ["period", "hour", "case"]
    both = lines.merge(caps, on=key, validate="one_to_one", suffixes=("_cable", "_cap"))
    assert len(both) == len(lines) == len(caps) > 1
    assert (both["i_ka_cap"] - both["i_ka_cable"]).abs().max() < 1e-9
    assert (caps["state"] == "in_service").all() and caps["loading_pct"].isna().all()
    assert (caps["flag"] == SERIES_CAP_NOT_EVALUATED).all()


def test_a_study_without_a_capacitor_writes_no_cap_file_and_clears_a_stale_one(
    tmp_path,
):
    from gridspine.drivers.campus_study import LF_SERIES_CAP_CSV, size_campus

    run = _sized_run(tmp_path, with_cap=False)
    assert not (run / LF_SERIES_CAP_CSV).exists()
    (run / LF_SERIES_CAP_CSV).write_text("stale\n")
    size_campus(run)
    assert not (run / LF_SERIES_CAP_CSV).exists()


# --- run_lf's branch loading (GK A2 Q-7c (a), E3) -------------------------------


def test_run_lf_lists_the_capacitor_as_not_evaluated_and_the_csv_keeps_it(tmp_path):
    from gridspine.static.loadflow import run_lf

    net = build_campus(cap_spec(xc_ohm=t(XC_OHM, "datasheet"))).net
    lf = run_lf(net)
    bl = lf.branch_loading
    (cap_idx,) = net.impedance.index
    s = f"S_{cap_idx:02d}"
    assert list(bl.index)[-1] == s
    assert math.isnan(bl.at[s, "loading_percent"])
    assert bl.at[s, "flag"] == SC.NOT_EVALUATED
    assert bl.drop(index=s)["flag"].isna().all()
    assert (bl.drop(index=s)["loading_percent"] > 0).all()
    # the reader that exists (planning.py writes it as lf_branch.csv): NaN stays NaN, never 0, flag kept
    bl.to_csv(tmp_path / "lf_branch.csv")
    back = pd.read_csv(tmp_path / "lf_branch.csv", index_col="branch")
    assert (
        math.isnan(back.at[s, "loading_percent"])
        and back.at[s, "flag"] == SC.NOT_EVALUATED
    )


def test_run_lf_without_a_capacitor_keeps_its_frame():
    from gridspine.static.loadflow import run_lf

    bl = run_lf(build_campus(campus_spec()).net).branch_loading
    assert list(bl.columns) == ["loading_percent"]
    assert not any(str(i).startswith("S_") for i in bl.index)
