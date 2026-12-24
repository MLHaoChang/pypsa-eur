"""DC 13: cooling as a plant (chillers, free cooling, chilled-water storage,
water), not a load share. One test (or group) per acceptance bullet and per GK A
plan condition C13-1..12."""

from __future__ import annotations

import json
import math
import re
import tempfile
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


NUMBERS = [f for f in P.FIELDS if f != "type"]


@pytest.mark.parametrize(
    "field,value",
    [
        *(
            (f, bad)
            for f in NUMBERS
            for bad in (float("nan"), float("inf"), float("-inf"), True, False)
        ),
        ("cop_design", 0),
        ("cop_min", 0),
        ("cop_min", -1),
        ("cop_slope_per_k", -0.01),
        ("free_cooling_fan_mw_e_per_mw_th", 0),
        ("storage_loss_per_h", 1),
        ("storage_loss_per_h", -0.1),
        ("storage_mwh_th", -1),
        ("water_l_per_mwh_th", -1),
        ("water_price_eur_per_m3", -0.5),
        ("chiller_mw_th", 0),
        ("wet_bulb_depression_k", -1),
        ("type", "hybrid"),
        ("type", 1),
    ],
)
def test_each_bad_value_is_refused_by_name(field, value):
    with pytest.raises(DcLoadError) as exc:
        _spec(cooling={field: value})
    assert exc.value.field == f"dc_load.cooling.{field}"
    assert str(exc.value).startswith(f"dc_load.cooling.{field}:")


def test_an_unknown_field_is_refused():
    with pytest.raises(DcLoadError) as exc:
        _spec(cooling={"chiller_count": 3})
    assert exc.value.field == "dc_load.cooling.chiller_count"


@pytest.mark.parametrize("value", [0, float("nan"), True])
def test_a_bad_phase_value_names_the_phase(value):
    phases = [{"cod": "2027-01-01", "it_mw": 36.0, "cooling": {"cop_min": value}}]
    with pytest.raises(DcLoadError) as exc:
        _spec(phases=phases, cooling={})
    assert exc.value.field == "dc_load.phases.0.cooling.cop_min"


@pytest.mark.parametrize(
    "field,value",
    [
        ("cop_slope_per_k", 0.0),
        ("storage_loss_per_h", 0.0),
        ("storage_loss_per_h", 0.999),
        ("storage_mwh_th", 0.0),
        ("water_l_per_mwh_th", 0.0),
        ("water_price_eur_per_m3", 0.0),
        ("wet_bulb_depression_k", 0.0),
        ("cop_min", 5.0),
        ("chiller_mw_th", 40.0),
        ("free_cooling_fan_mw_e_per_mw_th", 1e-6),
        ("cop_min", 1e-6),
    ],
)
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


def test_a_conflict_on_a_phase_not_built_is_still_refused():
    phases = [
        {"cod": "2027-01-01", "it_mw": 36.0},
        {"cod": "2040-01-01", "it_mw": 40.0, "cooling": {"cop_design": 1.5}},
    ]
    with pytest.raises(DcLoadError) as exc:
        _spec(phases=phases, cooling={})
    assert exc.value.field == "dc_load.phases.1.cooling.cop_design"


def test_a_phase_override_without_a_spec_level_block_is_refused():
    phases = [{"cod": "2027-01-01", "it_mw": 36.0, "cooling": {"type": "evaporative"}}]
    with pytest.raises(DcLoadError, match="set cooling first"):
        _spec(phases=phases)


# ── C13-2: old specs unchanged ───────────────────────────────────────────────

#: The no-cooling network fingerprint and meta-block sha256, computed on master.
#: They moved from 12b600db/fd68474d to 257daf95/a1e052f6 at #2517 (recipe v2:
#: finance out of the solve fingerprint), not in this PR. When a master recipe
#: change moves them again, re-derive them on master.
PINNED = {
    SINGLE: (
        "257daf954bb39f52bb2f82ae00a813fc5efdbbca46427327039c668f3ddde095",
        "bfd84c580e9e5233e51008fad53ee8a1c2aeca4d4ac88886125173fba24c9b8a",
    ),
    STAGED: (
        "a1e052f6e4981a589feafa9c17bf2b482997c87dada20963ce5a54a42c7539ab",
        "b2382f3446394e40b70f29a72f9bdad3803f3d2cecf588b0599e519788b443e7",
    ),
}


@pytest.mark.parametrize("tid", [SINGLE, STAGED])
def test_a_spec_without_cooling_hashes_and_fingerprints_as_on_master(tid, monkeypatch):
    import hashlib

    from services.workflow_tools import _network_input_fingerprint
    from tests.test_energy_hub_template_staged import (
        at_the_nominal_rate,
        before_the_smoothing_mark,
        config_at_the_nominal_rate,
    )
    from tests.test_library_defaults_pack_gas_engine import before_the_engine

    before_the_engine(monkeypatch, T)  # E5-31 moved the gas gensets alone
    spec = _spec(tid, critical_share=0.75)  # the template's share when these were taken
    n = at_the_nominal_rate(_build(spec, tid))  # as before REAL-RATE-1
    before_the_smoothing_mark(n)  # E6-18
    fp = _network_input_fingerprint(
        SimpleNamespace(
            network=n,
            solver_state={
                "solver_config": config_at_the_nominal_rate(T.solver_config(tid))
            },
            user_ts={},
            storage_dir=tempfile.mkdtemp(),
        )
    )
    block = json.dumps(
        meta_block(spec, T._dc_timezone(tid)), sort_keys=True, default=str
    )
    assert (fp, hashlib.sha256(block.encode()).hexdigest()) == PINNED[tid]
    dump = spec.model_dump(mode="json")
    assert "cooling" not in dump and all("cooling" not in p for p in dump["phases"])


def test_a_stored_spec_reloads_with_its_defaults_still_assumed():
    spec = _spec(cooling={"type": "evaporative"})
    again = DataCentreLoadSpec.model_validate(
        json.loads(json.dumps(spec.model_dump(mode="json")))
    )
    assert again.model_dump(mode="json")["cooling"] == {"type": "evaporative"}
    assert P.resolve(again, 0).sources == P.resolve(spec, 0).sources
    assert P.resolve(again, 0).sources["cop_design"] == "assumed"


# ── C13-3 / C13-12: off is byte-identical; idempotent ────────────────────────

STORED = {"type": "evaporative", "storage_mwh_th": 20}


@pytest.mark.parametrize("tid", [SINGLE, STAGED])
@pytest.mark.parametrize("plant", [{}, STORED])
def test_plant_on_then_off_equals_a_never_on_network(tid, plant):
    off, on = _spec(tid), _spec(tid, cooling=plant)
    never = _build(off, tid)
    n = _build(on, tid)
    assert (P.STORE in n.stores.index) == bool(plant)
    T.apply_dc_profile_to_network(n, tid, off)
    _assert_same_network(n, never)


