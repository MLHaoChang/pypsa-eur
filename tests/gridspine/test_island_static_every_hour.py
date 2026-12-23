# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E9-01, part 3: the island load flow, fault levels, relays and earth reference at every hour of a study.

The hand case of the engine check (``repro/e9/handcases.py``, ``island_hours``): 24 hours whose worst ones no
ranked quantity picks. At hour 9 the site imports 18 MW and the battery has 10 MW of headroom, so the island
cannot form. At hours 18 and 19 the genset stands, and the battery's fault current alone does not reach the
relay's pickup."""

from __future__ import annotations

import json
import math

import pandas as pd
import pytest
import yaml

from gridspine.drivers import campus_study as cs
from gridspine.schema.island import ISLAND_HOURLY_CSV, ISLAND_UNIT_HOURLY_CSV
from gridspine.static import every_hour, parallel
from gridspine.static import island_hours as IH
from tests.gridspine.test_island_schema import (
    genset,
    gfm_bess,
    limits,
    requirements,
    t,
    ups,
)

HOURS = 24


def _spec():
    def unit(kind, p, s, **kw):
        return {"kind": kind, "bus": "MV", "p_mw": t(p), "s_mva": t(s), **kw}

    def load(p, pf):
        return {"kind": "load", "bus": "FB", "p_mw": t(p), "pf": t(pf)}

    req = requirements()
    req.update(
        scenarios=["ups_bridged", "planned"],
        genset_redundancy_n=t(0),
        pickup_blocks=t([4.0, 4.0]),
        bridge_s=t(120.0),
        frequency_limits=limits(),
    )
    pcc = {"bus": "PCC", "vn_kv": 110.0, "vm_pu": t(1.0), "p_connection_mw": t(32.0)}
    pcc |= {"sk_max_mva": t(2000.0), "sk_min_mva": t(2000.0)}
    pcc |= {"rx_max": t(0.1), "rx_min": t(0.1)}
    trafo = {"hv_bus": "PCC", "lv_bus": "MV", "sn_mva": t(63.0), "vn_hv_kv": t(110.0)}
    trafo |= {"vn_lv_kv": t(20.0), "vk_percent": t(10.0), "vkr_percent": t(0.5)}
    trafo |= {"pfe_kw": t(20.0), "i0_percent": t(0.1)}
    cable = {"from_bus": "MV", "to_bus": "FB", "length_km": t(1.0)}
    cable |= {"r_ohm_per_km": t(0.125), "x_ohm_per_km": t(0.11), "c_nf_per_km": t(300.0)}
    gen = {"kind": "genset", "bus": "MV", "p_mw": t(10.0), "s_mva": t(12.5)}
    gen |= {"xd_pp": t(0.15), "rx_sc": t(0.07), "island": genset()}
    relay = {"name": "R1", "branch": "CB", "fault_bus": "FB", "timing": "time_delayed"}
    return {
        "campus": {
            "name": "H3",
            "f_hz": 50,
            "pcc": pcc,
            "buses": {"MV": {"vn_kv": 20.0}, "FB": {"vn_kv": 20.0}},
            "transformers": {"TR1": trafo},
            "cables": {"CB": {**cable, "max_i_ka": t(1.2)}},
            "units": {
                "BESS": unit(
                    "bess", 20.0, 22.0, k_sc=t(1.1), rx_sc=t(0.1), e_mwh=t(40.0), island=gfm_bess()
                ),
                "GEN": gen,
                "UPS": unit("ups", 8.0, 9.0, e_mwh=t(1.0), island={**ups(), "it_load": ["IT"]}),
                "IT": {**load(8.0, 0.99), "island": {"critical": True}},
                "PLANT": load(22.0, 0.95),
            },
            "relays": [{**relay, "i_pickup_ka": t(0.55, "datasheet")}],
            "island": req,
        }
    }


def _series():
    imports, headroom = [12.0] * HOURS, [20.0] * HOURS
    for h in (0, 1, 2):
        imports[h] = 23.0 + h / 10
    for h in (4, 5, 6):
        headroom[h], imports[h] = 4.0 + h / 10, 4.0
    headroom[9], imports[9] = 10.0, 18.0
    gen = [0.0 if h in (18, 19) else 5.0 for h in range(HOURS)]
    bess = [20.0 - x for x in headroom]
    plant = [-(imports[h] + gen[h] + bess[h] - 6.0) for h in range(HOURS)]
    p = {"BESS": bess, "GEN": gen, "UPS": [0.0] * HOURS, "IT": [-6.0] * HOURS, "PLANT": plant}
    return p, imports, headroom


