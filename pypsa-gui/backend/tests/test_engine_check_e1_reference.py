# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Engine check E1 (2026-12-22): the solve against figures worked out without the engine.

Two shipped templates are rebuilt as a plain scipy LP (no PyPSA, no app code) from their typed inputs;
the small cases have a closed form or are enumerated. Findings:
`.scratch/engine-check-2026-12-22/e1-expansion.md`.
"""
from __future__ import annotations

import itertools
import json
import pathlib
import queue
import sys
import threading

import numpy as np
import pandas as pd
import pypsa
import pytest
import scipy.sparse as sp
from scipy.optimize import linprog

BACKEND = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "project_templates"))
import eh_templates as T  # noqa: E402

from services.cost_totals import horizon_system_cost  # noqa: E402
from services.solver_service import SolverConfig, run_simulation  # noqa: E402

pytestmark = pytest.mark.live_solve


def crf(r, life):
    return r / (1 - (1 + r) ** -life)


def solve(n, **settings):
    cfg = SolverConfig(**settings)
    status = run_simulation(cfg, n, threading.RLock(), threading.Event(), queue.SimpleQueue())
    assert status == ("ok", "optimal")
    return cfg


def total_lp(n):
    return n.objective + (getattr(n, "_objective_constant", 0.0) or 0.0)


class PlainLP:
    """min c·x, rows added as (columns, coefficients) pairs per hour."""

    def __init__(self):
        self.c, self.lb, self.ub, self.n = [], [], [], 0
        self.rows = {"eq": [[], [], [], []], "le": [[], [], [], []]}   # row, column, value, right side

    def var(self, k, lb=0.0, ub=np.inf, c=0.0):
        i = np.arange(self.n, self.n + k)
        self.n += k
        for store, v in ((self.lb, lb), (self.ub, ub), (self.c, c)):
            store.extend(np.broadcast_to(np.asarray(v, float), k))
        return i

    def add(self, kind, terms, rhs):
        r, col, val, b = self.rows[kind]
        k = len(rhs)
        rows = np.arange(len(b), len(b) + k)
        for i, v in terms:
            r.extend(rows)
            col.extend(np.broadcast_to(i, k))
            val.extend(np.broadcast_to(np.asarray(v, float), k))
        b.extend(rhs)

    def solve(self):
        def matrix(kind):
            r, col, val, b = self.rows[kind]
            return sp.csr_matrix((val, (r, col)), shape=(len(b), self.n)), b
        a_eq, b_eq = matrix("eq")
        a_ub, b_ub = matrix("le")
        res = linprog(self.c, A_ub=a_ub, b_ub=b_ub, A_eq=a_eq, b_eq=b_eq,
                      bounds=np.c_[self.lb, self.ub], method="highs")
        assert res.success, res.message
        return res


def rebuild(n, cfg):
    """The template's plan as a plain LP: size once, run every hour of every period."""
    hours = len(n.snapshots)
    all_h = np.arange(hours)
    multi = isinstance(n.snapshots, pd.MultiIndex)
    period = np.asarray(n.snapshots.get_level_values(0)) if multi else np.zeros(hours, int)
    periods = sorted(set(period))
    weight = n.snapshot_weightings.objective.to_numpy(float)
    # present value (from the first period) x years; the templates have no inflation
    value = {p: (n.investment_period_weightings.years[p] * (1 + cfg["discount_rate"]) ** -(p - periods[0])
                 if multi else 1.0) for p in periods}
    w = weight * np.array([value[p] for p in period])
    lp, size, flows = PlainLP(), {}, {b: [] for b in n.buses.index}

    def series(comp, name, attr):
        frame = getattr(n, comp + "_t")[attr]
        return (frame[name].to_numpy(float) if name in frame
                else np.full(hours, float(getattr(n, comp).at[name, attr])))

    def alive(row):
        return ((period >= row.build_year) & (period < row.build_year + row.lifetime)) if multi else all_h >= 0

    def capacity(name, row, nom):
        on = alive(row)
        if not row[nom + "_extendable"]:
            return lp.var(1, row[nom], row[nom])[0], on
        yearly = (row.overnight_cost * crf(row.discount_rate, row.lifetime)
                  if np.isfinite(row.overnight_cost) else row.capital_cost) + row.fom_cost
        cost = yearly * sum(value[p] for p in periods if on[period == p].any())
        size[name] = lp.var(1, row[nom + "_min"], row[nom + "_max"], cost)[0]
        return size[name], on

    def output(cap, on, share, cost=0.0):
        x = lp.var(hours, 0.0, np.where(on, np.inf, 0.0), cost)
        lp.add("le", [(x, 1.0), (cap, -share)], np.zeros(hours))
        return x

    def store(content, on, keep, terms):
        for p in periods:                                   # each period ends where it started
            t = all_h[(period == p) & on]
            if len(t):
                before = np.r_[t[-1], t[:-1]]
                lp.add("eq", [(content[t], 1.0), (content[before], -keep)]
                       + [(x[t], v) for x, v in terms], np.zeros(len(t)))

    for name, row in n.generators.iterrows():
        cap, on = capacity(name, row, "p_nom")
        x = output(cap, on, series("generators", name, "p_max_pu"),
                   series("generators", name, "marginal_cost") * w)
        flows[row.bus].append((x, 1.0))
    tariff = cfg["commercial"]["import_tariff"]["items"]
    clock = pd.DatetimeIndex(n.snapshots.get_level_values(1) if multi else n.snapshots)   # UTC
    for name, row in n.links.iterrows():
        price = np.zeros(hours)
        if name == cfg["commercial"]["poc_link"]:
            for item in tariff:
                day = next(q for q in item["periods"] if q.get("start_hour") is not None)
                night = next(q for q in item["periods"] if q.get("start_hour") is None)
                inside = (clock.hour >= day["start_hour"]) & (clock.hour < day["end_hour"])
                price += np.where(inside, day["rate"], night["rate"]) * 1000.0
        cap, on = capacity(name, row, "p_nom")
        x = output(cap, on, series("links", name, "p_max_pu"), price * w)
        flows[row.bus0].append((x, -1.0))
        flows[row.bus1].append((x, row.efficiency))
    for name, row in n.storage_units.iterrows():
        assert row.cyclic_state_of_charge
        cap, on = capacity(name, row, "p_nom")
        out, into = output(cap, on, 1.0, row.marginal_cost * w), output(cap, on, 1.0)
        content = output(cap, on, row.max_hours)
        store(content, on, 1.0 - row.standing_loss,
              [(into, -row.efficiency_store), (out, 1.0 / row.efficiency_dispatch)])
        if row.get("eh_bess_role") == "load_side":          # held for the load, never traded
            lp.add("le", [(out, 1.0), (into, 1.0)], np.zeros(hours))
        flows[row.bus] += [(out, 1.0), (into, -1.0)]
    for name, row in n.stores.iterrows():
        assert row.e_cyclic
        cap, on = capacity(name, row, "e_nom")
        x = lp.var(hours, np.where(on, -np.inf, 0.0), np.where(on, np.inf, 0.0), row.marginal_cost * w)
        store(output(cap, on, 1.0), on, 1.0 - row.standing_loss, [(x, 1.0)])
        flows[row.bus].append((x, 1.0))
    for bus, terms in flows.items():
        demand = np.zeros(hours)
        for load in n.loads.index[n.loads.bus == bus]:
            demand += series("loads", load, "p_set")
        short = lp.var(hours, 0.0, demand, cfg["voll"] * w)
        lp.add("eq", terms + [(short, 1.0)], demand)
    res = lp.solve()
    return res.fun, {k: res.x[i] for k, i in size.items()}


