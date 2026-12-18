"""DC chain 52: a measured trace for the sub-second DC load (services.dc_hires_measured).
Every fixture is a synthetic trace."""

from __future__ import annotations

import hashlib
import json
import os

import numpy as np
import pytest

from services import dc_hires_load as H
from services import dc_hires_measured as M
from services.adequacy import spectrum as S
from tests.test_dc_hires_load import IT_MW, _S, _spec, _week


def _csv(p, dt=0.1, head="time_s,power_mw", t=None) -> bytes:
    t = np.arange(len(p)) * dt if t is None else t
    return (head + "\n" + "\n".join(f"{a:.9g},{b:.9g}" for a, b in zip(t, p))).encode()


def _sine(a=2.0, period=4.0, mean=38.0, dt=0.1, n=1200):
    t = np.arange(n) * dt
    return mean + a * np.sin(2 * np.pi * t / period)


def _meas(p=None, dt=0.1, name="rig A", note="bench run") -> M.Measured:
    p = _sine(dt=dt) if p is None else np.asarray(p, float)
    return M.Measured(p, dt, hashlib.sha256(p.tobytes()).hexdigest(), name, note, "mw")


def _run(m=None, kind="ai_training", n=2, **kw):
    return H.generate_windows(
        _spec(kind), _S(n_windows=n, **kw), snapshots=_week(), measured=m
    )


# --- C1: no trace, no change from master (literals captured on master) ---------------------

_MASTER = {
    "ai_training": (
        "478a1c07602035e9db1d7116df6108aaad7bb9a7d794b5359898bc5ae1c5b977",
        "777a63880b007a053d3280c8d8a23a8b09a5554afc9922d7133be9dd39d89906",
    ),
    "flat": (
        "3238d0b95d4a6fb33f44fb839288e568dac11322c454d82fb0b3376772da9ad8",
        "6ac0cc6b89c0857297bd981d16c069997092cb25a7397ad28f2da1acb8eadbc2",
    ),
}


@pytest.mark.parametrize("kind", ["ai_training", "flat"])
def test_without_a_trace_digest_and_manifest_are_masters(kind, tmp_path):
    run = _run(None, kind)
    H.store_windows(tmp_path, run)
    text = (tmp_path / "dc_hires/manifest.json").read_text()
    assert (run.digest, hashlib.sha256(text.encode()).hexdigest()) == _MASTER[kind]
    assert "measured" not in json.loads(text)


def test_the_trace_sha_enters_the_digest_and_name_and_note_do_not():
    base = _run(None).digest
    a, b = _meas(name="x", note="y"), _meas(name="other", note="else")
    c = _meas(_sine(a=3.0))
    assert _run(a).digest == _run(b).digest != base
    assert _run(c).digest != _run(a).digest


# --- Acceptance: a trace replaces the synthetic series -------------------------------------


@pytest.mark.parametrize("kind", ["ai_training", "inference", "flat", "mixed"])
def test_a_trace_replaces_the_synthetic_series_and_keeps_the_hour_mean(kind):
    m = _meas()
    synth, meas = _run(None, kind), _run(m, kind)
    for ws, wm in zip(synth.windows, meas.windows):
        assert wm.snapshot == ws.snapshot
        assert wm.it_mw.mean() == pytest.approx(ws.it_mw.mean(), rel=1e-9)
        assert not np.allclose(wm.it_mw, ws.it_mw)
        f, psd = S.spectrum(np.arange(wm.it_mw.size) * 0.1, wm.it_mw)
        assert f[np.argmax(psd[1:]) + 1] == pytest.approx(0.25, abs=0.01)
        assert any("measured trace 'rig A'" in n for n in wm.notes)


def test_the_measured_hour_is_the_traces_shape_scaled():
    p = _sine()
    wm = _run(_meas(p), n=1).windows[0]
    n = 36000
    cycle = np.concatenate([p, p[-2:0:-1]])
    want = cycle[np.arange(n) % cycle.size]
    got = wm.it_mw / want
    assert np.ptp(got) < 1e-9 * got.mean()  # multiplicative scaling, nothing else
    assert any("multiplicatively" in n for n in wm.notes)


