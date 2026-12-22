# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: CC0-1.0
"""E6 part 2: P-V nose, Q-V margin, switchgear and cable ratings by hand. Usage: e6_p2_vs_ratings.py <out of e6_p2_runs.py>"""
import cmath, math, pathlib, sys, warnings; warnings.filterwarnings("ignore")
import pandas as pd, yaml
from gridspine.drivers import campus_study as cs
from gridspine.templates.campus_assets import load_asset_library, value
lib = load_asset_library(None); PK = 2.5; R10 = (16, 20, 25, 31.5, 40, 50, 63, 80)
for d in sorted(pathlib.Path(sys.argv[1]).iterdir()):
    run = d / "run"
    if not (run / cs.CABLE_RATING_CSV).is_file(): continue
    print("==", d.name)
    try: cs.voltage_stability_campus(run)
    except Exception as e: print("  no voltage stability:", str(e)[:150])
    else:
        for r in pd.read_csv(run / cs.VOLTAGE_STABILITY_CSV).itertuples():
            z = r.c * r.vn_kv**2 / r.sk_min_mva; x = z / math.hypot(1, r.rx_min); rr = r.rx_min * x; E = r.e_pu * r.vn_kv
            t = math.tan(math.acos(r.pf)); s = math.sqrt(1 - r.pf**2)
            nose = E**2 * r.pf / (2 * (z + rr * r.pf + x * s))
            # Q-V: at voltage V the source delivers P-jQ into the load bus; Q injected by the device = Q_load - Q_received(V), minimum over V
            best = 9e9; Z = complex(rr, x); th = cmath.phase(Z); P = r.planned_mw
            for k in range(300, 1300):
                V = k / 1000 * r.vn_kv; a = (P + V * V * math.cos(th) / z) * z / (E * V)     # P = EV/z cos(th-dl) - V2/z cos th
                if abs(a) > 1: continue
                q = E * V / z * math.sin(math.acos(a)) - V * V / z * math.sin(th)
                best = min(best, P * t - q)
            print(f"  VS {r.period}: planned {P:.3f} pf {r.pf:.4f} E {r.e_pu:.4f} engine nose {r.nose_mw:.2f} margin {r.margin_pct:.2f}% Qmargin {r.q_margin_mvar:.2f} | hand nose {nose:.2f} margin {100*(nose/P-1):.2f}% Qmargin {-best:.2f}")
    sc = pd.read_csv(run / cs.SHORT_CIRCUIT_CSV); sg = pd.read_csv(run / cs.SWITCHGEAR_RATING_CSV)
    for r in sg.itertuples():
        need = 0; ipn = 0
        for q in sc[sc.bus == r.bus].itertuples():
            k = q.ip_max_ka / math.sqrt(2) / q.ikss_max_ka; L = math.log(k - 1); m = (math.exp(4*50*L) - 1) / (2*50*L)
            need = max(need, q.ikss_max_ka * math.sqrt(m + 1)); ipn = max(ipn, q.ip_max_ka)
        opts = sorted((float(value(e["ik_rated_ka"])), float(value(e["capex_eur"]))) for e in lib["switchgear"] if float(value(e["vn_kv"])) == r.vn_kv) or [(a, math.nan) for a in R10]
        ch = next((o for o in opts if o[0] >= 1.2 * need and PK * o[0] >= 1.2 * ipn), None)
        print(f"  SG {r.bus} engine {r.chosen_ka} kA {r.capex_eur} | hand Ith {need:.2f} ip {ipn:.1f} -> {ch}")
    for r in pd.read_csv(run / cs.CABLE_RATING_CSV).itertuples():
        print("  CABLE", r.cable, r.design_i_ka, r.length_km, "engine", r.chosen_id, r.runs, f"vd {r.vd_pct:.5f} util {r.utilisation:.3f} smin {r.s_min_mm2:.1f} capex {r.capex_eur}")
        for e in lib["cables"]:
            if float(value(e["vn_kv"])) != r.vn_kv: continue
            for n in (1, 2, 3):
                S = float(value(e["cross_section_mm2"])); I = float(value(e["max_i_ka"])); R = float(value(e["r_ohm_per_km"])); X = float(value(e["x_ohm_per_km"]))
                am = r.design_i_ka * 1.2 / (n * I * .8); sm = r.ith_ka * 1e3 / 94
                vd = 173.205 * r.design_i_ka * r.length_km * (R * .95 + X * math.sqrt(1 - .95**2)) / (n * r.vn_kv)
                if am <= 1 and sm <= S and vd <= 3: print(f"     hand passes {e['id']} x{n}: amp {am:.3f} vd {vd:.5f} (R as written) smin {sm:.1f}/{S:g} cost {n*float(value(e['capex_eur_per_km']))*r.length_km:.0f}", "r_basis" in e)
    lt = pd.read_csv(run / cs.LF_TRAFO_CSV); z = pd.read_csv(run / cs.SIZING_TRAFO_CSV); print(z[["group", "units", "n_minus_1", "max_s_intact_mva", "max_s_n1_mva", "required_unit_mva", "recommended_unit_mva"]].to_string())
    print("  hand max S x 1.2:", {t: round(1.2 * float(b[[c for c in b if c.startswith("s_") and c.endswith("mva")]].max().max()), 3) for t, b in lt.groupby([c for c in lt if c in ("trafo", "name", "transformer")][0])} if len(lt) else "-", list(lt.columns))
