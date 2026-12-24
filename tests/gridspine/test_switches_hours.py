"""
Every hour at once (``campus_hours``) for a campus with switches: the figures
of each hour are those of the study's own load flow of that hour.
"""

import copy
import math

import numpy as np
import pandas as pd
import pytest

from gridspine.drivers import campus_study as cs
from gridspine.ingest.campus import build_campus
from gridspine.static.campus_flow import solve_cases
from gridspine.static.campus_hours import LOADING, NO_SOLUTION, solve_hours
from gridspine.static.campus_reactive import ReactiveRequirement, reactive_need
from gridspine.static.switches import CLOSED
from tests.gridspine.test_campus import t
from tests.gridspine.test_switches_campus import transfer_campus, two_bars
from tests.gridspine.test_switches_flow import mill
from tests.gridspine.test_switches_study import SIZE, rated, run_dir


def equipped(spec):
    """With a STATCOM and a stepped capacitor on every board."""
    comp = []
    for b in [b for b in spec["campus"]["buses"] if b != spec["campus"]["pcc"]["bus"]]:
        bank = {"kind": "capacitor_bank", "q_mvar": t(0.6), "steps": 2}
        comp.append({"name": f"S_{b}", "kind": "statcom", "bus": b, "q_mvar": t(0.4)})
        comp.append({"name": f"C_{b}", "bus": b, **bank})
    spec["campus"]["compensation"] = comp
    return spec


def closed_coupler(spec):
    spec["campus"]["switches"]["BC"]["normal_position"] = "closed"
    return spec


def at_the_connection(spec):
    """The coupler joins the connection point to a board at its own voltage."""
    spec = copy.deepcopy(spec)
    c = spec["campus"]
    c["buses"]["YARD"] = {"vn_kv": c["pcc"]["vn_kv"]}
    c["switches"]["YARD-SW"] = {
        "kind": "bus_coupler",
        "from_bus": c["pcc"]["bus"],
        "to_bus": "YARD",
        "normal_position": "closed",
    }
    c["units"]["WORKSHOP"] = {
        "kind": "load",
        "bus": "YARD",
        "p_mw": t(1.0),
        "pf": t(0.9),
    }
    return spec


SITES = {
    "pumps on A": lambda: mill("A"),
    "pumps on B": lambda: mill("B"),
    "pumps on neither": lambda: mill("open"),
    "coupler closed": lambda: closed_coupler(mill("A")),
    "board A without supply": lambda: mill("B", transformers=("TB",)),
    "board B without supply": lambda: mill("A", transformers=("TA",)),
    "a load at the connection": lambda: at_the_connection(mill("A")),
    "banks on every board": lambda: equipped(mill("open")),
    "banks where A has no supply": lambda: equipped(mill("B", transformers=("TB",))),
    "converters, coupler open": two_bars,
    "converters, coupler closed": lambda: two_bars(normal_position="closed"),
    "converters, load on neither": lambda: transfer_campus("open"),
}


def table(campus, n=16):
    """Hours of every mix, some units off or at zero; load boards at zero now and then."""
    r = np.random.default_rng(5)
    rows = []
    for h in range(n):
        for uid, u in campus.units.iterrows():
            full = float(u["p_mw"])
            p = -r.uniform(0, full) if u["kind"] == "load" else r.uniform(0, full)
            if h and r.random() < 0.4:
                p = 0.0
            on = int(p != 0 or r.random() < 0.5)
            rows.append(
                {"unit_id": uid, "period": 2030, "hour": h, "p_mw": p, "status": on}
            )
    return pd.DataFrame(rows)


def close(got, want, atol=1e-5):
    np.testing.assert_allclose(got, want, atol=atol)


