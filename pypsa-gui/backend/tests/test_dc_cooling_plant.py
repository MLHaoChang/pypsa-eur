"""DC 13: cooling as a plant (chillers, free cooling, chilled-water storage,
water), not a load share. One test (or group) per acceptance bullet and per GK A
plan condition C13-1..12."""
from __future__ import annotations

import json
import math
import tempfile
from datetime import date
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pypsa
import pytest

from models.flex_archetypes import CoolingPlantSpec, DataCentreLoadSpec
from project_templates import eh_templates as T
from services import dc_cooling_plant as P
from services.dc_load_profile import DcLoadError, ledger, meta_block

SINGLE = "eh_datacenter"
STAGED = "eh_datacenter_staged"


def _spec(tid=SINGLE, **body):
    return T.dc_load_spec(tid, body)


def _build(spec, tid=SINGLE):
    return T.BUILDERS[tid](load_spec=spec)


def _solve(n):
    status, _ = n.optimize(solver_name="highs", log_to_console=False)
    assert status == "ok"
    return n


def _frames(n) -> dict:
    """Every component's static table and every non-empty series frame."""
    out = {}
    for c in n.components:
        out[c.name] = c.static.sort_index(axis=1)
        for attr, df in c.dynamic.items():
            if not df.empty:
                out[f"{c.name}.{attr}"] = df.sort_index(axis=1)
    return out


def _assert_same_network(a, b):
    fa, fb = _frames(a), _frames(b)
    assert sorted(fa) == sorted(fb)
    for k in fa:
        pd.testing.assert_frame_equal(fa[k], fb[k], check_exact=True, obj=k)
    assert a.meta == b.meta


# ── C13-1: validation ────────────────────────────────────────────────────────


@pytest.mark.parametrize("field,value", [
    ("cop_design", float("nan")), ("cop_design", float("inf")), ("cop_design", True),
    ("cop_design", 0), ("cop_min", 0), ("cop_min", -1), ("cop_slope_per_k", -0.01),
    ("free_cooling_fan_mw_e_per_mw_th", 0), ("free_cooling_fan_mw_e_per_mw_th", False),
    ("storage_loss_per_h", 1), ("storage_loss_per_h", -0.1), ("storage_mwh_th", -1),
    ("water_l_per_mwh_th", -1), ("water_price_eur_per_m3", -0.5), ("chiller_mw_th", 0),
    ("chiller_mw_th", float("-inf")), ("wet_bulb_depression_k", -1), ("type", "hybrid"),
    ("free_cooling_below_c", float("nan")), ("cop_design_temp_c", float("inf")),
    ("water_price_eur_per_m3", True),
])
def test_each_bad_value_is_refused_by_name(field, value):
    with pytest.raises(DcLoadError) as exc:
        _spec(cooling={field: value})
    assert exc.value.field == f"dc_load.cooling.{field}"
    assert str(exc.value).startswith(f"dc_load.cooling.{field}:")


def test_an_unknown_field_is_refused():
    with pytest.raises(DcLoadError) as exc:
        _spec(cooling={"chiller_count": 3})
    assert exc.value.field == "dc_load.cooling.chiller_count"


def test_a_bad_phase_value_names_the_phase():
    phases = [{"cod": "2027-01-01", "it_mw": 36.0, "cooling": {"cop_min": 0}}]
    with pytest.raises(DcLoadError) as exc:
        _spec(phases=phases, cooling={})
    assert exc.value.field == "dc_load.phases.0.cooling.cop_min"


@pytest.mark.parametrize("field,value", [
    ("cop_slope_per_k", 0.0), ("storage_loss_per_h", 0.0), ("storage_loss_per_h", 0.999),
    ("storage_mwh_th", 0.0), ("water_l_per_mwh_th", 0.0), ("water_price_eur_per_m3", 0.0),
    ("wet_bulb_depression_k", 0.0), ("cop_min", 5.0),
])
def test_each_boundary_builds(field, value):
    spec = _spec(cooling={field: value})
    assert getattr(P.resolve(spec, 0).plant, field) == value


