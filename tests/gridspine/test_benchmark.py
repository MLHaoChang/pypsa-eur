"""GC-07 part 4: windowed errors between two channel frames (RMS vs EMT, model vs field)."""

import numpy as np
import pytest

from gridspine.readback.benchmark import (
    ASSUMED_PREFILTER_HZ,
    ASSUMED_TRANSIENT_S,
    METHOD,
    benchmark,
    common_grid,
    critically_damped_lowpass,
    window_names,
)
from gridspine.readback.channels import ChannelFrame
from gridspine.schema.contracts import ContractError

T = np.round(np.arange(0, 1.0001, 0.001), 6)  # 1 kHz, 0..1 s
V = np.where((T >= 0.2) & (T < 0.35), 0.3, 1.0) + 0.01 * np.sin(40 * T)
EVENTS = (0.2, 0.35)


def _frame(values, name="V", unit="pu", time=T, source="ref"):
    return ChannelFrame(time, {name: values}, {name: unit}, source)


def _rows(rows, metric):
    return {r["window"]: r for r in rows if r["metric"] == metric}


def test_frame_against_itself_gives_zero_errors():
    rows = benchmark(_frame(V), _frame(V, source="test"), ["V"], EVENTS)
    assert len(rows) == 9
    assert all(r["value"] == 0.0 for r in rows)
    assert {r["window"] for r in rows} == {"pre_fault", "fault", "post_fault"}


def test_constant_offset_gives_mean_error_in_every_window():
    rows = benchmark(_frame(V), _frame(V + 0.02, source="test"), ["V"], EVENTS)
    for metric in ("me", "mae", "mxe"):
        for r in _rows(rows, metric).values():
            assert r["value"] == pytest.approx(0.02, abs=1e-12)
    # the sign is test minus reference
    rows = benchmark(_frame(V), _frame(V - 0.02, source="test"), ["V"], EVENTS)
    assert all(
        r["value"] == pytest.approx(-0.02, abs=1e-12)
        for r in _rows(rows, "me").values()
    )
    assert all(
        r["value"] == pytest.approx(0.02, abs=1e-12)
        for r in _rows(rows, "mae").values()
    )


def test_windows_split_at_the_event_times():
    rows = _rows(benchmark(_frame(V), _frame(V, source="test"), ["V"], EVENTS), "me")
    assert [(r["t_start"], r["t_end"], r["samples"]) for r in rows.values()] == [
        (0.0, 0.2, 200),
        (0.2, 0.35, 150),
        (0.35, 1.0, 651),
    ]
    # an error only inside the fault window shows only there
    bump = V + np.where((T >= 0.2) & (T < 0.35), 0.1, 0.0)
    rows = _rows(benchmark(_frame(V), _frame(bump, source="test"), ["V"], EVENTS), "me")
    assert rows["pre_fault"]["value"] == pytest.approx(0.0, abs=1e-12)
    assert rows["fault"]["value"] == pytest.approx(0.1)
    assert rows["post_fault"]["value"] == pytest.approx(0.0, abs=1e-12)
    # an error on the sample at the event time belongs to the window that starts there
    spike = V.copy()
    spike[T == 0.35] += 0.5
    rows = _rows(
        benchmark(_frame(V), _frame(spike, source="test"), ["V"], EVENTS), "mxe"
    )
    assert rows["fault"]["value"] == pytest.approx(0.0, abs=1e-12)
    assert rows["post_fault"]["value"] == pytest.approx(0.5) and rows["post_fault"][
        "at_s"
    ] == pytest.approx(0.35)


def test_window_names():
    assert window_names(2) == ("pre_fault", "fault", "post_fault")
    assert window_names(1) == ("w0", "w1")
    assert window_names(3) == ("w0", "w1", "w2", "w3")
    rows = benchmark(_frame(V), _frame(V, source="test"), ["V"], [0.5])
    assert [r["window"] for r in rows if r["metric"] == "me"] == ["w0", "w1"]


def test_max_error_is_signed_with_its_time():
    dip = V.copy()
    dip[T == 0.5] -= 0.3
    dip[T == 0.6] += 0.2
    r = _rows(benchmark(_frame(V), _frame(dip, source="test"), ["V"], EVENTS), "mxe")[
        "post_fault"
    ]
    assert r["value"] == pytest.approx(-0.3) and r["at_s"] == pytest.approx(0.5)


