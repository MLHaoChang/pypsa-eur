# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E8, debt sizing: random loans against identities the schedule must meet.

  python e8_debt_identities.py SEED N     (pypsa-gui/backend on PYTHONPATH)

Share of total uses: loan = share x uses, re-added here from the parts.
Every loan: value of the service at the loan rate = the loan; nothing owed at the end.
Sculpted loan without a cap: the cover ratio is the target every year.
"""
import random, sys
from datetime import date
import numpy as np
from tests.test_finance_debt import _case, _run, _t

rng, bad, seen = random.Random(int(sys.argv[1])), [], {}
for k in range(int(sys.argv[2])):
    n = rng.randint(3, 25)
    kind = rng.choice(["uses", "capex", "sculpt", "sculpt_after_senior"])
    common = dict(rate=rng.uniform(.01, .15), tenor_years=n, upfront_fee=rng.uniform(0, .05), dsra_months=rng.choice([0, 3, 6, 12]),
                  commitment_fee=rng.uniform(0, .02))
    if kind == "uses":
        ts = [_t(gearing=rng.uniform(.1, .95), gearing_base="total_uses", sculpting=rng.choice(["annuity", "level"]), **common)]
    elif kind == "capex":
        ts = [_t(gearing=rng.uniform(.1, .9), gearing_base="capex", sculpting=rng.choice(["annuity", "level"]), **common)]
    else:
        ts = [_t(sculpting="dscr_target", dscr_target=rng.uniform(1.1, 3), **common)]
        if kind == "sculpt_after_senior":
            ts = [_t(gearing=rng.uniform(.05, .3), gearing_base="capex", sculpting="annuity", **common)] + ts
    ph = rng.choice([(1.0,), (.6, .4), (.3, .3, .4)])
    case = _case(ts, years=25, phasing=ph, close=date(2033 - len(ph), 3, 1), revenue=rng.uniform(8e4, 2.5e5))
    d, tl = _run(case)
    seen[(kind, d.status)] = seen.get((kind, d.status), 0) + 1
    if d.status != "ok":
        continue
    uses = float(np.sum(sum(r.idc for r in d.tranches)) + np.sum(d.fees) + 1e6) + max(float(d.dsra_balance.max()) and float(d.dsra_balance[len(ph) - 1]), 0)
    for r in d.tranches:
        s = (r.interest + r.principal)[len(ph):len(ph) + r.tranche.tenor_years]
        pv = float(sum(x / (1 + r.tranche.rate) ** (m + 1) for m, x in enumerate(s)))
        if abs(pv / r.amount - 1) > 1e-6: bad.append((k, kind, "value of service", pv, r.amount))
        if r.tranche.gearing_base == "total_uses" and r.tranche.gearing is not None and abs(r.amount / (r.tranche.gearing * uses) - 1) > 2e-6:
            bad.append((k, kind, "share of uses", r.amount, r.tranche.gearing * uses))
    if kind == "sculpt":
        c = d.dscr[~np.isnan(d.dscr)]
        if np.abs(c - ts[0].dscr_target).max() > 1e-9: bad.append((k, kind, "cover ratio", c.min(), ts[0].dscr_target))
print("RESULT", seen, "misses", len(bad), bad[:5])