@pytest.mark.parametrize("template", ["eh_h2_hub", "eh_h2_hub_staged"])
def test_a_shipped_template_equals_its_plain_rebuild(reset_backend, template):
    n = T.BUILDERS[template]()
    cfg = json.loads((BACKEND / "project_templates" / template / "solver_config.json").read_text())
    known = {k: v for k, v in cfg.items() if k in SolverConfig.__dataclass_fields__}
    cost, sizes = rebuild(n, {"voll": 0.0, **known})
    solve(n, **known)
    assert total_lp(n) == pytest.approx(cost, rel=1e-7)
    built = {**n.generators.p_nom_opt, **n.links.p_nom_opt, **n.storage_units.p_nom_opt, **n.stores.e_nom_opt}
    assert len(sizes) >= 3
    for name, mw in sizes.items():
        assert built[name] == pytest.approx(mw, abs=1e-3), name


def day(weight=365.0, hours=24, periods=None, years=None):
    n = pypsa.Network()
    axis = pd.date_range("2030-01-01", periods=hours, freq="h")
    if periods:
        n.set_snapshots(pd.MultiIndex.from_product([periods, axis], names=["period", "timestep"]))
        n.investment_periods = list(periods)
        n.investment_period_weightings["years"] = [float(y) for y in years]
        n.investment_period_weightings["objective"] = [float(y) for y in years]
    else:
        n.set_snapshots(axis)
    n.snapshot_weightings.loc[:, ["objective", "generators"]] = weight
    n.add("Bus", "b", carrier="AC")
    return n