def test_cop_min_above_cop_design_is_refused_naming_the_field_that_set_it():
    with pytest.raises(DcLoadError) as exc:
        _spec(cooling={"cop_min": 5.5})
    assert exc.value.field == "dc_load.cooling.cop_min"
    phases = [{"cod": "2027-01-01", "it_mw": 36.0, "cooling": {"cop_design": 1.5}}]
    with pytest.raises(DcLoadError) as exc:
        _spec(phases=phases, cooling={"cop_min": 1.8})
    assert exc.value.field == "dc_load.cooling.cop_min"
    with pytest.raises(DcLoadError) as exc:
        _spec(phases=phases, cooling={})
    assert exc.value.field == "dc_load.phases.0.cooling.cop_design"


def test_a_phase_override_without_a_spec_level_block_is_refused():
    phases = [{"cod": "2027-01-01", "it_mw": 36.0, "cooling": {"type": "evaporative"}}]
    with pytest.raises(DcLoadError, match="set cooling first"):
        _spec(phases=phases)


# ── C13-2: old specs unchanged ───────────────────────────────────────────────

#: Computed on master a8ddc567 (before DC 13) with the same code: the default
#: spec's network fingerprint and its meta block's sha256.
PINNED = {
    SINGLE: ("12b600dbae492e5eb6e0b23d72cf9628c84d40138c61e6853a0f6b12ebabae5d",
             "bfd84c580e9e5233e51008fad53ee8a1c2aeca4d4ac88886125173fba24c9b8a"),
    STAGED: ("fd68474d4e8ed0e234b9bd3342885c7e7937b3084de2c96b63d7ffe77e49e290",
             "b2382f3446394e40b70f29a72f9bdad3803f3d2cecf588b0599e519788b443e7"),
}


@pytest.mark.parametrize("tid", [SINGLE, STAGED])
def test_a_spec_without_cooling_hashes_and_fingerprints_as_on_master(tid):
    import hashlib

    from services.workflow_tools import _network_input_fingerprint

    spec = _spec(tid)
    n = _build(spec, tid)
    fp = _network_input_fingerprint(SimpleNamespace(
        network=n, solver_state={"solver_config": T.solver_config(tid)}, user_ts={},
        storage_dir=tempfile.mkdtemp()))
    block = json.dumps(meta_block(spec, T._dc_timezone(tid)), sort_keys=True, default=str)
    assert (fp, hashlib.sha256(block.encode()).hexdigest()) == PINNED[tid]
    dump = spec.model_dump(mode="json")
    assert "cooling" not in dump and all("cooling" not in p for p in dump["phases"])


def test_a_stored_spec_reloads_with_its_defaults_still_assumed():
    spec = _spec(cooling={"type": "evaporative"})
    again = DataCentreLoadSpec.model_validate(json.loads(json.dumps(spec.model_dump(mode="json"))))
    assert again.model_dump(mode="json")["cooling"] == {"type": "evaporative"}
    assert P.resolve(again, 0).sources == P.resolve(spec, 0).sources
    assert P.resolve(again, 0).sources["cop_design"] == "assumed"


# ── C13-3 / C13-12: off is byte-identical; idempotent ────────────────────────


@pytest.mark.parametrize("tid", [SINGLE, STAGED])
def test_plant_on_then_off_equals_a_never_on_network(tid):
    off, on = _spec(tid), _spec(tid, cooling={"type": "evaporative", "storage_mwh_th": 20})
    never = _build(off, tid)
    n = _build(on, tid)
    assert P.PLANT in n.links.index
    T.apply_dc_profile_to_network(n, tid, off)
    _assert_same_network(n, never)


@pytest.mark.parametrize("tid", [SINGLE, STAGED])
def test_apply_twice_and_on_off_on_equal_on(tid):
    on = _spec(tid, cooling={"type": "evaporative", "storage_mwh_th": 20})
    ref = _build(on, tid)
    n = _build(on, tid)
    T.apply_dc_profile_to_network(n, tid, on)
    _assert_same_network(n, ref)
    T.apply_dc_profile_to_network(n, tid, _spec(tid))
    T.apply_dc_profile_to_network(n, tid, on)
    _assert_same_network(n, ref)


