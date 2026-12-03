"""DC chain 06: the synthetic sub-second DC load (services.dc_hires_load)."""

from __future__ import annotations

import hashlib
import json
import warnings
from datetime import date

import numpy as np
import pandas as pd
import pytest
from pydantic import ValidationError

from models.dc_compute_spec import WorkloadMixSpec
from models.dc_hires_spec import HiresLoadSettings
from models.flex_archetypes import AiWorkloadSpec, DataCentreLoadSpec, DcPhase
from services import dc_hires_load as H
from services import dc_load_profile as P
from services import dc_workload_shapes as W

KINDS = ("ai_training", "mixed", "inference", "flat")
IT_MW = 40.0


def _spec(kind="ai_training", **workload) -> DataCentreLoadSpec:
    return DataCentreLoadSpec(
        phases=[
            DcPhase(cod=date(2028, 1, 1), it_mw=20.0),
            DcPhase(cod=date(2030, 1, 1), it_mw=IT_MW),
        ],
        utilisation=kind,
        pue_at_design=1.25,
        pue_temperature_slope_per_k=0.03,
        pue_design_temp_c=12.0,
        redundancy="N+1",
        critical_share=0.8,
        curtailable_share=0.1,
        ai_workload=AiWorkloadSpec(**workload),
    )


_NOON = pd.DatetimeIndex([pd.Timestamp("2028-07-18 12:00")])


def _S(**kw) -> HiresLoadSettings:
    return HiresLoadSettings(**{"seed": 0, **kw})


def _week():
    return pd.date_range("2028-07-17", periods=168, freq="h")


def _windows(kind="ai_training", settings=None, snapshots=None, **workload):
    spec = _spec(kind, **workload)
    s = settings or _S(n_windows=3)
    run = H.generate_windows(
        spec, s, snapshots=_week() if snapshots is None else snapshots
    )
    return spec, run.windows


def _run(kind="flat", settings=None):
    spec = _spec(kind)
    return H.generate_windows(spec, settings or _S(n_windows=3), snapshots=_week())


# --- Acceptance: the hourly mean equals the hourly profile within 0.5 % -------------------


@pytest.mark.parametrize("resolution", [0.02, 0.1, 1.0])
@pytest.mark.parametrize("kind", KINDS)
def test_hour_mean_equals_the_hourly_profile(kind, resolution):
    spec, wins = _windows(kind, _S(resolution_s=resolution, n_windows=3))
    assert len(wins) == 3
    for w in wins:
        assert w.it_mw.size == round(3600 / resolution)
        hourly = P.hourly_profile(spec, pd.DatetimeIndex([w.snapshot]), IT_MW)[0]
        # Exact by construction (C1); the issue's bar is 0.5 %.
        assert w.facility_mw.mean() == pytest.approx(hourly, rel=1e-9)
        assert w.hourly_mw == pytest.approx(hourly, rel=1e-12)
        it, overhead = P.hourly_parts(spec, pd.DatetimeIndex([w.snapshot]), IT_MW)
        assert w.it_mw.mean() == pytest.approx(it[0], rel=1e-9)
        assert w.cooling_mw.mean() + w.aux_mw == pytest.approx(overhead[0], rel=1e-9)


@pytest.mark.parametrize("kind", KINDS)
def test_hourly_parts_sum_to_the_hourly_profile(kind):
    spec, snaps = _spec(kind), _week()
    it, overhead = P.hourly_parts(spec, snaps, IT_MW, "Europe/Berlin")
    # Exact: PUE ≤ 2 makes profile − IT exact in floating point (Sterbenz).
    np.testing.assert_array_equal(
        it + overhead, P.hourly_profile(spec, snaps, IT_MW, "Europe/Berlin")
    )
    np.testing.assert_allclose(it, IT_MW * P.utilisation(spec, snaps, "Europe/Berlin"))
    assert (overhead > 0).all()


def test_aux_is_a_constant_share_and_cooling_the_rest():
    spec, (w,) = _windows("flat", _S(n_windows=1, aux_share=0.4))
    _, overhead = P.hourly_parts(spec, pd.DatetimeIndex([w.snapshot]), IT_MW)
    assert w.aux_mw == pytest.approx(0.4 * overhead[0])
    assert w.cooling_mw.mean() == pytest.approx(0.6 * overhead[0])


# --- Acceptance: the spectrum peaks at the set step period --------------------------------


@pytest.mark.parametrize("kind", ["ai_training", "mixed"])
@pytest.mark.parametrize("period", [2.0, 5.0])
def test_spectrum_peaks_at_the_step_period(kind, period):
    one_hour = pd.DatetimeIndex([pd.Timestamp("2028-07-18 12:00")])
    _, (w,) = _windows(
        kind,
        _S(n_windows=1),
        one_hour,
        oscillation_period_s=period,
    )
    power = np.abs(np.fft.rfft(w.it_mw - w.it_mw.mean()))
    freq = np.fft.rfftfreq(w.it_mw.size, w.resolution_s)
    assert freq[np.argmax(power)] == pytest.approx(1.0 / period, abs=1.0 / 3600)


