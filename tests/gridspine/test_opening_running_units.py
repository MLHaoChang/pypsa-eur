"""
The moment the grid opens (E1, its reruns, the every-hour sweep, the energy of
the grid formers, E6 and the ``islanding`` short circuit) counts only the units
of a genset that run in the hour. The others stand still and join on the clock
of a cold genset (GRID-DIESEL-RUNNING-1; review of 2026-12-22).

Oracles: the same site with its running and its idle units entered as two
gensets; the event run by hand; a genset whose units all run. The campus is
``test_open_tie_running``'s, GEN1 8 x 1.25 MW: at 1.2 MW one unit runs with
0.05 MW of room, so it can neither hold a lost import of 2.8 MW nor drive the
fault current of eight.
"""

import json
import math

import pandas as pd
import pytest

from gridspine.ingest.campus import build_campus
from gridspine.static import frequency as F
from gridspine.static import island_hours as IH
from tests.gridspine.test_frequency_events import island_tables
from tests.gridspine.test_island_schema import t
from tests.gridspine.test_open_tie_running import HOUR, rows_, several, study

LOST = 2.8  # MW of import
UNITS = 8


def site(former=False, unit=True, **kw):
    s = several(1.25, former=former, **kw)
    if not unit:
        del s["campus"]["units"]["GEN1"]["island"]["unit_mw"]
    return s


def lost_import(gen=1.2, **kw):
    return rows_(load=10.0 + gen + LOST, pv=10.0, bess=0.0, gen=gen, **kw)


def split(s, running):
    """``s`` with GEN1's ``running`` units and its idle ones as two gensets."""
    u = s["campus"]["units"]
    u["GEN2"] = json.loads(json.dumps(u["GEN1"]))
    for uid, n in (("GEN1", running), ("GEN2", UNITS - running)):
        for field in ("p_mw", "s_mva"):
            u[uid][field] = t(u[uid][field]["value"] * n / UNITS)
    return s


def e1(st):
    ev = st.events
    return ev[(ev["event"] == "E1") & ev["i_max_pu"].isna()].iloc[0]


METRICS = [
    "dp_mw",
    "nadir_hz",
    "t_nadir_s",
    "df_qss_hz",
    "rocof0_hz_per_s",
    "collapse_s",
    "trip_s",
]


def same(a, b, cols=METRICS):
    """Within 0.1 %: two gensets share Q otherwise, so the losses differ."""
    for c in cols:
        x, y = (math.nan if v is None else float(v) for v in (a[c], b[c]))
        assert x == pytest.approx(y, rel=1e-3, abs=1e-3, nan_ok=True), c


# ── E1 ──────────────────────────────────────────────────────────────────────


def test_one_running_unit_does_not_hold_what_eight_would():
    _, st = study(site(), lost_import(), tie_open=())
    row = e1(st)
    assert row["dp_mw"] == pytest.approx(LOST, abs=0.1)  # and the losses
    assert F.failed(row["ok"])
    # with every unit running the same loss is held
    _, whole = study(site(unit=False), lost_import(), tie_open=())
    assert F.passed(e1(whole)["ok"])


@pytest.mark.parametrize("former", [False, True])
def test_e1_is_that_of_the_running_and_the_idle_units_entered_apart(former):
    gen = 2.4  # two units
    _, one = study(site(former), lost_import(gen), tie_open=())
    _, two = study(split(site(former), 2), lost_import(gen, gen2=0.0), tie_open=())
    a, b = e1(one), e1(two)
    same(a, b)
    assert a["ok"] == b["ok"] and a["emt"] == b["emt"]
    reruns = [
        st.events[(st.events["event"] == "E1") & st.events["i_max_pu"].notna()]
        for st in (one, two)
    ]
    assert len(reruns[0]) == len(reruns[1]) > 0
    for (_, x), (_, y) in zip(reruns[0].iterrows(), reruns[1].iterrows()):
        same(x, y)


