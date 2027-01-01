"""Monthly targets and local-clock patterns on a complete UTC source year."""

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from services.profile_gen import calendar_shape as cs
from services.profile_gen.engine import ProfileGenError, generate_profile


@pytest.fixture
def flat():
    idx = pd.date_range("2030-01-01", periods=8760, freq="h", name="snapshot")
    return pd.Series(10.0, index=idx, name="load MW")


def test_yearly_energy_and_unchanged_months_by_hand(flat):
    original = flat.copy()
    before = cs.monthly_values(flat)
    assert sum(row["energy"] for row in before) == 87_600
    assert before[0] == {
        "month": 1,
        "hours": 744,
        "mean": 10.0,
        "peak": 10.0,
        "energy": 7440.0,
    }
    updated, report = cs.set_monthly(flat, {1: 14_880}, kind="energy")
    assert report["months"] == [
        {
            "month": 1,
            "asked": 14_880.0,
            "reached": 14_880.0,
            "factor": 2.0,
            "hours_at_cap": 0,
        }
    ]
    assert report["timezone"] == "UTC"
    assert report["kind"] == "energy"
    assert report["energy_change"] == 7440
    assert updated.sum() == 95_040
    assert updated.iloc[:744].eq(20).all()
    pd.testing.assert_series_equal(updated.iloc[744:], flat.iloc[744:])
    pd.testing.assert_series_equal(flat, original)


@pytest.mark.parametrize(
    "kind, target", [("mean", 12.0), ("peak", 12.0), ("energy", 6000.0)]
)
def test_each_monthly_target_uses_its_own_measure(flat, kind, target):
    flat.iloc[::2] = 2
    updated, _ = cs.set_monthly(flat, {2: target}, kind=kind)
    assert cs.monthly_values(updated)[1][kind] == pytest.approx(target, rel=1e-9)
    assert updated.iloc[744] / updated.iloc[745] == pytest.approx(0.2)
    old_target = cs.monthly_values(flat)[1][kind]
    same, report = cs.set_monthly(flat, {2: old_target}, kind=kind)
    pd.testing.assert_series_equal(same, flat, rtol=1e-9)
    assert report["months"][0]["factor"] == 1


def test_berlin_month_uses_local_clock(flat):
    flat.iloc[-1] = 42
    rows = cs.monthly_values(flat, timezone="Europe/Berlin")
    assert [row["month"] for row in rows] == list(range(1, 13))
    assert sum(row["hours"] for row in rows) == 8760
    assert (rows[2]["hours"], rows[9]["hours"]) == (743, 745)
    assert rows[0]["peak"] == 42
    assert rows[-1]["peak"] == 10
    shaped, report = cs.set_monthly(
        flat, {1: 84}, kind="peak", timezone="Europe/Berlin"
    )
    assert report["timezone"] == "Europe/Berlin"
    assert shaped.iloc[-1] == 84
    assert shaped.loc["2030-01-31 22:00"] == 20
    assert shaped.loc["2030-01-31 23:00"] == 10


def test_halftime_offset_and_adjacent_local_year(flat):
    flat.iloc[-5:] = 42
    nepal = cs.monthly_values(flat, timezone="Asia/Kathmandu")
    assert nepal[0]["peak"] == 42
    assert nepal[-1]["peak"] == 10
    flat.iloc[:4] = 99
    newfoundland = cs.monthly_values(flat, timezone="America/St_Johns")
    assert newfoundland[-1]["peak"] == 99
    assert newfoundland[0]["peak"] == 10
    s = cs.repeat(list(range(24)), 2030, timezone="Asia/Kolkata")
    assert s.iloc[0] == 5
    assert s.iloc[-1] == 4