def test_an_unresolved_step_period_is_noted():
    _, wins = _windows("ai_training", _S(resolution_s=1.0, n_windows=1))
    assert wins[0].notes == ["the 2 s step oscillation is not resolved at 1 s"]
    _, wins = _windows(
        "ai_training",
        _S(resolution_s=0.5, n_windows=1),
        oscillation_period_s=5.0,
    )
    assert wins[0].notes == []
    _, wins = _windows("flat", _S(resolution_s=1.0, n_windows=1))
    assert wins[0].notes == []


# --- Acceptance: the same seed gives the same series --------------------------------------


@pytest.mark.parametrize("kind", KINDS)
def test_same_seed_same_series_other_seed_another(kind):
    a = _windows(kind, _S(seed=7, n_windows=2))[1]
    b = _windows(kind, _S(seed=7, n_windows=2))[1]
    c = _windows(kind, _S(seed=8, n_windows=2))[1]
    for x, y, z in zip(a, b, c):
        assert x.snapshot == y.snapshot == z.snapshot
        np.testing.assert_array_equal(x.it_mw, y.it_mw)
        np.testing.assert_array_equal(x.cooling_mw, y.cooling_mw)
        assert x.focus_s == y.focus_s
        assert not np.array_equal(x.it_mw, z.it_mw)


def test_a_window_does_not_depend_on_which_others_are_drawn():
    _, few = _windows("inference", _S(n_windows=1))
    _, many = _windows("inference", _S(n_windows=4))
    np.testing.assert_array_equal(few[0].it_mw, many[0].it_mw)


# --- Acceptance: the envelope matches the dynamic_envelope limits -------------------------


@pytest.mark.parametrize("resolution", [0.02, 0.1])
@pytest.mark.parametrize("kind", KINDS)
def test_it_load_stays_inside_the_dynamic_envelope(kind, resolution):
    spec, wins = _windows(kind, _S(resolution_s=resolution, n_windows=3))
    env = P.dynamic_envelope(spec)["max"]
    for w in wins:
        rate = np.abs(np.diff(w.it_mw)) / w.resolution_s
        assert rate.max() <= env["max_dp_dt_mw_per_s"] * (1 + 1e-9)
        # The step to idle plus the oscillation's peak; the shift to the hourly
        # mean is below the disclosure share here, so the levels hold too.
        assert (
            np.ptp(w.it_mw) <= env["swing_mw"] + env["oscillation_amplitude_mw"] + 1e-9
        )
        assert w.notes == []
        top = IT_MW * spec.ai_workload.full_share + env["oscillation_amplitude_mw"]
        bottom = IT_MW * spec.ai_workload.idle_share
        assert w.it_mw.max() <= top + H.SHIFT_NOTE_SHARE * IT_MW
        assert w.it_mw.min() >= bottom - H.SHIFT_NOTE_SHARE * IT_MW


def test_an_hour_off_the_mean_duty_discloses_its_shift():
    # Checkpoints every two hours: an hour holds no drop or one, never the mean half.
    spec, wins = _windows("ai_training", _S(n_windows=6), checkpoint_interval_s=7200)
    shifted = [w for w in wins if w.notes]
    assert shifted
    for w in shifted:
        assert w.notes[0].startswith("held to the hourly mean by a ")
        assert w.it_mw.mean() == pytest.approx(
            w.hourly_mw - w.cooling_mw.mean() - w.aux_mw
        )
    assert H._fit_notes(0.2, 1.0, 40.0) == []
    assert H._fit_notes(-0.21, 1.0, 40.0) != []
    assert H._fit_notes(0.0, 0.996, 40.0) == []
    assert H._fit_notes(0.0, 0.995, 40.0) == []
    assert H._fit_notes(0.0, 0.9, 40.0) == [
        "the in-hour deviation is scaled by 0.9 to keep the hourly mean inside the "
        "idle-to-peak range"
    ]


def test_training_days_hold_for_non_contiguous_snapshots():
    # Two separate stretches, the idle hour (03:00) in neither: the hour after
    # the idle window still starts the job, the hour before it still stops it.
    snaps = pd.DatetimeIndex(
        list(pd.date_range("2028-01-15 00:00", periods=3, freq="h"))
        + list(pd.date_range("2028-07-15 04:00", periods=20, freq="h"))
    )
    _, wins = _windows("ai_training", _S(n_windows=8), snaps)
    for w in wins:
        if w.event == "job start":
            assert w.snapshot.hour == 4
        if w.event == "job stop":
            assert w.snapshot.hour == 2
    assert {w.event for w in wins} >= {"job start", "job stop"}