def test_resampling_onto_the_coarser_grid_and_shared_span():
    coarse_t = np.round(np.arange(0.1, 0.9001, 0.004), 6)
    coarse = _frame(np.interp(coarse_t, T, V) + 0.02, time=coarse_t, source="emt")
    grid = common_grid(_frame(V), coarse)
    assert grid[0] == pytest.approx(0.1) and grid[-1] == pytest.approx(0.9)
    assert np.diff(grid) == pytest.approx(0.004)
    rows = _rows(benchmark(_frame(V), coarse, ["V"], EVENTS), "me")
    assert rows["pre_fault"]["t_start"] == pytest.approx(0.1)
    assert rows["post_fault"]["t_end"] == pytest.approx(0.9)
    assert rows["pre_fault"]["samples"] == 25
    assert len(common_grid(_frame(V), _frame(V), dt=0.25)) == 5


def test_tolerances_pass_fail_and_margin():
    rows = benchmark(
        _frame(V),
        _frame(V + 0.02, source="test"),
        ["V"],
        EVENTS,
        tolerances={"V": {"me": 0.021, "mae": 0.05, "fault.mae": 0.01}},
    )
    me, mae, mxe = (_rows(rows, m) for m in ("me", "mae", "mxe"))
    assert all(
        r["status"] == "pass" and r["margin"] == pytest.approx(0.001)
        for r in me.values()
    )
    assert mae["pre_fault"]["status"] == "pass" and mae["pre_fault"][
        "margin"
    ] == pytest.approx(0.03)
    assert mae["fault"]["status"] == "fail" and mae["fault"]["margin"] == pytest.approx(
        -0.01
    )
    assert all(r["status"] == "unknown" and r["margin"] is None for r in mxe.values())
    assert mxe["fault"]["detail"] == "no tolerance given"
    rows = benchmark(
        _frame(V),
        _frame(V - 0.03, source="test"),
        ["V"],
        EVENTS,
        tolerances={"V": {"me": 0.02}},
    )
    assert all(r["status"] == "fail" for r in _rows(rows, "me").values())


def test_one_ulp_above_the_tolerance_fails():
    ones = np.ones_like(T)
    above = float(np.nextafter(0.5, 0.0))
    rows = benchmark(
        _frame(ones),
        _frame(ones * 1.5, source="test"),
        ["V"],
        EVENTS,
        tolerances={"V": {"me": above}},
    )
    assert all(r["status"] == "fail" for r in _rows(rows, "me").values())


def test_max_error_keeps_its_sign_and_first_time_on_ties():
    low = V.copy()
    low[(T > 0.4)] -= 0.01
    low[T == 0.5] -= 0.3
    low[T == 0.7] -= 0.3
    r = _rows(benchmark(_frame(V), _frame(low, source="test"), ["V"], EVENTS), "mxe")[
        "post_fault"
    ]
    assert r["value"] == pytest.approx(-0.31) and r["at_s"] == pytest.approx(0.5)


def test_error_exactly_at_the_tolerance_passes():
    ones = np.ones_like(T)
    rows = benchmark(
        _frame(ones),
        _frame(ones * 1.5, source="test"),
        ["V"],
        EVENTS,
        tolerances={"V": {"me": 0.5, "mxe": 0.4999}},
    )
    assert all(
        r["status"] == "pass" and r["margin"] == 0.0 for r in _rows(rows, "me").values()
    )
    assert all(r["status"] == "fail" for r in _rows(rows, "mxe").values())


def test_missing_channel_is_unknown_never_pass():
    rows = benchmark(
        _frame(V),
        _frame(V, name="U", source="test"),
        {"V": "V_emt"},
        EVENTS,
        tolerances={"V": {"me": 1.0, "mae": 1.0, "mxe": 1.0}},
    )
    assert len(rows) == 9
    assert all(r["status"] == "unknown" and r["value"] is None for r in rows)
    assert "test (test) has no channel 'V_emt'" in rows[0]["detail"]


