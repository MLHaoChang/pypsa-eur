# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
E4, the start from a dead bus: it picks up the hour's own critical load, books each block at its own megawatts and
counts the ride-through batteries for what the gensets left cannot carry. Every number below is worked by hand.
"""

import dataclasses
import math

import pytest

from gridspine.schema.contracts import ContractError
from gridspine.schema.island import (
    ISLAND_HOURLY_COLUMNS,
    ISLAND_RIDE_COLUMNS,
    validate_island_hourly,
)
from gridspine.static import frequency as F
from tests.gridspine.test_frequency_events import hourly, island_tables, ups_campus_spec
from tests.gridspine.test_frequency_ups_verdict import LIMITS, battery, genset
from tests.gridspine.test_island_schema import t

RUN = dict(t_end=60.0)


def cold(name="G", p_n=10.0, start=10.0, sync=5.0, **kw):
    return dataclasses.replace(
        genset(p0=0.0, p_n=p_n), name=name, start_s=start, sync_s=sync, **kw
    )


def start(load, batteries=(), blocks=(2.5,) * 8, gens=None, **kw):
    return F.e4_ups_bridged(
        gens or [cold()], list(blocks), load=load, batteries=batteries, **RUN, **kw
    )


def passes(res):
    return res.complete and all(F.judge(m, LIMITS, F.F0, []).ok for m in res.blocks)


# ── the hour's own load ────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "load, steps",
    [
        (6.0, [2.5, 2.5, 1.0]),
        (5.0, [2.5, 2.5]),
        (1.0, [1.0]),
        (9.0, [2.5, 2.5, 2.5, 1.5]),
    ],
)
def test_the_hours_load_is_picked_up_in_the_order_of_the_blocks_the_last_one_cut(
    load, steps
):
    res = start(load)
    assert (
        res.steps == pytest.approx(steps)
        and len(res.blocks) == len(steps)
        and passes(res)
    )


def test_without_an_hourly_load_the_whole_list_is_picked_up():
    assert F.e4_ups_bridged([cold()], [2.0, 3.0], **RUN).steps == [2.0, 3.0]


def test_a_load_above_the_sum_of_the_blocks_fails_and_says_so():
    res = start(6.0, blocks=(2.5, 2.5))
    assert res.steps == [2.5, 2.5] and not res.complete
    assert (
        res.short == "the pickup blocks add up to 5 MW, below the 6 MW of critical load"
    )


def test_an_hour_without_critical_load_has_nothing_to_pick_up_and_the_ups_waits_for_the_gensets():
    res = start(0.0, ups=[("U", 6.0, 6.0 * 15.0 / 3600.0)])
    assert res.steps == [] and res.blocks == [] and res.complete and res.short == ""
    assert res.bridge[0].needed_s == 15.0 and res.bridge[0].ok


# ── what each unit gives ───────────────────────────────────────────────────


def test_after_n_blocks_the_units_give_exactly_n_blocks(monkeypatch):
    seen, real = [], F._block_run
    monkeypatch.setattr(
        F,
        "_block_run",
        lambda units, *a, **k: (
            seen.append(sum(u.p0 for u in units)) or real(units, *a, **k)
        ),
    )
    assert passes(start(10.0))
    assert seen == pytest.approx([0.0, 2.5, 5.0, 7.5], abs=1e-9)


def test_what_a_full_unit_cannot_take_goes_to_the_others():
    """Shares by the droop gains 2 : 1, 3 MW at most on the first: 9 MW is 3 + 6, not 6 + 3."""
    a, b = cold("A", p_n=20.0, p_max=3.0), cold("B", p_n=10.0)
    assert F._carried([a, b], 3.0, F.F0) == pytest.approx({"A": 2.0, "B": 1.0})
    assert F._carried([a, b], 9.0, F.F0) == pytest.approx({"A": 3.0, "B": 6.0})


def test_the_isochronous_gensets_take_the_load_first():
    a, b = cold("A", p_n=4.0, isochronous=True), cold("B")
    assert F._carried([b, a], 3.0, F.F0) == pytest.approx({"A": 3.0, "B": 0.0})
    assert F._carried([b, a], 6.0, F.F0) == pytest.approx({"A": 4.0, "B": 2.0})


def test_the_settled_frequency_follows_the_droop_of_the_units_that_still_have_room():
    """5 MW/Hz each; A has 1 MW left. 1 MW: 0.1 Hz. 4 MW: A stops at 0.2 Hz and B gives the other 3 MW, 0.6 Hz."""
    a, b = cold("A", p_max=1.0), cold("B")
    assert F._settled_hz([a, b], 1.0, F.F0) == pytest.approx(-0.1)
    assert F._settled_hz([a, b], 4.0, F.F0) == pytest.approx(-0.6)
    assert math.isnan(F._settled_hz([a, b], 12.0, F.F0))
    assert F._settled_hz([a, cold("I", isochronous=True)], 4.0, F.F0) == 0.0
    # 12 MW: 10 on the isochronous one, and the 2 it cannot take on B alone
    full = F._settled_hz([b, cold("I", isochronous=True)], 12.0, F.F0)
    assert full == pytest.approx(-0.4)


@pytest.mark.parametrize("load, ok", [(10.0, True), (10.1, False)])
def test_gensets_that_are_exactly_enough_start_the_hour_and_0_1_mw_too_little_do_not(
    load, ok
):
    res = start(load)
    assert res.complete is ok
    assert res.short == (
        "" if ok else "the gensets left carry 10 MW of the 10.1 MW of critical load"
    )


# ── the ride-through batteries ─────────────────────────────────────────────
# One 10 MW genset and a 10 MW battery at an 11 MW hour: 1 MW is missing. Over 4 hours that is 4 MWh.


def test_a_charged_battery_gives_what_the_gensets_lack_and_an_empty_one_does_not():
    assert passes(start(11.0, [battery()], shortfall_mwh=4.0, ride_through_mwh=5.0))
    empty = start(11.0, [battery()], shortfall_mwh=4.0, ride_through_mwh=0.0)
    assert not empty.complete
    assert empty.short == (
        "the gensets left lack 4 MWh of the critical load over the ride-through time, and the batteries "
        "hold 0 MWh for it"
    )


def test_a_battery_good_for_one_hour_does_not_cover_four():
    assert passes(start(11.0, [battery()], shortfall_mwh=1.0, ride_through_mwh=1.5))
    assert not start(
        11.0, [battery()], shortfall_mwh=4.0, ride_through_mwh=1.5
    ).complete


def test_the_same_megawatt_hours_are_not_counted_for_the_load_steps_and_for_the_load():
    """
    4 MWh are missing over the ride-through time. The battery also answers every load step by its droop, so exactly
    4 MWh are too little by what those answers take, and 4.1 MWh are enough.
    """
    res = start(11.0, [battery()], shortfall_mwh=4.0, ride_through_mwh=4.0)
    assert (
        not res.complete
        and "cover the 4 MWh missing" in res.short
        and "but not the" in res.short
    )
    assert passes(start(11.0, [battery()], shortfall_mwh=4.0, ride_through_mwh=4.1))


def test_the_battery_carries_only_the_missing_megawatt_and_answers_each_step_on_top(
    monkeypatch,
):
    seen, real = [], F._block_run
    monkeypatch.setattr(
        F,
        "_block_run",
        lambda units, *a, **k: (
            seen.append({u.name: u.p0 for u in units}) or real(units, *a, **k)
        ),
    )
    res = start(11.0, [battery()], shortfall_mwh=4.0, ride_through_mwh=5.0)
    assert [s["B"] for s in seen] == pytest.approx([0.0, 1.0, 1.0, 1.0, 1.0])
    assert [s["G"] for s in seen] == pytest.approx([0.0, 1.5, 4.0, 6.5, 9.0])
    assert res.leans == "rests on the battery B, with 9.0 MW to spare"
    # 2.5 MW on 5 + 5 MW/Hz settles 0.25 Hz low, on the genset alone 0.5 Hz
    assert res.blocks[0].df_qss_hz == pytest.approx(-0.25, abs=1e-3)


def test_a_start_with_nothing_to_spare_says_so():
    """10 + 1 MW for 10.98 MW: 0.02 MW are left, shown as none; without a battery there is nothing to say."""
    one = dataclasses.replace(battery(p_n=1.0), i_max_mw=1.0)
    assert (
        start(10.98, [one], shortfall_mwh=1.0, ride_through_mwh=5.0).leans
        == "rests on the battery B, with 0.0 MW to spare"
    )
    assert (
        start(10.0, [one]).leans == ""
        and start(10.98, [one], shortfall_mwh=1.0, ride_through_mwh=0.0).leans == ""
    )


def test_the_energy_of_the_load_steps_is_what_the_battery_gives_until_each_has_settled():
    """Two equal blocks on a genset and a battery with room for both: twice the battery's part of one."""
    units = [dataclasses.replace(u, p0=0.0, join_s=0.0) for u in (cold(), battery())]
    run = (0.1, 0.05, 500.0, 60.0, 5e-3, F.F0, True)
    _, times, _, complete, given = F._e4_pickup(units, [2.5, 2.5], *run)
    one = F.simulate(units, F.step(2.5), t_end=20.0, dt=5e-3)
    until = one.t <= times[1] + 1e-9
    mws = float(((one.dp["B"][until][1:] + one.dp["B"][until][:-1]) / 2.0 * 5e-3).sum())
    assert complete and mws > 0.1
    assert given * 3600.0 == pytest.approx(2.0 * mws, rel=1e-6)