@pytest.mark.parametrize("tid", [SINGLE, STAGED])
def test_apply_twice_and_on_off_on_equal_on(tid):
    on = _spec(tid, cooling=STORED)
    ref = _build(on, tid)
    n = _build(on, tid)
    T.apply_dc_profile_to_network(n, tid, on)
    _assert_same_network(n, ref)
    T.apply_dc_profile_to_network(n, tid, _spec(tid))
    T.apply_dc_profile_to_network(n, tid, on)
    _assert_same_network(n, ref)


def test_evaporative_to_dry_leaves_no_water_cost():
    n = _build(_spec(cooling=STORED))
    assert P.CHARGE in n.links_t.marginal_cost.columns
    dry = _spec(cooling={**STORED, "type": "dry"})
    T.apply_dc_profile_to_network(n, SINGLE, dry)
    _assert_same_network(n, _build(dry))
    assert not n.links_t.marginal_cost.columns.intersection(
        [P.CHARGE, P.DISCHARGE]
    ).size


@pytest.mark.parametrize("before", [None, {}, STORED])
def test_capture_and_restore_put_the_plant_back(before):
    n = _build(_spec(**({} if before is None else {"cooling": before})))
    ref = _build(_spec(**({} if before is None else {"cooling": before})))
    saved_p = n.loads_t.p_set[["it_load", "cooling"]].copy()
    saved = P.capture(n)
    T.apply_dc_profile_to_network(
        n, SINGLE, _spec(cooling={**STORED, "storage_mwh_th": 35})
    )
    n.loads_t.p_set[["it_load", "cooling"]] = saved_p
    P.restore(n, saved)
    _assert_same_network(n, ref)


def test_a_failed_update_rolls_the_plant_back(monkeypatch):
    from services import dc_load_update as U

    n = _build(_spec(cooling=STORED))
    ref = _build(_spec(cooling=STORED))
    saved = P.capture(n)
    real = T.apply_dc_profile_to_network

    def boom(net, *a, **k):
        real(net, *a, **k)
        raise RuntimeError("write failed")

    monkeypatch.setattr(T, "apply_dc_profile_to_network", boom)
    with pytest.raises(RuntimeError):
        U._matches_spec(
            n,
            T,
            SINGLE,
            _spec(cooling={**STORED, "storage_mwh_th": 5}),
            None,
            n.loads_t.p_set[["it_load", "cooling"]].copy(),
        )
    assert saved["stores"].equals(n.stores.loc[[P.STORE]])
    _assert_same_network(n, ref)


# ── acceptance 2: cooling load from IT heat ÷ COP(T), PUE not read ───────────

PLANT = {
    "cop_slope_per_k": 0.3,
    "cop_design_temp_c": 14.0,
    "free_cooling_below_c": 16.0,
}


def _eff(spec, n):
    tz = T._dc_timezone(SINGLE)
    plant = P.resolve(spec, 0).plant
    return P.efficiency(
        plant, P.heat_rejection_c(plant, P._ambient(spec, n.snapshots, tz))
    )


def test_cooling_load_is_it_heat_over_cop_and_pue_is_not_read():
    a = _spec(cooling=PLANT)
    b = _spec(
        cooling=PLANT,
        pue_at_design=1.6,
        pue_temperature_slope_per_k=0.05,
        critical_share=0.5,
    )
    na, nb = _build(a), _build(b)
    _assert_same_network(
        na, nb
    )  # neither PUE nor the critical share reaches the network
    heat = P.it_heat_mw(a, na.snapshots, 36.0, T._dc_timezone(SINGLE))
    eff = _eff(a, na)
    assert eff.min() < 5.0 and eff.max() == pytest.approx(
        25.0
    )  # COP(T) and free cooling both occur
    np.testing.assert_allclose(na.loads_t.p_set["it_load"].to_numpy(), heat)
    np.testing.assert_allclose(na.loads_t.p_set["cooling"].to_numpy(), heat / eff)
    assert (
        P.BUS not in na.buses.index
        and na.links.index.intersection([P.CHARGE, P.DISCHARGE]).empty
    )


def test_cop_and_free_cooling_at_their_boundaries():
    plant = CoolingPlantSpec(
        cop_design=5.0,
        cop_min=2.0,
        cop_slope_per_k=0.5,
        cop_design_temp_c=20.0,
        free_cooling_below_c=12.0,
        free_cooling_fan_mw_e_per_mw_th=0.05,
    )
    np.testing.assert_allclose(
        P.cop(plant, np.array([19.0, 20.0, 22.0, 26.0, 30.0])),
        [5.0, 5.0, 4.0, 2.0, 2.0],
    )
    assert P.free_cooling(plant, np.array([12.0]))[0]
    assert not P.free_cooling(plant, np.array([np.nextafter(12.0, 13.0)]))[0]
    np.testing.assert_allclose(P.efficiency(plant, np.array([12.0, 22.0])), [20.0, 4.0])
    evap = plant.model_copy(
        update={"type": "evaporative", "wet_bulb_depression_k": 7.0}
    )
    np.testing.assert_allclose(P.heat_rejection_c(evap, np.array([30.0])), [23.0])
    np.testing.assert_allclose(P.heat_rejection_c(plant, np.array([30.0])), [30.0])
    assert P.water_l_per_mwh_th(evap) == 1800.0 and P.water_l_per_mwh_th(plant) == 0.0


# ── C13-8: every electric reader sees the plant's electricity on `cooling` ──


def test_named_and_bus_readers_see_the_plant_electricity():
    from services.adequacy.dc_backup import critical_loads
    from services.adequacy.site_peak import _fixed_load, electric_loads, named_load

    spec = _spec(cooling={**STORED, "cop_design": 4.4})
    n = _build(spec)
    want = n.loads_t.p_set["it_load"] / _eff(spec, n)
    np.testing.assert_allclose(named_load(n, ["cooling"]), want.to_numpy())
    assert set(electric_loads(n)) == set(
        n.loads.index
    )  # no thermal Load on the network
    assert P.BUS not in set(n.loads.bus)
    island = T._base_island(SINGLE, None)
    assert "cooling" in critical_loads(island) or "it_load" in critical_loads(island)
    np.testing.assert_allclose(
        _fixed_load(n).to_numpy(),
        n.loads_t.p_set[["it_load", "cooling", "offices"]].sum(axis=1).to_numpy(),
    )


# ── C13-4: the chiller cap ───────────────────────────────────────────────────


def _hot(**extra):
    """A plant whose COP reaches its floor in the afternoon and sits above it
    at night (ambient 25 ± 6 K diurnal)."""
    return {
        "ambient_annual_mean_c": 25.0,
        "ambient_seasonal_amplitude_k": 0.0,
        "ambient_diurnal_amplitude_k": 6.0,
        "cooling": {
            "cop_design": 6.0,
            "cop_design_temp_c": 22.0,
            "cop_slope_per_k": 0.5,
            "cop_min": 3.0,
            "chiller_mw_th": 45.0,
            "storage_mwh_th": 30.0,
            **extra,
        },
    }


