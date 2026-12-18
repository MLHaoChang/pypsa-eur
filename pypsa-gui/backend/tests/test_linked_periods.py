"""
DC study chain issue 10 (owner decision DC-CHAIN-D5): twelve linked representative days.

`time_aggregation_service` picks one day per month (`lf_time_base="monthly_linked"`) and
`services/solver/linked_periods.py` chains the storage SOC across them. Covered here: the day
selection and weights, the SOC continuity constraint (chain, superposition, last-repeat bounds,
standing loss, cyclic and initial ends, linkage off), the sizing loop's reduced rounds, and the
fidelity of 288 h against 8760 h on the data-centre template (tolerances in
`.scratch/dc-template-study-chain/spec.md` §2.1).
"""

from __future__ import annotations

from types import SimpleNamespace as NS

import numpy as np
import pandas as pd
import pypsa
import pytest

from services import time_aggregation_service as tas
from services.adequacy.sizing_loop_runner import _PeriodView, reduce_year
from services.solver import linked_periods as lp


YEAR = pd.date_range("2030-01-01", periods=8760, freq="h")
DAYS_IN_MONTH = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)


def _cfg(**kw):
    return NS(lf_time_base="monthly_linked", **kw)


def _seasonal(
    kind="Store", *, standing_loss=0.0, cyclic=True, initial=0.0, gas_cost=400.0
):
    """A year that rewards moving energy between seasons: winter load is higher, summer PV larger."""
    n = pypsa.Network()
    n.set_snapshots(YEAR)
    n.add("Bus", "b")
    h = np.arange(8760)
    winter = np.cos(2 * np.pi * h / 8760)
    n.add("Load", "l", bus="b", p_set=10 + 3 * winter)
    pv = np.clip(np.sin(2 * np.pi * (h % 24 - 6) / 24), 0, None) * (1 - 0.6 * winter)
    n.add(
        "Generator", "pv", bus="b", p_nom_extendable=True, capital_cost=60, p_max_pu=pv
    )
    n.add("Generator", "gas", bus="b", p_nom=30, marginal_cost=gas_cost)
    if kind == "Store":
        n.add(
            "Store",
            "seas",
            bus="b",
            e_nom_extendable=True,
            capital_cost=0.05,
            e_cyclic=cyclic,
            standing_loss=standing_loss,
            e_initial=initial,
        )
    else:
        n.add(
            "StorageUnit",
            "bat",
            bus="b",
            p_nom_extendable=True,
            capital_cost=20,
            max_hours=6,
            cyclic_state_of_charge=cyclic,
            state_of_charge_initial=initial,
            standing_loss=standing_loss,
            efficiency_store=0.95,
            efficiency_dispatch=0.95,
        )
    return n


def _on_days(n, **cfg):
    out, info = reduce_year(n, _cfg(**cfg))
    return out, info


def _solve(n):
    status, _ = n.optimize(
        solver_name="highs",
        extra_functionality=lp.add_linked_storage_constraints,
        solver_options={"output_flag": False},
        progress=False,
        include_objective_constant=False,
    )
    assert status == "ok"
    return n


def _days(n):
    lay = lp.layout(n)
    bounds = list(lay["day_starts"]) + [len(n.snapshots)]
    return [(bounds[i], bounds[i + 1] - 1, w) for i, w in enumerate(lay["day_weights"])]


# ── weights and the layout marker ─────────────────────────────────────────


def test_reduce_year_puts_the_network_on_the_days():
    n = _seasonal()
    out, info = _on_days(n)
    assert (
        len(out.snapshots) == 288 and len(n.snapshots) == 8760
    )  # the original is untouched
    assert (
        info["time_base"] == "monthly_linked"
        and info["reduced"]
        and info["linkage"] is True
    )
    sw = out.snapshot_weightings
    assert sw["objective"].sum() == pytest.approx(8760.0)
    assert sw["generators"].sum() == pytest.approx(8760.0)
    assert (sw["stores"] == 1.0).all()  # the SOC moves by real hours within a day
    assert sw["objective"].iloc[0] == pytest.approx(31.0) and sw["objective"].iloc[
        24
    ] == pytest.approx(28.0)
    lay = lp.layout(out)
    assert lay["day_starts"] == list(range(0, 288, 24)) and lay["linkage"] is True


