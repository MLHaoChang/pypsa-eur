# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway: can one dispatch under drawn outages serve every site type, electricity and product alike? No template name inside.
# One LP per draw: fixed sizes, unit outages on the hourly limits, least unserved energy per load bus. foresight=full sees the whole
# year; foresight=now re-plans at every outage change and every STEP hours, and takes the present state as lasting.
# Run from pypsa-gui/backend: PYTHONPATH=.:../.. python <this> eh_h2_hub 20 [solve]     (solve: sizes from the least-cost plan, else as shipped)
# Left out: minimum load and start-up of process units, buy-in and shortfall generators are off, one investment period only (the last).
import sys, time, warnings, logging
warnings.filterwarnings("ignore"); logging.disable(50)
import numpy as np, pandas as pd, highspy, scipy.sparse as sp
import project_templates.eh_templates as T
from services.adequacy.occurrence import resolve_outage_params

def network(tid, solve):
    import os, pathlib, pypsa, tests._year_base as Y
    kept = pathlib.Path(os.environ.get("KEEP", "/tmp")) / f"solved_{tid}.nc"          # a solved plan is kept, so a second run skips the solve
    if solve and kept.exists(): return pypsa.Network(str(kept))
    n = Y.build_for_solve(T, tid)
    if solve:
        n.optimize(solver_name="highs", multi_investment_periods=isinstance(n.snapshots, pd.MultiIndex), solver_options={"output_flag": False, "mip_rel_gap": 0.01}); n.export_to_netcdf(str(kept))
    return n

