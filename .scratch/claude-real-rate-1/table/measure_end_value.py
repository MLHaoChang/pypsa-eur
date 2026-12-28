"""
Issue 02: one example's investment case valued twice on the same solve.

As now, and with the end value at the real rate in money of the last year (option 1). Copy to
`pypsa-gui/backend/tests/test_zz_end_value.py` to run. Env: TID, OUT.
"""

import dataclasses
import json
import os
import time

import tests.conftest as _c

globals().update({k: v for k, v in vars(_c).items() if not k.startswith("__")})


def wait(c, url):
    while True:
        r = c.get(url).json()
        if r.get("status") not in ("running", "queued"):
            return r
        time.sleep(0.5)


def test_measure(client, monkeypatch):
    from services.finance import cashflow, engine, replacements

    now, run_case, kept = replacements.remaining_life_terms, engine.run_case, []

    def option_1(case, tl):
        terms, reasons = now(case, tl)
        inflation, last = case.inputs.inflation, tl.cod_year + tl.analysis_years - 1
        real = lambda r: (1 + r) / (1 + inflation) - 1  # noqa: E731
        out = []
        for t in terms:
            first = next(
                p
                for a in case.assets
                if a.name == t.asset
                for p in replacements.effective_parts(a)
                if p.name == t.part
            )
            # The money the base stands in: the case's base year, or the year a later purchase was paid.
            growth = 1 + (case.inputs.escalation.get("capex") or 0.0)
            ratio, paid = (
                t.base / first.overnight_cost if first.overnight_cost else 1.0,
                case.base_year,
            )
            while ratio > 1.0 + 1e-9:
                ratio, paid = ratio / growth, paid + 1
            base = t.base * (1 + inflation) ** (last - paid)
            ann = replacements.annuity(real(t.asset_rate), t.lifetime_years)
            pvf = replacements.annuity_pv_factor(real(t.rate), t.remaining_years)
            out.append(
                dataclasses.replace(
                    t, base=base, annuity=ann, pv_factor=pvf, value=base * ann * pvf
                )
            )
        return tuple(out), reasons

    def keep(case, *a, **k):
        kept.append((case, a, k))
        return run_case(case, *a, **k)

    monkeypatch.setattr(engine, "run_case", keep)
    r = client.post(
        f"/api/projects/from_template/{os.environ['TID']}", params={"name": "t"}
    )
    assert r.status_code in (200, 201), r.text
    assert client.post("/api/simulation/run").status_code == 200
    assert wait(client, "/api/simulation/status")["status"] == "completed"
    assert client.post("/api/results/investment_case", json={}).status_code == 200
    out = {
        "tid": os.environ["TID"],
        "ic": wait(client, "/api/results/investment_case").get("status"),
    }
    case, a, k = kept[0]
    k = {x: v for x, v in k.items() if x == "layers"}
    for name, fn in (("now", now), ("option_1", option_1)):
        monkeypatch.setattr(cashflow, "remaining_life_terms", fn)
        res = run_case(case, *a, **k)
        out[name] = {
            "method": case.inputs.terminal_value.method,
            "pre": res.metrics.get("project_pre_tax_npv"),
            "post": res.metrics.get("project_post_tax_npv"),
            "end_value": sum(t.value for t in res.op.terminal_terms),
            "terms": [
                [t.asset, t.part, t.lifetime_years, t.remaining_years, t.base, t.value]
                for t in res.op.terminal_terms
            ],
        }
    rule = type(case.inputs.terminal_value)(method="none")
    bare = dataclasses.replace(
        case, inputs=case.inputs.model_copy(update={"terminal_value": rule})
    )
    res = run_case(bare, *a, **k)
    out["without"] = {
        "pre": res.metrics.get("project_pre_tax_npv"),
        "post": res.metrics.get("project_post_tax_npv"),
    }
    with open(os.environ["OUT"], "w") as f:
        json.dump(out, f, indent=1)
