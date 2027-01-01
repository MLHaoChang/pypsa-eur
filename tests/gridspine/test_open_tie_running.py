"""
E2, E3 and E5 at an hour whose tie is open (owner, 2026-12-22,
OFFGRID-DIESEL-1): only the gensets that run in the hour count. A stopped one
cannot start within the first second. An hour with the tie closed keeps every
built genset, joined.

Oracles: the events run by hand on the running units; the island flow of the
running units; hours built so that an idle diesel is the only former, or the
only help. The campus is ``test_campus_island_frequency_driver``'s: BESS1
(20 MW droop grid former), PV1 (15 MW), GEN1 (10 MW droop, 3 MW minimum load,
5 MW load step), DC_LOAD.
"""

import json
import math

import pandas as pd
import pytest

from gridspine.drivers import campus_study as D
from gridspine.ingest.campus import build_campus
from gridspine.schema.contracts import ContractError
from gridspine.schema.island import ISLAND_UNIT_HOURLY_CSV
from gridspine.static import frequency as F
from gridspine.static import gfm_tuning as T
from gridspine.static import island_hours as IH
from gridspine.static.island_flow import island_flow
from tests.gridspine.test_campus_island_frequency_driver import campus_spec, write_run
from tests.gridspine.test_island_schema import t

HOUR = (2030, 0)
START = ["E2", "E3", "E5"]


def spec_(blocks=2.0, former=True, gen2=False, scenarios=("seamless",)):
    s = campus_spec(scenarios=scenarios)
    s["campus"]["island"]["pickup_blocks"] = t([blocks])
    if not former:
        s["campus"]["units"]["BESS1"]["island"] = {
            "control": "gfl_pq",
            "pf_rated": t(0.95),
        }
    if gen2:
        s["campus"]["units"]["GEN2"] = json.loads(
            json.dumps(s["campus"]["units"]["GEN1"])
        )
    return s


def rows_(load=20.0, pv=10.0, gen=0.0, bess=10.0, gen2=None):
    p = {"DC_LOAD": -load, "BESS1": bess, "PV1": pv, "GEN1": gen, "UPS1": 0.0}
    if gen2 is not None:
        p["GEN2"] = gen2
    return pd.DataFrame({"unit_id": list(p), "p_mw": list(p.values()), "status": 1})


def alone():
    """
    BESS1 alone at 4 MW: its own trip leaves no former, so the hour fails.
    GEN1 at 3 MW beside it covers that trip, and the battery covers GEN1's.
    """
    return rows_(load=12.0, pv=8.0, bess=4.0)


def study(s, rows, tie_open=(HOUR,)):
    camp = build_campus(s)
    hourly = rows.assign(period=HOUR[0], hour=HOUR[1])
    return camp, F.campus_frequency_study(camp, hourly, [HOUR], tie_open=tie_open)


def base(st):
    ev = st.events
    return ev[ev["event"].isin(START) & ev["i_max_pu"].isna()].set_index("event")


# ── the rule ────────────────────────────────────────────────────────────────


def test_an_idle_genset_is_out_of_an_open_tie_hour_and_in_a_closed_one():
    s, rows = spec_(), rows_()
    camp, opened = study(s, rows)
    _, closed = study(s, rows, tie_open=())
    limits, _ = F._limits(camp)
    floor = F.trip_floor(limits, F.equipment(camp))
    every = F.units_from_campus(camp, rows, online=F.built(rows), cold={"GEN1"})
    for st, online in ((opened, F.built(rows) - {"GEN1"}), (closed, F.built(rows))):
        i4 = island_flow(camp, rows, online=online)
        units = F._island_units([u for u in every if u.name in online], i4)
        m = F.metrics(F.e2_load_step(units, 2.0, t_end=20.0, dt=1e-3, floor=floor))
        assert base(st).at["E2", "nadir_hz"] == pytest.approx(m.nadir_hz, abs=1e-12)
        assert base(st).at["E2", "df_qss_hz"] == pytest.approx(m.df_qss_hz, abs=1e-12)
    # two formers share the step on the grid; the battery alone takes it off the grid
    assert base(opened).at["E2", "df_qss_hz"] < base(closed).at["E2", "df_qss_hz"] < 0
    assert opened.losses.at[0, "i4_viable"]


def test_a_running_genset_counts_the_same_whatever_the_tie():
    rows = rows_(gen=5.0, bess=5.0)
    _, opened = study(spec_(), rows)
    _, closed = study(spec_(), rows, tie_open=())
    pd.testing.assert_frame_equal(base(opened), base(closed), check_dtype=False)


def test_the_current_limit_reruns_leave_the_idle_genset_out_too():
    _, opened = study(spec_(), rows_())
    ev = opened.events
    reruns = ev[(ev["event"] == "E2") & ev["i_max_pu"].notna()]
    assert len(reruns) and set(reruns["df_qss_hz"].round(9)) == {
        round(base(opened).at["E2", "df_qss_hz"], 9)
    }


# ── a genset of several units ────────────────────────────────────────────────


