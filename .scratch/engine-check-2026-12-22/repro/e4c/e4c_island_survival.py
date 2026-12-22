# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Island survival against a hand figure and a step-by-step outage simulation.

Hand case: 10 MW critical, two 6 MW gensets with one out (N+1), 24 h: the battery gives
4 MW for 24 h = 96 MWh, at 95 % discharge efficiency 101.05 MWh stored in every hour.
Templates: every start hour of the solved plan, largest genset out, 24 h alone, the
battery from its own level before the hour, no grid, no sun.
"""

import logging

logging.disable(logging.CRITICAL)
import pandas as pd
import eh_templates as T
from e4c_fuel_autonomy import island, net
from services.adequacy import island_config as IC, island_survival as S
from services.solver import island as I


def capture():
    box = {}

    def solve(c, extra, **kw):
        box["n"] = c
        return S._solve(c, extra, log_to_console=False, **kw)

    return box, solve


def simulate(n, isl, hours=24):
    """MWh short of the critical load, worst start, over every start of every period."""
    u, req = isl["units"], isl["requirements"]
    crit = [
        x
        for x, d in u.items()
        if d["kind"] == "load" and d.get("critical") and x in n.loads.index
    ]
    load = n.get_switchable_as_dense("Load", "p_set")[crit].sum(axis=1)
    worst, at = 0.0, None
    multi = isinstance(n.snapshots, pd.MultiIndex)
    for p in n.snapshots.unique(0) if multi else [None]:
        idx = (
            n.snapshots[n.snapshots.get_level_values(0) == p] if multi else n.snapshots
        )
        on = lambda df, x: (
            p is None
            or df.at[x, "build_year"]
            <= p
            < df.at[x, "build_year"] + df.at[x, "lifetime"]
        )
        gen = [
            (
                n.generators.at[g, "p_nom"],
                u[g]["values"].get("unit_mw") or n.generators.at[g, "p_nom"],
            )
            for g, d in u.items()
            if d["kind"] == "genset" and g in n.generators.index and on(n.generators, g)
        ]
        gen += [
            (n.links.at[g, "p_nom"] * n.links.at[g, "efficiency"],) * 2
            for g, d in u.items()
            if d["kind"] == "genset" and g in n.links.index
        ]
        firm = sum(a for a, _ in gen) - int(req["values"]["genset_redundancy_n"]) * max(
            (b for _, b in gen), default=0
        )
        rt = [
            s
            for s in req["ride_through_storage"]
            if s in n.storage_units.index and on(n.storage_units, s)
        ]
        soc, L, K = (
            n.storage_units_t.state_of_charge.loc[idx],
            load.loc[idx].to_numpy(),
            len(idx),
        )
        for t in range(K):
            e = {s: soc[s].iloc[t - 1] for s in rt}
            short = 0.0
            for j in range(hours):
                need = max(0.0, L[(t + j) % K] - firm)
                for s in rt:
                    eta = n.storage_units.at[s, "efficiency_dispatch"]
                    give = min(need, n.storage_units.at[s, "p_nom"], e[s] * eta)
                    e[s] -= give / eta
                    need -= give
                short += need
            if short > worst + 1e-6:
                worst, at = short, idx[t]
    return worst, at


if __name__ == "__main__":
    isl = island()
    for mwh in (103.0, 101.2, 100.9, 95.0):
        n = net(tank=600.0)
        n.links.loc[["g1", "g2"], "p_nom"] = 6.0 / 0.4
        n.storage_units.at["bess", "max_hours"] = mwh / 60.0
        n.optimize(solver_name="highs", log_to_console=False)
        box, solve = capture()
        out = S.survival(n, isl, solve=solve)
        print(
            f"> hand case, battery {mwh} MWh (need 101.05): {out['state']} | {out['reason']} | simulation short "
            f"{simulate(box['n'], isl) if out['state'] == 'survives' else '-'}",
            flush=True,
        )
    for tid in ("eh_microgrid", "eh_microgrid_staged"):
        isl = IC.validate(T.ISLAND_CONFIG[tid])
        n = T.BUILDERS[tid]()
        kw = (
            {"multi_investment_periods": True}
            if isinstance(n.snapshots, pd.MultiIndex)
            else {}
        )
        rows = (
            I.island_extra_functionality(isl)
            if T.solver_config(tid).get("island_constraints")
            else None
        )
        n.optimize(
            solver_name="highs", extra_functionality=rows, log_to_console=False, **kw
        )
        n.model.solver_model = None
        print(
            "> ",
            tid,
            "gensets",
            {
                g: round(float(n.generators.p_nom_opt.get(g, float("nan"))), 3)
                for g, d in isl["units"].items()
                if d["kind"] == "genset"
            },
            "batteries",
            (n.storage_units.p_nom_opt * n.storage_units.max_hours).round(2).to_dict(),
            "hours",
            n.storage_units.max_hours.to_dict(),
        )
        gs = [
            g
            for g, d in isl["units"].items()
            if d["kind"] == "genset" and g in n.generators.index
        ]
        for f, h in ((1.0, 1.0), (1.0, 0.25), (0.5, 1.0), (0.5, 0.25)):
            m = n.copy()
            m.generators.loc[gs, ["p_nom", "p_nom_opt"]] *= f
            m.storage_units["max_hours"] *= h
            box, solve = capture()
            out = S.survival(m, isl, solve=solve)
            try:
                sim = simulate(box["n"], isl) if out["state"] == "survives" else "-"
            except Exception as exc:
                sim = repr(exc)
            print(
                f"> {tid} gensets x{f}, battery energy x{h}: {out['state']} | {str(out['reason'])[:150]} | simulation short {sim}",
                flush=True,
            )