def test_only_charged_grid_forming_batteries_of_the_ride_through_take_part():
    from types import SimpleNamespace

    import pandas as pd

    names = ["IN", "OUT", "EMPTY", "FOLLOWS"]
    units = [dataclasses.replace(battery(), name=n) for n in names]
    units[3] = dataclasses.replace(units[3], model="none")
    site = SimpleNamespace(units=pd.DataFrame({"e_mwh": 10.0}, index=names))
    rows = pd.DataFrame({"unit_id": names, "soc_start_mwh": [5.0, 5.0, 0.0, 5.0]})
    named = {"ride_through_storage": ["IN", "EMPTY", "FOLLOWS"]}
    assert [u.name for u in F._ride_through(site, named, units, rows)] == ["IN"]
    assert F._ride_through(site, named, units, None) == []
    assert F._ride_through(site, {"ride_through_storage": None}, units, rows) == []


def test_a_battery_takes_no_part_where_the_gensets_are_enough():
    assert start(5.0, [battery()], shortfall_mwh=0.0, ride_through_mwh=5.0).blocks[
        0
    ].df_qss_hz == pytest.approx(-0.5, abs=1e-3)


def test_the_lasting_share_and_the_answer_to_a_step_stay_within_the_batterys_power():
    """A battery of 1 MW gives the missing 1 MW from the first block on, so nothing is left for the steps."""
    seen, real = [], F.simulate

    def watched(units, *a, **k):
        tr = real(units, *a, **k)
        seen.append(
            max(u.p0 + float(tr.dp[u.name].max()) for u in units if u.name == "B")
        )
        return tr

    F.simulate = watched
    try:
        small = dataclasses.replace(battery(p_n=1.0), i_max_mw=1.0)
        start(11.0, [small], shortfall_mwh=4.0, ride_through_mwh=5.0)
    finally:
        F.simulate = real
    assert max(seen) <= 1.0 + 1e-9


