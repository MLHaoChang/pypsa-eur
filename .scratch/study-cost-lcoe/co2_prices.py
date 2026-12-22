# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# The CO2 price per template, old and new factor on one solve. Copy to pypsa-gui/backend/tests/test_zz_co2_tmp.py (never commit it there), then
# TID=<template> OUT=<out.json> python -m pytest -q -s tests/test_zz_co2_tmp.py
import json, os, queue, threading, math
from tests.test_study_cost_templates import _study


def test_it(client, tmp_projects_dir, session_state, monkeypatch):
    from services.adequacy import front as F, eh_study as S

    tid = os.environ["TID"]
    got = {}
    orig = S._stage_ens_solve

    def spy(st):
        lock = threading.RLock()
        q = queue.SimpleQueue()
        n = st.network.copy()
        cfg = st.cfg
        lvl = float(cfg.ens_cap_permyriad or 100.0)
        r0, _ = F._solve_point(n, cfg, lock, q, "ens_cap", lvl, None)
        print("FREE", lvl, r0["condition"])
        e = r0["point"]["co2_t_per_yr"]
        # the first cap with a plan; when it does not bind, halve the gap below it until one does
        ks = list(map(float, os.environ.get("KS", ".8,.9,.95,.99").split(",")))
        lo = ks[0]
        w = None
        for k in ks:
            r, w = F._solve_point(n, cfg, lock, q, "ens_cap", lvl, k * e)
            print("CAP", k, r["condition"], flush=True)
            if w is not None:
                break
            lo = k
        assert w is not None, "no plan under any cap"
        hi = k
        for _ in range(6):
            if r["point"]["co2_shadow_eur_per_t"] or hi == lo:
                break
            m = (lo + hi) / 2
            r2, w2 = F._solve_point(n, cfg, lock, q, "ens_cap", lvl, m * e)
            print("CAP", m, r2["condition"], flush=True)
            if w2 is None:
                lo = m
            else:
                hi = k = m
                r, w = r2, w2
        ipw = w.investment_period_weightings

        def old(n_, gc, name):
            p = gc.at[name, "investment_period"]
            return float(ipw.at[p, "years"]) / float(ipw.at[p, "objective"])

        names = [g for g in w.global_constraints.index if g.startswith("co2_cap")]
        new = F._co2(w, names)
        with monkeypatch.context() as m:
            m.setattr(F, "_period_shadow_factor", old)
            was = F._co2(w, names)
        got.update(
            tid=tid,
            k=k,
            cap=k * e,
            new=new[1],
            old=was[1],
            total=r["point"]["total_eur_per_yr"],
            years_new=F._objective_years(w),
            years_old=float(sum(ipw.objective)),
        )
        json.dump(got, open(os.environ["OUT"], "w"), default=str)
        return orig(st)

    print("X")
    for k_, v_ in list(vars(S).items()):
        if isinstance(v_, dict) and orig in v_.values():
            monkeypatch.setitem(v_, [a for a, b in v_.items() if b is orig][0], spy)
    _study(client, tid)
    assert got
