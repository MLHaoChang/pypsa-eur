"""DC 13 S2a (GK A S2-2, S2-4): with the cooling plant on, every peak or
per-hour facility reader takes the plant's hourly series with no storage
dispatch, never the PUE at design or the annual PUE, and an unreadable plant
is a named refusal (``CoolingPlantUnreadable``), never that fallback.

``HOT`` makes the afternoon plant PUE (1.03 × (1 + 1 ÷ 1.5) = 1.7167, at the
COP floor) well above the annual plant PUE (about 1.38) and the PUE at design
(1.3, flat: no temperature slope), so reading either changes each literal."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from models.dc_hires_spec import HiresLoadSettings
from project_templates import eh_templates as T
from services import dc_cooling_plant as P
from services import dc_hires_load as H
from services import dc_load_profile as L

SINGLE = "eh_datacenter"
HOT = {
    "ambient_annual_mean_c": 25.0,
    "ambient_seasonal_amplitude_k": 10.0,
    "ambient_diurnal_amplitude_k": 6.0,
    "pue_temperature_slope_per_k": 0.0,
    "cooling": {
        "cop_design": 6.0,
        "cop_design_temp_c": 22.0,
        "cop_slope_per_k": 0.5,
        "cop_min": 1.5,
    },
}
#: The plant's peak hourly PUE: (1 + UPS 0.03) × (1 + 1 ÷ COP floor 1.5).
PEAK_PUE = 1.03 * (1.0 + 1.0 / 1.5)
#: The single-year campus's IT MW.
IT_MW = 36.0


def _spec(**body):
    return T.dc_load_spec(SINGLE, {**HOT, **body})


def _annual(spec) -> float:
    it, fac = P.no_storage_parts(spec, 0, L._basis_snapshots(spec), IT_MW)
    return float(fac.sum() / it.sum())


def test_the_hot_plant_sets_apart_the_three_pues():
    spec = _spec()
    assert spec.pue_at_design == 1.3 and spec.phases[0].it_mw == IT_MW
    assert PEAK_PUE - _annual(spec) > 0.3 and PEAK_PUE - spec.pue_at_design > 0.4


def _unreadable(monkeypatch):
    """An ambient the plant cannot read (NaN in every hour)."""
    monkeypatch.setattr(
        P, "ambient_c", lambda spec, snaps, tz=None: np.full(len(snaps), np.nan)
    )


# ── dc_load_profile.ambient_basis (the ambient card) ─────────────────────────


def test_ambient_basis_peaks_come_from_the_plant():
    spec = _spec()
    basis = L.ambient_basis(spec, L._basis_snapshots(spec), None)
    assert basis["peak_pue"] == pytest.approx(1.7166666667, abs=1e-9)
    assert basis["peak_pue"] == pytest.approx(PEAK_PUE, abs=1e-12)
    # IT 36 MW × full 0.9 × 1.7167 at the hottest training hour.
    assert basis["peak_facility_mw"] == pytest.approx(57.371, abs=1e-9)
    off = L.ambient_basis(_spec(cooling=None), L._basis_snapshots(spec), None)
    assert off["peak_pue"] == 1.3


def test_ambient_basis_refuses_an_unreadable_plant(monkeypatch):
    spec = _spec()
    _unreadable(monkeypatch)
    with pytest.raises(P.CoolingPlantUnreadable) as exc:
        L.ambient_basis(spec, L._basis_snapshots(spec), None)
    assert exc.value.field == "dc_load.cooling"


# ── dc_hires_load (generate_windows, inputs_digest) ──────────────────────────


def test_hires_peak_window_is_the_plants_facility_peak():
    spec = _spec()
    run = H.generate_windows(spec, HiresLoadSettings(n_windows=1, seed=1))
    (peak,) = run.windows
    assert peak.event == "peak hour"
    assert peak.hourly_mw == pytest.approx(57.371, abs=1e-9)
    snaps = L._basis_snapshots(spec)
    it, fac = P.no_storage_parts(spec, 0, snaps, IT_MW)
    assert peak.snapshot == snaps[int(np.argmax(fac))]
    # The PUE-at-design reading would put the same hour at IT × 1.3.
    assert peak.hourly_mw - float(it.max()) * 1.3 > 10.0


def test_hires_refuses_an_unreadable_plant(monkeypatch):
    spec = _spec()
    _unreadable(monkeypatch)
    with pytest.raises(P.CoolingPlantUnreadable):
        H.generate_windows(spec, HiresLoadSettings(n_windows=1, seed=1))
    with pytest.raises(P.CoolingPlantUnreadable):
        H.inputs_digest(spec, HiresLoadSettings(n_windows=1, seed=1))


def test_hires_digest_reads_the_plant_series(monkeypatch):
    spec = _spec()
    s = HiresLoadSettings(n_windows=1, seed=1)
    before = H.inputs_digest(spec, s)
    real = P.no_storage_parts

    def hotter(*a, **k):
        it, fac = real(*a, **k)
        return it, fac * 1.01

    monkeypatch.setattr(P, "no_storage_parts", hotter)
    assert H.inputs_digest(spec, s) != before


# ── grid_readiness._in_hour_step ─────────────────────────────────────────────


def _step(tmp_path, body):
    from services.adequacy import grid_readiness as G
    from tests.test_grid_readiness import _project

    d, n = _project(tmp_path, SINGLE, dc_load={**HOT, **body})
    return G, d, n, G._in_hour_step(G._Inputs(d, n, None, None, None, None), "2030")


def test_the_in_hour_step_takes_the_plants_peak_pue(tmp_path):
    from services.dc_load_profile import training_utilisation, workload

    G, d, n, (mw, words) = _step(tmp_path, {})
    w = workload(_spec())
    swing = IT_MW * (w.full_share - training_utilisation(w))
    assert swing == pytest.approx(0.78, abs=1e-9)
    # 0.78 MW × 1.7167; at the PUE at design it would be 1.014 MW.
    assert mw == pytest.approx(1.339, abs=1e-9)
    assert "peak hourly PUE 1.72" in words


def test_the_in_hour_step_without_the_plant_keeps_the_pue_at_design(tmp_path):
    _, _, _, (mw, words) = _step(tmp_path, {"cooling": None})
    assert mw == pytest.approx(1.014, abs=1e-9) and "cooling plant" not in words


def test_the_in_hour_step_refuses_an_unreadable_plant(tmp_path, monkeypatch):
    from services.adequacy import grid_readiness as G
    from services.adequacy import site_peak as SP
    from tests.test_grid_readiness import PROFILE, _project

    d, n = _project(tmp_path, SINGLE, dc_load=HOT)
    _unreadable(monkeypatch)
    with pytest.raises(P.CoolingPlantUnreadable):
        G._in_hour_step(G._Inputs(d, n, None, None, None, None), "2030")
    # The scorecard does not fall back: a period with headroom is unknown.
    (row,) = SP.peak_check(n, T.ISLAND_CONFIG[SINGLE])
    assert row["headroom_mw"] > 0
    (peak,) = [
        r
        for r in G.grid_readiness(d, n, PROFILE)["rows"]
        if r["id"].startswith("energization_peak")
    ]
    assert peak["verdict"] == "unknown"
    assert "in-hour step is not known" in peak["note"]


# ── dc_energization_timeline (verified: the Loads carry the plant) ───────────


def test_the_timeline_demand_carries_the_plants_electricity():
    from services import dc_energization_timeline as E

    spec = _spec()
    n = T.BUILDERS[SINGLE](load_spec=spec)
    it, fac = P.no_storage_parts(spec, 0, n.snapshots, IT_MW)
    other = n.get_switchable_as_dense("Load", "p_set").drop(
        columns=["it_load", "cooling"]
    )
    want = float((pd.Series(fac, index=n.snapshots) + other.sum(axis=1)).max())
    (period,) = E.timeline(n, {})["periods"]
    assert period["demand_mw"] == pytest.approx(want, rel=1e-12)
    pue_share = float(
        (pd.Series(it * 1.3, index=n.snapshots) + other.sum(axis=1)).max()
    )
    assert period["demand_mw"] - pue_share > 1.0