def test_training_reaches_the_envelope_swing_rate_and_amplitude():
    spec, (w,) = _windows("ai_training", _S(n_windows=1))
    env = P.dynamic_envelope(spec)["max"]
    rate = np.abs(np.diff(w.it_mw)) / w.resolution_s
    assert rate.max() == pytest.approx(env["max_dp_dt_mw_per_s"], rel=1e-6)
    # A checkpoint drops the full step to idle: the swing plus the oscillation's peak.
    assert np.ptp(w.it_mw) == pytest.approx(
        env["swing_mw"] + env["oscillation_amplitude_mw"], rel=0.01
    )


def test_job_start_and_stop_ramp_at_the_hour_edges():
    spec, wins = _windows("ai_training", _S(n_windows=3))
    w = spec.ai_workload
    kinds = {x.event: x for x in wins}
    assert set(kinds) == {"peak hour", "job start", "job stop"}
    start, stop = kinds["job start"].it_mw, kinds["job stop"].it_mw
    lift = start[-1] - start[0]
    assert start[0] < start[200] and lift > 0
    assert stop[-1] < stop[-200]
    assert (
        kinds["job start"].snapshot.hour
        == (w.idle_start_hour + w.idle_hours_per_day) % 24
    )
    assert kinds["job stop"].snapshot.hour == (w.idle_start_hour - 1) % 24


def test_slew_limit_caps_every_step_and_keeps_a_slow_series():
    x = np.array([0.0, 5.0, 5.0, -5.0, -5.0, -5.0])
    np.testing.assert_allclose(H.slew_limit(x, 2.0), [0.0, 2.0, 4.0, 2.0, 0.0, -2.0])
    slow = np.array([0.0, 1.0, 2.0])
    np.testing.assert_array_equal(H.slew_limit(slow, 1.0), slow)
    assert H.slew_limit(np.array([]), 1.0).size == 0


# --- Cooling: a first-order thermal lag, with the DC 13 seam --------------------------------


def test_first_order_lag_reaches_63_percent_after_one_time_constant():
    heat = np.r_[np.zeros(10), np.ones(1000)]
    y = H.first_order_lag(100.0)(heat, 1.0)
    assert y[0] == pytest.approx(heat.mean() * np.exp(-0.01), rel=1e-9)
    assert (y[110] - y[9]) / (1 - y[9]) == pytest.approx(1 - np.exp(-1), abs=0.01)


def test_cooling_follows_it_heat_slower_than_it():
    _, (w,) = _windows("ai_training", _S(n_windows=1))
    it_rate = np.abs(np.diff(w.it_mw)).max()
    cool_rate = np.abs(np.diff(w.cooling_mw)).max()
    assert 0 < cool_rate < it_rate / 50


def test_a_cooling_model_plugs_in_and_is_held_to_the_hour_mean():
    spec = _spec("ai_training")
    seen = []

    def plant(heat, dt):
        seen.append((heat.size, dt))
        return np.full_like(heat, 123.0)

    (w,) = H.generate_windows(
        spec, _S(n_windows=1), snapshots=_week(), cooling=plant
    ).windows
    _, overhead = P.hourly_parts(spec, pd.DatetimeIndex([w.snapshot]), IT_MW)
    assert seen == [(36000, 0.1)]
    np.testing.assert_allclose(w.cooling_mw, 0.7 * overhead[0])


# --- Event hours and windows ---------------------------------------------------------------


def test_event_hours_peak_first_then_largest_steps():
    total = np.array([1.0, 1.0, 5.0, 5.0, 9.0, 8.0, 8.0])
    # Hours 1–4 all border a step of 4; the higher load goes first.
    assert H.event_hours(total, 4) == [4, 2, 3, 1]
    assert H.event_hours(total, 2, skip=np.array([0, 0, 0, 0, 1, 0, 0], bool)) == [5, 2]
    # Equal score and load: the earlier hour first (the rule is deterministic).
    # Every hour borders a step of 1; hours 1 and 3 carry the higher load.
    assert H.event_hours(np.array([1.0, 2.0, 1.0, 2.0]), 4) == [1, 3, 0, 2]


def test_idle_training_hours_are_not_event_windows():
    spec, wins = _windows("ai_training", _S(n_windows=12))
    idle = P.training_idle(spec, np.array([w.snapshot.hour for w in wins]))
    assert not idle.any()
    assert len({w.snapshot for w in wins}) == 12


@pytest.mark.parametrize("window_s", [60.0, 600.0, 3600.0])
def test_the_event_window_sits_in_the_hour_around_the_worst_step(window_s):
    _, wins = _windows("ai_training", _S(n_windows=3, window_s=window_s))
    for w in wins:
        lo, hi = w.focus_s
        assert hi - lo == pytest.approx(window_s)
        assert 0 <= lo and hi <= 3600
        i = int(np.argmax(np.abs(w.it_mw[10:] - w.it_mw[:-10])))
        if window_s < 3600:
            assert lo <= (i + 5) * w.resolution_s <= hi