def test_a_shortfall_beyond_the_batteries_power_fails_and_says_so():
    res = start(
        12.0,
        [dataclasses.replace(battery(p_n=1.0), i_max_mw=1.0)],
        shortfall_mwh=1.0,
        ride_through_mwh=9.0,
    )
    assert not res.complete
    assert (
        res.short
        == "the gensets left and the batteries carry 11 MW of the 12 MW of critical load"
    )


@pytest.mark.parametrize("held, lacks", [(9.0, math.nan), (math.nan, 1.0)])
def test_one_unknown_energy_is_enough_to_fail(held, lacks):
    res = start(11.0, [battery()], shortfall_mwh=lacks, ride_through_mwh=held)
    assert not res.complete and res.short.endswith("stored energy is not known")


def test_a_block_that_has_not_settled_when_the_run_ends_stops_the_start():
    """The genset swings for seconds; a run of half a second shows no settled frequency, whatever it ends at."""
    res = F.e4_ups_bridged([cold()], [2.5] * 4, load=5.0, t_end=0.5)
    assert not res.complete and len(res.blocks) == 1
    ride = dict(batteries=[battery()], shortfall_mwh=4.0, ride_through_mwh=5.0)
    leaning = F.e4_ups_bridged([cold()], [2.5] * 5, load=11.0, t_end=0.2, **ride)
    assert not leaning.complete and leaning.leans == ""