def test_a_unit_that_retires_is_paid_for_its_own_years_only(reset_backend):
    """Hand: 10 MW for 5 years on a 5-year annuity, then 10 MW for 10 years on a 20-year one."""
    n = day(periods=(2030, 2035), years=(5, 10))
    n.add("Load", "l", bus="b", p_set=10.0)
    for year, life in ((2030, 5), (2035, 20)):
        n.add("Generator", f"g{year}", bus="b", p_nom_extendable=True, p_nom_max=100.0, overnight_cost=1e6,
              fom_cost=1e4, lifetime=life, build_year=year, marginal_cost=30.0)
    cfg = solve(n, multi_investment_periods=True, auto_discount_periods=True, discount_rate=0.07)
    first, later = (10 * (crf(0.07, life) * 1e6 + 1e4 + 30 * 8760) for life in (5, 20))
    assert n.objective == pytest.approx(5 * first + 10 * 1.07 ** -5 * later, rel=1e-9)
    assert horizon_system_cost(n, cfg) == pytest.approx(5 * first + 10 * later, rel=1e-6)


def test_the_co2_price_and_limit(reset_backend):
    """Hand: 0.2 t/MWh fuel at 50 % efficiency = 0.4 t/MWh. Half the CO2 allowed halves the gas output,
    and the last tonne saved costs (150 - 50) / 0.4 = 250 EUR."""
    def plant():
        n = day()
        n.add("Carrier", "gas", co2_emissions=0.2)
        n.add("Load", "l", bus="b", p_set=10.0)
        n.add("Generator", "gas", bus="b", carrier="gas", p_nom=20.0, marginal_cost=50.0, efficiency=0.5)
        n.add("Generator", "clean", bus="b", p_nom=20.0, marginal_cost=150.0)
        return n
    n = plant()
    solve(n, co2_price=100.0)
    assert n.objective == pytest.approx(87600 * (50 + 0.4 * 100))
    n, state = plant(), {}
    cfg = SolverConfig(co2_limit_t_per_yr=87600 * 0.4 / 2)
    run_simulation(cfg, n, threading.RLock(), threading.Event(), queue.SimpleQueue(),
                   lambda **kw: state.update(kw))
    assert n.objective == pytest.approx(87600 * 100)
    assert state["last_co2_cap"]["rows"][0]["shadow_price_eur_per_t"] == pytest.approx(250.0)


@pytest.mark.parametrize("weight", [1.0, 365.0])
def test_unit_commitment_equals_enumeration(reset_backend, weight):
    """All 256 on/off patterns of one unit: start, stop, running-hour and energy cost, two hours minimum."""
    demand = [3, 9, 3, 3, 9, 9, 3, 3]

    def cost(on):
        runs = [(v, len(list(g))) for v, g in itertools.groupby(on)]
        if any(length < 2 and i < len(runs) - 1 and (v or i) for i, (v, length) in enumerate(runs)):
            return np.inf
        starts = sum(b and not a for a, b in zip((0, *on), on))
        stops = sum(a and not b for a, b in zip((0, *on), on))
        total = 100 * starts + 30 * stops
        for v, load in zip(on, demand):
            unit = max(3, min(10, load - 5)) if v else 0
            base = min(5, load - unit)
            total += 10 * v + 50 * unit + 20 * base + 400 * (load - unit - base)
        return total

    n = day(weight, 8)
    n.add("Load", "l", bus="b", p_set=pd.Series(demand, index=n.snapshots, dtype=float))
    n.add("Generator", "base", bus="b", p_nom=5.0, marginal_cost=20.0)
    n.add("Generator", "peak", bus="b", p_nom=20.0, marginal_cost=400.0)
    n.add("Generator", "unit", bus="b", p_nom=10.0, p_min_pu=0.3, marginal_cost=50.0, committable=True,
          start_up_cost=100.0, shut_down_cost=30.0, stand_by_cost=10.0, min_up_time=2, min_down_time=2,
          up_time_before=0, down_time_before=5)
    solve(n, mip_gap=0.0)
    best = min(cost(on) for on in itertools.product((0, 1), repeat=8))
    assert n.objective == pytest.approx(weight * best)


def test_operating_reserve_and_reserve_margin_size_by_hand(reset_backend):
    def plant():
        n = day()
        n.add("Load", "l", bus="b", p_set=pd.Series([6.0] * 12 + [10.0] * 12, index=n.snapshots))
        n.add("Generator", "g", bus="b", carrier="gas", p_nom_extendable=True, p_nom_max=100.0,
              capital_cost=1e5, marginal_cost=30.0)
        n.generators["outage_rate_value"] = 0.1
        return n
    n = plant()
    n.add("Generator", "pv", bus="b", carrier="solar", p_nom=10.0,
          p_max_pu=pd.Series([0.0] * 12 + [0.5] * 12, index=n.snapshots))
    solve(n, reserve_share_load=0.1, reserve_share_pv=0.25)
    # day: 10 - 5 MW solar + reserve 0.1 x 10 + 0.25 x 5 = 7.25 MW; night 6 + 0.6 MW is less
    assert n.generators.p_nom_opt["g"] == pytest.approx(7.25)
    n = plant()
    solve(n, reserve_margin=0.15)
    assert n.generators.p_nom_opt["g"] == pytest.approx(10 * 1.15 / 0.9)
