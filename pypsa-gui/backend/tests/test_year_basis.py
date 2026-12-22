# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""What the hours of a model stand for (integrated design, issue 32)."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pypsa
import pytest
from services import year_basis as Y

H = np.arange(8760)
RNG = np.random.default_rng(7)
#: A year with no two equal weeks, a sun that is out at night, and a weekly load with a course over the year.
WIND = RNG.random(8760)
SUN = np.clip(np.sin(2 * np.pi * (H % 24 - 6) / 24), 0, None) * np.repeat(RNG.random(365), 24)
WEEK_LOAD = np.tile(5 + np.sin(2 * np.pi * np.arange(168) / 24) + (np.arange(168) < 120), 53)[:8760]
COURSE = 1 + 0.1 * np.cos(2 * np.pi * H / 8760)
REAL_LOAD = WEEK_LOAD * (1 + 0.05 * RNG.random(8760))


def copies(values, hours):
    return np.resize(np.asarray(values)[:hours], 8760)


def site(load=5.0, wind=None, price=None, hours=8760, periods=None, freq="h"):
    idx = pd.date_range("2030-01-01", periods=hours, freq=freq)
    if periods:
        idx = pd.MultiIndex.from_product([periods, idx], names=["period", "timestep"])
    n = pypsa.Network(snapshots=idx)
    if periods:
        n.investment_periods = periods
    n.add("Bus", "b")
    n.add("Load", "site", bus="b", p_set=load)
    n.add("Generator", "grid", bus="b", p_nom=20, marginal_cost=60.0 if price is None else price)
    if wind is not None:
        n.add("Generator", "wind", bus="b", p_nom=5, p_max_pu=wind)
    return n


@pytest.mark.parametrize("value", [0.0, 5.0])
def test_a_constant_given_by_the_hour_is_constant(value):
    b = Y.read(site(np.full(168, value), np.full(168, 0.4), hours=168))
    assert {s.finding for s in b.series} == {Y.CONSTANT} and b.same_all_year


def test_a_real_year_has_no_repeats():
    b = Y.read(site(REAL_LOAD, WIND, 60 + 40 * RNG.random(8760)))
    assert (b.hours, b.scaled_to_year, b.repeated, b.same_all_year) == (8760, False, (), False)
    assert {s.kind for s in b.series} == {Y.LOAD, Y.PRICE, Y.WEATHER}
    assert b.reason == "The model covers 8,760 hours."
    t = b.time_basis()
    assert (t.hours, t.scaled_to_year, t.repeated_series) == (8760, False, ())


@pytest.mark.parametrize("weeks", [1, 4, 13])
def test_copied_weeks_of_wind_and_price_are_found(weeks):
    b = Y.read(site(REAL_LOAD, copies(WIND, 168 * weeks), 60 + 40 * copies(RNG.random(8760), 168 * weeks)))
    assert set(b.repeated) == {"Generator grid, marginal_cost", "Generator wind, p_max_pu"}
    assert b.time_basis().repeated_series == b.repeated
    assert "Load a full year" in b.reason


@pytest.mark.parametrize("weeks", [1, 4])
def test_copied_weeks_of_a_load_are_found(weeks):
    assert Y.read(site(copies(REAL_LOAD, 168 * weeks))).repeated == ("Load site, p_set",)


def test_one_changed_holiday_week_hides_no_copies():
    load, wind = copies(REAL_LOAD, 168), copies(WIND, 168)
    load[168 * 20:168 * 21] *= 0.5
    wind[168 * 20:168 * 21] *= 0.5
    assert len(Y.read(site(load, wind)).repeated) == 2


@pytest.mark.parametrize("hours", [1030, 240])
def test_a_copied_run_that_is_no_whole_number_of_weeks_is_found(hours):
    """1,030 h in copies: every week of the year differs from every other."""
    b = Y.read(site(copies(REAL_LOAD, hours), copies(SUN, hours)))
    assert len(b.repeated) == 2


def test_solar_nights_are_no_copies():
    assert Y.read(site(REAL_LOAD, SUN)).repeated == ()


