"""B, C, D and the staleness matrix on the real IPP template."""

import copy

from test_repro_ipp import IC, fill
from tests.test_business_case_routes import BC_URL, _bc_poll
from tests.test_ic_sensitivity_e2e import SENS, TEMPLATE, _poll, _run_case, _solve, ipp  # noqa

CFG = "/api/simulation/solver_config"


def bc_run(client):
    r = client.post(BC_URL)
    if r.status_code != 200:
        return r.status_code, r.json()
    b = _bc_poll(client)
    return b["status"], b.get("refusal"), b.get("error")


def ic_run(client, body):
    r = client.post(IC, json=body)
    assert r.status_code == 200, r.text
    b = _poll(
        lambda: (lambda b: b if b["status"] != "running" else None)(
            client.get(IC).json()
        ),
        300,
    )
    return b


def test_C_owner(ipp, session_ctx):
    client, _, _ = ipp
    fill(client)
    print("C one owner:", bc_run(client))
    vf_url = "/api/simulation/commercial/value_flows"
    com = client.get(CFG).json()["commercial"]
    vf = copy.deepcopy(com["value_flows"])
    vf["participants"].append(
        {"id": "bess_co", "name": "BESS owner", "role": "developer"}
    )
    for o in vf["asset_owners"]:
        if o["asset_id"] == "bess":
            o["owner"] = "bess_co"
    com2 = {**com, "value_flows": vf}
    g = client.get(vf_url)
    print("vf get", g.status_code, g.text[:80])
    r = client.put(
        vf_url,
        json={"value_flows": vf},
        headers={"If-Match": g.json().get("digest", "*")},
    )
    print("vf put", r.status_code, r.text[:300])
    b = ic_run(client, {})
    print("C IC owner=None:", b["status"], b.get("error_code"))
    b = ic_run(client, {"owner": "ipp"})
    print("C IC owner=ipp:", b["status"], b.get("error_code"), b["report"]["stale"])
    print("C BC:", bc_run(client))


def test_B_sens(ipp, session_ctx):
    client, _, root = ipp
    r = client.post(SENS)
    print("B post", r.status_code, r.text[:200])
    client.post(SENS + "/abort")
    _poll(lambda: client.get(SENS).json().get("status") != "running" or None, 300)
    print("B before:", client.get(SENS).json()["out_of_date"])
    r = client.patch(
        "/api/network/_bulk",
        json={
            "component_class": "Generator",
            "names": ["wind_farm"],
            "updates": {"p_nom_max": 7.0},
        },
    )
    print(
        "B after: IC stale",
        client.get(IC).json()["report"]["stale"],
        "sens out_of_date",
        client.get(SENS).json()["out_of_date"],
    )


def test_D_study(client, session_ctx):
    r = client.post(
        f"/api/projects/from_template/{TEMPLATE}", params={"name": "IPPstudy"}
    )
    assert r.status_code == 200
    client.post("/api/projects/IPPstudy")
    r = client.put(CFG, json={"voll": 5000.0})
    print("D voll", r.status_code, r.text[:200])
    r = client.post(
        "/api/results/eh_study",
        json={"budget_solves": 4, "goal": {"ens_target_pct": 0.1}}
        if False
        else {"budget_solves": 4},
    )
    print("D post", r.status_code, r.text[:400])
    rec = _poll(
        lambda: (lambda b: b if b.get("status") != "running" else None)(
            client.get("/api/results/eh_study").json()
        ),
        500,
    )
    print("D study", rec.get("status"), rec.get("error"))
    b = ic_run(client, {})
    print(
        "D IC:", b["status"], b.get("error_code"), b["report"]["stale"], b.get("source")
    )
    fill(client)
    print("D BC:", bc_run(client))
    print("D IC again:", client.get(IC).json()["report"]["stale"])


def test_M_matrix(ipp, session_ctx):
    client, _, _ = ipp
    fill(client)
    print("M", bc_run(client))
    st = session_ctx(client).solver_state
    base = client.get(CFG).json()["commercial"]

    def show(tag):
        i = client.get(IC).json()["report"]
        b = client.get(BC_URL).json()["staleness"]
        print("M", tag, "IC", i["stale"], i["changed"], "BC", b["stale"], b["changed"])

    def put(c, tag):
        r = client.put(CFG, json={"commercial": c})
        print("M put", tag, r.status_code, r.text[:150] if r.status_code != 200 else "")
        show(tag)

    c = copy.deepcopy(base)
    c["contracts"] = c["contracts"][:1]
    put(c, "delete contract")
    put(base, "restore")
    c = copy.deepcopy(base)
    c["import_tariff"]["items"][0]["periods"][0]["rate"] = 0.03
    put(c, "tariff")
    put(base, "restore")
    c = copy.deepcopy(base)
    c["contracts"][0]["price"] = 70.0
    put(c, "ppa price")
    put(base, "restore")
    c = copy.deepcopy(base)
    c["timezone"] = "Europe/Berlin"
    put(c, "timezone")
    put(base, "restore")
    F = "/api/simulation/finance"
    g = client.get(F)
    f = g.json()["finance"]
    f2 = {**f, "wacc_nominal": 0.08}
    r = client.put(F, json={"finance": f2})
    show("wacc")
    client.put(F, json={"finance": f})
    show("restore")