@pytest.fixture
def run(tmp_path):
    run = tmp_path / "run"
    run.mkdir()
    (run / cs.CAMPUS_YAML).write_text(yaml.safe_dump(_spec(), sort_keys=False))
    (run / cs.CAMPUS_MANIFEST).write_text('{"period_weightings": {"2030": 10}}')
    p, imports, headroom = _series()
    pd.DataFrame(
        [
            {"unit_id": u, "period": 2030, "hour": h, "p_mw": x, "status": 1}
            for u, xs in p.items()
            for h, x in enumerate(xs)
        ]
    ).to_csv(run / cs.HOURLY_CSV, index=False)
    pd.DataFrame(
        {"period": 2030, "hour": range(HOURS), "weight": 1.0, "import_mw": imports}
    ).to_csv(run / cs.PCC_CSV, index=False)
    nan = math.nan
    cols = ("unit_id", "soc_start_mwh", "online", "headroom_up_mw", "headroom_down_mw", "p_ups_it_mw")
    units = [
        {"period": 2030, "hour": h, **dict(zip(cols, r))}
        for h in range(HOURS)
        for r in (
            ("BESS", 40.0, nan, headroom[h], 20.0 + p["BESS"][h], nan),
            ("GEN", nan, 0.0, 10.0 - p["GEN"][h], p["GEN"][h], nan),
            ("UPS", 0.1 if h == 15 else 1.0, nan, nan, nan, 6.0),
        )
    ]
    pd.DataFrame(units).to_csv(run / ISLAND_UNIT_HOURLY_CSV, index=False)
    rest = {"inertia_mws": 25.0, "k_mw_per_hz": 15.0, "critical_load_mw": 6.0}
    pd.DataFrame(
        [
            {"period": 2030, "hour": h, "scenario": sc, "dp_up_mw": x, "dp_down_mw": -x, **rest}
            for h, x in enumerate(imports)
            for sc in ("ups_bridged", "planned")
        ]
    ).to_csv(run / ISLAND_HOURLY_CSV, index=False)
    cs.rank_campus(run, k=3)
    return run


def test_no_ranked_quantity_picks_the_worst_hours(run):
    """
    What the whole file rests on: a choice of hours leaves out hour 9, and hour 15 with its empty UPS. Hours 18
    and 19 were left out too while the inertia counted a flag and not the genset units that run.
    """
    assert not {h for _, h in cs.island_hours(run)} & {9, 15}


def test_the_island_that_cannot_form_and_the_blind_relay_are_found(run):
    said = cs.island_static_campus(run)
    assert [x[:2] for x in said["not_viable_hours"]] == [[2030, "9"]]
    assert said["blind_relay_hours"] == [[2030, "18-19", "islanding", "R1"]]
    sc = pd.read_csv(run / "campus_island_sc.csv")
    low = sc[(sc["case"] == "islanding") & (sc["bus"] == "FB")].set_index("hours")["ikss_min_ka"]
    assert low.idxmin() == "18-19"
    checks = {c["check"]: c for c in said["checks"]}
    relays = checks["relays"]
    assert (relays["hours_failed"], relays["worst_hour"], relays["where"]) == (2, [2030, 18], ["islanding", "R1"])
    assert relays["worst_value"] == pytest.approx(low["18-19"] / (1.5 * 0.55), rel=1e-3)
    assert checks["island_forms"]["failing_hours"] == [[2030, "9"]]


def test_the_empty_ups_and_the_planned_islanding_are_found_by_the_frequency_check(run):
    """Both are judged at every hour since the frequency check is: hour 15 and hour 9."""
    said = cs.island_frequency_campus(run)
    assert [2030, 15] in said["bridge_failing_hours"]
    assert [2030, 9] in said["planned_infeasible_hours"]


def test_the_summary_says_how_many_hours_were_due_and_judged(run):
    said = cs.island_static_campus(run)
    assert every_hour.judged_every_hour(said)
    assert said["hours_total"] == said["hours_judged"] == HOURS
    assert said["not_judged_hours"] == []
    flow = pd.read_csv(run / "campus_island_flow.csv")
    assert flow["hour"].tolist() == list(range(HOURS))
    assert json.loads((run / cs.ISLAND_STATIC_SUMMARY_JSON).read_text()) == said


def _by_case(run, name):
    return pd.read_csv(run / cs.ISLAND_STATIC_CSV[name], dtype={"hours": str})