def several(unit_mw=2.5, **kw):
    s = spec_(**kw)
    s["campus"]["units"]["GEN1"]["island"]["unit_mw"] = t(unit_mw)
    return s


@pytest.mark.parametrize(
    "p_mw, unit_mw, rating",
    [
        (2.4, 2.5, 2.5),  # just under one unit, and just over it
        (2.5, 2.5, 2.5),
        (2.502, 2.5, 2.5),  # within 0.1 % of a unit
        (2.503, 2.5, 5.0),
        (0.02, 2.5, 2.5),
        (9.0, 2.5, 10.0),
        (10.4, 2.5, 10.0),  # never more than it has
        (9.5, 3.0, 10.0),  # 3 x 3 MW does not carry it: the whole 10 MW
        (5.0, 10.0, 10.0),  # one unit
        (5.0, None, 10.0),
    ],
)
def test_the_fewest_units_that_carry_the_dispatch_run(p_mw, unit_mw, rating):
    camp = build_campus(several(unit_mw) if unit_mw else spec_())
    assert F._running_share(camp, "GEN1", p_mw) * 10.0 == pytest.approx(rating)


def test_an_open_tie_hour_counts_the_running_units_as_a_genset_of_their_size():
    """2 of 4 units of 2.5 MW at 5 MW are one genset of 5 MW, in every event and in the island flow."""
    small = spec_()
    small["campus"]["units"]["GEN1"]["p_mw"] = t(5.0)
    mva = small["campus"]["units"]["GEN1"]["s_mva"]["value"]
    small["campus"]["units"]["GEN1"]["s_mva"] = t(mva / 2.0)
    rows = rows_(gen=4.5, bess=5.5)
    _, four = study(several(), rows)
    _, two = study(small, rows)
    _, whole = study(spec_(), rows)
    cols = ["dp_mw", "rocof0_hz_per_s", "nadir_hz", "df_qss_hz"]
    got, want = (base(x)[cols].astype(float) for x in (four, two))
    pd.testing.assert_frame_equal(got, want, rtol=1e-6)
    assert four.losses.at[0, "dp_ac_mw"] == pytest.approx(
        two.losses.at[0, "dp_ac_mw"], abs=1e-6
    )
    assert (
        base(whole).at["E2", "df_qss_hz"] > got.at["E2", "df_qss_hz"]
    )  # as a whole it was stiffer


def test_a_closed_tie_hour_keeps_every_unit_of_a_genset():
    rows = rows_(gen=4.5, bess=5.5)
    _, one = study(spec_(), rows, tie_open=())
    _, four = study(several(), rows, tie_open=())
    pd.testing.assert_frame_equal(base(one), base(four), check_dtype=False)


def test_one_unit_of_an_idle_genset_is_what_is_kept_running():
    """GEN1's minimum load is 30 %: 3 MW as one machine, 1.5 MW for one of two 5 MW units."""
    _, st = study(several(5.0), rows_(load=10.0, pv=8.0, bess=2.0))
    (h,) = st.keep_running.to_dict("records")
    assert h["unit"] == "GEN1" and h["p_mw"] == pytest.approx(1.5)
    assert h["units"] == 1 and h["note"] == F.KEEP_HELPS


def test_the_first_number_of_units_that_passes_is_named():
    """A 12 MW block is beyond the battery's room and one 2.5 MW unit's load step."""
    s = several(blocks=2.0)
    camp = build_campus(s)
    rows = rows_(gen=0.0)
    got = F._keep_options(camp, rows, {"GEN1"})
    # 1, 2, 3 and 4 units, each at its own minimum load of 30 %
    assert [(more, g, n) for more, _, g, n in got] == [
        (n, "GEN1", n) for n in (1, 2, 3, 4)
    ]
    assert [mw for _, mw, _, _ in got] == pytest.approx([0.75, 1.5, 2.25, 3.0])


def test_the_idle_units_of_a_running_genset_are_tried_at_its_dispatch_or_their_minimum_load():
    camp = build_campus(several())
    got = F._keep_options(camp, rows_(gen=2.0), set())
    assert [(more, n) for more, _, _, n in got] == [(1, 2), (2, 3), (3, 4)]
    assert [mw for _, mw, _, _ in got] == pytest.approx([2.0, 2.25, 3.0])


def test_the_fewest_units_more_come_first_whichever_genset_they_belong_to():
    s = several(gen2=True)
    s["campus"]["units"]["GEN2"]["island"]["unit_mw"] = t(5.0)
    got = F._keep_options(build_campus(s), rows_(gen=0.0, gen2=0.0), {"GEN1", "GEN2"})
    assert [(more, g) for more, _, g, _ in got][:4] == [
        (1, "GEN1"),
        (1, "GEN2"),
        (2, "GEN1"),
        (2, "GEN2"),
    ]


