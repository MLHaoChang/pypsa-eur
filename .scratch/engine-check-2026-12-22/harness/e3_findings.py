# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
E3 findings: the engine's number beside an independent one.

Run from the repository root, repository first on the path:
PYTHONPATH=.:pypsa-gui/backend python .scratch/engine-check-2026-12-22/harness/e3_findings.py
"""
import dataclasses
import logging
import math
import pathlib
import tempfile
import warnings

import numpy as np
import pandas as pd

import tests.gridspine.test_campus_bundle as TB
import tests.gridspine.test_frequency_events as FE
import tests.gridspine.test_pack as PK
from gridspine.handoff.test_battery import CHANNELS, battery_json
from gridspine.readback.pack import judge_pack
from gridspine.static import frequency as F

logging.disable(50)
warnings.filterwarnings("ignore")
F0 = 50.0
LIM = {k: {"rocof_hz_per_s": 1.0, "f_min_hz": 47.5, "f_max_hz": 51.5, "qss_band_hz": 1.0}
       for k in ("transition", "steady_island")}                 # the shipped data-centre limits
GEN = F.Unit("G", "genset", 2.0, 10.0, 12.5, p_max=10.0, r=0.04, h=1.5, t_g=0.5, step_mw=5.0, ramp_mw_per_s=2.0)


def euler(dp, pg0, fw=0.0, h=1e-4, t_end=10.0):
    """Own swing equation of GEN (step 5 MW, 2 MW/s) plus an optional fast-response battery of fw MW. Hz."""
    m, k = 2 * 1.5 * 12.5 / F0, 10 / (0.04 * F0)
    df = pm = pw = 0.0
    x = np.zeros(int(t_end / h) + 1)
    for i in range(len(x) - 1):
        t = i * h
        tgt = 0.0 if t < 0.1 else -math.copysign(min(fw, fw / 0.3 * max(0.0, abs(df) - 0.2)), df)
        rate = (pm + pw - dp) / m
        pw += min(max(tgt - pw, -fw / 0.7 * h), fw / 0.7 * h)
        pm = min(pm + h * (-k * df - pm) / 0.5, 5 + 2 * t, 10 - pg0)
        df += h * rate
        x[i + 1] = df
    return x


def moving(x, h, w=0.5):
    n = int(round(w / h))
    y = np.concatenate([np.zeros(n), x])
    return float(np.abs((y[n:] - y[:-n]) / w).max())


def rocof():
    print("e3-01 rate of change: genset 10 MW, fast-response battery 10 MW (preset)")
    r = 10.0
    fw = F.Unit("W", "gfl_fw", 0.0, r, r / 0.95, p_min=-r, p_max=r,
                fw={"k_mw_per_hz": r / 0.3, "deadband_hz": 0.2, "delay_s": 0.1, "ramp_mw_per_s": r / 0.7,
                    "p_limit_mw": r})
    for dp in (3.0, 4.0):
        tr = F.simulate([GEN, fw], F.step(dp), t_end=10.0)
        m = F.metrics(tr)
        print(f"  {dp} MW: engine {abs(m.rocof_window_hz_per_s):.2f} Hz/s, passes {F.judge(m, LIM).ok}; moving 500 ms "
              f"window: engine's own trace {moving(tr.df, 1e-3):.2f}, own simulation {moving(euler(dp, 2.0, r), 1e-4):.2f}")


def study(soc, **kw):
    camp = FE.ups_campus(scenarios=("seamless", "ups_bridged"), **kw)
    _, iu = FE.island_tables(online=(1.0, 1.0))
    iu.loc[iu["unit_id"] == "UPS1", "soc_start_mwh"] = 10.0
    iu = pd.concat([iu, pd.DataFrame({"period": [2030], "hour": [0], "unit_id": ["BESS1"], "soc_start_mwh": [soc],
                                      "online": [1.0], "headroom_up_mw": [20.0], "headroom_down_mw": [20.0],
                                      "p_ups_it_mw": [math.nan]})], ignore_index=True)
    return F.campus_frequency_study(camp, FE.hourly(), [(2030, 0)], island_unit_hourly=iu)


def battery_and_ups():
    print("e3-02 empty battery: load step 3 MW, genset 10 MW at 5 MW, battery 20 MW")
    for soc in (20.0, 0.0):
        st = study(soc, transfers=False)
        e2 = st.events[(st.events["event"] == "E2") & st.events["i_max_pu"].isna()].iloc[0]
        print(f"  {soc:g} MWh stored: engine {abs(e2['rocof_window_hz_per_s']):.2f} Hz/s, lowest {50 + e2['nadir_hz']:.2f}"
              f" Hz, passes {e2['ok']}; bridge rows for the battery {int((st.bridge['kind'] == 'gfm').sum())}")
    x = euler(3.0, 5.0)
    print(f"  genset alone, own simulation: {moving(x, 1e-4):.2f} Hz/s, lowest {50 + x.min():.2f} Hz")
    b = st.bridge[st.bridge["kind"] == "ups"].iloc[0]
    print(f"e3-03 UPS rated 8 MW: engine carries {b['it_mw']:g} MW of IT load for {b['autonomy_s']:g} s, "
          f"passes {b['ok']} (needs {b['needed_s']:g} s)")


def walk_in():
    print("e3-04 UPS walk-in longer than the 20 s run: 12 MW import lost, 11 MW IT on the UPS")
    vsm = F.Unit("B", "gfm_vsm", 0.0, 10.0, 10.5, p_min=-10.0, p_max=10.0, r=0.04, h=4.0, i_max_mw=12.0)
    g = dataclasses.replace(GEN, p0=5.0)
    for w in (15.0, 60.0):
        u = F.Unit("U", "ups", 0.0, 20.0, 20.0, ups={"it_mw": 11.0, "walk_in_s": w, "f_window_hz": 2.0,
                                                    "transfers": True, "e_mwh": 2.0})
        for t_end in (20.0, 120.0):
            tr = F.e1_islanding([g, vsm, u], 12.0, t_end=t_end)
            m = F.metrics(tr)
            print(f"  walk-in {w:g} s, run {t_end:g} s: settles at {50 + m.df_qss_hz:.2f} Hz, "
                  f"passes {F.judge(m, LIM).ok}, IT load back {tr.ups['U'].t_online_s}")
    print("  by hand: genset at its 10 MW, battery (12 - 5) MW / 5 MW/Hz = 1.40 Hz below 50 Hz")


def degov1(dp, droop, k, drafted=True, h=5e-4, t_end=20.0):
    """DEGOV1 (electric-power droop) on GENSAL's H = 1.5 s, own code; dp and power in pu of 12.5 MVA. Hz."""
    t1, t2, t3, t4, t5, t6 = (0.2, 0.1, 0.5, 1.0, 0.1, 0.2) if drafted else (0.01, 0.02, 0.2, 0.25, 0.009, 0.0384)
    w = x1 = x2 = u1 = u2 = y = pe = 0.0
    buf, out = [0.0] * 48, []
    for _ in range(int(t_end / h)):
        out.append(w * F0)
        pe += h * (dp - pe) / 0.1
        e = -(w + droop * pe)
        a = x1 + t3 * x2
        x1, x2 = x1 + h * x2, x2 + h * (e - x1 - t1 * x2) / (t1 * t2)
        z = u2 + t4 / t6 * (u1 - u2)
        u1, u2 = u1 + h * (a - u1) / t5, u2 + h * (u1 - u2) / t6
        y = min(max(y + h * k * z, -0.4), 0.4)
        buf.append(y)
        w += h * (buf.pop(0) - dp) / 3.0
    return np.array(out)