def test_berlin_pattern_keeps_both_autumn_hours_and_skips_spring_hour():
    zone = "Europe/Berlin"
    shape = cs.from_pattern(2030, weekday=list(range(24)), timezone=zone)
    local = shape.set_axis(shape.index.tz_localize("UTC").tz_convert(zone))
    assert list(local.loc["2030-03-31"]) == [0, 1, *range(3, 24)]
    assert list(local.loc["2030-10-27"]) == [0, 1, 2, 2, *range(3, 24)]
    assert len(shape) == 8760
    assert shape.notna().all()
    pd.testing.assert_series_equal(
        shape, cs.repeat(list(range(24)), 2030, timezone=zone)
    )


def test_holiday_uses_sunday_and_monthly_pattern_is_local():
    zone = "Europe/Berlin"
    factors = [2] + [1] * 11
    kwargs = {"weekday": [10] * 24, "saturday": [7] * 24, "sunday": [3] * 24}
    shape = cs.from_pattern(
        2030, **kwargs, holidays=["2030-01-01"], monthly=factors, timezone=zone
    )
    assert shape.loc["2030-01-01"].iloc[0] == 6
    assert shape.loc["2030-01-05"].iloc[0] == 14
    assert shape.loc["2030-01-06"].iloc[0] == 6
    assert shape.loc["2030-01-07"].iloc[0] == 20
    assert shape.iloc[-1] == 6


def test_default_weekends_and_monday_based_week():
    # 2030-01-01 is Tuesday; its first Monday is January 7.
    block = list(range(168))
    s = cs.repeat(block, 2030)
    assert s.iloc[0] == 24
    assert s.loc["2030-01-07 00:00"] == 0
    pd.testing.assert_series_equal(
        cs.from_pattern(2030, weekday=list(range(24))),
        cs.repeat(list(range(24)), 2030),
    )
    utc = cs.repeat(block, 2030, timezone="America/New_York")
    # 00:00 UTC was Monday at 19:00 local, in December of the prior year.
    assert utc.iloc[0] == 19


def test_working_day_pattern_hand_total_and_leap_year():
    weekday = [4] * 8 + [10] * 10 + [4] * 6
    s = cs.from_pattern(2030, weekday=weekday, saturday=[4] * 24, sunday=[4] * 24)
    assert s.loc["2030-01-01"].sum() == 156
    assert s.loc["2030-01-05"].sum() == 96
    assert s.sum() == 50_700
    leap = cs.repeat([1] * 24, 2032)
    assert len(leap) == 8784
    assert cs.monthly_values(leap)[1]["hours"] == 696
    pd.testing.assert_series_equal(leap, cs.repeat([1] * 24, 2032))


def test_capped_mean_redistributes_energy_instead_of_only_clipping(flat):
    flat /= 10
    flat.iloc[::2] = 0.25
    updated, report = cs.set_monthly(flat, {1: 0.8}, kind="mean", upper=1.0)
    jan = updated.iloc[:744]
    np.testing.assert_allclose(jan.iloc[::2], 0.6, rtol=1e-9)
    assert jan.iloc[1::2].eq(1).all()
    assert report["months"][0]["hours_at_cap"] == 372
    assert report["months"][0]["factor"] == pytest.approx(2.4)
    assert report["months"][0]["reached"] == pytest.approx(0.8, rel=1e-9)
    same, _ = cs.set_monthly(updated, {1: 0.8}, kind="mean", upper=1.0)
    pd.testing.assert_series_equal(same, updated, rtol=1e-9)
    energy, _ = cs.set_monthly(flat, {1: 0.8 * 744}, kind="energy", upper=1.0)
    pd.testing.assert_series_equal(updated, energy)


