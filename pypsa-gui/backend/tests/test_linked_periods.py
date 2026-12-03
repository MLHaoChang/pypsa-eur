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

import logging
from types import SimpleNamespace as NS

import numpy as np
import pandas as pd
import pypsa
import pytest

from services import time_aggregation_service as tas
from services.adequacy.sizing_loop_runner import _PeriodView, reduce_year
from services.solver import linked_periods as lp

logging.getLogger("pypsa").setLevel(logging.ERROR)
logging.getLogger("linopy").setLevel(logging.ERROR)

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


# ── day selection ─────────────────────────────────────────────────────────


def test_one_day_per_month_in_calendar_order_weighted_by_its_days():
    r = tas.aggregate_period_snapshots(_PeriodView(_seasonal()), 0, _cfg())
    tas.clear_cache()
    ts = pd.DatetimeIndex(r.snapshots.get_level_values(1))
    assert (
        len(r.snapshots) == 288
        and r.typical_periods == 12
        and r.mode == "monthly_linked"
    )
    assert r.day_starts == tuple(range(0, 288, 24))
    assert [ts[s].month for s in r.day_starts] == list(range(1, 13))
    for s in r.day_starts:  # each block is one whole calendar day
        assert (ts[s : s + 24].normalize() == ts[s].normalize()).all() and ts[
            s
        ].hour == 0
    assert r.day_weights == pytest.approx(DAYS_IN_MONTH)
    assert r.weights.sum() == pytest.approx(8760.0)
    assert r.linkage is True


def test_medoid_is_the_day_closest_to_its_month_and_peak_load_the_highest():
    n = _seasonal()
    load = pd.Series(10.0, index=YEAR)
    # January: every day flat at 10 except day 5 at 12 and day 20 at 30; the medoid is a flat day,
    # and the first flat day breaks the tie. Day 20 has the peak.
    load[YEAR.day == 5] += 2.0
    load[(YEAR.month == 1) & (YEAR.day == 20)] += 20.0
    n.loads_t.p_set["l"] = load.to_numpy()
    n.generators_t.p_max_pu["pv"] = 0.5
    r = tas.aggregate_period_snapshots(_PeriodView(n), 0, _cfg())
    jan = pd.DatetimeIndex(r.snapshots.get_level_values(1))[0]
    tas.clear_cache()
    r = tas.aggregate_period_snapshots(
        _PeriodView(n), 0, _cfg(lf_day_selection="peak_load")
    )
    peak = pd.DatetimeIndex(r.snapshots.get_level_values(1))[0]
    tas.clear_cache()
    assert jan.day == 1
    assert peak.day == 20


def test_medoid_is_the_central_day_of_a_month():
    n = _seasonal()
    load = pd.Series(
        10.0 + YEAR.day.to_numpy(), index=YEAR
    )  # day d sits at 10 + d: the middle day is the medoid
    n.loads_t.p_set["l"] = load.to_numpy()
    n.generators_t.p_max_pu["pv"] = 0.5
    r = tas.aggregate_period_snapshots(_PeriodView(n), 0, _cfg())
    tas.clear_cache()
    days = [
        pd.DatetimeIndex(r.snapshots.get_level_values(1))[s].day for s in r.day_starts
    ]
    assert days[:2] == [
        16,
        14,
    ]  # 31 days: the 16th; 28 days: the 14th and 15th tie, the first wins


def test_partial_month_weights_the_hours_it_has():
    n = _seasonal()
    n.set_snapshots(YEAR[24 * 10 : 24 * 45])  # 11 Jan .. 14 Feb
    r = tas.aggregate_period_snapshots(_PeriodView(n), 0, _cfg())
    tas.clear_cache()
    assert r.typical_periods == 2
    assert r.day_weights == pytest.approx((21.0, 14.0))
    assert r.weights.sum() == pytest.approx(35 * 24)


