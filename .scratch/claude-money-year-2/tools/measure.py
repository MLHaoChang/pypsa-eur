# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""One template: create, solve, investment case (and a grid study); figures to $OUT."""

import json
import os
import time

import pytest

TID = os.environ["TID"]
GRID = os.environ.get("GRID") == "1"
OUT = os.environ["OUT"]
KEYS = (
    "project_post_tax_npv project_pre_tax_npv project_post_tax_irr project_pre_tax_irr equity_post_tax_npv equity_post_tax_irr "
    "lcoe_nominal_per_mwh lcoe_real_per_mwh payback_years total_uses overnight_capex refusal currency currency_year case_hash"
).split()


def poll(f, t=1500):
    end = time.time() + t
    while time.time() < end:
        g = f()
        if g:
            return g
        time.sleep(0.3)
    raise AssertionError("timed out")


@pytest.mark.live_solve
def test_measure(client, session_ctx, monkeypatch):
    out = {"tid": TID}

    def dump():
        open(OUT, "w").write(json.dumps(out, indent=1, default=str))

    def ok(r):
        assert r.status_code < 300, r.text[:800]
        return r.json()

    N = "Measure"
    ok(client.post(f"/api/projects/from_template/{TID}", params={"name": N}))
    ok(client.post(f"/api/projects/{N}"))
    t0 = time.time()
    ok(client.post("/api/simulation/run"))
    st = poll(
        lambda: (lambda b: b if b.get("status") not in ("running", "queued") else None)(
            client.get("/api/simulation/status").json()
        )
    )
    assert st["status"] == "completed", st
    out["solve_s"] = round(time.time() - t0, 1)
    out["objective"] = st.get("objective")
    ok(client.post(f"/api/projects/{N}", params={"force": True, "rebind": True}))

    def case(label):
        r = client.post("/api/results/investment_case", json={})
        if r.status_code >= 300:
            out[label] = {"refused": r.text[:600]}
            dump()
            return
        rec = poll(
            lambda: (lambda b: b if b.get("status") != "running" else None)(
                client.get("/api/results/investment_case").json()
            )
        )
        if rec["status"] != "done":
            out[label] = {
                "refused": {
                    k: rec.get(k) for k in ("status", "error_code", "code", "error")
                }
            }
            dump()
            return
        rep = client.get(
            "/api/results/investment_case/report", params={"detail": "full"}
        ).json()
        p = rep["sections"]["project"]["payload"]
        out[label] = {k: p.get(k) for k in KEYS} | {
            "top": {k: v for k, v in rep.items() if k != "sections"},
            "extra_assets": p.get("extra_assets"),
            "money": p.get("money_conversion"),
            "basis": p.get("basis_statement"),
            "payload": {
                k: p[k]
                for k in p
                if k not in ("money_conversion", "basis_statement", "assumptions")
            },
        }
        dump()

    variants = os.environ.get("VARIANTS") == "1"

    def all_cases(pre):
        case(pre + "as_shipped")
        if not variants:
            return
        import dataclasses

        from services.results import case_money as C
        from services.results import finance_case as F

        fom = F._extra_fom_lines
        with monkeypatch.context() as m:
            m.setattr(C, "_upkeep", lambda *a, **k: C._Upkeep(C._UNKNOWN, None))
            m.setattr(
                F,
                "_extra_fom_lines",
                lambda *a, **k: tuple(
                    dataclasses.replace(
                        l, amount=None if l.amount is None else l.amount / 1.02**5
                    )
                    for l in fom(*a, **k)
                ),
            )
            case(pre + "purchase_only")
        fin = client.get("/api/simulation/finance").json()["finance"]
        ok(
            client.put(
                "/api/simulation/finance",
                json={"finance": {**fin, "currency_year": 2025}},
            )
        )
        case(pre + "nothing_converted")
        ok(client.put("/api/simulation/finance", json={"finance": fin}))

    all_cases("")
    if GRID:
        B = f"/api/campus-electrical/{N}"
        ok(client.post(B + "/draft", json={"overwrite": True}))
        t0 = time.time()
        ok(client.post(B + "/run", json={}))
        s = poll(
            lambda: (
                lambda b: (
                    b
                    if (b.get("run_job") or {}).get("status")
                    not in ("running", "queued")
                    else None
                )
            )(client.get(B).json())
        )
        out["grid_run"] = {
            "s": round(time.time() - t0, 1),
            "job": s.get("run_job"),
            "invest": (s.get("results") or {}).get("investment"),
        }
        oa = client.get(B + "/owner-assets")
        out["owner_assets"] = oa.json()
        dump()
        if os.environ.get("CLASS"):
            fin = client.get("/api/simulation/finance").json()["finance"]
            cls = {
                **fin["depreciation_class_by_asset"],
                **{
                    a["name"]: os.environ["CLASS"]
                    for a in out["owner_assets"]["assets"]
                },
            }
            ok(
                client.put(
                    "/api/simulation/finance",
                    json={"finance": {**fin, "depreciation_class_by_asset": cls}},
                )
            )
        all_cases("grid_")
    dump()
