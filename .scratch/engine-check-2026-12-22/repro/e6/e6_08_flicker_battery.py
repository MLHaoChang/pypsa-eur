# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: CC0-1.0
"""E6-08: the flicker row credits the battery's MW even when no energy is left for smoothing."""
import logging, pathlib, tempfile, warnings
warnings.filterwarnings("ignore"); logging.disable(logging.WARNING)
import numpy as np
from tests.test_grid_readiness import _project
from services.adequacy.grid_readiness import grid_readiness
from services.adequacy import smoothing as S
import json
for hours in (0.1, 4.0):
    d, n = _project(pathlib.Path(tempfile.mkdtemp()), "eh_datacenter", {})
    b = "bess_new"
    n.storage_units.at[b, "p_nom_extendable"] = False; n.storage_units.at[b, "p_nom"] = 40.0
    n.storage_units["max_hours"] = hours            # every battery and UPS: hours of storage
    n.buses.loc[n.buses.eh_poc.astype(bool), "eh_sk_mva"] = 1000.0
    r = {x["id"]: x for x in grid_readiness(d, n, "eu_rfg_dcc_ce")["rows"]}
    raw = json.loads((d/"island_config.json").read_text()); env = json.loads((d/"eh_template.json").read_text())["dc_load"]["envelope"]
    res = S._reserve(n, raw, 2030); ph = S.smoothing_screen(n, raw, env, ramp_limit_mw_per_min=4, oscillation_limit_pct=1, connection_mw=40)["phases"][-1]
    print(f"storage {hours} h: left for smoothing {res['mw']:.0f} MW, {res['mwh']:.3f} MWh; smoothing screen covers step {ph.get('covered_battery_mw',0)+ph.get('covered_ups_mw',0):.2f} of {ph['step_mw']:.1f} MW,"
          f" oscillation {ph.get('oscillation_covered_mw',0):.2f} of {ph.get('amplitude_mw',0):.1f}; {ph['verdict']}")
    f = r["flicker"]; e = f["flicker"].get("envelope", {})
    step = ph["step_mw"] - ph.get("covered_battery_mw",0) - ph.get("covered_ups_mw",0) + ph.get("amplitude_mw",0) - ph.get("oscillation_covered_mw",0)
    sw = ph["step_mw"] + ph["amplitude_mw"]; psi = np.arctan(4)
    mva = np.cos(psi)*step + np.sin(psi)*0.1*sw
    pst = lambda m: (10*60*2.3*(100*m/1000)**3.2/600)**(1/3.2)
    print("  flicker row:", f["project_value"], f["verdict"], "limit", f["limit"], "envelope", {k: round(float(v), 3) for k, v in e.items() if k != "unit"}, "| by hand with the screen's coverage: residual %.1f MW, Pst %.3f" % (step, pst(mva)))
    for k in ("ramp_rate", "oscillation", "rapid_voltage_change"): print("   ", k, r[k]["project_value"], r[k]["verdict"], "after:", (r[k].get("after_battery") or {}).get("value"), (r[k].get("after_battery") or {}).get("verdict"), "limit", r[k]["limit"])
