"""Capex step on the shipped IPP template: with re-solve (what the app does), and on the base plant (no re-size)."""

import dataclasses
import threading

from tests.test_ic_sensitivity_e2e import SENS, ipp  # noqa


def test_life(ipp, monkeypatch):
    from routers import results as R
    from services import ic_sensitivity as ics
    from services.finance import engine as E
    from services.finance import sensitivity as S
    from services.finance.case import scale_capex
    from services.finance.metrics import npv
    from services.finance.packs.base import load_pack

    client, report, root = ipp
    got = {}
    monkeypatch.setattr(
        ics, "start", lambda **kw: got.update(kw) or {"status": "running"}
    )
    r = client.post(SENS)
    assert r.status_code == 200, r.text
    print("BASE report npv", report["npv_at_wacc"], report["project_irr_post_tax"])
    cap = {}
    orig = R._ic_build_case

    def spy(n, cfg, **kw):
        f = orig(n, cfg, **kw)

        def g():
            c = f()
            cap["case"] = c
            cap["n"] = n
            cap["cfg"] = cfg
            return c

        return g

    monkeypatch.setattr(R, "_ic_build_case", spy)
    real = S.signed_step
    res = {}
    for key, step in [("capex:low", 0.0), ("capex:high", None)]:
        monkeypatch.setattr(S, "signed_step", (lambda k: 0.0) if step == 0.0 else real)
        out = ics.evaluate(
            str(root), got["project_name"], got["base"], key, threading.Event()
        )
        case, n = cap["case"], cap["n"]
        name = "base" if step == 0.0 else key
        res[name] = case
        pack = load_pack(case.inputs.tax_pack_id, as_of=case.inputs.financial_close)
        rr = E.run_case(case, pack)
        w = case.inputs.wacc_nominal
        a = {
            x.name: (
                round(x.overnight_cost / 1e6, 3),
                x.lifetime_years,
                [
                    (p.name, p.lifetime_years, round(p.overnight_cost / 1e6, 2))
                    for p in x.parts
                ],
            )
            for x in case.assets
        }
        print(
            "==",
            name,
            "npv",
            round(out["npv"] / 1e6, 3),
            "irr",
            round(out["irr"], 5),
            "obj",
            n.objective,
        )
        print(
            "  sizes",
            n.generators.p_nom_opt.round(2).to_dict(),
            n.storage_units.p_nom_opt.round(3).to_dict(),
            n.storage_units.max_hours.to_dict(),
        )
        print("  assets", a)
        for l in case.templates[0].lines:
            if l.amount:
                print(
                    "   ", l.key, round(l.amount / 1e6, 3), l.esc_class, l.tenor_years
                )
        o = rr.op
        print(
            "  PV M: net",
            *(
                f"{k}={npv(w, v) / 1e6:.2f}"
                for k, v in dict(
                    rev=o.revenue,
                    cost=o.costs,
                    capex=o.capex,
                    repl=o.replacement,
                    term=rr.terminal,
                    tax=rr.tax_unlevered.total_liability,
                ).items()
            ),
        )
        print(
            "  degr",
            [
                (d.asset, d.binding, d.cycling_life_years, d.stated_life_years)
                for d in case.degradation
            ],
        )

        def life(a):
            if a.name != "bess":
                return a
            return dataclasses.replace(
                a,
                parts=tuple(
                    dataclasses.replace(p, lifetime_years=25.0)
                    if p.name == "energy"
                    else p
                    for p in a.parts
                ),
            )

        def nobess(a):
            return (
                dataclasses.replace(
                    a,
                    overnight_cost=0.0,
                    parts=tuple(
                        dataclasses.replace(p, overnight_cost=0.0) for p in a.parts
                    ),
                )
                if a.name == "bess"
                else a
            )

        f = 1.0 if name == "base" else 1 / 1.15
        c1 = scale_capex(case, f)
        for lab, fn in (("as is", lambda a: a), ("energy life 25", life)):
            c = dataclasses.replace(c1, assets=tuple(fn(a) for a in c1.assets))
            print(
                "ZZ",
                name,
                "at BASE capex,",
                lab,
                round(E.run_case(c, pack).metrics["project_post_tax_npv"] / 1e6, 3),
            )