def test_evaporative_to_dry_leaves_no_water_cost():
    n = _build(_spec(cooling={"type": "evaporative"}))
    assert P.PLANT in n.links_t.marginal_cost.columns
    T.apply_dc_profile_to_network(n, SINGLE, _spec(cooling={"type": "dry"}))
    _assert_same_network(n, _build(_spec(cooling={"type": "dry"})))
    assert P.PLANT not in n.links_t.marginal_cost.columns


# ── acceptance 2: cooling load from IT heat ÷ COP(T), PUE not read ───────────


def test_cooling_electricity_is_it_heat_over_cop_and_pue_is_not_read():
    plant = {"cop_slope_per_k": 0.3, "cop_design_temp_c": 14.0, "free_cooling_below_c": 16.0}
    a = _spec(cooling=plant)
    b = _spec(cooling=plant,
              pue_at_design=1.6, pue_temperature_slope_per_k=0.05, critical_share=0.5)
    na, nb = _build(a), _build(b)
    _assert_same_network(na, nb)  # neither PUE nor the critical share reaches the network
    heat = na.loads_t.p_set[P.HEAT_LOAD]
    expect_heat = P.it_heat_mw(a, na.snapshots, 36.0, T._dc_timezone(SINGLE))
    np.testing.assert_allclose(heat.to_numpy(), expect_heat)
    np.testing.assert_allclose(na.loads_t.p_set["it_load"].to_numpy(), expect_heat)
    assert (na.loads_t.p_set["cooling"] == 0).all()
    _solve(na)
    eff = na.links_t.efficiency[P.PLANT]
    assert eff.min() < 5.0 and eff.max() == pytest.approx(25.0)  # COP(T) and free cooling both occur
    np.testing.assert_allclose(na.links_t.p0[P.PLANT].to_numpy(), (heat / eff).to_numpy(),
                               rtol=1e-6, atol=1e-6)


def test_cop_and_free_cooling_at_their_boundaries():
    plant = CoolingPlantSpec(cop_design=5.0, cop_min=2.0, cop_slope_per_k=0.5,
                             cop_design_temp_c=20.0, free_cooling_below_c=12.0,
                             free_cooling_fan_mw_e_per_mw_th=0.05)
    np.testing.assert_allclose(P.cop(plant, np.array([19.0, 20.0, 22.0, 26.0, 30.0])),
                               [5.0, 5.0, 4.0, 2.0, 2.0])
    assert P.free_cooling(plant, np.array([12.0]))[0]
    assert not P.free_cooling(plant, np.array([np.nextafter(12.0, 13.0)]))[0]
    np.testing.assert_allclose(P.efficiency(plant, np.array([12.0, 22.0])), [20.0, 4.0])
    evap = plant.model_copy(update={"type": "evaporative", "wet_bulb_depression_k": 7.0})
    np.testing.assert_allclose(P.heat_rejection_c(evap, np.array([30.0])), [23.0])
    np.testing.assert_allclose(P.heat_rejection_c(plant, np.array([30.0])), [30.0])


# ── C13-4: the chiller cap ───────────────────────────────────────────────────


def _hot(**extra):
    """A plant whose COP reaches its floor in the afternoon and sits above it
    at night (ambient 25 ± 6 K diurnal)."""
    return {"ambient_annual_mean_c": 25.0, "ambient_seasonal_amplitude_k": 0.0,
            "ambient_diurnal_amplitude_k": 6.0,
            "cooling": {"cop_design": 6.0, "cop_design_temp_c": 22.0, "cop_slope_per_k": 0.5,
                        "cop_min": 3.0, "chiller_mw_th": 45.0, "storage_mwh_th": 30.0, **extra}}


def test_thermal_output_never_exceeds_the_chiller_capacity():
    n = _solve(_build(_spec(**_hot())))
    eff = n.links_t.efficiency[P.PLANT]
    heat_out = n.links_t.p0[P.PLANT] * eff
    assert (heat_out <= 45.0 + 1e-6).all()
    cap = n.links.at[P.PLANT, "p_nom"] * n.links_t.p_max_pu[P.PLANT] * eff
    floor, above = eff == 3.0, eff > 3.0
    assert floor.any() and above.any()
    np.testing.assert_allclose(cap[floor], 45.0)
    np.testing.assert_allclose(cap[above], 45.0)