@pytest.mark.parametrize("tie_open", [(HOUR,), ()])
def test_the_rebuilt_events_of_a_genset_of_several_units_reproduce_the_study(tie_open):
    s, rows = one_unit_holds()
    camp, st = study(s, rows, tie_open=tie_open)
    assert st.unit_trips.set_index("unit").at["GEN1", "trips"] == (
        "1 of 3 units trips"
        if tie_open
        else "1 of 3 units carrying the output trips · 4 units run in all"
    )
    hourly = rows.assign(period=HOUR[0], hour=HOUR[1])
    ctx = {}
    # E3: the genset's trip, whichever source's trip decides the hour
    rebuilt = [
        *((e, r) for e, r in base(st).iterrows() if e != "E3"),
        ("E3", st.unit_trips[st.unit_trips["unit"] == "GEN1"].iloc[0]),
    ]
    for event, r in rebuilt:
        row = r.rename(None).to_dict() | {"event": event}
        args = (camp, hourly, None, row, ctx, (1e-3, 20.0), (5e-3, 10.0))
        units, run, (_, t_end) = F._event_run(*args, tie_open=set(tie_open))
        m = F.metrics(run(units, t_end))
        assert m.nadir_hz == pytest.approx(r["nadir_hz"], abs=1e-12), event


# ── the unit that trips (owner, UNIT-TRIP-1) ─────────────────────────────────


def genset(p0=9.0, p_n=12.0, unit_mw=3.0, name="G", **kw):
    return F.Unit(
        name,
        "genset",
        p0,
        p_n,
        s_n=1.25 * p_n,
        r=0.04,
        h=1.5,
        step_mw=0.5 * p_n,
        ramp_mw_per_s=0.2 * p_n,
        unit_mw=unit_mw,
        **kw,
    )


def bess(p0, p_n=20.0, name="B"):
    return F.Unit(name, "gfm_vsm", p0, p_n, s_n=p_n, p_min=-p_n, r=0.04, h=4.0)


def test_one_of_three_running_units_loses_a_third_of_the_output():
    """9 MW on 3 x 3 MW, the tie open: 3 MW lost, 6 MW on two units of 3 MW stay."""
    trip = F.unit_out(genset(p_n=9.0), True)
    assert (trip.mw, trip.rating_mw, trip.trips) == (
        pytest.approx(3.0),
        3.0,
        "1 of 3 units trips",
    )
    left = trip.left
    assert [
        left.p0,
        left.p_n,
        left.s_n,
        left.step_mw,
        left.ramp_mw_per_s,
    ] == pytest.approx([6.0, 6.0, 7.5, 3.0, 1.2])
    assert left.h == 1.5 and left.k() == pytest.approx(6.0 / (0.04 * 50.0))


def test_with_the_tie_closed_the_loss_is_over_the_units_that_carry_the_output():
    """6 MW on 4 x 3 MW joined: two units carry it, so 3 MW go, not 1.5; three units stay."""
    trip = F.unit_out(genset(p0=6.0), False)
    assert (
        trip.mw == pytest.approx(3.0)
        and trip.trips == "1 of 2 units carrying the output trips · 4 units run in all"
    )
    assert (trip.left.p0, trip.left.p_n) == pytest.approx((3.0, 9.0))


def test_one_unit_carrying_the_output_of_four_names_both_numbers():
    """Beside "whole genset trips, 4 units" a bare "1 of 1 unit trips" would read as a genset of one unit."""
    trip = F.unit_out(genset(p0=2.0), False)
    assert (trip.mw, trip.trips) == (
        pytest.approx(2.0),
        "1 of 1 unit carrying the output trips · 4 units run in all",
    )
    assert (trip.left.p0, trip.left.p_n) == pytest.approx((0.0, 9.0))


def test_a_part_unit_leaves_the_largest_one_to_trip():
    """10 MW of 4 MW units is 4 + 4 + 2: at full output a 4 MW unit carries 4 MW."""
    trip = F.unit_out(genset(p0=10.0, p_n=10.0, unit_mw=4.0), True)
    assert trip.mw == pytest.approx(4.0) and trip.trips == "1 of 3 units trips"
    assert (trip.left.p0, trip.left.p_n) == pytest.approx((6.0, 6.0))


def test_a_genset_of_unknown_unit_size_goes_as_a_whole_and_says_so():
    trip = F.unit_out(genset(unit_mw=math.nan), True)
    assert (trip.mw, trip.left, trip.trips) == (9.0, None, F.WHOLE_GENSET)
    assert F.unit_out(genset(p0=2.0, p_n=3.0), True).trips == "1 of 1 unit trips"
    assert F.unit_out(bess(4.0), True) == F.UnitTrip("B", 4.0, 20.0)


def test_the_source_that_loses_most_in_one_trip_is_chosen_not_the_largest_total():
    units = [genset(), bess(4.0)]  # 9 MW in all, but 3 MW a unit
    assert F.largest_trip(units, True).name == "B"
    assert F.largest_trip([genset(unit_mw=math.nan), bess(4.0)], True).name == "G"
    assert F.largest_trip([genset(), bess(-4.0)], True).name == "B"
    assert (
        F.largest_trip([bess(3.0, 20.0), genset(p_n=9.0)], True).name == "B"
    )  # the larger rating at a tie
    assert F.largest_trip([F.Unit("U", "ups", 9.0, 9.0)], True) is None