def _thermal_bound(n):
    """The most the plant can reject per snapshot: IT heat plus the most it may charge."""
    eff = n.links_t.efficiency[P.CHARGE]
    charge = n.links.at[P.CHARGE, "p_nom"] * n.links_t.p_max_pu[P.CHARGE] * eff
    return n.loads_t.p_set["it_load"] + charge, eff


def test_thermal_output_never_exceeds_the_chiller_capacity():
    n = _solve(_build(_spec(**_hot())))
    assert (P.flows(n)["heat_removed"] <= 45.0 + 1e-6).all()
    bound, eff = _thermal_bound(n)
    floor, above = eff == 3.0, eff > 3.0
    assert floor.any() and above.any()
    np.testing.assert_allclose(bound[floor], 45.0)
    np.testing.assert_allclose(bound[above], 45.0)


def test_heat_above_capacity_forces_the_store_to_discharge():
    spec = _spec(cooling={"chiller_mw_th": 34.2, "storage_mwh_th": 10.0})
    n = _build(spec)
    heat = n.loads_t.p_set["it_load"]
    floor = n.links.at[P.DISCHARGE, "p_nom"] * n.links_t.p_min_pu[P.DISCHARGE]
    np.testing.assert_allclose(floor, (heat - 34.2).clip(lower=0.0))
    _solve(n)
    assert (P.flows(n)["heat_removed"] <= 34.2 + 1e-6).all()


def _staged_phases(per_phase):
    preset = T.dc_load_preset(STAGED, None)["phases"]
    return [
        {**dict(p), **({"cooling": per_phase[i]} if i in per_phase else {})}
        for i, p in enumerate(preset)
    ]


def test_staged_later_phase_keeps_its_own_smaller_cap():
    phases = _staged_phases({1: {"chiller_mw_th": 30.0, "storage_mwh_th": 200.0}})
    spec = _spec(
        STAGED, phases=phases, cooling={"chiller_mw_th": 60.0, "storage_mwh_th": 10.0}
    )
    n = _build(spec, STAGED)
    bound, _ = _thermal_bound(n)
    heat = n.loads_t.p_set["it_load"]
    years = list(n.investment_periods)
    under = heat < 30.0
    np.testing.assert_allclose(bound.loc[years[1]][under.loc[years[1]]], 30.0)
    for y in (years[0], years[2]):
        np.testing.assert_allclose(bound.loc[y], 60.0)
    e = n.stores.at[P.STORE, "e_nom"] * n.stores_t.e_max_pu[P.STORE]
    np.testing.assert_allclose(e.loc[years[1]], 200.0)
    np.testing.assert_allclose(e.loc[years[0]], 10.0)


# ── C13-5: one water figure ──────────────────────────────────────────────────


def test_water_cost_and_volume_come_from_the_same_solved_flows():
    spec = _spec(
        **_hot(
            type="evaporative",
            water_l_per_mwh_th=1700.0,
            water_price_eur_per_m3=3.5,
            wet_bulb_depression_k=6.0,
        )
    )
    n = _solve(_build(spec))
    w = n.snapshot_weightings["objective"]
    gw = n.snapshot_weightings["generators"]
    lp = sum(
        float((n.links_t.p0[c] * n.links_t.marginal_cost[c] * w).sum())
        for c in (P.CHARGE, P.DISCHARGE)
    )
    # The base heat's water: IT heat and, no hour being free here, the chiller's electricity.
    base = n.loads_t.p_set["it_load"] + n.loads_t.p_set["cooling"]
    constant = float((base * gw).sum()) * 1.7 * 3.5
    out = P.outputs(n)["periods"]["ALL"]
    assert out["water_m3"] > 0
    assert out["water_cost_eur"] == pytest.approx(lp + constant, rel=1e-9)
    assert out["water_cost_eur"] / 3.5 == pytest.approx(out["water_m3"], rel=1e-12)
    # From the solved flows, not from Q(t): the store's losses add heat rejected.
    assert out["water_m3"] > constant / 3.5


def test_the_template_counts_the_compressors_heat():
    """E6-05: the finding's three figures, recomputed by hand hour by hour."""
    s = T.dc_load_spec("eh_datacenter", {"cooling": {"type": "evaporative"}})
    out = P.outputs(T.build_eh_datacenter(load_spec=s))
    p = out["periods"]["ALL"]
    assert p["water_m3"] == pytest.approx(572_054, abs=1)
    assert p["water_cost_eur"] == pytest.approx(1_144_108, abs=1)
    assert p["wue_l_per_kwh"] == pytest.approx(2.011, abs=5e-4)
    ratio = s.cooling.free_cooling_fan_mw_e_per_mw_th
    assert any(f"up to {ratio:g} of the heat in free" in x for x in out["notes"])


def _steady(free: bool, fan=0.04, cop=5.0):
    """One plant with storage where a MWh charged and discharged meets one efficiency."""
    cold = {"free_cooling_below_c": 60.0 if free else -60.0}
    spec = _spec(
        cooling={
            "type": "evaporative",
            "cop_design": cop,
            "cop_min": cop,
            "storage_mwh_th": 20.0,
            "storage_loss_per_h": 0.0,
            "free_cooling_fan_mw_e_per_mw_th": fan,
            **cold,
        }
    )
    return _build(spec), spec.cooling


@pytest.mark.parametrize("free", [True, False])
def test_the_store_pays_for_the_water_it_moves(free):
    n, plant = _steady(free)
    price = plant.water_l_per_mwh_th / 1000 * plant.water_price_eur_per_m3
    charge = n.links_t.marginal_cost[P.CHARGE]
    discharge = n.links_t.marginal_cost[P.DISCHARGE]
    eff, work = (25.0, 0.0) if free else (5.0, 1.0)
    assert charge.to_numpy() == pytest.approx((eff + work) * price)
    assert discharge.to_numpy() == pytest.approx(-(1 + work / eff) * price)
    # 1 MWh of cold in and out: no water of its own
    assert (charge / eff + discharge).abs().max() < 1e-12
    f0 = P.flows(n)["heat_rejected"]
    p0 = pd.DataFrame(0.0, index=n.snapshots, columns=[P.CHARGE, P.DISCHARGE])
    p0.iloc[0] = [1.0 / eff, 0.0]
    p0.iloc[1] = [0.0, 1.0]
    n.links_t.p0 = p0
    moved = P.flows(n)["heat_rejected"] - f0
    assert moved.iloc[0] == pytest.approx(1 + work / eff)
    assert moved.iloc[1] == pytest.approx(-(1 + work / eff))


