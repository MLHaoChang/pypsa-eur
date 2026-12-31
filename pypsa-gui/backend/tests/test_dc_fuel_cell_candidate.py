# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""DC study chain 03: the extendable fuel-cell candidate (SOFC on gas, PEM on hydrogen), its pack rows, its cost
selection, its CO2 and its stack replacement in the finance case."""

from __future__ import annotations

import csv
import json
import pathlib
import queue
import threading

import pandas as pd
import pytest
from pypsa.costs import annuity

from project_templates import eh_templates as T
from services.library.defaults_pack.loader import VERSIONS_DIR, load_defaults_pack

NEW, PREV = VERSIONS_DIR / "2026-12-07", VERSIONS_DIR / "2026-12-04"
XLSX = "https://raw.githubusercontent.com/PyPSA/technology-data/refs/tags/v0.14.0/inputs/technology_data_for_el_and_dh.xlsx"
#: technology-data v0.14.0's 2015 -> 2025 EUR factor on the DEA fuel-cell sheets (sheet 12: 1.1 MEUR/MW -> 1469.3834).
FACTOR = 1469.3834 / 1100.0
DC = ("eh_datacenter", "eh_datacenter_staged")


def _spec(tid, kind):
    from models.flex_archetypes import DataCentreLoadSpec

    return DataCentreLoadSpec.model_validate(
        {**T.dc_load_preset(tid), "fuel_cell_candidate": kind}
    )


def _on(tid, kind="sofc"):
    return T.BUILDERS[tid](load_spec=_spec(tid, kind))


def _fc(n):
    return [g for g in n.generators.index if g.startswith("fuel_cell")]


def _solve(n):
    from services.pypsa_service import PyPSAService
    from services.solver_service import SolverConfig, run_simulation

    PyPSAService.set_network(n)
    status, cond = run_simulation(
        SolverConfig(),
        n,
        PyPSAService.get_lock(),
        threading.Event(),
        queue.SimpleQueue(),
        state_update=lambda **kw: None,
    )
    assert status in ("ok", "optimal"), cond
    return n


# ── the pack ───────────────────────────────────────────────────────────────


def test_pack_2026_12_07_is_2026_12_04_plus_the_fuel_cell_rows():
    new = (NEW / "values.csv").read_bytes().splitlines()
    prev = (PREV / "values.csv").read_bytes().splitlines()
    assert new[: len(prev)] == prev
    added = new[len(prev) :]
    assert len(added) == 21  # SOFC: 6 part rows + 5 operating rows; PEM: 6 + 4
    assert all(
        r.startswith((b"sofc.stack.", b"sofc.bop.", b"pemfc.stack.", b"pemfc.bop."))
        for r in added
    )
    for name in ("finance.yaml", "tariffs.json"):
        assert (NEW / name).read_bytes() == (PREV / name).read_bytes(), name
    assert sorted(p.name for p in (NEW / "load_profiles").iterdir()) == sorted(
        p.name for p in (PREV / "load_profiles").iterdir()
    )
    for p in (PREV / "load_profiles").iterdir():
        assert (NEW / "load_profiles" / p.name).read_bytes() == p.read_bytes(), p.name
    new_m, prev_m = (json.loads((d / "manifest.json").read_text()) for d in (NEW, PREV))
    assert (
        new_m["version"] == "2026-12-07"
        and new_m["seeded_from"]["from"] == "2026-12-04"
    )
    keep = ("version", "seeded_from", "fuel_cell_technologies")
    assert {k: v for k, v in new_m.items() if k not in keep} == {
        k: v for k, v in prev_m.items() if k not in ("version", "seeded_from")
    }


def _rows():
    with (NEW / "values.csv").open() as f:
        return {
            r["key"]: r
            for r in csv.DictReader(f)
            if r["technology"] in ("sofc", "pemfc")
        }


def test_every_new_row_has_a_source_and_the_assumed_ones_say_so():
    for key, r in _rows().items():
        assert r["source"] and r["source_year"] == "2026", key
        if r["source"].startswith("assumed"):
            assert r["illustrative"] == "true" and r["note"], key
            assert not r["source_url"], key
        else:
            assert r["source_url"] == XLSX and r["projection_year"] == "2030", key
        assert (r["currency"], r["money_year"]) == (
            ("EUR", "2025") if r["parameter"] == "overnight" else ("", "")
        ), key
    # The stack's share and life are the assumed rows; the cost split is flagged illustrative too.
    assumed = {k for k, r in _rows().items() if r["source"].startswith("assumed")}
    assert assumed == {"sofc.stack.lifetime", "pemfc.stack.lifetime"}
    assert {k for k, r in _rows().items() if r["illustrative"] == "true"} == assumed | {
        f"{t}.{p}.overnight" for t in ("sofc", "pemfc") for p in ("stack", "bop")
    }


@pytest.mark.parametrize(
    "tech,meur,life,fom,eta",
    [("sofc", 2.0, 20.0, 0.05, 0.60), ("pemfc", 1.1, 10.0, 0.05, 0.50)],
)
def test_pack_rows_carry_the_dea_sheet_values(tech, meur, life, fom, eta):
    pack = load_defaults_pack("2026-12-07")
    parts = {p.part: p for p in pack.cost_parts(tech)}
    assert set(parts) == {"stack", "bop"}
    total = parts["stack"].overnight.value + parts["bop"].overnight.value
    assert total == pytest.approx(meur * 1e6 * FACTOR, rel=1e-6)  # EUR/MW, 2025 EUR
    assert parts["stack"].overnight.value == pytest.approx(0.30 * total, rel=1e-6)
    assert parts["bop"].lifetime.value == life and parts["stack"].lifetime.value == 5.0
    assert (
        parts["stack"].fom_share.value
        == parts["bop"].fom_share.value
        == pytest.approx(fom)
    )
    assert parts["stack"].efficiency.value == pytest.approx(eta)
    v = lambda p: pack.value(f"{tech}.stack.{p}").value  # noqa: E731
    if tech == "sofc":
        assert (
            v("min_load"),
            v("start_time_cold"),
            v("efficiency_degradation"),
        ) == pytest.approx((0.70, 25.0, 0.08))
    else:
        assert (v("min_load"), v("efficiency_min_load")) == pytest.approx((0.10, 0.35))


# ── the template candidate ─────────────────────────────────────────────────


def test_the_template_reads_the_new_pack():
    assert T.TEMPLATE_PACK_VERSION == "2026-12-25"


@pytest.mark.parametrize("tid", DC)
def test_the_candidate_is_off_unless_the_toggle_names_a_kind(tid):
    from models.flex_archetypes import DataCentreLoadSpec

    raw = dict(T.dc_load_preset(tid))
    assert not _fc(T.BUILDERS[tid]())
    assert not _fc(
        T.BUILDERS[tid](
            load_spec=DataCentreLoadSpec.model_validate(
                {**raw, "fuel_cell_candidate": None}
            )
        )
    )
    assert "fuel_cell_candidate" not in DataCentreLoadSpec.model_validate(
        raw
    ).model_dump(mode="json")
    with pytest.raises(ValueError):
        DataCentreLoadSpec.model_validate({**raw, "fuel_cell_candidate": "alkaline"})
    assert not any(
        "fuel_cell" in str(r.get("entity", "")) for r in T.template_meta(tid)["ledger"]
    )
    for kind in ("sofc", "pem"):
        ledger = T.template_meta(tid, load_spec=_spec(tid, kind))["ledger"]
        items = {
            r["item"]
            for r in ledger
            if str(r.get("entity", "")).startswith("fuel_cell")
        }
        assert {
            "fuel_cell_stack_life",
            "fuel_cell_stack_share",
            "fuel_cell_fuel_price",
        } <= items, (tid, kind)
        assert ("fuel_cell_efficiency_degradation" in items) == (kind == "sofc")
        assert all(
            r["source"] == "assumed"
            for r in ledger
            if r["item"].startswith("fuel_cell_")
        )


@pytest.mark.parametrize("technology", ["sofc", "pemfc"])
def test_a_composite_technology_refuses_a_component_of_another_class(technology):
    """The parts are a Generator's: pricing them onto a StorageUnit row is an error, not a silent write."""
    from services.library.defaults_pack.pricing import price_from_pack

    n = _on("eh_datacenter", "sofc")
    name = n.storage_units.index[0]
    with pytest.raises(ValueError, match="not storage_units"):
        price_from_pack(n, "storage_units", name, technology, version="2026-12-07")