def test_the_largest_phase_sets_the_it_mw():
    spec, (w,) = _windows("flat", _S(n_windows=1))
    mix = WorkloadMixSpec()
    assert w.it_mw.mean() == pytest.approx(IT_MW * mix.flat_share)


# --- Acceptance: the windows are artefacts, not in the network -----------------------------


def test_windows_are_stored_as_artefacts_beside_an_untouched_network(tmp_path):
    network = tmp_path / "network.nc"
    network.write_bytes(b"netcdf bytes")
    s = _S(n_windows=3, seed=3)
    run = _run("mixed", s)
    wins = run.windows
    root = H.store_windows(tmp_path, run)
    assert root == tmp_path / H.HIRES_DIR
    assert sorted(p.name for p in tmp_path.iterdir()) == [H.HIRES_DIR, "network.nc"]
    assert network.read_bytes() == b"netcdf bytes"
    tag = run.digest[:16]
    assert sorted(p.name for p in root.iterdir()) == [
        "manifest.json",
        f"window-{tag}-0.npz",
        f"window-{tag}-1.npz",
        f"window-{tag}-2.npz",
    ]
    manifest, back = H.load_windows(tmp_path, run.digest)
    assert manifest["schema"] == H.HIRES_SCHEMA
    assert manifest["settings"] == s.model_dump(mode="json")
    assert manifest["settings"]["seed"] == 3
    assert manifest["spec"] == run.spec.model_dump(mode="json")
    assert manifest["digest"] == run.digest
    assert manifest["event_hours"] == [w.snapshot.isoformat() for w in wins]
    assert manifest["timezone"] is None
    assert manifest["sources"] == H.SOURCES
    assert "largest phase's IT MW" in manifest["basis"]
    assert manifest["source"] == "assumed"
    for a, b in zip(wins, back):
        np.testing.assert_array_equal(a.facility_mw, b.facility_mw)
        assert (a.snapshot, a.event, a.focus_s, a.hourly_mw, a.notes) == (
            b.snapshot,
            b.event,
            b.focus_s,
            b.hourly_mw,
            b.notes,
        )
    # A shorter rerun leaves no stale window behind.
    run.windows = wins[:1]
    H.store_windows(tmp_path, run)
    assert sorted(p.name for p in root.iterdir()) == [
        "manifest.json",
        f"window-{tag}-0.npz",
    ]
    assert len(H.load_windows(tmp_path, run.digest)[1]) == 1


def test_no_windows_stored_reads_as_none(tmp_path):
    assert H.load_windows(tmp_path, "any") is None


def test_changed_inputs_read_as_stale(tmp_path):
    s = _S(n_windows=1)
    run = _run("flat", s)
    H.store_windows(tmp_path, run)
    spec, snaps = run.spec, _week()
    assert H.inputs_digest(spec, s, snapshots=snaps) == run.digest
    assert H.load_windows(tmp_path, run.digest) is not None
    others = [
        H.inputs_digest(spec, _S(n_windows=1, seed=1), snapshots=snaps),
        H.inputs_digest(spec, s, snapshots=snaps, timezone="Europe/Berlin"),
        H.inputs_digest(spec, s, snapshots=snaps[:-1]),
        H.inputs_digest(
            _spec("flat").model_copy(update={"pue_at_design": 1.3}), s, snapshots=snaps
        ),
    ]
    assert len(set(others) | {run.digest}) == 5
    for other in others:
        assert H.load_windows(tmp_path, other) is None


@pytest.mark.parametrize(
    "spoil",
    ["schema", "not_a_dict", "row", "path", "missing_npz", "bad_npz", "json", "sha"],
)
def test_a_stale_or_malformed_artefact_reads_as_none(tmp_path, spoil):
    run = _run("flat", _S(n_windows=1))
    root = H.store_windows(tmp_path, run)
    npz = root / f"window-{run.digest[:16]}-0.npz"
    manifest = json.loads((root / H.MANIFEST).read_text())
    if spoil == "schema":
        manifest["schema"] = H.HIRES_SCHEMA + 1
    elif spoil == "not_a_dict":
        manifest = [manifest]
    elif spoil == "row":
        del manifest["windows"][0]["event"]
    elif spoil == "path":
        manifest["windows"][0]["file"] = "../network.nc"
    elif spoil == "missing_npz":
        npz.unlink()
    elif spoil == "bad_npz":
        manifest["windows"][0]["sha256"] = hashlib.sha256(b"PK not a zip").hexdigest()
        npz.write_bytes(b"PK not a zip")
    elif spoil == "sha":
        manifest["windows"][0]["sha256"] = "0" * 64
    if spoil == "json":
        (root / H.MANIFEST).write_text("{")
    else:
        (root / H.MANIFEST).write_text(json.dumps(manifest))
    assert H.load_windows(tmp_path, run.digest) is None


# --- Settings -----------------------------------------------------------------------------


@pytest.mark.parametrize("resolution", [0.02, 0.05, 0.1, 0.25, 1.0])
def test_resolutions_from_20_ms_to_1_s(resolution):
    assert _S(resolution_s=resolution).samples_per_hour == round(3600 / resolution)