def test_a_weighted_week_keeps_its_scale_to_the_year():
    from project_templates import eh_templates as T

    n = T.build_eh_datacenter()  # one July week, each hour weighted 8760/168
    out, _ = _on_days(n)
    assert len(out.snapshots) == 24 and lp.layout(out)["day_weights"] == pytest.approx(
        [7.0]
    )
    assert out.snapshot_weightings["objective"].sum() == pytest.approx(8760.0)
    assert (out.snapshot_weightings["stores"] == 1.0).all()


def test_layout_is_dropped_once_the_snapshots_change():
    out, _ = _on_days(_seasonal())
    assert lp.layout(out) is not None
    out.set_snapshots(out.snapshots[:100])
    assert lp.layout(out) is None
    assert lp._wrap_with_linked_periods(out, None) is None


def test_the_lp_chain_wraps_only_a_network_on_linked_days():
    def user(n, s):
        return None

    assert lp._wrap_with_linked_periods(_seasonal(), user) is user
    out, _ = _on_days(_seasonal())
    assert lp._wrap_with_linked_periods(out, user) is not user


def test_apply_refuses_a_clustered_result_and_a_multi_period_network():
    with pytest.raises(ValueError, match="monthly_linked"):
        lp.apply_linked_days(
            _seasonal(),
            tas.AggregationResult(
                pd.MultiIndex.from_arrays([[], []]), pd.Series(dtype=float), 0
            ),
        )
    n = _seasonal()
    r = tas.aggregate_period_snapshots(_PeriodView(n), 0, _cfg())
    tas.clear_cache()
    n.investment_periods = [2030]
    with pytest.raises(ValueError, match="one investment period"):
        lp.apply_linked_days(n, r)


def test_myopic_refuses_monthly_linked():
    from services.solver import myopic

    n = pypsa.Network()
    n.set_snapshots(pd.MultiIndex.from_product([[2030, 2040], YEAR[:48]]))
    n.investment_periods = [2030, 2040]
    with pytest.raises(ValueError, match="single-period"):
        myopic._build_iteration_snapshots(
            n,
            2030,
            [2030, 2040],
            NS(lf_aggregate_future=True, lf_time_base="monthly_linked"),
        )


def test_the_project_lp_chain_adds_the_linked_rows():
    from services.solver_service import SolverConfig, build_lp_chain

    n, _ = _on_days(_seasonal())
    status, _ = n.optimize(
        solver_name="highs",
        extra_functionality=build_lp_chain(n, SolverConfig(), None),
        solver_options={"output_flag": False},
        progress=False,
        include_objective_constant=False,
    )
    assert status == "ok"
    assert "linked_days-Store-e" in n.model.variables
    assert "linked_days-Store-seas-d0-link" in n.model.constraints


# ── SOC continuity ────────────────────────────────────────────────────────


def _soc_and_inter(n, kind):
    if kind == "Store":
        soc, var = n.stores_t.e["seas"], "linked_days-Store-e"
    else:
        soc, var = (
            n.storage_units_t.state_of_charge["bat"],
            "linked_days-StorageUnit-state_of_charge",
        )
    name = "seas" if kind == "Store" else "bat"
    E = n.model.solution[var].sel(name=name).to_numpy()
    return soc.to_numpy(), E


@pytest.mark.parametrize(
    "kind, loss", [("Store", 0.0), ("Store", 2e-5), ("StorageUnit", 1e-4)]
)
def test_soc_continuity_chains_the_days(kind, loss):
    n, _ = _on_days(_seasonal(kind, standing_loss=loss))
    _solve(n)
    soc, E = _soc_and_inter(n, kind)
    days = _days(n)
    keep = 1.0 - loss
    for d, (a, b, w) in enumerate(days):
        L = keep ** (b - a + 1)
        delta = soc[b] - L * E[d]
        g = w if loss == 0 else (1 - L**w) / (1 - L)
        nxt = E[(d + 1) % len(days)]  # cyclic: the last month wraps onto the first
        assert nxt == pytest.approx(
            L**w * E[d] + g * delta, abs=1e-4 * max(1.0, abs(nxt))
        )
    if loss == 0:
        assert E[1] - E[0] == pytest.approx(31 * (soc[23] - E[0]), abs=1e-3)