def _staged_phases(per_phase):
    preset = T.dc_load_preset(STAGED, None)["phases"]
    return [{**dict(p), **({"cooling": per_phase[i]} if i in per_phase else {})}
            for i, p in enumerate(preset)]


def test_staged_later_phase_keeps_its_own_smaller_cap():
    phases = _staged_phases({1: {"chiller_mw_th": 30.0, "storage_mwh_th": 200.0}})
    spec = _spec(STAGED, phases=phases, cooling={"chiller_mw_th": 60.0})
    n = _build(spec, STAGED)
    eff = n.links_t.efficiency[P.PLANT]
    cap = n.links.at[P.PLANT, "p_nom"] * n.links_t.p_max_pu[P.PLANT] * eff
    years = list(n.investment_periods)
    np.testing.assert_allclose(cap.loc[years[1]], 30.0)
    for y in (years[0], years[2]):
        np.testing.assert_allclose(cap.loc[y], 60.0)


# ── C13-5: one water figure ──────────────────────────────────────────────────


def test_water_cost_over_price_equals_the_solved_water_volume():
    spec = _spec(**_hot(type="evaporative", water_l_per_mwh_th=1700.0,
                        water_price_eur_per_m3=3.5, wet_bulb_depression_k=6.0))
    n = _solve(_build(spec))
    w = n.snapshot_weightings["objective"]
    cost = float((n.links_t.p0[P.PLANT] * n.links_t.marginal_cost[P.PLANT] * w).sum())
    out = P.outputs(n)
    assert out["water_m3"] > 0
    assert cost / 3.5 == pytest.approx(out["water_m3"], rel=1e-9)
    # From the solved flows, not from Q(t): the store's losses add heat rejected.
    gw = n.snapshot_weightings["generators"]
    q_only = float((n.loads_t.p_set[P.HEAT_LOAD] * gw).sum()) * 1.7
    assert out["water_m3"] > q_only


def test_a_dry_plant_uses_no_water():
    n = _solve(_build(_spec(**_hot())))
    out = P.outputs(n)
    assert out["water_m3"] == 0.0 and out["wue_l_per_kwh"] == 0.0
    assert P.PLANT not in n.links_t.marginal_cost.columns


# ── C13-6: feasibility ───────────────────────────────────────────────────────


def test_an_undersized_plant_without_storage_is_refused_before_the_solve():
    with pytest.raises(DcLoadError) as exc:
        _spec(cooling={"chiller_mw_th": 20.0})
    assert exc.value.field == "dc_load.cooling.chiller_mw_th"
    assert "no chilled-water storage" in str(exc.value)


def test_storage_too_small_for_the_deficit_is_refused_and_enough_builds():
    with pytest.raises(DcLoadError, match="cannot remove the IT heat") as exc:
        _spec(cooling={"chiller_mw_th": 34.2, "storage_mwh_th": 1.0})
    assert exc.value.field == "dc_load.cooling.chiller_mw_th"
    spec = _spec(cooling={"chiller_mw_th": 34.2, "storage_mwh_th": 10.0})
    _solve(_build(spec))


def test_storage_check_is_cyclic_with_losses():
    plant = CoolingPlantSpec(chiller_mw_th=10.0, storage_mwh_th=5.0, storage_loss_per_h=0.0)
    res = P.Resolved(plant, {}, {"chiller_mw_th": "x"})

    def covers(heat):
        heat = np.asarray(heat, dtype=float)
        return P._storage_covers(P.PhaseSeries(0, res, heat, heat, heat, heat > 0, 10.0),
                                 np.ones(len(heat)))
    assert covers([8, 8, 12, 12])          # 4 MWh spare covers 4 MWh short
    assert not covers([9, 9, 12, 12])      # 2 spare, 4 short
    assert not covers([2, 2, 16, 16])      # 12 short is above the 5 MWh store
    lossy = plant.model_copy(update={"storage_loss_per_h": 0.5})
    res.plant = lossy
    assert not covers([8, 8, 12, 12])      # the losses eat the margin


