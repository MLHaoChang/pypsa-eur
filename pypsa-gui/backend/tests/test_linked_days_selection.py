"""
DC study chain issue 10 (owner decision DC-CHAIN-D5): the day selection of the `monthly_linked`
time base (`time_aggregation_service._monthly_linked`): one whole day per month in calendar order,
weighted by its month; the medoid and peak-load picks; refusals; the cache key.
"""

from __future__ import annotations

from types import SimpleNamespace as NS

import pandas as pd
import pytest

from services import time_aggregation_service as tas
from services.adequacy.sizing_loop_runner import _PeriodView
from tests.test_linked_periods import DAYS_IN_MONTH, YEAR, _cfg, _seasonal


def test_one_day_per_month_in_calendar_order_weighted_by_its_days():
    r = tas.aggregate_period_snapshots(_PeriodView(_seasonal()), 0, _cfg())
    tas.clear_cache()
    ts = pd.DatetimeIndex(r.snapshots.get_level_values(1))
    assert (
        len(r.snapshots) == 288
        and r.typical_periods == 12
        and r.mode == "monthly_linked"
    )
    assert r.day_starts == tuple(range(0, 288, 24))
    assert [ts[s].month for s in r.day_starts] == list(range(1, 13))
    for s in r.day_starts:  # each block is one whole calendar day
        assert (ts[s : s + 24].normalize() == ts[s].normalize()).all() and ts[
            s
        ].hour == 0
    assert r.day_weights == pytest.approx(DAYS_IN_MONTH)
    assert r.weights.sum() == pytest.approx(8760.0)
    assert r.linkage is True


def test_medoid_is_the_day_closest_to_its_month_and_peak_load_the_highest():
    n = _seasonal()
    load = pd.Series(10.0, index=YEAR)
    # January: every day flat at 10 except day 5 at 12 and day 20 at 30; the medoid is a flat day,
    # and the first flat day breaks the tie. Day 20 has the peak.
    load[YEAR.day == 5] += 2.0
    load[(YEAR.month == 1) & (YEAR.day == 20)] += 20.0
    n.loads_t.p_set["l"] = load.to_numpy()
    n.generators_t.p_max_pu["pv"] = 0.5
    r = tas.aggregate_period_snapshots(_PeriodView(n), 0, _cfg())
    jan = pd.DatetimeIndex(r.snapshots.get_level_values(1))[0]
    tas.clear_cache()
    r = tas.aggregate_period_snapshots(
        _PeriodView(n), 0, _cfg(lf_day_selection="peak_load")
    )
    peak = pd.DatetimeIndex(r.snapshots.get_level_values(1))[0]
    tas.clear_cache()
    assert jan.day == 1
    assert peak.day == 20


def test_medoid_is_the_central_day_of_a_month():
    n = _seasonal()
    load = pd.Series(
        10.0 + YEAR.day.to_numpy(), index=YEAR
    )  # day d sits at 10 + d: the middle day is the medoid
    n.loads_t.p_set["l"] = load.to_numpy()
    n.generators_t.p_max_pu["pv"] = 0.5
    r = tas.aggregate_period_snapshots(_PeriodView(n), 0, _cfg())
    tas.clear_cache()
    days = [
        pd.DatetimeIndex(r.snapshots.get_level_values(1))[s].day for s in r.day_starts
    ]
    assert days[:2] == [
        16,
        14,
    ]  # 31 days: the 16th; 28 days: the 14th and 15th tie, the first wins


def test_partial_month_weights_the_hours_it_has():
    n = _seasonal()
    n.set_snapshots(YEAR[24 * 10 : 24 * 45])  # 11 Jan .. 14 Feb
    r = tas.aggregate_period_snapshots(_PeriodView(n), 0, _cfg())
    tas.clear_cache()
    assert r.typical_periods == 2
    assert r.day_weights == pytest.approx((21.0, 14.0))
    assert r.weights.sum() == pytest.approx(35 * 24)


@pytest.mark.parametrize(
    "bad, match",
    [
        (dict(lf_day_selection="mean"), "lf_day_selection"),
    ],
)
def test_bad_selection_is_refused(bad, match):
    with pytest.raises(ValueError, match=match):
        tas.aggregate_period_snapshots(_PeriodView(_seasonal()), 0, _cfg(**bad))
    tas.clear_cache()


