# ruff: noqa  (audit repro script, run by hand)
from h import *


def test_m(client):
    p = make(client, "eh_microgrid")["name"]
    s = study(client)
    for i in range(3):
        rv = client.get("/api/results/eh_review").json()
        fs = [(f["id"], f["severity"], len(f["actions"])) for f in rv["findings"]]
        st = [
            x["stage"]
            for x in s["report"]["pipeline"]["stages"]
            if x["status"] == "run"
        ]
        print(f">> run {i}: stages run={st}\n>> run {i}: findings={fs}")
        f = next(f for f in rv["findings"] if f["id"] == "certification_fail")
        print(
            f">> run {i}: offered action={f['actions'][0]['args']} effect={f['actions'][0]['effect']!r}"
        )
        if i == 2:
            break
        s = study(client, f["actions"][0]["args"])