def governor():
    from numpy.polynomial import polynomial as P

    _, b = TB.bundle(pathlib.Path(tempfile.mkdtemp()))
    rec = [ln for ln in next(pathlib.Path(b.path).glob("*.dyr")).read_text().splitlines() if "DEGOV1" in ln][0]
    print("e3-05 drafted governor record:", " ".join(rec.split()))
    num = P.polymul([1, 0.5], [25.0, 25.0])
    den = P.polymul(P.polymul([1, 0.2, 0.02], [0, 1]), P.polymul([1, 0.1], [1, 0.2]))
    num, den = P.polymul(num, [1, -0.012, 0.024**2 / 12]), P.polymul(den, [1, 0.012, 0.024**2 / 12])
    print("  rightmost eigenvalue:", np.round(max(P.polyroots(P.polyadd(num, P.polymul(den, [0, 3.0]))),
                                                  key=lambda r: r.real), 2))
    x = degov1(3 / 12.5, 0.04, 25.0)[-10000:]
    print(f"  own simulation, last 5 s: {50 + x.min():.2f} to {50 + x.max():.2f} Hz (never settles)")
    m = F.metrics(F.simulate([GEN], F.step(3.0), t_end=20.0))
    print(f"e3-06 3 MW step, settled: frequency check {m.df_qss_hz:.2f} Hz; record's droop 0.04 on 12.5 MVA "
          f"{degov1(3 / 12.5, 0.04, 25.0, False)[-1]:.2f} Hz; droop 0.05 {degov1(3 / 12.5, 0.05, 20.0, False)[-1]:.2f} Hz")


def short_records():
    print("e3-07 result files that stop early")
    t = PK.T - 0.2

    def go(kind, params, full, cut):
        case = dataclasses.replace(PK._case("c", kind, params), channels=tuple(CHANNELS))
        PK.battery_json = lambda c: battery_json(c, "2")
        p = PK._pack(pathlib.Path(tempfile.mkdtemp()), [case], {"contract_version": "2", "pack_version": "2"})
        for end in (1.5, cut):
            keep = PK.T <= end
            PK._csv(p / "results" / "c.csv", {n: (u, v[keep]) for n, (u, v) in full.items()}, PK.T[keep])
            c = judge_pack(p, PK.PROFILE, PK.RATINGS)["cases"][0]
            print(f"  {kind}, record to {end:g} s of 1.5 s: {c['status']}")

    y = 100 * np.where(t < 0, 0.5, 0.5 + 0.1 * np.clip(t / 0.05, 0, 1)
                       + np.where(t > 0.15, 0.02 * (np.exp(4 * (t - 0.15)) - 1), 0))
    go("p_step", {"step_pu": 0.1}, {"p_poc_mw": ("MW", y), "connected": ("status", np.ones_like(t))}, 0.35)
    ch = PK._ride_through()
    on = (PK.T < 0.9) * 1.0                                      # the plant trips at 0.9 s
    ch["connected"], ch["p_poc_mw"] = ("status", on), ("MW", ch["p_poc_mw"][1] * on)
    go("fault_3ph", {"v_retained_pu": 0.3, "duration_s": 0.15}, ch, 0.6)


if __name__ == "__main__":
    rocof()
    battery_and_ups()
    walk_in()
    governor()
    short_records()
