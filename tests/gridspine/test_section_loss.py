# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
E7: a whole section of a board in two is lost (``static/section_loss.py``).

Oracles: the start RoCoF and the settled deviation by hand, dP over the sum of
2 H S / f0 (genset) and P_n tau / (R f0) (battery), and dP over the sum of the
droop gains, with only the units of the section left.
"""

import copy
import json
import math

import pandas as pd
import pytest

from gridspine.drivers import campus_study as D
from gridspine.ingest.campus import build_campus
from gridspine.schema.contracts import ContractError
from gridspine.schema.island import BOARD_SECTIONS_JSON, ISLAND_UNIT_HOURLY_CSV
from gridspine.static import frequency as F
from gridspine.static import section_loss as S
from gridspine.static.island_flow import island_flow
from tests.gridspine.test_campus_island_frequency_driver import campus_spec, write_run
from tests.gridspine.test_island_schema import t

HOUR = (2030, 0)
A = {"section": "A", "board": "MV1", "lost": ["BESS1", "GEN1", "L1", "TR1"]}
B = {"section": "B", "board": "MV1", "lost": ["BESS2", "GEN2", "L2", "TR2"]}


def site(scenarios=("seamless",), drop=(), **units):
    """One board: a battery of 20 MW, a genset of 10 MW, a load and a transformer to the grid on each side."""
    s = campus_spec(scenarios=scenarios)
    c = s["campus"]
    c["island"]["pickup_blocks"] = t([1.0])
    old = c["units"]
    two = {}
    for i in ("1", "2"):
        two["BESS" + i] = copy.deepcopy(old["BESS1"])
        two["GEN" + i] = copy.deepcopy(old["GEN1"])
        two["L" + i] = copy.deepcopy(old["DC_LOAD"])
    for u in two.values():
        u["bus"] = "MV1"
    c["units"] = {k: v for k, v in {**two, **units}.items() if k not in drop}
    return s


def rows_(status=None, **p):
    mw = {
        "BESS1": 4.0,
        "GEN1": 5.0,
        "L1": -8.0,
        "BESS2": 3.0,
        "GEN2": 4.0,
        "L2": -8.0,
    } | p
    mw = {k: v for k, v in mw.items() if v is not None}
    return pd.DataFrame({"unit_id": list(mw), "p_mw": list(mw.values()), "status": 1})


def study(s, rows, sections=(A, B), tie_open=(HOUR,), **kw):
    camp = build_campus(s)
    hourly = rows.assign(period=HOUR[0], hour=HOUR[1])
    st = F.campus_frequency_study(
        camp, hourly, [HOUR], tie_open=tie_open, sections=sections, **kw
    )
    return camp, st


def e7(st):
    ev = st.events
    return ev[ev["event"] == "E7"].set_index("unit")


def hand(camp, names, dp, f0=50.0):
    """``(start RoCoF, settled deviation)`` of a loss of ``dp`` MW on ``names``."""
    m = k = 0.0
    for x in names:
        v, u = camp.island["units"][x]["values"], camp.units.loc[x]
        r = v["droop_pct"] / 100.0
        k += u["p_mw"] / (r * f0)
        m += (
            2 * v["H_s"] * u["s_mva"] / f0
            if u["kind"] == "genset"
            else u["p_mw"] * v["tau_f_s"] / (r * f0)
        )
    return -dp / m, -dp / k


# ── off the grid ────────────────────────────────────────────────────────────


def test_a_lost_section_is_its_output_less_its_load_on_the_units_left():
    camp, st = study(
        site(), rows_(BESS1=2.0, GEN1=5.0, L1=-4.0, BESS2=5.0, GEN2=4.0, L2=-12.0)
    )
    p = island_flow(
        camp, rows_(BESS1=2.0, GEN1=5.0, L1=-4.0, BESS2=5.0, GEN2=4.0, L2=-12.0)
    ).units.set_index("unit_id")["p_mw"]
    row = e7(st).loc["A"]
    dp = p["BESS1"] + p["GEN1"] + p["L1"]
    assert dp == pytest.approx(3.0, abs=0.3) and row["dp_mw"] == pytest.approx(
        dp, abs=1e-12
    )
    rocof, settled = hand(camp, ["BESS2", "GEN2"], dp)
    assert row["rocof0_hz_per_s"] == pytest.approx(rocof, rel=1e-9)
    assert row["df_qss_hz"] == pytest.approx(settled, rel=1e-3) and settled < 0
    assert bool(row["ok"]) is True


def test_a_section_that_carries_the_other_one_raises_the_frequency_when_it_is_lost_with_its_load():
    # section B holds most of the load: without it the units of A have too much
    _, st = study(
        site(), rows_(BESS1=2.0, GEN1=5.0, L1=-4.0, BESS2=5.0, GEN2=4.0, L2=-12.0)
    )
    row = e7(st).loc["B"]
    assert row["dp_mw"] < 0 < row["df_qss_hz"] and row["rocof0_hz_per_s"] > 0


def test_a_section_left_without_a_source_that_forms_the_grid_fails():
    s = site(drop=("BESS2", "GEN2"))
    _, st = study(s, rows_(BESS1=8.0, GEN1=8.0, BESS2=None, GEN2=None), sections=(A,))
    row = e7(st).loc["A"]
    assert F.failed(row["ok"]) and F.COLLAPSE in row["binding"]
    fails, _ = F.hour_verdicts(st, {HOUR}, ["seamless"], {HOUR})
    assert fails["events"] == {HOUR}


def test_a_stopped_genset_of_the_section_left_does_not_help_off_the_grid():
    s = site(drop=("BESS2",))
    _, st = study(s, rows_(BESS1=16.0, GEN1=0.0, GEN2=0.0, BESS2=None), sections=(A,))
    assert F.failed(e7(st).loc["A"]["ok"])


def test_no_load_left_is_no_event_and_opens_nothing():
    _, st = study(site(), rows_(L2=0.0, BESS2=0.0, GEN2=0.0, BESS1=3.0, GEN1=5.0))
    row = e7(st).loc["A"]
    assert row["ok"] is None and row["binding"] == S.NO_LOAD
    fails, open_ = F.hour_verdicts(st, {HOUR}, ["seamless"], {HOUR})
    assert not fails["events"] and not open_


# ── with the grid ───────────────────────────────────────────────────────────


def test_a_second_way_to_the_grid_holds_the_frequency():
    _, st = study(site(), rows_(), tie_open=())
    rows = e7(st)
    assert rows["binding"].tolist() == [S.GRID_HOLDS] * 2 and rows["ok"].isna().all()


@pytest.mark.parametrize(
    "gen, way", [(2.0, 1), (9.5, -1)], ids=["importing", "exporting"]
)
def test_a_section_that_takes_the_grid_along_is_an_islanding_of_what_is_left(gen, way):
    rows = rows_(GEN1=gen, GEN2=gen, BESS1=2.0, BESS2=2.0)
    both = dict(A, lost=[*A["lost"], "TR2"])
    camp, st = study(site(), rows, sections=(both,), tie_open=())
    row = e7(st).loc["A"]
    imported = st.losses.at[0, "dp_ac_mw"]
    dp = imported + 2.0 + gen - 8.0
    assert math.copysign(1, imported) == way
    assert row["dp_mw"] == pytest.approx(dp, abs=1e-9)
    # the same balance on the section left: its load less its output, and the losses
    assert dp == pytest.approx(8.0 - 2.0 - gen, abs=0.5)
    rocof, settled = hand(camp, ["BESS2", "GEN2"], dp)
    assert row["rocof0_hz_per_s"] == pytest.approx(rocof, rel=1e-9)
    assert row["df_qss_hz"] == pytest.approx(settled, rel=1e-3)


def test_a_lost_stopped_genset_does_not_join_later():
    rows = rows_(GEN1=0.0, GEN2=0.0, BESS1=2.0, BESS2=2.0)
    both = dict(A, lost=[*A["lost"], "TR2"])
    camp, st = study(site(), rows, sections=(both,), tie_open=())
    row = e7(st).loc["A"]
    assert row["df_qss_hz"] == pytest.approx(
        hand(camp, ["BESS2", "GEN2"], row["dp_mw"])[1], rel=1e-3
    )


# ── a load that comes back ──────────────────────────────────────────────────


def test_a_load_with_a_second_feed_stays_and_weighs_on_fewer_units():
    s = site()
    rows = rows_()
    _, gone = study(s, rows, sections=(A,))
    fed = dict(A, lost=["BESS1", "GEN1", "TR1"], second_feed=["L1"])
    _, stays = study(s, rows, sections=(fed,))
    a, b = e7(gone).loc["A"], e7(stays).loc["A"]
    assert (
        b["dp_mw"] == pytest.approx(a["dp_mw"] + 8.0) and b["nadir_hz"] < a["nadir_hz"]
    )


def test_a_load_that_changes_over_is_away_until_then():
    fed = dict(A, lost=["BESS1", "GEN1", "TR1"], second_feed={"L1": {"after_s": 5.0}})
    camp, st = study(site(), rows_(), sections=(fed,))
    _, at_once = study(site(), rows_(), sections=(dict(fed, second_feed=["L1"]),))
    _, gone = study(site(), rows_(), sections=(A,))
    row, now = e7(st).loc["A"], e7(at_once).loc["A"]
    assert row["rocof0_hz_per_s"] == pytest.approx(e7(gone).loc["A"]["rocof0_hz_per_s"])
    assert (
        row["df_qss_hz"] == pytest.approx(now["df_qss_hz"], rel=1e-3)
        and row["t_nadir_s"] > 5.0
    )
    assert row["dp_mw"] == now["dp_mw"]


def with_ups(rating2=20.0):
    ups = copy.deepcopy(campus_spec()["campus"]["units"]["UPS1"])
    ups["bus"] = "MV1"
    ups["island"] = {**ups["island"], "it_load": ["L1"], "transfers_on_islanding": True}
    second = copy.deepcopy(ups)
    second["island"]["it_load"] = ["L2"]
    ups["p_mw"], second["p_mw"] = t(20.0), t(rating2)
    ups["s_mva"] = second["s_mva"] = t(25.0)
    return site(UPS1=ups, UPS2=second)


LOST_UPS = ["BESS1", "GEN1", "TR1", "UPS1"]


@pytest.mark.parametrize("rating, ok", [(20.0, True), (10.0, False)])
def test_the_load_of_a_lost_ups_moves_to_the_one_named_for_it(rating, ok):
    fed = dict(A, lost=LOST_UPS, second_feed={"L1": {"ups": "UPS2"}})
    _, st = study(with_ups(rating), rows_(UPS1=0.0, UPS2=0.0), sections=(fed,))
    row = e7(st).loc["A"]
    assert F.passed(row["ok"]) is ok
    if not ok:
        assert "UPS UPS2: rated 10 MW, below its IT load of 16 MW" in row["binding"]


def not_built(rows, *names):
    """``rows`` with the units ``names`` not built yet in the period."""
    return rows.assign(status=(~rows["unit_id"].isin(names)).astype(int))


@pytest.mark.parametrize("tie_open", [(HOUR,), ()])
def test_a_load_cannot_move_to_a_ups_that_is_not_built_yet(tie_open):
    fed = dict(A, lost=[*LOST_UPS, "TR2"], second_feed={"L1": {"ups": "UPS2"}})
    rows = rows_(UPS1=0.0, UPS2=0.0)
    _, st = study(with_ups(10.0), rows, sections=(fed,), tie_open=tie_open)
    assert F.failed(e7(st).loc["A"]["ok"])  # built, it is too small
    rows = not_built(rows, "UPS2")
    _, st = study(with_ups(10.0), rows, sections=(fed,), tie_open=tie_open)
    row = e7(st).loc["A"]
    assert not F.passed(row["ok"]) and not F.failed(row["ok"])
    assert row["binding"] == (
        "not checked: UPS “UPS2”, which then carries “L1”, is not built in this year"
    )


def test_a_load_whose_own_ups_is_not_built_yet_hangs_on_the_grid_and_needs_none_named():
    fed = dict(A, lost=LOST_UPS, second_feed=["L1"])
    rows = not_built(rows_(UPS1=0.0, UPS2=0.0), "UPS1")
    _, st = study(with_ups(), rows, sections=(fed,))
    # with it built, the same layout does not say which UPS takes the load
    _, built = study(with_ups(), rows_(UPS1=0.0, UPS2=0.0), sections=(fed,))
    assert F.passed(e7(st).loc["A"]["ok"])
    assert "not stated which UPS then carries “L1”" in e7(built).loc["A"]["binding"]


def test_a_load_from_the_grid_that_moves_to_a_ups_counts_in_its_rating():
    fed = dict(A, lost=LOST_UPS, second_feed={"L1": {"ups": "UPS2"}})
    rows = not_built(rows_(UPS1=0.0, UPS2=0.0), "UPS1")
    _, st = study(with_ups(10.0), rows, sections=(fed,))
    row = e7(st).loc["A"]
    assert F.failed(row["ok"]) and "UPS2: rated 10 MW, below" in row["binding"]


def test_a_load_that_is_not_built_yet_moves_nowhere():
    fed = dict(A, lost=LOST_UPS, second_feed={"L1": {"ups": "UPS2"}})
    rows = not_built(rows_(UPS1=0.0, UPS2=0.0), "UPS2", "L1")
    _, st = study(with_ups(10.0), rows, sections=(fed,))
    assert F.passed(e7(st).loc["A"]["ok"])


def test_a_ups_lost_with_its_load_leaves_nothing_behind():
    gone = dict(A, lost=[*LOST_UPS, "L1"])
    _, st = study(with_ups(10.0), rows_(UPS1=0.0, UPS2=0.0), sections=(gone,))
    _, plain = study(site(), rows_(), sections=(A,))
    a, b = e7(st).loc["A"], e7(plain).loc["A"]
    assert (a["ok"], a["dp_mw"]) == (b["ok"], pytest.approx(b["dp_mw"]))


def test_a_load_that_changes_over_late_is_still_waited_for():
    """Without it the frequency is steady long before: that is not the end of the event."""
    fed = dict(A, lost=["BESS1", "GEN1", "TR1"], second_feed={"L1": {"after_s": 60.0}})
    _, st = study(site(), rows_(), sections=(fed,))
    _, at_once = study(site(), rows_(), sections=(dict(fed, second_feed=["L1"]),))
    row, now = e7(st).loc["A"], e7(at_once).loc["A"]
    assert row["t_nadir_s"] > 60.0 and row["df_qss_hz"] == pytest.approx(
        now["df_qss_hz"], rel=1e-3
    )


# ── what stands on the section left, and what does not ──────────────────────

GRID_TOO = dict(A, lost=[*A["lost"], "TR2"])


def with_trip(load):
    s = site()
    s["campus"]["units"][load].setdefault("island", {})["f_trip_hz"] = t(49.9)
    return s


@pytest.mark.parametrize("load, ok", [("L1", True), ("L2", False)])
def test_only_the_equipment_left_can_trip(load, ok):
    mw = rows_(BESS1=2.0, GEN1=5.0, L1=-4.0, BESS2=5.0, GEN2=4.0, L2=-12.0)
    _, st = study(with_trip(load), mw, sections=(A,))
    assert F.passed(e7(st).loc["A"]["ok"]) is ok


def test_a_stopped_genset_is_not_there_when_the_grid_goes():
    camp, st = study(site(), rows_(GEN2=0.0), sections=(GRID_TOO,), tie_open=())
    row = e7(st).loc["A"]
    assert row["rocof0_hz_per_s"] == pytest.approx(
        hand(camp, ["BESS2"], row["dp_mw"])[0], rel=1e-9
    )


def test_the_standing_units_of_a_lost_genset_do_not_join_later():
    s = site()
    s["campus"]["units"]["GEN1"]["bus"] = "MV2"
    s["campus"]["units"]["GEN1"]["island"]["unit_mw"] = t(2.5)
    s["campus"]["units"]["GEN1"]["island"]["unit_mw"]["source"] = "datasheet"
    gone = dict(GRID_TOO, lost=[*GRID_TOO["lost"], "CB1"])
    camp, st = study(s, rows_(GEN1=2.0), sections=(gone,), tie_open=())
    row = e7(st).loc["A"]
    assert row["df_qss_hz"] == pytest.approx(
        hand(camp, ["BESS2", "GEN2"], row["dp_mw"])[1], rel=1e-3
    )


def test_a_ups_that_transfers_carries_its_load_from_the_first_moment():
    lost = dict(A, lost=[*LOST_UPS, "L1", "TR2"])
    camp, st = study(
        with_ups(), rows_(UPS1=0.0, UPS2=0.0), sections=(lost,), tie_open=()
    )
    row = e7(st).loc["A"]
    assert row["rocof0_hz_per_s"] == pytest.approx(
        hand(camp, ["BESS2", "GEN2"], row["dp_mw"] - 8.0)[0], rel=1e-9
    )


def test_a_full_battery_that_charges_keeps_to_its_schedule():
    """Stopping at once would give back more than the import lost, and trip on a high frequency."""
    unit = pd.DataFrame(
        {
            "period": 2030,
            "hour": 0,
            "unit_id": ["BESS1", "BESS2", "GEN1", "GEN2"],
            "soc_start_mwh": [1.0, 1.0, math.nan, math.nan],
            "online": 1.0,
            "headroom_up_mw": 5.0,
            "headroom_down_mw": 5.0,
            "p_ups_it_mw": math.nan,
        }
    )
    unit["energy_out_mwh"], unit["energy_in_mwh"] = (
        [9.0, 9.0, math.nan, math.nan],
        [9.0, 0.0, math.nan, math.nan],
    )
    room = unit.assign(energy_in_mwh=[9.0, 9.0, math.nan, math.nan])
    mw = rows_(BESS2=-6.0, GEN2=9.0, L2=-4.0)
    found = [
        e7(
            study(site(), mw, sections=(GRID_TOO,), tie_open=(), island_unit_hourly=u)[
                1
            ]
        ).loc["A"]
        for u in (unit, room)
    ]
    assert 0 < found[0]["dp_mw"] < 6.0 and F.passed(found[0]["ok"])
    for x in ("rocof0_hz_per_s", "nadir_hz", "df_qss_hz"):
        assert found[0][x] == pytest.approx(found[1][x], rel=1e-4)


def test_an_island_that_does_not_form_before_the_fault_fails():
    s = site(drop=("BESS1", "BESS2"))
    _, st = study(
        s,
        rows_(BESS1=None, BESS2=None, GEN1=0.0, GEN2=0.0),
        sections=(dict(A, lost=A["lost"][1:]),),
    )
    row = e7(st).loc["A"]
    assert F.failed(row["ok"]) and row["binding"].startswith(F.NOT_VIABLE)


def test_a_power_that_is_not_known_leaves_it_open():
    camp = build_campus(site())
    c = F._study_context(
        camp, None, None, None, 1e-3, 20.0, 50.0, sections=S.read_sections([A])
    )
    mw = rows_()
    p = dict(zip(mw["unit_id"], mw["p_mw"])) | {"L2": math.nan}
    (row,) = S.section_rows(c, {}, camp, mw, [], p, 0.0, None, True, "seamless")
    assert (
        row["ok"] is None
        and "power of a unit or load in this hour is not known" in row["binding"]
    )


def test_a_genset_of_several_machines_on_another_board_is_lost_whole():
    s = site()
    s["campus"]["units"]["GEN1"]["bus"] = "MV2"
    s["campus"]["units"]["GEN1"]["island"]["unit_mw"] = t(2.5)
    _, st = study(s, rows_(), sections=(dict(A, lost=[*A["lost"], "CB1"]),))
    row = e7(st).loc["A"]
    assert F.passed(row["ok"]) and "one machine" not in row["note"]


def test_an_hour_open_in_one_scenario_is_not_counted_as_judged():
    _, st = study(
        site(scenarios=("seamless", "ups_bridged")),
        rows_(),
        sections=(GRID_TOO,),
        tie_open=(),
    )
    block = S.judged(S.read_sections([GRID_TOO]), st.events, {HOUR})
    assert (block["hours_judged"], block["hours_total"]) == (0, 1)


def test_a_ups_that_stays_does_not_feed_a_load_that_is_lost():
    """Its battery would stand for power nobody draws: the same site without that UPS says what is left."""
    lost = dict(GRID_TOO, lost=GRID_TOO["lost"])
    without = with_ups()
    del without["campus"]["units"]["UPS1"]
    mw = rows_(UPS1=0.0, UPS2=0.0)
    found = [
        e7(study(s, m, sections=(lost,), tie_open=())[1]).loc["A"]
        for s, m in ((with_ups(), mw), (without, rows_(UPS2=0.0)))
    ]
    for x in ("rocof0_hz_per_s", "nadir_hz", "df_qss_hz"):
        assert found[0][x] == pytest.approx(found[1][x], rel=1e-9)


def test_a_ups_left_with_part_of_its_loads_carries_that_part():
    s = with_ups()
    del s["campus"]["units"]["UPS1"]
    s["campus"]["units"]["UPS2"]["island"]["it_load"] = ["L1", "L2"]
    one = with_ups()
    del one["campus"]["units"]["UPS1"]
    mw = rows_(UPS2=0.0)
    both, only = (
        e7(study(x, mw, sections=(GRID_TOO,), tie_open=())[1]).loc["A"]
        for x in (s, one)
    )
    assert both["rocof0_hz_per_s"] == pytest.approx(only["rocof0_hz_per_s"], rel=1e-9)


def test_a_load_behind_a_ups_that_stays_and_changes_over_later_is_left_open():
    """The UPS carries it meanwhile: taken as away too, it would count twice."""
    fed = dict(
        A, lost=["BESS1", "GEN1", "TR1", "TR2"], second_feed={"L1": {"after_s": 1.0}}
    )
    _, st = study(with_ups(), rows_(UPS1=0.0, UPS2=0.0), sections=(fed,), tie_open=())
    row = e7(st).loc["A"]
    assert (
        row["ok"] is None
        and "“L1” changes over after 1 s, and what its UPS does" in row["binding"]
    )


def test_a_load_behind_two_upss_is_taken_over_by_the_one_left():
    s = with_ups()
    s["campus"]["units"]["UPS2"]["island"]["it_load"] = ["L1", "L2"]
    named = with_ups()
    fed = dict(A, lost=LOST_UPS, second_feed=["L1"])
    mw = rows_(UPS1=0.0, UPS2=0.0)
    a = e7(study(s, mw, sections=(fed,))[1]).loc["A"]
    b = e7(
        study(named, mw, sections=(dict(fed, second_feed={"L1": {"ups": "UPS2"}}),))[1]
    ).loc["A"]
    assert F.passed(a["ok"]) and a["nadir_hz"] == pytest.approx(b["nadir_hz"], rel=1e-9)


def test_the_ups_left_takes_the_whole_load_of_two_that_shared_it():
    """The plan's table gives each of the two its share of the load."""
    s = with_ups()
    s["campus"]["units"]["UPS2"]["island"]["it_load"] = ["L1", "L2"]
    unit = pd.DataFrame(
        {
            "period": 2030,
            "hour": 0,
            "unit_id": ["UPS1", "UPS2"],
            "soc_start_mwh": 5.0,
            "online": 1.0,
            "headroom_up_mw": math.nan,
            "headroom_down_mw": math.nan,
            "p_ups_it_mw": [4.0, 12.0],
            "energy_out_mwh": 5.0,
            "energy_in_mwh": math.nan,
        }
    )
    fed = dict(A, lost=[*LOST_UPS, "TR2"], second_feed=["L1"])
    mw = rows_(UPS1=0.0, UPS2=0.0)
    row = e7(
        study(s, mw, sections=(fed,), tie_open=(), island_unit_hourly=unit)[1]
    ).loc["A"]
    full = e7(study(s, mw, sections=(fed,), tie_open=())[1]).loc["A"]
    assert row["rocof0_hz_per_s"] == pytest.approx(full["rocof0_hz_per_s"], rel=1e-9)


