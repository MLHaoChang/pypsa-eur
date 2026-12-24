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
SUN = np.clip(np.sin(2 * np.pi * (H % 24 - 6) / 24), 0, None) * np.repeat(
    RNG.random(365), 24
)
WEEK_LOAD = np.tile(
    5 + np.sin(2 * np.pi * np.arange(168) / 24) + (np.arange(168) < 120), 53
)[:8760]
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
    n.add(
        "Generator",
        "grid",
        bus="b",
        p_nom=20,
        marginal_cost=60.0 if price is None else price,
    )
    if wind is not None:
        n.add("Generator", "wind", bus="b", p_nom=5, p_max_pu=wind, carrier="wind")
    return n


@pytest.mark.parametrize("value", [0.0, 5.0])
def test_a_constant_given_by_the_hour_is_constant(value):
    b = read(site(np.full(168, value), np.full(168, 0.4), hours=168))
    assert {s.finding for s in b.series} == {Y.CONSTANT} and b.same_all_year


def read(n, commercial=None, maintenance_windows=0):
    return Y.read(n, commercial=commercial, maintenance_windows=maintenance_windows)


def test_a_caller_that_did_not_look_cannot_pass_for_a_project_with_nothing():
    with pytest.raises(TypeError):
        Y.read(site(hours=168))


def test_every_component_with_series_is_read():
    n = site()
    for c in n.components:
        if len(c.dynamic) and c.name != "SubNetwork":
            assert Y.input_attributes(n, c.name), c.name


def test_a_real_year_has_no_repeats():
    b = read(site(REAL_LOAD, WIND, 60 + 40 * RNG.random(8760)))
    assert (b.hours, b.scaled_to_year, b.repeated, b.same_all_year) == (
        8760,
        False,
        (),
        False,
    )
    assert {s.kind for s in b.series} == {Y.LOAD, Y.PRICE, Y.WEATHER}
    assert b.reason == "The model covers 8,760 hours."
    t = b.time_basis()
    assert (t.hours, t.scaled_to_year, t.repeated_series) == (8760, False, ())


@pytest.mark.parametrize("weeks", [1, 4, 13])
def test_copied_weeks_of_wind_and_price_are_found(weeks):
    b = read(
        site(
            REAL_LOAD,
            copies(WIND, 168 * weeks),
            60 + 40 * copies(RNG.random(8760), 168 * weeks),
        )
    )
    assert set(b.repeated) == {
        "Generator grid, marginal_cost",
        "Generator wind, p_max_pu",
    }
    assert b.time_basis().repeated_series == b.repeated
    assert "Load a full year" in b.reason and all(
        name in b.reason for name in b.repeated
    )
    assert "Load site" not in b.reason


@pytest.mark.parametrize("weeks", [1, 4])
def test_copied_weeks_of_a_load_are_found(weeks):
    assert read(site(copies(REAL_LOAD, 168 * weeks))).repeated == ("Load site, p_set",)


def test_one_changed_holiday_week_hides_no_copies():
    load, wind = copies(REAL_LOAD, 168), copies(WIND, 168)
    load[168 * 20 : 168 * 21] *= 0.5
    wind[168 * 20 : 168 * 21] *= 0.5
    assert len(read(site(load, wind)).repeated) == 2


def test_one_changed_week_hides_no_copies_of_a_longer_run():
    load, wind = copies(REAL_LOAD, 1030), copies(WIND, 1030)
    load[168 * 20 : 168 * 21] *= 0.5
    wind[168 * 20 : 168 * 21] *= 0.5
    assert len(read(site(load, wind)).repeated) == 2


def test_one_week_of_wind_scaled_over_the_year_is_a_copy():
    assert read(site(REAL_LOAD, copies(WIND, 168) * COURSE)).repeated == (
        "Generator wind, p_max_pu",
    )


@pytest.mark.parametrize("weeks", [13, 26])
def test_a_load_may_come_back_after_a_quarter(weeks):
    assert read(site(copies(REAL_LOAD, 168 * weeks))).repeated == ()
    assert len(read(site(REAL_LOAD, copies(WIND, 168 * weeks))).repeated) == 1