def test_every_repeat_of_a_day_stays_within_the_store():
    n, _ = _on_days(_seasonal("Store"))
    _solve(n)
    soc, E = _soc_and_inter(n, "Store")
    cap = float(n.stores.at["seas", "e_nom_opt"])
    assert cap > 1000  # the store moves energy between seasons
    for d, (a, b, w) in enumerate(_days(n)):
        delta = soc[b] - E[d]
        for k in range(int(w)):
            level = soc[a : b + 1] + k * delta
            assert level.min() >= -1e-6 * cap and level.max() <= cap * (1 + 1e-6)
    # The SOC chain reaches the store's ceiling somewhere: the last-repeat rows bind.
    peak = max(
        (soc[a : b + 1] + (w - 1) * (soc[b] - E[d])).max()
        for d, (a, b, w) in enumerate(_days(n))
    )
    assert peak == pytest.approx(cap, rel=1e-4)


def test_a_non_cyclic_store_starts_at_its_initial_level():
    n, _ = _on_days(_seasonal(cyclic=False, initial=500.0))
    _solve(n)
    _soc, E = _soc_and_inter(n, "Store")
    assert E[0] == pytest.approx(500.0)
    assert "linked_days-Store-seas-d11-link" not in n.model.constraints


def test_within_a_day_the_balance_is_pypsas():
    n, _ = _on_days(_seasonal("StorageUnit", standing_loss=1e-4))
    _solve(n)
    su = n.storage_units_t
    soc = su.state_of_charge["bat"].to_numpy()
    net = 0.95 * su.p_store["bat"].to_numpy() - su.p_dispatch["bat"].to_numpy() / 0.95
    starts = set(lp.layout(n)["day_starts"])
    for t in range(1, len(soc)):
        if t not in starts:
            assert soc[t] == pytest.approx((1 - 1e-4) * soc[t - 1] + net[t], abs=1e-5)


# ── GK A plan conditions (C1, C2, C3, C4, C6) ─────────────────────────────

DAYS12 = pd.date_range("2030-03-01", periods=288, freq="h")


def _mixed():
    """288 h with every storage shape the rebuild covers: StorageUnits with standing loss, efficiencies,
    inflow and spill, Stores with e_min_pu / e_max_pu series; extendable and fixed; cyclic and not."""
    n = pypsa.Network()
    n.set_snapshots(DAYS12)
    n.add("Bus", "b")
    h = np.arange(288)
    n.add(
        "Load",
        "l",
        bus="b",
        p_set=20 + 5 * np.sin(2 * np.pi * h / 24) + 3 * np.sin(2 * np.pi * h / 288),
    )
    n.add(
        "Generator",
        "grid",
        bus="b",
        p_nom=60,
        marginal_cost=50 + 30 * np.sin(2 * np.pi * (h - 6) / 24) + 0.01 * h,
    )
    n.add(
        "Generator",
        "pv",
        bus="b",
        p_nom=25,
        p_max_pu=np.clip(np.sin(2 * np.pi * (h % 24 - 6) / 24), 0, None),
    )
    n.add(
        "StorageUnit",
        "su_cyc",
        bus="b",
        p_nom_extendable=True,
        capital_cost=3.0,
        max_hours=4,
        cyclic_state_of_charge=True,
        standing_loss=1e-3,
        efficiency_store=0.9,
        efficiency_dispatch=0.92,
        inflow=0.5 + 0.4 * np.sin(2 * np.pi * h / 288),
    )
    n.add(
        "StorageUnit",
        "su_init",
        bus="b",
        p_nom=5,
        max_hours=3,
        cyclic_state_of_charge=False,
        state_of_charge_initial=7.0,
        standing_loss=5e-4,
        efficiency_store=0.95,
        efficiency_dispatch=0.95,
    )
    n.add(
        "Store",
        "st_cyc",
        bus="b",
        e_nom_extendable=True,
        capital_cost=1.0,
        e_cyclic=True,
        standing_loss=2e-3,
    )
    n.add(
        "Store",
        "st_init",
        bus="b",
        e_nom=30,
        e_cyclic=False,
        e_initial=12.0,
        standing_loss=1.5e-3,  # PyPSA applies none to the initial level itself
        e_min_pu=0.1 + 0.05 * (h % 24 > 12),
        e_max_pu=0.95,
    )
    return n


