# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
# Copy into pypsa-gui/backend/tests/ to run; SURV_OUT names the result file.
import json, math, io, os
import numpy as np, pandas as pd, pypsa, pytest
from services.asset_schema import catalogue as C, ranges
from services.pypsa_service import PyPSAService as S

OUT = os.environ.get("SURV_OUT", "/tmp/surv.json")
ROUTE = {
    "Bus": "buses",
    "Line": "lines",
    "Link": "links",
    "Generator": "generators",
    "StorageUnit": "storage_units",
    "Store": "stores",
    "Load": "loads",
    "Transformer": "transformers",
    "ShuntImpedance": "shunt_impedances",
    "Carrier": "carriers",
    "GlobalConstraint": "global_constraints",
}
NAME = {
    "Bus": "mv",
    "Line": "cable",
    "Link": "conv",
    "Generator": "gen",
    "StorageUnit": "bess",
    "Store": "tank",
    "Load": "site",
    "Transformer": "tr",
    "ShuntImpedance": "cap",
    "Carrier": "diesel",
}


def net():
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=6, freq="h"))
    for c in ("AC", "diesel", "H2", "battery"):
        n.add("Carrier", c)
    for b, v, c, x in (
        ("hv", 110, "AC", 7.0),
        ("mv", 20, "AC", 7.1),
        ("far", 20, "AC", 7.2),
        ("h2", 1, "H2", 7.3),
    ):
        n.add("Bus", b, v_nom=v, carrier=c, x=x, y=50.0)
    n.add(
        "Generator",
        "grid",
        bus="hv",
        p_nom=500,
        marginal_cost=60,
        carrier="AC",
        control="Slack",
    )
    n.add(
        "Generator",
        "gen",
        bus="mv",
        p_nom=20,
        marginal_cost=90,
        carrier="diesel",
        committable=True,
    )
    n.add("Transformer", "tr", bus0="hv", bus1="mv", s_nom=100, x=0.1, r=0.005)
    n.add("Line", "cable", bus0="mv", bus1="far", s_nom=60, x=0.5, r=0.2, length=3.0)
    n.add("Link", "conv", bus0="mv", bus1="h2", p_nom=20, efficiency=0.7, carrier="H2")
    n.add("Store", "tank", bus="h2", e_nom=100, carrier="H2")
    n.add("StorageUnit", "bess", bus="far", p_nom=10, max_hours=4, carrier="battery")
    n.add("Load", "site", bus="far", p_set=[20, 22, 25, 30, 28, 21], carrier="AC")
    n.add("Load", "h2load", bus="h2", p_set=2.0)
    n.add("ShuntImpedance", "cap", bus="mv", b=0.001)
    return n


def cur(n, c, k):
    df = n.components[c].static if hasattr(n, "components") else n.df(c)
    return df.at[NAME[c], k] if k in df.columns and NAME[c] in df.index else "MISSING"


def same(a, b):
    if isinstance(a, str) or isinstance(b, str):
        return str(a) == str(b)
    try:
        a, b = float(a), float(b)
        return (
            (math.isnan(a) and math.isnan(b))
            or a == b
            or abs(a - b) <= 1e-9 * max(1, abs(a))
        )
    except (TypeError, ValueError):
        return a == b


def pick(e, v):
    k = e["kind"]
    if k == "bool":
        return not bool(v) if not isinstance(v, str) else True
    if k in ("enum", "select"):
        o = [x for x in e["options"] if x and str(x) != str(v)]
        return o[0] if o else None
    if k in ("text",):
        return "typed text"
    if k in ("bus", "carrier"):
        return None
    r = e.get("range") or {}
    lo = r.get("min")
    hi = r.get("max")
    try:
        f = float(v)
    except (TypeError, ValueError):
        f = math.nan
    for x in ([f * 1.03, f * 0.97] if math.isfinite(f) and f else []) + [
        0.93,
        1.07,
        2.3,
        7.0,
        31.0,
    ]:
        if k == "int":
            x = int(round(x)) or 3
        if (
            (lo is None or x >= lo)
            and (hi is None or x <= hi)
            and (not math.isfinite(f) or x != f)
        ):
            return x