def test_channel_mapping_and_units():
    ref = _frame(V, name="V_rms")
    test = ChannelFrame(T, {"V_emt": V + 0.01}, {"V_emt": "pu"}, "emt")
    rows = benchmark(ref, test, {"V_rms": "V_emt"}, EVENTS)
    assert (
        rows[0]["channel"] == "V_rms"
        and rows[0]["test_channel"] == "V_emt"
        and rows[0]["unit"] == "pu"
    )
    with pytest.raises(ContractError, match="in 'pu' but 'V' in 'kV'"):
        benchmark(_frame(V), _frame(V, unit="kV"), ["V"], EVENTS)
    # the same voltage in kV and in V: equal physically, refused rather than compared as numbers
    with pytest.raises(ContractError, match="in 'kV' but 'V' in 'V'"):
        benchmark(
            _frame(V * 132, unit="kV"), _frame(V * 132e3, unit="V"), ["V"], EVENTS
        )


def test_every_row_states_its_method():
    rows = benchmark(_frame(V), _frame(V, source="test"), ["V"], EVENTS)
    assert {r["method"] for r in rows} == {
        "whole-window metrics; no IEC pre-filter or sub-window split"
    }


@pytest.mark.parametrize(
    "kwargs,match",
    [
        ({"events": (0.2, 1.0)}, "not inside the shared span"),
        ({"events": (0.0, 0.3)}, "not inside the shared span"),
        ({"events": (0.35, 0.2)}, "strictly increasing"),
        ({"events": (0.2, 0.2)}, "strictly increasing"),
        ({"events": (0.2005, 0.2008)}, "window 'fault' .* holds no sample"),
        ({"dt": 0}, "dt must be a number above zero"),
        ({"dt": True}, "dt must be a number above zero"),
        ({"dt": 2.0}, "fewer than two samples"),
        ({"channels": []}, "at least one channel"),
        ({"channels": [1]}, "must be text"),
        ({"tolerances": {"W": {"me": 1}}}, "not a benchmarked channel"),
        ({"tolerances": {"V": {"rmse": 1}}}, "has 'rmse'"),
        ({"tolerances": {"V": {"me": -1}}}, "number from 0"),
        ({"tolerances": {"V": {"me": True}}}, "number from 0"),
        ({"tolerances": {"V": {"me": float("nan")}}}, "number from 0"),
        ({"tolerances": {"V": {"me": float("inf")}}}, "number from 0"),
        ({"events": (0.0, 0.5)}, "not inside the shared span"),
        ({"events": (0.5, 1.0)}, "not inside the shared span"),
        ({"events": (0.5, float("nan"))}, "not inside the shared span"),
        ({"tolerances": {"V": 0.1}}, "must be a mapping"),
        ({"tolerances": [0.1]}, "tolerances must be a mapping"),
    ],
)
def test_refusals(kwargs, match):
    args = {"channels": ["V"], "events": EVENTS, **kwargs}
    with pytest.raises(ContractError, match=match):
        benchmark(_frame(V), _frame(V, source="test"), **args)


def test_no_shared_span_refused():
    later = _frame(V, time=T + 2.0, source="late")
    with pytest.raises(ContractError, match="share no time span"):
        benchmark(_frame(V), later, ["V"], EVENTS)


# --- one targeted test per guard (GK A2 B8) ---------------------------------------------------------------------


@pytest.mark.parametrize("dt", [float("nan"), float("inf"), -0.1, "0.1"])
def test_dt_refusals(dt):
    with pytest.raises(ContractError, match="dt must be a number above zero"):
        common_grid(_frame(V), _frame(V), dt=dt)


def test_two_sample_grid_and_touching_spans():
    assert len(common_grid(_frame(V), _frame(V), dt=1.0)) == 2
    touching = _frame(V, time=T + 1.0, source="late")
    with pytest.raises(ContractError, match="share no time span"):
        common_grid(_frame(V), touching)


@pytest.mark.parametrize("channels", [{"V": 5}, {5: "V"}])
def test_channel_names_must_be_text(channels):
    with pytest.raises(ContractError, match="must be text"):
        benchmark(_frame(V), _frame(V, source="test"), channels, EVENTS)


def test_missing_reference_channel_is_unknown():
    rows = benchmark(_frame(V, name="U"), _frame(V, source="test"), ["V"], EVENTS)
    assert all(r["status"] == "unknown" for r in rows)
    assert "ref (reference) has no channel 'V'" in rows[0]["detail"]
    assert rows[0]["unit"] == "pu"


@pytest.mark.parametrize("lim", ["0.1", None])
def test_tolerance_must_be_a_number(lim):
    with pytest.raises(ContractError, match="number from 0"):
        benchmark(
            _frame(V),
            _frame(V, source="test"),
            ["V"],
            EVENTS,
            tolerances={"V": {"me": lim}},
        )


