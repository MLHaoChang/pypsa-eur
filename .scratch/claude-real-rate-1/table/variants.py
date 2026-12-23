"""Recalculate the captured finance case with one difference to the sizing switched off at a time."""

import dataclasses
import json
import os

OUT = os.environ["OUT"] + ".var"
I = 0.07
G = 0.02
R = (1 + I) / (1 + G) - 1


def pytest_collection_finish(session):
    import services.finance.cashflow as CF
    import services.finance.engine as RN
    from services.finance.replacements import (
        annuity,
        annuity_pv_factor,
    )
    from services.finance.replacements import remaining_life_terms as RL
    from services.pypsa_service import PyPSAService

    real = RN.run_case

    def tvreal(case, tl):
        terms, why = RL(case, tl)
        out = []
        last = tl.cod_year + tl.analysis_years - 1

        def cod_of(a):
            return (case.asset_cod or {}).get(a, case.cod).year

        for t in terms:
            c = cod_of(t.asset)
            first = t.start_year == c
            paid = tl.base_year if (first and c == tl.cod_year) else (t.start_year - 1)
            v = (
                t.base
                * (1 + G) ** (last - paid)
                * annuity(R, t.lifetime_years)
                * annuity_pv_factor(R, t.remaining_years)
            )
            out.append(dataclasses.replace(t, value=v))
        return tuple(out), why

    def summary(case, pack, lay, **k):
        r = real(case, pack, layers=lay, _solve=False)
        m = r.metrics

        def g(x):
            return None if x is None else [float(v) for v in x]

        d = {kk: v for kk, v in m.items() if "npv" in kk}
        d["op"] = {
            f.name: g(getattr(r.op, f.name))
            for f in dataclasses.fields(r.op)
            if type(getattr(r.op, f.name)).__name__ == "ndarray"
        }
        d["cash"] = {kk: g(v) for kk, v in r.cash.items() if v is not None}
        d["terminal"] = g(r.terminal)
        d["axis"] = [r.tl.y0, r.tl.cod_year, r.tl.base_year, r.tl.analysis_years]
        return d

    def f(case, pack=None, **k):
        if not k.get("_solve", True) or os.path.exists(OUT):
            return real(case, pack, **k)
        lay = k.get("layers")
        n = [c for c in PyPSAService._contexts.values() if len(c.network.buses)][
            0
        ].network
        lives = {}
        if "inv_energy_lifetime" in n.storage_units:
            lives = n.storage_units["inv_energy_lifetime"].dropna().to_dict()

        def cells(c):
            return dataclasses.replace(
                c,
                assets=tuple(
                    dataclasses.replace(
                        a,
                        parts=tuple(
                            dataclasses.replace(p, lifetime_years=float(lives[a.name]))
                            if p.name == "energy" and a.name in lives
                            else p
                            for p in a.parts
                        ),
                    )
                    for a in c.assets
                ),
            )

        def noage(c):
            return dataclasses.replace(
                c,
                inputs=c.inputs.model_copy(
                    update={
                        "degradation_by_asset": {
                            a: 0.0 for a in (c.inputs.degradation_by_asset or {})
                        }
                    }
                ),
            )

        V = {}

        def go(name, c, tv=False):
            if tv:
                CF.remaining_life_terms = tvreal
            try:
                V[name] = summary(c, pack, lay)
            except Exception as e:
                V[name] = repr(e)
            finally:
                CF.remaining_life_terms = RL

        go("as_is", case)
        go("cells", cells(case))
        go("tv", case, True)
        go("cells_tv", cells(case), True)
        go("cells_tv_noage", noage(cells(case)), True)
        V["parts"] = {
            a.name: [
                (
                    p.name,
                    p.overnight_cost,
                    p.lifetime_years,
                    lives.get(a.name) if p.name == "energy" else None,
                )
                for p in a.parts
            ]
            for a in case.assets
        }
        json.dump(V, open(OUT, "w"), default=str)
        return real(case, pack, **k)

    RN.run_case = f
