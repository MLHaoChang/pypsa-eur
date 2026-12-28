"""G: a volume-capped PPA degrades with its asset although output stays far above the cap."""

import copy

from test_repro_more import CFG, IC, ic_run
from tests.test_ic_sensitivity_e2e import ipp  # noqa


def test_G(ipp):
    client, _, _ = ipp
    c = copy.deepcopy(client.get(CFG).json()["commercial"])
    k = c["contracts"][0]
    k.update(
        settlement="physical",
        share=1.0,
        volume_cap_mwh_per_year=50000.0,
        suspend_on_negative_price=None,
        indexation_pct_per_year=0.0,
    )
    k["reference_price"] = None
    c["contracts"] = [k]
    r = client.put(CFG, json={"commercial": c})
    print("G put", r.status_code, r.text[:300] if r.status_code != 200 else "")
    assert r.status_code == 200
    client.put(
        "/api/simulation/finance",
        json={
            "finance": {
                **client.get("/api/simulation/finance").json()["finance"],
                "solve_ppa": None,
            }
        },
    )
    b = ic_run(client, {})
    print("G", b["status"], b.get("error"))
    rep = client.get(IC + "/report", params={"detail": "full"}).json()

    def walk(o, p=""):
        if isinstance(o, dict):
            for a, v in o.items():
                if "ppa" in str(a) and isinstance(v, (list, int, float)):
                    print("G", p, a, str(v)[:400])
                walk(v, p + "/" + str(a))
        elif isinstance(o, list):
            for i, v in enumerate(o):
                if isinstance(v, dict) and any("ppa_" in str(x) for x in v.values()):
                    print("G", p, i, str(v)[:600])
                walk(v, p + "/" + str(i))

    walk(rep)