def test_zero_month_bound_and_peak_cap(flat):
    flat[:] = 0
    zeros, _ = cs.set_monthly(flat, {1: 0}, kind="mean", upper=1)
    pd.testing.assert_series_equal(flat, zeros)
    nonzero = flat + 5
    zero_target, _ = cs.set_monthly(nonzero, {1: 0}, kind="energy")
    assert zero_target.iloc[:744].eq(0).all()
    pd.testing.assert_series_equal(zero_target.iloc[744:], nonzero.iloc[744:])
    with pytest.raises(ProfileGenError, match=r"month 1.*zero"):
        cs.set_monthly(flat, {1: 1}, kind="mean")
    flat.iloc[::2] = 0.25
    capped, _ = cs.set_monthly(flat, {1: 0.5}, kind="mean", upper=1)
    assert capped.iloc[:744:2].eq(1).all()
    assert capped.iloc[1:744:2].eq(0).all()
    with pytest.raises(ProfileGenError, match=r"month 1.*at most 0\.5"):
        cs.set_monthly(flat, {1: 0.6}, kind="mean", upper=1)
    with pytest.raises(ProfileGenError, match=r"month 1.*at most 1"):
        cs.set_monthly(flat, {1: 1.01}, kind="peak", upper=1)
    capped, _ = cs.set_monthly(flat, {1: 1}, kind="peak", upper=1)
    assert capped.iloc[:744:2].eq(1).all()
    assert capped.iloc[1:744:2].eq(0).all()


@pytest.mark.parametrize("target", [-1, np.nan, np.inf, True, np.bool_(False), "1"])
def test_invalid_target_names_its_month(flat, target):
    with pytest.raises(ProfileGenError, match="month 3"):
        cs.set_monthly(flat, {3: target}, kind="mean")


@pytest.mark.parametrize("month", [0, 13, "2", 2.0, True])
def test_invalid_month_keys(flat, month):
    with pytest.raises(ProfileGenError, match="month"):
        cs.set_monthly(flat, {month: 1}, kind="peak")


def test_no_alias_for_duplicate_text_key_and_no_invalid_kind(flat):
    with pytest.raises(ProfileGenError, match=r"month.*2"):
        cs.set_monthly(flat, {2: 1, "2": 5}, kind="mean")
    with pytest.raises(ProfileGenError, match="kind"):
        cs.set_monthly(flat, {1: 1}, kind="minimum")


@pytest.mark.parametrize("bad", [-2, np.nan, np.inf])
def test_bad_series_value_names_the_local_month(flat, bad):
    flat.iloc[-1] = bad
    with pytest.raises(ProfileGenError, match="month 1"):
        cs.monthly_values(flat, timezone="Europe/Berlin")


def test_a_complete_hourly_index_in_order_is_mandatory(flat):
    bad_indexes = [flat.index + pd.Timedelta(hours=1), flat.index[::-1]]
    duplicated = flat.index.to_list()
    duplicated[100] = duplicated[99]
    bad_indexes.append(pd.DatetimeIndex(duplicated))
    bad_indexes.append(
        flat.index.tz_localize("Europe/Berlin", ambiguous="NaT", nonexistent="NaT")
    )
    for index in bad_indexes:
        with pytest.raises(ProfileGenError, match="whole UTC year"):
            cs.monthly_values(flat.set_axis(index))
    with pytest.raises(ProfileGenError, match="whole UTC year"):
        cs.monthly_values(flat.iloc[:-1])
    seconds = flat.set_axis(flat.index.as_unit("s"))
    assert cs.monthly_values(seconds) == cs.monthly_values(flat)
    aware = flat.tz_localize("UTC")
    assert cs.monthly_values(aware) == cs.monthly_values(flat)
    updated, _ = cs.set_monthly(aware, {}, kind="mean")
    pd.testing.assert_series_equal(updated, aware)


@pytest.mark.parametrize(
    "call",
    [
        lambda: cs.repeat([1] * 25, 2030),
        lambda: cs.from_pattern(2030, weekday=[1] * 23),
        lambda: cs.from_pattern(2030, weekday=[1] * 24, saturday=[1] * 25),
        lambda: cs.from_pattern(2030, weekday=[1] * 24, monthly=[1] * 11),
        lambda: cs.from_pattern(2030, weekday=[1] * 24, monthly=[1] * 11 + [np.inf]),
        lambda: cs.from_pattern(2030, weekday=[1] * 24, holidays=["02-30"]),
        lambda: cs.repeat([1] * 24, 2030, timezone="unknown"),
    ],
)
def test_bad_patterns_are_typed_refusals(call):
    with pytest.raises(ProfileGenError):
        call()