def test_a_load_that_several_upss_still_share_is_left_open():
    s = with_ups()
    s["campus"]["units"]["UPS1"]["island"]["it_load"] = ["L1", "L2"]
    s["campus"]["units"]["UPS2"]["island"]["it_load"] = ["L1", "L2"]
    _, st = study(s, rows_(UPS1=0.0, UPS2=0.0), sections=(GRID_TOO,), tie_open=())
    assert "how the UPSs that are left share “L2”" in e7(st).loc["A"]["binding"]


def test_a_lost_genset_is_not_what_relieves_the_battery():
    unit = pd.DataFrame(
        {
            "period": 2030,
            "hour": 0,
            "unit_id": ["BESS1", "BESS2"],
            "soc_start_mwh": [9.0, 0.05],
            "online": 1.0,
            "headroom_up_mw": 5.0,
            "headroom_down_mw": 5.0,
            "p_ups_it_mw": math.nan,
            "energy_out_mwh": [9.0, 0.05],
            "energy_in_mwh": 9.0,
        }
    )
    mw = rows_(GEN2=None, BESS2=4.0, GEN1=8.0)
    _, st = study(site(drop=("GEN2",)), mw, sections=(A,), island_unit_hourly=unit)
    row = e7(st).loc["A"]
    assert (
        row["ok"] is None
        and "min after the fault, and no genset is left to take over" in row["binding"]
    )
    assert "GEN1 must" not in row["note"] and "until genset" not in row["note"]


