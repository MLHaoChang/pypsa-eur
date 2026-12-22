# ruff: noqa  (audit repro script, run by hand)
from h import *


def test_m(client):
    make(client, "eh_site")
    for a in (None, "per_load"):
        s = study(
            client,
            {
                "stages": ["apply_pack", "ens_solve", "dtc_stress", "assemble"],
                **({"dtc_attribution": a} if a else {}),
            },
        )
        c = s["report"]["sections"]["dtc"]["payload"]["contingencies"][0]
        print(
            f">> attribution={a}: critical_unserved={c['critical_unserved_mwh']:.1f} MWh noncritical_unserved={c['noncritical_unserved_mwh']:.1f} MWh"
        )
        for f in client.get("/api/results/eh_review").json()["findings"]:
            if f["id"].startswith("dtc"):
                print(
                    ">> finding",
                    f["severity"],
                    f["title"],
                    "|",
                    f["recommendation"][:150],
                    "| base",
                    [x["effect"] for x in f["actions"]],
                )
