# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: CC0-1.0
"""E6-09, E6-10, E6-11 and the hand-off of every bought line. Usage: e6_09_10_11_schedule.py <out of e6_p2_runs.py>"""
import copy, logging, math, pathlib, shutil, sys, tempfile, warnings; warnings.filterwarnings("ignore"); logging.disable(logging.WARNING)
import pandas as pd, yaml
from gridspine.drivers import campus_study as cs
from gridspine.templates.campus_assets import load_asset_library, value
from services import campus_electrical_service as ce, equipment_schedule as es
out = pathlib.Path(sys.argv[1]); lib = load_asset_library(None); T = pathlib.Path(tempfile.mkdtemp())
price = {e["id"]: float(value(e.get("capex_eur", e.get("capex_eur_per_km")))) for k in lib.values() if isinstance(k, list) for e in k}

def connections(c, bus, runs=True):
    """By hand from the single-line model: everything joined to the bus, the grid connection at the PCC included."""
    n = sum(bus in (t["hv_bus"], t["lv_bus"]) for t in (c.get("transformers") or {}).values())
    n += sum(int(x.get("parallel", 1)) if runs else 1 for x in (c.get("cables") or {}).values() if bus in (x["from_bus"], x["to_bus"]))
    n += sum(u["bus"] == bus for u in c["units"].values()) + sum(x["bus"] == bus for x in c.get("compensation") or [])
    return n + (bus == c["pcc"]["bus"])

def schedule(run): return pd.DataFrame(es.build(run)["rows"])

print("### every template: bays, schedule | by hand | investment; and what the investment case receives")
for d in sorted(out.iterdir()):
    run = d / "run"
    if not (run / cs.INVESTMENT_CSV).is_file(): continue
    c = yaml.safe_load((run / cs.CAMPUS_YAML).read_text())["campus"]; ci = yaml.safe_load((run / cs.INVESTED_YAML).read_text())["campus"]
    s = schedule(run); inv = pd.read_csv(run / cs.INVESTMENT_CSV); sg = s[s.kind == "switchgear"]; b = inv[inv.kind == "switchgear"].set_index("need").units.to_dict()
    print("==", d.name, "| priced total of the schedule", s.capex_eur.sum())
    for r in sg.itertuples():
        bus = r.asset.split()[0]; h, hi = connections(c, bus), connections(ci, bus)
        print(f"   {bus:9s} schedule {r.quantity} | hand {h} (bought campus {hi}) | bought {b.get('switchgear ' + bus)} | short by {(h - r.quantity) * price.get(r.library_id, math.nan):.0f} EUR")
    dust = {k: value(u["p_mw"]) for k, u in c["units"].items() if u.get("p_mw") and value(u["p_mw"]) < 1e-3}
    if dust: print("   DUST units:", dust)
    shutil.copy(cs.__file__.replace("drivers/campus_study.py", "templates/data/campus_assets.yaml"), run / ce.USED_LIBRARY_FILE)
    a = ce._owner_assets("least_cost", run); got = sum(x["quantity"] * x["parts"][0]["upfront_per_unit"] for x in a)
    first = inv[(inv.status == "chosen") & (inv.action != "renew")]
    print(f"   investment case receives {len(a)} assets, {got:.0f} EUR; table's first purchases {len(first)} rows, {first.capex_eur.sum():.0f} EUR; by hand {sum(price[r.library_id] * r.units * (r.length_km if r.length_km == r.length_km else 1) for r in first.itertuples()):.0f}")
    miss = [k for k, t in (c.get("transformers") or {}).items() if not s.asset.astype(str).str.contains(k).any()]
    if miss: print("   transformers in the single-line model with no row in the schedule:", {k: (value(c["transformers"][k]["sn_mva"]), value(c["transformers"][k]["vn_hv_kv"]), value(c["transformers"][k]["vn_lv_kv"])) for k in miss}, "missing says", es.build(run)["missing"])
    none = [r.asset for r in sg.itertuples() if "switchgear " + r.asset.split()[0] not in b]
    if none: print("   switchgear in the schedule, absent from the investment table and from its unresolved list:", none, "| capex shown", sg[sg.asset.isin(none)].capex_eur.tolist())

def again(name, edit, tag):
    src = out / name; run = T / tag; spec = yaml.safe_load((src / "run" / cs.CAMPUS_YAML).read_text()); edit(spec["campus"])
    cs.prepare_campus(run, spec, src / "network.nc"); cs.rank_campus(run); cs.size_campus(run); cs.rate_campus(run); cs.invest_campus(run)
    return run, schedule(run), pd.read_csv(run / cs.INVESTMENT_CSV)

print("### E6-09 the same hub with the 0 MW battery left out")
def drop(c): [c["units"].pop(k) for k in [k for k, u in c["units"].items() if value(u["p_mw"]) < 1e-3]]
run, s, inv = again("eh_h2_hub_staged", drop, "nodust"); print(s[s.kind == "switchgear"][["asset", "quantity", "capex_eur"]].to_string(), "\n", inv[["need", "units", "capex_eur"]].to_string())

print("### E6-10 / E6-11 the microgrid's hospital feeder: 5 km, three runs")
def feeder(c): x = c["cables"]["HOSPITAL_FEE"]; x["length_km"] = {"value": 5.0, "source": "assumed"}; x["parallel"] = 3
run, s, inv = again("eh_microgrid", feeder, "feeder"); print(s[s.kind.isin(["switchgear", "cable"])][["asset", "rating", "quantity", "library_id", "capex_eur"]].to_string(), "\n", inv[["need", "kind", "units", "capex_eur", "status"]].to_string())
print("### the kinds the investment case knows:", sorted(ce.IC_KIND), "| the schedule prices a harmonic filter at", es._filter_price()[0], "EUR per Mvar")
print("### compensation: the data centre with IT load, cooling and offices at power factor 0.55")
def pf(c):
    for k in ("IT_LOAD", "COOLING", "OFFICES"): c["units"][k]["pf"] = {"value": 0.55, "source": "assumed"}
run, s, inv = again("eh_datacenter", pf, "comp"); print(s[s.kind.isin(["switchgear", "reactive"])][["asset", "location", "rating", "quantity", "library_id", "capex_eur"]].to_string(), "\n", inv[["need", "library_id", "kind", "units", "capex_eur", "status"]].to_string())