# --- C2: never clipped; the manifest names the real top ------------------------------------


def test_an_exceeding_trace_is_not_clipped_and_the_manifest_carries_its_top(tmp_path):
    p = _sine(a=0.4 * IT_MW, mean=0.7 * IT_MW)  # swings far above IT×(full+amp)
    run = _run(_meas(p))
    top = max(w.it_mw.max() for w in run.windows)
    env = IT_MW * (0.95 + 0.10)
    assert top > env
    H.store_windows(tmp_path, run)
    man = json.loads((tmp_path / "dc_hires/manifest.json").read_text())
    assert man["source"] == "measured"
    assert man["measured"]["it_max_mw"] == pytest.approx(top)
    assert man["measured"]["envelope_top_mw"] == pytest.approx(env)
    assert (
        "measured trace's maximum" in man["it_bounds"]
        and f"{top:.6g}" in man["it_bounds"]
    )
    assert any(
        "above the synthetic envelope" in n for w in run.windows for n in w.notes
    )


def test_a_trace_inside_the_envelope_keeps_the_envelope_bounds(tmp_path):
    run = _run(_meas(_sine(a=1.0, mean=30.0)))
    H.store_windows(tmp_path, run)
    man = json.loads((tmp_path / "dc_hires/manifest.json").read_text())
    assert man["it_bounds"].startswith("IT MW × idle_share")
    assert not any(
        "above the synthetic envelope" in n for w in run.windows for n in w.notes
    )
    assert man["measured"]["it_max_mw"] <= man["measured"]["envelope_top_mw"]


# --- C3: resampling ------------------------------------------------------------------------


def test_upsampling_is_linear():
    out, note = M.resample(np.array([0.0, 2.0, 4.0, 6.0]), 1.0, 0.5)
    assert out.tolist() == [0, 1, 2, 3, 4, 5, 6] and "linearly" in note


def test_downsampling_is_the_block_mean_and_notes_the_hidden_step():
    p = np.array([1.0, 3.0, 5.0, 7.0, 9.0, 3.0])
    out, note = M.resample(p, 0.5, 1.0)
    assert out.tolist() == [2.0, 6.0, 6.0]  # not [1, 5, 9]: no point-picking
    assert "block-averaged" in note and "6 MW per 0.5 s" in note
    odd, _ = M.resample(np.array([2.0, 4.0, 6.0]), 0.4, 0.6)  # a non-integer ratio
    assert odd[0] == pytest.approx((2 * 0.4 + 4 * 0.2) / 0.6)


def test_equal_intervals_pass_through():
    p = np.array([1.0, 5.0, 2.0])
    assert M.resample(p, 0.1, 0.1)[1] == ""
    assert M.resample(p, 0.1, 0.1)[0].tolist() == p.tolist()


# --- C4: tiling invents no step ------------------------------------------------------------


def test_tiling_mirrors_without_a_seam_jump():
    x = np.array([1.0, 2.0, 3.0, 4.0])
    got = M.tile_hour(x, 10)
    assert got.tolist() == [1, 2, 3, 4, 3, 2, 1, 2, 3, 4]
    assert np.max(np.abs(np.diff(got))) == np.max(np.abs(np.diff(x)))
    assert M.tile_hour(x, 3).tolist() == [1, 2, 3]


def test_the_hours_seam_step_is_the_traces_own_max_step():
    p = 20.0 + np.linspace(
        0.0, 10.0, 150
    )  # every step 10/149; end-to-start 10 MW if repeated
    shape, _ = M.hour_shape(_meas(p), 0.1)
    assert shape.size == 36000
    assert np.max(np.abs(np.diff(shape))) == pytest.approx(10.0 / 149)
    n = p.size
    assert abs(shape[n] - shape[n - 1]) == pytest.approx(10.0 / 149)  # the seam itself
    assert shape[n] == p[n - 2]  # mirrored, not repeated (a repeat gives p[0])


def test_a_first_hour_with_no_positive_mean_is_refused():
    p = np.r_[
        np.zeros(3600), np.full(400, 5.0)
    ]  # whole-trace mean > 0, first hour all zero
    with pytest.raises(M.MeasuredError, match="first hour has no positive mean"):
        M.hour_shape(_meas(p, dt=1.0), 1.0)


