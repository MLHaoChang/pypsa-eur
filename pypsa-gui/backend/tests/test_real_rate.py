"""REAL-RATE-1: the sizing solve charges constant-money costs at the real rate.

An asset's stored ``discount_rate`` and the project's are nominal; ``inflation_rate`` makes them
real, once, for the annuity and for the weights between periods. A stored config with an inflation
and no ``annuity_rate_basis`` keeps the calculation it was solved with.
"""

from __future__ import annotations

import dataclasses
import math
import pathlib
import queue
import sys
import threading

import numpy as np
import pandas as pd
import pypsa
import pytest

BACKEND = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "project_templates"))
import eh_templates as T  # noqa: E402

from services.solver import periodized_costs as PC  # noqa: E402
from services.solver_service import SolverConfig  # noqa: E402

REAL = 1.07 / 1.02 - 1
NINE = (
    "eh_ammonia_staged",
    "eh_concentrator_staged",
    "eh_datacenter",
    "eh_datacenter_staged",
    "eh_h2_hub",
    "eh_h2_hub_staged",
    "eh_ipp_hybrid",
    "eh_microgrid",
    "eh_microgrid_staged",
)


def crf(r, life):
    return r / (1 - (1 + r) ** -life)


def net(hours=24) -> pypsa.Network:
    """One bus: a generator with its own rate, one without, a battery in parts and an annual cost typed."""
    from services.asset_schema.derive import apply_parts

    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=hours, freq="h"))
    n.add("Bus", "b")
    n.add("Load", "l", bus="b", p_set=10.0)
    n.add(
        "Generator",
        "own",
        bus="b",
        p_nom_extendable=True,
        overnight_cost=1000.0,
        lifetime=25,
        discount_rate=0.05,
        fom_cost=10.0,
    )
    n.add(
        "Generator",
        "blank",
        bus="b",
        p_nom_extendable=True,
        overnight_cost=1000.0,
        lifetime=25,
    )
    n.add(
        "Generator",
        "typed",
        bus="b",
        p_nom_extendable=True,
        capital_cost=90.0,
        discount_rate=0.05,
        lifetime=25,
    )
    n.add(
        "StorageUnit",
        "bat",
        bus="b",
        p_nom_extendable=True,
        max_hours=4.0,
        discount_rate=0.07,
    )
    apply_parts(
        n,
        "StorageUnit",
        "bat",
        {
            "inv_power_overnight": 100.0,
            "inv_power_lifetime": 10.0,
            "inv_power_fom_share": 0.02,
            "inv_energy_overnight": 50.0,
            "inv_energy_lifetime": 25.0,
        },
        discount_rate=0.07,
    )
    n.generators["p_nom_max"] = n.storage_units["p_nom_max"] = (
        100.0  # the pre-flight check wants a finite one
    )
    return n


def cfg(**kw) -> SolverConfig:
    return SolverConfig(**{"discount_rate": 0.07, "inflation_rate": 0.02, **kw})


def columns(n):
    return {
        c: getattr(n, c)[
            ["capital_cost", "discount_rate", "fom_cost", "lifetime"]
        ].copy()
        for c in ("generators", "storage_units")
    }


def assert_same(a, b):
    for c in a:
        pd.testing.assert_frame_equal(a[c], b[c], check_exact=True)


# ── the one function ──────────────────────────────────────────────────────


def test_real_rate_is_fisher_and_exact_without_inflation():
    assert PC.real_rate(0.07, 0.02) == pytest.approx(0.0490196, abs=1e-7)
    assert PC.real_rate(0.07, 0.0) == 0.07  # not (1.07 / 1) - 1
    assert PC.real_rate(0.02, 0.02) == 0.0


@pytest.mark.parametrize(
    "nominal, inflation",
    [(0.02, 0.03), (0.07, -1.0), (0.07, float("nan")), (0.07, 1e9)],
)
def test_an_unusable_real_rate_is_refused_naming_both_inputs(nominal, inflation):
    with pytest.raises(ValueError, match="inflation"):
        PC.Rates(nominal, inflation).real()
    with pytest.raises(ValueError, match="inflation"):
        PC.Rates(0.09, inflation).real(nominal)  # an asset's own rate alike


