# ruff: noqa  (audit repro script, run by hand)
import os

from h import *


def test_m(client):
    j = make(client, os.environ.get("TID", "eh_microgrid"))
    dump("create", j, 600)
    p = j.get("name") or j.get("id")
    print(">>", loc(client, p))
    s = study(client)
    rep = s["report"]
    json.dump(s, open(os.environ["OUT"], "w"), default=str)
    dump(
        "pipe",
        [(x["stage"], x["status"], x.get("note")) for x in rep["pipeline"]["stages"]],
    )
    c = rep["sections"]["certification"]["payload"] or {}
    dump(
        "cert",
        {
            k: c.get(k)
            for k in (
                "verdict",
                "lole_h_per_horizon",
                "lole_h_per_year",
                "lole_ci",
                "horizon_years",
                "target_lole_h",
                "n_samples",
                "eue_mwh",
                "eue_ci",
                "resolution_floor_h",
                "warning",
            )
        },
    )
    dump(
        "rec",
        {
            k: s.get(k)
            for k in (
                "stages",
                "pack_overrides",
                "mc",
                "goal_sources",
                "budget_solves",
                "edited_since_study",
            )
        },
    )
    rv = client.get("/api/results/eh_review").json()
    json.dump(rv, open(os.environ["OUT"] + ".review", "w"), default=str)
    for f in rv["findings"]:
        dump(
            f["id"] + "/" + f["severity"],
            [
                f["title"],
                [a["args"] for a in f["actions"]],
                [a["effect"] for a in f["actions"]],
            ],
            1200,
        )
    fl = client.get(f"/api/projects/{p}/flow")
    json.dump(fl.json(), open(os.environ["OUT"] + ".flow", "w"), default=str)
    dump("flow", fl.text, 1500)