@pytest.mark.parametrize(
    "bad",
    [
        {"resolution_s": 0.019},
        {"resolution_s": 1.01},
        {"resolution_s": 0.07},
        {"window_s": 3601},
        {"n_windows": 0},
        {"seed": -1},
        {"aux_share": 1.1},
        {"cooling_time_constant_s": 0},
        {"extra": 1},
        {"window_s": 0.05},
        {"resolution_s": 0.07, "window_s": 0.7},
        {"resolution_s": 0.25, "window_s": 600.1},
        {"burst_share": -0.1},
        {"noise_share": float("nan")},
        {"window_s": float("inf")},
    ],
)
def test_settings_refuse_out_of_range(bad):
    with pytest.raises(ValidationError):
        _S(**bad)


def test_the_seed_is_required():
    with pytest.raises(ValidationError, match="seed"):
        HiresLoadSettings()


def test_default_resolution_is_100_ms():
    assert _S().resolution_s == 0.1


# --- DC 05c follow-up: the envelope's peak note names the kind ----------------------------


@pytest.mark.parametrize(
    "kind, words",
    [
        ("ai_training", "within the hour the load sits at the full step"),
        (
            "mixed",
            "within the hour the training part (0.5 of the load) sits at the full step",
        ),
        ("inference", "no in-hour step is modelled above it for the inference shape"),
        ("flat", "no in-hour step is modelled above it for the flat shape"),
    ],
)
def test_peak_note_names_the_workload_kind(kind, words):
    note = P.dynamic_envelope(_spec(kind))["peak_note"]
    assert note.startswith("the template's peak check reads the hourly mean; ")
    assert words in note


# --- GK A conditions: bounds, the limiter, explicit kinds, results untouched -------------------


def test_fit_to_mean_shifts_when_it_can_and_scales_when_it_must():
    x = np.array([0.0, 1.0, 2.0, 3.0])
    y, shift, scale = H.fit_to_mean(x, 2.0, 0.0, 10.0)
    np.testing.assert_allclose(y, x + 0.5)
    assert (shift, scale) == (0.5, 1.0)
    # A shift of +2 would put the top at 5 > 4: the deviation is scaled instead.
    y, shift, scale = H.fit_to_mean(x, 3.5, 0.0, 4.0)
    assert y.mean() == pytest.approx(3.5, rel=1e-12)
    assert y.max() == pytest.approx(4.0) and y.min() >= 0.0
    assert scale == pytest.approx(0.5 / 1.5) and shift == 2.0
    # And at the bottom.
    y, _, scale = H.fit_to_mean(x, 0.5, 0.0, 10.0)
    assert y.min() == pytest.approx(0.0) and y.mean() == pytest.approx(0.5)
    assert scale == pytest.approx(0.5 / 1.5)


def test_an_hour_far_off_the_mean_duty_stays_inside_the_idle_to_peak_range():
    # Long checkpoints far apart: an hour without a drop sits well above the
    # hourly mean; holding it to the mean must not leave the envelope's range.
    spec, wins = _windows(
        "ai_training",
        _S(n_windows=6),
        checkpoint_interval_s=7200,
        checkpoint_duration_s=3000,
    )
    w = spec.ai_workload
    for win in wins:
        it, overhead = P.hourly_parts(spec, pd.DatetimeIndex([win.snapshot]), IT_MW)
        assert win.it_mw.mean() == pytest.approx(it[0], rel=1e-9)
        assert win.it_mw.min() >= IT_MW * w.idle_share - 1e-9
        assert (
            win.it_mw.max()
            <= IT_MW * (w.full_share + w.oscillation_amplitude_share) + 1e-9
        )
    assert any("scaled by" in n for win in wins for n in win.notes)


def test_the_raw_shape_exceeds_the_rate_and_the_output_is_limited(monkeypatch):
    # The oscillation is gated off during a drop: at 20 ms its restart is a
    # jump far steeper than the envelope's rate. The series checked is the one
    # the generator itself passes to the limiter (its own seeded draw).
    spec = _spec("ai_training")
    # Seed 10 at noon: the gate restarts away from a zero crossing (seed 0's
    # draw happens to meet the limit exactly, so it would not test it).
    s = _S(n_windows=1, resolution_s=0.02, seed=10)
    seen = []
    real = H.slew_limit

    def spy(x, max_step):
        seen.append(x.copy())
        return real(x, max_step)

    monkeypatch.setattr(H, "slew_limit", spy)
    (w,) = H.generate_windows(spec, s, snapshots=_NOON).windows
    limit = P.dynamic_envelope(spec)["max"]["max_dp_dt_mw_per_s"]
    (raw,) = seen
    assert np.abs(np.diff(raw)).max() / s.resolution_s > 1.2 * limit
    assert np.abs(np.diff(w.it_mw)).max() / s.resolution_s <= limit * (1 + 1e-9)