@pytest.mark.parametrize("storage", [0.0, 20.0])
def test_a_chiller_as_efficient_as_free_cooling_counts_as_a_chiller(storage):
    """The network can't tell the two apart: the higher water figure stands, in the LP too."""
    n = _build(
        _spec(
            cooling={
                "type": "evaporative",
                "cop_design": 5.0,
                "cop_min": 3.0,
                "free_cooling_fan_mw_e_per_mw_th": 0.2,
                "storage_mwh_th": storage,
            }
        )
    )
    f = P.flows(n)
    heat = n.loads_t.p_set["it_load"] + n.loads_t.p_set["cooling"]
    assert f["heat_rejected"].to_numpy() == pytest.approx(heat.to_numpy())
    if storage:
        eff = 1.0 / n.links_t.efficiency[P.DISCHARGE]
        cost = n.links_t.marginal_cost[P.CHARGE]
        price = cost / (eff + 1.0)
        assert price.max() == pytest.approx(price.min()) and price.min() > 0


@pytest.mark.parametrize(
    ("fan", "told_apart"),
    [
        (0.5, True),  # free cooling at 2, below every chiller hour
        (1 / 3, False),  # at cop_min
        (0.2, False),  # at cop_design
        (0.1, True),  # at 10, above
        (1 / (3 * (1 - 5e-10)), False),  # a rounding error beyond either end
        (1 / (5 * (1 + 5e-10)), False),
    ],
)
def test_the_modes_are_told_apart_only_outside_the_chillers_range(fan, told_apart):
    plant = {
        "type": "evaporative",
        "cop_design": 5.0,
        "cop_min": 3.0,
        "free_cooling_fan_mw_e_per_mw_th": fan,
    }
    ratio = P._fan_ratio(_spec(cooling=plant).cooling)
    assert ratio == (fan if told_apart else None)


def test_a_free_cooling_hour_is_told_within_a_rounding_error():
    """A fan ratio of 0.1 beside a design COP of 5: 1 / 0.1 up to its last digits."""
    eff = pd.Series(
        [10.0, 10.0 * (1 + 5e-10), 10.0 * (1 - 5e-10), 10.0 * (1 + 5e-9), 5.0]
    )
    hours = P._chiller_hours(eff, pd.Series(0.1, index=eff.index))
    assert hours.tolist() == [0.0, 0.0, 0.0, 1.0, 1.0]


def test_an_hours_mode_is_read_from_the_demand_written_not_the_one_served():
    n = _build(_spec(cooling={"type": "evaporative"}))
    want = P.flows(n)["heat_rejected"]
    served = n.loads_t.p_set[["it_load", "cooling"]].copy()
    served.iloc[0] = 0.0  # nothing served: no heat and no 0 / 0
    served.iloc[1, 1] = 0.0  # cooling shed, the heat still there
    n.loads_t.p = served
    got = P.flows(n)["heat_rejected"]
    assert got.iloc[0] == 0.0 and np.isfinite(got).all()
    assert got.iloc[1] == pytest.approx(served.iloc[1, 0])
    assert got.iloc[2:].equals(want.iloc[2:])


def test_an_hour_without_heat_and_store_rejects_nothing():
    n = _build(_spec(cooling={"type": "evaporative"}))
    n.loads_t.p_set.iloc[0] = 0.0
    assert P.flows(n)["heat_rejected"].iloc[0] == 0.0


def test_each_period_reads_its_own_fan_ratio():
    raw = {"cooling": {"type": "evaporative", "free_cooling_below_c": 60.0}}
    preset = T.dc_load_preset("eh_datacenter_staged")["phases"]
    raw["phases"] = [
        {**p, "cooling": {"free_cooling_fan_mw_e_per_mw_th": 0.02 * (i + 1)}}
        for i, p in enumerate(preset)
    ]
    spec = T.dc_load_spec("eh_datacenter_staged", raw)
    n = T.build_eh_datacenter_staged(load_spec=spec)
    f = P.flows(n)
    assert len(set(n.meta[P.META_KEY]["free_cooling_fan_ratio"].values())) > 1
    assert f["heat_rejected"].equals(f["it"])  # every hour is free in every period


def test_the_note_reads_only_the_phases_that_use_water():
    meta = {
        "water_l_per_mwh_th": {"2027": 1700.0, "2030": 0.0},
        "free_cooling_fan_ratio": {"2027": 0.04, "2030": 0.15},
    }
    (note,) = P._heat_notes(meta)
    assert "up to 0.04 of the heat in free-cooling hours" in note
    meta["free_cooling_fan_ratio"]["2027"] = None  # as efficient as the chiller
    (note,) = P._heat_notes(meta)
    assert "counts free-cooling hours as chiller hours" in note
    dry = {"water_l_per_mwh_th": {"ALL": 0.0}}  # saved before, and without water
    assert P._heat_notes(dry) == []


def test_a_network_saved_before_keeps_its_figure_and_says_what_it_leaves_out():
    n = _build(_spec(cooling={"type": "evaporative"}))
    del n.meta[P.META_KEY]["free_cooling_fan_ratio"]
    f, out = P.flows(n), P.outputs(n)
    assert f["heat_rejected"].equals(f["it"])
    assert any("leaves out the chiller's own heat" in x for x in out["notes"])
    assert not any("in free-cooling hours" in x for x in out["notes"])
    now = P.outputs(_build(_spec(cooling={"type": "evaporative"})))["notes"]
    assert not any("leaves out the chiller's own heat" in x for x in now)


def test_a_dry_plant_uses_no_water():
    n = _solve(_build(_spec(**_hot())))
    out = P.outputs(n)
    assert not any("own heat" in x for x in out["notes"])  # no water, nothing left out
    out = out["periods"]["ALL"]
    assert out["water_m3"] == 0.0 and out["wue_l_per_kwh"] == 0.0
    assert n.links_t.marginal_cost.columns.intersection([P.CHARGE, P.DISCHARGE]).empty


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
    _solve(_build(_spec(cooling={"chiller_mw_th": 34.2, "storage_mwh_th": 10.0})))


def _covers(heat, storage=5.0, loss=0.0, cap=10.0, hours=None):
    plant = CoolingPlantSpec(
        chiller_mw_th=cap, storage_mwh_th=storage, storage_loss_per_h=loss
    )
    res = P.Resolved(plant, {}, {"chiller_mw_th": "x"})
    heat = np.asarray(heat, dtype=float)
    return P._storage_covers(
        P.PhaseSeries(0, res, heat, heat, heat, heat > 0, cap),
        np.ones(len(heat)) if hours is None else np.asarray(hours, float),
    )


def test_storage_check_is_cyclic_with_losses():
    assert _covers([8, 8, 12, 12])  # 4 MWh spare covers 4 MWh short
    assert not _covers([9, 9, 12, 12])  # 2 spare, 4 short
    assert not _covers([2, 2, 16, 16])  # 12 short is above the 5 MWh store
    assert not _covers([8, 8, 12, 12], loss=0.5)  # the losses eat the margin
    assert _covers(
        [7, 7, 12, 12], loss=0.01, storage=50.0
    )  # spare beats short plus losses