def test_a_genset_whose_units_all_run_counts_as_before():
    rows = lost_import(gen=9.5)
    _, one = study(site(True), rows, tie_open=())
    _, whole = study(site(True, unit=False), rows, tie_open=())
    pd.testing.assert_frame_equal(
        one.events[one.events["event"] == "E1"],
        whole.events[whole.events["event"] == "E1"],
        check_dtype=False,
    )
    pd.testing.assert_frame_equal(one.bridge, whole.bridge, check_dtype=False)


def test_the_later_events_of_a_closed_tie_keep_every_built_unit():
    _, one = study(site(True), lost_import(), tie_open=())
    _, whole = study(site(True, unit=False), lost_import(), tie_open=())
    a, b = (
        st.events[st.events["event"] == "E2"].reset_index(drop=True)
        for st in (one, whole)
    )
    pd.testing.assert_frame_equal(a, b, check_dtype=False)


def test_the_sweep_of_every_hour_counts_the_running_units_and_its_cut_rebuilds_them():
    ih, iu = island_tables(online=(0.0, 0.0), dp_up=(LOST, 0.0), dp_down=(LOST, 0.0))
    hourly = lost_import().assign(period=HOUR[0], hour=HOUR[1])
    out = {}
    for unit in (True, False):
        camp = build_campus(site(unit=unit))
        out[unit] = F.e1_every_hour(camp, hourly, ih, iu).iloc[0]
    assert F.failed(out[True]["ok"]) and F.passed(out[False]["ok"])
    # rebuilt for a cut, the row is the one the table holds
    camp = build_campus(site())
    units, run, (_, t_end) = F._event_run(
        camp, hourly, iu, out[True], {}, (1e-3, 20.0), (5e-3, 10.0)
    )
    trace = run(units, t_end)
    limits, _ = F._limits(camp)
    floor = F.trip_floor(limits, F.equipment(camp))
    assert out[True]["trip_s"] == pytest.approx(
        F.simulate(units, F.step(LOST), t_end=t_end, dt=5e-3, floor=floor).trip[0]
    )
    assert trace.df[trace.t <= out[True]["trip_s"]].min() < -1
    assert [u.name for u in units if u.model == "genset"] == [
        "GEN1",
        "GEN1" + F.STANDING,
    ]


def test_the_study_s_own_e1_is_rebuilt_on_the_running_units():
    camp, st = study(site(True), lost_import(), tie_open=())
    hourly = lost_import().assign(period=HOUR[0], hour=HOUR[1])
    units, run, (_, t_end) = F._event_run(
        camp, hourly, None, e1(st), {}, (1e-3, 20.0), (5e-3, 10.0)
    )
    assert F.metrics(run(units, t_end)).nadir_hz == pytest.approx(
        e1(st)["nadir_hz"], abs=1e-9
    )
    assert [u.name for u in units if u.model == "genset"] == [
        "GEN1",
        "GEN1" + F.STANDING,
    ]


# ── the energy of the grid formers, and E6 ───────────────────────────────────


def test_the_battery_bridges_until_the_idle_units_have_joined():
    _, st = study(site(True), lost_import(), tie_open=())
    _, two = study(split(site(True), 1), lost_import(gen2=0.0), tie_open=())
    a, b = (x.bridge[x.bridge["kind"] == "gfm"].iloc[0] for x in (st, two))
    assert a["join_s"] == b["join_s"] > 0
    assert a["energy_mwh"] == pytest.approx(b["energy_mwh"], rel=1e-3)


def test_the_planned_ramp_waits_for_the_idle_units_it_needs():
    s, rows = site(scenarios=("planned",)), lost_import()
    camp, st = study(s, rows, tie_open=())
    _, two = study(
        split(site(scenarios=("planned",)), 1), lost_import(gen2=0.0), tie_open=()
    )
    _, whole = study(site(unit=False, scenarios=("planned",)), rows, tie_open=())
    g = next(u for u in F.units_from_campus(camp, rows) if u.name == "GEN1")
    got = st.planned.iloc[0]
    assert (
        got["feasible"] and got["ramp_s"] > g.ready_s > whole.planned.iloc[0]["ramp_s"]
    )
    assert got["ramp_s"] == pytest.approx(two.planned.iloc[0]["ramp_s"], abs=1e-6)