def test_weeks_at_zero_are_no_copies():
    campaign = np.where(H < 8760 // 2, WIND, 0.0)
    assert Y.read(site(REAL_LOAD, campaign)).repeated == ()


def test_a_load_by_month_and_day_type_is_a_year():
    month = pd.date_range("2030-01-01", periods=8760, freq="h").month.to_numpy()
    b = Y.read(site(WEEK_LOAD * (1 + 0.02 * month + 0.3 * (H % 24 > 12) * (month % 5))))
    assert b.repeated == () and b.one_shape == ()


def test_one_weekly_shape_with_a_course_is_named_not_refused():
    b = Y.read(site(WEEK_LOAD * COURSE))
    assert (b.repeated, b.one_shape) == ((), ("Load site, p_set",))


def test_a_week_with_nothing_that_changes_stands_for_the_year():
    n = site(hours=168)
    n.snapshot_weightings.loc[:, ["objective", "generators"]] = 8760 / 168
    b = Y.read(n)
    assert (b.hours, b.scaled_to_year, b.same_all_year) == (168, True, True)
    assert b.time_basis().reason == "No input changes over the year."


@pytest.mark.parametrize("extra", [
    {"maintenance_windows": 1},
    {"commercial": {"import_tariff": {"items": [{"id": "energy", "periods": [{"months": [12, 1, 2], "rate": 9}]}]}}},
])
def test_a_week_with_a_date_in_the_year_does_not_stand_for_it(extra):
    b = Y.read(site(hours=168), **extra)
    assert not b.same_all_year and "Run the full year" in b.reason


def test_a_time_of_use_tariff_is_no_copy_and_has_no_season():
    tariff = {"import_tariff": {"items": [{"id": "energy", "periods": [
        {"weekdays": [0, 1, 2, 3, 4], "start_hour": 8, "end_hour": 20, "rate": 90}, {"rate": 50}]}]}}
    assert Y.read(site(hours=168), commercial=tariff).same_all_year
    assert Y.read(site(REAL_LOAD, WIND), commercial=tariff).repeated == ()


def test_a_week_whose_load_changes_does_not_stand_for_the_year():
    b = Y.read(site(REAL_LOAD[:168], hours=168))
    assert b.scaled_to_year and not b.same_all_year and b.repeated == ()
    assert "Load site, p_set" in b.reason


def test_a_delivery_schedule_repeats_and_is_named():
    n = site(REAL_LOAD)
    n.add("Bus", "ore")
    n.add("Store", "shed", bus="ore", e_nom=10)
    ship = np.where(H % 504 < 24, 1.0, 0.0)
    n.add("Load", "ship", bus="ore", p_set=ship)
    assert Y.read(n).repeated == ("Load ship, p_set",)
    n.stores["delivery_interval_h"] = 504.0
    b = Y.read(n)
    assert (b.repeated, b.schedules) == ((), ("Load ship, p_set",))
    n.loads_t.p_set["ship"] = np.where(H % 168 < 24, 1.0, 0.0) * (H % 504 < 400)  # not the stated interval's
    n.stores["delivery_interval_h"] = 500.0
    assert Y.read(n).repeated == ("Load ship, p_set",)


def test_a_part_of_the_year_holds_a_delivery_schedule_in_whole_cycles_only():
    for hours, stands in ((1008, True), (1030, False), (504, False)):
        n = site(hours=hours)
        n.add("Bus", "ore")
        n.add("Store", "shed", bus="ore", e_nom=10)
        n.stores["delivery_interval_h"] = 504.0
        n.add("Load", "ship", bus="ore", p_set=np.where(np.arange(hours) % 504 < 24, 1.0, 0.0))
        assert Y.read(n).same_all_year is stands


def test_the_hourly_limit_of_a_cable_is_a_schedule_on_a_year_only():
    cap = np.where(np.arange(8760) % 24 < 12, 1.0, 0.5)
    for hours, schedules in ((8760, ("Link cable, p_max_pu",)), (168, ())):
        n = site(hours=hours)
        n.add("Bus", "c")
        n.add("Link", "cable", bus0="c", bus1="b", p_nom=5, p_max_pu=cap[:hours])
        b = Y.read(n)
        assert (b.repeated, b.schedules, b.same_all_year) == ((), schedules, bool(schedules))


def test_the_worst_period_decides():
    load = np.concatenate([REAL_LOAD, copies(REAL_LOAD, 168)])
    b = Y.read(site(load, periods=[2030, 2035]))
    assert (b.hours, b.repeated) == (8760, ("Load site, p_set",))


def test_a_year_of_hours_that_are_weighted_is_scaled():
    n = site(REAL_LOAD, WIND)
    n.snapshot_weightings.loc[:, ["objective", "generators"]] = 2.0
    assert Y.read(n).scaled_to_year


def test_results_are_no_inputs():
    n = site(REAL_LOAD, WIND)
    n.generators_t.p["wind"] = copies(WIND, 168)
    assert Y.read(n).repeated == ()


def test_each_kind_of_series_has_its_own_limit():
    """A set output by month and day type is held to a load's limit; a heat pump's efficiency follows the weather."""
    month = pd.date_range("2030-01-01", periods=8760, freq="h").month.to_numpy()
    table = WEEK_LOAD * (1 + 0.02 * month)
    n = site(REAL_LOAD)
    n.add("Generator", "chp", bus="b", p_nom=5, p_set=table)
    n.add("Bus", "heat")
    n.add("Link", "pump", bus0="b", bus1="heat", p_nom=1, efficiency=table)
    b = Y.read(n)
    assert b.repeated == ("Link pump, efficiency",)
    assert {s.name: s.kind for s in b.series}["Generator chp, p_set"] == Y.LOAD


def test_a_year_in_longer_steps_is_a_year():
    n = site(REAL_LOAD[::3], hours=2920, freq="3h")
    n.snapshot_weightings.loc[:] = 3.0
    b = Y.read(n)
    assert (b.hours, b.scaled_to_year, b.repeated) == (8760, False, ())
    n.loads_t.p_set["site"] = copies(REAL_LOAD, 168)[::3]
    assert Y.read(n).repeated == ("Load site, p_set",)