def test_a_changeover_later_than_the_check_follows_is_left_open():
    fed = dict(A, lost=["BESS1", "GEN1", "TR1"], second_feed={"L1": {"after_s": 590.0}})
    _, st = study(site(), rows_(), sections=(fed,))
    assert "changes over later than the 600 s" in e7(st).loc["A"]["binding"]


# ── not checked ─────────────────────────────────────────────────────────────

SEVERAL = "stands for several machines in one row"


def of_several():
    s = site()
    s["campus"]["units"]["GEN2"]["island"]["unit_mw"] = t(2.5)
    return s


@pytest.mark.parametrize(
    "s, section, why",
    [
        (of_several, A, SEVERAL),
        (
            site,
            dict(A, lost=[*A["lost"], "TR9"]),
            "the campus file does not have “TR9”",
        ),
        (site, dict(A, board="MV7"), "no bus “MV7”"),
        (site, dict(A, second_feed=["BESS2"]), "is no load"),
        (
            with_ups,
            dict(A, lost=LOST_UPS),
            "“L1” stays, but the UPS that carries it is lost",
        ),
        (
            with_ups,
            dict(A, lost=LOST_UPS, second_feed=["L1"]),
            "not stated which UPS then carries “L1”",
        ),
        (
            with_ups,
            dict(A, lost=LOST_UPS, second_feed={"L1": {"ups": "UPS1"}}),
            "not stated which UPS then carries “L1”",
        ),
        (
            with_ups,
            dict(A, lost=LOST_UPS, second_feed={"L1": {"ups": "UPS2", "after_s": 3}}),
            "changes over after 3 s",
        ),
        (
            lambda: site(scenarios=("ups_bridged",)),
            A,
            "from a dead bus is not calculated",
        ),
        (lambda: site(scenarios=("planned",)), A, "without a break"),
    ],
)
def test_what_is_not_known_leaves_the_whole_row_open(s, section, why):
    s = s()
    ups = {"UPS1": 0.0, "UPS2": 0.0} if "UPS1" in s["campus"]["units"] else {}
    _, st = study(s, rows_(**ups), sections=(section,))
    row = e7(st).loc["A"]
    assert (
        row["ok"] is None
        and row["binding"].startswith(F.NOT_CHECKED)
        and why in row["binding"]
    )
    _, open_ = F.hour_verdicts(st, {HOUR}, s["campus"]["island"]["scenarios"], {HOUR})
    assert HOUR in open_