def e3(st):
    """The genset's trip, one of those E3 tries (``unit_trips``), and the whole genset's."""
    trips = st.unit_trips
    assert base(st).at["E3", "unit"] in set(trips["unit"])
    return trips[trips["unit"] == "GEN1"].iloc[0], st.whole_genset


def test_the_study_trips_one_unit_and_shows_the_whole_genset_beside_it():
    """GEN1 at 7.4 MW on 3 x 2.5 MW beside BESS1 at 1 MW: a third is lost, against M of what stays."""
    rows = rows_(load=16.5, pv=8.0, gen=7.4, bess=1.1)
    camp, st = study(several(), rows)
    row, whole = e3(st)
    assert (row["unit"], row["trips"]) == ("GEN1", "1 of 3 units trips")
    i4, isl = F._island_start(
        camp,
        rows,
        F.units_from_campus(camp, rows, online=F.built(rows), cold=set()),
        set(),
        True,
    )
    g, b = (next(u for u in isl if u.name == n) for n in ("GEN1", "BESS1"))
    assert row["dp_mw"] == pytest.approx(g.p0 / 3.0)
    m = 2.0 / 3.0 * g.h * g.s_n + b.tau_f * b.p_n / (2.0 * b.r)
    assert row["rocof0_hz_per_s"] == pytest.approx(
        -row["dp_mw"] * 50.0 / (2.0 * m), rel=1e-6
    )
    assert whole["trips"].tolist() == ["whole genset trips, 3 units"] and whole[
        "event"
    ].tolist() == ["E3"]
    assert whole.at[0, "dp_mw"] == pytest.approx(g.p0)
    assert whole.at[0, "nadir_hz"] < row["nadir_hz"]


def test_with_the_tie_closed_one_unit_of_four_decides_and_the_whole_genset_stands_beside_it():
    """GEN1 at 2.4 MW joined with 4 x 2.5 MW beside a 1 MW battery: the same MW go, but three units stay."""
    s = several()
    s["campus"]["units"]["BESS1"].update(p_mw=t(1.0), s_mva=t(1.2))
    _, st = study(s, rows_(load=12.8, pv=10.0, gen=2.4, bess=0.4), tie_open=())
    row, whole = e3(st)
    assert (row["unit"], row["trips"]) == (
        "GEN1",
        "1 of 1 unit carrying the output trips · 4 units run in all",
    )
    assert whole["trips"].tolist() == ["whole genset trips, 4 units"]
    assert F.passed(row["ok"]) and F.failed(whole.at[0, "ok"])


def test_a_genset_of_unknown_size_keeps_the_whole_trip_and_has_one_row():
    rows = rows_(gen=7.4, bess=2.6)
    camp, st = study(spec_(), rows)
    row, whole = e3(st)
    assert row["trips"] == F.WHOLE_GENSET and whole.empty
    isl = F._island_start(
        camp,
        rows,
        F.units_from_campus(camp, rows, online=F.built(rows), cold=set()),
        set(),
        True,
    )[1]
    limits, _ = F._limits(camp)
    by_hand = F.metrics(
        F.e3_unit_trip(
            isl,
            "GEN1",
            t_end=20.0,
            dt=1e-3,
            floor=F.trip_floor(limits, F.equipment(camp)),
        )
    )
    assert (
        row["dp_mw"] == next(u.p0 for u in isl if u.name == "GEN1")
        and row["nadir_hz"] == by_hand.nadir_hz
    )


def test_one_running_unit_has_one_row():
    _, st = study(several(), rows_(gen=2.0, bess=8.0, pv=10.0))
    assert st.whole_genset.empty


def one_unit_holds():
    """Beside GEN1, 7.4 MW on 3 x 2.5 MW, a 6 MW battery covers the loss of a unit, not that of all three."""
    s = several(blocks=1.0)
    s["campus"]["units"]["BESS1"].update(p_mw=t(6.0), s_mva=t(6.6))
    return s, rows_(load=8.4, pv=0.0, gen=7.4, bess=1.0)


def test_the_loss_of_the_whole_genset_decides_nothing(tmp_path):
    s, rows = one_unit_holds()
    run = driver_run(tmp_path / "run", s, rows)
    out = D.island_frequency_campus(run)
    events = pd.read_csv(run / D.FREQ_EVENTS_CSV)
    unit = events[events["event"] == "E3"].set_index("hour")
    # with the tie closed the trip of one unit is the worst of the two sources' trips, and it passes
    for hour in (1, 2):
        assert (unit.at[hour, "unit"], unit.at[hour, "trips"]) == (
            "GEN1",
            "1 of 3 units carrying the output trips · 4 units run in all",
        ) and F.passed(unit.at[hour, "ok"])
        assert unit.at[hour, "tried"] == "fails for 0 of 2 sources"
    whole = pd.read_csv(run / D.FREQ_WHOLE_GENSET_CSV)
    open_ = whole[whole["hour"] == 0]
    assert open_["trips"].tolist() == ["whole genset trips, 3 units"]
    # with the tie closed every built unit counts
    assert set(whole[whole["hour"] > 0]["trips"]) == {"whole genset trips, 4 units"}
    assert whole["ok"].map(F.failed).all()
    # those hours pass: no list, no cut and no "keep running" knows of the separate case.
    # The open hour fails on the trip of the battery, a case of E3 itself.
    assert (unit.at[0, "unit"], unit.at[0, "tried"]) == (
        "BESS1",
        "fails for 1 of 2 sources",
    )
    assert out["failing_hours"] == [[2030, 0]] and out["not_viable_hours"] == []
    assert [k[:2] for k in out["keep_running"]] == [[2030, 0]]
    cuts = D.cuts_campus(run)
    assert set(cuts["hour"]) == {0} and set(cuts["event"]) == {"E3"}