def test_small_negatives_are_kept_and_noted_large_ones_refused():
    base = _sine(a=2.0, mean=30.0)
    for floor, ok in ((-0.29, True), (-0.31, False)):  # -1 % of the 30 MW mean is -0.3
        p = base.copy()
        p[10] = floor
        if ok:
            M.parse(_csv(p))
            shape, notes = M.hour_shape(_meas(p), 0.1)
            assert shape.min() == floor and any("kept, not clipped" in n for n in notes)
        else:
            with pytest.raises(M.MeasuredError, match="dips to"):
                M.parse(_csv(p))


# --- C6: refusals --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "blob, words",
    [
        (_csv(_sine(n=2000), dt=0.01), "outside 0.02"),
        (_csv(_sine(n=200), dt=2.0), "outside 0.02"),
        (_csv(_sine(n=60), dt=0.1), "at least 10"),
        (_csv(np.full(400, 30.0)), "flat"),
        (_csv(-np.abs(_sine())), "not positive"),
        (_csv(_sine(), head="time_s,power_mva"), "not an active-power unit"),
        (_csv(_sine(), head="time_s,power"), "no power unit"),
    ],
)
def test_refusals_by_name(blob, words):
    with pytest.raises(M.MeasuredError, match=words):
        M.parse(blob)


def test_a_gap_and_a_nan_are_refused():
    t = np.arange(400) * 0.1
    gap = np.delete(t, range(100, 120))
    with pytest.raises(M.MeasuredError, match="not evenly sampled"):
        M.parse(_csv(_sine(n=gap.size), t=gap))
    p = _sine(n=400)
    p[5] = np.nan
    with pytest.raises(M.MeasuredError, match="not a number"):
        M.parse(_csv(p))
    p[5] = np.inf
    with pytest.raises(M.MeasuredError, match="not a number"):
        M.parse(_csv(p))


def test_a_refused_upload_writes_nothing(tmp_path):
    with pytest.raises(M.MeasuredError):
        M.store_measured(tmp_path, _csv(np.full(400, 3.0)), name="x")
    assert not (tmp_path / "dc_hires").exists()
    with pytest.raises(M.MeasuredError, match="name the trace"):
        M.store_measured(tmp_path, _csv(_sine()), name=" ")


# --- store: absent, whole, unreadable, unchanged -------------------------------------------


def _store(tmp_path, **kw):
    kw = {"name": "rig A", "note": "bench", "unit": None, **kw}
    return M.store_measured(tmp_path, _csv(_sine()), **kw)


