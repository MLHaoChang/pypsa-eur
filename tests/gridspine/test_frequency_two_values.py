"""
A frequency requirement with two values, one in the project's island settings and one in the campus file
(microgrid walkthrough, issue 05): the checks held to it are not judged, and say so.
"""

import json

import pandas as pd
import pytest

from gridspine.drivers import campus_study as D
from gridspine.schema.contracts import ContractError
from gridspine.static import frequency as F
from tests.gridspine.test_campus_island_frequency_driver import campus_spec, write_run

ROCOF = "frequency_limits.transition.rocof_hz_per_s"
ROCOF_TEXT = (
    "not judged: two values for the transition RoCoF limit, 2 Hz/s in the island settings "
    "and 1 Hz/s in the campus file"
)


def limits(unclear=None, **transition):
    tr = {
        "rocof_hz_per_s": 1.0,
        "f_min_hz": 47.0,
        "f_max_hz": 52.0,
        "qss_band_hz": 1.0,
        **transition,
    }
    st = {"rocof_hz_per_s": 1.0, "f_min_hz": 49.0, "f_max_hz": 51.0, "qss_band_hz": 0.5}
    out = {"transition": tr, "steady_island": st}
    return {**out, F.TWO_VALUES: unclear} if unclear else out


def marked(path, settings, campus):
    return {tuple(path.split(".")[1:]): F.two_values({path: (settings, campus)})[path]}


def metrics(rocof=-0.5, nadir=-0.2, qss=-0.1):
    return F.Metrics(
        rocof, rocof, 500.0, nadir, 0.5, qss, 2.0, {}, None, None, nadir, 0.0
    )


@pytest.mark.parametrize("rocof", [-0.5, -1.5])  # inside both values, and between them
def test_an_event_held_to_a_limit_with_two_values_is_not_judged(rocof):
    v = F.judge(metrics(rocof), limits(marked(ROCOF, 2.0, 1.0)))
    assert v.ok is None and v.binding == ROCOF_TEXT and v.failures == []
    assert not F.failed(v.ok) and not F.passed(v.ok)


def test_it_still_fails_on_another_limit():
    v = F.judge(metrics(-1.5, nadir=-3.5), limits(marked(ROCOF, 2.0, 1.0)))
    assert v.ok is False and v.binding.startswith(
        "transition nadir 46.50 Hz against 47 Hz"
    )
    assert len(v.failures) == 1


@pytest.mark.parametrize(
    "path, broken",
    [
        ("frequency_limits.transition.f_min_hz", dict(nadir=-3.5)),
        ("frequency_limits.steady_island.f_min_hz", dict(nadir=-1.2, qss=-1.1)),
        ("frequency_limits.steady_island.qss_band_hz", dict(nadir=-0.8, qss=-0.7)),
    ],
)
def test_each_limit_can_have_two_values(path, broken):
    m = metrics(**broken)
    assert F.judge(m, limits()).ok is False
    v = F.judge(m, limits(marked(path, 45.0, 47.0)))
    left = (
        [x for x in v.failures if "deviation" in x]
        if "f_min" in path and "steady" in path
        else []
    )
    assert v.ok is (False if left else None) and v.failures == left


def test_a_limit_nothing_is_held_to_marks_nothing():
    assert (
        F.two_values(
            {
                "frequency_limits.steady_island.rocof_hz_per_s": (1, 2),
                "gfm_margin": (0.1, 0.2),
            }
        )
        == {}
    )


def test_a_trip_lies_beyond_both_values():
    path = "frequency_limits.transition.f_min_hz"
    assert F.trip_floor(limits()).lo_hz == 47.0
    assert F.trip_floor(limits(marked(path, 45.0, 47.0))).lo_hz == 45.0
    assert F.trip_floor(limits(marked(path, 48.0, 47.0))).lo_hz == 47.0


def test_the_run_names_the_limit_in_its_rows_and_its_summary(tmp_path):
    run = write_run(tmp_path / "run", campus_spec(), dp_up=(2.0, 2.0, 2.0))
    plain = D.island_frequency_campus(run)
    assert "not_judged" not in plain
    before = pd.read_csv(run / D.FREQ_EVENTS_CSV)
    out = D.island_frequency_campus(run, differences={ROCOF: (2.0, 1.0)})
    events = pd.read_csv(run / D.FREQ_EVENTS_CSV)
    assert out["not_judged"] == [ROCOF_TEXT] and out == json.loads(
        (run / D.FREQ_SUMMARY_JSON).read_text()
    )
    was_ok, now = before["ok"].map(F.passed), events["ok"]
    assert was_ok.any() and not now.map(F.passed).any()
    assert (events["binding"][was_ok] == ROCOF_TEXT).all()
    assert (now.map(F.failed) == ~was_ok).all()  # what broke another limit still fails
    hours = {
        (int(p), int(h)) for p, h in events.loc[was_ok, ["period", "hour"]].to_numpy()
    }
    assert hours <= {tuple(h) for h in out["not_judged_hours"]}
    with pytest.raises(ContractError, match="while a limit has two values"):
        D.gfm_settings_campus(run)


def test_two_values_of_the_pickup_leave_the_pickup_and_its_bridge_unjudged(tmp_path):
    run = write_run(tmp_path / "run", campus_spec(("ups_bridged",)), genset_online=0.0)
    D.island_frequency_campus(run, differences={"pickup_blocks": ([4.0], [2.0, 2.0])})
    events, bridge = (
        pd.read_csv(run / D.FREQ_EVENTS_CSV),
        pd.read_csv(run / D.FREQ_BRIDGE_CSV),
    )
    assert (
        len(events)
        and events["ok"].isna().all()
        and len(bridge)
        and bridge["ok"].isna().all()
    )
    assert set(events["binding"]) == {
        "not judged: two values for the load pickup blocks, 4 MW in the island settings and 2 / 2 MW in the campus file"
    }


def test_a_rocof_window_with_two_values_leaves_the_rocof_unjudged(tmp_path):
    run = write_run(tmp_path / "run", campus_spec(), dp_up=(2.0, 2.0, 2.0))
    out = D.island_frequency_campus(run, differences={"rocof_window_ms": (250, 500)})
    assert out["not_judged"] == [
        "not judged: two values for the RoCoF window, 250 ms in the island settings and 500 ms in the campus file"
    ]
    assert not pd.read_csv(run / D.FREQ_E1_HOURLY_CSV)["ok"].map(F.passed).any()
