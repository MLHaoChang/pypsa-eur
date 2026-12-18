"""DC 13 S2c (GK A S2-4): with the cooling plant on, the power-quality emission
set sizes its non-IT rows on the plant's peak hourly overhead with no storage,
and the unserved IT energy divides by the plant's hourly PUE for each
snapshot's own phase, never the PUE at design or its temperature curve. An
unreadable plant, or unserved MW not on the solve's snapshots, is a named
refusal (``CoolingPlantUnreadable``). With the plant off both are unchanged.

``HOT`` puts the afternoon chiller at its COP floor: 1.5 for the spec-level
plant (hourly PUE 1.03 × (1 + 1 ÷ 1.5) = 1.716667) and 0.5 for phase 0's
override (1.03 × (1 + 1 ÷ 0.5) = 3.09). The PUE at design is 1.25, flat."""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd
import pytest

from models.flex_archetypes import (
    AiWorkloadSpec,
    CoolingPlantSpec,
    DataCentreLoadSpec,
    DcPhase,
)
from services import dc_cooling_plant as P
from services import dc_it_energy as E
from services import dc_load_profile as DL
from services.study_chain import pq_check as Q
from tests.test_business_case_linked_outputs import _dc, _solve

HOT = dict(
    ambient_annual_mean_c=25.0,
    ambient_seasonal_amplitude_k=10.0,
    ambient_diurnal_amplitude_k=6.0,
    pue_temperature_slope_per_k=0.0,
)
PLANT = CoolingPlantSpec(
    cop_design=6.0, cop_design_temp_c=22.0, cop_slope_per_k=0.5, cop_min=1.5
)
TZ = "Europe/Berlin"


def _spec(phases, cooling=PLANT) -> DataCentreLoadSpec:
    return DataCentreLoadSpec(
        phases=phases,
        utilisation="ai_training",
        pue_at_design=1.25,
        redundancy="N+1",
        critical_share=0.8,
        curtailable_share=0.1,
        ai_workload=AiWorkloadSpec(),
        cooling=cooling,
        **HOT,
    )


def _two_phase(cooling=PLANT) -> DataCentreLoadSpec:
    """Phase 0 is smaller (20 MW) but its plant override drops the COP floor to
    0.5, so its overhead beats the larger phase 1 (24 MW)."""
    return _spec(
        [
            DcPhase(
                cod=date(2028, 1, 1),
                it_mw=20.0,
                cooling=None if cooling is None else CoolingPlantSpec(cop_min=0.5),
            ),
            DcPhase(cod=date(2030, 1, 1), it_mw=24.0),
        ],
        cooling,
    )


def _unreadable(monkeypatch):
    monkeypatch.setattr(
        P, "ambient_c", lambda spec, snaps, tz=None: np.full(len(snaps), np.nan)
    )


def _mw(rows) -> dict:
    return {r["unit"]: r["rated_mva"] * Q.TEMPLATE_PF for r in rows}


# ── pq_check.template_emission_set ───────────────────────────────────────────


def test_emission_overhead_is_the_largest_phase_overhead_of_the_plant():
    rows = Q.template_emission_set(_two_phase(), 0.25, timezone=TZ)
    mw = _mw(rows)
    # Phase 0: IT 20 × 0.928333 = 18.566667 MW at its peak, × (3.09 − 1) = 38.804333.
    # Phase 1 (the largest IT): 22.28 × (1.716667 − 1) = 15.967333, not taken.
    # PUE at design: (1.25 − 1) × 24 = 6.
    assert mw["cooling_drives"] == pytest.approx(0.75 * 38.80433333, abs=1e-6)
    assert mw["auxiliary"] == pytest.approx(0.25 * 38.80433333, abs=1e-6)
    assert mw["ups_rectifiers"] == pytest.approx(24.0 * 1.03, abs=1e-12)
    for r in rows[1:]:
        assert "cooling plant's peak hourly overhead with no storage" in r["source"]
        assert "design PUE" not in r["source"]


def test_emission_overhead_reads_each_phase_on_the_template_clock(monkeypatch):
    calls = []
    real = P.no_storage_parts

    def spy(spec, index, snapshots, it_mw, timezone=None):
        calls.append((index, len(snapshots), snapshots[0], it_mw, timezone))
        return real(spec, index, snapshots, it_mw, timezone)

    monkeypatch.setattr(P, "no_storage_parts", spy)
    Q.template_emission_set(_two_phase(), 0.25, timezone=TZ)
    # A full year of hours from the first phase's year, each phase at its own IT MW.
    start = pd.Timestamp("2028-01-01")
    assert calls == [(0, 8784, start, 20.0, TZ), (1, 8784, start, 24.0, TZ)]