def test_storage_check_settles_under_a_slow_loss_without_filling():
    # The store never refills to the top: the affine fixed point decides.
    heat = [9.9] * 20 + [10.5] * 2
    assert _covers(heat, storage=50.0, loss=1e-6)
    assert not _covers([9.99] * 20 + [10.5] * 2, storage=50.0, loss=1e-6)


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
    in_cap_bare = float(P.flows(bare)["electricity"][capped].sum())
    in_cap_stored = float(P.flows(stored)["electricity"][capped].sum())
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
    idx = n.snapshots
    n.add("Load", "it_load", bus="dc_mv", p_set=pd.Series([10.3, 0.0, 7.7], index=idx))
    n.add(
        "Load",
        "cooling",
        bus="dc_mv",
        p_set=pd.Series([10.3 / 4.2, 0.0, 7.7 / 25.0], index=idx),
    )
    eff = pd.Series([4.2, 3.1, 25.0], index=idx)
    n.add("Link", P.CHARGE, bus0="dc_mv", bus1=P.BUS, p_nom=10.0, efficiency=eff)
    n.add(
        "Link", P.DISCHARGE, bus0=P.BUS, bus1="dc_mv", p_nom=10.0, efficiency=1.0 / eff
    )
    n.links_t.p0 = pd.DataFrame(
        {P.CHARGE: [0.0, 0.5, 0.0], P.DISCHARGE: [2.1, 0.0, 0.0]}, index=idx
    )
    n.meta[P.META_KEY] = {
        "water_l_per_mwh_th": {"ALL": 1650.0},
        "water_price_eur_per_m3": {"ALL": 2.5},
        "ups_distribution_loss_share": 0.04,
        "chiller_mw_th": {"ALL": 12.0},
        "assumed": {"ALL": ["cop_min"]},
        "free_cooling_fan_ratio": {"ALL": 0.04},
    }
    return n


def test_pue_and_wue_literals():
    out = P.outputs(_hand_network())
    it = np.array([10.3, 0.0, 7.7]) / 1.04
    el = np.array([10.3 / 4.2 - 2.1 / 4.2, 0.5, 7.7 / 25.0])
    assert out["pue_hourly"][1] is None
    assert out["pue_hourly"][0] == pytest.approx((10.3 + el[0]) / it[0])
    assert out["pue_hourly"][2] == pytest.approx((7.7 + el[2]) / it[2])
    it_mwh = 2 * it[0] + 3 * it[2]
    p = out["periods"]["ALL"]
    # The idle hour's charging counts in the period's PUE.
    assert p["pue"] == pytest.approx(
        (2 * (10.3 + el[0]) + 2 * el[1] + 3 * (7.7 + el[2])) / it_mwh
    )
    # Chiller hours also reject the chiller's electricity; the last hour (1 / 0.04) is free cooling.
    rejected = np.array([10.3 - 2.1 + el[0], 0.5 * 3.1 + el[1], 7.7])
    water_l = 1650.0 * float(np.dot([2.0, 2.0, 3.0], rejected))
    assert p["water_m3"] == pytest.approx(water_l / 1000)
    assert p["water_cost_eur"] == pytest.approx(water_l / 1000 * 2.5)
    assert p["wue_l_per_kwh"] == pytest.approx(water_l / (it_mwh * 1000))
    assert p["chiller_mw_th"] == 12.0 and p["assumed"] == ["cop_min"]
    json.dumps(out, allow_nan=False)
    assert any("charges the chilled-water store" in s for s in out["notes"])
    # S2a (GK A S2-2): peak readers read the plant with no storage dispatch.
    assert any(
        "with no storage dispatch, not the PUE at design" in s for s in out["notes"]
    )


def test_outputs_without_a_plant_are_none():
    assert P.outputs(_build(_spec())) is None


def test_auto_sized_chiller_and_assumed_fields_reach_the_outputs():
    spec = _spec(cooling={"type": "evaporative"})
    n = _solve(_build(spec))
    p = P.outputs(n)["periods"]["ALL"]
    assert p["chiller_mw_th"] == pytest.approx(
        1.1 * float(n.loads_t.p_set["it_load"].max())
    )
    assert "chiller_mw_th" in p["assumed"] and "type" not in p["assumed"]


def test_staged_outputs_are_per_period():
    n = _solve(_build(_spec(STAGED, cooling={"type": "evaporative"}), STAGED))
    out = P.outputs(n)
    assert sorted(out["periods"]) == sorted(str(y) for y in n.investment_periods)
    assert all(v["pue"] > 1.0 and v["water_m3"] > 0 for v in out["periods"].values())


def test_hours_without_it_load_give_null_pue_in_json():
    spec = _spec(
        utilisation="ai_training",
        ai_workload={"idle_share": 0.0, "idle_hours_per_day": 2},
        cooling={},
    )
    n = _solve(_build(spec))
    out = P.outputs(n)
    assert sum(v is None for v in out["pue_hourly"]) == 2 * 7
    assert (
        math.isfinite(out["periods"]["ALL"]["pue"])
        and out["periods"]["ALL"]["pue"] > 1.0
    )
    json.dumps(out, allow_nan=False)


# ── C13-9: curtailment ───────────────────────────────────────────────────────


def test_curtailing_cooling_with_the_plant_on_is_refused():
    with pytest.raises(DcLoadError) as exc:
        _spec(cooling={}, curtailable_share=0.1)
    assert exc.value.field == "dc_load.curtailable_share"


def test_curtailment_with_the_plant_off_is_unchanged():
    spec = _spec(curtailable_share=0.1)
    n = _build(spec)
    assert P.META_KEY not in n.meta
    facility = n.loads_t.p_set["it_load"] + n.loads_t.p_set["cooling"]
    plain = _build(_spec())
    np.testing.assert_allclose(
        n.loads_t.p_set["it_load"], plain.loads_t.p_set["it_load"]
    )
    typed = _build(_spec(curtailable_share=0.1, critical_share=0.85))
    np.testing.assert_allclose(typed.loads_t.p_set["it_load"], 0.85 * facility)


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
    assert cop["value"] == (
        f"{years[0]}: 5 (assumed) · {years[1]}: 4.5 this phase · "
        f"{years[2]}: 5 (assumed)"
    )
    assert cop["source"] == "mixed" and cop["note"].startswith("assumed")
    kind = rows["cooling plant: cooling type"]
    assert kind["source"] == "entered" and "all phases" in kind["value"]
    assert (
        rows["cooling plant: chiller capacity (MW thermal)"]["value"].count(
            "auto-sized (assumed)"
        )
        == 3
    )
    assert (
        "critical share and PUE at design are not read"
        in rows["cooling plant: cooling load"]["note"]
    )
    peak = rows["cooling plant: peak facility MW"]
    assert peak["value"] == "the plant's hourly electricity with no storage dispatch"
    assert peak["source"] == "modelled"