def test_a_series_that_is_not_given_is_skipped_and_a_gap_hides_no_copy():
    n = site(REAL_LOAD, copies(WIND, 168))
    n.generators_t.p_set = pd.DataFrame(
        {"grid": np.nan, "wind": np.where(H % 168 < 5, np.nan, copies(WIND, 168))},
        index=n.snapshots,
    )
    assert set(read(n).repeated) == {
        "Generator wind, p_max_pu",
        "Generator wind, p_set",
    }


HOUR = H % 24
RATES = np.where((HOUR >= 8) & (HOUR < 20), 90.0, 50.0)


def test_rates_limits_and_planned_outages_are_schedules_on_a_year():
    """Two levels held for hours: a contract or a plan, wherever it is entered. A day of sun in copies is none."""
    n = site(REAL_LOAD, price=RATES)
    n.add("Generator", "import", bus="b", p_nom=5, p_max_pu=RATES / 90)
    n.add(
        "Generator",
        "overhauled",
        bus="b",
        p_nom=5,
        p_max_pu=np.where((H > 3000) & (H < 3336), 0.0, 1.0),
    )
    b = read(n)
    assert (b.repeated, len(b.schedules)) == ((), 3)
    assert "Generator import, p_max_pu" in b.notes[0] and "fixed schedule" in b.notes[0]
    day = np.clip(np.sin(2 * np.pi * (HOUR - 6) / 24), 0, None).round(6)
    assert read(site(REAL_LOAD, day)).repeated == ("Generator wind, p_max_pu",)
    assert read(site(RATES)).repeated == ("Load site, p_set",)


def test_few_levels_held_for_hours_make_a_schedule():
    """A price for each month has 12 levels; a week of wind in 28 steps of 6 hours has too many to be a contract."""
    month = pd.date_range("2030-01-01", periods=8760, freq="h").month.to_numpy()
    assert read(site(REAL_LOAD, price=50.0 + month)).schedules == (
        "Generator grid, marginal_cost",
    )
    steps = np.repeat(copies(WIND[:28], 28), 6)[:8760]
    assert read(site(REAL_LOAD, steps)).repeated == ("Generator wind, p_max_pu",)


def test_a_small_noise_on_a_large_constant_is_constant():
    b = read(site(500 + 0.1 * RNG.random(8760)))
    assert {s.finding for s in b.series} == {Y.CONSTANT}


def test_a_rate_by_the_hour_does_not_let_a_week_stand_for_the_year():
    assert not read(site(price=RATES[:168], hours=168)).same_all_year


@pytest.mark.parametrize("hours", [1030, 240])
def test_a_copied_run_that_is_no_whole_number_of_weeks_is_found(hours):
    """1,030 h in copies: every week of the year differs from every other."""
    b = read(site(copies(REAL_LOAD, hours), copies(SUN, hours)))
    assert len(b.repeated) == 2


def different(weeks):
    """A year with exactly this many different weeks, in no order that repeats."""
    order = np.concatenate([np.arange(weeks), RNG.integers(0, weeks, 53 - weeks)])
    return REAL_LOAD[: 168 * weeks].reshape(weeks, 168)[order].ravel()[:8760]


@pytest.mark.parametrize(
    "load, wind, repeated", [(12, 50, 0), (11, 50, 1), (12, 49, 1), (11, 49, 2)]
)
def test_the_least_number_of_different_weeks(load, wind, repeated):
    assert len(read(site(different(load), different(wind) / 10)).repeated) == repeated


@pytest.mark.parametrize("hours", [168, 1030])
def test_a_small_noise_on_a_large_load_hides_no_copies(hours):
    assert read(
        site(100 * copies(REAL_LOAD, hours) + 0.1 * RNG.random(8760))
    ).repeated == ("Load site, p_set",)


def test_a_run_in_copies_with_one_hour_in_ten_changed_is_no_copy():
    x = copies(REAL_LOAD, 1030)
    x[RNG.random(8760) < 0.1] *= 1.5
    assert not Y._copied(x, x.max())