@pytest.mark.parametrize(
    "kind,carrier,eta,pmin",
    [("sofc", "gas", 0.60, 0.70), ("pem", "H2", 0.50, 0.0)],
)
def test_the_candidate_is_a_linear_extendable_unit_priced_as_two_parts(
    kind, carrier, eta, pmin
):
    n = _on("eh_datacenter", kind)
    g = n.generators.loc["fuel_cell_new"]
    assert (
        g.p_nom_extendable
        and not g.committable
        and g.p_nom == 0.0
        and g.p_nom_max == T.FUEL_CELL_MAX_MW
    )
    assert (g.carrier, g.efficiency, g.p_min_pu) == (
        carrier,
        pytest.approx(eta),
        pytest.approx(pmin),
    )
    assert g.marginal_cost == pytest.approx(T.fuel_cell_fuel_price(kind) / eta)
    tech = T.FUEL_CELLS[kind]["technology"]
    pack = load_defaults_pack(T.TEMPLATE_PACK_VERSION)
    parts = {p.part: p for p in pack.cost_parts(tech)}
    rate = 1.07 / 1.02 - 1  # real: 7 % less the templates' 2 % inflation (REAL-RATE-1)
    assert float(pack.finance.discount_rate.value) == 0.07
    # The LP charges each part's annuity over its own life: the stack's every 5 years, so its replacement is in
    # the sizing, plus both parts' fixed O&M.
    want = sum(
        annuity(rate, p.lifetime.value) * p.overnight.value for p in parts.values()
    )
    assert g.capital_cost == pytest.approx(want, rel=1e-9)
    assert g.fom_cost == pytest.approx(
        sum(p.fom_share.value * p.overnight.value for p in parts.values()), rel=1e-9
    )
    assert g.inv_stack_lifetime == 5.0 and g.lifetime == parts["bop"].lifetime.value
    assert n.carriers.at[carrier, "co2_emissions"] == pytest.approx(
        0.20 if kind == "sofc" else 0.0
    )