def test_a_ups_rated_below_its_load_does_not_bridge_however_long_it_lasts():
    (fits,), (short,) = (
        start(5.0, ups=[("U", 6.0, 60.0, rated)]).bridge for rated in (6.0, 5.0)
    )
    assert fits.ok and not short.ok and short.autonomy_s > short.needed_s


def test_an_unknown_energy_is_not_counted_on():
    res = start(11.0, [battery()])
    assert not res.complete and res.short.endswith(
        "the batteries' stored energy is not known"
    )


def test_a_genset_that_is_half_available_counts_with_half():
    """The solve sees 5 of the 10 MW at this hour: 3 of the 8 MW are missing, which the nameplate does not show."""
    kw = dict(shortfall_mw=3.0, shortfall_mwh=12.0)
    assert (
        start(8.0, **kw).short
        == "the gensets left carry 5 MW of the 8 MW of critical load"
    )
    assert start(8.0, [battery()], ride_through_mwh=0.0, **kw).short.startswith(
        "the gensets left lack 12 MWh"
    )
    good = start(8.0, [battery()], ride_through_mwh=13.0, **kw)
    assert passes(good) and good.leans == "rests on the battery B, with 7.0 MW to spare"


def test_the_gensets_give_no_more_than_the_hour_makes_available(monkeypatch):
    seen, real = [], F._block_run

    def watched(units, *a, **k):
        tr = real(units, *a, **k)
        seen.append(
            max(u.p0 + float(tr.dp[u.name].max()) for u in units if u.name == "G")
        )
        return tr

    monkeypatch.setattr(F, "_block_run", watched)
    small = dataclasses.replace(
        battery(p_n=3.0), i_max_mw=3.0
    )  # full from the first blocks on
    start(8.0, [small], shortfall_mw=3.0, shortfall_mwh=12.0, ride_through_mwh=13.0)
    assert max(seen) == pytest.approx(5.0, abs=1e-6)


def test_a_shortfall_beyond_the_load_leaves_the_whole_load_to_the_battery():
    """With the unit that is out counted whole, the solve can miss more than the load itself."""
    res = start(
        8.0, [battery()], shortfall_mw=10.0, shortfall_mwh=10.0, ride_through_mwh=11.0
    )
    assert passes(res) and res.leans == "rests on the battery B, with 2.0 MW to spare"


@pytest.mark.parametrize(
    "p_n, unit_mw, engines",
    [
        (25.0, 10.0, 3),
        (30.0, 10.0, 3),
        (10.0, 10.0, 1),
        (10.0, 20.0, 1),
        (10.0, math.nan, 1),
        (10.0, 0.0, 1),
    ],
)
def test_a_genset_has_as_many_engines_as_its_unit_size_makes(p_n, unit_mw, engines):
    assert F._engines(cold(p_n=p_n, unit_mw=unit_mw)) == engines


