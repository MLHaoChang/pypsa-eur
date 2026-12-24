"""capex step under replacement_rule=fixed: the typed replacement amount does not move."""

import threading

from tests.test_ic_sensitivity_e2e import NAME, SENS, _run_case, ipp  # noqa


def test_t(ipp, monkeypatch):
    from routers import results as R
    from services import ic_sensitivity as ics
    from services.finance import engine as E
    from services.finance import sensitivity as S
    from services.finance.packs.base import load_pack

    client, _r, root = ipp
    fin = client.get("/api/simulation/finance").json()["finance"]
    fin = {
        **fin,
        "replacement_rule": "fixed",
        "terminal_value": {"method": "none"},
        "replacement_capex": [
            [2039, "bess", 10_000_000.0],
            [2045, "wind_farm", 30_000_000.0],
        ],
    }
    r = client.put("/api/simulation/finance", json={"finance": fin})
    assert r.status_code == 200, r.text
    r = client.post(f"/api/projects/{NAME}", params={"force": True, "rebind": True})
    assert r.status_code == 200
    report = _run_case(client)
    got = {}
    monkeypatch.setattr(
        ics, "start", lambda **kw: got.update(kw) or {"status": "running"}
    )
    r = client.post(SENS)
    assert r.status_code == 200, r.text
    cap = {}
    orig = R._ic_build_case

    def spy(n, cfg, **kw):
        f = orig(n, cfg, **kw)

        def g():
            cap["case"] = f()
            return cap["case"]

        return g

    monkeypatch.setattr(R, "_ic_build_case", spy)
    print("ZZ base", report["npv_at_wacc"])
    for key in ("capex:low", "capex:high"):
        out = ics.evaluate(
            str(root), got["project_name"], got["base"], key, threading.Event()
        )
        c = cap["case"]
        pack = load_pack(c.inputs.tax_pack_id, as_of=c.inputs.financial_close)
        f = S.factor(key)
        fixed = c.inputs.model_copy(
            update={
                "replacement_capex": [
                    (y, a, v * f) for y, a, v in c.inputs.replacement_capex
                ]
            }
        )
        import dataclasses

        r2 = E.run_case(dataclasses.replace(c, inputs=fixed), pack)
        print(
            "ZZ",
            key,
            "replacement_capex",
            c.inputs.replacement_capex,
            "wind overnight",
            [a.overnight_cost for a in c.assets][:2],
            "npv",
            out["npv"],
            "npv with replacements x f",
            r2.metrics["project_post_tax_npv"],
        )