class Dispatch:
    """Columns per step: generators, links, storage charge/discharge/level, store level, spill; unserved per load bus."""
    def __init__(s, n, solve, H=8760):
        multi = isinstance(n.snapshots, pd.MultiIndex); per = n.snapshots.get_level_values(0)[-1] if multi else None
        sns = n.snapshots[n.snapshots.get_level_values(0) == per] if multi else n.snapshots
        act = lambda df: df if not multi else df[(df.build_year <= per) & (per < df.build_year + df.lifetime)]
        size = lambda df, k: np.where(df[k + "_extendable"].astype(bool), df[k + "_opt"] if solve else 0.0, df[k])
        tile = lambda a: np.resize(a, H)
        dense = lambda c, a, i: tile(n.get_switchable_as_dense(c, a).loc[sns, i].to_numpy(float))
        G = act(n.generators); G = G[~G.index.str.startswith("__")]; L, S, E = act(n.links), act(n.storage_units), act(n.stores)
        s.H, s.buses = H, list(n.buses.index); b = {x: i for i, x in enumerate(s.buses)}
        s.names, s.ub, s.lb, coef, s.rate = [], [], [], [], {}
        def col(name, ub, ports, lb=0.0): s.names.append(name); s.ub.append(np.broadcast_to(ub, H).astype(float)); s.lb.append(np.broadcast_to(lb, H).astype(float)); coef.append(ports)
        occ = {c: resolve_outage_params(n, c) for c in ("generators", "links")}
        def reg(c, i):
            r = occ[c].loc[i] if i in occ[c].index else None
            if r is not None and r["source"] != "missing" and 0 < float(r["rate"]) < 1 and float(r["mttr_hours"]) > 0: s.rate[i] = (float(r["rate"]), float(r["mttr_hours"]))
        for i, z in zip(G.index, size(G, "p_nom")): col(i, z * dense("Generator", "p_max_pu", i), [(b[G.bus[i]], 1.0)], 0.0); reg("generators", i)
        for i, z in zip(L.index, size(L, "p_nom")):
            ports = [(b[L.bus0[i]], -1.0), (b[L.bus1[i]], float(L.efficiency[i]))]
            if "bus2" in L and str(L.bus2[i]) in b: ports.append((b[L.bus2[i]], float(L.efficiency2[i])))
            col(i, z * dense("Link", "p_max_pu", i), ports); reg("links", i)
        s.soc = []                                               # (level column, [(flow column, factor)])
        for i, z in zip(S.index, size(S, "p_nom")):
            k = len(s.names); col(i + ":ch", z, [(b[S.bus[i]], -1.0)]); col(i + ":dis", z, [(b[S.bus[i]], 1.0)]); col(i + ":e", z * S.max_hours[i], [])
            s.soc.append((k + 2, [(k, float(S.efficiency_store[i])), (k + 1, -1 / float(S.efficiency_dispatch[i]))], None))
        for i, z in zip(E.index, size(E, "e_nom")):
            k = len(s.names); col(i + ":e", z, []); s.soc.append((k, [], b[E.bus[i]]))
        demand = np.zeros((len(s.buses), H))
        for l in n.loads.index: demand[b[n.loads.bus[l]]] += dense("Load", "p_set", l)
        s.demand = demand; s.shed = {}
        for i, x in enumerate(s.buses):
            if demand[i].any(): s.shed[x] = len(s.names); col("shed:" + x, demand[i], [(i, 1.0)])
        for i, x in enumerate(s.buses): col("spill:" + x, np.inf, [(i, -1.0)])
        s.coef = coef; s.nc = len(s.names); s.nb = len(s.buses); s.UB = np.array(s.ub); s.LB = np.array(s.lb)
        elec = set(n.buses.index[n.buses.carrier.isin(["AC", "DC", ""])])
        s.cost = np.zeros(s.nc)
        for x, c in s.shed.items(): s.cost[c] = 10.0 if x in elec else 1.0 / max(1e-9, demand[b[x]].max()) * 10
        s.models = {}
    def model(s, W):
        if W in s.models: return s.models[W]
        R, C, V = [], [], []
        def put(r, c, v): R.append(r); C.append(c); V.append(v)
        for t in range(W):
            for c, ports in enumerate(s.coef):
                for bus, f in ports: put(t * s.nb + bus, t * s.nc + c, f)
            for k, (lev, flows, bus) in enumerate(s.soc):
                if bus is not None:                              # a store: level change is a flow on its bus
                    put(t * s.nb + bus, t * s.nc + lev, -1.0)
                    if t: put(t * s.nb + bus, (t - 1) * s.nc + lev, 1.0)
                else:
                    r = W * s.nb + k * W + t; put(r, t * s.nc + lev, 1.0)
                    if t: put(r, (t - 1) * s.nc + lev, -1.0)
                    for c, f in flows: put(r, t * s.nc + c, -f)
        nr = W * s.nb + len(s.soc) * W; A = sp.csc_matrix((V, (R, C)), shape=(nr, W * s.nc))
        h = highspy.Highs(); h.setOptionValue("output_flag", False); h.setOptionValue("threads", 1)
        lp = highspy.HighsLp(); lp.num_col_, lp.num_row_ = W * s.nc, nr
        cost = np.tile(s.cost, W)
        for lev, _, _ in s.soc: cost[np.arange(W) * s.nc + lev] = -1e-5 / W       # keep stores full when nothing else decides
        lp.col_cost_ = cost; lp.col_lower_ = np.zeros(W * s.nc); lp.col_upper_ = np.zeros(W * s.nc); lp.row_lower_ = np.zeros(nr); lp.row_upper_ = np.zeros(nr)
        lp.a_matrix_.format_ = highspy.MatrixFormat.kColwise; lp.a_matrix_.start_, lp.a_matrix_.index_, lp.a_matrix_.value_ = A.indptr, A.indices, A.data
        h.passModel(lp); s.models[W] = h; return h
    def window(s, t0, W, up, level):
        h = s.model(W); idx = np.arange(t0, t0 + W) % s.H; ub = (s.UB[:, idx] * up).T.ravel()
        h.changeColsBounds(W * s.nc, np.arange(W * s.nc, dtype=np.int32), s.LB[:, idx].T.ravel(), ub)
        rhs = np.zeros(W * s.nb + len(s.soc) * W); rhs[:W * s.nb] = s.demand[:, idx].T.ravel()
        for k, (lev, _, bus) in enumerate(s.soc): rhs[bus if bus is not None else W * s.nb + k * W] += -level[k] if bus is not None else level[k]
        for r, v in enumerate(rhs): h.changeRowBounds(r, v, v)
        h.run(); assert h.getModelStatus() == highspy.HighsModelStatus.kOptimal, h.getModelStatus()
        return np.array(h.getSolution().col_value).reshape(W, s.nc)
    def draw(s, rng):
        up = np.ones((s.nc, s.H)); first = {}
        for i, (q, r) in s.rate.items():
            c = s.names.index(i); mttf = r * (1 - q) / q; t = 0.0; on = rng.random() >= q
            while t < s.H:
                d = rng.exponential(mttf if on else r)
                if not on: up[c, int(t):int(np.ceil(t + d))] = 0.0
                t += d; on = not on
        return up
    def run(s, up, foresight, W=48, STEP=24):
        level = [s.UB[lev, 0] for lev, _, _ in s.soc]; out = {x: np.zeros(s.H) for x in s.shed}
        if foresight == "full":
            x = s.window(0, s.H, up, level)
            return {b: x[:, c] for b, c in s.shed.items()}
        change = np.flatnonzero((np.diff(up, axis=1) != 0).any(0)) + 1; cuts = sorted({0, s.H, *range(0, s.H, STEP), *map(int, change)})
        for a, z in zip(cuts, cuts[1:]):
            x = s.window(a, W, up[:, [a]], level)
            for b, c in s.shed.items(): out[b][a:z] = x[:z - a, c]
            level = [min(s.UB[lev, 0], max(0.0, x[z - a - 1, lev])) for lev, _, _ in s.soc]
        return out

if __name__ == "__main__":
    tid, draws, solve = sys.argv[1], int(sys.argv[2]), len(sys.argv) > 3
    n = network(tid, solve); d = Dispatch(n, solve); print("##", tid, "sizes", "least cost" if solve else "as shipped", "| failing:", {k: v for k, v in d.rate.items()}, flush=True)
    base = d.run(np.ones((d.nc, d.H)), "now"); tot = {b: d.demand[d.buses.index(b)].sum() for b in d.shed}
    print("no failure: unserved share", {b: round(float(v.sum() / tot[b]), 5) for b, v in base.items()}, flush=True)
    for f, k in (("now", draws), ("full", min(draws, 5))):
        rng = np.random.default_rng(0); t = time.time(); r = {b: [] for b in d.shed}; hrs = {b: [] for b in d.shed}
        for _ in range(k):
            for b, v in d.run(d.draw(rng), f).items(): r[b].append(v.sum() / tot[b]); hrs[b].append((v > 1e-6).sum())
        dt = (time.time() - t) / k
        print(f"{f}: {k} draws, {dt:.2f} s per draw-year;", {b: f"served {100*(1-np.mean(r[b])):.3f} % (worst {100*(1-max(r[b])):.2f}), first {min(5,k)}: {100*(1-np.mean(r[b][:5])):.3f}, short {np.mean(hrs[b]):.1f} h/yr" for b in r}, flush=True)