def test_shipped_comstock_load_and_captured_solar_profile():
    res = generate_profile(
        family="load",
        technology="library",
        points=["building"],
        year=2023,
        params={
            "profile_id": "comstock_ma_office_electricity",
            "annual_mwh": 1000.0,
            "timezone": "America/New_York",
        },
    )
    load = res.series["building"] * res.meta["scale_mw"]
    assert load.sum() == pytest.approx(1000, rel=1e-9)
    june = cs.monthly_values(load, timezone="America/New_York")[5]
    shape, _ = cs.set_monthly(
        load, {6: 120}, kind="energy", timezone="America/New_York"
    )
    assert cs.monthly_values(shape, timezone="America/New_York")[5][
        "energy"
    ] == pytest.approx(120, rel=1e-9)
    assert shape.sum() == pytest.approx(1120 - june["energy"], rel=1e-9)

    fixture = Path(__file__).parent / "fixtures/profile_gen/untuned_master_1871073.npz"
    with np.load(fixture) as profiles:
        solar = pd.Series(profiles["solar"][:, 0], index=load.index)
    july = cs.monthly_values(solar)[6]
    target = july["mean"] * 1.35
    adjusted, report = cs.set_monthly(solar, {7: target}, kind="mean", upper=1)
    assert cs.monthly_values(adjusted)[6]["mean"] == pytest.approx(target, rel=1e-9)
    assert report["months"][0]["hours_at_cap"] > 0
    assert adjusted.max() <= 1
    assert adjusted[solar == 0].eq(0).all()


def test_finite_month_target_whose_hourly_peak_is_not_representable(flat):
    flat[:] = 0
    flat.iloc[0] = 1
    with pytest.raises(ProfileGenError, match=r"month 1.*finite hourly"):
        cs.set_monthly(flat, {1: 1e308}, kind="mean")


@pytest.mark.parametrize("target", [np.finfo(float).max, np.nextafter(0.0, 1.0)])
def test_representable_extreme_peak_and_energy_stay_finite(flat, target):
    flat[:] = 0
    flat.iloc[0] = 1
    shaped, report = cs.set_monthly(flat, {1: target}, kind="peak")
    assert shaped.iloc[0] == target
    assert report["months"][0]["reached"] == target
    assert report["months"][0]["factor"] == target
    assert np.isfinite(report["energy_change"])
    assert cs.monthly_values(shaped)[0]["energy"] == target


def test_unrepresentable_monthly_energy_and_subnormal_mean_are_refused(flat):
    flat.iloc[:744] = 1e308
    with pytest.raises(ProfileGenError, match=r"month 1.*energy"):
        cs.monthly_values(flat)
    flat[:] = 1
    flat.iloc[0] = 0
    with pytest.raises(ProfileGenError, match=r"month 1.*representable"):
        cs.set_monthly(flat, {1: np.nextafter(0.0, 1.0)}, kind="mean")


def test_hourly_values_can_fit_while_report_factor_does_not(flat):
    flat[:] = 0
    flat.iloc[0] = np.nextafter(0.0, 1.0)
    with pytest.raises(ProfileGenError, match=r"month 1.*factor"):
        cs.set_monthly(flat, {1: 1}, kind="peak")


def test_peak_target_that_overflows_monthly_energy_is_refused(flat):
    flat[:] = 0
    flat.iloc[:2] = 8e307
    assert cs.monthly_values(flat)[0]["energy"] == 1.6e308
    with pytest.raises(ProfileGenError, match=r"month 1.*energy"):
        cs.set_monthly(flat, {1: 1e308}, kind="peak")