def test_the_staged_plan_adds_one_per_period_and_no_single_year_unit():
    n = _on("eh_datacenter_staged", "pem")
    years = T.NATIVE_PLANNING["eh_datacenter_staged"].years
    assert _fc(n) == [f"fuel_cell_new_{y}" for y in years]
    assert [int(n.generators.at[g, "build_year"]) for g in _fc(n)] == list(years)
    tid = "eh_datacenter_staged"
    cfg = T._with_candidates_owned(T.solver_config(tid), tid, None, _spec(tid, "pem"))
    assert all(cfg["finance"]["degradation_by_asset"][g] == 0.0 for g in _fc(n))


def test_the_display_names_list_it():
    from services.template_display_names import label_for

    assert label_for("eh_datacenter", "Generator", "fuel_cell_new") == "New fuel cell"
    assert (
        label_for("eh_datacenter_staged", "Generator", "fuel_cell_new_2030")
        == "New fuel cell (2030)"
    )


# ── the solve: selected or rejected on cost, and its CO2 ───────────────────


@pytest.mark.parametrize("kind", ["sofc", "pem"])
def test_the_solve_rejects_it_at_the_template_prices_and_builds_it_on_cheap_fuel(kind):
    """At the template's gas and hydrogen prices the fuel cell costs more per MWh than the grid and gensets, so it
    is not built (the default study keeps its mix); a fuel at a tenth of the price makes it pay, and it is built."""
    off = _solve(_on("eh_datacenter", kind))
    assert off.generators.at["fuel_cell_new", "p_nom_opt"] == pytest.approx(
        0.0, abs=1e-6
    )
    cheap = _on("eh_datacenter", kind)
    cheap.generators.at["fuel_cell_new", "marginal_cost"] /= 10.0
    _solve(cheap)
    built = cheap.generators.at["fuel_cell_new", "p_nom_opt"]
    assert built > 1.0
    p = cheap.generators_t.p["fuel_cell_new"]
    if kind == "sofc":  # its minimum load binds whenever built
        assert (p >= 0.70 * built - 1e-6).all()


@pytest.mark.parametrize("kind,t_per_mwh_el", [("sofc", 0.20 / 0.60), ("pem", 0.0)])
def test_the_co2_follows_the_fuel(kind, t_per_mwh_el):
    """CO2 per MWh_el is the fuel's intensity over the efficiency: gas for the SOFC, none for hydrogen, and the
    emissions reader (`results.emissions.compute_emissions`, the Emissions tab's) books exactly that."""
    import routers.results as R
    from services.results.emissions import compute_emissions

    n = _on("eh_datacenter", kind)
    n.generators.at["fuel_cell_new", "marginal_cost"] /= 10.0
    _solve(n)
    row = next(
        r
        for r in compute_emissions(n, "lopf", result_df=R._result_df)["by_generator"]
        if r["name"] == "fuel_cell_new"
    )
    assert row["energy_mwh"] > 0
    assert row["intensity_tCO2_per_MWh_out"] == pytest.approx(t_per_mwh_el, rel=1e-9)
    assert row["tCO2"] == pytest.approx(t_per_mwh_el * row["energy_mwh"], rel=1e-9)


# ── the finance case: the stack is re-bought on its own life ───────────────


@pytest.fixture
def staged_with_sofc(reset_backend, monkeypatch):
    """The staged campus with the SOFC on free fuel (so it is built), solved as the investment-case route solves
    it, and its case."""
    import routers.results as R
    import routers.simulation as sim_router
    from models.finance import FinanceInputs
    from routers.projects import _solver_config_from_dict
    from services.adequacy.island_config import SIDECAR_NAME, load_island_config
    from services.pypsa_service import PyPSAService
    from services.results.finance_case import build_finance_case
    from services.solver import island as I
    from services.solver_service import run_simulation
    from tests.conftest import install_network_into_backend

    tid = "eh_datacenter_staged"
    isl = load_island_config(
        pathlib.Path(T.__file__).resolve().parent / tid / SIDECAR_NAME
    )
    isl["cuts"] = []
    monkeypatch.setattr(I, "load_project_island", lambda: isl)
    n = _on(tid, "sofc")
    n.generators.loc[_fc(n), "marginal_cost"] = 0.0
    install_network_into_backend(n)
    cfg = _solver_config_from_dict(
        T._with_candidates_owned(T.solver_config(tid), tid, None, _spec(tid, "sofc"))
    )
    sim_router._state["solver_config"] = cfg
    n = PyPSAService.get_network()
    state: dict = {}
    status, cond = run_simulation(
        cfg,
        n,
        PyPSAService.get_lock(),
        threading.Event(),
        queue.SimpleQueue(),
        state_update=lambda **k: state.update(k),
    )
    assert status in ("ok", "optimal"), (status, cond)
    case = build_finance_case(
        n,
        cfg,
        FinanceInputs.model_validate(cfg.finance),
        result_df=R._result_df,
        lost_load=state.get("last_lost_load"),
    )
    return n, case