def test_ledger_without_cooling_has_no_plant_rows():
    assert not any(r["item"].startswith("cooling plant") for r in ledger(_spec(), None))


# ── GK A redesign checks D1..D6 ──────────────────────────────────────────────


def test_d1_no_charge_headroom_where_heat_is_above_capacity():
    n = _solve(_build(_spec(cooling={"chiller_mw_th": 34.2, "storage_mwh_th": 10.0})))
    heat = n.loads_t.p_set["it_load"]
    over = heat > 34.2
    assert over.any()
    assert (n.links_t.p_max_pu[P.CHARGE][over] == 0).all()
    assert (n.links_t.p_max_pu[P.CHARGE] >= 0).all()
    assert (n.links_t.p0[P.CHARGE][over].abs() <= 1e-9).all()
    assert (n.links_t.p0[P.DISCHARGE][over] >= heat[over] - 34.2 - 1e-6).all()


def test_d1_solved_thermal_output_within_each_periods_cap():
    phases = _staged_phases({1: {"chiller_mw_th": 30.0, "storage_mwh_th": 200.0}})
    spec = _spec(
        STAGED, phases=phases, cooling={"chiller_mw_th": 60.0, "storage_mwh_th": 10.0}
    )
    n = _solve(_build(spec, STAGED))
    removed = P.flows(n)["heat_removed"]
    years = list(n.investment_periods)
    assert (removed.loc[years[1]] <= 30.0 + 1e-6).all()
    for y in (years[0], years[2]):
        assert (removed.loc[y] <= 60.0 + 1e-6).all()


def test_d2_energy_balance_nets_the_storage_links():
    n = _solve(_build(_spec(cooling={**STORED, "storage_mwh_th": 40.0})))
    w = n.snapshot_weightings["generators"]
    f = P.flows(n)
    eff = n.links_t.efficiency
    # The plant's electricity is what the loads and the two links take from dc_mv.
    at_mv = n.loads_t.p["cooling"] + n.links_t.p0[P.CHARGE] + n.links_t.p1[P.DISCHARGE]
    np.testing.assert_allclose(f["electricity"], at_mv, atol=1e-6)
    np.testing.assert_allclose(
        n.links_t.p1[P.DISCHARGE], -n.links_t.p0[P.DISCHARGE] * eff[P.DISCHARGE]
    )
    # Every bus balances, the chilled-water bus included.
    balance = n.statistics.energy_balance(
        aggregate_across_components=True, groupby=["bus"]
    )
    assert float(balance.abs().max()) < 1e-3 * float(w.sum())
    # Facility electricity (IT, plant, offices) is the grid import plus local supply.
    supply = (
        n.links_t.p1["grid_import"].mul(-1) if "grid_import" in n.links.index else 0
    )
    facility = (
        n.loads_t.p_set["it_load"] + f["electricity"] + n.loads_t.p["offices"]
    ) * w
    assert float(facility.sum()) > 0 and float((supply * w).sum()) > 0


def _flat(storage, loss):
    """A plant at one efficiency every hour, flat prices, no import cap."""
    spec = _spec(
        ambient_seasonal_amplitude_k=0.0,
        ambient_diurnal_amplitude_k=0.0,
        ambient_annual_mean_c=20.0,
        cooling={
            "type": "evaporative",
            "storage_mwh_th": storage,
            "storage_loss_per_h": loss,
        },
    )
    n = _build(spec)
    n.links.loc["grid_import", "p_nom"] = 200.0
    if "grid_supply" in n.generators_t.marginal_cost.columns:
        n.generators_t.marginal_cost["grid_supply"] = 50.0
    return _solve(n)


def test_d3_no_phantom_arbitrage():
    bare, stored = _flat(0.0, 0.01), _flat(40.0, 0.01)
    assert stored.links_t.efficiency[P.CHARGE].nunique() == 1
    throughput = float(stored.links_t.p0[P.DISCHARGE].abs().sum())
    assert throughput < 1e-6
    assert stored.objective == pytest.approx(bare.objective, rel=1e-9, abs=1e-3)


def test_d3_discharge_never_injects_more_than_the_cooling_it_spares():
    n, _ = _capped_run(60.0)
    inject = -n.links_t.p1[P.DISCHARGE]
    assert (inject <= n.loads_t.p_set["cooling"] + 1e-6).all()


def test_d4_storage_off_on_off_equals_a_no_storage_build():
    plain = _spec(cooling={"type": "evaporative"})
    n = _build(plain)
    T.apply_dc_profile_to_network(n, SINGLE, _spec(cooling=STORED))
    assert {P.CHARGE, P.DISCHARGE} <= set(n.links.index)
    T.apply_dc_profile_to_network(n, SINGLE, plain)
    for name, table in (
        (P.CHARGE, n.links),
        (P.DISCHARGE, n.links),
        (P.STORE, n.stores),
        (P.BUS, n.buses),
    ):
        assert name not in table.index
    for df in n.components["Link"].dynamic.values():
        assert not df.columns.intersection([P.CHARGE, P.DISCHARGE]).size
    _assert_same_network(n, _build(plain))


def _bound(storage, loss=0.1):
    """Heat 6 then 14 MW on a 10 MW plant: the store needs 4 ÷ (1 − loss) MWh."""
    plant = CoolingPlantSpec(
        chiller_mw_th=10.0, storage_mwh_th=storage, storage_loss_per_h=loss
    )
    res = P.Resolved(plant, {}, {"chiller_mw_th": "dc_load.cooling.chiller_mw_th"})
    heat = np.array([5.0, 14.0])
    return P.PhaseSeries(0, res, heat, heat, np.full(2, 4.0), heat < 0, 10.0)


def test_d5_storage_boundary_with_losses():
    need = 4.0 / 0.9
    P._check_feasible(_bound(need + 1e-6), np.ones(2), "")
    with pytest.raises(DcLoadError, match="cannot remove the IT heat") as exc:
        P._check_feasible(_bound(need - 1e-6), np.ones(2), "")
    assert exc.value.field == "dc_load.cooling.chiller_mw_th"


@pytest.mark.parametrize("bad", [np.nan, np.inf])
def test_d5_non_finite_inputs_refuse_promptly(bad):
    s = _bound(10.0)
    s.heat = np.array([5.0, bad])
    assert P._storage_covers(s, np.ones(2)) is False
    with pytest.raises(DcLoadError, match="not finite") as exc:
        P._check_feasible(s, np.ones(2), "")
    assert exc.value.field == "dc_load.cooling"