@pytest.mark.parametrize("site", SITES)
def test_every_hour_at_once_is_the_studys_own_load_flow_with_switches(site):
    campus = build_campus(rated(SITES[site]()), SIZE)
    hourly = table(campus)
    net, req = campus.net, ReactiveRequirement(0.5, "c", "code")
    got = solve_hours(campus, hourly, req)
    each = [rows for _, rows in hourly.groupby("hour")]
    study = [solve_cases(campus, rows) for rows in each]
    cut = np.array([bool(f["intact"].no_supply) for f in study])
    assert got.without_supply.tolist() == cut.tolist()
    assert not any(x.any() for x in got.unsolved.values())
    assert not cut.all()
    pcc = str(net.bus.at[int(net.ext_grid["bus"].iloc[0]), "name"])
    kv = dict(zip(net.bus["name"], net.bus["vn_kv"]))
    contacts = 0
    for case in study[0]:
        flows = [f[case] for f in study]
        assert [bool(f.no_supply) for f in flows] == cut.tolist()
        boards = [
            f.bus[f.bus["bus"] != pcc]["vm_pu"].dropna().to_numpy() for f in flows
        ]
        inside_max = np.max(got.highest_pu[case], axis=0)
        inside_min = np.min(got.lowest_pu[case], axis=0)
        at_pcc = [f.bus.set_index("bus")["vm_pu"].get(pcc, math.nan) for f in flows]
        close(got.highest_pu[case][0], at_pcc)
        for i in np.flatnonzero(~cut):
            close(inside_max[i], max([*boards[i], at_pcc[i]]))
            close(inside_min[i], min([*boards[i], at_pcc[i]]))
        found = [np.asarray(x) for x in got.loading[case]]

        def among(want):
            return any(np.allclose(x, want, atol=1e-6, equal_nan=True) for x in found)

        assert len({len(x) for x in found}) == 1
        for name in net.trafo["name"]:
            mva = [
                f.trafo.set_index("trafo")["s_mva"].get(name, math.nan) for f in flows
            ]
            if np.nanmax(mva, initial=0) > 0:
                assert among(mva), (case, name)
        base = got.p_mw * 0 + float(net.sn_mva)
        for _, sw in net.switch.iterrows():
            rows = [
                f.switch.set_index("contact").loc[sw["name"]] if len(f.switch) else None
                for f in flows
            ]
            if any(r is not None and r["state"] == CLOSED for r in rows):
                volt = kv[net.bus.at[sw["bus"], "name"]]
                ka = np.array([math.nan if r is None else r["i_ka"] for r in rows])
                assert among(ka * math.sqrt(3) * volt / base), (case, sw["name"])
                contacts += 1
    needs = [reactive_need(campus, rows, req) for rows in each]
    own = [reactive_need(campus, rows, req, residual=False) for rows in each]
    close(got.q0_mvar, [w.q0_mvar for w in needs])
    close(got.q_own_mvar, [w.q_final_mvar for w in own], 1e-4)
    close(
        got.q_comp_mvar,
        [w.q_comp_mvar if w.converged else math.nan for w in needs],
        0.02,
    )
    expected = {
        "pumps on A",
        "pumps on B",
        "coupler closed",
        "a load at the connection",
    }
    assert contacts > 0 or site not in expected


def test_the_worst_hour_of_a_switch_is_checked_though_nothing_else_names_it(tmp_path):
    """The pumps are at their most at hour 5, while the mill as a whole does little."""
    hours = {
        h: {"PRESS": 6.0 - h / 10, "DRYER": 4.0 - h / 10, "PUMPS": 1.0}
        for h in range(9)
    }
    hours[5] = {"PRESS": 2.0, "DRYER": 2.0, "PUMPS": 3.0}
    run = run_dir(tmp_path, rated(mill("A")), hours)
    ranked = cs.rank_campus(run, k=1)
    assert 5 not in set(ranked["hour"])
    out = cs.size_campus(run, k=1)
    at = cs.selected_hours(run).set_index("hour")["reasons"]
    assert LOADING in at[5]
    row = out["compliance"].set_index("check").loc["switch_loading"]
    assert (row["status_as_is"], row["worst_hour"]) == ("pass", 5)


def test_hours_without_supply_are_counted_apart_and_stay_named(tmp_path):
    """The pump board hangs on nothing. Its pumps ask for power in 3 of 6 hours."""
    hours = {h: {"PUMPS": 0.5 * h if h in (2, 3, 4) else 0.0} for h in range(6)}
    run = run_dir(tmp_path, rated(mill("open")), hours)
    cs.rank_campus(run, k=1)
    out = cs.size_campus(run, k=1)
    req = out["requirement"]
    assert (req["hours_total"], req["hours_unsolved"], req["hours_no_supply"]) == (
        6,
        0,
        3,
    )
    at = cs.selected_hours(run).set_index("hour")["reasons"]
    assert "max_no_supply_mw" in at[4]
    assert not any(NO_SOLUTION in x for x in at)
    row = out["compliance"].set_index("check").loc["campus_voltage"]
    assert (row["status_as_is"], row["worst_hour"]) == ("fail", 4)
    assert "“PUMPS” at bus “PUMP_BOARD”" in row["detail"]
