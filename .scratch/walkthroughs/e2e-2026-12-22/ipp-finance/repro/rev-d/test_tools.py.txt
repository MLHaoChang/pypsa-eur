"""IPP: assistant tools vs the manual route: PPA solve, staleness, reference apply, finance write, solver config."""

from tests.test_ic_sensitivity_e2e import ipp, _run_case, _solve  # noqa
import json
import time
import inspect


def j(x, n=1500):
    print("ZZ", json.dumps(x, default=str)[:n])


def call(f, *a, **k):
    try:
        return f(*a, **k)
    except Exception as e:
        return {"EXC": type(e).__name__, "d": str(getattr(e, "detail", e))[:900]}


def poll(client):
    for _ in range(200):
        r = client.get("/api/results/investment_case").json()
        if r.get("status") not in ("running", "queued"):
            return r
        time.sleep(0.2)


def test_a(ipp, session_ctx, seeded_identity):
    client, report, root = ipp
    from harness import edit_card as E
    from services import chat_tools as T
    from services.pypsa_service import PyPSAService as P

    P._request_ctx.set(session_ctx(client))
    T.set_acting_user(seeded_identity["user_id"])
    print("ZZ keys", list(report)[:40])
    r = poll(client)
    rep = r.get("report") or r

    def find(o, k, p=""):
        if isinstance(o, dict):
            for a, b in o.items():
                if k in a:
                    print("ZZ route", p + a, json.dumps(b, default=str)[:300])
                elif isinstance(b, (dict, list)):
                    find(b, k, p + a + ".")

    find(r, "solve_ppa")
    find(r, "equity_irr")
    find(r, "stale")
    j(call(T.solve_ppa_price, 0.08, 25, "ppa_wind"))
    j(call(T.get_investment_case), 3000)
    # finance tool
    f = T.get_finance_inputs()
    j(f, 300)
    fin = client.get("/api/simulation/finance").json()
    new = dict(fin["finance"])
    new["wacc_nominal"] = 0.075
    j(
        call(
            E.preview, "set_finance_inputs", {"if_match": fin["digest"], "finance": new}
        ),
        900,
    )
    j(call(T.set_finance_inputs, fin["digest"], new), 300)
    g = call(T.get_investment_case)
    j({k: g.get(k) for k in ("status", "stale", "reasons", "headlines")}, 900)
    print(
        "ZZ route stale", client.get("/api/results/investment_case").json().get("stale")
    )
    j(call(T.set_finance_inputs, fin["digest"], new), 300)  # old digest
    # solver config unknown key
    j(call(T.update_solver_config, {"discont_rate": 0.03}), 200)
    j(call(E.preview, "update_solver_config", {"partial": {"discont_rate": 0.03}}), 400)
    # reference
    a = dict(
        component_class="Generator",
        name="wind_farm",
        technology="onwind",
        projection_year=2030,
    )
    p = call(T.preview_library_reference, **a)
    j(p, 1500)
    a["confirm"] = [
        x.get("confirmation")
        for x in (p.get("needs_confirmation") or p.get("needs") or [])
    ] or ["money_year"]
    c = call(E.preview, "apply_library_reference", a)
    j(c, 2500)
    j(call(T.apply_library_reference, **a), 900)
    print(
        "ZZ",
        session_ctx(client)
        .network.generators.loc["wind_farm", ["overnight_cost", "fom_cost", "lifetime"]]
        .to_dict(),
    )
    print("ZZ status", client.get("/api/simulation/status").json().get("dispatch"))
    g = call(T.get_investment_case)
    j({k: g.get(k) for k in ("status", "stale", "reasons", "headlines")}, 900)
    j(call(T.run_investment_case))
    j(call(T.solve_ppa_price, 0.08, 25, "ppa_wind"))
    j(
        call(T.run_business_case)
        if not inspect.signature(T.run_business_case).parameters
        else 0
    )