def test_the_refusal_states_both_rates_in_percent():
    with pytest.raises(
        ValueError, match="Discount rate 2 % with inflation 3 % gives no"
    ):
        PC.Rates(0.02, 0.03).real()


def test_a_float_project_rate_is_used_as_it_is():
    from services.asset_schema.derive import effective_discount_rate

    assert effective_discount_rate(0.05, 0.07) == 0.05
    assert effective_discount_rate(None, 0.07) == 0.07


@pytest.mark.parametrize(
    ("config", "inflation"),
    [
        (None, 0.0),
        (dict(inflation_rate=0.02), 0.02),
        (dict(inflation_rate=0.02, annuity_rate_basis="nominal"), 0.0),
        (dict(inflation_rate=None, annuity_rate_basis="real"), 0.0),
    ],
)
def test_an_edit_reads_the_inflation_only_on_the_real_basis(
    monkeypatch, config, inflation
):
    from types import SimpleNamespace

    from services import network_crud

    stored = None if config is None else SimpleNamespace(annuity_rate_basis="real")
    if stored is not None:
        vars(stored).update(config)
    monkeypatch.setattr(
        network_crud.PyPSAService,
        "get_solver_state",
        lambda *a: {"solver_config": stored},
    )
    assert network_crud._project_rates(own=0.05).inflation == inflation


def test_a_stated_project_rate_re_derives_a_scaled_battery():
    from services.network_crud import rederive_scaled_parts

    costs = []
    for own, project in ((float("nan"), 0.03), (0.03, 0.09)):
        n = net()
        n.storage_units.loc["bat", "discount_rate"] = own
        rederive_scaled_parts(n, "StorageUnit", "bat", global_rate=project)
        costs.append(n.storage_units.at["bat", "capital_cost"])
    assert costs[0] == costs[1] != net().storage_units.at["bat", "capital_cost"]


def test_an_unknown_basis_is_refused_by_name():
    with pytest.raises(ValueError, match="annuity_rate_basis.*sideways"):
        SolverConfig(annuity_rate_basis="sideways")


# ── the fill ──────────────────────────────────────────────────────────────


def test_every_priced_asset_is_charged_at_the_real_rate():
    n = net()
    ny = 24 / 8760
    with PC.periodized_cost_view(n, cfg()) as v:
        g = v.c["Generator"].capital_cost
        assert g["own"] == pytest.approx(1000 * crf(1.05 / 1.02 - 1, 25) * ny)
        assert g["blank"] == pytest.approx(1000 * crf(REAL, 25) * ny)
        assert g["typed"] == pytest.approx(90.0 * ny)  # an annual cost stays as typed
        assert v.c["StorageUnit"].capital_cost["bat"] == pytest.approx(
            (100 * crf(REAL, 10) + 200 * crf(REAL, 25)) * ny
        )


@pytest.mark.parametrize("back", [False, True])
def test_a_nested_fill_converts_once(back):
    n = net()
    with PC.with_periodized_cost_defaults(n, cfg()):
        once = columns(n)
        with PC.with_periodized_cost_defaults(n, cfg(), for_back_calculation=back):
            assert_same(once, columns(n))
        with PC.periodized_cost_view(n, cfg(), for_back_calculation=True) as v:
            assert v.generators.at["own", "discount_rate"] == pytest.approx(
                1.05 / 1.02 - 1
            )
            assert v.generators.at["typed", "discount_rate"] == pytest.approx(
                1.05 / 1.02 - 1
            )
            assert (
                v.storage_units.at["bat", "capital_cost"]
                == once["storage_units"].at["bat", "capital_cost"]
            )


def test_a_blank_rate_filled_by_a_nested_fill_is_real():
    n = net()
    n.generators.loc["typed", "discount_rate"] = np.nan
    with PC.with_periodized_cost_defaults(n, cfg()):
        with PC.with_periodized_cost_defaults(n, cfg(), for_back_calculation=True):
            assert n.generators.at["typed", "discount_rate"] == pytest.approx(REAL)


