from tests.test_pg13_edit_keeps_run import _all_components_network,_flow,_kinds,_wait_idle,site  # noqa
def test_x(client, site, bound_ctx):
    from services import chat_tools as T
    p=site(_net(), name="revE2")
    r=client.put("/api/simulation/solver_config",json={"solver_name":"highs","voll":3000.0,"reserve_margin":0.1}); assert r.status_code==200,r.text
    client.post("/api/simulation/run"); s=_wait_idle(client); print("XX log",client.get("/api/simulation/log_history").json()["lines"][-8:]); print("XX run",s["condition"],str(s.get("failure") or s.get("message") or s)[:900])
    def tools(tag):
        print("==",tag)
        r=client.get("/api/results/reserve_margin")
        with bound_ctx(client):
            o=T.DISPATCHERS["get_adequacy_results"](kind="reserve_margin")
            c=T.DISPATCHERS["get_results"](result_kind="lost_load")
        print("XX route header",r.headers.get("x-results-state"),"\nXX tool",str(o)[:600],"\nXX keys",list(o),"\nXX get_results note",c.get("freshness_note"))
    tools("solved")
    row=next(r for r in client.get("/api/network/loads").json() if r["name"]=="l")
    assert client.put("/api/network/loads/l",json={**row,"p_set":120.0}).status_code==200
    print("XX flow",_kinds(_flow(client,p)))
    tools("edited load 30->120 MW, gas 100 MW")
def _net():
    n=_all_components_network(); n.remove("StorageUnit","su")
    n.generators.loc["g","p_nom"]=100.0
    n.generators["outage_rate"]=0.05; n.generators["outage_basis"]="EFORd"
    n.generators["outage_source"]="user"
    return n
