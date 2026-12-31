"""The generic part of a need made from counts (issue 87): a list of events
(when it comes, how long it stays, how much energy, at most how much power)
on a number of places gives the energy of each hour and the peak inside it.

Every expected number here is worked out by hand in the test's comment.
"""

from __future__ import annotations

import numpy as np
import pytest

from services.profile_gen import load_events
from services.profile_gen.load_events import EventsError, make_events, supply

YEAR = 8760


def test_twenty_trucks_on_50_kw_from_18_00_by_hand():
    # 20 × 200 km × 1.2 kWh/km = 4,800 kWh; 20 × 50 kW = 1,000 kW for 4 h
    # (4,000 kWh), then 800 kWh in the fifth hour, still at 1,000 kW for 48 min.
    out = supply(make_events([18.0] * 20, 12.0, 0.240, 0.050), YEAR)
    assert out.hourly_mwh[18:22] == pytest.approx([1.0] * 4)
    assert out.hourly_mwh[22] == pytest.approx(0.8)
    assert out.hourly_mwh.sum() == pytest.approx(4.8)
    assert np.count_nonzero(out.hourly_mwh) == 5
    assert out.peak_mw[18:23] == pytest.approx([1.0] * 5)
    assert np.count_nonzero(out.peak_mw) == 5
    assert (out.waited, out.longest_wait_h) == (0, 0.0)


@pytest.mark.parametrize("way", load_events.WAYS)
def test_one_ship_of_2_mw_for_24_h_with_1_h_off_at_each_end_takes_44_mwh(way):
    # 24 h − 1 h − 1 h = 22 h × 2 MW = 44 MWh, from hour 11 to hour 33.
    out = supply(
        make_events([10.0], 24.0, 44.0, 2.0, lead_h=1.0, tail_h=1.0),
        YEAR,
        places=1,
        way=way,
    )
    assert out.hourly_mwh.sum() == pytest.approx(44.0)
    assert out.hourly_mwh[10] == 0.0 and out.hourly_mwh[33] == 0.0
    assert out.hourly_mwh[11:33] == pytest.approx([2.0] * 22)
    assert out.peak_mw[11:33] == pytest.approx([2.0] * 22)


def test_an_hour_holds_the_energy_taken_in_it_not_a_sample():
    # 1 MWh at 2 MW from 00:30: 0.5 h in hour 0 → 1.0 MWh there, peak 2 MW.
    on_arrival = supply(make_events([0.5], 4.0, 1.0, 2.0), YEAR)
    assert on_arrival.hourly_mwh[:2] == pytest.approx([1.0, 0.0])
    assert on_arrival.peak_mw[:2] == pytest.approx([2.0, 0.0])
    # Spread over the 4 h stay: 0.25 MW from 00:30 to 04:30.
    spread = supply(make_events([0.5], 4.0, 1.0, 2.0), YEAR, way="spread")
    assert spread.hourly_mwh[:6] == pytest.approx([0.125, 0.25, 0.25, 0.25, 0.125, 0.0])
    assert spread.peak_mw[:6] == pytest.approx([0.25] * 5 + [0.0])


def test_the_peak_inside_an_hour_counts_only_what_draws_at_the_same_moment():
    # One after the other in the same hour: 1 MW each, never 2 MW.
    one_by_one = supply(make_events([0.0, 0.5], 0.5, 0.5, 1.0), YEAR)
    assert one_by_one.hourly_mwh[0] == pytest.approx(1.0)
    assert one_by_one.peak_mw[0] == pytest.approx(1.0)
    # 00:00–00:36 and 00:24–01:00 overlap for 12 minutes: 2 MW, 1.2 MWh.
    both = supply(make_events([0.0, 0.4], 0.6, 0.6, 1.0), YEAR)
    assert both.hourly_mwh[0] == pytest.approx(1.2)
    assert both.peak_mw[0] == pytest.approx(2.0)
    assert both.peak_mw[1] == 0.0


def test_a_peak_that_holds_over_the_hour_mark_counts_in_the_next_hour_too():
    # 3 MW from 00:30 to 02:30 on top of nothing: hour 1 starts at 3 MW.
    out = supply(make_events([0.5], 2.0, 6.0, 3.0), YEAR)
    assert out.peak_mw[:4] == pytest.approx([3.0, 3.0, 3.0, 0.0])
    assert out.hourly_mwh[:4] == pytest.approx([1.5, 3.0, 1.5, 0.0])