def test_a_unit_behind_a_lost_feeder_that_is_not_named_leaves_it_open():
    s = site()
    s["campus"]["units"]["L1"]["bus"] = "MV2"
    _, st = study(s, rows_(), sections=(dict(A, lost=["BESS1", "GEN1", "TR1", "CB1"]),))
    assert "“L1” has no way to the section left" in e7(st).loc["A"]["binding"]


def test_a_start_from_a_dead_bus_is_left_open_beside_the_result():
    both = dict(A, lost=[*A["lost"], "TR2"])
    _, st = study(
        site(scenarios=("seamless", "ups_bridged")),
        rows_(),
        sections=(both,),
        tie_open=(),
    )
    found = st.events[st.events["event"] == "E7"].set_index("scenario")
    assert (
        F.passed(found.at["seamless", "ok"])
        and "dead bus" in found.at["ups_bridged", "binding"]
    )
    # off the grid the site runs already: nothing starts from a dead bus
    _, st = study(site(scenarios=("seamless", "ups_bridged")), rows_(), sections=(A,))
    assert st.events.query("event == 'E7'")["scenario"].tolist() == ["seamless"]


def test_a_limit_with_two_values_leaves_it_open_and_a_failure_stays_one():
    s = site()
    two = F.two_values({"frequency_limits.transition.f_min_hz": (48.0, 47.0)})
    _, st = study(s, rows_(), sections=(A,), unclear=two)
    ev = st.events.set_index("event")
    assert ev.at["E3", "ok"] is None and ev.at["E7", "ok"] is None