def test_the_revert_restores_the_nominal_rate_also_after_a_failure():
    n = net()
    before = columns(n)
    with pytest.raises(RuntimeError):
        with PC.with_periodized_cost_defaults(n, cfg()):
            raise RuntimeError
    assert_same(before, columns(n))


def test_without_inflation_nothing_moves():
    n = net()
    with PC.with_periodized_cost_defaults(n, cfg(inflation_rate=0.0)):
        assert n.generators.at["own", "discount_rate"] == 0.05
        assert n.generators.at["blank", "discount_rate"] == 0.07
        assert n.storage_units.at["bat", "discount_rate"] == 0.07


def test_a_config_read_without_an_inflation_or_a_basis():
    assert PC.rates_in_force(
        {"discount_rate": 0.07, "inflation_rate": None}
    ) == PC.Rates(0.07, 0.0)
    assert PC.basis_in_force({"inflation_rate": 0.02}) == "nominal"
    assert PC.basis_in_force({}) == "real"
    # A rate equal to the inflation is a real rate of 0, which is usable; without an inflation nothing is judged.
    assert PC.Rates(0.02, 0.02).real() == 0.0
    assert PC.Rates(-0.01).real() == -0.01


def test_the_upfront_cost_of_a_typed_annual_cost_is_worked_back_at_the_real_rate():
    from services.asset_schema.access import upfront_parts

    n = net()
    part = upfront_parts(
        n, "Generator", "typed", discount_rate=PC.rates_in_force(cfg())
    )[0]
    assert part.upfront_per_unit == pytest.approx(90 / crf(1.05 / 1.02 - 1, 25))
    facts = PC.periodized_capital_costs(n, cfg())["generators"]["typed"]
    assert facts["overnight_cost"] == pytest.approx(part.upfront_per_unit)


# ── the solve ─────────────────────────────────────────────────────────────


def solve(n, c):
    from services.solver_service import run_simulation

    return run_simulation(
        c,
        n,
        threading.RLock(),
        threading.Event(),
        queue.SimpleQueue(),
        state_update=lambda **kw: None,
    )


def test_the_objective_charges_the_real_annuity_and_the_network_stays_nominal():
    n = net()
    n.remove("Generator", ["blank", "typed"])
    before = columns(n)
    assert solve(n, cfg())[0] in ("ok", "optimal")
    want = 10.0 * (1000 * crf(1.05 / 1.02 - 1, 25) + 10.0) * 24 / 8760
    assert n.objective == pytest.approx(want, rel=1e-6)
    assert_same(before, columns(n))


def test_a_failed_solve_restores_the_nominal_rate():
    n = net()
    n.generators["p_nom_max"] = 1.0
    n.storage_units["p_nom_max"] = 0.0
    before = columns(n)
    assert solve(n, cfg())[0] not in ("ok", "optimal")
    assert_same(before, columns(n))


def test_no_save_can_read_the_network_while_it_carries_the_real_rate(monkeypatch):
    """The solve holds the network's lock for as long as the fill is active; a save takes that lock."""
    from services import solver_service as S

    n, lock, seen = net(), threading.RLock(), []

    def optimize(*a, **k):
        t = threading.Thread(target=lambda: seen.append(lock.acquire(blocking=False)))
        t.start()
        t.join()
        seen.append(float(n.generators.at["own", "discount_rate"]))
        raise RuntimeError("stop here")

    monkeypatch.setattr(type(n.optimize), "__call__", optimize)
    S.run_simulation(
        cfg(),
        n,
        lock,
        threading.Event(),
        queue.SimpleQueue(),
        state_update=lambda **kw: None,
    )
    assert seen[0] is False and seen[1] == pytest.approx(1.05 / 1.02 - 1)
    assert n.generators.at["own", "discount_rate"] == 0.05


# ── stored configs ────────────────────────────────────────────────────────


def load(**d):
    from routers.projects import _solver_config_from_dict

    return _solver_config_from_dict(d)