def test_every_hour_is_in_exactly_one_block_of_each_case_and_an_unjudged_one_in_none(run):
    hourly = pd.read_csv(run / cs.HOURLY_CSV)
    hourly[hourly["hour"] != 21].to_csv(run / cs.HOURLY_CSV, index=False)
    said = cs.island_static_campus(run)
    assert said["not_judged_hours"] == [[2030, 21, cs.NO_CAMPUS_ROW]]
    assert (said["hours_total"], said["hours_judged"]) == (HOURS, HOURS - 1)
    for name in ("sc", "relays", "relays_imax", "unbalanced", "earth"):
        table = _by_case(run, name)
        for case in IH.CASES:
            blocks = table[table["case"] == case]["hours"].unique()
            named = [h for text in blocks for h in IH.hours_of(text)]
            assert sorted(named) == [h for h in range(HOURS) if h != 21], (name, case)


def test_the_blocks_are_the_rows_of_every_hour_calculated_alone(run):
    cs.island_static_campus(run)
    campus = cs.load_run_campus(run)
    unit = cs._island_tables(run)[0]
    hourly, _ = cs.campus_tables(run)
    whole = IH.island_static_study(campus, hourly, [(2030, h) for h in range(HOURS)], unit)
    for h in range(HOURS):
        alone = IH.island_static_study(campus, hourly, [(2030, h)], unit)
        for name, cols in IH.TABLES:
            table = getattr(whole, name)
            if "hours" in cols:
                table = table[table["hours"].map(lambda t: h in IH.hours_of(t)).astype(bool)].assign(hours=str(h))
            else:
                table = table[table["hour"] == h]
            pd.testing.assert_frame_equal(table.reset_index(drop=True), getattr(alone, name), check_dtype=False)


@pytest.mark.parametrize(
    "table, unit, column, value",
    [
        ("hourly", "BESS", "p_mw", 3.0),
        ("hourly", "GEN", "p_mw", 0.0),
        ("hourly", "GEN", "status", 0),
        ("unit", "GEN", "online", 1.0),
    ],
)
def test_an_hour_that_differs_in_anything_the_check_reads_is_calculated_on_its_own(run, table, unit, column, value):
    campus = cs.load_run_campus(run)
    tables = {"hourly": cs.campus_tables(run)[0], "unit": cs._island_tables(run)[0]}
    # hour 11 is hour 10 but for the one cell
    if (table, column) == ("unit", "online"):
        for frame, col in ((tables["hourly"], "p_mw"), (tables["unit"], "online")):
            frame.loc[(frame["unit_id"] == "GEN") & frame["hour"].isin([10, 11]), col] = 0.0
    frame = tables[table]
    frame.loc[(frame["unit_id"] == unit) & (frame["hour"] == 11), column] = value
    both = IH.island_static_study(campus, tables["hourly"], [(2030, 10), (2030, 11)], tables["unit"])
    alone = IH.island_static_study(campus, tables["hourly"], [(2030, 11)], tables["unit"])
    pd.testing.assert_frame_equal(both.flow[both.flow["hour"] == 11].reset_index(drop=True), alone.flow)
    sc = both.sc[both.sc["hours"].map(lambda t: 11 in IH.hours_of(t))].assign(hours="11")
    pd.testing.assert_frame_equal(sc.reset_index(drop=True), alone.sc)


def test_a_stopped_check_leaves_the_earlier_results_as_they_were(run):
    cs.island_static_campus(run)
    before = {f.name: f.read_bytes() for f in run.iterdir()}
    pcc = pd.read_csv(run / cs.PCC_CSV)
    told = []
    with pytest.raises(parallel.Stopped):
        cs.island_static_campus(run, should_stop=lambda: len(told) >= 2, progress=lambda *x: told.append(x))
    assert {f.name: f.read_bytes() for f in run.iterdir()} == before and len(pcc) == HOURS
    assert 2 <= len(told) < HOURS


def _flow(**over):
    """Hand-made load flow tables: hour 0 holds, hour 1 has a low bus and a hot cable, hour 2 has no solution."""
    empty = {name: pd.DataFrame(columns=list(cols)) for name, cols in IH.TABLES}
    key = [{"period": 2030, "hour": h} for h in range(3)]
    empty["flow"] = pd.DataFrame(
        [{**k, "viable": v, "reason": r, "gate_ok": True} for k, v, r in zip(
            key, (True, False, False), (None, "voltage out of band at MV", "the island load flow did not converge"))],
        columns=list(IH.FLOW_COLUMNS))
    empty["flow_bus"] = pd.DataFrame(
        [{**key[0], "bus": "MV", "vm_pu": 0.95, "in_band": True}, {**key[1], "bus": "MV", "vm_pu": 0.88, "in_band": False}],
        columns=list(IH.FLOW_BUS_COLUMNS))
    empty["flow_branch"] = pd.DataFrame(
        [{**key[0], "kind": "cable", "branch": "CB", "loading_pct": 100.0},
         {**key[1], "kind": "cable", "branch": "CB", "loading_pct": 104.0}], columns=list(IH.FLOW_BRANCH_COLUMNS))
    return IH.IslandStatic(**{**empty, **over})