def test_an_event_past_the_last_hour_goes_on_in_the_first_hours():
    # 2 MWh at 1 MW from 30 minutes before the year's end.
    out = supply(make_events([YEAR - 0.5], 3.0, 2.0, 1.0), YEAR)
    assert out.hourly_mwh[-1] == pytest.approx(0.5)
    assert out.hourly_mwh[:3] == pytest.approx([1.0, 0.5, 0.0])
    assert out.peak_mw[:3] == pytest.approx([1.0, 1.0, 0.0])
    assert out.hourly_mwh.sum() == pytest.approx(2.0)


def test_with_every_place_taken_an_event_waits_for_the_first_to_leave():
    # Two places, three stays of 5 h: the third (01:00) starts at 05:00.
    out = supply(make_events([0.0, 0.0, 1.0], 5.0, 1.0, 1.0), YEAR, places=2)
    assert out.start_h == pytest.approx([0.0, 0.0, 5.0])
    assert (out.waited, out.longest_wait_h) == (1, pytest.approx(4.0))
    assert out.hourly_mwh[:7] == pytest.approx([2.0, 0, 0, 0, 0, 1.0, 0])
    free = supply(make_events([0.0, 0.0, 1.0], 5.0, 1.0, 1.0), YEAR)
    assert free.waited == 0 and free.hourly_mwh[1] == pytest.approx(1.0)


def test_more_places_than_events_is_the_same_as_no_limit():
    events = make_events([0.0, 0.0, 1.0], 5.0, 1.0, 1.0)
    a, b = supply(events, YEAR, places=400_000), supply(events, YEAR)
    assert np.array_equal(a.hourly_mwh, b.hourly_mwh) and a.waited == 0


def test_at_the_same_moment_the_order_given_decides_who_waits():
    # One place; the 3 MWh event is given first and charges first.
    out = supply(make_events([2.0, 2.0], 4.0, [3.0, 1.0], 1.0), YEAR, places=1)
    assert out.start_h == pytest.approx([2.0, 6.0])
    assert out.hourly_mwh[2:8] == pytest.approx([1, 1, 1, 0, 1, 0])
    swapped = supply(make_events([2.0, 2.0], 4.0, [1.0, 3.0], 1.0), YEAR, places=1)
    assert swapped.hourly_mwh[2:10] == pytest.approx([1, 0, 0, 0, 1, 1, 1, 0])


def test_the_order_of_lines_with_different_times_changes_nothing():
    rng = np.random.default_rng(7)
    n = 400
    arrive = rng.permutation(n) * 10.0 + rng.uniform(0, 1, n)  # all different
    stay, energy = rng.uniform(2, 30, n), rng.uniform(0.0, 1.0, n)
    base = supply(make_events(arrive, stay, energy, 0.5), YEAR, places=2)
    assert base.waited > 0
    order = rng.permutation(n)
    mixed = supply(
        make_events(arrive[order], stay[order], energy[order], 0.5), YEAR, places=2
    )
    assert np.array_equal(mixed.hourly_mwh, base.hourly_mwh)
    assert np.array_equal(mixed.peak_mw, base.peak_mw)
    assert np.array_equal(mixed.start_h, base.start_h[order])
    assert (mixed.waited, mixed.longest_wait_h) == (base.waited, base.longest_wait_h)


def test_a_stay_over_the_turn_of_the_year_holds_its_place_in_january():
    # One place. A: 30 December 00:00 to 3 January 00:00. B comes on
    # 2 January 00:00 and must wait a day for the place A still holds.
    a_arrives = YEAR - 48.0
    out = supply(make_events([a_arrives, 24.0], [96.0, 5.0], 1.0, 1.0), YEAR, places=1)
    assert out.start_h == pytest.approx([a_arrives, 48.0])
    assert (out.waited, out.longest_wait_h) == (1, pytest.approx(24.0))
    assert out.hourly_mwh[48] == pytest.approx(1.0) and out.hourly_mwh[24] == 0.0
    assert out.hourly_mwh.sum() == pytest.approx(2.0)
    # With a second place B need not wait.
    assert (
        supply(
            make_events([a_arrives, 24.0], [96.0, 5.0], 1.0, 1.0), YEAR, places=2
        ).waited
        == 0
    )


def test_a_wait_that_runs_over_the_turn_of_the_year_repeats():
    # One place, 100 h year. A 5→55; B comes at 90, stays 50 → to hour 40 of
    # the next year, so A (hour 5) waits till 40 and B then till 90: no wait.
    out = supply(make_events([5.0, 90.0], 50.0, 1.0, 1.0), 100, places=1)
    assert out.start_h == pytest.approx([40.0, 90.0])
    assert (out.waited, out.longest_wait_h) == (1, pytest.approx(35.0))
    assert out.hourly_mwh[40] == pytest.approx(1.0) and out.hourly_mwh[5] == 0.0
    assert out.hourly_mwh.sum() == pytest.approx(2.0)