def test_the_finance_case_re_buys_the_stack_on_its_life_and_not_the_plant(
    staged_with_sofc,
):
    from services.finance import replacements as RP
    from services.finance.engine import run_case
    from services.finance.timeline import build_timeline

    n, case = staged_with_sofc
    assert case.inputs.replacement_rule == "part_lifetimes"
    built = [
        a
        for a in case.assets
        if a.name.startswith("fuel_cell") and (a.overnight_cost or 0) > 0
    ]
    assert built, "the free-fuel SOFC is built in some period"
    tl = build_timeline(case)
    sched = RP.schedule(case, tl)
    for a in built:
        parts = {p.name: p for p in a.parts}
        assert set(parts) == {"stack", "bop"} and parts["stack"].lifetime_years == 5.0
        cod = int(n.generators.at[a.name, "build_year"])
        horizon = tl.cod_year + tl.analysis_years
        stack = [r for r in sched if r.asset == a.name and r.part == "stack"]
        # Each new stack serves from cod + 5k and is paid in the last service year of the one before it.
        want = [cod + 5 * k - 1 for k in range(1, 20) if cod + 5 * k < horizon]
        assert [r.year for r in stack] == want and want
        assert all(
            r.amount == pytest.approx(parts["stack"].overnight_cost) for r in stack
        )
        bop = [r for r in sched if r.asset == a.name and r.part == "bop"]
        assert all(
            r.year - cod + 1 >= 20 for r in bop
        )  # the plant lives 20 years: no bop inside its life
    # The replacements reach the owner's cash flow as replacement capex over the life, in those years.
    op = run_case(case).op
    booked = {(x.asset, x.part, x.year) for x, _v in op.replacement_items}
    stacks = {
        (r.asset, r.part, r.year) for r in sched if r.asset.startswith("fuel_cell")
    }
    assert stacks and stacks <= booked
    for year in {y for _a, _p, y in stacks}:
        assert op.replacement[tl.index(year)] > 0


# ── the pack bump moves no template's network ──────────────────────────────


@pytest.mark.parametrize("tid", sorted(T.BUILDERS))
def test_every_template_builds_the_same_network_on_the_new_pack(tid, monkeypatch):
    """Every 2026-12-04 row is unchanged and the fuel cell is off by default, so each template builds the network
    it built on 2026-12-04 (every frame, time series and weighting; `_digest`), and only the provenance stamps
    move to 2026-12-07. The default sidecars do not change either. (The gas engine's pack came later, E5-31.)"""
    from tests.test_energy_hub_template_staged import _digest
    from tests.test_library_defaults_pack_gas_engine import before_the_engine

    before_the_engine(monkeypatch, T)
    T.BUILDERS[
        tid
    ]()  # warm-up: the first ammonia build in a process differs from later ones (pre-existing)
    now = T.BUILDERS[tid]()
    assert (
        "generic_defaults@2026-12-07" in json.dumps(now.meta.get("asset_params", {}))
        or tid not in DC
    )
    monkeypatch.setattr(T, "TEMPLATE_PACK_VERSION", "2026-12-04")
    assert _digest(T.BUILDERS[tid]()) == _digest(now)
    assert T._with_candidates_owned(
        T.solver_config(tid), tid, None, None
    ) == T.solver_config(tid)


# ── GK A F2: the stack's replacement years are the battery's rule ──────────


def _fc_and_bess(analysis_years):
    from services.finance.case import AssetFinance, AssetPart
    from tests.test_finance_replacements import BESS, _case, _fin

    stack, bop = (
        AssetPart("stack", 300_000.0, 5.0, 0.05),
        AssetPart("bop", 700_000.0, 20.0, 0.05),
    )
    fc = AssetFinance("fc", "Generator", 1_000_000.0, 20.0, "gas", (stack, bop))
    fin = _fin(
        analysis_years=analysis_years, degradation_by_asset={"bess": 0.0, "fc": 0.0}
    )
    return _case(fin, assets=(BESS, fc))


def test_the_stack_is_re_bought_by_the_batterys_rule_in_the_last_service_year():
    """`part_lifetimes`, as for the battery (`test_finance_replacements`): a part of life L serving from COD
    (2030) is re-bought in the last service year of the one before, 2030 + k·L − 1, while its new life starts
    before the horizon. Over 25 years the stack is bought in 2034, 2039, 2044 and 2049; in 2049 the plant's
    20-year life ends too, so the balance of plant is bought with it (a whole new plant, not an extra stack)."""
    from services.finance.replacements import Replacement
    from tests.test_finance_replacements import _sched

    R = lambda y, a, p, v: Replacement(y, a, p, v, "part_lifetimes")  # noqa: E731
    assert _sched(_fc_and_bess(25)) == (
        R(2034, "fc", "stack", 300_000.0),
        R(2039, "bess", "power", 400_000.0),
        R(2039, "fc", "stack", 300_000.0),
        R(2044, "bess", "energy", 1_200_000.0),
        R(2044, "fc", "stack", 300_000.0),
        R(2049, "bess", "power", 400_000.0),
        R(2049, "fc", "stack", 300_000.0),
        R(2049, "fc", "bop", 700_000.0),
    )