# ── no hour drops out ───────────────────────────────────────────────────────


def test_an_hour_whose_only_former_is_idle_fails_each_check_with_the_reason():
    camp, st = study(spec_(former=False), rows_())
    b = base(st)
    assert list(b.index) == START
    assert all(F.failed(ok) for ok in b["ok"])
    assert b["binding"].str.startswith(F.NOT_VIABLE).all()
    assert b["binding"].str.contains("no reference").all()
    assert not st.losses.at[0, "i4_viable"]
    # on the grid the genset has joined, so today's rule judges the hour
    _, closed = study(spec_(former=False), rows_(), tie_open=())
    assert not base(closed)["binding"].astype(str).str.startswith(F.NOT_VIABLE).any()


def test_a_not_viable_hour_without_pv_has_no_pv_loss_row():
    _, st = study(spec_(former=False), rows_(pv=0.0, bess=20.0))
    assert list(base(st).index) == ["E2", "E3"]


def test_a_not_viable_hour_asks_for_a_running_former_not_a_cut():
    camp, st = study(spec_(former=False), rows_())
    hourly = rows_().assign(period=HOUR[0], hour=HOUR[1])
    cuts = F.propose_cuts(camp, hourly, st.events, tie_open=[HOUR])
    assert len(cuts) == 1 and not cuts["feasible"].any()
    assert cuts.at[0, "required"] == math.inf
    assert cuts.at[0, "binding"].startswith(F.NOT_VIABLE)
    assert "not a cut" in cuts.at[0, "note"]


# ── every rebuild is the study's own run ────────────────────────────────────


def test_the_rebuilt_open_tie_events_reproduce_the_studys_rows():
    camp, st = study(spec_(), alone())
    assert base(st).loc[["E2", "E5"], "nadir_hz"].notna().all()  # numbers to compare
    hourly = alone().assign(period=HOUR[0], hour=HOUR[1])
    ctx = {}
    for event, r in base(st).iterrows():
        units, run, (_, t_end) = F._event_run(
            camp,
            hourly,
            None,
            r.rename(None).to_dict() | {"event": event},
            ctx,
            (1e-3, 20.0),
            (5e-3, 10.0),
            tie_open={HOUR},
        )
        assert "GEN1" not in {u.name for u in units}
        m = F.metrics(run(units, t_end))
        for col in ("rocof0_hz_per_s", "nadir_hz", "df_qss_hz"):
            assert getattr(m, col) == pytest.approx(r[col], abs=1e-12, nan_ok=True), (
                event
            )


def driver_run(path, s, rows, tie_open=(True, False, False), hours=(0, 1, 2)):
    run = write_run(path, s, genset_online=0.0)
    hourly = pd.concat([rows.assign(period=2030, hour=h) for h in hours])
    hourly[["unit_id", "period", "hour", "p_mw", "status"]].to_csv(
        run / "campus_hourly.csv", index=False
    )
    pcc = pd.read_csv(run / "campus_pcc.csv").assign(tie_open=list(tie_open))
    pcc[pcc["hour"].isin(hours)].to_csv(run / "campus_pcc.csv", index=False)
    assert (run / ISLAND_UNIT_HOURLY_CSV).is_file()
    return run


def test_the_driver_passes_the_open_hours_to_the_cuts_and_the_gfm_search(
    tmp_path, monkeypatch
):
    run = driver_run(tmp_path / "run", spec_(blocks=12.0), rows_())
    D.island_frequency_campus(run)
    seen = []
    real = F._event_run

    def spy(*a, **k):
        out = real(*a, **k)
        if a[3]["hour"] == 0:  # the one with the tie open
            seen.append({u.name for u in out[0]})
        return out

    monkeypatch.setattr(F, "_event_run", spy)
    assert len(D.cuts_campus(run))
    assert seen and all("GEN1" not in names for names in seen)
    seen.clear()

    def no_search(cases, *a, **k):
        idle = [c for c in cases if c.key.startswith("2030 h0 ")]
        assert idle and all("GEN1" not in {u.name for u in c.units} for c in idle)
        raise T.SearchStopped("enough")

    monkeypatch.setattr(T, "recommend_gfm_settings", no_search)
    with pytest.raises(T.SearchStopped):
        D.gfm_settings_campus(run)
    assert seen