def test_stays_that_need_more_than_the_places_have_are_refused_with_both_numbers():
    with pytest.raises(EventsError) as exc:
        supply(make_events([0.0, 10.0], 5000.0, 1.0, 1.0), YEAR, places=1)
    assert "10,000 place-hours" in exc.value.public
    assert "1 place(s) have 8,760" in exc.value.public
    # exactly full is allowed
    assert supply(make_events([0.0, 50.0], 50.0, 1.0, 1.0), 100, places=1).waited == 0


def test_waiting_that_does_not_settle_is_refused(monkeypatch):
    monkeypatch.setattr(load_events, "_PASS_WORK", 2)  # one pass for two events ...
    with pytest.raises(
        EventsError, match="does not settle"
    ):  # ... at least two are run
        supply(make_events([5.0, 90.0], 50.0, 1.0, 1.0), 100, places=1)


def test_an_event_without_energy_takes_nothing_but_holds_its_place():
    out = supply(
        make_events([0.0, 1.0], 5.0, [0.0, 1.0], 1.0), YEAR, places=1, way="spread"
    )
    assert out.start_h == pytest.approx([0.0, 5.0])
    assert out.hourly_mwh[:5].sum() == 0.0 and out.peak_mw[:5].sum() == 0.0
    assert out.hourly_mwh[5:10] == pytest.approx([0.2] * 5)


def test_no_events_give_an_empty_year():
    out = supply(make_events([], 1.0, 1.0, 1.0), YEAR, places=3)
    assert out.hourly_mwh.shape == (YEAR,) and not out.hourly_mwh.any()
    assert not out.peak_mw.any() and (out.waited, out.longest_wait_h) == (0, 0.0)


@pytest.mark.parametrize("way", load_events.WAYS)
@pytest.mark.parametrize("places", [None, 3, 10])
def test_the_energy_of_the_series_is_the_energy_of_the_events(way, places):
    rng = np.random.default_rng(11)
    n = 3000
    stay = rng.uniform(0.5, 40.0, n)
    lead = rng.uniform(0.0, 0.2, n) * stay
    tail = rng.uniform(0.0, 0.2, n) * stay
    most = rng.uniform(0.05, 2.0, n)
    energy = rng.uniform(0.0, 1.0, n) * most * (stay - lead - tail)
    events = make_events(rng.uniform(0, YEAR, n), stay, energy, most, lead, tail)
    if places == 3:
        with pytest.raises(EventsError, match="place-hours"):
            supply(events, YEAR, places=places, way=way)
        return
    out = supply(events, YEAR, places=places, way=way)
    assert out.hourly_mwh.sum() == pytest.approx(energy.sum(), rel=1e-9)
    assert (out.hourly_mwh >= 0).all()
    assert (out.peak_mw >= out.hourly_mwh).all()
    assert out.peak_mw.max() <= most.sum()
    again = supply(events, YEAR, places=places, way=way)
    assert np.array_equal(again.hourly_mwh, out.hourly_mwh)
    assert np.array_equal(again.peak_mw, out.peak_mw)
    assert (places is None) == (out.waited == 0)


def test_spread_never_draws_more_than_on_arrival_at_one_moment():
    events = make_events([3.25] * 10, 8.0, 0.2, 0.1)
    assert supply(events, YEAR, way="spread").peak_mw.max() == pytest.approx(0.25)
    assert supply(events, YEAR).peak_mw.max() == pytest.approx(1.0)


def test_a_stay_too_short_for_the_energy_is_refused_and_names_the_events():
    # 240 kWh on 50 kW need 4.8 h; rows 1 and 3 stay 4 h, of which 0.5 h is
    # without supply.
    with pytest.raises(EventsError) as exc:
        supply(
            make_events(
                [1.0, 2.0, 3.0, 4.0],
                [5.0, 4.0, 4.8, 4.0],
                0.24,
                0.05,
                lead_h=[0.0, 0.5, 0.0, 0.5],
            ),
            YEAR,
        )
    assert exc.value.rows == (1, 3)
    assert "needs 4.80 h of supply and has 3.50 h" in exc.value.public
    assert "(2 of 4 events)" in exc.value.public
    # exactly enough is taken
    supply(make_events([1.0], 4.8, 0.24, 0.05), YEAR)


