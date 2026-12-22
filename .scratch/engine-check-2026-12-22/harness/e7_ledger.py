# ruff: noqa
"""E7 (b): element by element, the solved network against what each later step holds.
    python e7_ledger.py <network.nc> <dump dir of e7_chain.py>"""
import json, logging, pathlib, sys, warnings
import pypsa, yaml
logging.disable(50); warnings.filterwarnings("ignore")
n, D = pypsa.Network(sys.argv[1]), pathlib.Path(sys.argv[2])
L = lambda k: json.loads((D / f"{k}.json").read_text())["body"]
val = lambda x: x.get("value") if isinstance(x, dict) else x
camp = yaml.safe_load(L("campus")["campus_yaml"])["campus"]
print("pcc", {k: val(v) for k, v in camp["pcc"].items()})
by = {}
for s in ("units", "transformers", "cables"):
    for i, u in (camp.get(s) or {}).items():
        by.setdefault(u.get("pypsa_name"), []).append((s, i, {k: val(u[k]) for k in ("kind", "p_mw", "s_mva", "e_mwh", "pf", "sn_mva", "max_i_ka") if k in u}))
w = n.snapshot_weightings.objective
print(f"{'element':18}{'opt MW':>9}{'MWh/yr':>11}  campus")
for c, t in (("generators", "p"), ("storage_units", "p"), ("stores", "p"), ("links", "p0"), ("loads", "p_set")):
    df = getattr(n, c)
    for x in df.index:
        ts = getattr(n, c + "_t")[t]
        e = float((ts[x] * w).sum()) if x in ts else float("nan")
        opt = df.get("p_nom_opt", df.get("e_nom_opt", df.get("p_set")))
        opt = ts[x].max() if c == "loads" and x in ts else opt[x]
        print(f"{x:18}{opt:9.3f}{e:11.0f}  {by.pop(x, 'NOT IN THE CAMPUS FILE')}")
print("campus only:", by)