def test_the_gfm_search_names_the_hours_no_setting_can_help(tmp_path):
    s = spec_(former=False)
    run = driver_run(tmp_path / "run", s, rows_())
    D.island_frequency_campus(run)
    out = D.gfm_settings_campus(run, max_sims=5)
    (said,) = [x for x in out["excluded"] if "cannot form the island" in x]
    assert "2030 h0" in said and "more: the running" not in said


# ── what would help ─────────────────────────────────────────────────────────


def test_a_genset_kept_running_at_its_minimum_load_helps():
    _, st = study(spec_(), alone())
    assert F.failed(base(st).at["E3", "ok"]) and F.passed(base(st).at["E2", "ok"])
    (h,) = st.keep_running.to_dict("records")
    assert (h["period"], h["hour"], h["unit"]) == (2030, 0, "GEN1")
    assert h["p_mw"] == pytest.approx(3.0)


def test_when_no_single_genset_is_enough_the_study_says_so():
    # 40 MW is beyond the battery and the genset together
    _, st = study(spec_(blocks=40.0), rows_())
    (h,) = st.keep_running.to_dict("records")
    assert pd.isna(h["unit"]) and pd.isna(h["p_mw"])
    assert h["note"] == F.KEEP_NONE


def test_with_every_genset_running_there_is_none_to_keep():
    _, st = study(spec_(blocks=40.0), rows_(gen=5.0, bess=5.0))
    (h,) = st.keep_running.to_dict("records")
    assert pd.isna(h["unit"]) and h["note"] == F.KEEP_NO_IDLE


def test_a_site_without_a_genset_is_not_told_that_every_genset_runs():
    s = spec_(blocks=40.0)
    del s["campus"]["units"]["GEN1"]
    _, st = study(s, rows_().query("unit_id != 'GEN1'"))
    (h,) = st.keep_running.to_dict("records")
    assert pd.isna(h["unit"]) and h["note"] == "there is no genset to keep running"


def test_a_genset_of_another_period_is_not_running_in_this_one():
    rows = rows_()
    rows.loc[rows["unit_id"] == "GEN1", "status"] = 0
    _, st = study(spec_(blocks=40.0), rows)
    (h,) = st.keep_running.to_dict("records")
    assert h["note"] == F.KEEP_NO_GENSET


def _q8_reruns_fail(monkeypatch):
    real = F._start_events

    def failing(*a, **k):
        base_, reruns, traces, trips = real(*a, **k)
        assert reruns or a[-1] == ()  # the advice asks for none
        return base_, [{**r, "ok": False} for r in reruns], traces, trips

    monkeypatch.setattr(F, "_start_events", failing)


def test_a_rerun_at_another_current_limit_neither_asks_for_advice_nor_refuses_it(
    monkeypatch,
):
    _q8_reruns_fail(monkeypatch)
    _, st = study(spec_(), alone())  # E3 fails, and GEN1 kept running mends it
    assert st.keep_running["unit"].tolist() == ["GEN1"]
    _, st = study(
        spec_(), rows_(load=12.0, pv=8.0, gen=3.0, bess=1.0)
    )  # only the reruns fail
    assert not base(st)["ok"].map(F.failed).any() and st.keep_running.empty


def test_the_advice_is_the_same_where_the_branches_have_build_years():
    """The study puts the campus into the hour's period, and the search for advice needs it there too."""
    plain, years = spec_(), spec_()
    years["campus"]["transformers"]["TR2"]["build_year"] = t(HOUR[0])
    _, want = study(plain, alone())
    _, got = study(years, alone())
    assert got.keep_running["unit"].tolist() == ["GEN1"]
    assert got.keep_running.equals(want.keep_running)


def test_a_genset_the_others_cannot_make_room_for_is_not_advised():
    # GEN1's minimum load of 3 MW is more than the whole load
    _, st = study(spec_(blocks=40.0), rows_(load=2.0, pv=0.0, bess=2.0))
    assert st.keep_running["note"].tolist() == [F.KEEP_NONE]


def _start_with(monkeypatch, change):
    """``_island_start`` as the advice sees it: its units after ``change``; the hour's own check is untouched."""
    real, calls = F._island_start, []

    def start(*a, **k):
        i4, isl = real(*a, **k)
        calls.append(1)
        return (i4, isl) if len(calls) == 1 else (i4, change(isl))

    monkeypatch.setattr(F, "_island_start", start)


def test_a_genset_with_which_the_island_does_not_form_is_not_advised(monkeypatch):
    _start_with(monkeypatch, lambda isl: [])
    _, st = study(spec_(), alone())
    assert st.keep_running["note"].tolist() == [F.KEEP_NONE]


@pytest.mark.parametrize("short_mw, advised", [(0.005, True), (0.3, False)])
def test_a_genset_the_island_flow_pushes_below_its_minimum_load_is_not_advised(
    monkeypatch, short_mw, advised
):
    """GEN1 of 10 MW: 0.1 % of it, 0.01 MW, is rounding."""
    _start_with(
        monkeypatch,
        lambda isl: [
            F.dataclasses.replace(u, p0=u.p0 - short_mw) if u.name == "GEN1" else u
            for u in isl
        ],
    )
    camp, st = study(spec_(), alone())
    assert camp.units.at["GEN1", "p_mw"] == 10.0
    assert (st.keep_running["unit"].tolist() == ["GEN1"]) is advised


