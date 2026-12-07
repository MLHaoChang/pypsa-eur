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
    assert T.TEMPLATE_PACK_VERSION == "2026-12-07"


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


@pytest.mark.parametrize(
    "kind,carrier,eta,pmin",
    [("sofc", "gas", 0.60, 0.70), ("pem", "hydrogen", 0.50, 0.0)],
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
    rate = float(pack.finance.discount_rate.value)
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
    cfg = T._with_fuel_cell_owned(T.solver_config(tid), tid, None, _spec(tid, "pem"))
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
        T._with_fuel_cell_owned(T.solver_config(tid), tid, None, _spec(tid, "sofc"))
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
    move to 2026-12-07. The default sidecars do not change either."""
    from tests.test_energy_hub_template_staged import _digest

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
    assert T._with_fuel_cell_owned(
        T.solver_config(tid), tid, None, None
    ) == T.solver_config(tid)