def test_emission_overhead_without_the_plant_is_the_design_pue_formula():
    spec = _two_phase(cooling=None)
    rows = Q.template_emission_set(spec, 0.25, timezone=TZ)
    assert rows == Q.template_emission_set(spec, 0.25)
    mw = _mw(rows)
    assert mw["cooling_drives"] == pytest.approx(0.75 * 6.0, abs=1e-12)
    assert mw["auxiliary"] == pytest.approx(0.25 * 6.0, abs=1e-12)
    assert rows[1]["source"].startswith("non-IT overhead at design PUE less")
    assert rows[2]["source"].startswith(
        "auxiliary share of the non-IT overhead at design PUE;"
    )


def test_emission_set_refuses_an_unreadable_plant(monkeypatch):
    _unreadable(monkeypatch)
    with pytest.raises(P.CoolingPlantUnreadable):
        Q.template_emission_set(_two_phase(), 0.25)


# ── dc_it_energy.it_energy: unserved IT ÷ the plant's hourly PUE ─────────────


def _day(year=2028):
    return pd.date_range(f"{year}-07-20", periods=24, freq="h")


def _at_15(snaps, mw) -> pd.Series:
    x = pd.Series(0.0, index=snaps)
    x.iloc[15] = mw
    return x


def test_hot_hour_unserved_it_divides_by_the_plant_pue():
    one = [DcPhase(cod=date(2028, 1, 1), it_mw=24.0)]
    snaps = _day()
    on = E.it_energy(_spec(one), snaps, 2.0, _at_15(snaps, 10.0))
    off = E.it_energy(_spec(one, cooling=None), snaps, 2.0, _at_15(snaps, 10.0))
    # 10 MW × 2 h ÷ 1.716667 with the plant; ÷ 1.25 on the design curve.
    assert on.periods.loc[2028, "unserved_it_mwh"] == pytest.approx(
        11.65048544, abs=1e-8
    )
    assert off.periods.loc[2028, "unserved_it_mwh"] == 16.0
    assert on.periods.loc[2028, "it_mwh"] == off.periods.loc[2028, "it_mwh"]


def test_each_period_reads_its_own_phase_plant_once_weighted():
    days = [_day(y) for y in (2027, 2028, 2030)]
    snaps = pd.MultiIndex.from_arrays(
        [np.repeat([2027, 2028, 2030], 24), np.concatenate(days)]
    )
    w = pd.Series(np.repeat([5.0, 3.0, 7.0], 24), index=snaps)
    unserved = pd.Series(
        np.concatenate([_at_15(d, 5.0).to_numpy() for d in days]), index=snaps
    )
    got = E.it_energy(_two_phase(), snaps, w, unserved).periods["unserved_it_mwh"]
    # 2027: no phase in service, no IT, nothing lost (and no plant read).
    assert got.loc[2027] == 0.0
    # 2028, phase 0 (COP floor 0.5): 5 × 3 ÷ 3.09; phase 1's PUE would give 8.738.
    assert got.loc[2028] == pytest.approx(4.85436893, abs=1e-8)
    # 2030, phase 1: 5 × 7 ÷ 1.716667; phase 0's PUE would give 11.327.
    assert got.loc[2030] == pytest.approx(20.38834951, abs=1e-8)


def test_unserved_is_capped_and_zero_where_the_plant_has_no_it(monkeypatch):
    one = [DcPhase(cod=date(2028, 1, 1), it_mw=24.0)]
    snaps = _day()
    real = P.no_storage_parts

    def idle_at_15(*a, **k):
        it, fac = real(*a, **k)
        it[15] = fac[15] = 0.0  # no IT, so no heat and no plant load
        return it, fac

    monkeypatch.setattr(P, "no_storage_parts", idle_at_15)
    got = E.it_energy(_spec(one), snaps, 1.0, _at_15(snaps, 10.0))
    assert got.hourly["unserved_it_mwh"].to_numpy().tolist() == [0.0] * 24
    monkeypatch.undo()
    # The cap: 1000 MW unserved loses at most the hour's IT, 24 × 0.928333.
    capped = E.it_energy(_spec(one), snaps, 1.0, _at_15(snaps, 1000.0)).hourly
    assert capped["unserved_it_mwh"].iloc[15] == pytest.approx(22.28, abs=1e-9)
    assert capped["billable_it_mwh"].iloc[15] == pytest.approx(0.0, abs=1e-9)


