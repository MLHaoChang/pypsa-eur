"""DC chain 07: the load-side BESS smoothing controller (services.solver.load_smoothing)."""

from __future__ import annotations

import math
from datetime import date

import numpy as np
import pandas as pd
import pytest
from pydantic import ValidationError

from models.dc_hires_spec import HiresLoadSettings
from models.flex_archetypes import AiWorkloadSpec, DataCentreLoadSpec, DcPhase
from models.load_smoothing import SmoothingSettings
from services import dc_hires_load as H
from services import dc_load_profile as P
from services.dc_hires_load import HiresWindow
from services.solver import load_smoothing as L

DT = 0.1
N = 36_000  # one hour at 100 ms


def _settings(**kw) -> SmoothingSettings:
    return SmoothingSettings(**{"cutoff_hz": 2.0, "recovery_s": 3600.0, **kw})


def _run(load, **kw):
    s = kw.pop("settings", None) or _settings()
    return L.smooth(
        np.asarray(load, float),
        DT,
        s,
        ramp_mw_per_min=kw.pop("ramp", 60.0),
        cutoff_hz=s.cutoff_hz,
        efficiency_store=kw.pop("eta_ch", 1.0),
        efficiency_dispatch=kw.pop("eta_dis", 1.0),
    )


def _window(load, snapshot="2028-07-18 12:00", hourly=None) -> HiresWindow:
    load = np.asarray(load, float)
    return HiresWindow(
        pd.Timestamp(snapshot),
        "peak",
        DT,
        load,
        np.zeros_like(load),
        0.0,
        float(load.mean()) if hourly is None else hourly,
        (0.0, 600.0),
    )


# -- the controller --------------------------------------------------------------------------------------------


def test_a_step_moves_the_ramp_triangle_energy():
    """S = 10 MW at R = 60 MW/min: the grid ramps over 10 s, the battery gives S^2/(2R) = 10*10/(2*60*60) MWh.
    Tolerance 2 %: the 2 Hz filter lags the step by ~0.08 s and the 3600 s recovery starts charging during
    the 10 s ramp, both small against the triangle."""
    load = np.r_[np.full(100, 50.0), np.full(2000, 60.0)]
    poc, bess, e = _run(load)
    assert poc[-1] == pytest.approx(
        60.0, abs=0.05
    )  # recovery holds it a little above while it recharges
    assert -e.min() == pytest.approx(100.0 / 7200.0, rel=0.02)
    assert bess.max() == pytest.approx(
        9.9, rel=1e-9
    )  # the step less the first ramp increment


