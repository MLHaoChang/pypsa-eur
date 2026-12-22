# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: CC0-1.0
"""E6-04 (critical bus below the IT load), E6-05 (tower water without the chiller's own heat) and hand recomputation
of the hourly profile, PUE, annual energy."""
import logging, math, sys, warnings
warnings.filterwarnings("ignore"); logging.disable(logging.WARNING)
import numpy as np
sys.path.insert(0, "project_templates")
import eh_templates as T
from services import dc_cooling_plant as P

def temp(s, t):   # by hand: 10 C mean, 9 K seasonal (day 200), 5 K diurnal (15:00)
    return (s.ambient_annual_mean_c + s.ambient_seasonal_amplitude_k*math.cos(2*math.pi*(t.dayofyear-200)/365)
            + s.ambient_diurnal_amplitude_k*math.cos(2*math.pi*(t.hour-15)/24))

print("cooling off: IT MW x utilisation against it_load")
for pue in (1.3, 1.2, 1.1):
    s = T.dc_load_spec("eh_datacenter", {"pue_at_design": pue})
    n = T.build_eh_datacenter(load_spec=s)
    it_mw = s.phases[0].it_mw
    u = [0.30 if t.hour == 3 else 0.95 - 0.65*60/1800 for t in n.snapshots]
    hand_it = np.array([it_mw*x for x in u])
    fac = np.array([i*(pue + .02*max(0, temp(s, t)-20)) for i, t in zip(hand_it, n.snapshots)])
    e = n.loads_t.p_set
    got = (e.it_load+e.cooling).to_numpy()
    print(f" PUE {pue}: facility max diff {abs(got-fac).max():.1e} MW; it_load peak {e.it_load.max():.2f} MW, IT drawn"
          f" {hand_it.max():.2f}, with 3 % losses {1.03*hand_it.max():.2f}; lowest ratio {(e.it_load/hand_it).min():.3f};"
          f" cooling {e.cooling.max():.2f}, all overhead {(fac-1.03*hand_it).max():.2f}")

print("evaporative plant")
s = T.dc_load_spec("eh_datacenter", {"cooling": {"type": "evaporative"}})
n = T.build_eh_datacenter(load_spec=s)
o = P.outputs(n)["periods"]["ALL"]; pl = s.cooling
w = n.snapshot_weightings.generators
Q = El = rej = IT = 0.0
for t, h in zip(n.snapshots, w):
    it = s.phases[0].it_mw*(0.30 if t.hour == 3 else 0.95-0.65/30); q = 1.03*it
    tr = temp(s, t) - pl.wet_bulb_depression_k
    free = tr <= pl.free_cooling_below_c
    c = max(pl.cop_min, pl.cop_design - pl.cop_slope_per_k*max(0, tr-pl.cop_design_temp_c))
    el = q*pl.free_cooling_fan_mw_e_per_mw_th if free else q/c
    IT += h*it; Q += h*q; El += h*el; rej += h*(q if free else q+el)
print(f" PUE engine {o['pue']:.5f} hand {(Q+El)/IT:.5f}; COP {pl.cop_design}; water engine {o['water_m3']:.0f} m3,"
      f" IT heat only {Q*pl.water_l_per_mwh_th/1e3:.0f}, tower heat with the compressor's {rej*pl.water_l_per_mwh_th/1e3:.0f};"
      f" cost {o['water_cost_eur']:.0f}; WUE {o['wue_l_per_kwh']:.3f} against {rej*pl.water_l_per_mwh_th/1e3/IT:.3f}")