def test_a_stored_config_with_inflation_and_no_basis_keeps_its_annuity():
    c = load(discount_rate=0.07, inflation_rate=0.02)
    assert c.annuity_rate_basis == "nominal"
    assert PC.rates_in_force(c).real() == 0.07
    again = load(**dataclasses.asdict(c))
    assert again.annuity_rate_basis == "nominal"
    assert load(discount_rate=0.07).annuity_rate_basis == "real"


def test_a_partial_save_never_moves_the_basis(monkeypatch):
    from routers import simulation as R

    old = load(discount_rate=0.07, inflation_rate=0.02)
    merged = {**dataclasses.asdict(old), **{"voll": 10.0}}
    assert SolverConfig(**merged).annuity_rate_basis == "nominal"
    assert "annuity_rate_basis" in R.SolverConfigSchema.model_fields


def test_the_basis_enters_a_fingerprint_only_when_it_changes_the_solve():
    from services.reliability_goal import goal_free_config

    key = "annuity_rate_basis"
    assert key not in goal_free_config(cfg(inflation_rate=0.0))
    assert key not in goal_free_config(load(discount_rate=0.07, inflation_rate=0.02))
    assert goal_free_config(cfg())[key] == "real"


# ── the templates ─────────────────────────────────────────────────────────


@pytest.mark.parametrize("tid", NINE)
def test_a_template_sizes_and_values_at_one_rate(tid):
    from models.finance import FinanceInputs
    from services.finance.case import LpBasis
    from services.finance.engine import rate_legs

    raw = T.solver_config(tid)
    c, fin = load(**raw), FinanceInputs.model_validate(raw["finance"])
    assert c.annuity_rate_basis == "real"
    assert PC.rates_in_force(c).real() == pytest.approx(
        (1 + fin.wacc_nominal) / (1 + fin.inflation) - 1, abs=1e-12
    )
    legs = rate_legs(
        fin, LpBasis(c.discount_rate, c.inflation_rate, c.auto_discount_periods)
    )
    assert set(legs.values()) == {"ok"}


@pytest.mark.parametrize("tid", ["eh_datacenter", "eh_microgrid_staged"])
def test_a_template_battery_stores_the_annual_cost_the_solve_charges(tid):
    n = T.BUILDERS[tid]()
    c = load(**T.solver_config(tid))
    stored = n.storage_units.capital_cost.copy()
    ny = PC.fom_horizon_factor(n)
    with PC.periodized_cost_view(n, c) as v:
        np.testing.assert_allclose(
            v.storage_units.capital_cost, stored * ny, rtol=1e-12
        )


def test_the_period_weights_and_the_annuity_use_one_rate():
    from services.solver.assumptions import auto_discount_factors

    c = load(**T.solver_config("eh_h2_hub_staged"))
    f = auto_discount_factors(T.BUILDERS["eh_h2_hub_staged"](), c)
    assert f["real_rate"] == PC.rates_in_force(c).real() == pytest.approx(REAL)


# ── the finance step ──────────────────────────────────────────────────────


def _finance(**fin):
    from models.finance import FinanceInputs

    return FinanceInputs.model_validate(
        {
            "financial_close": "2026-01-01",
            "wacc_nominal": 0.07,
            "inflation": 0.02,
            **fin,
        }
    )


def _legs(lp, **fin):
    from services.finance.engine import rate_legs

    return rate_legs(_finance(**fin), lp)


def test_a_real_case_is_compared_by_the_real_rates():
    from services.finance.case import LpBasis

    real = {"price_basis": "real", "currency_year": 2026, "inflation": None}
    lp = LpBasis(0.07, 0.02, asset_discount_rates={"pv": 0.07, "old": None})
    assert set(_legs(lp, **real, wacc_nominal=round(REAL, 6)).values()) == {"ok"}
    assert (
        _legs(lp, **real)["discount_rate"] == "differs"
    )  # 7 % real is not 7 % nominal
    other = LpBasis(0.07, 0.02, asset_discount_rates={"pv": 0.05})
    assert _legs(other, **real, wacc_nominal=round(REAL, 6))["asset_rates"] == "differs"