def test_no_stack_is_bought_in_the_plants_last_year():
    """A 20-year case ends with the plant: the stack that would serve from year 20 (paid in 2049) is not bought."""
    from tests.test_finance_replacements import _sched

    assert [
        (r.year, r.asset, r.part) for r in _sched(_fc_and_bess(20)) if r.asset == "fc"
    ] == [
        (2034, "fc", "stack"),
        (2039, "fc", "stack"),
        (2044, "fc", "stack"),
    ]


# ── GK A F3: the LP annuity, hand-summed ───────────────────────────────────


@pytest.mark.parametrize(
    "kind,stack,bop,bop_factor,capital,fom",
    [
        # stack 30 % and bop 70 % of the sheet's overnight cost (EUR/MW); annuity factors at the pack's 7 %
        # less the templates' 2 % inflation, r = 1.07 / 1.02 - 1 = 0.0490196078 (REAL-RATE-1):
        # r / (1 - (1 + r)**-5) = 0.2303491881 (the 5-year stack), r / (1 - (1 + r)**-20) = 0.0795769036 (the
        # SOFC plant), r / (1 - (1 + r)**-10) = 0.1288887175 (the PEM plant).
        ("sofc", 801_481.9, 1_870_124.3, 0.0795769036, 333_439.41, 133_580.31),
        ("pem", 440_815.0, 1_028_568.4, 0.1288887175, 234_112.24, 73_469.17),
    ],
)
def test_the_capital_cost_is_each_parts_annuity_on_its_own_life(
    kind, stack, bop, bop_factor, capital, fom
):
    g = _on("eh_datacenter", kind).generators.loc["fuel_cell_new"]
    assert (g.inv_stack_overnight, g.inv_bop_overnight) == pytest.approx((stack, bop))
    assert 0.2303491881 * stack + bop_factor * bop == pytest.approx(capital, abs=0.01)
    assert g.capital_cost == pytest.approx(capital, abs=0.01)
    assert g.fom_cost == pytest.approx(fom, abs=0.01)  # 5 % of both parts


def _solve_cfg(n, **cfg):
    from services.pypsa_service import PyPSAService
    from services.solver_service import SolverConfig, run_simulation

    PyPSAService.set_network(n)
    state: dict = {}
    status, cond = run_simulation(
        SolverConfig(**cfg),
        n,
        PyPSAService.get_lock(),
        threading.Event(),
        queue.SimpleQueue(),
        state_update=lambda **kw: state.update(kw),
    )
    return status, cond, state


def _co2(n):
    import routers.results as R
    from services.results.emissions import compute_emissions

    return compute_emissions(n, "lopf", result_df=R._result_df)


# ── GK A F4: the SOFC's minimum load never makes the solve infeasible ──────


def test_at_low_load_the_sofc_build_is_limited_by_its_minimum_load_never_infeasible():
    """With the site's demand cut to a tenth and free gas, the SOFC still solves: its must-run floor (0.70 of what
    is built, every hour) caps the build below what the site can take, and every hour runs at the floor or above."""
    n = _on("eh_datacenter", "sofc")
    n.generators.at["fuel_cell_new", "marginal_cost"] = 0.0
    n.loads["p_set"] *= 0.1
    n.loads_t.p_set *= 0.1
    status, cond, _ = _solve_cfg(n)
    assert status in ("ok", "optimal"), cond
    built = n.generators.at["fuel_cell_new", "p_nom_opt"]
    p = n.generators_t.p["fuel_cell_new"]
    assert 0.0 < built < T.FUEL_CELL_MAX_MW
    assert (p >= 0.70 * built - 1e-6).all()
    ledger = T.fuel_cell_ledger("sofc")
    assert (
        "must-run"
        in next(r for r in ledger if r["item"] == "fuel_cell_min_load")["note"]
    )


def test_at_low_load_the_staged_sofc_build_is_limited_by_its_minimum_load_never_infeasible():
    """The staged template's per-period units under the same cut: the solve stays feasible, something is built,
    and each unit runs at its floor or above in every hour of the periods it is in service."""
    n = _on("eh_datacenter_staged", "sofc")
    fc = _fc(n)
    n.generators.loc[fc, "marginal_cost"] = 0.0
    n.loads["p_set"] *= 0.1
    n.loads_t.p_set *= 0.1
    status, cond, _ = _solve_cfg(n)
    assert status in ("ok", "optimal"), cond
    built = n.generators.loc[fc, "p_nom_opt"]
    assert built.sum() > 0.0
    assert (built < T.FUEL_CELL_MAX_MW).all()
    periods = n.snapshots.get_level_values(0)
    for g in fc:
        g_row = n.generators.loc[g]
        live = (periods >= g_row.build_year) & (
            periods < g_row.build_year + g_row.lifetime
        )
        assert (n.generators_t.p[g][live] >= 0.70 * built[g] - 1e-6).all(), g