@pytest.mark.parametrize(
    "unserved",
    [
        np.zeros(23),  # length
        _at_15(_day(2029), 10.0),  # another year
        _at_15(_day().tz_localize("UTC"), 10.0),  # another clock
        _at_15(_day()[:-1], 10.0),  # an hour short
        pd.concat(
            [_at_15(_day(), 1.0), pd.Series(1.0, index=_day(2029)[:1])]
        ),  # an hour over
    ],
)
def test_unserved_not_on_the_solve_snapshots_is_refused(unserved):
    one = [DcPhase(cod=date(2028, 1, 1), it_mw=24.0)]
    with pytest.raises(P.CoolingPlantUnreadable) as exc:
        E.it_energy(_spec(one), _day(), 1.0, unserved)
    assert "snapshots" in str(exc.value)


def test_a_plain_list_of_unserved_reads_like_its_array():
    one = [DcPhase(cod=date(2028, 1, 1), it_mw=24.0)]
    x = _at_15(_day(), 10.0)
    as_list = E.it_energy(_spec(one), _day(), 2.0, x.to_numpy().tolist())
    as_series = E.it_energy(_spec(one), _day(), 2.0, x)
    assert as_list.periods.equals(as_series.periods)


def test_unserved_it_refuses_an_unreadable_plant(monkeypatch):
    _unreadable(monkeypatch)
    one = [DcPhase(cod=date(2028, 1, 1), it_mw=24.0)]
    with pytest.raises(P.CoolingPlantUnreadable):
        E.it_energy(_spec(one), _day(), 1.0, _at_15(_day(), 10.0))
    # No unserved series: nothing divides by the plant, so nothing to refuse.
    E.it_energy(_spec(one), _day(), 1.0)


def test_plant_off_unserved_is_the_design_curve_unchanged():
    spec = _spec([DcPhase(cod=date(2028, 1, 1), it_mw=24.0)], cooling=None)
    spec = spec.model_copy(update={"pue_temperature_slope_per_k": 0.03})
    snaps = pd.date_range("2028-07-01", periods=168, freq="h")
    w = pd.Series(np.linspace(30.0, 70.0, 168), index=snaps)
    unserved = pd.Series(np.linspace(0.0, 20.0, 168), index=snaps)
    got = E.it_energy(spec, snaps, w, unserved, timezone=TZ).hourly
    it_mwh = 24.0 * DL.utilisation(spec, snaps, TZ) * w.to_numpy()
    want = np.clip(
        unserved.to_numpy()
        * w.to_numpy()
        / DL.pue(spec, DL.ambient_c(spec, snaps, TZ)),
        0.0,
        it_mwh,
    )
    assert got["unserved_it_mwh"].to_numpy().tolist() == want.tolist()
    # A misaligned series is still reindexed and filled, as before DC 13.
    short = E.it_energy(spec, snaps, w, unserved.iloc[:-1], timezone=TZ).hourly
    assert short["unserved_it_mwh"].iloc[-1] == 0.0


# ── linked_outputs: an unreadable plant is a named NotEvaluated ──────────────


def _plant_on_solve():
    from services.business_case import linked_outputs as L

    spec, n, solve = _dc()
    on = spec.model_copy(update={**HOT, "cooling": PLANT})
    return L, n, _solve(n, dc=(on, solve.dc[1]))


def test_linked_it_energy_reads_the_plant_route():
    L, n, solve = _plant_on_solve()
    got = L.read(n, solve, "it_energy", "MWh")
    assert isinstance(got, L.Series)


def test_linked_it_energy_refuses_an_unreadable_plant_by_name(monkeypatch):
    L, n, solve = _plant_on_solve()
    _unreadable(monkeypatch)
    for output_id, unit in (("it_energy", "MWh"), ("contracted_it_kw", "kW_month")):
        got = L.read(n, solve, output_id, unit)
        assert got == L.NotEvaluated(output_id, "cooling_plant_unreadable")