def test_absent_is_none_and_a_polled_read_hashes_nothing(tmp_path, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("hashed before a trace was known")

    monkeypatch.setattr(M.hashlib, "sha256", boom)
    assert M.load_measured(tmp_path) is None
    (tmp_path / "dc_hires").mkdir()
    assert M.load_measured(tmp_path) is None


def test_a_stored_trace_round_trips_with_its_provenance(tmp_path):
    stored = _store(tmp_path)
    got = M.load_measured(tmp_path)
    assert isinstance(got, M.Measured)
    assert (got.name, got.note, got.sha256) == ("rig A", "bench", stored.sha256)
    assert got.dt_s == pytest.approx(0.1, rel=1e-9)
    assert got.sha256 == hashlib.sha256(_csv(_sine())).hexdigest()
    assert np.array_equal(got.p_mw, stored.p_mw)
    meta = json.loads((tmp_path / "dc_hires/measured.json").read_text())
    assert meta["source"] == "measured" and meta["samples"] == 1200


@pytest.mark.parametrize(
    "spoil", ["npz_bytes", "npz_gone", "json_garbage", "json_schema", "json_samples"]
)
def test_a_torn_or_tampered_store_is_unreadable_not_absent(tmp_path, spoil):
    _store(tmp_path)
    root = tmp_path / "dc_hires"
    meta = json.loads((root / "measured.json").read_text())
    if spoil == "npz_bytes":
        (root / "measured.npz").write_bytes(M._npz_bytes(_sine(a=9.0)))
    elif spoil == "npz_gone":
        (root / "measured.npz").unlink()
    elif spoil == "json_garbage":
        (root / "measured.json").write_text("{not json")
    elif spoil == "json_schema":
        (root / "measured.json").write_text(json.dumps({**meta, "schema": 99}))
    else:
        (root / "measured.json").write_text(json.dumps({**meta, "samples": 5}))
    got = M.load_measured(tmp_path)
    assert isinstance(got, M.Unreadable) and got.reason


def test_a_crash_between_the_two_files_reads_unreadable(tmp_path, monkeypatch):
    _store(tmp_path)
    new = _csv(_sine(a=5.0))

    def die(*a, **k):
        raise RuntimeError("crash before the json")

    monkeypatch.setattr(M, "atomic_write_text", die)
    with pytest.raises(RuntimeError):
        M.store_measured(tmp_path, new, name="rig A", note="bench")
    assert isinstance(M.load_measured(tmp_path), M.Unreadable)


def test_the_same_bytes_write_nothing_and_a_new_name_keeps_the_sha(tmp_path):
    first = _store(tmp_path)
    root = tmp_path / "dc_hires"
    old = {p.name: p.stat().st_mtime_ns for p in root.iterdir()}
    os.utime(root / "measured.json", ns=(1, 1))
    os.utime(root / "measured.npz", ns=(1, 1))
    again = _store(tmp_path)
    assert again.sha256 == first.sha256
    assert {p.stat().st_mtime_ns for p in root.iterdir()} == {1}
    renamed = _store(tmp_path, name="rig B")
    assert renamed.sha256 == first.sha256 and M.load_measured(tmp_path).name == "rig B"
    assert (
        root / "measured.npz"
    ).stat().st_mtime_ns == 1  # the samples were not rewritten
    assert set(old) == {"measured.json", "measured.npz"}


def test_a_stored_trace_does_not_touch_the_windows_or_the_network_files(tmp_path):
    H.store_windows(tmp_path, _run(None))
    before = {p.name: p.read_bytes() for p in (tmp_path / "dc_hires").glob("window-*")}
    _store(tmp_path)
    after = {p.name: p.read_bytes() for p in (tmp_path / "dc_hires").glob("window-*")}
    assert before == after


# --- ledger --------------------------------------------------------------------------------


def test_the_ledger_shows_measured():
    rows = M.ledger_rows(_meas())
    assert [r["source"] for r in rows] == ["measured"]
    assert (
        "rig A" in rows[0]["value"]
        and "0.1 s" in rows[0]["value"]
        and rows[0]["note"] == "bench run"
    )
    assert M.ledger_rows(None) == []


# --- calibration ---------------------------------------------------------------------------


def test_known_oscillation_parameters_come_back():
    spec = _spec("ai_training")
    tr = _meas(_sine(a=0.06 * IT_MW, period=4.0, mean=0.95 * IT_MW))
    cal = M.fit_to_trace(spec, _S(), tr)
    assert cal.workload.oscillation_amplitude_share == pytest.approx(0.06, rel=0.10)
    assert cal.workload.oscillation_period_s == pytest.approx(4.0, rel=0.05)
    assert cal.band_hz == (0.1, 5.0)
    assert abs(cal.after_band_energy - cal.trace_band_energy) < abs(
        cal.before_band_energy - cal.trace_band_energy
    )
    assert cal.after_band_energy == pytest.approx(cal.trace_band_energy, rel=0.25)


def test_calibration_returns_a_diff_and_mutates_nothing():
    spec, s = _spec("ai_training"), _S()
    before = (spec.model_dump_json(), s.model_dump_json())
    cal = M.fit_to_trace(spec, s, _meas(_sine(a=0.06 * IT_MW, mean=0.95 * IT_MW)))
    assert (spec.model_dump_json(), s.model_dump_json()) == before
    assert (
        cal.workload is not spec.ai_workload
        and cal.changes["oscillation_period_s"][0] == 2.0
    )
    assert cal.changes["oscillation_amplitude_share"][0] == 0.10


def test_a_fast_step_in_the_trace_sets_the_ramp():
    p = np.full(1200, 20.0)
    p[600:] = 38.0  # a 18 MW step in one sample
    p = p + 0.3 * np.sin(np.arange(1200) * 0.1 * 2 * np.pi / 3)
    cal = M.fit_to_trace(_spec("ai_training"), _S(), _meas(p))
    assert "ramp_s" in cal.changes and cal.changes["ramp_s"][1] < 1.0


@pytest.mark.parametrize(
    "kind, key", [("flat", "noise_share"), ("inference", "burst_share")]
)
def test_calibration_moves_the_band_energy_toward_the_trace(kind, key):
    from services.dc_workload_shapes import burst_fluctuation, correlated_noise

    s0 = _S()
    big = s0.model_copy(update={key: 0.04})
    gen = correlated_noise if kind == "flat" else burst_fluctuation
    p = IT_MW * (0.5 + gen(7200, 0.1, big, np.random.default_rng(3)))
    spec = _spec(kind)
    cal = M.fit_to_trace(spec, s0, _meas(p))
    assert getattr(cal.settings, key) > getattr(s0, key)
    gap_before = abs(cal.before_band_energy - cal.trace_band_energy)
    assert abs(cal.after_band_energy - cal.trace_band_energy) < 0.5 * gap_before


def test_the_band_is_capped_at_nyquist_and_stated():
    cal = M.fit_to_trace(
        _spec("ai_training"), _S(), _meas(_sine(dt=0.2, n=600), dt=0.2)
    )
    assert cal.band_hz == (0.1, 2.5)
    cal = M.fit_to_trace(
        _spec("ai_training"), _S(), _meas(_sine(dt=0.02, n=6000), dt=0.02)
    )
    assert cal.band_hz == (0.1, 20.0)


def test_sampling_too_coarse_to_calibrate_is_refused():
    with pytest.raises(
        M.MeasuredError, match="sampling too coarse to calibrate oscillation"
    ):
        M.fit_to_trace(_spec("ai_training"), _S(), _meas(_sine(dt=0.6, n=200), dt=0.6))


# --- mutant gaps: limits, integrity operands, notes, non-unit arithmetic -----------------


def _edge(n, dt):
    return _csv(_sine(n=n, dt=dt), dt=dt)


def test_sampling_and_duration_limits_are_inclusive():
    M.parse(_edge(500, 0.02))  # 10 s at 20 ms: both limits exactly
    M.parse(_edge(10, 1.0))  # 10 s at 1 s
    with pytest.raises(M.MeasuredError, match="at least 10"):
        M.parse(_edge(499, 0.02))
    with pytest.raises(M.MeasuredError, match="outside"):
        M.parse(_edge(300, 1.01))


def test_flat_threshold_zero_mean_and_zero_minimum():
    flat = 30 + np.r_[np.zeros(200), np.full(200, 0.5e-6)]
    with pytest.raises(M.MeasuredError, match="flat"):
        M.parse(_csv(flat))
    ok = 30 + np.r_[np.zeros(200), np.full(200, 2 * 1e-6)]
    M.parse(_csv(ok))
    zero_min = np.abs(_sine(a=3.0, mean=0.0))  # touches 0, mean > 0
    M.parse(_csv(zero_min))
    with pytest.raises(M.MeasuredError, match="flat|not positive"):
        M.parse(_csv(np.zeros(400)))


@pytest.mark.parametrize("spoil", ["nan", "two_d", "dt_zero"])
def test_a_whole_sha_but_implausible_series_is_unreadable(tmp_path, spoil):
    _store(tmp_path)
    root = tmp_path / "dc_hires"
    meta = json.loads((root / "measured.json").read_text())
    p = _sine()
    if spoil == "nan":
        p[3] = np.nan
    elif spoil == "two_d":
        p = p.reshape(40, 30)
    data = M._npz_bytes(p)
    (root / "measured.npz").write_bytes(data)
    meta["npz_sha256"] = hashlib.sha256(data).hexdigest()
    meta["dt_s"] = 0.0 if spoil == "dt_zero" else meta["dt_s"]
    (root / "measured.json").write_text(json.dumps(meta))
    assert isinstance(M.load_measured(tmp_path), M.Unreadable)


def test_the_unit_round_trips(tmp_path):
    M.store_measured(tmp_path, _csv(_sine(), head="time_s,power"), name="n", unit="MW")
    assert M.load_measured(tmp_path).unit == "MW"


def test_hour_shape_notes_and_the_ledger_default():
    short, notes = M.hour_shape(_meas(_sine(n=120, dt=0.5), dt=0.5), 1.0)
    assert any("60 s trace is mirrored" in n for n in notes)
    long, notes = M.hour_shape(_meas(_sine(n=4000, dt=1.0), dt=1.0), 1.0)
    assert long.size == 3600 and any("only the first hour" in n for n in notes)
    row = M.ledger_rows(_meas(note=""))[0]
    assert "uploaded by the user" in row["note"]


def test_a_non_unit_sampling_interval_sets_the_time_axis():
    m = _meas(_sine(dt=0.5, n=240, period=8.0), dt=0.5)
    assert m.trace.t_s[3] == 1.5
    up, _ = M.resample(np.array([0.0, 3.0, 6.0]), 0.5, 0.25)
    assert up.tolist() == [0, 1.5, 3, 4.5, 6]
    cal = M.fit_to_trace(_spec("ai_training"), _S(resolution_s=0.5), m)
    assert cal.workload.oscillation_period_s == pytest.approx(8.0, rel=0.05)


def test_calibrated_amplitude_scales_with_full_share_and_mean():
    spec = _spec(
        "ai_training", full_share=0.8, idle_share=0.2, oscillation_amplitude_share=0.05
    )
    tr = _meas(_sine(a=0.04 * IT_MW, mean=0.8 * IT_MW, period=4.0))
    cal = M.fit_to_trace(spec, _S(), tr)
    assert cal.workload.oscillation_amplitude_share == pytest.approx(0.04, rel=0.10)
    assert cal.workload.full_share == 0.8


def test_calibration_without_a_workload_mix_and_the_ramp_value():
    spec = _spec("flat")
    assert spec.workload_mix is None
    p = IT_MW * 0.5 * (1 + 0.02 * np.sin(np.arange(1200) * 0.3))
    M.fit_to_trace(spec, _S(), _meas(p))
    step = np.full(1200, 20.0)
    step[600:] = 38.0
    step = step + 0.3 * np.sin(np.arange(1200) * 0.1 * 2 * np.pi / 3)
    cal = M.fit_to_trace(_spec("ai_training"), _S(), _meas(step))
    rate = np.max(np.abs(np.diff(step))) / 0.1 / step.mean() * 0.95
    assert cal.changes["ramp_s"][1] == pytest.approx(0.65 / rate, rel=1e-6)


def test_an_analysis_the_spectrum_refuses_is_a_measured_error():
    short = _meas(
        _sine(n=200, dt=0.1), dt=0.1
    )  # 20 s: under the spectrum's 30 s for 0.1 Hz
    with pytest.raises(M.MeasuredError, match="too short"):
        M.fit_to_trace(_spec("ai_training"), _S(), short)


def test_a_unit_change_on_the_same_bytes_rewrites_the_samples_and_changes_the_digest(
    tmp_path,
):
    blob = _csv(_sine(), head="time_s,power")
    a = M.store_measured(tmp_path, blob, name="n", unit="MW")
    b = M.store_measured(tmp_path, blob, name="n", unit="kW")
    got = M.load_measured(tmp_path)
    assert isinstance(got, M.Measured) and got.p_mw.mean() == pytest.approx(
        a.p_mw.mean() / 1000
    )
    assert a.sha256 == b.sha256 and _run(a).digest != _run(got).digest


def test_a_json_with_an_interval_outside_the_range_is_unreadable(tmp_path):
    _store(tmp_path)
    path = tmp_path / "dc_hires/measured.json"
    meta = json.loads(path.read_text())
    path.write_text(json.dumps({**meta, "dt_s": 1e-6}))
    got = M.load_measured(tmp_path)
    assert isinstance(got, M.Unreadable) and "sampling interval" in got.reason