def test_a_wholesale_price_on_an_import_link_is_read():
    n = site(REAL_LOAD)
    n.add("Bus", "c")
    n.add("Link", "import", bus0="c", bus1="b", p_nom=5)
    n.links_t[Y.IMPORT_PRICE_ATTR] = pd.DataFrame(
        {"import": copies(WIND, 168 * 13)}, index=n.snapshots
    )
    b = read(n)
    assert b.repeated == ("Link import, ic_import_price",)
    assert {s.name: s.kind for s in b.series}["Link import, ic_import_price"] == Y.PRICE


def test_solar_nights_are_no_copies():
    assert read(site(REAL_LOAD, SUN)).repeated == ()


def test_weeks_at_zero_are_no_copies():
    campaign = np.where(H < 8760 // 2, WIND, 0.0)
    assert read(site(REAL_LOAD, campaign)).repeated == ()


def test_a_load_by_month_and_day_type_is_a_year():
    month = pd.date_range("2030-01-01", periods=8760, freq="h").month.to_numpy()
    b = read(site(WEEK_LOAD * (1 + 0.02 * month + 0.3 * (H % 24 > 12) * (month % 5))))
    assert b.repeated == () and b.one_shape == ()


def test_one_weekly_shape_with_a_course_is_named_not_refused():
    """Also where 29 February was left out, which moves the weekday once."""
    moved = np.concatenate([WEEK_LOAD[: 59 * 24], WEEK_LOAD[60 * 24 :], WEEK_LOAD[:24]])
    for shape in (WEEK_LOAD, moved):
        b = read(site(shape * COURSE))
        assert (b.repeated, b.one_shape) == ((), ("Load site, p_set",))
        assert "same weekly shape" in b.notes[-1]


def test_a_week_with_nothing_that_changes_stands_for_the_year():
    n = site(hours=168)
    n.snapshot_weightings.loc[:, ["objective", "generators"]] = 8760 / 168
    b = read(n)
    assert (b.hours, b.scaled_to_year, b.same_all_year) == (168, True, True)
    assert b.time_basis().reason == "No input changes over the year."


@pytest.mark.parametrize(
    "extra",
    [
        {"maintenance_windows": 1},
        {
            "commercial": {
                "import_tariff": {
                    "items": [
                        {"id": "energy", "periods": [{"months": [12, 1, 2], "rate": 9}]}
                    ]
                }
            }
        },
        {
            "commercial": {
                "import_tariff": {
                    "items": [
                        {"id": "peak", "ratchet": {"months": [1]}, "periods": [{}]}
                    ]
                }
            }
        },
        {"commercial": {"connection": {"envelope": {"id": "cap"}}}},
        {"commercial": {"connection": {"available_from": "2030-06-01"}}},
    ],
)
def test_a_week_with_a_date_in_the_year_does_not_stand_for_it(extra):
    b = read(site(hours=168), **extra)
    assert not b.same_all_year and "Run the full year" in b.reason


def test_a_connection_in_service_before_the_year_has_no_date_in_it():
    assert read(
        site(hours=168), commercial={"connection": {"available_from": "2030-01-01"}}
    ).same_all_year


def test_a_time_of_use_tariff_is_no_copy_and_has_no_season():
    tariff = {
        "import_tariff": {
            "items": [
                {
                    "id": "energy",
                    "periods": [
                        {
                            "weekdays": [0, 1, 2, 3, 4],
                            "start_hour": 8,
                            "end_hour": 20,
                            "rate": 90,
                        },
                        {"rate": 50},
                    ],
                }
            ]
        }
    }
    assert read(site(hours=168), commercial=tariff).same_all_year
    assert read(site(REAL_LOAD, WIND), commercial=tariff).repeated == ()


def test_a_week_whose_load_changes_does_not_stand_for_the_year():
    b = read(site(REAL_LOAD[:168], hours=168))
    assert b.scaled_to_year and not b.same_all_year and b.repeated == ()
    assert "Load site, p_set" in b.reason


def test_a_delivery_schedule_repeats_and_is_named():
    n = site(REAL_LOAD)
    n.add("Bus", "ore")
    n.add("Store", "shed", bus="ore", e_nom=10)
    ship = np.where(H % 504 < 24, 1.0, 0.0)
    n.add("Load", "ship", bus="ore", p_set=ship)
    assert read(n).repeated == ("Load ship, p_set",)
    n.stores["delivery_interval_h"] = 504.0
    b = read(n)
    assert (b.repeated, b.schedules) == ((), ("Load ship, p_set",))
    n.loads_t.p_set["ship"] = np.where(H % 168 < 24, 1.0, 0.0) * (
        H % 504 < 400
    )  # not the stated interval's
    n.stores["delivery_interval_h"] = 500.0
    assert read(n).repeated == ("Load ship, p_set",)


def test_a_part_of_the_year_holds_a_delivery_schedule_in_whole_cycles_only():
    for hours, stands in ((1008, True), (1030, False), (504, False)):
        n = site(hours=hours)
        n.add("Bus", "ore")
        n.add("Store", "shed", bus="ore", e_nom=10)
        n.stores["delivery_interval_h"] = 504.0
        n.add(
            "Load",
            "ship",
            bus="ore",
            p_set=np.where(np.arange(hours) % 504 < 24, 1.0, 0.0),
        )
        assert read(n).same_all_year is stands


def test_a_delivery_interval_covers_the_shipments_only():
    """It cannot declare a copied load, wind or price on the same bus away."""
    n = site(copies(REAL_LOAD, 168), copies(WIND, 168), 60 + 40 * copies(WIND, 168))
    n.add("Store", "tank", bus="b", e_nom=10)
    n.stores["delivery_interval_h"] = 168.0
    assert len(read(n).repeated) == 3
    n.generators["process_role"] = ["shortfall", ""]
    n.generators_t.p_max_pu["grid"] = np.where(H % 168 < 24, copies(WIND, 168), 0.0)
    b = read(n)
    assert "Generator grid, p_max_pu" in b.schedules and len(b.repeated) == 3


def test_the_worst_period_decides():
    load = np.concatenate([REAL_LOAD, copies(REAL_LOAD, 168)])
    b = read(site(load, periods=[2030, 2035]))
    assert (b.hours, b.repeated) == (8760, ("Load site, p_set",))


def test_a_year_of_hours_that_are_weighted_is_scaled():
    n = site(REAL_LOAD, WIND)
    n.snapshot_weightings.loc[:, ["objective", "generators"]] = 2.0
    assert read(n).scaled_to_year


def test_results_are_no_inputs():
    n = site(REAL_LOAD, WIND)
    n.generators_t.p["wind"] = copies(WIND, 168)
    assert read(n).repeated == ()


def test_each_kind_of_series_has_its_own_limit():
    """What a heat pump takes, set by month and day type, is held to a load's limit; a unit's set output and the pump's
    efficiency are not."""
    month = pd.date_range("2030-01-01", periods=8760, freq="h").month.to_numpy()
    table = WEEK_LOAD * (1 + 0.02 * month)
    n = site(REAL_LOAD)
    n.add("Generator", "chp", bus="b", p_nom=5, p_set=table)
    n.add("Bus", "heat", carrier="heat")
    n.add("Link", "pump", bus0="b", bus1="heat", p_nom=1, p_set=table, efficiency=table)
    n.add("Link", "engine", bus0="heat", bus1="b", p_nom=1, p_set=table)
    b = read(n)
    kinds = {s.name: s.kind for s in b.series}
    assert kinds["Link pump, p_set"] == Y.LOAD
    assert kinds["Link pump, efficiency"] == Y.WEATHER
    assert kinds["Generator chp, p_set"] == kinds["Link engine, p_set"] == Y.LIMIT
    assert set(b.repeated) == {
        "Generator chp, p_set",
        "Link pump, efficiency",
        "Link engine, p_set",
    }


def unit(attr, x, carrier="gas"):
    """The finding for one hourly series of a unit beside a real load."""
    n = site(REAL_LOAD)
    n.add("Generator", "u", bus="b", p_nom=5, carrier=carrier, **{attr: x})
    return {s.name: s for s in read(n).series}[f"Generator u, {attr}"]


@pytest.mark.parametrize(
    "x",
    [
        np.repeat(np.array([0, 0.2, 0.8, 0.9, 0.3, 0]), 4),  # a day of sun
        np.repeat(np.round(WIND[:56] * 11) / 11, 3),  # weeks of wind in 12 levels
        np.repeat(np.round(WIND[:42] * 11) / 11, 4),
    ],
)
@pytest.mark.parametrize("carrier", ["onshore wind", "solar", "hydro"])
def test_coarse_weather_in_copies_is_no_schedule(x, carrier):
    x = np.resize(x, 8760)
    assert unit("p_max_pu", x, carrier).finding == Y.REPEATED
    # Where the carrier does not say, few held levels are a schedule, and named.
    if len(np.unique(x)) <= 12 and np.count_nonzero(np.diff(x)) <= 8760 / 4:
        assert unit("p_max_pu", x).finding == Y.SCHEDULE


@pytest.mark.parametrize("carrier", ["biomass", "gas", "wind", "hydro"])
def test_a_planned_outage_of_any_unit_is_no_copy(carrier):
    out = np.where((H > 3000) & (H < 3400), 0.0, 1.0)
    assert unit("p_max_pu", out, carrier).finding != Y.REPEATED


def test_a_market_price_in_few_levels_is_no_schedule_when_it_moves_every_hour():
    """The levels of a contract are held; these are 12 round prices that jump from hour to hour, a week in copies."""
    x = copies(np.round(WIND * 11), 168)
    assert unit("marginal_cost", x).finding == Y.REPEATED


@pytest.mark.parametrize("levels", [2, 4])
def test_a_time_of_use_rate_that_changes_every_month_is_a_schedule(levels):
    """24 or 48 levels in the year, few in a week: a contract, not a week in copies."""
    month = pd.date_range("2030-01-01", periods=8760, freq="h").month.to_numpy()
    x = 40 + month + 10 * (H % 24 // 6 % levels)
    assert len(np.unique(x)) > Y.LEVELS
    assert unit("marginal_cost", x).finding == Y.SCHEDULE


def test_a_price_for_each_day_is_no_time_of_use_rate():
    """Seven levels a week, held for a day: four weeks of a daily fuel price in copies are copies."""
    x = np.repeat(copies(30 + WIND[:28], 28), 24)[:8760]
    assert unit("marginal_cost", x).finding == Y.REPEATED


@pytest.mark.parametrize("carrier", ["biomass", "Biogas", "geothermal"])
def test_a_fuelled_renewable_units_limit_is_no_weather(carrier):
    x = np.where(H % 168 < 60, 0.6, 1.0)
    assert unit("p_max_pu", x, carrier).finding == Y.SCHEDULE
    assert unit("p_max_pu", x, "solar").finding == Y.REPEATED


def test_a_price_that_is_negative_on_average_has_no_scaled_week():
    """Dividing by such a mean would turn the week over; the hours themselves decide."""
    assert unit("marginal_cost", WIND - 0.6).finding == Y.VARIES


def test_a_few_equal_days_of_repairs_are_no_typical_days():
    """Two days off in each of 20 weeks, at the same hours: 40 equal days, no two equal weeks."""
    off = [(i, j) for i in range(7) for j in range(i)][:20]
    x = np.ones(8760)
    for week, pair in enumerate(off):
        for day in pair:
            at = (week * 14 + day) * 24
            x[at + 8 : at + 16] = 0.0
    assert unit("p_max_pu", x, "wind").finding == Y.VARIES


def test_a_small_noise_on_a_large_price_hides_no_copies():
    x = 100 * copies(WIND, 168) + 0.02 * RNG.random(8760)
    assert unit("marginal_cost", x).how == "1 different weeks"


def test_inflow_is_weather():
    n = site(REAL_LOAD)
    n.add("StorageUnit", "dam", bus="b", p_nom=5, inflow=np.where(HOUR < 12, 1.0, 2.0))
    assert "StorageUnit dam, inflow" in read(n).repeated


@pytest.mark.parametrize("carrier", ["wind", "gas"])
def test_the_set_output_of_a_unit_is_no_load(carrier):
    assert unit("p_set", copies(WIND, 13 * 168), carrier).finding == Y.REPEATED


@pytest.mark.parametrize("days", [4, 12, 24])
@pytest.mark.parametrize("attr", ["p_max_pu", "marginal_cost"])
def test_typical_days_in_any_order_are_no_year(days, attr):
    x = SUN[: days * 24].reshape(days, 24)[RNG.integers(0, days, 365)].ravel()
    found = unit(attr, x, "solar")
    assert (found.finding, found.how) == (Y.REPEATED, f"{days} different days")


def test_the_days_of_a_load_may_come_back():
    days = REAL_LOAD[:480].reshape(20, 24)[RNG.integers(0, 20, 365)].ravel()
    assert read(site(days)).repeated == ()


WEEKLY = np.repeat(30 + 5 * RNG.random(53), 168)[:8760]
DAILY = np.repeat(30 + np.cumsum(RNG.normal(0, 0.2, 365)), 24)
AIR = 10 + 10 * np.sin(2 * np.pi * H / 8760) + 5 * np.sin(2 * np.pi * H / 24)
AIR = AIR + np.repeat(RNG.normal(0, 3, 365), 24)


@pytest.mark.parametrize(
    "attr, x",
    [
        ("marginal_cost", WEEKLY),
        ("marginal_cost", DAILY),
        ("p_max_pu", 1 - 0.005 * (AIR - 15)),
    ],
)
def test_series_that_hardly_move_within_a_week_are_no_copies(attr, x):
    assert unit(attr, x).finding == Y.VARIES


def test_weekly_river_inflow_is_no_copy_but_thirteen_weeks_of_it_are():
    n = site(REAL_LOAD)
    n.add("StorageUnit", "dam", bus="b", p_nom=5, inflow=WEEKLY)
    assert read(n).repeated == ()
    n.storage_units_t.inflow["dam"] = copies(WEEKLY, 13 * 168)
    assert read(n).repeated == ("StorageUnit dam, inflow",)


@pytest.mark.parametrize("ref", ["import_price_ref", "export_price_ref"])
def test_a_network_without_its_wholesale_price_is_refused(ref):
    n = site(hours=168)
    commercial = {ref: {"id": "da", "version": 1}}
    with pytest.raises(ValueError, match="not on the network"):
        read(n, commercial)
    n.links_t[Y.IMPORT_PRICE_ATTR] = pd.DataFrame(index=n.snapshots)
    n.links_t[Y.EXPORT_PRICE_ATTR] = pd.DataFrame(index=n.snapshots)
    with pytest.raises(ValueError, match="not on the network"):
        read(n, commercial)
    attr = Y.IMPORT_PRICE_ATTR if ref.startswith("import") else Y.EXPORT_PRICE_ATTR
    n.links_t[attr] = pd.DataFrame({"poc": np.full(168, np.nan)}, index=n.snapshots)
    with pytest.raises(ValueError, match="not on the network"):
        read(n, commercial)
    n.links_t[attr] = pd.DataFrame({"poc": np.full(168, 40.0)}, index=n.snapshots)
    assert read(n, commercial).hours == 168


def test_a_year_in_longer_steps_is_a_year():
    n = site(REAL_LOAD[::3], hours=2920, freq="3h")
    n.snapshot_weightings.loc[:] = 3.0
    b = read(n)
    assert (b.hours, b.scaled_to_year, b.repeated) == (8760, False, ())
    n.loads_t.p_set["site"] = copies(REAL_LOAD, 168)[::3]
    assert read(n).repeated == ("Load site, p_set",)
