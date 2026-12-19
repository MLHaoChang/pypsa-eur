"""LG-14: the ComStock medium-office shapes through the existing ``library`` archetype.

Expected values come from the committed raw quarter-hour rows (tests/fixtures) and from
calendar arithmetic written here, never from the generator. The shapes are modelled,
calibration-informed simulation output, not customer meter data.
"""

from __future__ import annotations

import hashlib
import json

import numpy as np
import pandas as pd
import pytest

from services.profile_gen import load_archetypes
from services.profile_gen.engine import generate_profile
from services.profile_gen.load_archetypes import InvalidArchetypeParamsError

NOW = "2026-12-19T00:00:00+00:00"
LIB = load_archetypes.LIBRARY_DIR
SET = json.loads((LIB / "comstock_ma_office.json").read_text())
EL = "comstock_ma_office_electricity"
PARTS = [
    "comstock_ma_office_cooling",
    "comstock_ma_office_heating",
    "comstock_ma_office_other",
]
GAS = "comstock_ma_office_gas"
NY = "America/New_York"


def _gen(profile_id, params=None, *, year=2023, tz=NY):
    p = {"profile_id": profile_id, "annual_mwh": 1000.0, **(params or {})}
    if tz:
        p["timezone"] = tz
    return generate_profile(
        points=["L1"],
        technology="library",
        params=p,
        year=year,
        resolution="hourly",
        now=NOW,
        family="load",
    )


def _table(pid):
    df = pd.read_csv(LIB / f"{pid}.csv")
    return {
        (int(r.month), r.daytype, int(r.hour)): float(r.factor) for r in df.itertuples()
    }


def _std_factor(tab, utc_ts, tz=NY, offset_h=-5):
    """Independent mapping: UTC -> fixed standard-time clock, then the table cell."""
    t = pd.Timestamp(utc_ts) + pd.Timedelta(hours=offset_h)
    return tab[(t.month, "weekday" if t.dayofweek < 5 else "weekend", t.hour)]


# LG-14-01 ------------------------------------------------------------------


@pytest.mark.parametrize("year", [2023, 2024])
def test_scaling_integrates_power_over_hours_to_the_stated_annual_mwh(year):
    res = _gen(EL, year=year)
    s = res.series["L1"]
    scale_mw = res.meta["scale_mw"]
    assert len(s) == (8784 if year == 2024 else 8760)
    # power (MW) x 1 h per snapshot, summed: MWh. Written out, not via the engine.
    energy = float((s.to_numpy() * scale_mw * 1.0).sum())
    assert energy == pytest.approx(1000.0, rel=1e-12)
    tab = _table(EL)
    expected = np.array([_std_factor(tab, t) for t in s.index])
    assert s.to_numpy() / s.to_numpy().mean() == pytest.approx(
        expected / expected.mean(), rel=1e-12
    )


def test_shipped_factors_match_the_raw_quarter_hours_behind_three_cells():
    raw = pd.read_csv(pathlib_fixture())
    peaks = SET_PEAKS
    for col, pid, peak in (
        ("electricity_kwh", EL, peaks["electricity"]),
        ("cooling_kwh", PARTS[0], peaks["electricity"]),
        ("heating_kwh", PARTS[1], peaks["electricity"]),
        ("gas_kwh", GAS, peaks["gas"]),
    ):
        tab = _table(pid)
        for (m, d, h), g in raw.groupby(["month", "daytype", "hour"]):
            kw = g[col].to_numpy() * 4.0  # kWh per 15 min -> kW
            assert len(kw) % 4 == 0 and len(kw) >= 4  # whole hours of quarter-hour rows
            assert tab[(m, d, h)] == pytest.approx(kw.mean() / peak, abs=1.5e-6)


def pathlib_fixture():
    from pathlib import Path

    return Path(__file__).parent / "fixtures" / "comstock_ma_office_cells.csv"


SET_PEAKS = {
    "electricity": 282181.0883181818,
    "gas": 180482.32713043477,
}  # kW, from the raw file


# LG-14-02 ------------------------------------------------------------------


def test_a_leap_year_keeps_february_29_on_its_weekday_cell():
    s = _gen(EL, year=2024).series["L1"]
    feb29 = s.loc["2024-02-29"]
    assert len(feb29) == 24 and np.isfinite(feb29.to_numpy()).all()
    tab = _table(EL)
    # Thursday 2024-02-29 15:00 UTC = 10:00 standard time, a weekday in February
    mean = np.mean([_std_factor(tab, t) for t in s.index])
    assert s.loc["2024-02-29T15:00"] == pytest.approx(tab[(2, "weekday", 10)] / mean)