@pytest.mark.parametrize(
    "k, ready",
    [
        (0, 38.0),  # all four: 30 + 1 + 2 + 2 + 3
        (1, 37.0),  # the small quick one is out, not a 5 MW engine of BIG (36 s)
        (2, 35.0),  # it and one of BIG
        (3, 33.0),  # the slowest alone, though the largest units are BIG's
        (4, math.inf),
    ],
)
def test_the_bus_waits_the_longest_over_the_units_that_can_be_out(k, ready):
    gens = [
        cold("QUICK", p_n=1.0, start=5.0, sync=1.0),
        cold("BIG", p_n=10.0, start=10.0, sync=2.0, unit_mw=5.0),
        cold("SLOW", p_n=2.0, start=30.0, sync=3.0),
    ]
    assert F._longest_ready(gens, k) == ready
    if k == 1:
        res = F.e4_ups_bridged(
            gens, [1.0], [("U", 1.0, 1.0)], redundancy_n=1, dt=1e-2, t_end=30.0
        )
        # the load check still leaves out the largest unit
        assert res.ready_s == ready and res.dropped == ["BIG: 1 x 5 MW"]
        assert res.bridge[0].needed_s == ready


def test_the_start_needs_the_pickup_blocks():
    with pytest.raises(ContractError, match="pickup blocks"):
        start(5.0, blocks=())


def test_a_later_hour_of_the_ride_through_time_counts_as_well():
    """The gensets carry this hour; what the next hours lack must be stored all the same."""
    assert not start(
        8.0, shortfall_mw=0.0, shortfall_mwh=2.0, ride_through_mwh=1.0
    ).complete
    assert passes(start(8.0, shortfall_mw=0.0, shortfall_mwh=2.0, ride_through_mwh=2.0))


def test_a_battery_empty_only_at_the_end_of_the_hour_still_counts_with_what_it_holds_at_the_start():
    b = dataclasses.replace(battery(), e_out=0.0)
    assert passes(start(11.0, [b], shortfall_mwh=1.0, ride_through_mwh=5.0))


def test_with_no_genset_left_the_start_fails_and_the_study_goes_on(monkeypatch):
    res = start(5.0, redundancy_n=1, ups=[("U", 1.0, 100.0)])
    assert (
        not res.complete
        and res.short == "no genset is left to start with G out"
        and not res.bridge[0].ok
    )
    assert start(0.0, redundancy_n=1).complete
    # a period in which the only genset built is the one that fails: the file's check counts all periods together
    monkeypatch.setattr(F, "_remove_units", lambda gens, k: ([], ["GEN1"]))
    ih, iu = tables([5.0, 0.0])
    st = F.campus_frequency_study(
        campus(),
        hourly(),
        [(2030, 0), (2030, 1)],
        island_unit_hourly=iu,
        island_hourly=ih,
    )
    a, b = st.events[st.events["event"] == "E4"].to_dict("records")
    assert (
        F.failed(a["ok"])
        and a["binding"].startswith(f"{F.NOT_CARRIED}: no genset is left")
        and a["blocks"] == 2
    )
    assert b["binding"] == F.NO_CRITICAL_LOAD


def test_hours_that_share_blocks_keep_their_own_energy():
    cache = {}
    assert start(
        11.0, [battery()], shortfall_mwh=4.0, ride_through_mwh=5.0, cache=cache
    ).complete
    n = len(cache)
    assert not start(
        11.0, [battery()], shortfall_mwh=4.0, ride_through_mwh=1.0, cache=cache
    ).complete
    assert not start(
        11.0, [battery()], shortfall_mwh=9.0, ride_through_mwh=5.0, cache=cache
    ).complete
    assert start(
        11.0, [battery()], shortfall_mwh=1.0, ride_through_mwh=5.0, cache=cache
    ).complete
    assert n < len(cache)  # judged on the gensets alone, those are other blocks
    before = len(cache)
    start(5.0, cache=cache)
    start(7.0, cache=cache)  # its first two blocks are the 5 MW hour's
    assert len(cache) == before + 1