# ── GK A F6: one gas price ─────────────────────────────────────────────────


def test_the_sofc_burns_gas_at_the_ccgts_price_so_one_edit_moves_both(monkeypatch):
    from models.flex_archetypes import DataCentreLoadSpec
    from services import fuel_curve

    def build():
        spec = {
            **T.dc_load_preset("eh_datacenter"),
            "fuel_cell_candidate": "sofc",
            "ccgt_candidate": True,
        }
        return T.BUILDERS["eh_datacenter"](
            load_spec=DataCentreLoadSpec.model_validate(spec)
        )

    def prices(n):
        g = n.generators
        return g.at["ccgt_new", fuel_curve.PRICE], g.at[
            "fuel_cell_new", "marginal_cost"
        ] * g.at["fuel_cell_new", "efficiency"]

    ccgt, sofc = prices(build())
    assert sofc == pytest.approx(ccgt) and ccgt == pytest.approx(T.ccgt_fuel_price())
    monkeypatch.setattr(T, "GAS_PRICE_EUR_PER_MWH", 2 * T.GAS_PRICE_EUR_PER_MWH)
    ccgt2, sofc2 = prices(build())
    assert (ccgt2, sofc2) == pytest.approx((2 * ccgt, 2 * sofc))
    assert next(
        r for r in T.fuel_cell_ledger("pem") if r["item"] == "fuel_cell_fuel_price"
    )["value"] == (T.DC_H2_PRICE_EUR_PER_MWH)


# ── GK A F7: an override wins; the CO2 limit goal solves with either ───────


def test_an_emissions_override_per_mwh_el_wins_over_the_fuel():
    from services.co2_override import OVERRIDE_ATTR

    n = _on("eh_datacenter", "sofc")
    n.generators.at["fuel_cell_new", "marginal_cost"] = 0.0
    _solve(n)
    n.generators_t[OVERRIDE_ATTR] = pd.DataFrame(
        {"fuel_cell_new": 0.05}, index=n.snapshots
    )
    row = next(r for r in _co2(n)["by_generator"] if r["name"] == "fuel_cell_new")
    assert row["energy_mwh"] > 0 and row["tCO2"] == pytest.approx(
        0.05 * row["energy_mwh"], rel=1e-9
    )


@pytest.mark.parametrize("kind,share", [("sofc", 0.97), ("pem", 0.95)])
def test_the_co2_limit_goal_solves_with_either_fuel_cell(kind, share):
    """The fuel cell is linear, so the goal is not refused (unlike the CCGT): a cap below the uncapped CO2
    solves, holds, and buys the fuel cell, which the template's prices alone reject (its CO2 per MWh_el, 0.33 for
    the SOFC and 0 for the PEM, is below the grid's 0.35 and the gensets' 0.42).

    The SOFC's cap is 97 %: since E5-31 the gensets are 48 % efficient, and 20 MW of SOFC saves at most
    36,161 MWh x (0.4167 - 0.3333) + 139,039 MWh x (0.35 - 0.3333) = 5,300 t of 134,466 t, so 95 % is out of
    reach (next test)."""
    free = _on("eh_datacenter", kind)
    _solve(free)
    uncapped = _co2(free)["total_tCO2"]
    assert free.generators.at["fuel_cell_new", "p_nom_opt"] == pytest.approx(
        0.0, abs=1e-6
    )
    n = _on("eh_datacenter", kind)
    status, cond, _ = _solve_cfg(n, co2_limit_t_per_yr=share * uncapped)
    assert status in ("ok", "optimal"), cond
    assert _co2(n)["total_tCO2"] <= share * uncapped * (1 + 1e-6)
    assert n.generators.at["fuel_cell_new", "p_nom_opt"] > 0.1


def test_a_co2_limit_the_sofc_cannot_reach_is_refused_with_the_least_figure():
    """95 % of the uncapped CO2 is below what 20 MW of SOFC can do; the app says so and names the least."""
    free = _on("eh_datacenter", "sofc")
    _solve(free)
    uncapped = _co2(free)["total_tCO2"]
    status, _, state = _solve_cfg(
        _on("eh_datacenter", "sofc"), co2_limit_t_per_yr=0.95 * uncapped
    )
    refusal = state["last_co2_cap"]["refusal"]
    assert (status, refusal["code"]) == ("warning", "co2_cap_unreachable")
    assert 0.95 * uncapped < refusal["least_t_per_yr"]["all"] < 0.97 * uncapped


# ── GK A F5: the adequacy, reliability and reserve-margin engines see its outages ──


@pytest.fixture(scope="module")
def solved_sofc():
    n = _on("eh_datacenter", "sofc")
    n.generators.at["fuel_cell_new", "marginal_cost"] = 0.0
    _solve(n)
    assert n.generators.at["fuel_cell_new", "p_nom_opt"] == pytest.approx(
        T.FUEL_CELL_MAX_MW
    )
    return n