@pytest.mark.parametrize(
    "events, text, rows",
    [
        (make_events([-1.0, 5.0], 1.0, 1.0, 1.0), "inside the year", (0,)),
        (make_events([1.0, float(YEAR)], 1.0, 1.0, 1.0), "inside the year", (1,)),
        (make_events([1.0], 0.0, 0.0, 1.0), "longer than 0 h", (0,)),
        (make_events([1.0], YEAR + 1.0, 0.0, 1.0), "at most 8760 h", (0,)),
        (make_events([1.0], 5.0, 1.0, 1.0, lead_h=-1.0), "cannot be negative", (0,)),
        (make_events([1.0], 5.0, 1.0, 1.0, tail_h=-1.0), "cannot be negative", (0,)),
        (make_events([1.0, 2.0], 5.0, [1.0, -1.0], 1.0), "energy", (1,)),
        (make_events([1.0], 5.0, 1.0, 0.0), "most power", (0,)),
        (
            make_events([1.0, 2.0], 5.0, [1.0, float("nan")], 1.0),
            "energy_mwh must be a number",
            (1,),
        ),
        (make_events([float("inf")], 5.0, 1.0, 1.0), "arrive_h must be a number", (0,)),
    ],
)
def test_values_that_make_no_event_are_refused_with_their_rows(events, text, rows):
    with pytest.raises(EventsError, match=text) as exc:
        supply(events, YEAR)
    assert exc.value.rows == rows


def test_a_stay_may_be_as_long_as_the_year():
    out = supply(make_events([10.0], float(YEAR), float(YEAR), 1.0), YEAR, places=1)
    assert out.hourly_mwh == pytest.approx(np.ones(YEAR))


@pytest.mark.parametrize("places", [0, -1, True, 2.0, "2"])
def test_places_must_be_a_whole_number_of_at_least_one(places):
    with pytest.raises(EventsError, match="places must be a whole number"):
        supply(make_events([1.0], 1.0, 1.0, 1.0), YEAR, places=places)


def test_an_unknown_way_of_supply_is_refused():
    with pytest.raises(EventsError, match="cheap_hours"):
        supply(make_events([1.0], 1.0, 1.0, 1.0), YEAR, way="cheap_hours")


def test_more_events_than_the_limit_are_refused_before_any_work(monkeypatch):
    monkeypatch.setattr(load_events, "MAX_EVENTS", 3)
    supply(make_events([1.0] * 3, 1.0, 1.0, 1.0), YEAR)
    with pytest.raises(EventsError, match="4 events in the year; at most 3"):
        supply(make_events([1.0] * 4, 1.0, 1.0, 1.0), YEAR)
    assert load_events.MAX_EVENTS == 3


def test_events_with_a_value_missing_are_refused():
    events = load_events.Events(
        np.array([1.0, 2.0]),
        np.array([1.0]),
        np.zeros(2),
        np.zeros(2),
        np.ones(2),
        np.ones(2),
    )
    with pytest.raises(EventsError, match="all six values"):
        supply(events, YEAR)


def test_stays_one_after_the_other_on_a_place_are_never_two_at_once():
    # 35 kWh on 50 kW take 0.7 h; the second starts when the first leaves,
    # a rounding rest apart.
    out = supply(make_events([0.0, 0.7], 0.7, 0.035, 0.05), YEAR, places=1)
    assert out.waited == 0
    assert out.peak_mw[:3] == pytest.approx([0.05, 0.05, 0.0])
    lead = supply(
        make_events([0.0, 0.9], 0.9, 0.035, 0.05, lead_h=0.1, tail_h=0.1),
        YEAR,
        places=1,
    )
    assert lead.peak_mw.max() == pytest.approx(0.05)


def test_charging_never_runs_past_the_supply_time_by_a_rounding_rest():
    out = supply(make_events([0.0], 0.7, 0.035, 0.05), YEAR)
    assert out.hourly_mwh[0] == pytest.approx(0.035) and out.hourly_mwh[1] == 0.0


def test_a_nearly_full_place_with_unequal_stays_settles():
    # A 4 h year, one place, 3.5 h of stays: every pass moves the wait a
    # little; it repeats after a few.
    out = supply(make_events([0.5, 1.0, 3.0], [1.5, 1.2, 0.8], 0.1, 1.0), 4, places=1)
    assert out.hourly_mwh.sum() == pytest.approx(0.3)
    held = np.sort(np.mod(out.start_h, 4))
    assert out.waited >= 1 and len(held) == 3