def test_voltage_and_loading_have_a_row_each_and_an_hour_without_a_solution_has_no_verdict_there():
    said = IH.summary(_flow(), [(2030, h) for h in range(3)])
    checks = {c["check"]: c for c in said["checks"]}
    assert set(checks) == {"island_forms", "flow_gate", "voltage", "loading"}      # nothing to say of the relays
    assert checks["island_forms"]["failing_hours"] == [[2030, "1-2"]]
    for name, value, where in (("voltage", 0.02, ["MV", 0.88]), ("loading", 104.0, ["cable", "CB"])):
        c = checks[name]
        assert (c["hours_failed"], c["hours_without_verdict"], c["worst_hour"]) == (1, 1, [2030, 1]), name
        assert c["worst_value"] == pytest.approx(value) and c["where"] == where
    assert every_hour.judged_every_hour(said)          # hour 2 has its verdict: the island cannot form


def test_a_blind_relay_is_not_hidden_by_another_relays_lower_figure_or_missing_verdict():
    """RE1 cannot be determined at any hour; RE2 is blind at hour 1 only, by little."""
    def row(relay, hours, ka, verdict):
        return {"period": 2030, "hours": hours, "case": "islanding", "relay": relay, "relay_e_ka": ka,
                "sensitivity": 1.5, "i_pickup_e_ka": 0.2, "verdict": verdict}

    table = pd.DataFrame(
        [row("RE1", "0-2", 0.0, IH.NOT_DETERMINABLE), row("RE2", "0, 2", 0.9, IH.SEQ.SEES_E),
         row("RE2", "1", 0.27, IH.SEQ.BLIND_E)], columns=list(IH.EARTH_RELAY_COLUMNS))
    said = IH.summary(_flow(earth_relays=table), [(2030, h) for h in range(3)])
    found = next(c for c in said["checks"] if c["check"] == "earth_relays")
    assert (found["hours_failed"], found["hours_without_verdict"]) == (1, 2)
    assert found["worst_hour"] == [2030, 1] and found["where"] == ["islanding", "RE2"]
    assert found["worst_value"] == pytest.approx(0.9)
    assert said["not_determinable_hours"] == [[2030, "0-2", "islanding", "RE1"]]


@pytest.mark.parametrize("hours", [[3], [0, 1, 2], [0, 2, 3, 9, 10]])
def test_the_ranges_read_back_as_their_hours(hours):
    assert IH.hours_of(IH.hour_ranges(hours)) == hours


def test_the_inertia_ranking_counts_the_genset_units_that_run(run):
    """The genset of 10 MW stands at hours 18 and 19; the plan marks it as never always running."""
    metrics = pd.read_csv(run / cs.METRICS_CSV).set_index("hour")["island_inertia_short_mws"]
    v = _spec()["campus"]["units"]["GEN"]["island"]
    stands = v["H_s"]["value"] / v["cos_phi_r"]["value"] * 10.0
    assert metrics[metrics > 0].to_dict() == {18: pytest.approx(stands), 19: pytest.approx(stands)}
    chosen = cs.selected_hours(run).set_index("hour")["reasons"]
    assert {h for h, why in chosen.items() if "min_island_inertia" in why} >= {18, 19}
    # the plan's own value, which the cuts read, is as the solve wrote it
    assert pd.read_csv(run / ISLAND_HOURLY_CSV)["inertia_mws"].eq(25.0).all()


def test_the_inertia_ranking_counts_as_many_units_as_the_check(run):
    spec = yaml.safe_load((run / cs.CAMPUS_YAML).read_text())
    spec["campus"]["units"]["GEN"]["island"]["unit_mw"] = t(2.5)
    (run / cs.CAMPUS_YAML).write_text(yaml.safe_dump(spec, sort_keys=False))
    hourly = pd.read_csv(run / cs.HOURLY_CSV)
    hourly.loc[(hourly["unit_id"] == "GEN") & (hourly["hour"] == 0), "p_mw"] = 10.0
    hourly.to_csv(run / cs.HOURLY_CSV, index=False)
    cs.rank_campus(run, k=3)
    metrics = pd.read_csv(run / cs.METRICS_CSV).set_index("hour")["island_inertia_short_mws"]
    v = spec["campus"]["units"]["GEN"]["island"]
    unit = v["H_s"]["value"] / v["cos_phi_r"]["value"] * 2.5
    assert metrics[0] == 0.0  # all 4 units carry 10 MW
    assert metrics[1] == pytest.approx(2 * unit)  # 2 units carry 5 MW
    assert metrics[18] == pytest.approx(4 * unit)
