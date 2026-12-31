# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""A hole in a record is not a pass: only what a sample shows is judged."""

import numpy as np
import pytest

from gridspine.readback.judge import judge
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
