# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
Issue 50: the campus study checks that the site lasts the outage asked, by
hand. Critical load 10 MW, losses 0.2 MW, two gensets of 6 MW with one out:
4.2 MW are missing, 16.8 MWh over 4 h. A grid-forming battery of 5 MW and
25 MWh with a lowest level of 10 %, 20 MWh in it, discharge efficiency 0.95,
gives 16.625 MWh: the hour fails by 0.175 MWh.
"""

import math

import numpy as np
import pandas as pd
import pytest
from scipy.optimize import linprog

from gridspine.static import outage_check as oc

LACKS = 10.0 + 0.2 - 6.0  # 4.2 MW
GIVES = (20.0 - 0.1 * 25.0) * 0.95  # 16.625 MWh
HOURS = 8


def tables(
    *,
    lacks=LACKS,
    energy=GIVES,
    power=5.0,
    bridge=0.0,
    share=1.0,
    wraps=1.0,
    step=1.0,
    scenarios=("planned",),
    batteries=None,
    hours=HOURS,
):
    """
    The two I3a tables of one period, every hour alike. ``batteries``:
    ``[(id, MWh, MW, share)]``.
    """
    batteries = batteries or [("bess", energy, power, share)]
    full = lambda v: np.broadcast_to(v, hours).astype(float)  # noqa: E731
    ih = pd.concat(
        [
            pd.DataFrame(
                {
                    "period": 2030,
                    "hour": range(hours),
                    "scenario": s,
                    "outage_lacks_mw": full(lacks),
                    "outage_bridge_mwh": full(bridge if s == "seamless" else 0.0),
                    "outage_step_h": step,
                    "outage_wraps": wraps,
                }
            )
            for s in scenarios
        ],
        ignore_index=True,
    )
    iu = pd.concat(
        [
            pd.DataFrame(
                {
                    "period": 2030,
                    "hour": range(hours),
                    "unit_id": uid,
                    "outage_mwh": full(e),
                    "outage_mw": full(p),
                    "outage_bridge_share": float(sh),
                }
            )
            for uid, e, p, sh in batteries
        ],
        ignore_index=True,
    )
    return ih, iu


def check(sustained_h=4.0, tie_open=frozenset(), **kw):
    ih, iu = tables(**kw)
    return oc.outage_check(ih, iu, sustained_h=sustained_h, tie_open=tie_open)


def first(**kw):
    return check(**kw).iloc[0]


def test_the_hour_fails_by_hand():
    r = first()
    assert r["verdict"] == "fail"
    assert r["mwh_short"] == pytest.approx(0.175)
    assert r["mw_short"] == 0.0
    assert r["window_h"] == 4.0


@pytest.mark.parametrize(
    "kw",
    [
        {"lacks": 10.0 - 6.0},  # losses left out: 16.0 MWh
        {"energy": 20.0 * 0.95},  # lowest level ignored: 19 MWh
        {"lacks": 0.0},  # no genset out: nothing is missing
    ],
)
def test_the_mutants_of_the_hand_case_would_pass(kw):
    assert first(**kw)["verdict"] == "pass"


def test_the_power_limit():
    r = first(energy=100.0, power=4.0)
    assert r["verdict"] == "fail" and r["mw_short"] == pytest.approx(0.2)


def test_three_hours_pass():
    assert first(sustained_h=3.0)["verdict"] == "pass"


def test_an_open_hour_does_not_apply():
    out = check(tie_open={(2030, 0)})
    assert out.iloc[0]["verdict"] == "does not apply"
    assert out.iloc[1]["verdict"] == "fail"


def test_stored_energy_not_known_is_not_judged():
    r = first(energy=math.nan)
    assert r["verdict"] == "not judged" and "stored energy" in r["why"]


def test_unknown_energy_where_nothing_is_needed_passes():
    assert first(energy=math.nan, lacks=0.0)["verdict"] == "pass"


def test_a_known_failure_stays_one_beside_an_unknown_hour():
    r = first(lacks=[LACKS, math.nan, 9.0, LACKS, 0, 0, 0, 0], power=10.0)
    assert r["verdict"] == "fail" and r["mwh_short"] == pytest.approx(
        LACKS * 2 + 9.0 - GIVES
    )


def test_a_known_power_shortage_stands_with_unknown_energy():
    r = first(energy=math.nan, power=4.0)
    assert r["verdict"] == "fail" and r["mw_short"] == pytest.approx(0.2)


def test_no_battery_at_all():
    ih, iu = tables()
    r = oc.outage_check(ih, iu.iloc[0:0], sustained_h=4.0).iloc[0]
    assert (
        r["verdict"] == "fail"
        and r["mwh_short"] == pytest.approx(16.8)
        and r["mw_short"] == pytest.approx(4.2)
    )


def test_the_window_stops_at_the_period_end_where_the_stores_do():
    out = check(wraps=0.0).set_index("hour")
    assert out.loc[7, "window_h"] == 1.0 and out.loc[7, "verdict"] == "pass"
    assert out.loc[4, "window_h"] == 4.0 and out.loc[4, "verdict"] == "fail"
    assert check().set_index("hour").loc[7, "verdict"] == "fail"  # wraps


@pytest.mark.parametrize(
    "kw", [{"sustained_h": 4.5}, {"sustained_h": 9.0}, {"wraps": math.nan}]
)
def test_a_window_the_plan_cannot_state_is_not_judged(kw):
    assert first(**kw)["verdict"] == "not judged"


def test_the_start_comes_off_the_battery_first():
    r = first(scenarios=("seamless",), energy=17.0, bridge=0.5)
    assert r["verdict"] == "fail"
    assert r["mwh_short"] == pytest.approx(16.8 + 0.5 - 17.0) and r["start_mwh"] == 0.5
    assert first(scenarios=("planned",), energy=17.0, bridge=0.5)["verdict"] == "pass"


def test_only_seamless_and_planned_are_judged():
    assert check(scenarios=("ups_bridged",)).empty
    out = check(
        scenarios=("seamless", "planned", "ups_bridged"), bridge=0.5, energy=17.0
    )
    assert set(out["scenario"]) == {"seamless", "planned"}
    assert oc.by_hour(out)[(2030, 0)]["scenario"] == "seamless"  # the stricter, by name


def test_two_batteries_counted_together_would_pass():
    """
    10 MW / 1 MWh beside 1 MW / 100 MWh, 5 MW for 4 h: together 11 MW and
    101 MWh, yet the second gives no more than 1 MW.
    """
    r = first(lacks=5.0, batteries=[("a", 1.0, 10.0, 0.5), ("b", 100.0, 1.0, 0.5)])
    assert r["verdict"] == "fail"
    assert r["mwh_short"] == pytest.approx(20.0 - 1.0 - 4.0)
    assert r["cause"] == oc.ONE_BATTERY


def test_a_split_battery_answers_as_the_whole_one():
    whole = first()
    split = first(
        batteries=[("a", GIVES * 0.3, 1.5, 0.3), ("b", GIVES * 0.7, 3.5, 0.7)]
    )
    assert split["verdict"] == whole["verdict"]
    assert (
        split["mwh_short"] == pytest.approx(whole["mwh_short"])
        and split["mw_short"] == whole["mw_short"]
    )


def _lp_served(energy, power, need, dt):
    n, t = len(energy), len(need)
    a, b = [], []
    for i in range(n):
        a.append([1.0 if k // t == i else 0.0 for k in range(n * t)])
        b.append(energy[i])
    for j in range(t):
        a.append([1.0 if k % t == j else 0.0 for k in range(n * t)])
        b.append(need[j] * dt)
    bounds = [(0.0, power[i] * dt) for i in range(n) for _ in range(t)]
    res = linprog(-np.ones(n * t), A_ub=a, b_ub=b, bounds=bounds, method="highs")
    assert res.status == 0
    return -res.fun


def test_the_level_rule_serves_what_an_lp_serves():
    rng = np.random.default_rng(50)
    for _ in range(600):
        n, t = int(rng.integers(2, 5)), int(rng.integers(1, 9))
        dt = float(rng.choice([0.25, 1.0]))
        energy, power = rng.uniform(0, 20, n), rng.uniform(0, 6, n)
        need = rng.uniform(0, 12, t)
        left, served = energy.copy(), 0.0
        for d in need:
            out = oc.give(left, power, d * dt, dt)
            assert (
                out <= np.minimum(power * dt, left) + 1e-9
            ).all() and out.sum() <= d * dt + 1e-9
            left, served = left - out, served + out.sum()
        assert served == pytest.approx(_lp_served(energy, power, need, dt), abs=1e-6)
