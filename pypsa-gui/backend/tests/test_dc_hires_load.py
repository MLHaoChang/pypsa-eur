"""DC chain 06: the synthetic sub-second DC load (services.dc_hires_load)."""

from __future__ import annotations

import json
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


def _week():
    return pd.date_range("2028-07-17", periods=168, freq="h")


def _windows(kind="ai_training", settings=None, snapshots=None, **workload):
    spec = _spec(kind, **workload)
    s = settings or HiresLoadSettings(n_windows=3)
    return spec, H.generate_windows(
        spec, s, snapshots=_week() if snapshots is None else snapshots
    )


# --- Acceptance: the hourly mean equals the hourly profile within 0.5 % -------------------


@pytest.mark.parametrize("resolution", [0.02, 0.1, 1.0])
@pytest.mark.parametrize("kind", KINDS)
def test_hour_mean_equals_the_hourly_profile(kind, resolution):
    spec, wins = _windows(kind, HiresLoadSettings(resolution_s=resolution, n_windows=3))
    assert len(wins) == 3
    for w in wins:
        assert w.it_mw.size == round(3600 / resolution)
        hourly = P.hourly_profile(spec, pd.DatetimeIndex([w.snapshot]), IT_MW)[0]
        assert w.facility_mw.mean() == pytest.approx(hourly, rel=5e-3)
        assert w.hourly_mw == pytest.approx(hourly, rel=1e-12)
        it, overhead = P.hourly_parts(spec, pd.DatetimeIndex([w.snapshot]), IT_MW)
        assert w.it_mw.mean() == pytest.approx(it[0], rel=1e-9)
        assert w.cooling_mw.mean() + w.aux_mw == pytest.approx(overhead[0], rel=1e-9)


def test_hourly_parts_sum_to_the_hourly_profile():
    spec, snaps = _spec("mixed"), _week()
    it, overhead = P.hourly_parts(spec, snaps, IT_MW, "Europe/Berlin")
    np.testing.assert_allclose(
        it + overhead, P.hourly_profile(spec, snaps, IT_MW, "Europe/Berlin")
    )
    np.testing.assert_allclose(it, IT_MW * P.utilisation(spec, snaps, "Europe/Berlin"))
    assert (overhead > 0).all()


def test_aux_is_a_constant_share_and_cooling_the_rest():
    spec, (w,) = _windows("flat", HiresLoadSettings(n_windows=1, aux_share=0.4))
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
        HiresLoadSettings(n_windows=1),
        one_hour,
        oscillation_period_s=period,
    )
    power = np.abs(np.fft.rfft(w.it_mw - w.it_mw.mean()))
    freq = np.fft.rfftfreq(w.it_mw.size, w.resolution_s)
    assert freq[np.argmax(power)] == pytest.approx(1.0 / period, abs=1.0 / 3600)


def test_an_unresolved_step_period_is_noted():
    _, wins = _windows("ai_training", HiresLoadSettings(resolution_s=1.0, n_windows=1))
    assert wins[0].notes == ["the 2 s step oscillation is not resolved at 1 s"]
    _, wins = _windows(
        "ai_training",
        HiresLoadSettings(resolution_s=0.5, n_windows=1),
        oscillation_period_s=5.0,
    )
    assert wins[0].notes == []
    _, wins = _windows("flat", HiresLoadSettings(resolution_s=1.0, n_windows=1))
    assert wins[0].notes == []


# --- Acceptance: the same seed gives the same series --------------------------------------


@pytest.mark.parametrize("kind", KINDS)
def test_same_seed_same_series_other_seed_another(kind):
    a = _windows(kind, HiresLoadSettings(seed=7, n_windows=2))[1]
    b = _windows(kind, HiresLoadSettings(seed=7, n_windows=2))[1]
    c = _windows(kind, HiresLoadSettings(seed=8, n_windows=2))[1]
    for x, y, z in zip(a, b, c):
        assert x.snapshot == y.snapshot == z.snapshot
        np.testing.assert_array_equal(x.it_mw, y.it_mw)
        np.testing.assert_array_equal(x.cooling_mw, y.cooling_mw)
        assert x.focus_s == y.focus_s
        assert not np.array_equal(x.it_mw, z.it_mw)