def test_the_share_of_a_genset_scales_its_limit_too():
    g = genset(p_n=12.0)
    half = F._scaled(F.dataclasses.replace(g, p_max=11.0), 0.5)
    assert (half.p_n, half.s_n, half.hi) == (6.0, g.s_n / 2, 5.5)


def _no_former(**kw):
    s = spec_(former=False, **kw)
    del s["campus"]["units"]["GEN1"]
    return s, rows_(pv=0.0, bess=20.0).query("unit_id != 'GEN1'")


def test_a_closed_tie_hour_without_a_former_has_no_current_limit_reruns():
    _, st = study(*_no_former(), tie_open=())
    assert not st.losses["i4_viable"].any() and st.events["i_max_pu"].isna().all()


@pytest.mark.parametrize(
    "tie_open, scenarios, named",
    [
        (True, ("seamless",), [[2030, 0]]),
        (False, ("seamless",), []),
        (True, ("ups_bridged",), []),
    ],
)
def test_only_an_open_tie_hour_of_the_ride_through_is_named_not_viable(
    tmp_path, tie_open, scenarios, named
):
    # a dead-bus start needs a genset: GEN1 is there, and stands still
    s, rows = (
        _no_former(scenarios=scenarios)
        if scenarios == ("seamless",)
        else (spec_(former=False, scenarios=scenarios), rows_(pv=0.0, bess=20.0))
    )
    run = driver_run(tmp_path, s, rows, tie_open=(tie_open, False, False))
    summary = D.island_frequency_campus(run)
    assert [e[:2] for e in summary["not_viable_hours"]] == named


@pytest.mark.parametrize(
    "gen, tie_open, there, mw",
    [
        (2.0, (HOUR,), True, 2.5),  # one unit of four runs
        (0.0, (HOUR,), False, None),  # none does: GEN1 is no source of the island
        (2.0, (), True, 10.0),  # E2, E3 and E5: every built unit has joined
    ],
)
def test_the_emt_flags_of_an_open_tie_hour_see_only_the_units_that_run(
    monkeypatch, gen, tie_open, there, mw
):
    real, seen = F.emt_inputs, []
    monkeypatch.setattr(
        F,
        "emt_inputs",
        lambda campus, rows: seen.append((campus, rows)) or real(campus, rows),
    )
    camp, _ = study(several(), rows_(gen=gen), tie_open=tie_open)
    assert len(seen) == (1 if tie_open else 2)  # on the grid E1 has its own, read first
    campus, rows = seen[-1]
    if not tie_open:
        assert seen[0][0].units.at["GEN1", "p_mw"] == pytest.approx(2.5)
    assert ("GEN1" in set(rows["unit_id"])) is there
    if there:
        got, built = campus.units.loc["GEN1"], camp.units.loc["GEN1"]
        assert got["p_mw"] == pytest.approx(mw)
        assert got["s_mva"] == pytest.approx(built["s_mva"] * mw / built["p_mw"])


def test_the_ledger_says_from_which_output_a_genset_runs():
    assert any("0.1 % of the rating of one of its units" in line for line in F.LEDGER)


def test_a_passing_hour_and_a_closed_tie_hour_get_no_advice():
    _, st = study(spec_(), rows_(load=12.0, pv=8.0, gen=3.0, bess=1.0))
    assert not base(st)["ok"].map(F.failed).any() and st.keep_running.empty
    _, closed = study(spec_(blocks=40.0), rows_(), tie_open=())
    assert closed.events["ok"].map(F.failed).any() and closed.keep_running.empty


def test_the_former_kept_running_makes_a_not_viable_hour_pass():
    _, st = study(spec_(former=False, blocks=2.0), rows_(pv=0.0, bess=20.0))
    (h,) = st.keep_running.to_dict("records")
    # GEN1 is then the only former: its own trip leaves none, so it is not enough alone
    assert pd.isna(h["unit"]) and h["note"] == F.KEEP_NONE


def test_the_genset_with_the_least_minimum_load_is_tried_first():
    s = spec_(gen2=True)
    s["campus"]["units"]["GEN2"]["island"]["p_min_pu"] = t(0.1)
    _, st = study(s, rows_(load=12.0, pv=8.0, bess=4.0, gen2=0.0))
    assert st.keep_running.at[0, "unit"] == "GEN2"
    assert st.keep_running.at[0, "p_mw"] == pytest.approx(1.0)


def test_an_unstated_minimum_load_is_said():
    s = spec_()
    del s["campus"]["units"]["GEN1"]["island"]["p_min_pu"]
    _, st = study(s, alone())
    h = st.keep_running.iloc[0]
    assert h["unit"] == "GEN1" and h["p_mw"] == 0.0
    assert "no minimum load is stated" in h["note"]


