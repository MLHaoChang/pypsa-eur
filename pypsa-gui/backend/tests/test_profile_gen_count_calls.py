"""Needs made from ship calls, crane moves and reefer plugs (issue 87, slice 2;
owner decision ARRIVALS-1): the count kinds ``ship_calls``, ``cranes`` and
``reefers`` of the load generator. Expected numbers are worked out by hand in
the comments."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from services.profile_gen import load_archetypes
from services.profile_gen.engine import generate_profile
from services.profile_gen.load_archetypes import (
    InvalidArchetypeParamsError,
    count_peaks,
)

NOW = "2026-10-20T00:00:00+00:00"
#: One ship of 2 MW, 24 h at berth, 1 h without shore power at each end.
SHIP = {
    "classes": {"feeder": {"mw": 2, "stay_h": 24}},
    "calls": [{"time": "2023-05-01 06:00", "class": "feeder"}],
    "connect_h": 1,
    "disconnect_h": 1,
}
FLEET = {
    "classes": {
        "feeder": {"mw": 2, "stay_h": 24, "per_year": 100},
        "deep_sea": {"mw": 6, "stay_h": 40, "per_year": 30},
    },
    "connect_h": 1,
    "disconnect_h": 1,
}
CRANES = {
    "classes": {"feeder": {"moves": 1000, "stay_h": 20, "per_year": 50}},
    "kwh_per_move": 6,
    "fed_back_share": 0.25,
    "cranes": 2,
    "crane_kw": 400,
}
REEFERS = {"plugs_in_use": 200, "kw_per_plug": 4, "kw_per_plug_max": 9}


def _gen(kind: str, params: dict, *, year: int = 2023):
    return generate_profile(
        points=["port"],
        technology=kind,
        params=params,
        year=year,
        now=NOW,
        family="load",
    )


def _mw(res) -> pd.Series:
    return res.series["port"] * res.meta["scale_mw"]


def _refused(kind: str, params: dict) -> str:
    with pytest.raises(InvalidArchetypeParamsError) as exc:
        _gen(kind, params)
    return exc.value.public


# ── ship calls ──────────────────────────────────────────────────────────────


def test_one_ship_of_2_mw_for_24_h_with_1_h_off_at_each_end_takes_44_mwh():
    res = _gen("ship_calls", SHIP)
    mw = _mw(res)
    # 22 h × 2 MW, from 07:00 to 05:00 the next day
    assert mw.sum() == pytest.approx(44.0)
    assert mw.loc["2023-05-01 07:00":"2023-05-02 04:00"].to_numpy() == pytest.approx(
        [2.0] * 22
    )
    assert mw.loc["2023-05-01 06:00"] == 0.0 and mw.loc["2023-05-02 05:00"] == 0.0
    c = res.meta["counts"]
    assert (c["calls_per_year"], c["calls_per_class"]) == (1, {"feeder": 1})
    assert c["energy_mwh"] == pytest.approx(44.0)
    assert c["peak_within_hour_per_unit"] * res.meta["scale_mw"] == pytest.approx(2.0)
    assert res.meta["archetype"] == "ship_calls" and res.meta["unit"] == "per_unit_mean"


def test_numbers_a_year_give_the_energy_of_the_calls():
    res = _gen("ship_calls", FLEET)
    # 100 × 22 h × 2 MW + 30 × 38 h × 6 MW
    assert _mw(res).sum() == pytest.approx(100 * 44 + 30 * 228)
    c = res.meta["counts"]
    assert c["calls_per_class"] == {"feeder": 100, "deep_sea": 30}
    assert c["energy_mwh"] == pytest.approx(11240.0)
    assert "seed" not in res.meta["params"]
    # evenly: the first feeder at half its distance of 87.6 h
    first = _mw(
        _gen("ship_calls", {**FLEET, "classes": {"feeder": FLEET["classes"]["feeder"]}})
    )
    assert first[first > 0].index[0] == pd.Timestamp("2023-01-02 20:00")  # 43.8 h + 1 h
    assert first.loc["2023-01-02 20:00"] == pytest.approx(0.2 * 2)  # from 20:48


def test_ships_wait_for_a_berth_and_the_overlap_sets_the_peak():
    calls = [
        {"time": "2023-05-01 06:00", "class": "feeder"},
        {"time": "2023-05-01 12:00", "class": "feeder"},
    ]
    two = _gen("ship_calls", {**SHIP, "calls": calls})
    assert _mw(two).max() == pytest.approx(4.0) and two.meta["counts"]["waited"] == 0
    one = _gen("ship_calls", {**SHIP, "calls": calls, "berths": 1})
    c = one.meta["counts"]
    # the second ship waits 18 h for the berth, then takes its own 44 MWh
    assert (c["waited"], c["leave_late"]) == (1, 1) and c[
        "longest_wait_h"
    ] == pytest.approx(18.0)
    assert _mw(one).max() == pytest.approx(2.0) and _mw(one).sum() == pytest.approx(
        88.0
    )
    assert _mw(one).loc["2023-05-02 07:00"] == pytest.approx(2.0)


def test_a_call_may_state_its_own_stay_and_its_offset():
    res = _gen(
        "ship_calls",
        {
            **SHIP,
            "timezone": "Europe/Amsterdam",
            "calls": [
                {"time": "2023-05-01 06:00", "class": "feeder", "stay_h": 12},
                {"time": "2023-09-01T06:00:00+00:00", "class": "feeder"},
            ],
        },
    )
    mw = _mw(res)
    assert mw.sum() == pytest.approx(10 * 2 + 22 * 2)
    assert mw.loc["2023-05-01 05:00"] == pytest.approx(
        2.0
    )  # 06:00 CEST + 1 h = 05:00 UTC
    assert (
        mw.loc["2023-09-01 07:00"] == pytest.approx(2.0)
        and mw.loc["2023-09-01 06:00"] == 0.0
    )


def test_a_random_spread_of_calls_repeats_by_its_seed():
    a = _gen("ship_calls", {**FLEET, "spread": "random", "berths": 2})
    b = _gen("ship_calls", {**FLEET, "spread": "random", "berths": 2})
    pd.testing.assert_frame_equal(a.series, b.series)
    assert a.meta == b.meta and isinstance(a.meta["params"]["seed"], int)
    other = _gen("ship_calls", {**FLEET, "spread": "random", "berths": 2, "seed": 5})
    assert not np.allclose(other.series["port"], a.series["port"])
    assert _mw(other).sum() == pytest.approx(_mw(a).sum()) == pytest.approx(11240.0)
    assert a.meta["counts"]["waited"] > 0


def test_a_number_a_year_that_is_not_whole_is_rounded_and_shown():
    feeder = {"mw": 2, "stay_h": 24, "per_year": 10.5}
    res = _gen("ship_calls", {**FLEET, "classes": {"feeder": feeder}})
    assert res.meta["counts"]["calls_per_year"] == 11
    assert _mw(res).sum() == pytest.approx(11 * 44)


@pytest.mark.parametrize(
    "params, text",
    [
        ({**SHIP, "connect_h": None}, "ship calls need connect_h"),
        (
            {k: v for k, v in SHIP.items() if k != "disconnect_h"},
            "ship calls need disconnect_h",
        ),
        (
            {**SHIP, "connect_h": 12, "disconnect_h": 12},
            "longer than the 24 h without shore power (calls row 1",
        ),
        ({**FLEET, "connect_h": 30}, "longer than the 31 h without shore power"),
        ({**SHIP, "classes": {}}, "classes must name 1 to 50 ship classes"),
        ({**SHIP, "classes": ["feeder"]}, "classes must name 1 to 50 ship classes"),
        (
            {**SHIP, "classes": {"feeder": {"mw": 2}}},
            "class feeder must state mw, stay_h (the list",
        ),
        (
            {**SHIP, "classes": {"feeder": {"mw": 2, "stay_h": 24, "per_year": 3}}},
            "the list of calls gives the numbers",
        ),
        (
            {**FLEET, "classes": {"feeder": {"mw": 2, "stay_h": 24}}},
            "class feeder must state mw, per_year, stay_h",
        ),
        (
            {**FLEET, "classes": {"feeder": {"mw": 0, "stay_h": 24, "per_year": 3}}},
            "class feeder: mw must be above 0",
        ),
        (
            {**FLEET, "classes": {"feeder": {"mw": 2, "stay_h": 9000, "per_year": 3}}},
            "class feeder: stay_h must be in",
        ),
        ({**FLEET, "classes": {"feeder": 5}}, "class feeder must state"),
        (
            {**FLEET, "classes": {"feeder": {"mw": 2, "stay_h": 24, "per_year": 0.2}}},
            "give no call in the year",
        ),
        (
            {
                **FLEET,
                "classes": {"feeder": {"mw": 2, "stay_h": 1, "per_year": 600000}},
            },
            "more than 500000 calls a year",
        ),
        ({**FLEET, "spread": "bunched"}, "spread must be even or random"),
        ({**SHIP, "spread": "random"}, "spread goes with numbers a year"),
        ({**SHIP, "calls": []}, "calls must be a list of rows"),
        ({**SHIP, "berths": 0}, "berths must be a whole number from 1"),
        ({**SHIP, "peak_mw": 4}, "its counts give the peak and the energy"),
        (
            {
                **FLEET,
                "berths": 1,
                "classes": {"f": {"mw": 2, "stay_h": 100, "per_year": 100}},
            },
            "10,000 place-hours",
        ),
    ],
)
def test_what_does_not_describe_ship_calls_is_refused(params, text):
    assert text in _refused("ship_calls", params)


def test_a_bad_call_is_named_by_its_row():
    good = {"time": "2023-05-01 06:00", "class": "feeder"}
    rows = [good, {"time": "soon", "class": "feeder"}, {"time": "2023-05-01 06:00", "class": "tanker"},
            {"time": "2023-05-01 06:00"}, {**good, "stay_h": 0}, {**good, "mw": 3}, "2023-05-01"]  # fmt: skip
    text = _refused("ship_calls", {**SHIP, "calls": rows})
    assert "calls row 2, 3, 4, 5, 6 and 1 more (6 in all) is not {time" in text
    text = _refused(
        "ship_calls", {**SHIP, "calls": [good, {**good, "time": "2024-01-01 00:00"}]}
    )
    assert "calls row 2 (1 in all) is not in the source year 2023" in text


def test_a_list_of_calls_longer_than_the_limit_is_refused(monkeypatch):
    monkeypatch.setattr(load_archetypes, "MAX_LOG_ROWS", 2)
    text = _refused("ship_calls", {**SHIP, "calls": SHIP["calls"] * 3})
    assert "the list has 3 calls; at most 2 are taken" in text


# ── cranes ──────────────────────────────────────────────────────────────────


def test_cranes_take_moves_times_energy_less_the_part_fed_back():
    res = _gen("cranes", CRANES)
    mw = _mw(res)
    # 50 calls × 1,000 moves × 6 kWh × (1 − 0.25) = 225 MWh; 4.5 MWh over 20 h
    assert mw.sum() == pytest.approx(225.0)
    assert mw.max() == pytest.approx(0.225)
    c = res.meta["counts"]
    assert c["moves_per_year"] == 50_000 and c["energy_mwh"] == pytest.approx(225.0)
    # the part fed back lowers the energy, not the peak: 2 cranes × 400 kW
    assert c["peak_within_hour_per_unit"] * res.meta["scale_mw"] == pytest.approx(0.8)
    peaks = count_peaks("cranes", res.meta["params"], 2023)
    working = peaks["mw"] > 0
    assert peaks.loc[working, "peak_within_hour_mw"].to_numpy() == pytest.approx(0.8)
    assert not peaks.loc[~working, "peak_within_hour_mw"].any()
    assert any("fed back lowers the energy, not the peak" in n for n in c["notes"])
    none_back = _gen("cranes", {**CRANES, "fed_back_share": 0})
    assert _mw(none_back).sum() == pytest.approx(300.0)
    assert none_back.meta["counts"]["peak_within_hour_per_unit"] * none_back.meta[
        "scale_mw"
    ] == pytest.approx(0.8)


def test_two_calls_at_once_work_with_their_own_cranes():
    calls = [{"time": "2023-03-01 00:00", "class": "feeder"}, {"time": "2023-03-01 10:00", "class": "feeder"}]  # fmt: skip
    cranes = {
        **CRANES,
        "classes": {"feeder": {"moves": 1000, "stay_h": 20}},
        "calls": calls,
    }
    peaks = count_peaks("cranes", cranes, 2023)
    assert peaks.loc["2023-03-01 12:00"].to_numpy() == pytest.approx([0.45, 1.6])
    assert peaks.loc["2023-03-01 05:00"].to_numpy() == pytest.approx([0.225, 0.8])
    one_berth = _gen("cranes", {**cranes, "berths": 1})
    assert one_berth.meta["counts"]["waited"] == 1
    assert count_peaks("cranes", one_berth.meta["params"], 2023)[
        "peak_within_hour_mw"
    ].max() == pytest.approx(0.8)


def test_moves_the_cranes_cannot_make_in_the_stay_are_refused_with_both_numbers():
    # 1,000 moves × 6 kWh = 6 MWh; 2 × 400 kW × 7 h = 5.6 MWh
    short = {
        **CRANES,
        "classes": {"feeder": {"moves": 1000, "stay_h": 7, "per_year": 50}},
    }
    text = _refused("cranes", short)
    assert "need 6.000 MWh, and 2 crane(s) give 5.600 MWh in its 7 h" in text
    # the gross energy counts, not what is left after feeding back
    assert "need 6.000 MWh" in _refused("cranes", {**short, "fed_back_share": 0.5})
    # exactly enough is taken: 7.5 h
    _gen(
        "cranes",
        {
            **CRANES,
            "classes": {"feeder": {"moves": 1000, "stay_h": 7.5, "per_year": 5}},
        },
    )
    calls = [{"time": "2023-03-01 00:00", "class": "feeder"},
             {"time": "2023-03-02 00:00", "class": "feeder", "stay_h": 5}]  # fmt: skip
    text = _refused(
        "cranes",
        {
            **CRANES,
            "classes": {"feeder": {"moves": 1000, "stay_h": 20}},
            "calls": calls,
        },
    )
    assert text.endswith("(calls row 2 (1 in all))")


@pytest.mark.parametrize(
    "params, text",
    [
        ({**CRANES, "kwh_per_move": None}, "cranes need kwh_per_move"),
        ({**CRANES, "cranes": None}, "cranes need cranes"),
        ({**CRANES, "crane_kw": None}, "cranes need crane_kw"),
        ({**CRANES, "cranes": 1.5}, "cranes must be a whole number from 1"),
        ({**CRANES, "fed_back_share": 1}, "fed_back_share must be in"),
        ({**CRANES, "fed_back_share": -0.1}, "fed_back_share must be in"),
        (
            {**CRANES, "classes": {"feeder": {"mw": 2, "stay_h": 20, "per_year": 5}}},
            "class feeder must state moves, per_year, stay_h",
        ),
        ({**CRANES, "connect_h": 1}, "cranes does not take connect_h"),
    ],
)
def test_what_does_not_describe_cranes_is_refused(params, text):
    assert text in _refused("cranes", params)


# ── reefers ─────────────────────────────────────────────────────────────────


def test_reefer_plugs_take_plugs_times_mean_kw_all_year():
    res = _gen("reefers", REEFERS)
    mw = _mw(res)
    # 200 × 4 kW = 0.8 MW, 8,760 h
    assert mw.to_numpy() == pytest.approx(np.full(8760, 0.8))
    assert mw.sum() == pytest.approx(0.8 * 8760)
    c = res.meta["counts"]
    assert c["plugs_in_use"] == 200 and c["energy_mwh"] == pytest.approx(7008.0)
    assert "waited" not in c
    # the largest kW of every plug is the peak inside the hour: 200 × 9 kW
    assert c["peak_within_hour_per_unit"] * res.meta["scale_mw"] == pytest.approx(1.8)
    assert c["peak_hourly_per_unit"] == pytest.approx(1.0)
    peaks = count_peaks("reefers", REEFERS, 2023, scale_mw=res.meta["scale_mw"] * 2)
    assert peaks.iloc[100].to_numpy() == pytest.approx([1.6, 3.6])


def test_the_summer_factor_lifts_the_mean_towards_the_peak_day():
    res = _gen("reefers", {**REEFERS, "summer_factor": 1.5})
    mw = _mw(res)
    assert mw.loc["2023-07-19 12:00"] == pytest.approx(1.2)  # day 200: 0.8 × 1.5
    assert mw.loc["2023-01-17 12:00"] == pytest.approx(
        0.8, rel=1e-3
    )  # half a year away
    assert mw.idxmax().dayofyear == 200
    # the cosine is half way on average: 0.8 MW × 1.25 × 8,760 h
    assert mw.sum() == pytest.approx(8760.0)
    assert res.meta["counts"]["energy_mwh"] == pytest.approx(float(mw.sum()))
    south = _mw(
        _gen("reefers", {**REEFERS, "summer_factor": 1.5, "ambient_peak_day": 17})
    )
    assert south.idxmax().dayofyear == 17


@pytest.mark.parametrize(
    "params, text",
    [
        ({**REEFERS, "plugs_in_use": None}, "reefers need plugs_in_use"),
        ({**REEFERS, "kw_per_plug": None}, "reefers need kw_per_plug"),
        ({"plugs_in_use": 200, "kw_per_plug": 4}, "reefers need kw_per_plug_max"),
        ({**REEFERS, "plugs_in_use": 0}, "plugs_in_use must be above 0"),
        (
            {**REEFERS, "kw_per_plug_max": 3},
            "kw_per_plug_max (3) is under the summer mean (4",
        ),
        (
            {**REEFERS, "summer_factor": 2.5},
            "kw_per_plug_max (9) is under the summer mean (10",
        ),
        ({**REEFERS, "summer_factor": 0.9}, "summer_factor must be in"),
        ({**REEFERS, "ambient_peak_day": 0}, "ambient_peak_day must be in"),
        ({**REEFERS, "berths": 2}, "reefers does not take berths"),
        ({**REEFERS, "annual_mwh": 5}, "its counts give the peak and the energy"),
    ],
)
def test_what_does_not_describe_reefers_is_refused(params, text):
    assert text in _refused("reefers", params)


# ── all kinds ───────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "kind, params, energy",
    [
        ("ship_calls", {**FLEET, "berths": 2, "spread": "random"}, 100 * 44 + 30 * 228),
        (
            "ship_calls",
            {**SHIP, "calls": [{"time": "2023-12-31 20:00", "class": "feeder"}]},
            44,
        ),
        ("cranes", {**CRANES, "berths": 1}, 225),
        ("reefers", REEFERS, 7008),
    ],
)
def test_the_energy_of_the_series_is_the_energy_of_the_counts(kind, params, energy):
    res = _gen(kind, params)
    assert _mw(res).sum() == pytest.approx(energy)
    assert res.meta["counts"]["energy_mwh"] == pytest.approx(energy)
    assert float(res.series["port"].mean()) == pytest.approx(1.0)
    again = _gen(kind, res.meta["params"])
    pd.testing.assert_frame_equal(again.series, res.series)
    assert again.meta == res.meta
    peaks = count_peaks(kind, res.meta["params"], 2023)
    assert (peaks["peak_within_hour_mw"] >= peaks["mw"] - 1e-12).all()
    with pytest.raises(InvalidArchetypeParamsError, match="name one load, not 2"):
        generate_profile(
            points=["a", "b"], technology=kind, params=params, year=2023, family="load"
        )


def test_the_sum_of_peaks_of_several_kinds_is_called_an_upper_value():
    for kind, params in (
        ("ship_calls", SHIP),
        ("cranes", CRANES),
        ("reefers", REEFERS),
    ):
        assert any(
            "upper value" in n for n in _gen(kind, params).meta["counts"]["notes"]
        )
    assert set(load_archetypes.COUNT_KINDS) == {
        "vehicles",
        "ship_calls",
        "cranes",
        "reefers",
    }
    assert not set(load_archetypes.COUNT_KINDS) & set(load_archetypes.ARCHETYPES)


# ── found in review ─────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "mean, factor, most", [(3, 1.1, 3.3), (7, 1.1, 7.7), (4, 1.0, 4)]
)
def test_a_largest_kw_equal_to_the_summer_mean_is_taken(mean, factor, most):
    res = _gen(
        "reefers",
        {
            **REEFERS,
            "kw_per_plug": mean,
            "summer_factor": factor,
            "kw_per_plug_max": most,
        },
    )
    assert res.meta["counts"]["plugs_in_use"] == 200


@pytest.mark.parametrize(
    "kind, params", [("ship_calls", FLEET), ("cranes", CRANES), ("reefers", REEFERS)]
)
def test_holidays_go_with_vehicles_only(kind, params):
    assert f"{kind} does not take holidays" in _refused(
        kind, {**params, "holidays": ["05-01"]}
    )
    assert "holidays" not in load_archetypes.resolve_defaults(kind)
    assert load_archetypes.resolve_defaults("vehicles")["holidays"] == []


def test_ships_and_their_cranes_draw_the_same_timetable():
    ships = {"feeder": {"mw": 2, "stay_h": 24, "per_year": 40}}
    moves = {"feeder": {"moves": 1000, "stay_h": 24, "per_year": 40}}
    at_berth = _mw(
        _gen(
            "ship_calls",
            {
                **FLEET,
                "classes": ships,
                "spread": "random",
                "connect_h": 0,
                "disconnect_h": 0,
            },
        )
    )
    working = _mw(_gen("cranes", {**CRANES, "classes": moves, "spread": "random"}))
    assert ((at_berth > 0) == (working > 0)).all() and (working > 0).sum() > 500
    other = _mw(
        _gen("cranes", {**CRANES, "classes": moves, "spread": "random", "seed": 4})
    )
    assert ((at_berth > 0) != (other > 0)).any()


def test_a_class_name_is_short():
    text = _refused(
        "ship_calls",
        {**FLEET, "classes": {"x" * 41: {"mw": 2, "stay_h": 24, "per_year": 3}}},
    )
    assert "a class name must be 1 to 40 characters" in text and len(text) < 120
    assert "a class name must be" in _refused(
        "ship_calls", {**FLEET, "classes": {"": {}}}
    )


@pytest.mark.parametrize("stamp", ["now", "today", "06:00"])
def test_a_call_time_is_a_full_date_and_time(stamp):
    text = _refused(
        "ship_calls", {**SHIP, "calls": [{"time": stamp, "class": "feeder"}]}
    )
    assert "calls row 1 (1 in all) is not {time" in text


def test_a_long_list_of_calls_is_short_in_an_answer():
    calls = [{"time": f"2023-05-{d:02d} 06:00", "class": "feeder"} for d in range(1, 9)]
    res = _gen("ship_calls", {**SHIP, "calls": calls})
    answer = load_archetypes.answer_record(res.meta)
    assert answer["params"]["calls"] == {"rows": 8, "first": calls[:5]}
    assert res.meta["params"]["calls"] == calls


def test_evenly_spread_classes_never_arrive_in_the_same_minute():
    def fleet(**numbers):
        return {**FLEET, "berths": 1, "connect_h": 0, "disconnect_h": 0,
                "classes": {k: {"mw": 2, "stay_h": 24, "per_year": n} for k, n in numbers.items()}}  # fmt: skip

    # 52 + 52 calls of 24 h on one berth: 104 at 84.2 h from each other, nobody waits
    two = _gen("ship_calls", fleet(a=52, b=52))
    assert two.meta["counts"]["waited"] == 0
    assert two.meta["counts"]["calls_per_class"] == {"a": 52, "b": 52}
    mw = _mw(two)
    assert mw.max() == pytest.approx(2.0) and mw.sum() == pytest.approx(104 * 48)
    starts = mw[(mw > 0) & (mw.shift(1, fill_value=0.0) == 0)].index
    assert len(starts) == 104
    gaps = np.diff(starts.asi8) / 3.6e12
    assert gaps.min() >= 84 and gaps.max() <= 85
    # 12 + 4 + 36 calls without a berth limit: one ship at a time, 2 MW, not 6 MW
    three = _gen("ship_calls", {**fleet(a=12, b=4, c=36), "berths": None})
    assert _mw(three).max() == pytest.approx(2.0)
    assert three.meta["counts"]["calls_per_class"] == {"a": 12, "b": 4, "c": 36}
    assert three.meta["counts"]["peak_within_hour_per_unit"] * three.meta[
        "scale_mw"
    ] == pytest.approx(2.0)
    # each class keeps its own equal rhythm: the 4 calls of b lie a quarter of a year apart
    only_b = fleet(a=12, b=4, c=36)
    only_b["classes"]["a"]["mw"] = only_b["classes"]["c"]["mw"] = 1e-6
    b = _mw(_gen("ship_calls", {**only_b, "berths": None}))
    b_starts = b[(b > 1) & (b.shift(1, fill_value=0.0) < 1)].index
    assert len(b_starts) == 4
    assert np.diff(b_starts.asi8) / 3.6e12 == pytest.approx([2190] * 3, abs=170)