def test_a_window_does_not_depend_on_which_others_are_drawn():
    _, few = _windows("inference", HiresLoadSettings(n_windows=1))
    _, many = _windows("inference", HiresLoadSettings(n_windows=4))
    np.testing.assert_array_equal(few[0].it_mw, many[0].it_mw)


# --- Acceptance: the envelope matches the dynamic_envelope limits -------------------------


@pytest.mark.parametrize("resolution", [0.02, 0.1])
@pytest.mark.parametrize("kind", KINDS)
def test_it_load_stays_inside_the_dynamic_envelope(kind, resolution):
    spec, wins = _windows(kind, HiresLoadSettings(resolution_s=resolution, n_windows=3))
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
    spec, wins = _windows(
        "ai_training", HiresLoadSettings(n_windows=6), checkpoint_interval_s=7200
    )
    shifted = [w for w in wins if w.notes]
    assert shifted
    for w in shifted:
        assert w.notes[0].startswith("held to the hourly mean by a ")
        assert w.it_mw.mean() == pytest.approx(
            w.hourly_mw - w.cooling_mw.mean() - w.aux_mw
        )
    assert H._shift_note(0.2, 40.0) == []
    assert H._shift_note(-0.21, 40.0) != []


def test_training_days_hold_for_non_contiguous_snapshots():
    # Two separate stretches, the idle hour (03:00) in neither: the hour after
    # the idle window still starts the job, the hour before it still stops it.
    snaps = pd.DatetimeIndex(
        list(pd.date_range("2028-01-15 00:00", periods=3, freq="h"))
        + list(pd.date_range("2028-07-15 04:00", periods=20, freq="h"))
    )
    _, wins = _windows("ai_training", HiresLoadSettings(n_windows=8), snaps)
    for w in wins:
        if w.event == "job start":
            assert w.snapshot.hour == 4
        if w.event == "job stop":
            assert w.snapshot.hour == 2
    assert {w.event for w in wins} >= {"job start", "job stop"}


def test_training_reaches_the_envelope_swing_rate_and_amplitude():
    spec, (w,) = _windows("ai_training", HiresLoadSettings(n_windows=1))
    env = P.dynamic_envelope(spec)["max"]
    rate = np.abs(np.diff(w.it_mw)) / w.resolution_s
    assert rate.max() == pytest.approx(env["max_dp_dt_mw_per_s"], rel=1e-6)
    # A checkpoint drops the full step to idle: the swing plus the oscillation's peak.
    assert np.ptp(w.it_mw) == pytest.approx(
        env["swing_mw"] + env["oscillation_amplitude_mw"], rel=0.01
    )


def test_job_start_and_stop_ramp_at_the_hour_edges():
    spec, wins = _windows("ai_training", HiresLoadSettings(n_windows=3))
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
    _, (w,) = _windows("ai_training", HiresLoadSettings(n_windows=1))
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
        spec, HiresLoadSettings(n_windows=1), snapshots=_week(), cooling=plant
    )
    _, overhead = P.hourly_parts(spec, pd.DatetimeIndex([w.snapshot]), IT_MW)
    assert seen == [(36000, 0.1)]
    np.testing.assert_allclose(w.cooling_mw, 0.7 * overhead[0])


# --- Event hours and windows ---------------------------------------------------------------


def test_event_hours_peak_first_then_largest_steps():
    total = np.array([1.0, 1.0, 5.0, 5.0, 9.0, 8.0, 8.0])
    # Hours 1–4 all border a step of 4; the higher load goes first.
    assert H.event_hours(total, 4) == [4, 2, 3, 1]
    assert H.event_hours(total, 2, skip=np.array([0, 0, 0, 0, 1, 0, 0], bool)) == [5, 2]