@pytest.mark.parametrize(
    "bad, match",
    [
        (dict(lf_day_selection="mean"), "lf_day_selection"),
    ],
)
def test_bad_selection_is_refused(bad, match):
    with pytest.raises(ValueError, match=match):
        tas.aggregate_period_snapshots(_PeriodView(_seasonal()), 0, _cfg(**bad))
    tas.clear_cache()


def test_no_whole_day_is_refused():
    n = _seasonal()
    n.set_snapshots(YEAR[3:20])
    with pytest.raises(ValueError, match="no whole day"):
        tas.aggregate_period_snapshots(_PeriodView(n), 0, _cfg())
    tas.clear_cache()


def test_a_month_without_a_whole_day_is_refused_not_dropped():
    n = _seasonal()
    n.set_snapshots(
        YEAR[24 * 31 - 5 : 24 * 31 + 24 * 28]
    )  # five hours of January, then all of February
    with pytest.raises(ValueError, match="2030-01 has no whole day"):
        tas.aggregate_period_snapshots(_PeriodView(n), 0, _cfg())
    tas.clear_cache()


def test_the_cache_tells_the_time_bases_apart():
    a = tas._cfg_fingerprint(_cfg())
    assert a != tas._cfg_fingerprint(_cfg(lf_linkage=False))
    assert a != tas._cfg_fingerprint(_cfg(lf_day_selection="peak_load"))
    assert a != tas._cfg_fingerprint(NS())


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


def test_linkage_off_cycles_each_day_and_cannot_shift_seasons():
    full = _solve(_seasonal())
    on, _ = _on_days(_seasonal())
    off, info = _on_days(_seasonal(), lf_linkage=False)
    _solve(on)
    _solve(off)
    assert info["linkage"] is False
    assert "linked_days-Store-e" not in off.model.variables
    e = off.stores_t.e["seas"].to_numpy()
    flows = off.stores_t.p["seas"].to_numpy()
    for a, b, _w in _days(off):  # each day's first step follows its own last step
        assert e[a] == pytest.approx(e[b] - flows[a], abs=1e-4)
    assert on.objective == pytest.approx(full.objective, rel=0.03)
    assert off.objective > 1.5 * on.objective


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


# ── the data-centre template, 288 h against 8760 h ────────────────────────


def _dc_year(connection_mw=None):
    """The data-centre template's representative week tiled to a calendar year with seasonal factors (PV
    up in summer, cooling up in summer, wholesale price up in winter). `connection_mw` widens the grid
    connection so the battery has headroom to arbitrage."""
    from project_templates import eh_templates as T

    n = T.build_eh_datacenter()
    doy = np.arange(8760) / 24.0
    summer = np.cos(2 * np.pi * (doy - 182) / 365)

    def tile(df):
        return pd.DataFrame(
            np.resize(df.to_numpy(), (8760, df.shape[1])),
            index=YEAR,
            columns=df.columns,
        )

    pv, load, price = (
        tile(n.generators_t.p_max_pu),
        tile(n.loads_t.p_set),
        tile(n.generators_t.marginal_cost),
    )
    n.set_snapshots(YEAR)
    n.snapshot_weightings.loc[:, :] = 1.0
    n.generators_t.p_max_pu = pv.mul(1 + 0.45 * summer, axis=0).clip(0, 1)
    load["cooling"] = load["cooling"] * (1 + 0.25 * summer)
    n.loads_t.p_set = load
    n.generators_t.marginal_cost = price.mul(1 - 0.2 * summer, axis=0)
    if connection_mw:
        n.links.at["grid_import", "p_nom"] = connection_mw
    return n


def _throughput(n):
    w = n.snapshot_weightings["objective"]
    return float(n.storage_units_t.p_dispatch.mul(w, axis=0).sum().sum())