def _unit_days(n, linkage=True, per_day=24):
    """`n` on its own 288 steps as linked days of `per_day` steps and weight 1: the same model as PyPSA's
    sequential one."""
    idx = pd.MultiIndex.from_product([[0], n.snapshots])
    days = 288 // per_day
    r = tas.AggregationResult(
        idx,
        pd.Series(1.0, index=idx),
        days,
        mode="monthly_linked",
        day_starts=tuple(range(0, 288, per_day)),
        day_weights=(1.0,) * days,
        linkage=linkage,
    )
    lp.apply_linked_days(n, r)
    return n


def test_unit_weight_days_reproduce_pypsas_sequential_model():
    ref = _solve(_mixed())
    linked = _solve(_unit_days(_mixed()))
    assert linked.objective == pytest.approx(ref.objective, rel=1e-9)
    assert (
        "linked_days-Store-st_cyc-d11-link" in linked.model.constraints
    )  # cyclic: wraps onto day 0
    assert (
        "linked_days-Store-st_init-d11-link" not in linked.model.constraints
    )  # not cyclic: no wrap
    assert "linked_days-Store-st_init-init" in linked.model.constraints
    assert "linked_days-StorageUnit-su_cyc-init" not in linked.model.constraints
    # Weight 1: each day is its own last repeat, so no extra bound rows.
    assert not any(
        c.startswith("linked_days-") and c.endswith("-lower")
        for c in linked.model.constraints
    )
    # The SOC path: fix the reference's flows on the linked model and it reproduces the same levels.
    assert (
        "StorageUnit-spill" in linked.model.variables
    )  # the inflow asset's spill is in the rebuilt balance
    pinned = _unit_days(_mixed())
    for g in ("grid", "pv"):
        pinned.generators_t.p_min_pu[g] = (
            ref.generators_t.p[g] / pinned.generators.at[g, "p_nom"]
        )
        pinned.generators_t.p_max_pu[g] = (
            ref.generators_t.p[g] / pinned.generators.at[g, "p_nom"]
        )
    _solve(pinned)
    assert pinned.objective == pytest.approx(ref.objective, rel=1e-9)
    np.testing.assert_allclose(
        pinned.storage_units_t.state_of_charge.sum(axis=1),
        ref.storage_units_t.state_of_charge.sum(axis=1),
        rtol=1e-6,
        atol=1e-6,
    )
    np.testing.assert_allclose(
        pinned.stores_t.e.sum(axis=1), ref.stores_t.e.sum(axis=1), rtol=1e-6, atol=1e-6
    )


def test_a_cyclic_and_a_non_cyclic_store_in_one_network_each_follow_their_own_flag():
    n = _solve(_unit_days(_mixed()))
    E = n.model.solution["linked_days-Store-e"]
    e = n.stores_t.e
    # Cyclic: the year's last level feeds day 0. Not cyclic: day 0 starts at e_initial.
    assert float(E.sel(name="st_cyc", day=0)) == pytest.approx(
        float(e["st_cyc"].iloc[-1]), abs=1e-6
    )
    # The first step's row is e[0] = (1 − loss)·E[0] + flows, and PyPSA's is e[0] = e_initial + flows.
    assert float(E.sel(name="st_init", day=0)) == pytest.approx(
        12.0 / (1 - 1.5e-3), abs=1e-9
    )


def test_linkage_off_adds_only_the_cyclic_day_starts():
    n = _solve(_unit_days(_mixed(), linkage=False))
    rows = [c for c in n.model.constraints if c.startswith("linked_days-")]
    assert rows and all(c.endswith("-start") for c in rows)


def test_missing_pypsa_balance_is_refused_loudly():
    n = _unit_days(_mixed())
    n.optimize.create_model()
    n.model.remove_constraints("Store-energy_balance")
    with pytest.raises(RuntimeError, match="Store-energy_balance"):
        lp.add_linked_storage_constraints(n, n.snapshots)