@pytest.mark.parametrize("rate", [None, 0.0, float("nan"), "fast"])
def test_no_usable_rate_in_the_envelope_is_refused_by_name(monkeypatch, rate):
    real = P.dynamic_envelope

    def envelope(spec):
        env = real(spec)
        env["max"] = {k: v for k, v in env["max"].items() if k != "max_dp_dt_mw_per_s"}
        if rate is not None:
            env["max"]["max_dp_dt_mw_per_s"] = rate
        return env

    monkeypatch.setattr(H, "dynamic_envelope", envelope)
    with pytest.raises(ValueError, match="max_dp_dt_mw_per_s"):
        H.generate_windows(_spec(), _S(n_windows=1), snapshots=_week())


def test_an_unknown_kind_is_refused():
    s = _S()
    with pytest.raises(ValueError, match="unknown utilisation kind bursty"):
        H.hires_utilisation(
            "bursty",
            np.arange(10) * 0.1,
            hod=0,
            hour=H.TrainingHour(),
            w=AiWorkloadSpec(),
            mix=WorkloadMixSpec(),
            s=s,
            rng=np.random.default_rng(0),
        )


#: hourly_profile on master (6e177d82) for these snapshots, Europe/Berlin
#: clock: this change must leave the LP's load byte-identical.
_PIN_SNAPS = [
    "2028-01-15 02:00",
    "2028-01-15 03:00",
    "2028-01-15 04:00",
    "2028-07-18 15:00",
    "2028-07-18 20:00",
]
_PIN = {
    "ai_training": [
        15.0,
        46.416666666666664,
        46.416666666666664,
        59.038428165746,
        52.773044585445625,
    ],
    "mixed": [
        21.66914287129832,
        36.020833333333336,
        34.855857689159,
        54.4520546614591,
        49.68972637509099,
    ],
    "inference": [
        28.338285742596643,
        25.625,
        23.29504871165134,
        49.8656811571722,
        46.60640816473635,
    ],
    "flat": [40.0, 40.0, 40.0, 50.87692193816531, 45.4776685835079],
}


@pytest.mark.parametrize("kind", KINDS)
def test_hourly_profile_is_unchanged_from_master(kind):
    got = P.hourly_profile(
        _spec(kind), pd.DatetimeIndex(_PIN_SNAPS), IT_MW, "Europe/Berlin"
    )
    assert [float(x) for x in got] == _PIN[kind]


def test_a_training_peak_reaches_the_envelope_top_and_never_exceeds_it(tmp_path):
    spec, wins = _windows("ai_training", _S(n_windows=3))
    w = spec.ai_workload
    top = IT_MW * (w.full_share + w.oscillation_amplitude_share)
    peak = next(win for win in wins if win.event == "peak hour")
    assert peak.it_mw.max() == pytest.approx(top, rel=1e-3)
    for win in wins:
        assert win.it_mw.max() <= top + 1e-9
    run = H.generate_windows(spec, _S(n_windows=1), snapshots=_week())
    H.store_windows(tmp_path, run)
    manifest = json.loads((tmp_path / H.HIRES_DIR / H.MANIFEST).read_text())
    assert "full_share + oscillation_amplitude_share" in manifest["it_bounds"]


def test_fit_to_mean_never_scales_up_and_handles_a_flat_series():
    x = np.array([0.0, 1.0, 2.0, 3.0])
    # A target outside the bounds: no deviation can fit, the series is the mean.
    y, _, scale = H.fit_to_mean(x, 12.0, 0.0, 10.0)
    assert scale == 0.0
    np.testing.assert_array_equal(y, np.full(4, 12.0))
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        y, _, scale = H.fit_to_mean(np.full(3, 2.0), 5.0, 5.0, 5.0)
    assert scale == 1.0
    np.testing.assert_array_equal(y, np.full(3, 5.0))


def test_job_events_are_named_only_for_a_load_with_a_training_part():
    start = H.TrainingHour(start=True)
    assert H._event("ai_training", start, False) == "job start"
    assert H._event("mixed", H.TrainingHour(stop=True), False) == "job stop"
    assert H._event("inference", start, False) == "largest hourly step"
    assert H._event("flat", start, False) == "largest hourly step"
    assert H._event("ai_training", start, True) == "peak hour"


def test_job_start_and_stop_hours_meet_idle_at_their_edges_and_a_running_hour_does_not():
    spec, wins = _windows("ai_training", _S(n_windows=3))
    w = spec.ai_workload
    by = {x.event: x for x in wins}
    assert by["job start"].it_mw[0] < IT_MW * (w.idle_share + 0.02)
    assert by["peak hour"].it_mw[0] > IT_MW * (
        w.full_share - w.oscillation_amplitude_share - 0.02
    )
    # The stop ramp reaches idle at the hour's end, one sample after the last.
    one_step = IT_MW * (w.full_share - w.idle_share) * 0.1 / w.ramp_s
    assert by["job stop"].it_mw[-1] < IT_MW * (w.idle_share + 0.02) + one_step
    assert by["peak hour"].it_mw[-1] > IT_MW * (
        w.full_share - w.oscillation_amplitude_share - 0.02
    )


