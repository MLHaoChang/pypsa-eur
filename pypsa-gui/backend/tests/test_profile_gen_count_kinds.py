"""A load made from counts (issue 87, owner decision ARRIVALS-1): the
``vehicles`` kind of the load generator, through the one engine, the apply
path and the generate route.

The counts give the scale: no peak and no annual energy is stated. The energy
of the series is the energy of the counts, and the peak inside an hour stands
beside the hourly value.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.profile_gen import load_archetypes
from services.profile_gen.apply import assign_profile
from services.profile_gen.engine import generate_profile
from services.profile_gen.load_archetypes import (
    InvalidArchetypeParamsError,
    UnknownArchetypeError,
    count_peaks,
)
from services.pypsa_service import PyPSAService

NOW = "2026-10-20T00:00:00+00:00"
#: 20 trucks, 200 km, 1.2 kWh/km at the plug, 50 kW chargers, all from 18:00.
TRUCKS = {
    "arrivals": [{"time": "18:00", "count": 20}],
    "stay_h": 12,
    "km": 200,
    "kwh_per_km": 1.2,
    "charger_kw": 50,
}


def _gen(params: dict, *, year: int = 2023, ids=("depot",), kind: str = "vehicles"):
    return generate_profile(
        points=list(ids),
        technology=kind,
        params=params,
        year=year,
        now=NOW,
        family="load",
    )


def _mw(res) -> pd.Series:
    return res.series.iloc[:, 0] * res.meta["scale_mw"]


def _refused(params: dict, **kw) -> str:
    with pytest.raises(InvalidArchetypeParamsError) as exc:
        _gen(params, **kw)
    return exc.value.public


# ── the hand case ───────────────────────────────────────────────────────────


def test_twenty_trucks_from_18_00_by_hand():
    res = _gen(TRUCKS)
    mw = _mw(res)
    # 4,800 kWh a day: 1,000 kW from 18:00 to 22:00, then 800 kWh.
    for day in ("2023-01-01", "2023-07-15", "2023-12-31"):
        got = mw.loc[f"{day} 17:00" : f"{day} 23:00"].to_numpy()
        assert got == pytest.approx([0, 1.0, 1.0, 1.0, 1.0, 0.8, 0], abs=1e-9)
        assert mw.loc[day].sum() == pytest.approx(4.8)
    assert mw.sum() == pytest.approx(365 * 4.8)
    m = res.meta
    assert (m["family"], m["archetype"], m["unit"]) == (
        "load",
        "vehicles",
        "per_unit_mean",
    )
    assert m["per_unit_mean_of"] == "source_year"
    assert m["scale_mw"] == pytest.approx(4.8 / 24)
    assert m["provenance"] == "synthetic/assumed"
    assert float(res.series["depot"].mean()) == pytest.approx(1.0)
    c = m["counts"]
    assert c["stops_per_year"] == 7300
    assert c["energy_per_stop_kwh"] == pytest.approx(240.0)
    assert c["energy_mwh"] == pytest.approx(1752.0)
    assert (c["waited"], c["leave_late"], c["longest_wait_h"]) == (0, 0, 0.0)
    assert c["peak_hourly_per_unit"] * m["scale_mw"] == pytest.approx(1.0)
    assert c["peak_within_hour_per_unit"] * m["scale_mw"] == pytest.approx(1.0)
    assert c["peak_within_hour_at"] == "2023-01-01T18:00:00"


def test_the_peak_inside_the_hour_stands_beside_the_hourly_value():
    peaks = count_peaks("vehicles", TRUCKS, 2023)
    fifth = peaks.loc["2023-03-01 22:00"]
    # 800 kWh in the hour, but 1,000 kW for its first 48 minutes.
    assert fifth["mw"] == pytest.approx(0.8)
    assert fifth["peak_within_hour_mw"] == pytest.approx(1.0)
    assert peaks["mw"].to_numpy() == pytest.approx(_mw(_gen(TRUCKS)).to_numpy())
    assert (peaks["peak_within_hour_mw"] >= peaks["mw"]).all()


def test_the_peak_grows_with_the_load():
    res = _gen(TRUCKS)
    grown = count_peaks(
        "vehicles", res.meta["params"], 2023, scale_mw=res.meta["scale_mw"] * 1.5
    )
    assert grown.loc["2023-03-01 22:00"].to_numpy() == pytest.approx([1.2, 1.5])
    assert grown["mw"].sum() == pytest.approx(365 * 4.8 * 1.5)


def test_the_notes_say_what_the_hour_and_the_peak_are_used_for():
    notes = " ".join(_gen(TRUCKS).meta["counts"]["notes"])
    assert "Energy is calculated by the hour" in notes
    assert "Supply reliability is judged by the hourly energy" in notes
    assert "steps longer than an hour the plan sees the mean" in notes
    assert "upper value" in notes


def test_count_peaks_is_for_count_kinds_only():
    with pytest.raises(UnknownArchetypeError, match="not a need made from counts"):
        count_peaks("industrial", {}, 2023)


def test_spread_over_the_stay_takes_the_same_energy_at_a_lower_peak():
    res = _gen({**TRUCKS, "charging": "spread"})
    mw = _mw(res)
    # 4,800 kWh over 12 h: 400 kW from 18:00 to 06:00.
    assert mw.loc["2023-05-02 18:00":"2023-05-03 05:00"].to_numpy() == pytest.approx(
        [0.4] * 12
    )
    assert mw.sum() == pytest.approx(365 * 4.8)
    assert res.meta["counts"]["peak_within_hour_per_unit"] * res.meta[
        "scale_mw"
    ] == pytest.approx(0.4)


def test_a_leap_year_has_one_more_day_of_trucks():
    res = _gen(TRUCKS, year=2024)
    assert len(res.series) == 8784
    assert _mw(res).sum() == pytest.approx(366 * 4.8)
    assert res.meta["counts"]["stops_per_year"] == 7320


# ── what is stated ──────────────────────────────────────────────────────────


def test_the_inputs_are_kept_beside_the_series_and_make_it_again():
    res = _gen(TRUCKS)
    assert res.meta["params"] == {
        **TRUCKS,
        "spread": "even",
        "saturday_factor": 1.0,
        "sunday_factor": 1.0,
        "charging": "on_arrival",
    }
    again = _gen(res.meta["params"])
    pd.testing.assert_frame_equal(again.series, res.series)
    assert again.meta == res.meta
    more = _gen({**res.meta["params"], "arrivals": [{"time": "18:00", "count": 30}]})
    assert _mw(more).sum() == pytest.approx(365 * 7.2)


def test_a_count_kind_describes_one_site_so_it_takes_one_load():
    text = _refused(TRUCKS, ids=("a", "b"))
    assert "name one load, not 2" in text


@pytest.mark.parametrize("extra", [{"peak_mw": 2.0}, {"annual_mwh": 100.0}])
def test_the_counts_are_the_scale(extra):
    text = _refused({**TRUCKS, **extra})
    assert f"vehicles does not take {next(iter(extra))}" in text
    assert "its counts give the peak and the energy" in text


@pytest.mark.parametrize(
    "extra",
    [
        {"noise": 0.1},
        {"seasonal_amplitude": 0.2},
        {"preset": "ev_depot"},
        {"shifts": 2},
        {"chargers": 3},
    ],
)
def test_a_key_the_kind_does_not_know_is_refused(extra):
    text = _refused({**TRUCKS, **extra})
    assert f"vehicles does not take {next(iter(extra))}; it takes" in text


def test_the_defaults_list_what_vehicles_take():
    d = load_archetypes.resolve_defaults("vehicles")
    assert {
        "arrivals",
        "log",
        "window",
        "per_day",
        "stay_h",
        "km",
        "kwh_per_km",
        "kwh_per_stop",
        "charger_kw",
        "places",
        "charging",
        "timezone",
        "holidays",
        "seed",
    } <= set(d)
    assert "peak_mw" not in d and "annual_mwh" not in d
    # the ready shapes are as they were
    assert "vehicles" not in load_archetypes.ARCHETYPES
    assert "peak_mw" in load_archetypes.resolve_defaults("industrial")
    with pytest.raises(UnknownArchetypeError, match="vehicles"):
        load_archetypes.resolve_defaults("lorries")


def test_cheap_hours_charging_comes_later():
    assert "comes later" in _refused({**TRUCKS, "charging": "cheap_hours"})
    assert "charging must be on_arrival or spread" in _refused(
        {**TRUCKS, "charging": "fast"}
    )


def _without(*keys: str) -> dict:
    return {k: v for k, v in TRUCKS.items() if k not in keys}


@pytest.mark.parametrize(
    "params, text",
    [
        (_without("arrivals"), "exactly one way"),
        (
            {**TRUCKS, "window": {"from": "18:00", "to": "20:00"}, "per_day": 5},
            "exactly one way",
        ),
        ({**TRUCKS, "log": ["2023-01-01 10:00"]}, "exactly one way"),
        ({**TRUCKS, "per_day": 20}, "per_day goes with a window"),
        (
            {**_without("arrivals"), "window": {"from": "18:00", "to": "20:00"}},
            "a window needs per_day",
        ),
        (
            {**_without("arrivals"), "window": {"from": "18:00"}, "per_day": 5},
            "window must be",
        ),
        (
            {
                **_without("arrivals"),
                "window": {"from": "18:00", "to": "25:00"},
                "per_day": 5,
            },
            "window to must be a time HH:MM",
        ),
        (
            {
                **_without("arrivals"),
                "window": {"from": "18:00", "to": "20:00"},
                "per_day": 5,
                "spread": "bunched",
            },
            "spread must be even or random",
        ),
        (
            {
                **_without("arrivals"),
                "window": {"from": "18:00", "to": "20:00"},
                "per_day": 0,
            },
            "per_day must be above 0",
        ),
        (
            {
                **_without("arrivals"),
                "window": {"from": "18:00", "to": "20:00"},
                "per_day": 1400,
            },
            "more than 500000 stops a year",
        ),
        ({**TRUCKS, "arrivals": []}, "arrivals must be a list"),
        ({**TRUCKS, "arrivals": "18:00"}, "arrivals must be a list"),
        ({**TRUCKS, "arrivals": [{"time": "18:00"}]}, "arrivals line 1 must be"),
        (
            {
                **TRUCKS,
                "arrivals": [
                    {"time": "18:00", "count": 2},
                    {"time": "6pm", "count": 2},
                ],
            },
            "arrivals line 2: time must be a time HH:MM",
        ),
        (
            {**TRUCKS, "arrivals": [{"time": "18:00", "count": 0}]},
            "count must be above 0",
        ),
        (
            {**TRUCKS, "arrivals": [{"time": "18:00", "count": True}]},
            "count must be a number",
        ),
        (
            {
                **TRUCKS,
                "arrivals": [
                    {"time": "18:00", "count": 900},
                    {"time": "19:00", "count": 900},
                ],
            },
            "more than 500000 stops a year",
        ),
        (_without("stay_h"), "vehicles need stay_h"),
        (_without("charger_kw"), "vehicles need charger_kw"),
        ({**TRUCKS, "charger_kw": 0}, "charger_kw must be above 0"),
        ({**TRUCKS, "stay_h": -1}, "stay_h must be in"),
        (_without("km"), "state km"),
        (_without("kwh_per_km"), "state the energy of a stop"),
        ({**TRUCKS, "kwh_per_stop": 240}, "state the energy of a stop"),
        ({**_without("kwh_per_km"), "kwh_per_stop": 240}, "state the energy of a stop"),
        ({**TRUCKS, "places": 0}, "places must be a whole number from 1"),
        ({**TRUCKS, "places": 2.5}, "places must be a whole number from 1"),
        ({**TRUCKS, "places": True}, "places must be a whole number from 1"),
        ({**TRUCKS, "seed": "7"}, "seed must be a whole number from 0"),
        ({**TRUCKS, "seed": True}, "seed must be a whole number from 0"),
        ({**TRUCKS, "seed": -1}, "seed must be a whole number from 0"),
        ({**TRUCKS, "seed": 2**63}, "seed must be a whole number from 0"),
        ({**TRUCKS, "charger_kw": 10**400}, "charger_kw must be a number"),
        (
            {**TRUCKS, "arrivals": [{"time": "18:00", "count": 10**400}]},
            "count must be a number",
        ),
        ({**TRUCKS, "spread": "random"}, "spread goes with a window"),
        ({**TRUCKS, "spread": float("nan")}, "spread must be even or random"),
        ({**TRUCKS, "timezone": 5}, "is not an IANA zone"),
        (
            {
                **_without("arrivals"),
                "window": {"from": "00:00", "to": "00:00"},
                "per_day": 5,
            },
            "window from and to are the same time",
        ),
        ({**TRUCKS, "saturday_factor": -0.5}, "saturday_factor must be in"),
        ({**TRUCKS, "sunday_factor": 11}, "sunday_factor must be in"),
        ({**TRUCKS, "timezone": "Mars/Olympus"}, "is not an IANA zone"),
        ({**TRUCKS, "holidays": ["31-12"]}, "is not a calendar date"),
        ({**TRUCKS, "km": 0}, "these counts take no energy"),
        (
            {
                **TRUCKS,
                "sunday_factor": 0,
                "saturday_factor": 0,
                "arrivals": [{"time": "18:00", "count": 0.001}],
            },
            "give no arrival in the year",
        ),
    ],
)
def test_what_does_not_describe_arrivals_is_refused(params, text):
    assert text in _refused(params)


def test_energy_per_stop_can_be_stated_directly():
    res = _gen({**_without("km", "kwh_per_km"), "kwh_per_stop": 240})
    assert _mw(res).to_numpy() == pytest.approx(_mw(_gen(TRUCKS)).to_numpy())


def test_a_stay_too_short_for_the_charger_is_refused_not_charged_in_part():
    text = _refused({**TRUCKS, "stay_h": 4})
    assert text.startswith("vehicles: the stay is too short for the energy")
    assert "needs 4.80 h of supply and has 4.00 h" in text
    assert "(7300 of 7300 events)" in text


# ── chargers ────────────────────────────────────────────────────────────────


def test_with_fewer_chargers_than_trucks_the_rest_wait_and_would_leave_late():
    # 10 chargers, stay 6 h: ten trucks charge from 18:00, ten from 00:00.
    res = _gen({**TRUCKS, "stay_h": 6, "places": 10})
    mw = _mw(res)
    assert mw.loc["2023-06-01 18:00":"2023-06-01 23:00"].to_numpy() == pytest.approx(
        [0.5, 0.5, 0.5, 0.5, 0.4, 0.0]
    )
    assert mw.loc["2023-06-02 00:00":"2023-06-02 05:00"].to_numpy() == pytest.approx(
        [0.5, 0.5, 0.5, 0.5, 0.4, 0.0]
    )
    c = res.meta["counts"]
    assert (c["waited"], c["leave_late"]) == (3650, 3650)
    assert c["longest_wait_h"] == pytest.approx(6.0)
    assert mw.sum() == pytest.approx(365 * 4.8)
    assert res.meta["params"]["places"] == 10


def test_more_stays_than_the_chargers_have_hours_are_refused_with_both_numbers():
    text = _refused({**TRUCKS, "places": 5})
    # 7,300 stops × 12 h against 5 × 8,760 h
    assert "87,600 place-hours" in text and "5 place(s) have 43,800" in text


# ── numbers a day ───────────────────────────────────────────────────────────


def test_a_number_that_is_not_whole_is_carried_to_the_next_day():
    res = _gen({**TRUCKS, "arrivals": [{"time": "18:00", "count": 7.5}]})
    # 7, 8, 7, 8 …: 7.5 × 365 = 2,737.5 → 2,738 stops.
    assert res.meta["counts"]["stops_per_year"] == 2738
    mw = _mw(res)
    assert [
        round(mw.loc[d].sum() / 0.24)
        for d in ("2023-01-01", "2023-01-02", "2023-01-03")
    ] == [8, 7, 8]
    assert mw.sum() == pytest.approx(2738 * 0.24)
    assert res.meta["counts"]["energy_mwh"] == pytest.approx(2738 * 0.24)


def test_saturdays_sundays_and_holidays_take_their_share():
    # 2023: 52 Saturdays, 53 Sundays, 260 weekdays; 1 May is a Monday.
    res = _gen(
        {
            **TRUCKS,
            "arrivals": [{"time": "08:00", "count": 15}],
            "saturday_factor": 0.5,
            "sunday_factor": 0,
            "holidays": ["05-01"],
        }
    )
    assert res.meta["counts"]["stops_per_year"] == 259 * 15 + 52 * 7.5
    mw = _mw(res)
    assert mw.loc["2023-05-01"].sum() == 0.0  # the holiday runs like a Sunday
    assert mw.loc["2023-05-07"].sum() == 0.0  # a Sunday
    assert mw.loc["2023-05-02"].sum() == pytest.approx(15 * 0.24)
    saturdays = [mw.loc[d].sum() / 0.24 for d in ("2023-01-07", "2023-01-14")]
    assert sorted(round(s) for s in saturdays) == [7, 8]
    assert mw.sum() == pytest.approx(res.meta["counts"]["stops_per_year"] * 0.24)


def test_a_window_spreads_the_days_number_evenly():
    # 4 a day between 08:00 and 12:00: 08:30, 09:30, 10:30, 11:30; 30 kWh at
    # 60 kW take half an hour each.
    res = _gen(
        {
            "window": {"from": "08:00", "to": "12:00"},
            "per_day": 4,
            "stay_h": 1,
            "kwh_per_stop": 30,
            "charger_kw": 60,
        }
    )
    mw = _mw(res)
    assert mw.loc["2023-02-03 07:00":"2023-02-03 12:00"].to_numpy() == pytest.approx(
        [0, 0.03, 0.03, 0.03, 0.03, 0]
    )
    assert res.meta["counts"]["stops_per_year"] == 4 * 365
    assert "seed" not in res.meta["params"]
    peaks = count_peaks("vehicles", res.meta["params"], 2023)
    assert peaks["peak_within_hour_mw"].max() == pytest.approx(0.06)


def test_a_window_may_run_over_midnight():
    res = _gen(
        {
            "window": {"from": "22:00", "to": "02:00"},
            "per_day": 2,
            "stay_h": 1,
            "kwh_per_stop": 30,
            "charger_kw": 30,
        }
    )
    mw = _mw(res)
    # 23:00 and 01:00, one hour each
    assert mw.loc["2023-02-03 22:00":"2023-02-04 02:00"].to_numpy() == pytest.approx(
        [0, 0.03, 0, 0.03, 0]
    )


def test_a_random_spread_repeats_by_its_recorded_seed():
    params = {
        "window": {"from": "06:00", "to": "22:00"},
        "per_day": 40,
        "spread": "random",
        "stay_h": 3,
        "kwh_per_stop": 100,
        "charger_kw": 150,
    }
    a, b = _gen(params), _gen(params)
    pd.testing.assert_frame_equal(a.series, b.series)
    assert a.meta == b.meta
    seed = a.meta["params"]["seed"]
    assert isinstance(seed, int)
    pd.testing.assert_frame_equal(_gen({**params, "seed": seed}).series, a.series)
    other = _gen({**params, "seed": seed + 1})
    assert not np.allclose(other.series["depot"], a.series["depot"])
    assert (
        _mw(other).sum() == pytest.approx(_mw(a).sum()) == pytest.approx(40 * 365 * 0.1)
    )
    # every arrival is inside the window: nothing charges between 01:00 and 06:00
    hours = _mw(a).groupby(a.series.index.hour).sum()
    assert hours.loc[1:5].sum() == 0.0 and hours.loc[6] > 0 and hours.loc[21] > 0
    # the peak inside the hour is above the hourly value: the readers' depot figure
    c = a.meta["counts"]
    assert c["peak_within_hour_per_unit"] > c["peak_hourly_per_unit"] > 1.5
    # another year draws another spread
    assert _gen(params, year=2022).meta["params"]["seed"] != seed


# ── the site's clock ────────────────────────────────────────────────────────


def test_arrival_times_are_on_the_sites_clock():
    res = _gen({**TRUCKS, "timezone": "Europe/Berlin"})
    mw = _mw(res)
    assert mw.loc["2023-01-10 17:00"] == pytest.approx(1.0)  # 18:00 CET
    assert mw.loc["2023-01-10 16:00"] == 0.0
    assert mw.loc["2023-07-10 16:00"] == pytest.approx(1.0)  # 18:00 CEST
    assert mw.loc["2023-07-10 15:00"] == 0.0
    assert mw.sum() == pytest.approx(365 * 4.8)
    assert res.meta["source_time_basis"] == "UTC (from Europe/Berlin wall clock)"
    assert _gen(TRUCKS).meta["source_time_basis"] == "UTC (assumed; site clock unknown)"


def test_a_local_day_that_starts_before_the_utc_year_is_carried_round():
    # 00:30 in Berlin on 1 January is 23:30 UTC on 31 December.
    res = _gen(
        {
            "log": ["2023-01-01 00:30"],
            "stay_h": 2,
            "kwh_per_stop": 50,
            "charger_kw": 50,
            "timezone": "Europe/Berlin",
        }
    )
    mw = _mw(res)
    assert mw.loc["2023-12-31 23:00"] == pytest.approx(0.025)
    assert mw.loc["2023-01-01 00:00"] == pytest.approx(0.025)
    assert mw.sum() == pytest.approx(0.05)


def test_the_hour_daylight_saving_skips_moves_on_and_the_doubled_hour_takes_its_first():
    stop = {
        "stay_h": 1,
        "kwh_per_stop": 50,
        "charger_kw": 100,
        "timezone": "Europe/Berlin",
    }
    # 26 March 2023 has no 02:30 in Berlin: 03:30 CEST = 01:30 UTC.
    spring = _mw(_gen({**stop, "log": ["2023-03-26 02:30"]}))
    assert spring[spring > 0].index.tolist() == [pd.Timestamp("2023-03-26 01:00")]
    # 29 October 2023 has 02:30 twice: the first, CEST = 00:30 UTC.
    autumn = _mw(_gen({**stop, "log": ["2023-10-29 02:30"]}))
    assert autumn[autumn > 0].index.tolist() == [pd.Timestamp("2023-10-29 00:00")]
    # the second one is said with its offset
    second = _mw(_gen({**stop, "log": ["2023-10-29T02:30:00+01:00"]}))
    assert second[second > 0].index.tolist() == [pd.Timestamp("2023-10-29 01:00")]


def test_a_stay_is_real_hours_over_the_clock_change():
    # From 00:00 CEST on 29 October (22:00 UTC): 240 kWh on 50 kW take 4.8 real
    # hours, to 02:48 UTC, whatever the wall clock shows.
    res = _gen(
        {
            "log": ["2023-10-29 00:00"],
            "stay_h": 12,
            "km": 200,
            "kwh_per_km": 1.2,
            "charger_kw": 50,
            "timezone": "Europe/Berlin",
        }
    )
    mw = _mw(res)
    assert mw.loc["2023-10-28 22:00":"2023-10-29 03:00"].to_numpy() == pytest.approx(
        [0.05, 0.05, 0.05, 0.05, 0.04, 0.0]
    )


# ── a gate log ──────────────────────────────────────────────────────────────

LOG = {"stay_h": 10, "kwh_per_km": 1.2, "charger_kw": 50}


def test_a_log_gives_one_stop_per_row_with_its_own_km():
    res = _gen(
        {
            **LOG,
            "km": 100,
            "log": [
                "2023-03-01 18:00",
                {"time": "2023-03-01 18:00", "km": 200},
                {"time": "2023-03-02T06:30:00", "km": 50},
            ],
        }
    )
    mw = _mw(res)
    # 120 kWh + 240 kWh + 60 kWh
    assert mw.sum() == pytest.approx(0.42)
    assert res.meta["counts"]["stops_per_year"] == 3
    assert res.meta["counts"]["energy_per_stop_kwh"] == pytest.approx(140.0)
    assert mw.loc["2023-03-01 18:00"] == pytest.approx(0.1)
    assert mw.loc["2023-03-01 20:00"] == pytest.approx(0.07)  # 0.4 h × 50 kW + 50 kW
    assert mw.loc["2023-03-02 06:00"] == pytest.approx(0.025)
    assert mw.loc["2023-03-02 07:00"] == pytest.approx(0.035)


def test_the_order_of_the_log_rows_changes_nothing():
    rng = np.random.default_rng(3)
    minutes = np.sort(rng.choice(364 * 24 * 60, size=3000, replace=False))
    stamps = pd.Timestamp("2023-01-01") + pd.to_timedelta(minutes, unit="min")
    rows = [
        {"time": str(t), "km": float(k)}
        for t, k in zip(stamps, rng.uniform(20, 300, len(stamps)))
    ]
    params = {**LOG, "places": 5, "timezone": "Europe/Amsterdam"}
    a = _gen({**params, "log": rows})
    assert a.meta["counts"]["waited"] > 0
    mixed = [rows[i] for i in rng.permutation(len(rows))]
    b = _gen({**params, "log": mixed})
    pd.testing.assert_frame_equal(a.series, b.series)
    assert a.meta["counts"] == b.meta["counts"]
    assert _mw(a).sum() == pytest.approx(sum(r["km"] for r in rows) * 1.2 / 1000)


def test_a_log_with_an_offset_is_that_moment():
    for tz in (None, "Europe/Berlin"):
        res = _gen(
            {
                **LOG,
                "km": 100,
                "log": ["2023-06-01T12:00:00+02:00"],
                **({"timezone": tz} if tz else {}),
            }
        )
        assert _mw(res).loc["2023-06-01 10:00"] == pytest.approx(0.05)


@pytest.mark.parametrize(
    "log, text",
    [
        (
            [
                "2023-03-01 18:00",
                "yesterday",
                "2023-03-02 18:00",
                5,
                None,
                "",
                {"km": 3},
            ],
            "log row 2, 4, 5, 6, 7 (5 in all) is not an arrival time",
        ),
        (
            ["x"] * 7,
            "log row 1, 2, 3, 4, 5 and 2 more (7 in all) is not an arrival time",
        ),
        (
            [{"time": "2023-03-01 18:00", "kwh": 3}],
            "log row 1 (1 in all) is not an arrival time",
        ),
        (
            ["2023-03-01 18:00" + " " * 40],
            "log row 1 (1 in all) is not an arrival time",
        ),
        (
            [
                "2023-03-01 18:00",
                {"time": "2023-03-01 19:00", "km": -1},
                {"time": "2023-03-01 19:00", "km": "far"},
            ],
            "log row 2, 3 (2 in all) has a km that is not a number from 0 to 5000",
        ),
        (
            ["2023-03-01 18:00", "2022-12-31 23:00", "2024-01-01 00:00"],
            "log row 2, 3 (2 in all) is not in the source year 2023",
        ),
        ([], "log must be a list"),
        ("2023-03-01 18:00", "log must be a list"),
    ],
)
def test_a_bad_log_row_is_named(log, text):
    assert text in _refused({**LOG, "km": 100, "log": log})


def test_a_log_row_without_km_needs_the_common_km():
    assert "state km (the distance per stop), or a km in every log row" in _refused(
        {**LOG, "log": [{"time": "2023-03-01 18:00", "km": 10}, "2023-03-01 19:00"]}
    )
    res = _gen({**LOG, "log": [{"time": "2023-03-01 18:00", "km": 10}]})
    assert _mw(res).sum() == pytest.approx(0.012)


def test_a_log_stop_too_short_for_its_energy_is_named_by_its_row():
    text = _refused(
        {
            **LOG,
            "stay_h": 2,
            "km": 50,
            "log": [
                "2023-03-01 18:00",
                {"time": "2023-03-01 19:00", "km": 400},
                "2023-03-02 18:00",
                {"time": "2023-03-03 19:00", "km": 300},
            ],
        }
    )
    assert "needs 9.60 h of supply and has 2.00 h (2 of 4 events)" in text
    assert text.endswith("(log row 2, 4 (2 in all))")


def test_a_log_longer_than_the_limit_is_refused(monkeypatch):
    monkeypatch.setattr(load_archetypes, "MAX_LOG_ROWS", 3)
    rows = ["2023-03-01 18:00"] * 4
    assert "the log has 4 rows; at most 3 are taken" in _refused(
        {**LOG, "km": 10, "log": rows}
    )
    _gen({**LOG, "km": 10, "log": rows[:3]})


# ── through the apply path and the route ────────────────────────────────────


def _net(year: int = 2023) -> pypsa.Network:
    n = PyPSAService.get_network()
    idx = pd.date_range(f"{year}-01-01", f"{year}-12-31T23:00", freq="h")
    idx.name = "snapshot"
    n.set_snapshots(idx)
    n.add("Bus", "B1")
    n.add("Load", "depot", bus="B1")
    return n


def _apply(res):
    return assign_profile(
        PyPSAService.get_active_context(),
        "depot",
        res.series["depot"],
        res.meta,
        component_type="loads",
        attribute="p_set",
        now=NOW,
    )


def test_the_counts_apply_to_a_load_in_mw():
    n = _net()
    out = _apply(_gen(TRUCKS))
    p_set = n.loads_t.p_set["depot"]
    assert p_set.loc["2023-09-05 17:00":"2023-09-05 23:00"].to_numpy() == pytest.approx(
        [0, 1.0, 1.0, 1.0, 1.0, 0.8, 0], abs=1e-9
    )
    assert float(p_set.sum()) == pytest.approx(365 * 4.8)
    assert out["profile_annual_mwh"] == pytest.approx(365 * 4.8)
    assert out["modelled_mwh"]["total"] == pytest.approx(365 * 4.8)


def test_a_leap_source_year_on_a_common_year_states_both_energies():
    n = _net(2023)
    out = _apply(_gen(TRUCKS, year=2024))
    # the source year has 366 days of trucks, the model 365
    assert out["leap_day"] == "dropped"
    assert out["profile_annual_mwh"] == pytest.approx(366 * 4.8)
    assert out["modelled_mwh"]["total"] == pytest.approx(365 * 4.8)
    assert float(n.loads_t.p_set["depot"].sum()) == pytest.approx(365 * 4.8)


SNAPS = pd.date_range("2023-01-01", periods=8760, freq="h")


@pytest.fixture
def depot_project(client, install_network):
    n = pypsa.Network()
    idx = SNAPS.copy()
    idx.name = "snapshot"
    n.set_snapshots(idx)
    n.add("Bus", "B1", x=4.5, y=51.9)
    n.add("Load", "depot", bus="B1", p_set=1.0)
    n.add("Load", "office", bus="B1", p_set=1.0)
    install_network(n)
    resp = client.post(
        "/api/projects/Depot Site", params={"force": True, "rebind": True}
    )
    assert resp.status_code == 200, resp.text
    return "Depot Site"


def _post(client, project, **over):
    body = {"archetype": "vehicles", "loads": ["depot"], "params": TRUCKS}
    body.update(over)
    return client.post(f"/api/projects/{project}/profiles/loads/generate", json=body)


def test_the_route_makes_the_counts_in_the_projects_own_year(client, depot_project):
    resp = _post(client, depot_project)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    # no year stated: the project's 2023, not last year, so that weekdays fit
    assert body["weather_year"] == 2023
    assert body["archetype"] == "vehicles"
    assert body["params"]["arrivals"] == TRUCKS["arrivals"]
    stats = body["stats"]["depot"]
    assert stats["annual_mwh"] == pytest.approx(365 * 4.8)
    assert stats["modelled_mwh"]["total"] == pytest.approx(365 * 4.8)
    assert stats["peak_mw"] == pytest.approx(1.0)
    counts = body["counts"]
    assert counts["stops_per_year"] == 7300
    assert counts["peak_within_hour_per_unit"] * body["scale_mw"] == pytest.approx(1.0)
    # a stated year still holds
    assert _post(client, depot_project, year=2024).json()["weather_year"] == 2024


def test_the_route_keeps_last_year_as_the_default_for_ready_shapes(
    client, depot_project
):
    resp = _post(
        client,
        depot_project,
        archetype="industrial",
        params={"shifts": 2, "annual_mwh": 5000.0},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["weather_year"] != 2023


def test_the_route_refuses_two_loads_and_bad_counts(client, depot_project):
    resp = _post(client, depot_project, loads=["depot", "office"])
    assert resp.status_code == 422
    detail = resp.json()["detail"]
    assert detail["error_kind"] == "invalid_archetype_params"
    assert "name one load, not 2" in detail["message"]
    resp = _post(client, depot_project, params={**TRUCKS, "peak_mw": 3})
    assert resp.status_code == 422
    assert "its counts give the peak and the energy" in resp.json()["detail"]["message"]


def test_the_catalogue_of_ready_shapes_is_unchanged(client):
    names = {
        a["name"]
        for a in client.get("/api/profiles/load-archetypes").json()["archetypes"]
    }
    assert "vehicles" not in names and "industrial" in names


# ── found in review ─────────────────────────────────────────────────────────


def test_trucks_one_after_the_other_on_one_charger_never_count_twice():
    # 35 kWh on 50 kW take 0.7 h: 00:00–00:42, then 00:42–01:24 on the same charger.
    params = {
        "log": ["2023-01-01 00:00", "2023-01-01 00:42"],
        "stay_h": 0.7,
        "kwh_per_stop": 35,
        "charger_kw": 50,
        "places": 1,
    }
    peaks = count_peaks("vehicles", params, 2023)
    assert peaks["peak_within_hour_mw"].max() == pytest.approx(0.05)
    assert peaks["mw"].iloc[:3].to_numpy() == pytest.approx([0.05, 0.02, 0.0])
    assert _gen(params).meta["counts"]["waited"] == 0


def test_the_lines_of_a_day_share_one_carry():
    half = [{"time": f"{h:02d}:00", "count": 0.5} for h in range(8, 18)]
    res = _gen({**TRUCKS, "arrivals": half})
    assert res.meta["counts"]["stops_per_year"] == 1825  # 5 a day, not 1,830
    assert _mw(res).loc["2023-04-04"].sum() + _mw(res).loc[
        "2023-04-05 00:00":"2023-04-05 05:00"
    ].sum() == pytest.approx(5 * 0.24)
    # 120 lines of 0.001 a day are 43.8 a year: 44 stops, not none
    rare = [{"time": f"{m // 60:02d}:{m % 60:02d}", "count": 0.001} for m in range(120)]
    assert _gen({**TRUCKS, "arrivals": rare}).meta["counts"]["stops_per_year"] == 44


def test_the_field_says_that_kwh_per_km_is_at_the_plug():
    notes = _gen(TRUCKS).meta["counts"]["notes"]
    assert (
        load_archetypes.PLUG_NOTE in notes and "charging loss is included" in notes[-1]
    )
    per_stop = _gen({**_without("km", "kwh_per_km"), "kwh_per_stop": 240})
    assert load_archetypes.PLUG_NOTE not in per_stop.meta["counts"]["notes"]


@pytest.mark.parametrize(
    "extra", [{"holidays": ["05-01"]}, {"saturday_factor": 0.5}, {"sunday_factor": 0}]
)
def test_a_log_carries_its_own_days(extra):
    assert "a log carries its own days" in _refused(
        {**LOG, "km": 100, "log": ["2023-03-01 18:00"], **extra}
    )


def test_a_bad_zone_is_refused_also_for_a_row_with_an_offset():
    assert "is not an IANA zone" in _refused(
        {
            **LOG,
            "km": 100,
            "log": ["2023-01-02T10:00+01:00"],
            "timezone": "Europe/Berln",
        }
    )


@pytest.mark.parametrize("year", [0, 1677, 1899, 2201, 9999])
def test_a_source_year_outside_the_calendar_is_refused(year):
    assert "the source year must be from 1900 to 2200" in _refused(TRUCKS, year=year)


def test_many_or_long_unknown_keys_are_named_in_short():
    text = _refused({**TRUCKS, **{f"k{i}": 1 for i in range(8)}, "x" * 5000: 1})
    assert "and 4 more" in text and len(text) < 700


def test_a_series_edited_by_hand_drops_the_peaks_of_the_counts():
    from services.profile_gen.refine import refine_series

    _net()
    res = _gen({**TRUCKS, "timezone": "Europe/Berlin"})
    out = refine_series(
        PyPSAService.get_active_context(),
        res.series["depot"],
        res.meta,
        [{"op": "scale_window", "hours": [18, 20], "factor": 0.5}],
        component_type="loads",
        attribute="p_set",
    )
    counts = out.meta["counts"]
    assert counts["edited_after"] is True and counts["stops_per_year"] == 7300
    assert not [k for k in counts if k.startswith("peak_")]
    assert "scale_mw" not in out.meta


def test_the_rows_of_a_log_stay_in_the_stored_record_and_are_short_in_the_answers(
    client, depot_project, session_ctx
):
    import json
    from pathlib import Path

    log = [f"2023-03-{d:02d} 18:00" for d in range(1, 9)]
    short = {"rows": 8, "first": log[:5]}
    params = {**LOG, "km": 100, "log": log, "timezone": "Europe/Amsterdam"}
    body = _post(client, depot_project, params=params).json()
    assert body["params"]["log"] == short
    assert body["counts"]["stops_per_year"] == 8
    # the stored record keeps every row: the series is made again from it
    stored = [
        json.loads(p.read_text())
        for p in Path(session_ctx(client).storage_dir).rglob(f"{body['job_id']}.json")
    ]
    assert len(stored) == 1 and stored[0]["params"]["log"] == log
    pending = client.get(f"/api/projects/{depot_project}/profiles/pending").json()[
        "pending"
    ]
    assert [r["params"]["log"] for r in pending if r["job_id"] == body["job_id"]] == [
        short
    ]
    refined = client.post(
        f"/api/projects/{depot_project}/profiles/refine",
        json={
            "job_id": body["job_id"],
            "component": "depot",
            "ops": [{"op": "scale_window", "hours": [18, 20], "factor": 0.5}],
        },
    )
    assert refined.status_code == 200, refined.text
    assert refined.json()["params"]["log"] == short


def test_an_answer_shortens_only_long_rows_of_a_count_kind():
    answer = load_archetypes.answer_record
    few = {"archetype": "vehicles", "params": {"log": ["a"] * 5, "km": 3}}
    assert answer(few) is few
    many = {
        "archetype": "vehicles",
        "params": {"log": list("abcdefg"), "km": 3},
        "x": 1,
    }
    assert answer(many) == {
        "archetype": "vehicles",
        "params": {"log": {"rows": 7, "first": list("abcde")}, "km": 3},
        "x": 1,
    }
    assert many["params"]["log"] == list("abcdefg")
    other = {"archetype": "industrial", "params": {"log": list("abcdefg")}}
    assert answer(other) is other
    assert answer({"archetype": "vehicles"}) == {"archetype": "vehicles"}


@pytest.mark.parametrize(
    "stamp", ["now", "today", "06:00", "2023-03-01", "1 March 2023 18:00"]
)
def test_a_log_time_is_a_full_date_and_time(stamp):
    # "today" would give another series on another day
    text = _refused({**LOG, "km": 100, "log": [stamp]}, year=pd.Timestamp.now().year)
    assert "log row 1 (1 in all) is not an arrival time" in text


@pytest.mark.parametrize(
    "stamp",
    [
        "2023-03-01 18:00",
        "2023-03-01T18:00:30",
        "2023-03-01T18:00Z",
        "2023-03-01 18:00+0100",
    ],
)
def test_the_usual_ways_to_write_a_log_time_are_taken(stamp):
    assert (
        _gen({**LOG, "km": 100, "log": [stamp]}).meta["counts"]["stops_per_year"] == 1
    )


def test_an_energy_too_small_to_hold_is_refused_not_divided_by():
    text = _refused({**_without("km", "kwh_per_km"), "kwh_per_stop": 5e-320})
    assert "these counts take no energy" in text