def test_weights_are_month_days_times_the_step_and_stores_the_step():
    out, _ = _on_days(_seasonal())
    sw = out.snapshot_weightings
    assert sw["objective"].iloc[:24].tolist() == [31.0] * 24
    assert sw["generators"].iloc[:24].tolist() == [31.0] * 24
    assert sw["objective"].iloc[24:48].tolist() == [28.0] * 24
    assert sw["objective"].iloc[-24:].tolist() == [31.0] * 24
    assert sw["stores"].tolist() == [1.0] * 288


def test_standing_loss_within_a_day_runs_on_real_hours():
    out, _ = _on_days(_seasonal(standing_loss=0.01))
    _solve(out)
    e, p = out.stores_t.e["seas"].to_numpy(), out.stores_t.p["seas"].to_numpy()
    for t in range(1, 24):  # one hour of loss per step, not 31 (the month weight)
        assert e[t] == pytest.approx(0.99 * e[t - 1] - p[t], abs=1e-6)


@pytest.mark.parametrize(
    "cfg",
    [
        dict(lf_time_base="monthly_linked"),
        dict(lf_time_base="monthly_linked", lf_linkage=False),
        dict(lf_time_base="monthly_linked", lf_day_selection="peak_load"),
        dict(lf_linkage=False),
    ],
)
def test_no_linked_day_field_moves_the_config_identity(cfg):
    # Only the sizing loop's inner rounds read them, and the loop keeps no stamp (GK A (41)).
    from services.finance.investment_case_runner import assumptions_digest
    from services.reliability_goal import goal_free_config
    from services.solver_service import SolverConfig

    d = goal_free_config(SolverConfig(**cfg))
    assert not {"lf_time_base", "lf_linkage", "lf_day_selection"} & set(d)
    assert d == goal_free_config(SolverConfig())
    base = dict(finance={"a": 1}, commercial=None, dispatch="d0", packs={})
    assert (
        assumptions_digest(solver=SolverConfig(**cfg), **base)[0]
        == assumptions_digest(solver=SolverConfig(), **base)[0]
    )


def test_network_input_fingerprint_ignores_the_time_base(
    session_ctx, client, install_network
):
    from services.solver_service import SolverConfig
    from services.workflow_tools import _network_input_fingerprint
    from tests.conftest import build_network

    install_network(build_network())
    ctx = session_ctx(client)
    ctx.solver_state["solver_config"] = SolverConfig()
    before = (
        _network_input_fingerprint(ctx),
        _network_input_fingerprint(ctx, exact=True),
    )
    ctx.solver_state["solver_config"] = SolverConfig(
        lf_time_base="monthly_linked", lf_linkage=False, lf_day_selection="peak_load"
    )
    assert (
        _network_input_fingerprint(ctx),
        _network_input_fingerprint(ctx, exact=True),
    ) == before
    # A field the solve reads still moves it, so the check above is not vacuous.
    ctx.solver_state["solver_config"] = SolverConfig(voll=1234.0)
    assert _network_input_fingerprint(ctx) != before[0]


@pytest.mark.parametrize(
    "cfg, words",
    [
        (dict(solve_strategy="rolling"), "solves rolling"),
        (dict(solve_strategy="myopic"), "solves myopic"),
        (dict(sclopf=True), "SCLOPF"),
    ],
)
def test_the_sizing_loop_refuses_linked_days_with_rolling_myopic_or_sclopf(cfg, words):
    from services.adequacy.sizing_loop_runner import refusals
    from services.solver_service import SolverConfig

    assert any(
        words in r for r in refusals(SolverConfig(lf_time_base="monthly_linked", **cfg))
    )
    assert not any("linked" in r for r in refusals(SolverConfig(**cfg)))


def test_the_basis_note_names_the_time_base_and_the_linkage():
    from services.adequacy.sizing_loop_runner import linked_days_line
    from services.solver_service import SolverConfig

    _, info = _on_days(_seasonal())
    on = linked_days_line(SolverConfig(lf_time_base="monthly_linked"), info)
    off = linked_days_line(
        SolverConfig(
            lf_time_base="monthly_linked",
            lf_linkage=False,
            lf_day_selection="peak_load",
        ),
        info,
    )
    assert "12 linked representative days (one medoid day per month, 288 h," in on
    assert "chained day to day" in on
    assert "a day's repeats within its month are not joined" in on
    assert on.endswith("the final round solves the full year")
    assert "peak-load" in off and "linkage off" in off