def test_the_mix_shapes_the_in_hour_series():
    one = pd.DatetimeIndex([pd.Timestamp("2028-07-18 12:00")])

    def step_amplitude(share):
        spec = _spec("mixed").model_copy(
            update={"workload_mix": WorkloadMixSpec(training_share=share)}
        )
        (w,) = H.generate_windows(spec, _S(n_windows=1), snapshots=one).windows
        power = np.abs(np.fft.rfft(w.it_mw - w.it_mw.mean())) / w.it_mw.size
        freq = np.fft.rfftfreq(w.it_mw.size, w.resolution_s)
        return power[np.argmin(np.abs(freq - 0.5))]

    assert step_amplitude(0.8) / step_amplitude(0.5) == pytest.approx(1.6, rel=0.05)


def test_cooling_is_the_lag_of_the_it_heat_scaled_to_the_cooling_share():
    spec = _spec("ai_training")
    s = _S(n_windows=1)
    (w,) = H.generate_windows(spec, s, snapshots=_week()).windows
    _, overhead = P.hourly_parts(spec, pd.DatetimeIndex([w.snapshot]), IT_MW)
    cool_mean = (1 - s.aux_share) * overhead[0]
    want = H.first_order_lag(s.cooling_time_constant_s)(
        w.it_mw * cool_mean / w.it_mw.mean(), s.resolution_s
    )
    np.testing.assert_allclose(w.cooling_mw, want + cool_mean - want.mean(), rtol=1e-9)


def test_a_zero_it_load_gives_finite_zero_cooling():
    spec = _spec("flat").model_copy(
        update={"workload_mix": WorkloadMixSpec(flat_share=0.0)}
    )
    (w,) = H.generate_windows(spec, _S(n_windows=1), snapshots=_week()).windows
    assert np.isfinite(w.cooling_mw).all()
    np.testing.assert_array_equal(w.cooling_mw, np.zeros_like(w.cooling_mw))


def test_the_digest_covers_schema_spec_and_timezone_beyond_the_profile(monkeypatch):
    # A flat load with no PUE slope: neither the clock nor the training terms
    # move the hourly profile, so only the digest's head can tell them apart.
    spec = _spec("flat").model_copy(update={"pue_temperature_slope_per_k": 0.0})
    s, snaps = _S(), _week()
    base = H.inputs_digest(spec, s, snapshots=snaps)
    np.testing.assert_array_equal(
        P.hourly_profile(spec, snaps, IT_MW),
        P.hourly_profile(spec, snaps, IT_MW, "Asia/Tokyo"),
    )
    assert H.inputs_digest(spec, s, snapshots=snaps, timezone="Asia/Tokyo") != base
    other = spec.model_copy(
        update={"ai_workload": AiWorkloadSpec(oscillation_period_s=3.0)}
    )
    assert H.inputs_digest(other, s, snapshots=snaps) != base
    monkeypatch.setattr(H, "HIRES_SCHEMA", H.HIRES_SCHEMA + 1)
    assert H.inputs_digest(spec, s, snapshots=snaps) != base


def test_a_manifest_cannot_point_outside_its_folder(tmp_path):
    run = _run("flat", _S(n_windows=1))
    root = H.store_windows(tmp_path, run)
    npz = root / f"window-{run.digest[:16]}-0.npz"
    (tmp_path / "elsewhere.npz").write_bytes(npz.read_bytes())
    manifest = json.loads((root / H.MANIFEST).read_text())
    manifest["windows"][0]["file"] = "../elsewhere.npz"
    (root / H.MANIFEST).write_text(json.dumps(manifest))
    assert H.load_windows(tmp_path, run.digest) is None


# --- The in-hour shapes' statistics ----------------------------------------------------------


def test_general_compute_noise_has_the_set_standard_deviation():
    s = _S(n_windows=1, noise_share=0.02)
    (w,) = H.generate_windows(_spec("flat"), s, snapshots=_NOON).windows
    assert w.it_mw.std() == pytest.approx(0.02 * IT_MW, rel=0.2)


def test_inference_bursts_fluctuate_as_the_arrival_rate_sets():
    # Shot noise of rectangular bursts of size a, exponential length of mean m,
    # arriving at rate λ: the stationary standard deviation is a·√(λ m).
    s = _S(n_windows=1)
    (w,) = H.generate_windows(_spec("inference"), s, snapshots=_NOON).windows
    want = s.burst_share * IT_MW * np.sqrt(s.burst_rate_per_s * s.burst_mean_s)
    assert w.it_mw.std() == pytest.approx(want, rel=0.15)


