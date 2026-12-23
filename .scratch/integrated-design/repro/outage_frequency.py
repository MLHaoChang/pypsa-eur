# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway: how to count interruptions on a modelled week (issue 04). One unit of 12.5 MW, a load of 10 MW, a battery of B hours of the load.
# argv: failures a year, repair in h, battery in h, draws. Hazards and start as in mc._unit_chain; the past is drawn backwards from hour 0.
import sys, numpy as np
lam, mttr, B, D = float(sys.argv[1]), float(sys.argv[2]), float(sys.argv[3]), int(float(sys.argv[4]))
H = 168; pr = 1 / mttr; mttf = 8760 / lam; pf = 1 / mttf; q = mttr / (mttr + mttf); rng = np.random.default_rng(1)
def run(weeks):                                   # weeks of run-in before the counted one
    W = weeks * H; now = rng.random(D) >= q; start = now.copy(); past = np.empty((W, D), bool)
    for h in range(W - 1, -1, -1):                # a two-state chain read backwards has the same hazards
        u = rng.random(D); start = (start & (u >= pf)) | (~start & (u < pr)); past[h] = start
    soc = np.full(D, 10.0 * B); before = np.zeros(D, bool); ev = np.zeros(D); first = np.zeros(D); hrs = np.zeros(D); up = now
    for h in range(-W, H):
        if h < 0: up = past[h + W]
        elif h == 0: up = now
        else:
            u = rng.random(D); up = (up & (u >= pf)) | (~up & (u < pr))
        use = np.minimum(np.where(up, 0.0, 10.0), soc); short = ~up & (use < 10 - 1e-9)
        soc = np.minimum(soc - use + np.where(up, 2.5, 0.0), 10.0 * B)
        if h >= 0:
            new = short & ~before
            if h == 0 and W == 0: first += new    # without a run-in nothing says whether it was short before
            else: ev += new
            hrs += short
        before = short
    k = 8760 / H; f = lambda x: '%.4f ± %.4f' % (k * x.mean(), 1.96 * k * x.std() / D ** .5)
    return f(ev), f(ev + first), '%.2f' % (k * hrs.mean())
true = (1 - q) * lam * (1 - pr) ** B              # exact for a battery that is full when the outage starts
print(f'{lam:g}/yr, {mttr:g} h, battery {B:g} h: by formula {true:.4f} a year')
e, a, h = run(0); print('  no run-in, short at hour 0 not counted', e, '| counted', a, '| h/yr', h)
for w in (1, 2, 4): e, a, h = run(w); print(f'  run-in {w} week(s)', e, '| h/yr', h)