def test_zero_tolerance_is_allowed():
    rows = benchmark(
        _frame(V), _frame(V, source="test"), ["V"], EVENTS, tolerances={"V": {"me": 0}}
    )
    assert all(r["status"] == "pass" for r in _rows(rows, "me").values())


def test_events_as_a_numpy_array():
    rows = benchmark(_frame(V), _frame(V, source="test"), ["V"], np.array([1]) * 0.5)
    assert [r["window"] for r in rows if r["metric"] == "me"] == ["w0", "w1"]


# --- GC-11: pre-filter and transient / quasi-steady sub-windows -------------

T10 = np.round(np.arange(0, 1.0001, 0.1), 6)
STEP10 = np.where((T10 >= 0.3) & (T10 < 0.6), 0.5, 1.0)

# Today's output for a small case, pinned whole (GK A G1): with neither option
# the rows carry no ``subwindow`` key and the old METHOD and bounds.
G1_ROWS = [
    {
        "channel": "V",
        "test_channel": "V",
        "window": "pre_fault",
        "t_start": 0.0,
        "t_end": 0.3,
        "samples": 4,
        "metric": "me",
        "value": 0.015000000000000013,
        "at_s": None,
        "unit": "pu",
        "limit": None,
        "margin": None,
        "status": "unknown",
        "method": "whole-window metrics; no IEC pre-filter or sub-window split",
        "detail": "no tolerance given",
    },
    {
        "channel": "V",
        "test_channel": "V",
        "window": "pre_fault",
        "t_start": 0.0,
        "t_end": 0.3,
        "samples": 4,
        "metric": "mae",
        "value": 0.015000000000000013,
        "at_s": None,
        "unit": "pu",
        "limit": 0.05,
        "margin": 0.03499999999999999,
        "status": "pass",
        "method": "whole-window metrics; no IEC pre-filter or sub-window split",
        "detail": "",
    },
    {
        "channel": "V",
        "test_channel": "V",
        "window": "pre_fault",
        "t_start": 0.0,
        "t_end": 0.3,
        "samples": 4,
        "metric": "mxe",
        "value": 0.030000000000000027,
        "at_s": 0.29999999999999993,
        "unit": "pu",
        "limit": None,
        "margin": None,
        "status": "unknown",
        "method": "whole-window metrics; no IEC pre-filter or sub-window split",
        "detail": "no tolerance given",
    },
    {
        "channel": "V",
        "test_channel": "V",
        "window": "fault",
        "t_start": 0.3,
        "t_end": 0.6,
        "samples": 3,
        "metric": "me",
        "value": 0.05000000000000008,
        "at_s": None,
        "unit": "pu",
        "limit": None,
        "margin": None,
        "status": "unknown",
        "method": "whole-window metrics; no IEC pre-filter or sub-window split",
        "detail": "no tolerance given",
    },
    {
        "channel": "V",
        "test_channel": "V",
        "window": "fault",
        "t_start": 0.3,
        "t_end": 0.6,
        "samples": 3,
        "metric": "mae",
        "value": 0.05000000000000008,
        "at_s": None,
        "unit": "pu",
        "limit": 0.05,
        "margin": -7.632783294297951e-17,
        "status": "fail",
        "method": "whole-window metrics; no IEC pre-filter or sub-window split",
        "detail": "",
    },
    {
        "channel": "V",
        "test_channel": "V",
        "window": "fault",
        "t_start": 0.3,
        "t_end": 0.6,
        "samples": 3,
        "metric": "mxe",
        "value": 0.060000000000000164,
        "at_s": 0.5999999999999999,
        "unit": "pu",
        "limit": None,
        "margin": None,
        "status": "unknown",
        "method": "whole-window metrics; no IEC pre-filter or sub-window split",
        "detail": "no tolerance given",
    },
    {
        "channel": "V",
        "test_channel": "V",
        "window": "post_fault",
        "t_start": 0.6,
        "t_end": 0.9999999999999998,
        "samples": 4,
        "metric": "me",
        "value": 0.08500000000000008,
        "at_s": None,
        "unit": "pu",
        "limit": None,
        "margin": None,
        "status": "unknown",
        "method": "whole-window metrics; no IEC pre-filter or sub-window split",
        "detail": "no tolerance given",
    },
    {
        "channel": "V",
        "test_channel": "V",
        "window": "post_fault",
        "t_start": 0.6,
        "t_end": 0.9999999999999998,
        "samples": 4,
        "metric": "mae",
        "value": 0.08500000000000008,
        "at_s": None,
        "unit": "pu",
        "limit": 0.05,
        "margin": -0.03500000000000007,
        "status": "fail",
        "method": "whole-window metrics; no IEC pre-filter or sub-window split",
        "detail": "",
    },
    {
        "channel": "V",
        "test_channel": "V",
        "window": "post_fault",
        "t_start": 0.6,
        "t_end": 0.9999999999999998,
        "samples": 4,
        "metric": "mxe",
        "value": 0.10000000000000009,
        "at_s": 0.9999999999999998,
        "unit": "pu",
        "limit": None,
        "margin": None,
        "status": "unknown",
        "method": "whole-window metrics; no IEC pre-filter or sub-window split",
        "detail": "no tolerance given",
    },
]