@pytest.mark.parametrize(
    "former, load, joined",
    [
        (True, 11.2, False),  # the battery holds it at once: the idle units still stand
        (False, 14.0, True),  # the ramp waits for the idle units
    ],
)
def test_the_emt_flags_of_a_planned_opening_see_the_units_that_have_joined(
    monkeypatch, former, load, joined
):
    inputs, given = [], {}
    real_inputs, real_row = F.emt_inputs, F._event_row

    def row(key, event, dp, tr, limits, window, eq, f0, emt=None, **extra):
        given[event] = emt
        return real_row(key, event, dp, tr, limits, window, eq, f0, emt, **extra)

    monkeypatch.setattr(
        F, "emt_inputs", lambda *a: inputs.append(real_inputs(*a)) or inputs[-1]
    )
    monkeypatch.setattr(F, "_event_row", row)
    study(
        site(former, scenarios=("planned",)),
        rows_(load=load, pv=10.0, bess=0.0, gen=1.2),
        tie_open=(),
    )
    running, built = inputs  # the opening's own, then those of every built unit
    assert given["E6"] is (built if joined else running)


def test_a_unit_that_joins_after_the_planned_opening_does_not_help_at_it():
    bess = F.Unit(
        "B", "gfm_vsm", 0.0, 10.0, 10.0, -10.0, 10.0, r=0.04, h=4.0, i_max_mw=12.0
    )
    cold = F.Unit(
        "G",
        "genset",
        0.0,
        10.0,
        12.0,
        0.0,
        10.0,
        r=0.04,
        h=2.0,
        join_s=30.0,
        start_s=20.0,
        sync_s=10.0,
        ramp_mw_per_s=1.0,
        step_mw=10.0,
    )
    kw = {"t_end": 5.0, "dt": 1e-3}
    got = F.e6_planned([bess, cold], 2.0, residual_mw=3.0, **kw)
    alone = F.e6_planned([bess], 2.0, residual_mw=3.0, **kw)
    assert got.ramp_s == 0.0
    assert F.metrics(got.trace).nadir_hz == pytest.approx(
        F.metrics(alone.trace).nadir_hz, abs=1e-12
    )


def test_the_planned_opening_waits_for_the_first_grid_former():
    fw = F.Unit(
        "P",
        "gfl_fw",
        5.0,
        10.0,
        10.0,
        0.0,
        10.0,
        fw={
            "k_mw_per_hz": 1.0,
            "deadband_hz": 0.2,
            "delay_s": 0.1,
            "ramp_mw_per_s": 1.0,
            "p_limit_mw": 10.0,
        },
    )
    cold = F.Unit(
        "G",
        "genset",
        0.0,
        10.0,
        12.0,
        0.0,
        10.0,
        r=0.04,
        h=2.0,
        join_s=30.0,
        start_s=20.0,
        sync_s=10.0,
        ramp_mw_per_s=1.0,
        step_mw=10.0,
    )
    got = F.e6_planned([fw, cold], 2.0, t_end=5.0)  # the PV covers 2 MW within 2 s
    assert got.feasible and got.ramp_s == 30.0 and got.trace.collapse is None


@pytest.mark.parametrize("pv, needs", [(10.0, True), (0.0, False)])
def test_a_planned_opening_no_unit_can_hold_fails(pv, needs):
    """GEN1 not built and the battery no grid former: whatever the ramp covers, the hour fails."""
    s = site(scenarios=("planned",))
    s["campus"]["units"]["PV1"]["island"] = {
        "control": "gfl_fw",
        "pf_rated": t(0.95),
        "fw_k_mw_per_hz": t(1.0),
        "fw_deadband_hz": t(0.2),
        "fw_delay_s": t(0.1),
        "fw_ramp_mw_per_s": t(5.0),
        "fw_p_limit_mw": t(15.0),
    }
    rows = rows_(load=9.0 if needs else 0.0, pv=pv, bess=0.0, gen=0.0)
    rows.loc[rows["unit_id"] == "GEN1", "status"] = 0
    _, st = study(s, rows, tie_open=())
    planned, ev = st.planned.iloc[0], st.events[st.events["event"] == "E6"]
    assert not planned["feasible"] or (len(ev) == 1 and F.failed(ev.iloc[0]["ok"]))