# ── the time the UPS has to last ───────────────────────────────────────────


def test_every_unit_is_synchronised_after_the_other_and_the_ups_has_to_last_for_all_of_them():
    """Three units of 5 MW, one out: 10 s start, then 2 x 5 s. A UPS good for one synchronising (15 s) is too small."""
    three = [cold(p_n=15.0, unit_mw=5.0)]
    res = start(
        1.0,
        gens=three,
        redundancy_n=1,
        ups=[("ONE", 6.0, 6.0 * 16.0 / 3600.0), ("TWO", 6.0, 6.0 * 21.0 / 3600.0)],
    )
    assert res.ready_s == 20.0
    assert [(b.ups, b.needed_s, b.ok) for b in res.bridge] == [
        ("ONE", 20.0, False),
        ("TWO", 20.0, True),
    ]


# ── the study ──────────────────────────────────────────────────────────────


def campus(**req):
    from gridspine.ingest.campus import build_campus

    s = ups_campus_spec(scenarios=("ups_bridged",))
    s["campus"]["island"].update({"pickup_blocks": t([2.5] * 5), **req})
    return build_campus(s)


def tables(load, shortfall=0.0, held=0.0):
    ih, iu = island_tables(online=(1.0, 1.0))
    ih = ih[ih["scenario"] == "seamless"].assign(
        scenario="ups_bridged",
        critical_load_mw=load,
        shortfall_mw=0.0,
        shortfall_mwh=shortfall,
        ride_through_mwh=held,
        outage_lacks_mw=0.0,
        outage_bridge_mwh=0.0,
        outage_step_h=1.0,
        outage_wraps=1.0,
    )
    return validate_island_hourly(ih[list(ISLAND_HOURLY_COLUMNS)]), iu


def test_each_hour_of_the_study_picks_up_its_own_load():
    ih, iu = tables([4.0, 7.0])
    st = F.campus_frequency_study(
        campus(),
        hourly(),
        [(2030, 0), (2030, 1)],
        island_unit_hourly=iu,
        island_hourly=ih,
    )
    e4 = st.events[st.events["event"] == "E4"]
    assert {h: list(g["dp_mw"]) for h, g in e4.groupby("hour")} == {
        0: [2.5, 1.5],
        1: [2.5, 2.5, 2.0],
    }
    assert {h: set(g["blocks"]) for h, g in e4.groupby("hour")} == {0: {2}, 1: {3}}
    assert e4["pickup_complete"].all()
    notes = list(e4[e4["hour"] == 0]["note"])
    assert (
        notes[0].startswith(
            "takes every genset unit left as synchronised before the first block"
        )
        and notes[1] == ""
    )
    # stated: 600 s, longer than the start and the pickup; where only 1 s is stated, the start decides
    assert set(st.bridge["needed_for"]) == {F.NEEDED_STATED} and set(
        st.bridge["needed_s"]
    ) == {600.0}
    st = F.campus_frequency_study(
        campus(bridge_s=t(1.0)),
        hourly(),
        [(2030, 0)],
        island_unit_hourly=iu,
        island_hourly=ih,
    )
    assert (
        set(st.bridge["needed_for"]) == {F.NEEDED_START}
        and st.bridge["needed_s"].iloc[0] > 15.0
    )


def test_an_hour_without_critical_load_is_not_judged_and_not_failed():
    ih, iu = tables([0.0, 0.0])
    st = F.campus_frequency_study(
        campus(), hourly(), [(2030, 0)], island_unit_hourly=iu, island_hourly=ih
    )
    (row,) = st.events[st.events["event"] == "E4"].to_dict("records")
    assert (
        row["binding"] == F.NO_CRITICAL_LOAD
        and not F.failed(row["ok"])
        and not F.passed(row["ok"])
    )