def test_survive(
    client, session_ctx, install_network, project_storage_dir, monkeypatch
):
    global N
    N = lambda: session_ctx(client).network
    install_network(net(), name="orig")
    r = client.post("/api/projects/orig", params={"force": True, "rebind": True})
    assert r.status_code == 200, r.text
    res = {"refused": [], "not_stored": [], "skipped": [], "steps": {}}
    typed = {}
    for e in (C._entry_dict(x) for x in C.entries()):
        c, k = e["scope"], e["model_name"]
        if c not in ROUTE or c not in NAME:
            continue
        if (
            e["derived"]
            or e["required"]
            or k in ("name", "bus", "bus0", "bus1", "bus2", "bus3", "carrier", "x", "y")
            and c != "Line"
            and c != "Transformer"
            or k in ("bus0", "bus1", "name")
        ):
            res["skipped"].append([c, k, "id/derived"])
            continue
        n = N()
        v = pick(e, cur(n, c, k))
        if v is None:
            res["skipped"].append([c, k, e["kind"]])
            continue
        r = client.put(
            f"/api/network/{ROUTE[c]}/{NAME[c]}",
            json={
                "name": NAME[c],
                **{
                    p: str(cur(n, c, p))
                    for p in ("bus", "bus0", "bus1")
                    if cur(n, c, p) != "MISSING"
                },
                k: v,
            },
        )
        if r.status_code >= 300:
            res["refused"].append([c, k, v, r.text[:140]])
            continue
        got = cur(N(), c, k)
        if not same(got, v):
            res["not_stored"].append([c, k, v, str(got)])
            continue
        typed[(c, k)] = v

    def check(step, n=None):
        n = n or N()
        bad = [
            [c, k, v, str(cur(n, c, k))]
            for (c, k), v in typed.items()
            if not same(cur(n, c, k), v)
        ]
        res["steps"][step] = bad
        json.dump({**res, "typed": len(typed)}, open(OUT, "w"), indent=0, default=str)

    check("after all typed")
    r = client.post("/api/projects/orig", params={"force": True})
    assert r.status_code == 200, r.text
    r = client.post("/api/projects/orig/snapshots", json={"label": "s1"})
    sid = r.json().get("id")
    res["snap"] = r.status_code
    ex = {f: client.get(f"/api/io/export/{f}") for f in ("netcdf", "csv", "excel")}
    res["export"] = {f: x.status_code for f, x in ex.items()}
    bun = client.get("/api/projects/orig/bundle")
    res["bundle"] = bun.status_code
    r = client.post("/api/projects/orig/scenarios", params={}, json={"name": "scen"})
    res["scen"] = [r.status_code, r.text[:100]]
    r = client.post("/api/projects/copy", params={"force": True, "rebind": True})
    res["saveas"] = [r.status_code, r.text[:80]]
    check("save as (memory)")
    for p in ("copy", "scen"):
        f = project_storage_dir(p) / "network.nc"
        if f.exists():
            check(p + " on disk", pypsa.Network(str(f)))
    r = client.post(
        "/api/projects/import_bundle",
        params={"name": "imp"},
        files={"file": ("b.zip", bun.content)},
    )
    res["imp"] = [r.status_code, r.text[:100]]
    if r.status_code < 300:
        check(
            "bundle import",
            pypsa.Network(str(project_storage_dir("imp") / "network.nc")),
        )
    import time

    for mode in ("lopf", "unit commitment and flow"):
        client.post("/api/projects/orig/activate") if False else None
        cfg = client.get("/api/simulation/solver_config").json()
        r = client.post("/api/simulation/run")
        res["run " + mode] = [r.status_code, r.text[:300]]
        for _ in range(240):
            st = client.get("/api/simulation/status").json()
            if st.get("status") not in ("running", "queued", "starting"):
                break
            time.sleep(0.5)
        res["ran " + mode] = [
            str(st.get("status")),
            str(st.get("condition")),
            str(st.get("error"))[:200],
        ]
        check("solve " + mode)
        break
    r = client.post(f"/api/projects/orig/snapshots/{sid}/restore")
    res["restore"] = [r.status_code, r.text[:120]]
    if r.status_code < 300:
        check(
            "snapshot restore",
            pypsa.Network(str(project_storage_dir("orig") / "network.nc")),
        )
    for f, x in ex.items():
        if x.status_code != 200:
            continue
        ext = {"netcdf": "nc", "csv": "zip", "excel": "xlsx"}[f]
        base = "/api/io"
        r = client.post(f"{base}/import/{f}", files={"file": (f"n.{ext}", x.content)})
        res["import_" + f] = [r.status_code, r.text[:160]]
        if r.status_code < 300:
            check("import " + f)
    json.dump(
        {**res, "typed": len(typed), "keys": [list(k) for k in typed]},
        open(OUT, "w"),
        indent=0,
        default=str,
    )