def test_a_genset_without_a_unit_size_is_counted_as_one_machine_and_said():
    _, st = study(site(), rows_(), sections=(A,))
    assert "“GEN1” counted as one machine" in e7(st).loc["A"]["note"]
    assert not F.leaves_open(e7(st).loc["A"]["note"])


# ── the study around it ─────────────────────────────────────────────────────


def test_without_sections_nothing_changes():
    camp, plain = study(site(), rows_(), sections=())
    _, more = study(site(), rows_())
    for f in ("losses", "bridge", "planned", "ups", "keep_running", "whole_genset"):
        pd.testing.assert_frame_equal(getattr(plain, f), getattr(more, f))
    rest = more.events[more.events["event"] != "E7"].reset_index(drop=True)
    pd.testing.assert_frame_equal(plain.events, rest, check_dtype=False)


def test_other_names_give_the_same_figures():
    s, rows = site(), rows_()
    text = json.dumps([s, rows.to_dict("records"), [A, B]])
    for i, x in enumerate(("BESS1", "BESS2", "GEN1", "GEN2", "L1", "L2", "TR1", "TR2")):
        text = text.replace(f'"{x}"', f'"u{i}"')
    s2, r2, sections = json.loads(text)
    _, a = study(s, rows)
    _, b = study(s2, pd.DataFrame(r2), sections=sections)
    figures = ["dp_mw", "rocof0_hz_per_s", "nadir_hz", "df_qss_hz", "ok"]
    pd.testing.assert_frame_equal(e7(a)[figures], e7(b)[figures])