# ── the short circuit as the island forms ────────────────────────────────────


RELAY = [
    {
        "name": "R1",
        "branch": "CB1",
        "fault_bus": "MV1",
        "timing": "time_delayed",
        "i_pickup_ka": t(0.6, "datasheet"),
        "i_pickup_e_ka": t(0.05, "datasheet"),
    }
]


def relays(s, gen, **kw):
    s["campus"]["relays"] = RELAY
    return IH.island_static_hour(build_campus(s), rows_(gen=gen, **kw), None)


def of(tables, name, case, **match):
    return [
        r
        for r in tables[name]
        if r["case"] == case and all(r[k] == v for k, v in match.items())
    ]


def test_the_relay_is_blind_on_one_unit_and_the_steady_case_keeps_eight():
    one, whole = relays(site(True), 1.2), relays(site(True, unit=False), 1.2)
    (now,), (all_,) = (of(x, "relays", "islanding") for x in (one, whole))
    assert now["verdict"] == IH.BLIND and all_["verdict"] == "sees the fault"
    assert now["relay_ka"] == pytest.approx(0.135, abs=0.0005)  # of 0.9 kA needed
    # what the grid gives stays that of the site as it is built
    assert now["grid_ikss_max_ka"] == all_["grid_ikss_max_ka"]
    (e_now,), (e_all,) = (of(x, "earth_relays", "islanding") for x in (one, whole))
    assert e_now["grid_e_ka"] == e_all["grid_e_ka"]
    for name in ("sc", "relays", "unbalanced", "earth", "earth_relays"):
        a, b = (
            pd.DataFrame(of(x, name, "steady")).drop(columns="assumed", errors="ignore")
            for x in (one, whole)
        )
        pd.testing.assert_frame_equal(a, b)


@pytest.mark.parametrize(
    "name", ["sc", "relays", "relays_imax", "unbalanced", "earth_relays"]
)
def test_every_fault_table_is_that_of_the_running_units_entered_apart(name):
    one = relays(site(True), 2.4)
    two = relays(split(site(True), 2), 2.4, gen2=0.0)
    a, b = (
        pd.DataFrame(of(x, name, "islanding")).select_dtypes("number")
        for x in (one, two)
    )
    assert len(a)
    pd.testing.assert_frame_equal(a, b)


def test_two_hours_of_one_study_with_one_and_eight_units_running_keep_their_own_faults():
    s = site(True)
    s["campus"]["relays"] = RELAY
    camp = build_campus(s)
    hours = [(HOUR[0], 0), (HOUR[0], 1)]
    hourly = pd.concat(
        [
            rows_(gen=gen).assign(period=HOUR[0], hour=h)
            for (_, h), gen in zip(hours, (1.2, 9.5))
        ]
    )
    both = IH.island_static_study(camp, hourly, hours)
    seen = both.relays[both.relays["case"] == "islanding"].set_index("hours")
    assert list(seen.index) == ["0", "1"]
    assert list(seen["verdict"]) == [IH.BLIND, "sees the fault"]
    for _, h in hours:
        alone = IH.island_static_study(camp, hourly, [(HOUR[0], h)])
        for name in (
            "sc",
            "relays",
            "relays_imax",
            "unbalanced",
            "earth",
            "earth_relays",
        ):
            table = getattr(both, name)
            there = table["hours"].map(lambda t: h in IH.hours_of(t)).astype(bool)
            pd.testing.assert_frame_equal(
                table[there].assign(hours=str(h)).reset_index(drop=True),
                getattr(alone, name),
            )