#: The bad case of a solid oxide fuel cell: 1,417 hours between failures, 1,687 hours out each time.
FC_OUT = 1687 / (1417 + 1687)


def _is_fc_unit(u):
    return (u.name, u.capacity_mw, u.q, u.basis, u.mttr_hours, u.source) == (
        "fuel_cell_new",
        pytest.approx(20.0),
        pytest.approx(FC_OUT),
        "FOR",
        pytest.approx(1687.0),
        "assumed_range",
    )


def test_copt_counts_it_as_an_outage_unit_at_its_solved_size(solved_sofc):
    from services.adequacy import copt

    fleet = copt.fleet_and_residual(solved_sofc)[0]
    assert sum(_is_fc_unit(u) for u in fleet) == 1


def test_the_monte_carlo_samples_its_outages(solved_sofc):
    from services.adequacy import mc

    assert sum(_is_fc_unit(u) for u in mc.snapshot_inputs(solved_sofc).units) == 1


def test_the_rbd_block_carries_its_outage_data_not_the_fail_closed_default(solved_sofc):
    import dataclasses

    from services.adequacy import rbd

    found = []

    def walk(x):
        if dataclasses.is_dataclass(x):
            d = {f.name: getattr(x, f.name) for f in dataclasses.fields(x)}
            if d.get("name") == "fuel_cell_new":
                found.append(d)
            for v in d.values():
                walk(v)
        elif isinstance(x, (list, tuple)):
            for v in x:
                walk(v)

    walk(rbd.template_rbd(solved_sofc, balance_of_plant=True).root)
    assert [
        (d["q"], d["mttr_hours"], d["capacity_mw"], d["source"]) for d in found
    ] == [
        (
            pytest.approx(FC_OUT),
            pytest.approx(1687.0),
            pytest.approx(20.0),
            "assumed_range",
        )
    ]


def test_elcc_offers_it_as_a_generator_at_its_nameplate(solved_sofc):
    from services.adequacy import elcc
    from services.solver_service import SolverConfig

    got = [
        c
        for c in elcc.elcc_candidates(solved_sofc, SolverConfig())
        if c["name"] == "fuel_cell_new"
    ]
    assert got == [
        {
            "kind": "generator",
            "name": "fuel_cell_new",
            "nameplate_mw": pytest.approx(20.0),
        }
    ]


def test_the_reserve_margin_derates_it_by_its_forced_outage_rate():
    from services.solver.adequacy import reserve_margin_facts
    from services.solver_service import SolverConfig

    facts = reserve_margin_facts(
        _on("eh_datacenter", "sofc"), SolverConfig(reserve_margin=0.1)
    )
    terms = [
        (m, d)
        for ts in facts["terms"].values()
        for m, d in ts
        if m["name"] == "fuel_cell_new"
    ]
    assert [(m["q"], m["source"], d) for m, d in terms] == [
        (pytest.approx(FC_OUT), "assumed_range", pytest.approx(1 - FC_OUT))
    ]
    assert "fuel_cell_new" not in facts["unpriceable"] + facts["carrier_default"]


# ── GK A F8: the assumed stack cost moves the decision; PEM = the pack's LT-PEMFC ──


def test_the_assumed_stack_cost_moves_the_build_decision():
    """At half the gas price the SOFC is built; three times the assumed stack cost (its LP annuity re-derived from
    the parts) rejects it, so the assumed 30 % share is a deciding input, disclosed as `illustrative`."""
    from services.asset_schema.derive import apply_parts

    def built(stack_factor):
        n = _on("eh_datacenter", "sofc")
        g = n.generators
        g.at["fuel_cell_new", "marginal_cost"] *= 0.5
        apply_parts(
            n,
            "Generator",
            "fuel_cell_new",
            {
                "inv_stack_overnight": g.at["fuel_cell_new", "inv_stack_overnight"]
                * stack_factor
            },
            discount_rate=0.07,
        )
        _solve(n)
        return n.generators.at["fuel_cell_new", "p_nom_opt"]

    assert built(1.0) > 1.0
    assert built(3.0) == pytest.approx(0.0, abs=1e-6)


def test_the_pem_rows_split_the_packs_existing_lt_pemfc_fuel_cell():
    """The pack's `fuel-cell.investment.*` rows are technology-data's `fuel cell`, DEA sheet 12 (LT-PEMFC CHP):
    the PEM candidate's two parts add up to its overnight cost and share its life, FOM and efficiency."""
    pack = load_defaults_pack("2026-12-07")
    old = {
        p: pack.value(f"fuel-cell.investment.{p}").value
        for p in ("overnight", "lifetime", "fom_share", "efficiency")
    }
    assert "LT-PEMFC" in pack.value("fuel-cell.investment.overnight").label
    parts = {p.part: p for p in pack.cost_parts("pemfc")}
    assert parts["stack"].overnight.value + parts[
        "bop"
    ].overnight.value == pytest.approx(old["overnight"], rel=1e-9)
    assert parts["bop"].lifetime.value == old["lifetime"]
    assert (
        parts["stack"].fom_share.value
        == parts["bop"].fom_share.value
        == pytest.approx(old["fom_share"])
    )
    assert parts["stack"].efficiency.value == pytest.approx(old["efficiency"])