def test_the_table_is_read_on_standard_time_not_the_dst_wall_clock():
    s = _gen(EL, year=2023).series["L1"]
    tab = _table(EL)
    mean = np.mean([_std_factor(tab, t) for t in s.index])
    # Wednesday 2023-07-12 17:00 UTC = 13:00 EDT = 12:00 standard time
    assert s.loc["2023-07-12T17:00"] == pytest.approx(tab[(7, "weekday", 12)] / mean)
    # the spring-forward day still has 24 distinct UTC hours, none dropped or NaN
    day = s.loc["2023-03-12"]
    assert len(day) == 24 and np.isfinite(day.to_numpy()).all()


def test_a_comstock_shape_refuses_a_missing_timezone():
    with pytest.raises(InvalidArchetypeParamsError, match="timezone"):
        _gen(EL, tz=None)


# LG-14-03 ------------------------------------------------------------------


def test_electricity_parts_add_up_cell_by_cell_and_gas_stays_its_own_carrier():
    tabs = {p: _table(p) for p in PARTS}
    el = _table(EL)
    for cell, v in el.items():
        assert sum(tabs[p][cell] for p in PARTS) == pytest.approx(v, abs=4e-6)
    assert SET["profiles"][EL]["components"] == PARTS
    assert SET["profiles"][EL]["carrier"] == "electricity"
    assert SET["profiles"][GAS]["carrier"] == "natural_gas"
    assert "fuel energy" in SET["profiles"][GAS]["note"]
    assert all(
        GAS not in SET["profiles"][p].get("components", []) for p in SET["profiles"]
    )


def test_parts_scaled_by_their_energy_shares_sum_to_the_scaled_total_every_hour():
    total = _gen(EL, year=2023)
    t_s = total.series["L1"].to_numpy() * total.meta["scale_mw"]
    # shares of the target-year energy, from the tables alone
    idx = total.series["L1"].index
    cols = {p: np.array([_std_factor(_table(p), t) for t in idx]) for p in PARTS}
    el = np.array([_std_factor(_table(EL), t) for t in idx])
    parts_mwh = {p: float(1000.0 * cols[p].sum() / el.sum()) for p in PARTS}
    gens = {p: _gen(p, {"annual_mwh": parts_mwh[p]}) for p in PARTS}
    summed = sum(g.series["L1"].to_numpy() * g.meta["scale_mw"] for g in gens.values())
    assert summed == pytest.approx(t_s, rel=1e-4)
    assert float(summed.sum()) == pytest.approx(1000.0, rel=1e-4)


# LG-14-04 ------------------------------------------------------------------


def test_the_modelled_label_and_cohort_limits_ride_in_the_meta():
    meta = _gen(EL).meta
    assert meta["provenance"] == "modelled/calibration-informed"
    src = meta["library_source"]
    assert src["attribution"].startswith(
        "NREL End-Use Load Profiles for the U.S. Building Stock"
    )
    assert src["release"] == "2025/comstock_amy2018_release_3"
    assert any("not customer meter" in x or "meter records" in x for x in src["limits"])
    assert meta["library_carrier"] == "electricity"
    assert meta["library_profile"] == EL


def test_the_synthetic_library_shapes_keep_their_label_and_carry_no_source():
    meta = generate_profile(
        points=["L1"],
        technology="library",
        params={"profile_id": "commercial_office", "annual_mwh": 1000.0},
        year=2023,
        resolution="hourly",
        now=NOW,
        family="load",
    ).meta
    assert meta["provenance"] == "synthetic/assumed"
    assert "library_source" not in meta


# LG-14-05 ------------------------------------------------------------------


def test_another_climate_is_allowed_but_the_unmapped_weather_is_stated():
    ny = _gen(EL).meta["library_mapping"]
    de = _gen(EL, tz="Europe/Berlin").meta["library_mapping"]
    assert ny["same_standard_time"] is True and de["same_standard_time"] is False
    assert (
        "weather" in de["note"] and "MA" in de["note"] and "Europe/Berlin" in de["note"]
    )


@pytest.mark.parametrize("bad", [0.0, -5.0, float("nan"), float("inf")])
def test_zero_negative_or_nonfinite_annual_demand_is_refused(bad):
    with pytest.raises(InvalidArchetypeParamsError):
        _gen(EL, {"annual_mwh": bad})


def test_every_comstock_series_is_finite_nonnegative_and_mean_normalised():
    for pid in [EL, GAS, *PARTS]:
        s = _gen(pid).series["L1"].to_numpy()
        assert np.isfinite(s).all() and (s >= 0).all()
        assert s.mean() == pytest.approx(1.0)


def test_the_old_synthetic_shapes_and_their_index_are_byte_identical():
    want = {
        "index.csv": "9a35ad3190ded2ef70bb9cbe3519779cb60e4c84a1a034ff783f505209dbf165",
        "commercial_office.csv": "7b593fc3fa4a6f61a666021ec4a1e4707d17bab94b0ed26d434d670f0ab88c2a",
        "industrial_two_shift.csv": "5fc6e09b43b6133d3645f69866d8f5d639844cac8e84e691526b33901f7f14bf",
    }
    for name, sha in want.items():
        assert hashlib.sha256((LIB / name).read_bytes()).hexdigest() == sha, name