def test_solve(client, session_ctx, install_network, project_storage_dir):
    import time

    global N
    N = lambda: session_ctx(client).network
    n = net()
    if os.environ.get("NOH2"):
        for c, x in (
            ("Link", "conv"),
            ("Store", "tank"),
            ("Load", "h2load"),
            ("Bus", "h2"),
        ):
            n.remove(c, x)
    install_network(n, name="orig")
    client.post("/api/projects/orig", params={"force": True, "rebind": True})
    SKIP = set(json.loads(os.environ.get("SKIP", "[]")))
    typed = {}
    res = {}
    for e in (C._entry_dict(x) for x in C.entries()):
        c, k = e["scope"], e["model_name"]
        if (
            c not in NAME
            or NAME[c] not in N().components[c].static.index
            or e["derived"]
            or e["required"]
            or k
            in (
                "name",
                "bus",
                "bus0",
                "bus1",
                "bus2",
                "bus3",
                "carrier",
                "x",
                "y",
                "sub_network",
                "type",
            )
            and not (k == "x" and c in ("Line", "Transformer"))
        ):
            continue
        if (
            f"{c}.{k}" in SKIP
            or k.startswith("inv_")
            or e["group"] in ("investment",)
            or k in ("e_cyclic_per_period",)
        ):
            continue
        v = pick(e, cur(N(), c, k))
        try:
            f = float(cur(N(), c, k))
        except Exception:
            f = None
        if (
            e["kind"] in ("number", "int")
            and f in (0.0, 1.0)
            and not k.startswith(("eh_", "q_", "b", "g", "v_", "r"))
        ):
            v = f if f else None
        if v is None:
            continue
        r = client.put(
            f"/api/network/{ROUTE[c]}/{NAME[c]}",
            json={
                "name": NAME[c],
                **{
                    p: str(cur(N(), c, p))
                    for p in ("bus", "bus0", "bus1")
                    if cur(N(), c, p) != "MISSING"
                },
                k: v,
            },
        )
        if r.status_code < 300 and same(cur(N(), c, k), v):
            typed[(c, k)] = v
    before = {c: N().components[c].static.copy() for c in NAME}
    pn = {
        (c, a): t.copy()
        for c in ("Load", "Generator")
        for a, t in N().components[c].dynamic.items()
        if len(t.columns)
    }
    cfg = client.get("/api/simulation/solver_config").json()
    cfg.update(json.loads(os.environ.get("CFG", "{}")))
    r = client.put("/api/simulation/solver_config", json=cfg)
    res["cfg"] = [r.status_code, r.text[:200]]
    client.post("/api/simulation/run")
    for _ in range(300):
        st = client.get("/api/simulation/status").json()
        if st.get("status") not in ("running", "queued", "starting"):
            break
        time.sleep(0.3)
    res["status"] = {
        k: str(v)[:600]
        for k, v in st.items()
        if k in ("status", "condition", "error", "ac_pf_error", "objective", "message")
    }
    res["log"] = str(st.get("log", ""))[-1500:]
    after = N()
    bad = []
    for c in NAME:
        a = after.components[c].static
        for col in before[c].columns:
            for nm in before[c].index:
                if (
                    nm not in a.index
                    or col not in a.columns
                    or not same(before[c].at[nm, col], a.at[nm, col])
                ):
                    bad.append(
                        [
                            c,
                            nm,
                            col,
                            str(before[c].at[nm, col]),
                            str(a.at[nm, col])
                            if nm in a.index and col in a.columns
                            else "GONE",
                            (c, col) in typed,
                        ]
                    )
    for (c, at), t in pn.items():
        x = after.components[c].dynamic[at]
        for col in t:
            if col not in x or not np.allclose(x[col], t[col]):
                bad.append([c, col, at, "series changed"])
    json.dump(
        {
            "typed": len(typed),
            "res": res,
            "bad": bad,
            "names": [f"{a}.{b}={v}" for (a, b), v in typed.items()],
        },
        open(OUT + ".solve", "w"),
        indent=1,
        default=str,
    )