def test_large_bursts_are_clipped_to_half_the_training_swing_either_side():
    s = _S(n_windows=1, burst_share=0.3, burst_rate_per_s=5.0)
    a, mix = AiWorkloadSpec(), WorkloadMixSpec()
    t = np.arange(s.samples_per_hour) * s.resolution_s
    share = H.hires_utilisation(
        "inference",
        t,
        hod=12,
        hour=H.TrainingHour(),
        w=a,
        mix=mix,
        s=s,
        rng=np.random.default_rng(0),
    )
    half = 0.5 * (a.full_share - a.idle_share)
    assert np.ptp(share) == pytest.approx(2 * half)


def test_no_checkpoint_duration_means_no_drop():
    spec, (w,) = _windows(
        "ai_training", _S(n_windows=1), _NOON, checkpoint_duration_s=0.0
    )
    a = spec.ai_workload
    assert (
        w.it_mw.min() >= IT_MW * (a.full_share - a.oscillation_amplitude_share) - 0.05
    )


def test_a_mixed_peak_note_names_its_own_training_share():
    spec = _spec("mixed").model_copy(
        update={"workload_mix": WorkloadMixSpec(training_share=0.7)}
    )
    assert (
        "the training part (0.7 of the load)" in P.dynamic_envelope(spec)["peak_note"]
    )


def _training_level(**workload):
    """One running hour of the training share with no oscillation, at 0.1 s."""
    w = AiWorkloadSpec(oscillation_amplitude_share=0.0, **workload)
    t = np.arange(36000) * 0.1
    return w, W.training_hires(t, w, W.TrainingHour(), np.random.default_rng(0))


def test_checkpoint_drops_hold_idle_between_two_ramps():
    # Two whole cycles in the hour: the mean is exact whatever the phase.
    w, level = _training_level(ramp_s=5.0, checkpoint_duration_s=60.0)
    swing = w.full_share - w.idle_share
    assert level.mean() == pytest.approx(w.full_share - swing * 65.0 / 1800.0, rel=1e-4)
    assert (level <= w.idle_share + 1e-12).sum() * 0.1 == pytest.approx(120.0, abs=1.0)


def test_drops_longer_than_the_interval_overlap_the_next_cycle():
    # A 105 s drop every 100 s: the next drop starts before the last has
    # recovered, so the level never climbs back to full.
    w, level = _training_level(
        ramp_s=10.0, checkpoint_duration_s=85.0, checkpoint_interval_s=100.0
    )
    swing = w.full_share - w.idle_share
    # The falling ramp meets the previous drop's rising tail 2.5 s in, at
    # idle + 0.75 of the swing; without the overlap it would reach full.
    assert level.max() == pytest.approx(w.idle_share + 0.75 * swing, abs=0.01)
    assert level.min() == pytest.approx(w.idle_share)


@pytest.mark.parametrize(
    "field, value",
    [
        ("burst_rate_per_s", 0.0),
        ("burst_mean_s", 0.0),
        ("noise_corr_s", 0.0),
        ("n_windows", 25),
    ],
)
def test_settings_refuse_each_boundary_by_name(field, value):
    with pytest.raises(ValidationError, match=field):
        _S(**{field: value})


def test_an_interrupted_store_leaves_the_previous_run_whole(tmp_path, monkeypatch):
    a = _run("flat", _S(n_windows=2, seed=1))
    b = _run("flat", _S(n_windows=2, seed=2))
    H.store_windows(tmp_path, a)

    def fail(path, text):
        raise OSError("disk full")

    monkeypatch.setattr(H, "atomic_write_text", fail)
    with pytest.raises(OSError):
        H.store_windows(tmp_path, b)
    _, back = H.load_windows(tmp_path, a.digest)
    for x, y in zip(a.windows, back):
        np.testing.assert_array_equal(x.it_mw, y.it_mw)
    assert H.load_windows(tmp_path, b.digest) is None


def test_the_cooling_model_is_part_of_the_inputs():
    spec, s = _spec("flat"), _S(n_windows=1)
    default = H.generate_windows(spec, s, snapshots=_week())
    assert default.cooling == "first_order_lag(tau_s=120.0)"
    assert default.digest == H.inputs_digest(spec, s, snapshots=_week())

    def plant(heat, dt):
        return heat

    other = H.generate_windows(spec, s, snapshots=_week(), cooling=plant)
    assert other.cooling.endswith("plant")
    assert other.digest != default.digest
    slower = H.first_order_lag(240.0)
    assert H.cooling_identity(slower) == "first_order_lag(tau_s=240.0)"
    assert H.inputs_digest(
        spec, s, snapshots=_week(), cooling=H.cooling_identity(slower)
    ) != (default.digest)


def test_the_manifest_records_the_cooling_model(tmp_path):
    run = _run("flat", _S(n_windows=1))
    H.store_windows(tmp_path, run)
    manifest, _ = H.load_windows(tmp_path, run.digest)
    assert manifest["cooling"] == "first_order_lag(tau_s=120.0)"
    assert all(len(r["sha256"]) == 64 for r in manifest["windows"])