@pytest.mark.parametrize(
    "bad",
    [
        "A",
        ["A"],
        [{"section": "A"}],
        [dict(A, lost="BESS1")],
        [dict(A, colour="red")],
        [dict(A, second_feed=["L1"])],
        [dict(A, apart=["L2"])],
        [dict(A, lost=[], second_feed={"L1": {"after_s": -1}})],
        [dict(A, lost=[], second_feed={"L1": {"after_s": math.nan}})],
        [dict(A, lost=[], second_feed={"L1": {"after_s": 10**400}})],
        [dict(A, lost=[], second_feed={"L1": {"ups": 3}})],
        [A, A],
    ],
)
def test_a_damaged_list_is_refused(bad):
    with pytest.raises(ContractError):
        S.read_sections(bad)


def test_a_list_reads_back_as_it_was_written():
    fed = dict(
        A,
        lost=["BESS1", "GEN1"],
        second_feed={"L1": {"after_s": 2.0, "ups": "UPS2"}},
        apart=["GEN1"],
    )
    found = S.read_sections([fed, B])
    assert S.read_sections(json.loads(json.dumps([s.record() for s in found]))) == found


# ── the driver ──────────────────────────────────────────────────────────────


def run_of(tmp_path, sections=(A, B), mw=rows_, s=None):
    run = write_run(tmp_path / "run", s or site())
    hours = pd.concat([mw().assign(period=2030, hour=h) for h in range(3)])
    hours[["unit_id", "period", "hour", "p_mw", "status"]].to_csv(
        run / D.HOURLY_CSV, index=False
    )
    pcc = pd.read_csv(run / D.PCC_CSV)
    pcc.assign(import_mw=0.0, tie_open=True).to_csv(run / D.PCC_CSV, index=False)
    unit = pd.read_csv(run / ISLAND_UNIT_HOURLY_CSV)
    unit = unit[unit["unit_id"] != "UPS1"]
    twice = [unit.assign(unit_id=unit["unit_id"].str.replace("1", i)) for i in "12"]
    pd.concat(twice).to_csv(run / ISLAND_UNIT_HOURLY_CSV, index=False)
    if sections:
        (run / BOARD_SECTIONS_JSON).write_text(json.dumps(sections))
    return run


