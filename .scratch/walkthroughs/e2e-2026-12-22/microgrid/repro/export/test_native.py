# ruff: noqa  (audit repro script, run by hand)
import sys
import os

sys.path.insert(0, os.path.dirname(__file__))
import zipfile

import pandas as pd
from common import *


def test_x(client):
    make(client, "eh_microgrid")
    solve(client)
    d = client.get("/api/network/loads").json()
    g = [
        x
        for x in client.get("/api/network/generators").json()
        if x["name"] == "diesel_1"
    ][0]
    print(
        "edit",
        client.put(
            "/api/network/generators/diesel_1", json={**g, "p_nom": 0.5}
        ).status_code,
    )
    print("results route after edit", client.get("/api/results/generators").status_code)
    z = zipfile.ZipFile(io.BytesIO(client.get("/api/io/export/csv").content))
    s = pd.read_csv(z.open("generators.csv"), index_col=0)
    p = pd.read_csv(z.open("generators-p.csv"), index_col=0)
    print(
        "NATIVE p_nom",
        s.p_nom["diesel_1"],
        "p_nom_opt",
        s.p_nom_opt["diesel_1"],
        "max dispatch",
        p["diesel_1"].max(),
    )
    print(z.read("meta.json").decode()[:1500])
    print(z.read("network.csv").decode()[:500])