def _g1_frames():
    ref = ChannelFrame(T10, {"V": STEP10}, {"V": "pu"}, "ref")
    test = ChannelFrame(
        T10, {"V": STEP10 + np.linspace(0, 0.1, 11)}, {"V": "pu"}, "test"
    )
    return ref, test


def test_default_output_is_unchanged():
    ref, test = _g1_frames()
    assert benchmark(ref, test, ["V"], (0.3, 0.6), {"V": {"mae": 0.05}}) == G1_ROWS
    assert (
        benchmark(
            ref,
            test,
            ["V"],
            (0.3, 0.6),
            {"V": {"mae": 0.05}},
            prefilter_hz=None,
            transient_s=None,
        )
        == G1_ROWS
    )


def _step_response(t, fc):
    w = 2 * np.pi * fc
    return 1 - (1 + w * t) * np.exp(-w * t)


def test_filtered_step_matches_hand_computed_response():
    t = np.round(np.arange(0, 1.0001, 0.001), 6)
    u = np.where(t >= 0.5, 1.0, 0.0)
    y = critically_damped_lowpass(t, u, 15.0)
    # 1 - (1 + w t) e^(-w t) from the step, exact at the samples (well within one)
    expected = np.where(t >= 0.5, _step_response(np.clip(t - 0.5, 0, None), 15.0), 0.0)
    assert np.max(np.abs(y - expected)) < 1e-12
    # hand check one point: 10 ms after the step, w t = 0.3 pi
    wt = 2 * np.pi * 15.0 * 0.01
    assert y[510] == pytest.approx(1 - (1 + wt) * np.exp(-wt), abs=1e-12)
    # a forward-Euler discretisation is off by far more than this at 1 kHz
    assert y[505] == pytest.approx(_step_response(0.005, 15.0), abs=1e-12)


def test_filter_steps_a_short_last_interval_at_its_length():
    # 0..0.1 s at 0.03 s: the grid ends 0.09, 0.1 (a 0.01 s last step)
    t = np.array([0.0, 0.03, 0.06, 0.09, 0.1])
    u = np.array([0.0, 1.0, 1.0, 1.0, 1.0])
    y = critically_damped_lowpass(list(t), list(u), 5.0)  # plain sequences too
    assert y == pytest.approx([0.0, *_step_response(t[1:] - 0.03, 5.0)], abs=1e-12)


def test_filter_starts_steady_on_a_non_zero_constant():
    t = np.round(np.arange(0, 0.5001, 0.001), 6)
    y = critically_damped_lowpass(t, np.full(t.size, 0.83), 15.0)
    assert np.max(np.abs(y - 0.83)) < 1e-12


def test_prefilter_applies_to_both_frames():
    ref = _frame(V)
    for fc in (1.0, 15.0, 400.0):
        rows = benchmark(ref, _frame(V, source="test"), ["V"], EVENTS, prefilter_hz=fc)
        assert all(r["value"] == 0.0 for r in rows)


def test_prefilter_changes_the_errors_it_should():
    # a 0.1 pu spike of one sample is smoothed down by the filter
    spike = V.copy()
    spike[700] += 0.1
    raw = _rows(
        benchmark(_frame(V), _frame(spike, source="test"), ["V"], EVENTS), "mxe"
    )
    flt = _rows(
        benchmark(
            _frame(V), _frame(spike, source="test"), ["V"], EVENTS, prefilter_hz=15.0
        ),
        "mxe",
    )
    assert raw["post_fault"]["value"] == pytest.approx(0.1)
    assert 0 < flt["post_fault"]["value"] < 0.01
    # the same filter on the reference: filtering only the test side would
    # leave the step's own smoothing as an error of order 0.7 pu here
    assert abs(flt["fault"]["value"]) < 1e-9