# ── GK A F1: a network without parts writes master's bytes ─────────────────


def _h(v):
    import hashlib

    return hashlib.sha256(
        json.dumps(v, sort_keys=True, default=str).encode()
    ).hexdigest()[:16]


def _heads(data):
    import io

    import openpyxl

    wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True)
    return {s: list(next(wb[s].iter_rows(values_only=True), ())) for s in wb.sheetnames}


_PINS = """
import json, sys
from tests.test_dc_fuel_cell_candidate import T, _h, _heads
from services import excel_workbook as X
from services.asset_schema.fields import schema_payload
from tests.test_energy_hub_template_staged import _without_technology, before_the_smoothing_mark
# DC 21 M1: without the `eh_technology` label, master's export. E6-18: nor the smoothing mark.
n = _without_technology(T.BUILDERS["eh_datacenter"]())
def before(data):
    heads = _heads(data)
    assert not any(heads["About"][1:])
    heads["About"] = []  # the title line carries the tool's name (NAME-1), which is not what is pinned here
    heads["Links"].remove("Physical connection")  # which links are one connection: a column added since
    # E2-21 and E4-40: three generator fields added since
    for label in ("Maximum reactive power", "Minimum reactive power", "Chance to fail at a start"):
        heads["Generators"].remove(label)
    heads["Loads"].remove("Power factor of this load")  # LOAD-PF-3: a field added since
    return heads
def payload():
    p = schema_payload("Generator")
    left = [{**g, "fields": [f for f in g["fields"] if f["key"] not in ("q_max_mvar", "q_min_mvar", "start_failure_rate")]} for g in p["groups"]]
    assert sum(len(g["fields"]) for g in left) == sum(len(g["fields"]) for g in p["groups"]) - 3
    return {**p, "groups": left}
before_the_smoothing_mark(n)
blank = before(X.template_bytes())
for sheet, mark in (("Stores", "Smoothing tier"), ("Stores", "Backup reserve"), ("Storage", "Smoothing tier")):
    blank[sheet].remove(mark)
blank["Loads"].remove("Eh critical")  # E4-54: without the critical-load mark, master's sheet
print(json.dumps([_h(blank),
                  _h(before(X._write(n, None, template=False))),
                  _h(payload())]))
"""


def test_the_blank_template_the_default_export_and_the_schema_payload_are_masters():
    """Digests taken on master 95c83b2d with the same functions: the Generator's part columns reach no output
    until a row holds one (GK A (38) L1). In a fresh interpreter: the blank template's bytes also depend on which
    template builders ran before in the process (pre-existing), so an in-process pin would read test order.

    Taken again on 23 December 2026 for ASSUMED-RANGE-1: without the five columns of the assumed failure data
    (``outage_range`` and its two cases) all three digests are master's. And again for OUTAGE-DATA-4: the
    template and the export gain the one column ``replacement_hours``, the schema that field and the new
    machine classes."""
    import subprocess
    import sys

    backend = pathlib.Path(__file__).resolve().parents[1]
    out = subprocess.run(
        [sys.executable, "-c", _PINS],
        cwd=backend,
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(out.stdout.strip().splitlines()[-1]) == [
        # moved by #3198 (E6-03: the storage units' three harmonic columns, beside those of #3185 and #3211) and by #3126
        # (the five relief columns of a storage unit and of a store), and by #3376, which gives those five
        # a name and a form field, so that an export carries them too. Moved again by claude/turbine-upkeep, the
        # O&M per MWh beside a fuel curve: without its column, and its words in two help texts, all three are the ones before.
        # The first two taken again for NAME-1: the About sheet's title line is left out, so the tool's name
        # cannot move them again (they are the same with the old name and with the new one).
        # The third taken again for the help texts of the outage rate and of the chance to fail at a start (E4-40).
        "a472794bb25f1392",
        "507410e325a696dd",
        "b63eefc3ea42db53",
    ]


def test_an_export_with_the_fuel_cell_carries_its_parts_and_reads_back():
    from services import excel_workbook as X
    from services.asset_schema.fields import pack_only_part_columns

    cols = pack_only_part_columns("Generator")
    assert set(cols) == {
        f"inv_{p}_{f}"
        for p in ("stack", "bop")
        for f in ("overnight", "lifetime", "fom_share")
    }
    from gridspine.ingest import excel_layout as L

    heads = _heads(X._write(_on("eh_datacenter", "sofc"), None, template=False))
    assert {L.humanise(c) for c in cols} <= set(
        heads["Generators"]
    )  # written hidden, for the round trip
    assert set(cols) <= set(
        X.custom_columns()["Generator"]
    )  # the reader accepts what the writer emits


def test_the_import_cost_check_lists_only_rows_with_parts():
    from routers.projects import _owned_costs

    assert not any(
        k.startswith("Generator") for k in _owned_costs(T.BUILDERS["eh_datacenter"]())
    )
    assert "Generator 'fuel_cell_new'" in _owned_costs(_on("eh_datacenter", "sofc"))