@pytest.mark.parametrize("connection_mw", [None, 80.0])
def test_dc_template_288h_tracks_8760h(connection_mw):
    full = _solve(_dc_year(connection_mw))
    days, _ = _on_days(_dc_year(connection_mw))
    _solve(days)
    assert len(days.snapshots) == 288
    # The spec's tolerances (§2.1, accepted by GK A): annual cost ±3 %, storage throughput ±10 %.
    assert days.objective == pytest.approx(full.objective, rel=0.03)
    assert _throughput(days) == pytest.approx(_throughput(full), rel=0.10, abs=1e-6)
    if connection_mw:
        assert (
            _throughput(full) > 1000.0
        )  # the battery cycles, so the throughput check has teeth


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
        e_min_pu=0.1 + 0.05 * (h % 24 > 12),
        e_max_pu=0.95,
    )
    return n


def _unit_days(n, linkage=True):
    """`n` on its own 288 h as twelve linked days of weight 1: the same model as PyPSA's sequential one."""
    idx = pd.MultiIndex.from_product([[0], n.snapshots])
    r = tas.AggregationResult(
        idx,
        pd.Series(1.0, index=idx),
        12,
        mode="monthly_linked",
        day_starts=tuple(range(0, 288, 24)),
        day_weights=(1.0,) * 12,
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
    assert float(E.sel(name="st_init", day=0)) == pytest.approx(
        12.0, abs=1e-9
    )  # no standing loss on st_init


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
    "field, value",
    [
        ("lf_time_base", "clustered"),
        ("lf_linkage", False),
        ("lf_day_selection", "peak_load"),
    ],
)
def test_each_field_moves_the_fingerprints(field, value):
    from services.finance.investment_case_runner import assumptions_digest
    from services.reliability_goal import goal_free_config
    from services.solver_service import SolverConfig

    linked = SolverConfig(lf_time_base="monthly_linked")
    moved = SolverConfig(**{**vars(linked), field: value})
    assert goal_free_config(linked) != goal_free_config(moved)
    base = dict(finance={"a": 1}, commercial=None, dispatch="d0", packs={})
    assert (
        assumptions_digest(solver=linked, **base)[0]
        != assumptions_digest(solver=moved, **base)[0]
    )


def test_the_clustered_default_leaves_old_identities_unchanged():
    from services.reliability_goal import goal_free_config
    from services.solver_service import SolverConfig

    d = goal_free_config(SolverConfig())
    assert not {"lf_time_base", "lf_linkage", "lf_day_selection"} & set(d)
    # Linkage and day selection are inert while the time base is clustered.
    assert (
        goal_free_config(SolverConfig(lf_linkage=False, lf_day_selection="peak_load"))
        == d
    )


def test_network_input_fingerprint_moves_with_the_time_base(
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
    seen = {before}
    for cfg in (
        dict(lf_time_base="monthly_linked"),
        dict(lf_time_base="monthly_linked", lf_linkage=False),
        dict(lf_time_base="monthly_linked", lf_day_selection="peak_load"),
    ):
        ctx.solver_state["solver_config"] = SolverConfig(**cfg)
        fp = (
            _network_input_fingerprint(ctx),
            _network_input_fingerprint(ctx, exact=True),
        )
        assert fp[0] not in {s[0] for s in seen} and fp[1] not in {s[1] for s in seen}
        seen.add(fp)
    ctx.solver_state["solver_config"] = SolverConfig(
        lf_linkage=False
    )  # inert under clustered
    assert (
        _network_input_fingerprint(ctx),
        _network_input_fingerprint(ctx, exact=True),
    ) == before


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

    on = linked_days_line(SolverConfig(lf_time_base="monthly_linked"))
    off = linked_days_line(
        SolverConfig(
            lf_time_base="monthly_linked",
            lf_linkage=False,
            lf_day_selection="peak_load",
        )
    )
    assert (
        "twelve linked representative days" in on
        and "medoid" in on
        and "chained day to day" in on
    )
    assert "peak-load" in off and "linkage off" in off