def test_the_basis_note_counts_the_networks_own_days():
    # January to June: six days, 144 h, not a calendar year's twelve.
    from services.adequacy.sizing_loop_runner import linked_days_line

    n = _seasonal()
    n.set_snapshots(n.snapshots[n.snapshots < pd.Timestamp(YEAR[0].year, 7, 1)])
    _, info = _on_days(n)
    line = linked_days_line(_cfg(), info)
    assert "6 linked representative days (one medoid day per month, 144 h," in line
    half = _half_hourly(_seasonal())
    _, info = _on_days(half)
    assert "12 linked representative days (one medoid day per month, 144 h," in (
        linked_days_line(_cfg(), info)
    )


# ── mutant-run gaps (C7): sub-hourly steps, bound shapes, guards ──────────


def _half_hourly(n):
    """The same 288 steps read as half-hours: every weight 0.5 h, so elapsed hours enter the balance."""
    n.snapshot_weightings.loc[:, :] = 0.5
    return n


def test_half_hour_steps_reproduce_pypsas_sequential_model():
    ref = _solve(_half_hourly(_mixed()))
    linked = _solve(_unit_days(_half_hourly(_mixed()), per_day=48))
    assert lp.layout(linked)["day_starts"] == list(range(0, 288, 48))
    assert linked.objective == pytest.approx(ref.objective, rel=1e-9)


def _repeat_levels(n, comp, name, attr):
    """Every repeat k = 0 .. w−1 of every day: (level path, lower, upper) as the true SOC bounds give them."""
    static = n.static(comp)
    soc = getattr(n, "storage_units_t" if comp == "StorageUnit" else "stores_t")[attr][
        name
    ].to_numpy()
    E = n.model.solution[f"linked_days-{comp}-{attr}"].sel(name=name).to_numpy()
    loss = float(static.at[name, "standing_loss"])
    if comp == "StorageUnit":
        cap = float(static.at[name, "p_nom_opt"]) * float(static.at[name, "max_hours"])
        lo_pu = np.zeros(len(soc))
        hi_pu = np.ones(len(soc))
    else:
        cap = float(static.at[name, "e_nom_opt"])
        lo_pu = n.get_switchable_as_dense("Store", "e_min_pu")[name].to_numpy()
        hi_pu = n.get_switchable_as_dense("Store", "e_max_pu")[name].to_numpy()
    out = []
    for d, (a, b, w) in enumerate(_days(n)):
        decay = (1 - loss) ** np.arange(1, b - a + 2)
        L = decay[-1]
        delta = soc[b] - L * E[d]
        for k in range(int(round(w))):
            g = k if loss == 0 else (1 - L**k) / (1 - L)
            out.append(
                (
                    soc[a : b + 1] + decay * ((L**k - 1) * E[d] + g * delta),
                    lo_pu[a : b + 1] * cap,
                    hi_pu[a : b + 1] * cap,
                )
            )
    return out, cap


def _bounded(kind, fixed, loss=2e-5):
    """A seasonal year whose storage must hit its bounds: standing loss, e_min_pu / e_max_pu inside 0..1,
    a StorageUnit's energy at max_hours × p_nom; a fixed size too small for the season, or a priced one."""
    n = _seasonal(kind, standing_loss=loss)
    if kind == "Store":
        n.stores.loc["seas", ["e_min_pu", "e_max_pu"]] = [0.1, 0.8]
        if fixed:
            n.stores.loc["seas", ["e_nom_extendable", "e_nom"]] = [False, 8000.0]
    else:
        n.storage_units.loc["bat", ["max_hours", "capital_cost"]] = [400.0, 2.0]
        if fixed:
            n.storage_units.loc["bat", ["p_nom_extendable", "p_nom"]] = [False, 20.0]
    out, _ = _on_days(n)
    return _solve(out)