def test_an_hour_whose_shortfall_the_solve_did_not_give_is_not_checked():
    """The gensets' rating carries the 1 MW, but one that is only partly available could not."""
    ih, iu = tables([1.0, 1.0])
    ih.loc[ih["hour"] == 1, "shortfall_mw"] = math.nan
    st = F.campus_frequency_study(
        campus(),
        hourly(),
        [(2030, 0), (2030, 1)],
        island_unit_hourly=iu,
        island_hourly=ih,
    )
    last = st.events[st.events["event"] == "E4"].groupby("hour").tail(1)
    assert [r["ok"] for r in last.to_dict("records")] == [True, None]
    assert last["binding"].iloc[1].startswith(F.NOT_CHECKED)


def test_a_block_that_breaks_a_limit_fails_also_where_the_shortfall_is_not_known():
    """9 MW in steps of 2.5 MW change the frequency by more than 1 Hz/s."""
    ih, iu = tables([9.0, 9.0], shortfall=math.nan)
    ih["shortfall_mw"] = math.nan
    st = F.campus_frequency_study(
        campus(), hourly(), [(2030, 0)], island_unit_hourly=iu, island_hourly=ih
    )
    last = st.events[st.events["event"] == "E4"].iloc[-1]
    assert last["pickup_complete"] and F.failed(last["ok"])
    assert "RoCoF" in last["binding"] and F.NOT_CHECKED not in last["binding"]


def test_the_studys_ride_through_battery_makes_up_for_the_gensets_with_the_energy_of_the_table():
    def e4(held):
        ih, iu = tables([11.0, 11.0], shortfall=4.0, held=held)
        st = F.campus_frequency_study(
            campus(), hourly(), [(2030, 0)], island_unit_hourly=iu, island_hourly=ih
        )
        return st.events[st.events["event"] == "E4"]

    assert (
        e4(9.0)["pickup_complete"].all()
        and "rests on the battery BESS1" in e4(9.0).iloc[-1]["note"]
    )
    for rows, lacks in (
        (e4(1.0), "the batteries hold 1 MWh"),
        (e4(math.nan), "energy is not known"),
    ):
        assert not rows["pickup_complete"].any() and F.failed(rows.iloc[-1]["ok"])
        assert f"{F.NOT_CARRIED}: the gensets left" in rows.iloc[-1]["binding"]
        assert lacks in rows.iloc[-1]["binding"]


def test_a_table_from_before_the_ride_through_columns_still_reads():
    ih, _ = tables([4.0, 7.0])
    old = validate_island_hourly(ih.drop(columns=list(ISLAND_RIDE_COLUMNS)))
    assert old["shortfall_mwh"].isna().all() and list(old.columns) == list(
        ISLAND_HOURLY_COLUMNS
    )


def test_a_ride_through_time_with_two_values_matters_only_where_the_start_rests_on_the_battery():
    """One hour in the settings, four in the campus file: the energy in the solve's table is that of one of them."""
    unclear = F.two_values({"sustained_h": (1.0, 4.0)})
    for load, shortfall, held, rests in (
        (4.0, 0.0, 0.0, False),
        (11.0, 4.0, 9.0, True),
        (11.0, 4.0, 1.0, True),
    ):
        ih, iu = tables([load, load], shortfall=shortfall, held=held)
        st = F.campus_frequency_study(
            campus(),
            hourly(),
            [(2030, 0)],
            island_unit_hourly=iu,
            island_hourly=ih,
            unclear=unclear,
        )
        e4 = st.events[st.events["event"] == "E4"]
        said = (
            e4["binding"]
            .astype(str)
            .str.contains("sustained ride-through: 1 h and 4 h")
        )
        assert len(e4) and len(st.bridge)
        assert (said == rests).all() and (e4["ok"].isna() == rests).all()
        assert (e4["pickup_complete"].isna() == rests).all() and (
            st.bridge["ok"].isna() == rests
        ).all()


def test_a_list_of_names_with_two_values_is_said_in_words():
    held = F.two_values({"ride_through_storage": (["bat_1", "bat_2"], [])})
    text = str(held["ride_through_storage"])
    assert text.endswith("the ride-through storage: bat_1 / bat_2 and none")
