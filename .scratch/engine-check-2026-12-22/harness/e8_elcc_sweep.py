# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E8, firm credit (ELCC): the bisection against a direct sweep and against exact enumeration.

Copy to pypsa-gui/backend/tests/test_zz_elcc.py and run pytest -s. Random fleets of two-state units, hourly load.
Exact: every outage state enumerated, expected shortfall hours per firm block, no sampling.
"""
import itertools
import numpy as np
from services.adequacy import copt as C, elcc as E
from tests.test_adequacy_elcc import _inputs


def _exact(units, load, firm=0.):
    tot = 0.
    for st in itertools.product((0, 1), repeat=len(units)):
        p, cap = 1., firm
        for (c, q), up in zip(units, st):
            p *= (1 - q) if up else q; cap += c * up
        tot += p * np.count_nonzero(load - cap > 1e-6)
    return tot


def _run(units, load, scale, draws=600):
    fleet = tuple(C.CoptUnit(name=f"u{i}", capacity_mw=c, q=q, basis="FOR", mttr_hours=6.) for i, (c, q) in enumerate(units))
    row = E.elcc_for_asset(_inputs(load, units=fleet), "generator", "u0", seed=1, draws=draws)
    base = _exact(units, load)
    grid = np.linspace(0, units[0][0], 401)
    ex = next((d for d in grid if _exact(units[1:], load, d) <= base + 1e-9), None)
    return row, ex, base


def test_random():
    rng = np.random.default_rng(3); err = []
    for k in range(24):
        units = [(float(rng.uniform(15, 60)), float(rng.uniform(.02, .2))) for _ in range(rng.integers(3, 6))]
        load = sum(c for c, _ in units) * (0.55 + 0.25 * np.sin(np.arange(168) * 2 * np.pi / 24) + 0.05 * rng.random(168))
        row, ex, base = _run(units, load, 1.)
        if row["status"] != "ok":
            print("RESULT", k, row["status"], round(base, 3)); continue
        err.append((row["elcc_mw"] - ex) / units[0][0])
        if abs(err[-1]) > .05:
            print(f"RESULT {k}: search {row['elcc_mw']:.2f} exact {ex:.2f} of {units[0][0]:.1f} MW, base {base:.2f} vs {row['baseline_lole_h']:.2f} h")
    print(f"RESULT {len(err)} cases, mean {np.mean(err):+.4f}, worst {np.max(np.abs(err)):.4f} of the nameplate")


def test_small_site():
    for s in (1., .1, .03, .01, .002):
        units = [(50 * s, .3), (50 * s, .1), (50 * s, .1), (50 * s, .1)]
        load = s * (100 + 40 * np.sin(np.arange(168) * 2 * np.pi / 24))
        row, ex, base = _run(units, load, s)
        print(f"RESULT unit {50*s:.2f} MW: search {row['elcc_mw']} = {100*row['elcc_share']:.1f} %, exact {100*ex/(50*s):.1f} %, {row['status']}")


def test_small_site_second_route():
    """The engine's own Monte Carlo swept by hand on the 0.1 MW unit, same draws, no bisection."""
    from services.adequacy.mc import mc_adequacy
    s = .002; load = s * (100 + 40 * np.sin(np.arange(168) * 2 * np.pi / 24))
    fleet = tuple(C.CoptUnit(name=f"u{i}", capacity_mw=50 * s, q=q, basis="FOR", mttr_hours=6.) for i, q in enumerate((.3, .1, .1, .1)))
    inp = _inputs(load, units=fleet)
    out = E._resolve(inp, "generator", "u0")[1]
    m = lambda **k: mc_adequacy(inp, draws=600, max_draws=600, seed=1, cov_target=1e-12, **k)["lole_hours"]
    print("RESULT baseline", round(m(), 3), "h; without the unit plus a firm block:",
          {f"{f:.0%}": round(m(exclude=out, extra_firm_mw=f * 50 * s), 3) for f in (0., .5, .65, .69, .7, .75, 1.)})
    for t in (None, .05, .001, .0001):
        r = E.elcc_for_asset(inp, "generator", "u0", seed=1, draws=600, tol_mw=t)
        print("RESULT search tolerance", t, "->", round(r["elcc_share"], 4))