@pytest.mark.parametrize("kind", ["Store", "StorageUnit"])
@pytest.mark.parametrize("fixed", [True, False])
@pytest.mark.parametrize("loss", [2e-5, 3e-4])
def test_every_repeat_stays_within_the_true_bounds(kind, fixed, loss):
    n = _bounded(kind, fixed, loss)
    name, attr = ("seas", "e") if kind == "Store" else ("bat", "state_of_charge")
    levels, cap = _repeat_levels(
        n, kind, name, attr
    )  # loss 3e-4/h: 0.7 %/day, the decay D(t) shows
    tol = 1e-6 * max(cap, 1.0)
    assert cap > 100.0  # the storage is in use
    for level, lo, hi in levels:
        assert (level >= lo - tol).all() and (level <= hi + tol).all()
    # The bounds bind on some repeat, so a looser row would show above as a violation.
    assert min(float((hi - level).min()) for level, lo, hi in levels) == pytest.approx(
        0.0, abs=1e-4 * cap
    )


def test_apply_refuses_mismatched_or_foreign_days():
    n = _seasonal()
    r = tas.aggregate_period_snapshots(_PeriodView(n), 0, _cfg())
    tas.clear_cache()
    with pytest.raises(ValueError, match="do not match"):
        lp.apply_linked_days(n.copy(), r, keep=n.snapshots[:10])
    with pytest.raises(ValueError, match="not snapshots of this network"):
        lp.apply_linked_days(
            n.copy(), r, keep=n.snapshots[:288] + pd.Timedelta("30min")
        )


def _marked(n):
    n.meta[lp.MARKER] = {
        "day_starts": [0],
        "day_weights": [1.0],
        "linkage": True,
        "snapshots": len(n.snapshots),
    }
    return n


def test_the_rows_refuse_a_multi_index_or_a_partial_snapshot_set():
    n = pypsa.Network()
    n.set_snapshots(
        pd.MultiIndex.from_product([[2030], YEAR[:24]])
    )  # MultiIndex, no investment periods
    with pytest.raises(ValueError, match="one investment period"):
        lp.add_linked_storage_constraints(_marked(n), n.snapshots)
    n = _marked(_seasonal())
    n.set_snapshots(YEAR[:24])
    _marked(n)
    with pytest.raises(ValueError, match="whole day set"):
        lp.add_linked_storage_constraints(n, n.snapshots[:10])


def test_layout_of_an_object_without_meta_is_none():
    assert lp.layout(NS(snapshots=YEAR[:24])) is None
    assert lp.layout(NS(snapshots=YEAR[:24], meta=None)) is None


def _plain_solve_log(**cfg):
    import queue
    import threading

    from services.pypsa_service import PyPSAService
    from services.solver_service import SolverConfig, run_simulation

    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2025-01-01", periods=24, freq="h"))
    n.add("Bus", "b")
    n.add("Generator", "g", bus="b", p_nom=10.0, marginal_cost=1.0)
    n.add("Load", "l", bus="b", p_set=5.0)
    PyPSAService.set_network(n)
    log_q: queue.SimpleQueue = queue.SimpleQueue()
    status, condition = run_simulation(
        SolverConfig(**cfg), n, PyPSAService.get_lock(), threading.Event(), log_q
    )
    assert status in ("ok", "optimal"), (status, condition)
    lines = []
    while not log_q.empty():
        lines.append(str(log_q.get_nowait()))
    return lines, n


def test_a_plain_solve_warns_that_it_ignores_the_linked_days():
    lines, n = _plain_solve_log(lf_time_base="monthly_linked")
    assert (
        "[PHASE] WARN: the linked representative days (lf_time_base monthly_linked) apply to the sizing "
        "loop's inner rounds only; this solve ignores them and runs on the network's own snapshots"
    ) in lines
    assert len(n.snapshots) == 24  # it did run on its own snapshots
    quiet, _ = _plain_solve_log()
    assert not any("linked representative days" in line for line in quiet)


def test_the_sizing_loop_notes_the_days_its_inner_rounds_solved():
    from services.adequacy.sizing_loop_runner import run_sizing
    from tests.test_sizing_loop_runner import _config, _inputs, _weak_flat_d

    n = _weak_flat_d()
    n.set_snapshots(
        n.snapshots[:48]
    )  # two whole days of one month: one representative day
    out = run_sizing(n, _config(lf_time_base="monthly_linked"), _inputs(reduce=True))
    inner = [r for r in out["rounds"] if r["basis"] == "rounds"]
    assert inner and all(r["info"]["time_base"] == "monthly_linked" for r in inner)
    assert (
        "inner rounds solve 1 linked representative day (one medoid day per month, 24 h,"
        in out["basis_note"]
    )
