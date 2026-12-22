import json
from tests.test_pg13_edit_keeps_run import _all_components_network,_flow,_kinds,_wait_idle,site  # noqa
def test_x(client, site, bound_ctx):
    from services import chat_tools as T
    p=site(_all_components_network(), name="revE")
    assert client.put("/api/simulation/solver_config",json={"solver_name":"highs","voll":3000.0}).status_code==200
    client.post("/api/simulation/run"); _wait_idle(client)
    def tools(tag):
        print("\n==",tag)
        s=client.get("/api/simulation/status").json(); print("status", {k:s[k] for k in("dispatch","objective","condition")}, "flow",_kinds(_flow(client,p)))
        r=client.get("/api/results/headline_kpis"); print("headline", r.status_code, r.headers.get("x-results-state"), [(c["id"],c["value"],c["state"]) for c in r.json()["cards"]] if r.status_code==200 else "")
        for k in ("copt","fmea_modes","adequacy","reserve_margin"):
            r=client.get(f"/api/results/{k}")
            with bound_ctx(client):
                try: o=T.DISPATCHERS["get_adequacy_results"](kind=k)
                except Exception as e: o={"EXC":str(e)[:200]}
            print(k, "route",r.status_code,r.headers.get("x-results-state"), "| tool",{a:(str(b)[:80]) for a,b in o.items() if a in("status","message","EXC","freshness_note","inputs_changed_since_solve","edited_since_study","stale","configured")}, list(o)[:12])
        with bound_ctx(client):
            o=T.DISPATCHERS["get_results"](result_kind="cost_breakdown"); print("chat cost_breakdown", {a:b for a,b in o.items() if a in("total","freshness_note","status")})
            o=T.DISPATCHERS["get_simulation_status"](); print("chat status",{k:o.get(k) for k in("dispatch","objective","condition","freshness_note","inputs_changed_since_solve")})
    tools("solved")
    row=next(r for r in client.get("/api/network/loads").json() if r["name"]=="l")
    assert client.put("/api/network/loads/l",json={**row,"p_set":60.0}).status_code==200
    tools("edited load 30->60")