def test_idle_training_hours_are_not_event_windows():
    spec, wins = _windows("ai_training", HiresLoadSettings(n_windows=12))
    idle = P.training_idle(spec, np.array([w.snapshot.hour for w in wins]))
    assert not idle.any()
    assert len({w.snapshot for w in wins}) == 12


@pytest.mark.parametrize("window_s", [60.0, 600.0, 3600.0])
def test_the_event_window_sits_in_the_hour_around_the_worst_step(window_s):
    _, wins = _windows("ai_training", HiresLoadSettings(n_windows=3, window_s=window_s))
    for w in wins:
        lo, hi = w.focus_s
        assert hi - lo == pytest.approx(window_s)
        assert 0 <= lo and hi <= 3600
        i = int(np.argmax(np.abs(w.it_mw[10:] - w.it_mw[:-10])))
        if window_s < 3600:
            assert lo <= (i + 5) * w.resolution_s <= hi


def test_the_largest_phase_sets_the_it_mw():
    spec, (w,) = _windows("flat", HiresLoadSettings(n_windows=1))
    mix = WorkloadMixSpec()
    assert w.it_mw.mean() == pytest.approx(IT_MW * mix.flat_share)


# --- Acceptance: the windows are artefacts, not in the network -----------------------------


def test_windows_are_stored_as_artefacts_beside_an_untouched_network(tmp_path):
    network = tmp_path / "network.nc"
    network.write_bytes(b"netcdf bytes")
    s = HiresLoadSettings(n_windows=3, seed=3)
    _, wins = _windows("mixed", s)
    root = H.store_windows(tmp_path, wins, s)
    assert root == tmp_path / H.HIRES_DIR
    assert sorted(p.name for p in tmp_path.iterdir()) == [H.HIRES_DIR, "network.nc"]
    assert network.read_bytes() == b"netcdf bytes"
    assert sorted(p.name for p in root.iterdir()) == [
        "manifest.json",
        "window-0.npz",
        "window-1.npz",
        "window-2.npz",
    ]
    manifest, back = H.load_windows(tmp_path)
    assert manifest["schema"] == H.HIRES_SCHEMA
    assert manifest["settings"] == s.model_dump(mode="json")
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
    H.store_windows(tmp_path, wins[:1], s)
    assert sorted(p.name for p in root.iterdir()) == ["manifest.json", "window-0.npz"]
    assert len(H.load_windows(tmp_path)[1]) == 1


def test_no_windows_stored_reads_as_none(tmp_path):
    assert H.load_windows(tmp_path) is None


@pytest.mark.parametrize(
    "spoil", ["schema", "not_a_dict", "row", "path", "missing_npz", "bad_npz", "json"]
)
def test_a_stale_or_malformed_artefact_reads_as_none(tmp_path, spoil):
    s = HiresLoadSettings(n_windows=1)
    root = H.store_windows(tmp_path, _windows("flat", s)[1], s)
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
        (root / "window-0.npz").unlink()
    elif spoil == "bad_npz":
        (root / "window-0.npz").write_bytes(b"PK not a zip")
    if spoil == "json":
        (root / H.MANIFEST).write_text("{")
    else:
        (root / H.MANIFEST).write_text(json.dumps(manifest))
    assert H.load_windows(tmp_path) is None


# --- Settings -----------------------------------------------------------------------------


@pytest.mark.parametrize("resolution", [0.02, 0.05, 0.1, 0.25, 1.0])
def test_resolutions_from_20_ms_to_1_s(resolution):
    assert HiresLoadSettings(resolution_s=resolution).samples_per_hour == round(
        3600 / resolution
    )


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
    ],
)
def test_settings_refuse_out_of_range(bad):
    with pytest.raises(ValidationError):
        HiresLoadSettings(**bad)


def test_default_resolution_is_100_ms():
    assert HiresLoadSettings().resolution_s == 0.1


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
