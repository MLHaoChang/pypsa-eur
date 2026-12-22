# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: CC0-1.0
"""E6 part 2: readiness rows against hand calculations. PYTHONPATH = pypsa-gui/backend and the repo root; run from pypsa-gui/backend."""
import json, logging, math, pathlib, tempfile, warnings
warnings.filterwarnings("ignore"); logging.disable(logging.WARNING)
import numpy as np
from tests.test_grid_readiness import _project, TIDS
from services.adequacy.grid_readiness import grid_readiness
PROF = "generic_assumed"
def show(k, r, hand): print(f"  {k:32s} engine {r['project_value']} {r['verdict']:7s} limit {r['limit']} | hand {hand}")
for tid in TIDS:
    d, n = _project(pathlib.Path(tempfile.mkdtemp()), tid)
    c = grid_readiness(d, n, PROF); r = {x["id"]: x for x in c["rows"]}
    v = [x["verdict"] for x in c["rows"]]
    hand = {k: v.count(k) for k in ("pass", "warn", "fail", "unknown")}
    print("==", tid, "summary", c["summary"], "| own count", hand, "excluded", len(c["excluded"]))
    m = json.loads((d / "eh_template.json").read_text()); env = (m.get("dc_load") or {}).get("envelope")
    poc = n.buses.index[n.buses.eh_poc.fillna(False).astype(bool)]
    sk = float(n.buses.at[poc[0], "eh_sk_mva"]) if len(poc) else math.nan
    if "scr" in r:
        g = n.generators; ibr = g[g.carrier.str.lower().isin(["solar","pv","wind","onwind","solar pv","offwind"])]
        mw = float(ibr.p_nom.sum() + n.storage_units.p_nom.sum()); show("scr", r["scr"], f"Sk {sk:g} / inverter MW {mw:g} = {sk/mw if mw else math.nan:.4g}; at pf 0.95 MVA {sk/(mw/.95) if mw else math.nan:.4g}"); print("     ", r["scr"]["note"][:260])
    if "rapid_voltage_change_infrequent" in r: show("rvc infrequent", r["rapid_voltage_change_infrequent"], "-")
    if env and "ramp_rate" in r:
        e = env["max"]; print("   envelope", {k: e[k] for k in e})
        T, a = e["oscillation_period_s"], e["oscillation_amplitude_mw"]
        show("ramp", r["ramp_rate"], f"osc slope 2pi A/T*60 = {2*math.pi*a/T*60:.4g} MW/min; swing {e['swing_mw']}")
        mw = float(n.links.at[r["ramp_rate"]["target"].get("entity"), "p_nom"]) if r["ramp_rate"]["target"].get("entity") in n.links.index else 40
        show("oscillation", r["oscillation"], f"{200*a/mw:.4f} at {1/T:.3g} Hz")
        P, Q = e["swing_mw"], e["swing_mw"]*e.get("tan_phi_swing", 0.1); psi = math.atan(4)
        show("rapid voltage change", r["rapid_voltage_change"], f"form {100*(math.cos(psi)*P+math.sin(psi)*Q)/sk:.4f}, bound {100*math.hypot(P,Q)/sk:.4f}")
    for k in r:
        if k.startswith("energization_peak"): show(k, r[k], ""); print("     ", r[k]["note"][:420])

