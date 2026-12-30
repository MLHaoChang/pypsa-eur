# ruff: noqa  (audit repro script, run by hand)
"""E2 at 2030 hour 6 with and without the diesels dispatched at 0 MW."""

import pandas as pd
import yaml
from rev_common import *


def test_idle(user_and_db):
    from gridspine.static import frequency as F
    from gridspine.static import island_hours as IH
    from gridspine.static import island_sc as SC
    from gridspine.static.island_flow import island_flow

    row, d, T = make(user_and_db, "eh_microgrid")
    if (S / "as_app.nc").is_file():
        shutil.copy(
            S / "as_app.nc", d / "network.nc"
        )  # template's own config: island rows off
    ce.draft(row)
    run = ce.campus_dir(row) / "run"
    spec = yaml.safe_load((ce.campus_dir(row) / ce.CAMPUS_FILE).read_text())
    ce.cs.prepare_campus(run, spec, ce._network(row))
    ce._write_island_tables(row, run, spec, ce._network(row))
    campus = ce.cs.load_run_campus(run)
    hourly, pcc = ce.cs.campus_tables(run)
    iu = pd.read_csv(run / "island_unit_hourly.csv")
    limits, req = F._limits(campus)
    tot = {"with": 0, "without": 0}
    allh = sorted(set(zip(hourly.period, hourly.hour)))

    def e2(us, step):
        tr = F.e2_load_step(
            us,
            step,
            t_end=20.0,
            dt=5e-3,
            f0=50.0,
            floor=F.trip_floor(limits, F.equipment(campus, 50.0), 50.0),
        )
        m = F.metrics(tr, req["values"]["rocof_window_ms"])
        return m, F.judge(m, limits, 50.0, F.equipment(campus, 50.0))

    vv2 = lambda v: v.binding
    for p, h in allh:
        rows, urows, units, soc = F._hour_units(campus, hourly, iu, p, h)
        i4 = island_flow(campus, rows, online=F.built(rows))
        if not i4.viable:
            tot["nonviable"] = tot.get("nonviable", 0) + 1
            continue
        isl = F._island_units(units, i4)
        cold = {
            u
            for u, x in zip(rows.unit_id, rows.p_mw)
            if u.startswith("DIESEL") and x <= 1e-6
        }
        flagged = F.cold_gensets(campus, rows, urows)
        step = float((-rows.p_mw.clip(upper=0)).max())
        m, v = e2(isl, step)
        m2, v2 = e2([u for u in isl if u.name not in cold], step)

        if not v2.ok:
            print("OUT fails without idle: h", h, "step", round(step, 2), vv2(v2))
        tot["with"] += not v.ok
        tot["without"] += not v2.ok
        tot["hours_with_idle"] = tot.get("hours_with_idle", 0) + bool(cold)
        if h == 6:
            print(
                "\nOUT h6 step",
                round(step, 2),
                "at 0 MW:",
                sorted(cold),
                "engine online=0 (cold_gensets):",
                sorted(flagged),
            )
            print(
                "OUT rows", rows[["unit_id", "p_mw", "status"]].round(3).values.tolist()
            )
            print(
                "OUT units",
                [
                    (
                        u.name,
                        u.model,
                        round(u.p0, 2),
                        "H",
                        u.h,
                        "S",
                        u.s_n,
                        "join_s",
                        u.join_s,
                    )
                    for u in isl
                ],
            )
            print(
                "OUT flow_units",
                i4.units[["unit_id", "control", "role", "p0_mw", "p_mw", "k_mw_per_hz"]]
                .round(3)
                .values.tolist(),
            )
            for lab, mm, vv in (("as judged", m, v), ("idle removed", m2, v2)):
                print(
                    "OUT E2",
                    lab,
                    "rocof0",
                    round(mm.rocof0_hz_per_s, 3),
                    "rocof500ms",
                    round(mm.rocof_window_hz_per_s, 3),
                    "nadir",
                    round(mm.nadir_hz, 3),
                    "qss",
                    round(mm.df_qss_hz, 3),
                    "ok",
                    vv.ok,
                    vv.binding,
                )
            cs_ = IH.island_cases(campus, rows, urows)
            for c, on in cs_.items():
                print(
                    "OUT fault level case",
                    c,
                    "gensets in:",
                    sorted(x for x in on if "DIESEL" in x),
                    SC.island_fault_levels(campus, online=on)[
                        ["bus", "ikss_max_ka", "ikss_min_ka"]
                    ]
                    .round(2)
                    .values.tolist(),
                )
    print("OUT over all hours, E2 failing:", tot)