@pytest.mark.parametrize(
    "fc",
    [float("nan"), float("inf"), True, 0, 0.0, -5.0, "15"],
    ids=["nan", "inf", "bool", "zero-int", "zero", "negative", "text"],
)
def test_bad_prefilter_cutoff_is_refused(fc):
    with pytest.raises(ContractError, match="prefilter_hz"):
        benchmark(_frame(V), _frame(V, source="test"), ["V"], EVENTS, prefilter_hz=fc)


def test_prefilter_at_or_above_nyquist_is_refused():
    ref, test = _frame(V), _frame(V, source="test")
    # grid step 0.01 s -> Nyquist 50 Hz
    with pytest.raises(
        ContractError, match=r"Nyquist frequency 50\.0 Hz of the 0\.01 s grid"
    ):
        benchmark(ref, test, ["V"], EVENTS, dt=0.01, prefilter_hz=50.0)
    benchmark(ref, test, ["V"], EVENTS, dt=0.01, prefilter_hz=49.9)


def test_sub_window_boundaries_match_the_stated_durations():
    rows = benchmark(
        _frame(V),
        _frame(V, source="test"),
        ["V"],
        EVENTS,
        transient_s=ASSUMED_TRANSIENT_S,
    )
    got = {
        (r["window"], r["subwindow"]): (r["t_start"], r["t_end"], r["samples"])
        for r in rows
        if r["metric"] == "me"
    }
    assert got == {
        ("pre_fault", "whole"): (0.0, 0.2, 200),
        ("fault", "transient"): (0.2, pytest.approx(0.34), 140),
        ("fault", "quasi_steady"): (pytest.approx(0.34), 0.35, 10),
        ("post_fault", "transient"): (0.35, pytest.approx(0.85), 500),
        ("post_fault", "quasi_steady"): (pytest.approx(0.85), 1.0, 151),
    }
    assert len(rows) == 15
    assert ASSUMED_TRANSIENT_S == {"fault": 0.14, "post_fault": 0.5}
    assert ASSUMED_PREFILTER_HZ == 15.0


def test_a_sample_on_the_split_starts_the_quasi_steady_part():
    # 0.2 + 0.1 is 0.30000000000000004 in floating point; the 0.3 s sample is on
    # the split and belongs to the quasi-steady part, as an event's sample does
    rows = benchmark(
        _frame(V),
        _frame(V, source="test"),
        ["V"],
        EVENTS,
        dt=0.01,
        transient_s={"fault": 0.1},
    )
    got = {r["subwindow"]: r["samples"] for r in rows if r["window"] == "fault"}
    assert got == {"transient": 10, "quasi_steady": 5}


def test_sub_window_metrics_use_only_their_samples():
    # an error only inside the first 0.14 s of the fault
    err = np.where((T >= 0.2) & (T < 0.34), 0.05, 0.0)
    rows = benchmark(
        _frame(V),
        _frame(V + err, source="test"),
        ["V"],
        EVENTS,
        transient_s={"fault": 0.14},
    )
    me = {
        (r["window"], r["subwindow"]): r["value"] for r in rows if r["metric"] == "me"
    }
    assert me[("fault", "transient")] == pytest.approx(0.05)
    assert me[("fault", "quasi_steady")] == pytest.approx(0.0)
    assert me[("post_fault", "whole")] == pytest.approx(0.0)


@pytest.mark.parametrize(
    "transient_s, match",
    [
        ([("fault", 0.1)], "mapping"),
        ({}, "non-empty mapping"),
        ({"fault": 0.0}, "above zero"),
        ({"fault": -0.1}, "above zero"),
        ({"fault": float("nan")}, "above zero"),
        ({"fault": float("inf")}, "above zero"),
        ({"fault": True}, "above zero"),
        ({"during": 0.1}, "not a window"),
        ({"pre_fault": 0.1}, "first window"),
        ({"fault": 0.15}, "at or past"),
        ({"fault": 0.2}, "at or past"),
        ({"post_fault": 0.65}, "at or past"),
    ],
    ids=[
        "not-mapping",
        "empty",
        "zero",
        "negative",
        "nan",
        "inf",
        "bool",
        "unknown-window",
        "first-window",
        "at-end",
        "past-end",
        "at-last-end",
    ],
)
def test_bad_transient_durations_are_refused(transient_s, match):
    with pytest.raises(ContractError, match=match):
        benchmark(
            _frame(V), _frame(V, source="test"), ["V"], EVENTS, transient_s=transient_s
        )