def test_a_sinusoid_moves_A_T_over_pi():
    """A = 5 MW, T = 60 s, the PoC filter far below 1/T: the battery takes the oscillation, A*T/pi MWh.
    Tolerance 3 %: a first-order filter at 0.0005 Hz still passes ~3 % of a 1/60 Hz tone (|H| = fc/f)."""
    t = np.arange(N) * DT
    load = 50.0 + 5.0 * np.sin(2 * np.pi * t / 60.0)
    poc, bess, e = _run(load, settings=_settings(cutoff_hz=0.0005))
    tail = e[N // 2 :]
    assert tail.max() - tail.min() == pytest.approx(
        5.0 * 60.0 / (math.pi * 3600.0), rel=0.03
    )
    assert np.abs(bess[N // 2 :]).max() == pytest.approx(5.0, rel=0.03)


def test_the_poc_ramp_never_exceeds_the_limit_on_a_hard_trace():
    rng = np.random.default_rng(7)
    load = 50.0 + np.cumsum(
        rng.choice([-8.0, 0.0, 8.0], size=4000, p=[0.05, 0.9, 0.05])
    )
    poc, _, _ = _run(load, ramp=30.0)
    assert np.abs(np.diff(poc)).max() <= 30.0 / 60.0 * DT + 1e-12
    assert (
        np.abs(np.diff(load)).max() == 8.0
    )  # the raw trace is 160x steeper than the limit


def test_poc_plus_battery_is_the_load_in_every_sample():
    load = np.r_[np.full(50, 40.0), np.full(500, 55.0), np.full(500, 35.0)]
    poc, bess, _ = _run(load)
    assert np.array_equal(poc + bess, load)


def test_recovery_returns_the_battery_to_its_start():
    """A held step: the filter alone would leave the battery where the ramp left it; recovery charges it back."""
    load = np.r_[np.full(10, 50.0), np.full(6_000, 60.0)]
    _, _, e_off = _run(load)
    _, _, e_on = _run(load, settings=_settings(recovery_s=60.0))
    assert -e_off.min() == pytest.approx(-e_on.min(), rel=0.05)
    assert abs(e_on[-1]) < 1e-3 * abs(e_on.min())
    assert abs(e_off[-1]) > 0.8 * abs(e_off.min())  # tau 3600 s over 600 s


def test_recovery_charges_a_battery_below_its_start():
    """After a step up the battery sits below its start; recovery pushes the PoC above the load (it charges)."""
    load = np.r_[np.full(10, 50.0), np.full(3000, 60.0)]
    poc, bess, _ = _run(load, settings=_settings(recovery_s=60.0))
    assert poc.max() > 60.0
    assert bess.min() < 0.0


def test_discharge_draws_more_from_the_cells_and_charge_stores_less():
    load = np.r_[np.full(10, 50.0), np.full(100, 60.0)]
    _, bess, e_dis = _run(load, eta_dis=0.5)
    out = bess.clip(0).sum() * DT / 3600.0
    assert e_dis[-1] == pytest.approx(-out / 0.5, rel=1e-12)
    load = np.r_[np.full(10, 60.0), np.full(100, 50.0)]
    _, bess, e_ch = _run(load, eta_ch=0.5)
    taken = -bess.clip(None, 0).sum() * DT / 3600.0
    assert e_ch[-1] == pytest.approx(taken * 0.5, rel=1e-12)


@pytest.mark.parametrize(
    "kw", [{}, {"filter": "band", "band_low_hz": 0.05, "band_high_hz": 2.0}]
)
def test_a_flat_load_moves_nothing(kw):
    """Both filters start in steady state at L(0): no start transient, b = 0 and PoC = L throughout."""
    poc, bess, e = _run(np.full(500, 42.0), settings=_settings(**kw))
    assert (
        np.abs(poc - 42.0).max() < 1e-9
        and np.abs(bess).max() < 1e-9
        and np.abs(e).max() < 1e-12
    )


def test_the_band_filter_passes_slow_change_to_the_grid():
    """A slow ramp (below the band) reaches the PoC; a tone at the band centre, sqrt(0.05 x 2) Hz, stays in the battery."""
    t = np.arange(N // 4) * DT
    slow = 50.0 + 10.0 * np.minimum(t / (t[-1] / 2), 1.0)  # ramps, then holds
    tone = 3.0 * np.sin(2 * np.pi * t * math.sqrt(0.1))
    s = _settings(filter="band", band_low_hz=0.05, band_high_hz=2.0)
    poc, bess, _ = _run(slow + tone, settings=s, ramp=600.0)
    assert poc[-100:].mean() == pytest.approx(
        60.0, abs=0.05
    )  # the last 10 s, over whole tone periods
    assert np.abs(bess[len(t) // 2 :]).max() == pytest.approx(3.0, rel=0.02)


@pytest.mark.parametrize("ramp", [None, 0.0, -1.0, float("nan"), float("inf")])
def test_a_missing_or_bad_ramp_limit_is_refused(ramp):
    with pytest.raises(L.LoadSmoothingError, match="ramp_mw_per_min"):
        _run(np.full(10, 1.0), ramp=ramp)


def test_a_cutoff_at_nyquist_is_refused():
    with pytest.raises(L.LoadSmoothingError, match="cutoff_hz 5 Hz is at or above"):
        _run(np.full(10, 1.0), settings=_settings(cutoff_hz=5.0))
    with pytest.raises(L.LoadSmoothingError, match="band_high_hz"):
        _run(np.full(10, 1.0), settings=_settings(filter="band", band_high_hz=6.0))


def test_a_bad_load_is_refused():
    with pytest.raises(L.LoadSmoothingError, match="load"):
        _run([1.0, float("nan"), 2.0])
    with pytest.raises(L.LoadSmoothingError, match="load"):
        _run([1.0])


@pytest.mark.parametrize(
    "kw",
    [
        {"cutoff_hz": 0.0},
        {"cutoff_hz": float("nan")},
        {"recovery_s": 0.0},
        {"efficiency_store": 0.0},
        {"efficiency_dispatch": 1.5},
        {"band_low_hz": 2.0, "band_high_hz": 1.0},
        {"soc_min_pu": 0.9, "soc_max_pu": 0.5},
        {"filter": "highpass"},
        {"unknown": 1},
        {"soc_min_pu": 0.2},
    ],
)
def test_settings_are_bounded(kw):
    with pytest.raises(ValidationError):
        SmoothingSettings(**kw)


# -- runs, requirements and reconciliation ----------------------------------------------------------------------


def test_the_cutoff_defaults_to_the_control_settings_sheet():
    env = {
        "phases": [
            {"swing_mw": 10.0, "oscillation": {"amplitude_mw": 1.0, "period_s": 2.0}}
        ]
    }
    # f_ramp = (60/60) / (2 pi 10) = 0.0159 Hz < f_osc = 0.5 Hz
    assert L.default_cutoff_hz(env, 60.0) == pytest.approx(
        1.0 / (20.0 * math.pi), rel=1e-12
    )
    run = L.smooth_windows(
        [_window(np.full(10, 5.0))],
        SmoothingSettings(),
        ramp_mw_per_min=60.0,
        envelope=env,
    )
    assert run.cutoff_hz == pytest.approx(1.0 / (20.0 * math.pi), rel=1e-12)
    assert any("from the envelope" in n for n in run.notes)
    with pytest.raises(L.LoadSmoothingError, match="cutoff_hz"):
        L.smooth_windows(
            [_window(np.full(10, 5.0))], SmoothingSettings(), ramp_mw_per_min=60.0
        )


def test_efficiencies_come_from_settings_then_unit_then_default():
    w = [_window(np.full(10, 5.0))]
    assert (lambda r: (r.efficiency_store, r.efficiency_dispatch))(
        L.smooth_windows(w, _settings(), ramp_mw_per_min=60.0)
    ) == (0.95, 0.95)
    r = L.smooth_windows(
        w, _settings(), ramp_mw_per_min=60.0, unit_efficiency=(0.9, 0.8)
    )
    assert (r.efficiency_store, r.efficiency_dispatch) == (0.9, 0.8)
    r = L.smooth_windows(
        w,
        _settings(efficiency_store=0.7),
        ramp_mw_per_min=60.0,
        unit_efficiency=(0.9, 0.8),
    )
    assert (r.efficiency_store, r.efficiency_dispatch) == (0.7, 0.8)


def test_the_soc_window_comes_from_settings_then_unit_then_assumed():
    w = [_window(np.full(10, 5.0))]
    r = L.smooth_windows(w, _settings(), ramp_mw_per_min=60.0)
    assert (r.soc_band, r.soc_source) == ((0.1, 0.9), "assumed (generic engineering)")
    assert any("SOC window assumed 0.1-0.9" in n for n in r.notes)
    rows = {x["id"]: x for x in L.requirements(r)}
    assert (rows["soc_min_pu"]["source"], rows["soc_max_pu"]["value"]) == (
        "assumed",
        0.9,
    )
    r = L.smooth_windows(
        w, _settings(), ramp_mw_per_min=60.0, unit_soc_band=(0.2, 0.95)
    )
    assert (r.soc_band, r.soc_source) == (
        (0.2, 0.95),
        "the load-side unit's e_min/e_max",
    )
    assert {x["id"]: x["source"] for x in L.requirements(r)}["soc_min_pu"] == "input"
    r = L.smooth_windows(
        w,
        _settings(soc_min_pu=0.3, soc_max_pu=0.7),
        ramp_mw_per_min=60.0,
        unit_soc_band=(0.2, 0.95),
    )
    assert (r.soc_band, r.soc_source) == ((0.3, 0.7), "settings")
    with pytest.raises(L.LoadSmoothingError, match="unit_soc_band"):
        L.smooth_windows(w, _settings(), ramp_mw_per_min=60.0, unit_soc_band=(0.9, 0.2))


def test_nameplate_is_usable_over_the_unit_band():
    load = np.r_[np.full(100, 50.0), np.full(2000, 60.0)]
    r = L.smooth_windows(
        [_window(load)], _settings(), ramp_mw_per_min=60.0, unit_soc_band=(0.0, 0.5)
    )
    rows = L.requirements(r)
    assert L.value(rows, "nameplate_mwh") == pytest.approx(
        L.value(rows, "energy_mwh") / 0.5, rel=1e-12
    )


def test_a_bad_unit_efficiency_is_refused_not_replaced():
    w = [_window(np.full(10, 5.0))]
    for bad in ((0.0, 0.9), (0.9, float("nan")), (1.2, 0.9)):
        with pytest.raises(L.LoadSmoothingError, match="unit_efficiency"):
            L.smooth_windows(w, _settings(), ramp_mw_per_min=60.0, unit_efficiency=bad)


def test_the_soc_trajectory_stays_inside_the_band_it_was_sized_into():
    load = np.r_[np.full(100, 50.0), np.full(2000, 60.0), np.full(2000, 45.0)]
    run = L.smooth_windows(
        [_window(load)], _settings(), ramp_mw_per_min=60.0, unit_soc_band=(0.2, 0.8)
    )
    rows = L.requirements(run)
    soc = run.windows[0].soc_pu(
        L.value(rows, "soc_setpoint_pu"), L.value(rows, "nameplate_mwh")
    )
    assert soc[0] == L.value(rows, "soc_setpoint_pu")
    assert soc.min() == pytest.approx(0.2, abs=1e-12) and soc.max() == pytest.approx(
        0.8, abs=1e-12
    )
    assert np.all(run.windows[0].soc_pu(0.5, 0.0) == 0.5)


def test_no_windows_is_refused():
    with pytest.raises(L.LoadSmoothingError, match="no event windows"):
        L.smooth_windows([], _settings(), ramp_mw_per_min=60.0)


def _step_run(eta=1.0):
    load = np.r_[np.full(100, 50.0), np.full(2000, 60.0), np.full(2000, 50.0)]
    return L.smooth_windows(
        [_window(load)],
        _settings(efficiency_store=eta, efficiency_dispatch=eta),
        ramp_mw_per_min=60.0,
    )


def test_requirements_read_the_windows():
    run = _step_run()
    rows = L.requirements(run, active_hours=1000)
    w = run.windows[0]
    up, down = w.energy_mwh.max(), -w.energy_mwh.min()
    assert L.value(rows, "power_mw") == pytest.approx(10.0, rel=0.01)
    assert L.value(rows, "energy_mwh") == pytest.approx(up + down, rel=1e-12)
    assert L.value(rows, "energy_mwh") == pytest.approx(
        100.0 / 7200.0, rel=0.06
    )  # up the step, back down it
    assert L.value(rows, "nameplate_mwh") == pytest.approx((up + down) / 0.8, rel=1e-12)
    assert L.value(rows, "c_rate") == pytest.approx(
        L.value(rows, "power_mw") / L.value(rows, "nameplate_mwh")
    )
    assert L.value(rows, "soc_setpoint_pu") == pytest.approx(
        0.1 + down / (up + down) * 0.8, rel=1e-12
    )
    assert L.value(rows, "max_poc_ramp_mw_per_min") == pytest.approx(60.0, rel=1e-9)
    hour = len(w.bess_mw) * DT / 3600.0
    per_hour = w.bess_mw.clip(0).sum() * DT / 3600.0 / hour
    assert L.value(rows, "equivalent_cycles_per_year") == pytest.approx(
        per_hour * 1000 / L.value(rows, "nameplate_mwh"), rel=1e-12
    )
    assert L.value(L.requirements(run), "equivalent_cycles_per_year") is None
    assert [r["id"] for r in rows] == [
        "power_mw",
        "energy_mwh",
        "nameplate_mwh",
        "c_rate",
        "soc_min_pu",
        "soc_setpoint_pu",
        "soc_max_pu",
        "equivalent_cycles_per_year",
        "max_poc_ramp_mw_per_min",
    ]


def test_cycles_count_cell_throughput_through_the_discharge_efficiency():
    lossless = L.value(
        L.requirements(_step_run(1.0), active_hours=100), "equivalent_cycles_per_year"
    )
    lossy = _step_run(0.5)
    rows = L.requirements(lossy, active_hours=100)
    w = lossy.windows[0]
    per_hour = (
        w.bess_mw.clip(0).sum() * DT / 3600.0 / 0.5 / (len(w.bess_mw) * DT / 3600.0)
    )
    assert L.value(rows, "equivalent_cycles_per_year") == pytest.approx(
        per_hour * 100 / L.value(rows, "nameplate_mwh"), rel=1e-12
    )
    assert lossless > 0


ENV = {
    "phases": [{"swing_mw": 10.0}]
}  # S = 10, no checkpoint, no oscillation: floors 10 MW, 2 x 100/7200 MWh


def test_reconcile_meets_the_power_floor_and_explains_the_energy_gap():
    rows = L.requirements(_step_run())
    rec = {r["id"]: r for r in L.reconcile(rows, ENV, 60.0)}
    assert rec["power_mw"]["floor"] == 10.0
    assert rec["energy_mwh"]["floor"] == pytest.approx(200.0 / 7200.0, rel=1e-12)
    assert rec["energy_mwh"]["status"] == "below floor"
    assert (
        rec["energy_mwh"]["used"] == rec["energy_mwh"]["floor"]
    )  # a simulation below never lowers the floor
    assert "coincide" in rec["energy_mwh"]["reason"]
    assert rec["energy_mwh"]["delta"] == pytest.approx(
        rec["energy_mwh"]["simulated"] - rec["energy_mwh"]["floor"], rel=1e-12
    )


def test_reconcile_above_and_at_the_floor():
    rows = [
        {"id": "power_mw", "value": 12.0},
        {"id": "energy_mwh", "value": 200.0 / 7200.0},
    ]
    rec = {r["id"]: r for r in L.reconcile(rows, ENV, 60.0)}
    assert (
        rec["power_mw"]["status"],
        rec["power_mw"]["delta"],
        rec["power_mw"]["used"],
    ) == ("meets floor", 2.0, 12.0)
    assert "lags" in rec["power_mw"]["reason"]
    assert (rec["energy_mwh"]["status"], rec["energy_mwh"]["reason"]) == (
        "meets floor",
        "",
    )
    rows = [{"id": "power_mw", "value": 9.0}, {"id": "energy_mwh", "value": 0.0}]
    assert {r["id"]: r["status"] for r in L.reconcile(rows, ENV, 60.0)}[
        "power_mw"
    ] == "below floor"


# -- hourly series and export -----------------------------------------------------------------------------------


def _hourly(windows_at=("2028-07-18 12:00",), load=None):
    idx = pd.date_range("2028-07-18 10:00", periods=4, freq="h")
    return pd.Series([30.0, 31.0, 50.0, 33.0] if load is None else load, index=idx)


def test_the_hourly_schedule_is_the_window_mean_and_zero_elsewhere():
    rng = np.random.default_rng(3)
    load = 50.0 + rng.normal(0, 2.0, 3600)
    load += 50.0 - load.mean()
    run = L.smooth_windows(
        [_window(load, hourly=50.0)], _settings(), ramp_mw_per_min=6.0
    )
    frame = L.hourly_schedule(run, _hourly())
    s = run.windows[0].bess_mw.mean()
    assert frame["bess_mw"].tolist() == [0.0, 0.0, s, 0.0]
    assert (frame["poc_mw"] + frame["bess_mw"] == frame["load_mw"]).all()
    assert run.windows[0].poc_mw.mean() == pytest.approx(50.0 - s, rel=1e-9)


def test_a_window_off_its_hour_mean_is_refused():
    load = np.r_[np.full(10, 50.0), np.full(10, 50.6)]  # mean 50.3, 0.6 % above 50
    run = L.smooth_windows(
        [_window(load, hourly=50.0)], _settings(), ramp_mw_per_min=6.0
    )
    with pytest.raises(L.LoadSmoothingError, match="not energy consistent"):
        L.hourly_schedule(run, _hourly())
    load = np.r_[np.full(10, 50.0), np.full(10, 50.4)]  # 0.4 %: inside 06's tolerance
    run = L.smooth_windows(
        [_window(load, hourly=50.0)], _settings(), ramp_mw_per_min=6.0
    )
    assert (
        L.hourly_schedule(run, _hourly())["poc_mw"].iloc[2]
        == 50.0 - run.windows[0].schedule_mw
    )


def test_a_stale_window_is_refused():
    run = L.smooth_windows(
        [_window(np.full(10, 49.0))], _settings(), ramp_mw_per_min=6.0
    )
    with pytest.raises(L.LoadSmoothingError, match="stale"):
        L.hourly_schedule(run, _hourly())
    run = L.smooth_windows(
        [_window(np.full(10, 50.0), snapshot="2029-01-01")],
        _settings(),
        ramp_mw_per_min=6.0,
    )
    with pytest.raises(L.LoadSmoothingError, match="not a snapshot"):
        L.hourly_schedule(run, _hourly())


def test_the_schedule_is_exported_as_csv(tmp_path):
    run = L.smooth_windows(
        [_window(np.r_[np.full(10, 40.0), np.full(10, 60.0)], hourly=50.0)],
        _settings(),
        ramp_mw_per_min=60.0,
    )
    frame = L.hourly_schedule(run, _hourly())
    path = L.write_schedule(tmp_path / "schedule.csv", frame)
    back = pd.read_csv(path, index_col="snapshot", parse_dates=True)
    assert list(back.columns) == ["load_mw", "bess_mw", "poc_mw"]
    assert np.allclose(back.to_numpy(), frame.to_numpy(), atol=1e-6)
    sub = pd.read_csv(
        pd.io.common.StringIO(L.window_csv(run.windows[0], L.requirements(run)))
    )
    assert list(sub.columns) == [
        "time_s",
        "load_mw",
        "poc_mw",
        "bess_mw",
        "energy_mwh",
        "soc_pu",
    ]
    assert len(sub) == 20 and sub["time_s"].iloc[-1] == pytest.approx(1.9)


# -- the 06 windows ---------------------------------------------------------------------------------------------


def _spec(kind) -> DataCentreLoadSpec:
    return DataCentreLoadSpec(
        phases=[DcPhase(cod=date(2028, 1, 1), it_mw=40.0)],
        utilisation=kind,
        pue_at_design=1.25,
        pue_temperature_slope_per_k=0.03,
        pue_design_temp_c=12.0,
        redundancy="N+1",
        critical_share=0.8,
        curtailable_share=0.1,
        ai_workload=AiWorkloadSpec(),
    )


@pytest.mark.parametrize("kind", ["ai_training", "mixed", "inference", "flat"])
def test_the_poc_ramp_stays_below_the_limit_in_every_window(kind):
    spec = _spec(kind)
    week = pd.date_range("2028-07-17", periods=168, freq="h")
    hires = H.generate_windows(
        spec, HiresLoadSettings(seed=11, n_windows=3, resolution_s=0.1), snapshots=week
    )
    env = P.dynamic_envelope(spec)
    limit = 2.0  # MW/min, far below the load's own ramp
    run = L.smooth_windows(
        hires.windows, SmoothingSettings(), ramp_mw_per_min=limit, envelope=env
    )
    assert len(run.windows) == 3
    for w in run.windows:
        assert np.abs(np.diff(w.poc_mw)).max() <= limit / 60.0 * w.resolution_s * (
            1 + 1e-12
        )
        assert np.allclose(w.poc_mw + w.bess_mw, w.load_mw, rtol=0, atol=1e-9)
    rows = L.requirements(run, active_hours=4000)
    assert L.value(rows, "max_poc_ramp_mw_per_min") <= limit * (1 + 1e-9)
    if kind == "ai_training":
        assert max(w.max_load_ramp_mw_per_min for w in run.windows) > 10 * limit
        assert L.value(rows, "power_mw") > 0 and L.value(rows, "energy_mwh") > 0
    load = pd.Series(
        {w.snapshot: w.hourly_mw for w in run.windows}
    ).sort_index()  # each window's own hour
    frame = L.hourly_schedule(run, load)
    assert (frame["poc_mw"] + frame["bess_mw"] == frame["load_mw"]).all()
    rec = L.reconcile(rows, env, limit)
    assert all(r["status"] == "meets floor" or r["reason"] for r in rec)


# -- guards and notes (mutant kills) ----------------------------------------------------------------------------


@pytest.mark.parametrize("dt", [0.0, -0.1, float("nan"), float("inf")])
def test_a_bad_resolution_is_refused(dt):
    with pytest.raises(L.LoadSmoothingError, match="resolution_s"):
        L.smooth(
            np.full(10, 1.0),
            dt,
            _settings(),
            ramp_mw_per_min=60.0,
            cutoff_hz=0.01,
            efficiency_store=1.0,
            efficiency_dispatch=1.0,
        )


def test_a_two_dimensional_load_is_refused_and_a_list_is_read():
    with pytest.raises(L.LoadSmoothingError, match="load"):
        L.smooth(
            np.full((3, 2), 1.0),
            DT,
            _settings(),
            ramp_mw_per_min=60.0,
            cutoff_hz=2.0,
            efficiency_store=1.0,
            efficiency_dispatch=1.0,
        )
    poc, _, _ = L.smooth(
        [5, 5],
        DT,
        _settings(),
        ramp_mw_per_min=60.0,
        cutoff_hz=2.0,
        efficiency_store=1.0,
        efficiency_dispatch=1.0,
    )
    assert poc.tolist() == [5.0, 5.0]


def test_notes_name_only_what_was_assumed():
    w = [_window(np.full(10, 5.0))]
    env = {"phases": [{"swing_mw": 10.0}]}
    full = L.smooth_windows(w, SmoothingSettings(), ramp_mw_per_min=60.0, envelope=env)
    assert len(full.notes) == 3 and full.soc_assumed
    given = L.smooth_windows(
        w,
        _settings(
            efficiency_store=0.9,
            efficiency_dispatch=0.9,
            soc_min_pu=0.1,
            soc_max_pu=0.9,
        ),
        ramp_mw_per_min=60.0,
        envelope=env,
    )
    assert given.notes == [] and not given.soc_assumed
    one = L.smooth_windows(w, _settings(efficiency_store=0.9), ramp_mw_per_min=60.0)
    assert not any("efficiencies assumed" in n for n in one.notes)
    unit = L.smooth_windows(
        w, _settings(), ramp_mw_per_min=60.0, unit_efficiency=(0.9, 0.9)
    )
    assert not any("efficiencies assumed" in n for n in unit.notes)
    band = L.smooth_windows(
        w, SmoothingSettings(filter="band"), ramp_mw_per_min=60.0, envelope=env
    )
    assert band.cutoff_hz is None and not any("cut-off" in n for n in band.notes)


@pytest.mark.parametrize(
    "band",
    [(0.2, 0.2), (float("nan"), 0.5), (0.1, float("nan")), (-0.1, 0.5), (0.1, 1.1)],
)
def test_a_bad_unit_soc_band_is_refused(band):
    with pytest.raises(L.LoadSmoothingError, match="unit_soc_band"):
        L.smooth_windows(
            [_window(np.full(10, 5.0))],
            _settings(),
            ramp_mw_per_min=60.0,
            unit_soc_band=band,
        )


def test_the_edges_of_the_unit_ranges_are_accepted():
    r = L.smooth_windows(
        [_window(np.full(10, 5.0))],
        _settings(),
        ramp_mw_per_min=60.0,
        unit_efficiency=(1.0, 1.0),
        unit_soc_band=(0.0, 1.0),
    )
    assert (r.efficiency_store, r.soc_band) == (1.0, (0.0, 1.0))
    with pytest.raises(L.LoadSmoothingError, match="efficiency_store"):
        L.smooth_windows(
            [_window(np.full(10, 5.0))],
            _settings(),
            ramp_mw_per_min=60.0,
            unit_efficiency=(float("inf"), 0.9),
        )


def test_a_flat_load_has_no_cycles_even_with_active_hours():
    run = L.smooth_windows(
        [_window(np.full(10, 5.0))], _settings(), ramp_mw_per_min=60.0
    )
    rows = L.requirements(run, active_hours=1000)
    assert (
        L.value(rows, "nameplate_mwh") == 0.0
        and L.value(rows, "equivalent_cycles_per_year") is None
    )


def test_reconcile_tolerance_edges():
    floor = 200.0 / 7200.0
    near = [
        {"id": "power_mw", "value": 10.0 * (1 - 1e-9)},
        {"id": "energy_mwh", "value": floor * (1 + 1e-9)},
    ]
    rec = {r["id"]: r for r in L.reconcile(near, ENV, 60.0)}
    assert (rec["power_mw"]["status"], rec["power_mw"]["reason"]) == ("meets floor", "")
    assert rec["energy_mwh"]["reason"] == ""
    above = [
        {"id": "power_mw", "value": 10.0},
        {"id": "energy_mwh", "value": 0.03},
    ]  # above a floor below 1
    assert (
        "lags"
        in {r["id"]: r for r in L.reconcile(above, ENV, 60.0)}["energy_mwh"]["reason"]
    )


def test_a_window_at_the_hour_mean_edge_and_a_str_path(tmp_path):
    load = np.r_[
        np.full(10, 50.0), np.full(10, 50.5)
    ]  # mean 50.25: 0.5 % of 50 exactly
    run = L.smooth_windows(
        [_window(load, hourly=50.0)], _settings(), ramp_mw_per_min=6.0
    )
    frame = L.hourly_schedule(run, _hourly())
    path = L.write_schedule(str(tmp_path / "s.csv"), frame)
    assert path.read_text().startswith("snapshot,load_mw,bess_mw,poc_mw")


# -- consecutive windows (GK A NOT OK @6feac40e, item 1) and further kills ---------------------------------------


def _two(second="2028-07-18 13:00", step=10.0):
    a = _window(np.full(1200, 50.0), snapshot="2028-07-18 12:00")
    b = _window(np.full(1200, 50.0 + step), snapshot=second)
    for w in (a, b):  # a whole hour each at 3 s, so the two can join
        w.resolution_s = 3.0
    return a, b


def test_consecutive_windows_carry_the_state_through_the_hour_boundary():
    a, b = _two()
    a.it_mw = np.r_[
        np.full(1170, 50.0), np.full(30, 60.0)
    ]  # the step 90 s before the joint: mid-ramp there
    run = L.smooth_windows([b, a], _settings(cutoff_hz=0.1), ramp_mw_per_min=6.0)
    w1, w2 = run.windows
    assert (w1.snapshot, w2.snapshot) == (a.snapshot, b.snapshot)
    poc = np.concatenate([w1.poc_mw, w2.poc_mw])
    assert (
        np.abs(np.diff(poc)).max() <= 6.0 / 60.0 * 3.0 + 1e-12
    )  # the boundary sample included
    # The joined pair is exactly one unsplit run of the two hours (GK A (46) NOT OK @04d8bb48, ask 1): a reset
    # of PoC or dE at the joint would differ from it.
    st = _settings(cutoff_hz=0.1)
    poc_u, bess_u, e_u = L.smooth(
        np.concatenate([a.facility_mw, b.facility_mw]),
        3.0,
        st,
        ramp_mw_per_min=6.0,
        cutoff_hz=0.1,
        efficiency_store=0.95,
        efficiency_dispatch=0.95,
    )
    assert np.array_equal(poc, poc_u) and np.array_equal(
        np.r_[w1.bess_mw, w2.bess_mw], bess_u
    )
    assert np.array_equal(np.r_[w1.energy_mwh, w2.energy_mwh[1:]], e_u)
    assert (
        w2.energy_mwh[0] < 0.0 and w2.poc_mw[0] < 60.0 - 1e-9
    )  # the joint is mid-ramp, not a restart
    rows = L.requirements(run)
    assert L.value(rows, "energy_mwh") == pytest.approx(
        100.0 / (2 * 6.0 * 60.0), rel=0.05
    )  # S^2/2R
    assert any("run as one series" in n for n in run.notes)


def test_windows_apart_in_time_restart_at_the_setpoint():
    a, b = _two(second="2028-07-18 15:00")
    run = L.smooth_windows([a, b], _settings(cutoff_hz=0.1), ramp_mw_per_min=6.0)
    assert run.windows[1].energy_mwh[0] == 0.0 and run.windows[1].poc_mw[0] == 60.0
    assert any("assumed recovered" in n for n in run.notes)


def test_a_window_shorter_than_its_hour_does_not_join():
    a, b = _two()
    a.it_mw = a.it_mw[:600]
    a.cooling_mw = a.cooling_mw[:600]
    run = L.smooth_windows([a, b], _settings(cutoff_hz=0.1), ramp_mw_per_min=6.0)
    assert run.windows[1].energy_mwh[0] == 0.0 and run.windows[1].poc_mw[0] == 60.0


@pytest.mark.parametrize("case", ["two-hour gap", "mixed resolution"])
def test_a_gap_or_a_resolution_change_restarts(case):
    a, b = _two(
        second="2028-07-18 14:00" if case == "two-hour gap" else "2028-07-18 13:00"
    )
    if case == "mixed resolution":
        b.resolution_s = 1.5
        b.it_mw = np.full(2400, 60.0)
        b.cooling_mw = np.zeros(2400)
    run = L.smooth_windows([a, b], _settings(cutoff_hz=0.1), ramp_mw_per_min=6.0)
    assert run.windows[1].energy_mwh[0] == 0.0 and run.windows[1].poc_mw[0] == 60.0
    assert not any("run as one series" in n for n in run.notes)


def test_two_windows_at_one_hour_are_refused():
    a, _ = _two()
    with pytest.raises(L.LoadSmoothingError, match="two windows at"):
        L.smooth_windows([a, a], _settings(cutoff_hz=0.1), ramp_mw_per_min=6.0)
    run = L.smooth_windows([a], _settings(cutoff_hz=0.1), ramp_mw_per_min=6.0)
    run.windows.append(run.windows[0])
    with pytest.raises(L.LoadSmoothingError, match="second window for the same hour"):
        L.hourly_schedule(run, _hourly(load=[30.0, 31.0, 50.0, 33.0]))


@pytest.mark.parametrize(
    "kind", ["mixed", "inference"]
)  # their seed-11 weeks pick two adjacent hours
def test_real_adjacent_06_windows_hold_the_ramp_across_the_boundary(kind):
    spec = _spec(kind)
    week = pd.date_range("2028-07-17", periods=168, freq="h")
    hires = H.generate_windows(
        spec, HiresLoadSettings(seed=11, n_windows=3, resolution_s=0.2), snapshots=week
    )
    run = L.smooth_windows(
        hires.windows,
        SmoothingSettings(),
        ramp_mw_per_min=2.0,
        envelope=P.dynamic_envelope(spec),
    )
    pairs = [
        (x, y)
        for x, y in zip(run.windows, run.windows[1:])
        if y.snapshot - x.snapshot == pd.Timedelta(hours=1)
    ]
    assert pairs, "the fixture must hold adjacent event hours"
    for x, y in pairs:
        assert abs(y.poc_mw[0] - x.poc_mw[-1]) <= 2.0 / 60.0 * 0.2 * (1 + 1e-9)
        assert y.energy_mwh[0] == x.energy_mwh[-1]


def test_the_band_battery_takes_the_band_with_its_own_sign():
    t = np.arange(N // 4) * DT
    tone = 3.0 * np.sin(2 * np.pi * t * math.sqrt(0.1))
    s = _settings(filter="band", band_low_hz=0.05, band_high_hz=2.0)
    _, bess, _ = _run(50.0 + tone, settings=s, ramp=600.0)
    half = len(t) // 2
    assert (
        np.corrcoef(bess[half:], tone[half:])[0, 1] > 0.99
    )  # discharges when the load is above its mean


def test_the_floor_tolerance_is_float_noise_not_engineering():
    floor = 200.0 / 7200.0
    rows = [
        {"id": "power_mw", "value": 10.0 * (1 - 2e-6)},
        {"id": "energy_mwh", "value": floor * (1 + 2e-6)},
    ]
    rec = {r["id"]: r for r in L.reconcile(rows, ENV, 60.0)}
    assert rec["power_mw"]["status"] == "below floor"
    assert "lags" in rec["energy_mwh"]["reason"]


def test_a_window_one_part_per_million_off_its_hour_is_stale():
    run = L.smooth_windows(
        [_window(np.full(10, 50.0), hourly=50.0 * (1 + 1e-6))],
        _settings(cutoff_hz=0.1),
        ramp_mw_per_min=6.0,
    )
    with pytest.raises(L.LoadSmoothingError, match="stale"):
        L.hourly_schedule(run, _hourly())