print("\n#### data centre with its load profile")
from services.dc_load_profile import training_utilisation, workload
from models.flex_archetypes import DataCentreLoadSpec
for tid, sk_new in (("eh_datacenter", None), ("eh_datacenter", 1500.0), ("eh_datacenter_staged", None)):
    d, n = _project(pathlib.Path(tempfile.mkdtemp()), tid, {})
    if sk_new: n.buses.loc[n.buses.eh_poc.astype(bool), "eh_sk_mva"] = sk_new
    c = grid_readiness(d, n, PROF); r = {x["id"]: x for x in c["rows"]}; meta = json.loads((d/"eh_template.json").read_text())
    env = meta["dc_load"]["envelope"]; e = env["max"]; sk = float(n.buses.loc[n.buses.eh_poc.astype(bool), "eh_sk_mva"].iloc[0])
    print("==", tid, "Sk", sk, "summary", c["summary"]); print("  envelope", {k: v for k, v in e.items()})
    T, a, s = e["oscillation_period_s"], e["oscillation_amplitude_mw"], e["swing_mw"]; mw = float(n.links.p_nom["grid_import"])
    show("ramp", r["ramp_rate"], f"oscillation slope {2*math.pi*a/T*60:.1f}, step/ramp time {s/e.get('ramp_time_s', math.nan)*60 if e.get('ramp_time_s') else 'n/a'}")
    show("oscillation", r["oscillation"], f"{200*a/mw:.4f} % at {1/T:.3g} Hz (connection {mw:g})")
    P, Q = s, s*e.get("tan_phi_swing", 0.1); psi = math.atan(4)
    show("rapid voltage change", r["rapid_voltage_change"], f"form {100*(math.cos(psi)*P+math.sin(psi)*Q)/sk:.4f}, bound {100*math.hypot(P,Q)/sk:.4f}")
    for k in ("ramp_rate", "oscillation", "rapid_voltage_change"): print("   after", k, {x: (r[k].get("after_battery") or {}).get(x) for x in ("value", "verdict", "note")})
    spec = DataCentreLoadSpec.model_validate(meta["dc_load"].get("spec") or meta["dc_load"]); w = workload(spec)
    for k in r:
        if k.startswith("energization_peak"):
            show(k, r[k], f"in-hour step IT {[p.it_mw for p in spec.phases]} x ({w.full_share}-{training_utilisation(w):.4g}) x PUE {spec.pue_at_design}"); print("     ", r[k]["note"][-200:])
    # peak by hand: each hour load - import*eff - firm gensets
    L = n.loads_t.p_set.reindex(columns=n.loads.index).fillna(n.loads.p_set).sum(axis=1); print("   hand load peak MW", L.groupby(level=0).max().to_dict() if L.index.nlevels > 1 else L.max(), "eff", n.links.efficiency["grid_import"])

print("\n#### motor start and unbalance, one 5 MW pump, 2 MVA single-phase at Sk 250")
def add(n, name, kw, method, share, mva):
    n.add("Link", name, bus0="dc_mv", bus1="it_bus", p_nom=1.0)
    for c, v in (("eh_process", True), ("rated_mva", mva), ("harmonic_source", "linear"), ("motor_kw", kw), ("start_method", method), ("single_phase_share", share)):
        if c not in n.links: n.links[c] = None
        n.links[c] = n.links[c].astype(object); n.links.at[name, c] = v
for method, mult, pf in (("dol", 6, .30), ("soft", 3, .35), ("vfd", 1, .95)):
    for prof in ("generic_assumed", "eu_rfg_dcc_ce"):
        d, n = _project(pathlib.Path(tempfile.mkdtemp()), "eh_datacenter"); add(n, "pump", 5000.0, method, 0.4, 5.0)
        r = {x["id"]: x for x in grid_readiness(d, n, prof)["rows"]}; m = r["motor_start:pump"]; ms = m["motor_start"]
        q = mult*5.0/.85*math.sqrt(1-pf*pf); print(" ", prof, method, "engine", m["project_value"], m["verdict"], m["limit"], "| hand Q", round(q, 3), "Qgfm", ms["q_gfm_mvar"], "dU without gfm %.4f, with %.4f" % (100*q/(250/1.1), 100*max(0, q-ms["q_gfm_mvar"])/(250/1.1)))
        u = r["voltage_unbalance"]; print("     unbalance engine", u["project_value"], u["verdict"], u["limit"], "| hand %.4f" % (100*.4*5/(250/1.1)))

print("\n#### unbalance and the infrequent voltage change, on a profile that sets both limits (2 % and 5 %)")
from services.adequacy import grid_readiness as G
base = G._load_profile
def patched(pid, dirs):
    p, e = base(pid, dirs); return {**p, "unbalance_limit_pct": {"value": 2.0, "clause": "test", "source": "code"}, "rvc_limit_infrequent_pct": {"value": 5.0, "clause": "test", "source": "code"}}, e
G._load_profile = patched
for share, mva in ((.4, 5.0), (.95, 5.0)):
    d, n = _project(pathlib.Path(tempfile.mkdtemp()), "eh_datacenter"); add(n, "pump", 5000.0, "vfd", share, mva)
    r = {x["id"]: x for x in grid_readiness(d, n, PROF)["rows"]}
    show("unbalance", r["voltage_unbalance"], f"{100*share*mva/(250/1.1):.4f}"); show("rvc infrequent", r["rapid_voltage_change_infrequent"], f"{100*40/250}")