def test_the_rate_check_names_an_inflation_the_sizing_left_out():
    from services.finance.case import LpBasis

    # A project made from a template before the correction, single-year: once "consistent".
    assert _legs(LpBasis(0.07, 0.0))["inflation"] == "differs"
    assert _legs(LpBasis(0.07, 0.02))["inflation"] == "ok"
    old = _legs(LpBasis(0.07, 0.02, True, annuity_rate_basis="nominal"))
    assert old["inflation"] == "ok" and old["annuity_basis"] == "differs"
    # Errors that cancel in the real rate stay visible.
    assert "differs" in _legs(LpBasis(1.07 * 1.03 / 1.02 - 1, 0.03)).values()
    # A real case states no inflation.
    assert set(
        _legs(LpBasis(0.07, 0.0), price_basis="real", inflation=None).values()
    ) == {"ok"}
    # One that states an inflation expects it in the sizing.
    assert _legs(LpBasis(0.07, 0.0), price_basis="real")["inflation"] == "differs"
    # Without an inflation both bases are one rate.
    assert (
        _legs(LpBasis(0.07, 0.0, annuity_rate_basis="nominal"))["annuity_basis"] == "ok"
    )
    # A side that is not known is neither right nor wrong.
    assert set(_legs(None).values()) == {None}
    no_wacc = _legs(
        LpBasis(0.07, 0.02, asset_discount_rates={"pv": 0.05}), wacc_nominal=None
    )
    assert no_wacc["discount_rate"] is None and no_wacc["asset_rates"] is None


def test_the_rate_check_names_only_the_assets_at_another_rate_and_the_basis_used():
    from services.finance.case import LpBasis
    from services.finance.engine import _assets_with_other_rates, wacc_gate
    from types import SimpleNamespace

    fin = _finance()
    own = {"pv": 0.05, "wind": 0.07, "bess": None}
    assert _assets_with_other_rates(
        fin, LpBasis(0.07, 0.02, asset_discount_rates=own)
    ) == ["pv"]
    # Without a WACC there is nothing to compare with.
    unknown = _finance(wacc_nominal=None)
    assert (
        _assets_with_other_rates(unknown, LpBasis(0.07, asset_discount_rates=own)) == []
    )
    for basis, words in (("real", "real rate"), ("nominal", "nominal discount rate")):
        lp = LpBasis(0.07, 0.02, annuity_rate_basis=basis)
        gate = wacc_gate(SimpleNamespace(inputs=fin, lp_basis=lp))
        assert words in gate["annuity_basis"]


# ── contracts ─────────────────────────────────────────────────────────────


def test_a_dispatch_contract_price_is_deflated_once():
    from services.commercial.lp_bindings import constant_money

    price = np.array([50.0, 50.0, 60.0])
    years = np.array([2027, 2030, 2035])
    np.testing.assert_allclose(
        constant_money(price, years, 0.02), [50.0, 50 / 1.02**3, 60 / 1.02**8]
    )
    assert constant_money(price, years, 0.0) is price
    assert (
        constant_money(price, None, 0.02) is price
    )  # one modelled year is the base year


def test_the_redundancy_candidate_takes_the_project_rate():
    from services.adequacy.redundancy import apply_redundancy_scenario

    n = T.BUILDERS["eh_datacenter"]()
    c = cfg(discount_rate=0.09)
    undo, mutation = apply_redundancy_scenario(n, "n1_generation", cfg=c)
    if not mutation.get("applied"):
        undo, mutation = apply_redundancy_scenario(n, "eh_n1_generation", cfg=c)
    row = next(a for a in mutation["applied"] if a["name"] == "eh_spare_gen")
    assert math.isnan(n.generators.at["eh_spare_gen", "discount_rate"])
    with PC.periodized_cost_view(n, c) as v:
        assert v.c["Generator"].capital_cost["eh_spare_gen"] == pytest.approx(
            row["capital_cost"] * PC.fom_horizon_factor(n)
        )