def test_sub_window_with_no_sample_is_refused():
    # 0.142 s leaves the fault's quasi-steady part 0.342..0.35 s, no sample at 0.01 s
    with pytest.raises(ContractError, match="quasi_steady.*no sample"):
        benchmark(
            _frame(V),
            _frame(V, source="test"),
            ["V"],
            EVENTS,
            dt=0.01,
            transient_s={"fault": 0.142},
        )


def _limit_of(tolerances, window="fault", sub="transient"):
    rows = benchmark(
        _frame(V),
        _frame(V + 0.01, source="test"),
        ["V"],
        EVENTS,
        tolerances={"V": tolerances},
        transient_s=ASSUMED_TRANSIENT_S,
    )
    return {
        (r["window"], r["subwindow"]): r["limit"] for r in rows if r["metric"] == "mae"
    }[(window, sub)]


TIERS = {
    "fault.transient.mae": 1.0,
    "transient.mae": 2.0,
    "fault.mae": 3.0,
    "mae": 4.0,
}


@pytest.mark.parametrize("key", list(TIERS))
def test_each_tolerance_tier_alone(key):
    assert _limit_of({key: TIERS[key]}) == TIERS[key]


def test_most_specific_tolerance_wins():
    keys = list(TIERS)
    for i in range(len(keys)):
        assert _limit_of({k: TIERS[k] for k in keys[i:]}) == TIERS[keys[i]]
    # the tiers aimed at other parts stay out
    tol = {
        "fault.quasi_steady.mae": 9.0,
        "quasi_steady.mae": 8.0,
        "post_fault.mae": 7.0,
    }
    assert _limit_of({**tol, "mae": 4.0}) == 4.0
    assert _limit_of(tol, "fault", "quasi_steady") == 9.0
    assert _limit_of(tol, "post_fault", "quasi_steady") == 8.0
    assert _limit_of({"post_fault.mae": 7.0}, "post_fault", "transient") == 7.0


@pytest.mark.parametrize(
    "key",
    ["pre_fault.transient.mae", "fault.whole.mae", "fault.steady.mae", "settling.mae"],
)
def test_tolerance_for_unsplit_or_unknown_sub_window_is_refused(key):
    with pytest.raises(ContractError, match="allowed"):
        _limit_of({key: 1.0})


def test_sub_window_keys_need_a_split():
    with pytest.raises(ContractError, match="allowed"):
        benchmark(
            _frame(V),
            _frame(V, source="test"),
            ["V"],
            EVENTS,
            tolerances={"V": {"transient.mae": 1.0}},
        )


def test_method_states_what_was_applied():
    rows = benchmark(
        _frame(V),
        _frame(V, source="test"),
        ["V"],
        EVENTS,
        prefilter_hz=15.0,
        transient_s={"fault": 0.14},
    )
    by = {(r["window"], r["subwindow"]): r["method"] for r in rows}
    for text in by.values():
        assert "2nd-order critically damped low-pass at 15 Hz" in text
        assert "assumed" in text and "not a full IEC 61400-27-2 validation" in text
    assert (
        "transient sub-window: first 0.14 s after the event at 0.2 s"
        in by[("fault", "transient")]
    )
    assert "quasi-steady sub-window: from 0.34 s" in by[("fault", "quasi_steady")]
    assert "whole window" in by[("post_fault", "whole")]
    only_split = benchmark(
        _frame(V), _frame(V, source="test"), ["V"], EVENTS, transient_s={"fault": 0.14}
    )
    assert all("no pre-filter" in r["method"] for r in only_split)
    only_filter = benchmark(
        _frame(V), _frame(V, source="test"), ["V"], EVENTS, prefilter_hz=15.0
    )
    assert all("subwindow" not in r for r in only_filter)
    assert all(
        r["method"] != METHOD and "whole window" in r["method"] for r in only_filter
    )