def test_room_is_made_by_the_running_gensets_first_then_the_battery_then_the_rest():
    camp = build_campus(spec_(gen2=True))

    def p(rows, mw):
        running = {"DC_LOAD", "BESS1", "PV1", "GEN2"}
        out = F._make_room(camp, rows, running, "GEN1", mw, {"GEN1": 1.0, "GEN2": 1.0})
        return None if out is None else dict(zip(out["unit_id"], out["p_mw"]))

    rows = rows_(load=20.0, pv=10.0, bess=5.0, gen2=5.0)
    got = p(rows, 3.0)  # GEN2 down to its own 3 MW, then the battery
    assert (got["GEN1"], got["GEN2"], got["BESS1"]) == pytest.approx((3.0, 3.0, 4.0))
    assert got["PV1"] == 10.0 and got["DC_LOAD"] == -20.0
    assert sum(got.values()) == pytest.approx(0.0)
    # a charging battery is not asked to charge more: the PV gives way
    got = p(rows_(load=8.0, pv=10.0, bess=-2.0, gen2=0.0), 3.0)
    assert (got["BESS1"], got["PV1"]) == pytest.approx((-2.0, 7.0))
    # nothing left to give way
    assert p(rows_(load=2.0, pv=2.0, bess=0.0, gen2=0.0), 3.0) is None


# ── the driver's summaries ──────────────────────────────────────────────────


def test_the_summary_names_the_rule_the_failing_hours_and_the_help(tmp_path):
    run = driver_run(tmp_path / "run", spec_(), alone())
    s = D.island_frequency_campus(run)
    assert tuple(s) == D.FREQ_SUMMARY_KEYS
    assert (s["running_rule"], s["event_rule"]) == (F.RUNNING_RULE, F.EVENT_RULE)
    assert [2030, 0] in s["failing_hours"] and s["not_viable_hours"] == []
    assert s["keep_running"] == [[2030, 0, "GEN1", None, 3.0, F.KEEP_HELPS]]
    assert json.loads((run / D.FREQ_SUMMARY_JSON).read_text()) == s
    ledger = " ".join(s["ledger"])
    for words in (
        "tie open",
        "start during the event is not credited",
        "the fewest that can carry",
    ):
        assert words in ledger


def test_a_not_viable_hour_is_a_failing_hour_with_its_reason(tmp_path):
    run = driver_run(tmp_path / "run", spec_(former=False), rows_(), hours=(0,))
    s = D.island_frequency_campus(run)
    assert s["failing_hours"] == [[2030, 0]]
    ((period, hour, reason),) = s["not_viable_hours"]
    assert (period, hour) == (2030, 0) and "no reference" in reason


def test_the_static_summary_carries_the_rule_and_keeps_every_built_unit(tmp_path):
    run = driver_run(tmp_path / "run", spec_(), rows_())
    s = D.island_static_campus(run)
    assert tuple(s) == IH.SUMMARY_KEYS and s["running_rule"] == F.RUNNING_RULE
    assert any("steady case" in x and "tie is open" in x for x in s["ledger"])


@pytest.mark.parametrize("key", ["running_rule", "event_rule", "hours_rule"])
@pytest.mark.parametrize("stored", ["an earlier rule", None])
def test_a_check_made_under_another_rule_proposes_nothing(tmp_path, stored, key):
    run = driver_run(tmp_path / "run", spec_(blocks=12.0), rows_())
    D.island_frequency_campus(run)
    path = run / D.FREQ_SUMMARY_JSON
    s = json.loads(path.read_text())
    s.pop(key)
    if stored:
        s[key] = stored
    path.write_text(json.dumps(s))
    for call in (D.cuts_campus, D.gfm_settings_campus):
        with pytest.raises(ContractError, match="earlier rule"):
            call(run)
    assert not (run / D.FREQ_CUTS_CSV).exists()


def test_what_responds_at_an_open_tie_hour_is_the_running_units_and_the_batteries(
    tmp_path,
):
    """2 MW on units of 2.5 MW: one of four responds, whatever is built; hour 1, its tie closed, is left out."""
    run = driver_run(tmp_path / "run", several(), rows_(gen=2.0))
    assert D.responding_mw(run, [HOUR, (2030, 1)]) == {
        HOUR: {"GEN1": (2.5, 10.0), "BESS1": (20.0, 20.0)}
    }
    run = driver_run(tmp_path / "off", several(), rows_(gen=0.0))
    assert D.responding_mw(run, [HOUR])[HOUR]["GEN1"] == (0.0, 10.0)
    assert D.responding_mw(run, []) == {}


def test_what_responds_reads_the_commitment_of_the_run(tmp_path, monkeypatch):
    run = driver_run(tmp_path, spec_(), rows_())
    real, seen = F._hour_units, []
    monkeypatch.setattr(
        F, "_hour_units", lambda c, h, iu, *a: seen.append(iu) or real(c, h, iu, *a)
    )
    D.responding_mw(str(run), {HOUR})
    assert len(seen) == 1 and {"unit_id", "online"} <= set(seen[0].columns)