# ── acceptance 3: storage moves cooling out of import-capped hours ───────────


def _capped_run(storage):
    n = _build(_spec(cooling={"storage_mwh_th": storage}))
    capped = (n.snapshots.hour >= 12) & (n.snapshots.hour < 18)
    n.links.loc["grid_import", "p_nom"] = 60.0
    n.links_t.p_max_pu["grid_import"] = np.where(capped, 0.6, 1.0)
    return _solve(n), capped


def test_storage_moves_cooling_energy_out_of_import_capped_hours():
    bare, capped = _capped_run(0.0)
    stored, _ = _capped_run(60.0)
    assert P.STORE not in bare.stores.index
    in_cap_bare = float(bare.links_t.p0[P.PLANT][capped].sum())
    in_cap_stored = float(stored.links_t.p0[P.PLANT][capped].sum())
    assert in_cap_stored < 0.9 * in_cap_bare
    assert float(stored.stores_t.p[P.STORE][capped].sum()) > 0  # discharges there
    assert stored.objective < bare.objective


# ── C13-7: PUE and WUE outputs ───────────────────────────────────────────────


def _hand_network():
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2027-01-01", periods=3, freq="h"))
    n.snapshot_weightings.loc[:, "generators"] = [2.0, 2.0, 3.0]
    n.add("Bus", "dc_mv")
    n.add("Bus", P.BUS, carrier=P.CARRIER)
    n.add("Load", "it_load", bus="dc_mv", p_set=pd.Series([10.3, 0.0, 7.7], index=n.snapshots))
    n.add("Link", P.PLANT, bus0="dc_mv", bus1=P.BUS, p_nom=10.0,
          efficiency=pd.Series([4.2, 3.1, 25.0], index=n.snapshots))
    n.links_t.p0 = pd.DataFrame({P.PLANT: [2.6, 0.5, 0.4]}, index=n.snapshots)
    n.meta[P.META_KEY] = {"water_l_per_mwh_th": {"ALL": 1650.0},
                          "ups_distribution_loss_share": 0.04}
    return n


def test_pue_and_wue_literals():
    out = P.outputs(_hand_network())
    it = np.array([10.3, 0.0, 7.7]) / 1.04
    assert out["pue_hourly"][1] is None
    assert out["pue_hourly"][0] == pytest.approx((10.3 + 2.6) / it[0])
    assert out["pue_hourly"][2] == pytest.approx((7.7 + 0.4) / it[2])
    it_mwh = 2 * it[0] + 3 * it[2]
    assert out["pue_annual"] == pytest.approx((2 * 12.9 + 3 * 8.1) / it_mwh)
    water_l = 1650.0 * (2 * 2.6 * 4.2 + 2 * 0.5 * 3.1 + 3 * 0.4 * 25.0)
    assert out["water_m3"] == pytest.approx(water_l / 1000)
    assert out["wue_l_per_kwh"] == pytest.approx(water_l / (it_mwh * 1000))
    json.dumps(out, allow_nan=False)
    assert any("charges the chilled-water store" in s for s in out["notes"])
    assert any("PUE at design (assumed)" in s for s in out["notes"])


def test_outputs_without_a_plant_are_none():
    assert P.outputs(_build(_spec())) is None


def test_hours_without_it_load_give_null_pue_in_json():
    spec = _spec(utilisation="ai_training",
                 ai_workload={"idle_share": 0.0, "idle_hours_per_day": 2}, cooling={})
    n = _solve(_build(spec))
    out = P.outputs(n)
    nulls = [v for v in out["pue_hourly"] if v is None]
    assert len(nulls) == 2 * 7
    assert math.isfinite(out["pue_annual"]) and out["pue_annual"] > 1.0
    json.dumps(out, allow_nan=False)


# ── C13-8: the heat load is not electricity ──────────────────────────────────