def test_the_run_judges_the_sections_it_is_given_at_every_hour(tmp_path):
    run = run_of(tmp_path)
    summary = D.island_frequency_campus(run)
    events = pd.read_csv(run / D.FREQ_EVENTS_CSV)
    found = events[events["event"] == "E7"]
    assert found.groupby("unit")["hour"].apply(sorted).to_dict() == {
        "A": [0, 1, 2],
        "B": [0, 1, 2],
    }
    block = summary["sections"]
    assert (block["rule"], block["hours_judged"], block["hours_total"]) == (
        S.SECTION_RULE,
        3,
        3,
    )
    assert not block["failing_hours"] and not block["not_checked"]
    # for issue 37, which reads the field and not the sentence
    assert block["grid_outage_checked"] is False
    assert (
        "Not checked: a board fault and a grid outage at the same time."
        in block["beside"]
    )
    assert (
        S.why_not_judged(json.loads(json.dumps(summary)), D.board_sections(run)) == ""
    )


def test_a_run_without_a_board_in_two_says_nothing_of_it(tmp_path):
    summary = D.island_frequency_campus(run_of(tmp_path, sections=()))
    assert tuple(summary) == D.FREQ_SUMMARY_KEYS and S.why_not_judged(summary, ()) == ""


def test_a_failure_is_kept_per_section_and_gets_no_cut(tmp_path):
    run = run_of(
        tmp_path,
        sections=(A,),
        mw=lambda: rows_(BESS2=None, GEN2=None, BESS1=8.0, GEN1=8.0),
        s=site(drop=("BESS2", "GEN2")),
    )
    summary = D.island_frequency_campus(run)
    assert summary["sections"]["failing_hours"] == {
        "A": [[2030, 0], [2030, 1], [2030, 2]]
    }
    assert summary["failing_hours"] == [[2030, 0], [2030, 1], [2030, 2]]
    assert "E7" not in set(D.cuts_campus(run)["event"])


