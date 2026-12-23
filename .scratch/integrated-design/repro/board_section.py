# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Issue 37, step 2. The microgrid's island board in two sections: 2 diesels each, solar on one, wind on the other.
# Share of the time of a section fault in which what is left cannot carry the whole load.
import sys, warnings, logging; warnings.filterwarnings('ignore'); logging.disable(50)
import numpy as np, dataclasses, project_templates.eh_templates as T
from services.adequacy import mc
from services.solver_service import SolverConfig
n = T.BUILDERS['eh_microgrid']()
g, H = n.generators, 168
load = (n.loads_t.p_set['residential'] + n.loads_t.p_set['hospital_load'] / n.links.efficiency['hospital_feeder']).to_numpy(float)
vre = {'solar': n.generators_t.p_max_pu['pv_plant'].to_numpy(float) * 12, 'wind': n.generators_t.p_max_pu['wind_turbines'].to_numpy(float) * 6}
b = n.storage_units.loc['island_battery']; P, E = b.p_nom, b.p_nom * b.max_hours; ec, ed = b.efficiency_store, b.efficiency_dispatch
q, r = float(g.outage_rate_value['diesel_1']), float(g.mttr_hours['diesel_1'])
def share(left, diesels, battery, fails, mean_h, draws, seed=0, start=1.0, fixed=False):
    """(share of fault hours short, 95 % half width, share of faults with a short hour)"""
    rng = np.random.default_rng(seed); at = rng.integers(0, H, draws)
    # Discrete hours: geometric repair with the same mean, as the engine's chains.
    dur = np.full(draws, int(mean_h)) if fixed else rng.geometric(1 / mean_h, draws)
    up = rng.random((draws, diesels)) >= (q if fails else 0); mu = 1 / r; lam = mu * q / (1 - q) if fails else 0
    soc = np.full(draws, E * start if battery else 0.0); short = np.zeros(draws)
    for k in range(dur.max()):
        live = dur > k; h = (at + k) % H
        need = load[h] - vre[left][h] - 3.0 * up.sum(1)
        give = np.minimum.reduce([np.maximum(need, 0), np.full(draws, P if battery else 0.0), soc * ed])
        soc = np.where(need > 0, soc - give / ed, np.minimum(E if battery else 0, soc + np.minimum(-np.minimum(need, 0), P) * ec))
        short += live & (need - give > 1e-6)
        x = rng.random(up.shape); up = np.where(up, x >= lam, x < mu)
    f = short.sum() / dur.sum(); res = short - f * dur
    return f, 1.96 * res.std() / draws**.5 / dur.mean(), (short > 0).mean()
if __name__ == '__main__':
    print('load', load.min().round(2), load.mean().round(2), load.max().round(2), 'battery', P, E, ec, ed, 'diesel q', q, r)
    for left in vre:
        print('left:', left, 'by hand, share of the week', (load > 6 + vre[left] + 1e-9).mean().round(4), 'energy short MWh/week', np.maximum(load - 6 - vre[left], 0).sum().round(1), 'surplus', np.maximum(6 + vre[left] - load, 0).sum().round(1))
        for battery in (False, True):
            for fails in (False, True):
                a = share(left, 2, battery, fails, 87.0, 200_000)
                z = share(left, 2, battery, fails, 87.0, 200_000, start=0.0) if battery else None
                print(f'  battery {battery!s:5} diesels fail {fails!s:5}: {a[0]:.4f} +- {a[1]:.4f}, faults with a short hour {a[2]:.3f}' + (f' | battery empty at the start {z[0]:.4f}' if z else ''))
        # Check against the engine: the same rest of the site for good, its own year.
        m = T.BUILDERS['eh_microgrid'](); m.remove('Generator', 'diesel_3'); m.remove('Generator', 'diesel_new'); m.remove('StorageUnit', 'bess_new'); m.remove('Generator', 'wind_turbines' if left == 'solar' else 'pv_plant')
        for off in (False, True):
            from services.adequacy.link_supply import assemble_fleet, fleet_side, loop_scope
            s = loop_scope(m); inp = assemble_fleet(m, s, side=fleet_side(m, s), cfg=SolverConfig())
            w = float(np.sum(inp.weights)); l, _ = mc.simulate(inp, draws=100_000, seed=1, storage_enabled=not off)
            mine = share(left, 2, not off, True, 168.0, 100_000, fixed=True)
            print(f'  engine, one week without a section, battery {not off!s:5}: {l.mean() / w:.4f} | mine, faults of 168 h from any hour: {mine[0]:.4f}   units {[u.name for u in inp.units]}, stores {[x.name for x in inp.storage]}')