def test_d6_a_failed_update_leaves_the_network_as_it_was(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    from routers.campus_electrical import _eh_templates
    from services import project_registry
    from services.adequacy import dc_backup
    from services.dc_load_update import update_dc_load
    from tests.test_dc_load_update import _make

    body = {"cooling": STORED}
    name = _make(client, tmp_path, monkeypatch, SINGLE, "dc13_rb", body)
    d, tpl = project_registry.project_dir(project_row(name)), _eh_templates()
    n = _build(_spec(**body))
    before = _build(_spec(**body))

    def broken(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(dc_backup, "_write_meta", broken)
    it_mw = float(_spec(**body).phases[0].it_mw)
    with pytest.raises(OSError):
        update_dc_load(d, tpl, {"phases": [{"it_mw": it_mw * 0.8}]}, n)
    _assert_same_network(n, before)


# ── mutant-driven pins (S1 review) ───────────────────────────────────────────


def _series(heat, cap, storage=0.0, eff=4.0):
    plant = CoolingPlantSpec(chiller_mw_th=cap, storage_mwh_th=storage)
    res = P.Resolved(plant, {}, {"chiller_mw_th": "dc_load.cooling.chiller_mw_th"})
    heat = np.asarray(heat, dtype=float)
    return P.PhaseSeries(
        0, res, heat, heat * 0 + 20.0, heat * 0 + eff, heat < 0, float(cap)
    )


def test_resolve_without_a_plant_is_refused_by_name():
    with pytest.raises(DcLoadError, match="no cooling plant") as exc:
        P.resolve(_spec(), 0)
    assert exc.value.field == "dc_load.cooling"


def test_an_ambient_that_raises_is_refused_by_name(monkeypatch):
    import services.dc_cooling_plant as mod

    def fake(*a, **k):
        raise ValueError("no weather year")

    monkeypatch.setattr(mod, "ambient_c", fake)
    with pytest.raises(DcLoadError, match="ambient temperature could not be built"):
        _spec(cooling={})


def test_heat_at_the_cap_within_float_noise_is_not_short():
    cap = 10.0
    P._check_feasible(_series([5.0, cap * (1 + 1e-12)], cap), np.ones(2), "")
    P._check_feasible(_series([5.0, cap * (1 + 1e-9)], cap), np.ones(2), "")
    with pytest.raises(DcLoadError, match="no chilled-water storage") as exc:
        P._check_feasible(_series([5.0, cap * (1 + 1e-6)], cap), np.ones(2), "")
    assert exc.value.field == "dc_load.cooling.chiller_mw_th"


def test_the_store_floor_scales_with_its_size():
    # 1e-7 MWh below empty on a 1000 MWh store is rounding, not a shortfall.
    assert not P._pass(np.array([-1000.0 - 1e-7]), np.ones(1), 1.0, 1000.0, 1000.0)[1]
    # Exactly at the floor is not short; below it is.
    assert not P._pass(np.array([-1e-9]), np.ones(1), 1.0, 0.0, 0.0)[1]
    assert P._pass(np.array([-2e-9]), np.ones(1), 1.0, 0.0, 0.0)[1]


def test_a_lossless_store_that_falls_every_cycle_does_not_cover():
    # 2 MWh short, 0.5 MWh spare per cycle: never clipped, never short in one
    # pass from full, but no cyclic path exists.
    assert not _covers([12.0, 9.5], storage=5.0, loss=0.0)


def test_apply_with_a_period_left_uncovered_is_refused():
    spec = _spec(cooling=STORED)
    n = _build(spec)
    with pytest.raises(DcLoadError, match="no phase in service") as exc:
        P.apply(n, spec, [])
    assert exc.value.field == "dc_load.phases"


def test_charge_link_is_sized_to_the_largest_spare_and_never_zero():
    spec = _spec(cooling=STORED)
    n = _build(spec)
    link = n.links.loc[P.CHARGE]
    p_max = n.links_t.p_max_pu[P.CHARGE] * link.p_nom
    assert link.p_nom == pytest.approx(float(p_max.max()))
    assert link.p_nom > 1.0
    # Heat at the cap in every hour: no spare, so a 1 MW link with zero headroom.
    s = P.resolve(spec, 0)
    cap = 10.0
    flat = P.PhaseSeries(
        0,
        s,
        np.full(len(n.snapshots), cap),
        np.full(len(n.snapshots), 20.0),
        np.full(len(n.snapshots), 4.0),
        np.zeros(len(n.snapshots), bool),
        cap,
    )
    P.apply(n, spec, [(slice(None), flat)])
    assert n.links.at[P.CHARGE, "p_nom"] == 1.0
    assert (n.links_t.p_max_pu[P.CHARGE] == 0.0).all()


def test_capture_of_a_non_network_is_none_and_restore_none_is_a_no_op():
    assert P.capture(SimpleNamespace()) is None
    n = _build(_spec(cooling=STORED))
    ref = _build(_spec(cooling=STORED))
    P.restore(n, None)
    _assert_same_network(n, ref)


def test_flows_ignore_served_loads_on_other_snapshots():
    n = _hand_network()
    want = P.outputs(n)
    n.loads_t.p = pd.DataFrame(
        {"it_load": [99.0, 99.0], "cooling": [99.0, 99.0]},
        index=pd.date_range("2030-01-01", periods=2, freq="h"),
    )
    assert json.dumps(P.outputs(n), default=str) == json.dumps(want, default=str)


def test_outputs_on_an_unsolved_network_with_storage():
    n = _build(_spec(cooling=STORED))
    out = P.outputs(n)
    assert out is not None
    f = P.flows(n)
    assert f["electricity"].equals(n.loads_t.p_set["cooling"].astype(float))


def test_an_update_the_plant_cannot_cool_is_refused_by_field_before_the_network(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    from routers.campus_electrical import _eh_templates
    from services import project_registry
    from services.dc_load_update import DcLoadUpdateError, update_dc_load
    from tests.test_dc_load_update import _make

    it_mw = float(_spec().phases[0].it_mw)
    body = {"cooling": {"chiller_mw_th": it_mw * 1.2}}
    name = _make(client, tmp_path, monkeypatch, SINGLE, "dc13_cap", body)
    d, tpl = project_registry.project_dir(project_row(name)), _eh_templates()
    n = _build(_spec(**body))
    before = _build(_spec(**body))
    with pytest.raises(DcLoadUpdateError, match="no chilled-water storage") as exc:
        update_dc_load(d, tpl, {"phases": [{"it_mw": it_mw * 2.0}]}, n)
    assert exc.value.field == "dc_load.cooling.chiller_mw_th"
    assert exc.value.kind == "dc_load_invalid"
    _assert_same_network(n, before)


def test_the_ledger_with_the_plant_on_does_not_describe_the_pue_split():
    on = {r["item"]: r["value"] for r in ledger(_spec(cooling={}), None)}
    off = {r["item"]: r["value"] for r in ledger(_spec(), None)}
    assert "losses are inside PUE" in off["UPS and distribution losses"]
    assert "added to it_load" in on["UPS and distribution losses"]
    assert "cooling the rest of the facility load" in off["load split"]
    assert "the rest of the facility load" not in on["load split"]
    assert "PUE is an output" in on["PUE"]


def test_a_store_check_that_does_not_settle_is_a_refusal(monkeypatch):
    assert _covers([8, 8, 12, 12])
    monkeypatch.setattr(P, "_MAX_PASSES", 1)  # needs a second pass to settle
    assert not _covers([8, 8, 12, 12])


def test_an_undersized_plant_names_the_period_only_when_staged():
    with pytest.raises(DcLoadError) as single:
        _spec(cooling={"chiller_mw_th": 1.0})
    assert re.search(r"at peak\) and there is no", str(single.value))
    phases = _staged_phases({1: {"chiller_mw_th": 1.0}})
    with pytest.raises(DcLoadError) as staged:
        _spec(STAGED, phases=phases, cooling={})
    assert re.search(r"at peak\) in 20\d\d and there is no", str(staged.value))


def test_a_lossy_store_that_never_refills_settles_on_its_fixed_point():
    # From full, the 1 %/h loss outruns the 0.5 MW spare, so the level falls
    # without clipping; it settles near 36 MWh, enough for the 1 MWh deficit.
    heat = [9.5] * 10 + [11.0]
    assert _covers(heat, storage=100.0, loss=0.01)
    # A 50 MWh deficit is beyond that fixed point.
    assert not _covers([9.5] * 10 + [60.0], storage=100.0, loss=0.01)


def test_non_finite_hour_weights_do_not_cover():
    assert not _covers([8, 8, 12, 12], loss=0.01, hours=[1, np.nan, 1, 1])


def test_the_store_check_weights_each_hour():
    # 4 MWh spare against 4 MWh short covers; the same rows at 2 h each in the
    # short hours are 8 MWh short, beyond the 5 MWh store.
    assert _covers([8, 8, 12, 12])
    assert not _covers([8, 8, 12, 12], hours=[1, 1, 2, 2])


def test_flows_read_the_served_loads_of_a_solved_run():
    n = _hand_network()
    planned = P.outputs(n)
    n.loads_t.p = n.loads_t.p_set[["it_load", "cooling"]] * 0.5
    served = P.outputs(n)
    assert json.dumps(served, default=str) != json.dumps(planned, default=str)


def test_each_period_mask_selects_its_own_snapshots():
    n = _build(_spec(STAGED, cooling={}), STAGED)
    level = n.snapshots.get_level_values(0)
    masks = dict(P._periods(n))
    assert list(masks) == [str(p) for p in pd.unique(level)]
    for p in pd.unique(level):
        assert (masks[str(p)] == (level == p)).all()


@pytest.mark.parametrize("cooling", [{"type": "dry"}, STORED])
def test_the_architecture_screen_reads_it_and_pue_from_the_plant(cooling):
    from services import dc_architecture as A

    spec = _spec(cooling=cooling)
    n = _build(spec)
    out = A.compare(
        n,
        spec,
        own_set=False,
        timezone=None,
        years=10,
        it_mw=100.0,
        island=None,
        energy_price_per_mwh=80.0,
    )
    own = next(v for v in out["variants"] if v["own"])
    w = n.snapshot_weightings["generators"]
    it = n.loads_t.p_set["it_load"] / (1.0 + spec.ups_distribution_loss_share)
    assert own["it_mwh"] == pytest.approx(float((w * it).sum()))
    plant = P.outputs(n)
    assert own["effective_pue"] == pytest.approx(plant["periods"]["ALL"]["pue"])
    assert "(assumed)" in out["cooling_plant_note"]
    others = [v for v in out["variants"] if not v["own"]]
    assert others and all(v["it_mwh"] > 0 for v in others)


def test_the_architecture_screen_without_the_plant_has_no_plant_note():
    from services import dc_architecture as A

    spec = _spec()
    out = A.compare(
        _build(spec),
        spec,
        own_set=False,
        timezone=None,
        years=10,
        it_mw=100.0,
        island=None,
        energy_price_per_mwh=80.0,
    )
    assert out["cooling_plant_note"] is None


def test_c13_6_a_store_at_the_check_boundary_solves():
    # GK A C13-6, LP half: the smallest store the pre-solve check accepts is
    # enough for the LP, so the check is sufficient, not just necessary.
    def accepted(mwh):
        try:
            _spec(**_hot(chiller_mw_th=34.0, storage_mwh_th=mwh))
        except DcLoadError:
            return False
        return True

    lo, hi = 0.0, 200.0
    assert accepted(hi) and not accepted(lo)
    for _ in range(30):
        mid = (lo + hi) / 2
        lo, hi = (lo, mid) if accepted(mid) else (mid, hi)
    assert hi - lo < 1e-6 and hi > 1.0
    n = _solve(_build(_spec(**_hot(chiller_mw_th=34.0, storage_mwh_th=hi))))
    assert n.links_t.p0[P.DISCHARGE].max() > 0.0


def test_outputs_say_the_base_water_is_not_in_the_cost():
    notes = P.outputs(_hand_network())["notes"]
    assert any(
        "water for the base heat" in x
        and "not in the objective, opex, LCOE or NPV" in x
        for x in notes
    )


def test_the_architecture_pue_check_is_not_applied_with_the_plant_on():
    with pytest.raises(DcLoadError) as exc:
        _spec(architecture="ac", pue_at_design=1.01)
    assert exc.value.field == "dc_load.pue_at_design"
    _spec(architecture="ac", pue_at_design=1.01, cooling={})


def test_the_architecture_peak_keeps_the_plants_hourly_split(monkeypatch):
    from services import dc_architecture as A
    from services.adequacy import site_peak

    seen = []

    def capture(m, island, unset=None):
        seen.append(m.loads_t.p_set[["it_load", "cooling"]].copy())
        return []

    spec = _spec(cooling={"type": "dry"})
    n = _build(spec)
    want = n.loads_t.p_set[["it_load", "cooling"]].copy()
    monkeypatch.setattr(site_peak, "peak_check", capture)
    out = A.compare(
        n,
        spec,
        own_set=False,
        timezone=None,
        years=10,
        it_mw=100.0,
        island=None,
        energy_price_per_mwh=80.0,
    )
    assert len(seen) == len(out["variants"])
    # The own variant's facility load goes to the peak check split as the
    # plant put it on the network (IT heat on it_load), never by critical_share.
    assert any(
        np.allclose(f.to_numpy(), want.to_numpy(), rtol=1e-12, atol=1e-12) for f in seen
    )
    # The screen works on a copy: the project's network is left as it was.
    pd.testing.assert_frame_equal(n.loads_t.p_set[["it_load", "cooling"]], want)