def test_the_settings_search_says_that_it_leaves_the_section_out(tmp_path):
    run = run_of(tmp_path)
    D.island_frequency_campus(run)
    said = D.gfm_settings_campus(run)["excluded"]
    assert "E7 (this search does not run that event)" in said


def test_what_is_open_is_counted_with_its_reason(tmp_path):
    run = run_of(tmp_path, sections=(dict(A, board="MV7"), B))
    block = D.island_frequency_campus(run)["sections"]
    assert block["hours_judged"] == 0
    assert block["not_checked"] == {"A": {"the campus file has no bus “MV7”": 3}}


def test_a_result_for_another_design_or_rule_is_out_of_date():
    was, now = S.read_sections([A, B]), S.read_sections([A, dict(B, lost=["BESS2"])])
    said = {"sections": {"rule": S.SECTION_RULE, "list": [s.record() for s in was]}}
    assert S.why_not_judged(said, was) == ""
    assert "changed after this run" in S.why_not_judged(said, now)
    assert "no longer" in S.why_not_judged(said, ())
    assert "app update" in S.why_not_judged(
        {"sections": {**said["sections"], "rule": "older"}}, was
    )
    assert "app update" in S.why_not_judged({"sections": 3}, was)
    assert "not checked in this run" in S.why_not_judged({}, was)


@pytest.mark.parametrize("text", ["{", "3", '[{"section": "A"}]', "[" * 100_000])
def test_a_list_that_cannot_be_read_is_refused_not_passed_over(tmp_path, text):
    run = run_of(tmp_path)
    (run / BOARD_SECTIONS_JSON).write_text(text)
    with pytest.raises(ContractError, match="board_sections.json"):
        D.island_frequency_campus(run)


def test_a_reader_takes_an_event_it_does_not_know(tmp_path):
    """An event of a later kind, failing or open, still counts in the hour's verdict."""
    _, st = study(site(), rows_(), sections=(A,))
    for ok, where in ((False, 0), (None, 1)):
        st.events.loc[
            st.events["event"].isin(["E7", "E99"]), ["event", "ok", "binding"]
        ] = ["E99", ok, "x"]
        found = F.hour_verdicts(st, {HOUR}, ["seamless"], {HOUR})
        assert HOUR in (found[0]["events"] if where == 0 else found[1])
