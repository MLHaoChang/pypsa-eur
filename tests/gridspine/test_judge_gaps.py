# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""A hole in a record is not a pass: only what a sample shows is judged."""

from types import SimpleNamespace

import numpy as np
import pytest

from gridspine.readback.judge import _gap_reason, judge
from tests.gridspine.test_judge import PROFILE, T, _frame, _lvrt_case, _rows

pytestmark = pytest.mark.filterwarnings("ignore")

STEP_CASE = {
    "id": "p_step",
    "kind": "setpoint_step",
    "t_event": 0.2,
    "target": 1.0,
    "connected_required": True,
    "channels": {"y": "Y", "connected": "CONN"},
}


def _keep(*windows):
    """Every sample of T, but none inside the open windows."""
    keep = np.ones_like(T, dtype=bool)
    for a, b in windows:
        keep &= ~((T > a + 1e-9) & (T < b - 1e-9))
    return T[keep]


def _ride(t):
    case = _lvrt_case(v1="V", connected="CONN")
    res = judge(_frame(t, V=np.ones_like(t), CONN=np.ones_like(t)), case, PROFILE)
    return _rows(res)


@pytest.mark.parametrize("windows", [[(0.4, 1.5)], [(0.5, 0.9)]])
def test_a_ride_through_record_with_a_hole_is_not_connected_throughout(windows):
    rows = _ride(_keep(*windows))
    for check in ("stays_connected", "voltage_within_curve"):
        assert rows[check]["status"] == "unknown", check
        assert "no sample" in rows[check]["detail"]
    assert _ride(T)["stays_connected"]["status"] == "pass"


def _step(t, y=None):
    y = np.where(T >= 0.25, 1.0, 0.0) if y is None else y
    at = np.searchsorted(T, t)
    return _rows(judge(_frame(t, Y=y[at], CONN=np.ones_like(t)), STEP_CASE, PROFILE))


def test_a_step_record_with_a_single_last_sample_shows_nothing_after_the_hole():
    rows = _step(_keep((0.4, 1.5)))
    assert rows["stays_connected"]["status"] == "unknown"
    assert all(r["status"] == "pass" for r in _step(T).values())


def test_a_time_first_seen_after_a_hole_is_neither_met_nor_missed():
    """Rise within the limit, first sample after the hole past it (and before)."""
    limit = PROFILE["setpoint_step_response"]["rise_time_s"]
    late = _step(_keep((0.21, 0.2 + limit + 0.01)))
    assert late["rise_time"]["status"] == "unknown"
    y = np.where(T >= 0.2 + 3 * limit, 1.0, 0.0)
    assert _step(T, y)["rise_time"]["status"] == "fail"


def test_a_mean_from_one_sample_is_not_judged():
    rows = _step(_keep((0.0, 0.19)))
    assert rows["rise_time"]["status"] == "unknown"


# --- one piece of the rule at a time ----------------------------------------------------------------------------

DENSE = np.round(np.arange(0.0, 2.0005, 0.001), 6)


def _why(
    check,
    hole=(),
    *,
    status="pass",
    measured=0.01,
    at_s=0.21,
    limit=None,
    kind="setpoint_step",
    target=1.0,
    t_clear=0.35,
):
    """The rule's reason for one row of a record with DENSE sampling but for ``hole``."""
    t = DENSE
    if hole:
        t = t[~((t > hole[0] + 1e-9) & (t < hole[1] - 1e-9))]
    case = SimpleNamespace(
        kind=kind,
        t_event=0.2,
        t_clear=t_clear,
        pre_window=0.1,
        end_window=0.1,
        target=target,
        frame=SimpleNamespace(time=t),
    )
    row = {
        "check": check,
        "status": status,
        "measured": measured,
        "at_s": at_s,
        "limit": limit,
        "detail": "",
    }
    return _gap_reason(case, PROFILE, row, [row])


@pytest.mark.parametrize(
    "check, hole, extra, mean",
    [
        ("rise_time", (1.9, 2.0), {"target": None}, "end-of-record mean"),
        ("droop", (0.1, 0.2), {"kind": "frequency_step"}, "pre-event mean"),
        ("droop", (1.9, 2.0), {"kind": "frequency_step"}, "end-of-record mean"),
        (
            "reactive_current_rise",
            (0.22, 0.34),
            {"kind": "lvrt"},
            "mean over the fault",
        ),
        ("active_power_recovery", (0.1, 0.2), {"kind": "lvrt"}, "pre-event mean"),
    ],
)
def test_each_mean_needs_its_samples(check, hole, extra, mean):
    assert _why(check, hole, status="fail", **extra).startswith(mean)


@pytest.mark.parametrize("hole", [(0.22, 0.26), (1.0, 1.5)])
def test_overshoot_is_not_read_past_a_hole(hole):
    assert "no sample" in _why("overshoot", hole)
    assert _why("overshoot") == ""


@pytest.mark.parametrize(
    "check, kind",
    [
        ("settling_time", "setpoint_step"),
        ("active_power_recovery", "lvrt"),
        ("voltage_within_curve", "lvrt"),
    ],
)
def test_a_hole_behind_the_limit_is_not_a_pass(check, kind):
    assert "no sample from 1.2 to 1.9 s" in _why(check, (1.2, 1.9), kind=kind, at_s=0.4)
    assert _why(check, kind=kind, at_s=0.4) == ""


def test_a_coarse_record_passes_at_the_limit_and_fails_only_past_the_spacing():
    """The first sample showing the state is the latest the time can be."""
    limit = PROFILE["setpoint_step_response"]["rise_time_s"]
    hole = (0.245, 0.255)
    assert _why("rise_time", hole, measured=0.055, at_s=0.255) == ""
    over = {"status": "fail", "at_s": 0.255}
    assert "known only to within the 0.01 s" in _why(
        "rise_time", hole, measured=limit + 0.005, **over
    )
    assert _why("rise_time", hole, measured=limit + 0.011, **over) == ""


@pytest.mark.parametrize(
    "status, measured, limit, open_",
    [
        ("pass", 10.0, 9.0, False),
        ("pass", 10.0, 7.0, False),
        ("fail", 8.0, 9.0, True),
        ("fail", 8.0, 12.0, False),
    ],
)
def test_a_ramp_read_off_a_time_carries_its_spacing(status, measured, limit, open_):
    why = _why(
        "active_power_ramp",
        (0.42, 0.45),
        kind="lvrt",
        status=status,
        measured=measured,
        at_s=0.45,
        limit=limit,
    )
    assert bool(why) is open_


def test_a_level_never_reached_is_open_only_for_a_hole_before_its_limit():
    never = {"status": "fail", "measured": None, "at_s": None}
    assert "no sample" in _why("rise_time", (0.21, 0.25), **never)
    assert _why("rise_time", (0.5, 0.9), **never) == ""
    # the reactive current is due by the clearing: a hole after it says nothing
    assert "no sample" in _why(
        "reactive_current_rise", (0.21, 0.228), kind="lvrt", **never
    )
    assert (
        _why(
            "reactive_current_rise", (0.212, 0.232), kind="lvrt", t_clear=0.21, **never
        )
        == ""
    )