def test_electric_readers_count_plant_electricity_not_heat():
    from services.adequacy.site_peak import _fixed_load, load_split
    from services.commercial.connection import _site_load
    from services.dc_energization_timeline import _load_series

    n = _build(_spec(cooling={"cop_design": 4.4}))
    p = n.loads_t.p_set
    elec = n.get_switchable_as_dense("Load", "p_set")
    plant = p[P.HEAT_LOAD] / n.links_t.efficiency[P.PLANT]
    want = (elec.drop(columns=P.HEAT_LOAD).sum(axis=1) + plant).to_numpy()
    assert not np.allclose(want, elec.sum(axis=1).to_numpy())
    np.testing.assert_allclose(_load_series(n), want)
    np.testing.assert_allclose(_site_load(n), want)
    np.testing.assert_allclose(_fixed_load(n).to_numpy(), want)
    assert (P.HEAT_LOAD, P.BUS, P.CARRIER) in load_split(n)[1]


def test_served_energy_counts_plant_electricity():
    from services.adequacy.eh_report import served_energy_mwh_from_network

    n = _build(_spec(cooling={}))
    w = n.snapshot_weightings.generators
    p = n.loads_t.p_set
    plant = p[P.HEAT_LOAD] / n.links_t.efficiency[P.PLANT]
    want = float((p.drop(columns=P.HEAT_LOAD).sum(axis=1) + plant).mul(w).sum())
    assert served_energy_mwh_from_network(n) == pytest.approx(want)


def test_heat_carrier_classifies_as_heat():
    from services.solver.assumptions import _canonical_load_carrier_key

    assert _canonical_load_carrier_key(P.CARRIER) == "heat"


# ── C13-9: curtailment ───────────────────────────────────────────────────────


def test_curtailing_cooling_with_the_plant_on_is_refused():
    with pytest.raises(DcLoadError) as exc:
        _spec(cooling={}, curtailable_share=0.1)
    assert exc.value.field == "dc_load.curtailable_share"


def test_curtailment_with_the_plant_off_is_unchanged():
    spec = _spec(curtailable_share=0.1)
    n = _build(spec)
    assert P.PLANT not in n.links.index
    facility = n.loads_t.p_set["it_load"] + n.loads_t.p_set["cooling"]
    np.testing.assert_allclose(n.loads_t.p_set["it_load"], spec.critical_share * facility)


# ── C13-10: ambient ──────────────────────────────────────────────────────────


@pytest.mark.parametrize("bad", ["short", "nan"])
def test_an_unbuildable_ambient_is_refused(monkeypatch, bad):
    import services.dc_cooling_plant as mod

    def fake(spec, snapshots, timezone=None):
        t = np.full(len(snapshots), 20.0)
        if bad == "nan":
            t[3] = np.nan
            return t
        return t[:-1]
    monkeypatch.setattr(mod, "ambient_c", fake)
    with pytest.raises(DcLoadError, match="ambient temperature") as exc:
        _spec(cooling={})
    assert exc.value.field == "dc_load.cooling"


# ── C13-11: assumed and disclosed ────────────────────────────────────────────


def test_ledger_names_each_fields_source_per_phase():
    phases = _staged_phases({1: {"cop_design": 4.5}})
    spec = _spec(STAGED, phases=phases, cooling={"type": "evaporative"})
    rows = {r["item"]: r for r in ledger(spec, T._dc_timezone(STAGED))}
    cop = rows["cooling plant: chiller COP at design"]
    years = [p.cod.year for p in spec.phases]
    assert cop["value"] == (f"{years[0]}: 5 (assumed) · {years[1]}: 4.5 this phase · "
                            f"{years[2]}: 5 (assumed)")
    assert cop["source"] == "mixed" and cop["note"].startswith("assumed")
    kind = rows["cooling plant: cooling type"]
    assert kind["source"] == "entered" and "all phases" in kind["value"]
    assert rows["cooling plant: chiller capacity (MW thermal)"]["value"].count("auto-sized (assumed)") == 3
    assert "critical share and PUE at design are not read" in rows["cooling plant: cooling load"]["note"]
    assert rows["cooling plant: peak facility MW"]["value"] == "PUE at design (assumed)"


def test_ledger_without_cooling_has_no_plant_rows():
    assert not any(r["item"].startswith("cooling plant") for r in ledger(_spec(), None))