def test_no_whole_day_is_refused():
    n = _seasonal()
    n.set_snapshots(YEAR[3:20])
    with pytest.raises(ValueError, match="no whole day"):
        tas.aggregate_period_snapshots(_PeriodView(n), 0, _cfg())
    tas.clear_cache()


def test_a_month_without_a_whole_day_is_refused_not_dropped():
    n = _seasonal()
    n.set_snapshots(
        YEAR[24 * 31 - 5 : 24 * 31 + 24 * 28]
    )  # five hours of January, then all of February
    with pytest.raises(ValueError, match="2030-01 has no whole day"):
        tas.aggregate_period_snapshots(_PeriodView(n), 0, _cfg())
    tas.clear_cache()


def test_the_cache_tells_the_time_bases_apart():
    a = tas._cfg_fingerprint(_cfg())
    assert a != tas._cfg_fingerprint(_cfg(lf_linkage=False))
    assert a != tas._cfg_fingerprint(_cfg(lf_day_selection="peak_load"))
    assert a != tas._cfg_fingerprint(NS())


def _select(n, **cfg):
    r = tas.aggregate_period_snapshots(_PeriodView(n), 0, _cfg(**cfg))
    tas.clear_cache()
    return r


def _jan_day(r) -> int:
    return pd.DatetimeIndex(r.snapshots.get_level_values(1))[0].day


def test_the_medoid_follows_renewables_when_the_load_is_flat():
    n = _seasonal()
    n.loads_t.p_set["l"] = 10.0
    pv = pd.Series(0.5, index=YEAR)
    pv[(YEAR.month == 1) & (YEAR.day < 20)] = (
        0.9  # most January days are sunny: the medoid is a sunny one
    )
    pv[(YEAR.month == 1) & (YEAR.day == 1)] = 0.1
    n.generators_t.p_max_pu["pv"] = pv.to_numpy()
    assert _jan_day(_select(n)) == 2


def test_without_load_the_medoid_runs_on_renewables_and_peak_load_falls_back_to_it():
    n = _seasonal()
    n.remove("Load", "l")
    pv = pd.Series(
        0.5 + 0.01 * YEAR.day.to_numpy(), index=YEAR
    )  # day d at 0.5 + d/100: the 16th is central
    n.generators_t.p_max_pu["pv"] = pv.to_numpy()
    assert _jan_day(_select(n)) == 16
    assert _jan_day(_select(n, lf_day_selection="peak_load")) == 16


def test_without_any_feature_the_first_whole_day_is_taken():
    n = _seasonal()
    n.remove("Load", "l")
    n.remove("Generator", "pv")
    assert _jan_day(_select(n)) == 1


def test_weights_carry_each_steps_own_weight():
    n = _seasonal()
    n.snapshot_weightings.loc[:, :] = 0.5  # every step half an hour of the year
    r = _select(n)
    assert r.weights.iloc[:24].tolist() == pytest.approx([0.5 * 31] * 24)
    assert r.weights.sum() == pytest.approx(4380.0)


def test_a_step_that_does_not_divide_a_day_is_refused():
    n = _seasonal()
    n.set_snapshots(pd.date_range("2030-01-01", periods=200, freq="5h"))
    with pytest.raises(ValueError, match="divides a day, got 5.0 h"):
        _select(n)


def test_a_day_with_a_broken_run_of_steps_is_no_candidate():
    n = _seasonal()
    hours = list(pd.date_range("2030-01-01", periods=23, freq="h")) + [
        pd.Timestamp("2030-01-01 23:30")
    ]
    n.set_snapshots(
        pd.DatetimeIndex(hours)
    )  # 24 steps on 1 Jan, but not one unbroken hourly run
    with pytest.raises(ValueError, match="2030-01 has no whole day"):
        _select(n)


def test_untimed_snapshots_are_refused():
    class View:
        snapshots = pd.MultiIndex.from_product([[0], ["a", "b", "c"]])
        snapshot_weightings = pd.DataFrame(
            1.0, index=snapshots, columns=["objective", "stores", "generators"]
        )
        loads_t = NS(p_set=pd.DataFrame())
        generators_t = NS(p_max_pu=pd.DataFrame())

    with pytest.raises(ValueError, match="timestamped snapshots"):
        tas.aggregate_period_snapshots(View(), 0, _cfg())
    tas.clear_cache()