def test_settings(client, session_ctx, install_network, project_storage_dir):
    install_network(net(), name="orig")
    client.post("/api/projects/orig", params={"force": True, "rebind": True})
    res = {"refused": [], "not_stored": [], "steps": {}}
    base = client.get("/api/simulation/solver_config").json()
    typed = {}
    for k, v in base.items():
        cand = []
        if isinstance(v, bool):
            cand = [not v]
        elif isinstance(v, (int, float)):
            cand = [v * 1.1 if v else 0.05, v + 1, 3, 2]
        elif v is None:
            cand = [0.05, 3, "typed", {"a": 1}, [1]]
        elif isinstance(v, str):
            cand = ["typed text"]
        ok = False
        for x in cand:
            r = client.put(
                "/api/simulation/solver_config",
                json={**client.get("/api/simulation/solver_config").json(), k: x},
            )
            if (
                r.status_code < 300
                and client.get("/api/simulation/solver_config").json().get(k) == x
            ):
                typed[k] = x
                ok = True
                break
        if not ok:
            res["refused"].append(
                [k, str(v)[:40], r.text[:130] if cand else "no candidate"]
            )
    now = client.get("/api/simulation/solver_config").json()
    typed = {k: v for k, v in typed.items() if now.get(k) == v}
    res["typed"] = sorted(typed)

    def cmp(step):
        g = client.get("/api/simulation/solver_config").json()
        res["steps"][step] = [
            [k, v, g.get(k, "GONE")] for k, v in typed.items() if g.get(k) != v
        ]

    def act(name):
        i = client.get("/api/projects/" + name).json() if False else None
        l = client.get("/api/projects/").json()
        l = l if isinstance(l, list) else l.get("projects", [])
        pid = ([p["id"] for p in l if p["name"] == name] or [None])[0]
        res.setdefault("list", str(l)[:300])
        r = client.post(f"/api/projects/{pid}/activate")
        return r.status_code

    client.post("/api/projects/orig", params={"force": True})
    bun = client.get("/api/projects/orig/bundle")
    client.post("/api/projects/orig/scenarios", json={"name": "scen"})
    sn = client.post("/api/projects/orig/snapshots", json={"label": "s"})
    res["snap"] = [sn.status_code, sn.text[:150]]
    sid = sn.json().get("id")
    client.post("/api/projects/copy", params={"force": True, "rebind": True})
    cmp("save as")
    client.post(
        "/api/projects/import_bundle",
        params={"name": "imp"},
        files={"file": ("b.zip", bun.content)},
    )
    for p in ("scen", "imp", "orig", "copy"):
        res["act " + p] = act(p)
        cmp("opened " + p)
    act("orig")
    client.put("/api/simulation/solver_config", json=base)
    client.post("/api/projects/orig", params={"force": True})
    r = client.post(f"/api/projects/orig/snapshots/{sid}/restore")
    res["restore"] = r.status_code
    cmp("restored")
    json.dump(res, open(OUT + ".set", "w"), indent=0, default=str)
