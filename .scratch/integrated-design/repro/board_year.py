# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Issue 37, step 2: the microgrid with 4 diesels and two hospital feeders, hour by hour through whole years, so that no
# battery is filled at the start of a week. A diesel that has to start can fail to; it is then repaired. No load flow.
import sys, os, warnings, logging; warnings.filterwarnings('ignore'); logging.disable(50); sys.path.insert(0, os.path.dirname(__file__))
import numpy as np, dataclasses, time, board_section as s
H, P, E, ec, ed, load, sun, wind = s.H, s.P, s.E, s.ec, s.ed, s.load, s.vre['solar'], s.vre['wind']
WEEKS = 8760 / 168
class Site:
    """``p``: chance that a start fails. ``hold``: the battery serves only when the diesels do not reach."""
    def __init__(self, draws, p, battery, seed, diesels=4, q=None, every=False):
        self.every = every
        self.r = np.random.default_rng(seed); self.p, self.n = p, draws; q = s.q if q is None else q
        self.mu = 1 / s.r; self.lam = self.mu * q / (1 - q)
        self.up = self.r.random((draws, diesels)) >= q; self.run = np.zeros((draws, diesels), bool)
        self.cap = P if battery else 0.0; self.e = E if battery else 0.0; self.soc = np.full(draws, self.e); self.starts = 0; self.h = self.r.integers(0, H, draws)
    def step(self, here=None, solar=True, breeze=True, battery=True, fuel=None):
        """One hour; ``here``: the diesels that are connected. Returns whether each draw is short."""
        h = self.h; n = self.n; ok = self.up if here is None else self.up & here
        if fuel is not None: ok = ok & ~fuel[:, None]
        need = load[h] - (sun[h] if solar else 0) - (wind[h] if breeze else 0)
        want = np.ceil(np.maximum(need, 0) / 3.0 - 1e-9).astype(int)
        # Running ones first, then the others in a fixed order; each start may fail, and the next one is tried at once.
        run = self.run & ok; have = np.zeros(n, int); now = np.zeros_like(run)
        for k in range(run.shape[1]):
            take = run[:, k] & (have < want); now[:, k] = take; have += take
        for k in range(run.shape[1]):
            t = ok[:, k] & ~run[:, k] & (have < want); self.starts += t.sum()
            bad = t & (self.r.random(n) < self.p); self.up[:, k] &= ~bad; good = t & ~bad; now[:, k] |= good; have += good
        self.run = now; left = need - 3.0 * have
        cap = self.cap if battery else 0.0
        give = np.minimum.reduce([np.maximum(left, 0), np.full(n, cap), self.soc * ed]) if cap else 0.0
        if self.every: left = np.where(left > 0, left, need - 3.0 * ok.sum(1))
        if cap: self.soc = np.where(left > 0, self.soc - give / ed, np.minimum(self.e, self.soc + np.minimum(-np.minimum(left, 0), cap) * ec))
        x = self.r.random(self.up.shape); self.up = np.where(self.up, x >= self.lam, x < self.mu); self.h = (h + 1) % H
        return left - give > 1e-6
def whole_year(p, battery, draws=6000, seed=1, weeks=52, **kw):
    z = Site(draws, p, battery, seed, **kw)
    for _ in range(336): z.step()
    z.starts = 0; short = np.zeros(draws)
    for _ in range(weeks * H): short += z.step()
    return short * WEEKS / weeks, z.starts / draws / 4 * WEEKS / weeks
def event(p, battery, mean_h, draws=150_000, seed=2, lost=None, sits='wind', fuel=False, **kw):
    """Mean short hours of one event after two weeks of normal running, their mean length, and the faults with a short hour."""
    z = Site(draws, p, battery, seed, **kw)
    for _ in range(336): z.step()
    dur = z.r.geometric(1 / mean_h, draws); short = np.zeros(draws)
    if lost: here = np.array([k % 2 == (0 if lost == 'wind' else 1) for k in range(4)]); arg = dict(here=here, solar=lost != 'solar', breeze=lost != 'wind', battery=battery and sits != lost)
    for k in range(dur.max()):
        on = dur > k
        x = z.step(**arg) if lost else z.step(fuel=on)
        short += x & on
    return short.mean(), 1.96 * short.std() / draws**.5, dur.mean(), (short > 0).mean()
PER = {890: .103, 650: .139}
def case(p, battery, sits, t0):
    y, st = whole_year(p, battery, 16_000); a = 1.96 * y.std() / y.size**.5; f = event(p, battery, 24.0, fuel=True); base = y.mean() + a + .05 * (f[0] + f[1]); sh = {}
    for lost in ('solar', 'wind'):
        z = event(p, battery, 87.0, lost=lost, sits=sits); sh[lost] = (z[0] + z[1]) / z[2], z[3]
    n = {'wind': 6, 'solar': 6}
    two = {k: base + .306 + 4 * c + sum((n[x] * c + .1) * sh[x][0] for x in sh) for k, c in PER.items()}
    one = {k: base + .606 + 4 * c + 11 * c * 1 for k, c in PER.items()}
    whole = {k: base + .606 + .1 + 14 * c for k, c in PER.items()}
    return f'start fails {p:.2%}, battery with {sits if battery else "none"}: other outages {y.mean():.3f} +- {a:.3f} ({st:.0f} starts a diesel a year), fuel store {.05 * f[0]:.3f}, together at the upper end {base:.2f} | share short after losing solar {sh["solar"][0]:.3f}, wind {sh["wind"][0]:.3f} | two sections, two feeds: {two[890]:.2f} at 890, {two[650]:.2f} at 650 | one board: {whole[890]:.2f}, {whole[650]:.2f}  [{time.time() - t0:.0f} s]'
if __name__ == '__main__':
    t = time.time()
    if sys.argv[1] == 'engine':
        from services.adequacy.link_supply import assemble_fleet, fleet_side, loop_scope
        from services.adequacy import mc; from services.solver_service import SolverConfig
        m = s.T.BUILDERS['eh_microgrid'](); m.remove('StorageUnit', 'bess_new'); m.remove('Generator', 'diesel_new'); g = m.generators.loc['diesel_1']
        m.add('Generator', 'diesel_4', **{c: g[c] for c in ('bus', 'carrier', 'marginal_cost', 'efficiency', 'outage_rate_value', 'mttr_hours', 'p_nom')})
        sc = loop_scope(m); inp = assemble_fleet(m, sc, side=fleet_side(m, sc), cfg=SolverConfig())
        def tiled(w):
            ch = {f.name: np.tile(v, w) for f in dataclasses.fields(inp) if isinstance(v := getattr(inp, f.name), np.ndarray) and v.shape == (H,)}
            ch['weights'] = np.full(H * w, float(np.sum(inp.weights)) / (H * w)); ch['periods'] = ((inp.periods[0][0], 0, H * w),); return dataclasses.replace(inp, **ch)
        for w, d in ((1, 1_000_000), (52, 20_000)):
            a = np.concatenate([mc.simulate(tiled(w), draws=d // 10, seed=50 + k)[0] for k in range(10)]); print(f'engine, {w} week(s) in a row: {a.mean():.3f} +- {1.96 * a.std() / a.size**.5:.3f} h/yr [{time.time() - t:.0f} s]', flush=True)
        for every in (True, False):
            y, _ = whole_year(0.0, True, 16_000, every=every); print(f'mine, battery charged from {"every working diesel, as the engine" if every else "running diesels only"}: {y.mean():.3f} +- {1.96 * y.std() / y.size**.5:.3f}', flush=True)
    else: print(case(float(sys.argv[1]), True, sys.argv[2], t), flush=True)
