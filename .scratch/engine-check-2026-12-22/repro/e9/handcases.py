# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""Hand cases where a check fails at an hour the ranking leaves out.  The
engine's own drivers rank (k = 3, the app's default) and judge; the only thing
changed between the two runs is ``campus_selected.csv``.  Builders for the
island units come from the engine's own tests (``tests/gridspine``)."""
import logging
import math
import shutil
import sys
import warnings
from pathlib import Path

import pandas as pd
import yaml

warnings.filterwarnings("ignore")
logging.disable(logging.WARNING)
from gridspine.drivers import campus_study as cs  # noqa: E402
assert "chk-hours" in cs.__file__, cs.__file__   # not the other checkout installed in this Python
from gridspine.ranking.campus import ISLAND_CRITERIA  # noqa: E402
from gridspine.schema.island import ISLAND_HOURLY_CSV, ISLAND_UNIT_HOURLY_CSV  # noqa: E402
from tests.gridspine.test_island_schema import genset, gfm_bess, limits, requirements, t, ups  # noqa: E402

OUT = Path(__file__).resolve().parent / "runs" / "hand"
XF = lambda hv, lv, kh, kl, s: {"hv_bus": hv, "lv_bus": lv, "sn_mva": t(s), "vn_hv_kv": t(kh), "vn_lv_kv": t(kl),  # noqa: E731
                                "vk_percent": t(10.0), "vkr_percent": t(0.5), "pfe_kw": t(20.0), "i0_percent": t(0.1)}
CB = lambda a, b, km, ka: {"from_bus": a, "to_bus": b, "length_km": t(km), "r_ohm_per_km": t(0.125),  # noqa: E731
                           "x_ohm_per_km": t(0.11), "c_nf_per_km": t(300.0), "max_i_ka": t(ka)}
LOAD = lambda bus, p, pf: {"kind": "load", "bus": bus, "p_mw": t(p), "pf": t(pf)}  # noqa: E731


def pair(name, spec, series, island=None):
    """Write the run, rank it, copy it with every hour selected."""
    runs = []
    n = len(next(iter(series.values())))
    base = OUT / name
    shutil.rmtree(base, ignore_errors=True)
    for which in ("chosen", "all"):
        run = base / which
        run.mkdir(parents=True)
        (run / cs.CAMPUS_YAML).write_text(yaml.safe_dump(spec, sort_keys=False))
        (run / cs.CAMPUS_MANIFEST).write_text('{"period_weightings": {"2030": 10}}')
        h = pd.DataFrame([{"unit_id": u, "period": 2030, "hour": i, "p_mw": float(p), "status": 1}
                          for u, s in series.items() for i, p in enumerate(s)])
        h.to_csv(run / cs.HOURLY_CSV, index=False)
        imp = -h.groupby("hour")["p_mw"].sum()
        pd.DataFrame({"period": 2030, "hour": range(n), "weight": 1.0, "import_mw": imp.to_numpy()}).to_csv(
            run / cs.PCC_CSV, index=False)
        if island:
            unit, hour = island(imp)
            unit.to_csv(run / ISLAND_UNIT_HOURLY_CSV, index=False)
            hour.to_csv(run / ISLAND_HOURLY_CSV, index=False)
        sel = cs.rank_campus(run, k=3)
        if which == "all":
            pd.DataFrame({"period": 2030, "hour": range(n), "reasons": ";".join(
                ["max_import_mw", *(r for r, _ in ISLAND_CRITERIA)])}).to_csv(run / cs.SELECTED_CSV, index=False)
        else:
            print(f"\n## {name}: chosen hours", sel["hour"].tolist(), "of", n)
        runs.append(run)
    return runs


def table(run, name, cols, only=None):
    d = pd.read_csv(run / name)
    d = d if only is None else d[only(d)]
    return d[cols].to_string(index=False)


PCC = {"bus": "PCC", "vn_kv": 110.0, "vm_pu": t(1.0), "sk_max_mva": t(2000.0), "sk_min_mva": t(2000.0),
       "rx_max": t(0.1), "rx_min": t(0.1), "p_connection_mw": t(32.0)}


def reactive_hours(units=1, name="reactive"):
    """A 0.85 power factor motor plant and an electrolyser at unity: 30 MW at
    10 MW of motors in three hours, 28 MW of motors alone at hour 7."""
    spec = {"campus": {"name": "H1", "f_hz": 50, "pcc": PCC, "buses": {"MV": {"vn_kv": 20.0}},
                       "transformers": {f"TR{i + 1}": XF("PCC", "MV", 110.0, 20.0, 40.0) for i in range(units)},
                       "units": {"MOTORS": LOAD("MV", 30.0, 0.85), "ELY": LOAD("MV", 20.0, 1.0)}}}
    motors = [10, 10.1, 10.2, 5, 5, 5, 5, 28, 5, 5, 5, 5]
    ely = [20, 20, 20, 5, 5, 5, 5, 0, 5, 5, 5, 5]
    for run in pair(name, spec, {"MOTORS": [-x for x in motors], "ELY": [-x for x in ely]}):
        cs.size_campus(run)
        cs.rate_campus(run)
        iv = cs.invest_campus(run)
        print(f"-- {run.name}")
        print(table(run, cs.SIZING_TRAFO_CSV, ["group", "unit_rating_mva", "required_unit_mva", "recommended_unit_mva", "adequate", "worst_hour"]))
        print(table(run, cs.SIZING_COMP_CSV, ["direction", "required_mvar", "recommended_mvar", "worst_hour"]))
        print(table(run, cs.COMPLIANCE_CSV, ["check", "status_as_is", "value", "limit", "worst_hour"], lambda d: d.check.isin(["pcc_reactive", "transformer_loading", "campus_voltage"])))
        print(iv["investment"][["need", "library_id", "units", "status", "capex_eur"]].to_string(index=False), "unresolved", iv["unresolved"])


def parallel_hours():
    """Two transformers: the N-1 re-check of the investment. Then the plant
    bought at the chosen hours, judged by the engine at every hour."""
    reactive_hours(2, "parallel")
    bought = OUT / "parallel" / "bought_judged_everywhere"
    shutil.copytree(OUT / "parallel" / "all", bought)
    shutil.copy(OUT / "parallel" / "chosen" / cs.INVESTED_YAML, bought / cs.CAMPUS_YAML)
    cs.size_campus(bought)
    print("-- the plant bought at the chosen hours, sized again at every hour")
    print(table(bought, cs.SIZING_TRAFO_CSV, ["group", "units", "unit_rating_mva", "required_unit_mva", "adequate", "worst_hour"]))
    print(table(bought, cs.COMPLIANCE_CSV, ["check", "status_as_is", "value", "limit", "worst_hour", "worst_case"], lambda d: d.check.isin(["pcc_reactive", "transformer_loading"])))


def feeder_hours(km=9.0, ka=0.3, name="feeder"):
    """Two feeders; feeder B peaks (12 MW) while the site as a whole is low."""
    spec = {"campus": {"name": "H2", "f_hz": 50, "pcc": PCC, "buses": {"MV": {"vn_kv": 20.0}, "FA": {"vn_kv": 20.0}, "FB": {"vn_kv": 20.0}},
                       "transformers": {"TR1": XF("PCC", "MV", 110.0, 20.0, 40.0)},
                       "cables": {"CA": CB("MV", "FA", 1.0, 0.8), "CB": CB("MV", "FB", km, ka)},
                       "units": {"PLANT_A": LOAD("FA", 24.0, 0.95), "PLANT_B": LOAD("FB", 12.0, 0.9)}}}
    a = [22, 22.5, 23, 15, 15, 15, 4, 15, 15, 15, 15, 15]
    b = [4, 4, 4, 4, 4, 4, 12, 4, 4, 4, 4, 4]
    for run in pair(name, spec, {"PLANT_A": [-x for x in a], "PLANT_B": [-x for x in b]}):
        cs.size_campus(run)
        cs.rate_campus(run)
        iv = cs.invest_campus(run)
        print(f"-- {run.name}")
        print(table(run, cs.COMPLIANCE_CSV, ["check", "status_as_is", "value", "limit", "worst_hour"], lambda d: d.check == "campus_voltage"))
        r = pd.read_csv(run / "campus_cable_rating.csv")
        print(r[["cable", "declared_i_ka", "design_i_ka", "design_case", "chosen_id", "flag"]].to_string(index=False))
        print(iv["compliance"].loc[iv["compliance"].check == "cable_loading", ["check", "status_as_is", "status_with_measures", "value", "limit", "worst_hour"]].to_string(index=False))
        print(iv["investment"][["need", "library_id", "units", "status", "capex_eur"]].to_string(index=False), "unresolved", iv["unresolved"])


def long_feeder_hours():
    """The same with a 16 km, 600 A cable: the feeder's voltage, not its loading."""
    feeder_hours(16.0, 0.6, "long_feeder")


def droop_hours():
    """Q(V) droop with a PV plant as the only converter: the
    loads of ``reactive_hours`` (the reactive draw peaks at hour 7, the MW do not)."""
    from run_all import vc

    pcc = {**PCC, "sk_max_mva": t(350.0), "sk_min_mva": t(350.0)}
    spec = {"campus": {"name": "H4", "f_hz": 50, "pcc": pcc, "buses": {"MV": {"vn_kv": 20.0}},
                       "transformers": {"TR1": XF("PCC", "MV", 110.0, 20.0, 40.0)},
                       "units": {"MOTORS": LOAD("MV", 30.0, 0.85), "ELY": LOAD("MV", 20.0, 1.0),
                                 "PV": {"kind": "pv", "bus": "MV", "p_mw": t(14.0), "s_mva": t(15.0), "k_sc": t(1.1), "rx_sc": t(0.1)}}}}
    motors = [10, 10.1, 10.2, 5, 5, 5, 5, 28, 5, 5, 5, 5]
    ely = [20, 20, 20, 5, 5, 5, 5, 0, 5, 5, 5, 5]
    pv = [2.0] * 12
    # the driver reads the grid strength's source from the project; the hand case states its own
    cs._unchanged_project = lambda run: None
    cs._sk_source = lambda spec, n: (cs.SK_CAMPUS, False)
    for run in pair("droop", spec, {"MOTORS": [-x for x in motors], "ELY": [-x for x in ely], "PV": pv}):
        print(f"-- {run.name}", vc(run))


def island_spec(scenarios):
    req = requirements()
    lim = limits()
    req.update(scenarios=scenarios, genset_redundancy_n=t(0), pickup_blocks=t([4.0, 4.0]), bridge_s=t(120.0), frequency_limits=lim)
    u = lambda kind, p, s, **k: {"kind": kind, "bus": "MV", "p_mw": t(p), "s_mva": t(s), "k_sc": t(1.1), "rx_sc": t(0.1), **k}  # noqa: E731
    return {"campus": {
        "name": "H3", "f_hz": 50, "pcc": PCC, "buses": {"MV": {"vn_kv": 20.0}, "FB": {"vn_kv": 20.0}},
        "transformers": {"TR1": XF("PCC", "MV", 110.0, 20.0, 63.0)}, "cables": {"CB": CB("MV", "FB", 1.0, 1.2)},
        "units": {
            "BESS": u("bess", 20.0, 22.0, e_mwh=t(40.0), island=gfm_bess()),
            "GEN": {"kind": "genset", "bus": "MV", "p_mw": t(10.0), "s_mva": t(12.5), "xd_pp": t(0.15), "rx_sc": t(0.07), "island": genset()},
            "UPS": {"kind": "ups", "bus": "MV", "p_mw": t(8.0), "s_mva": t(9.0), "e_mwh": t(1.0), "island": {**ups(), "it_load": ["IT"]}},
            "IT": {**LOAD("FB", 8.0, 0.99), "island": {"critical": True}}, "PLANT": LOAD("FB", 22.0, 0.95)},
        "relays": [{"name": "R1", "branch": "CB", "fault_bus": "FB", "timing": "time_delayed", "i_pickup_ka": t(0.55, "datasheet")}],
        "island": req}}


def island_hours():
    """24 hours, one combined-worst hour each:
    h9: import 18 MW with 10 MW of battery headroom (the ranked extremes are
         23 MW at 20 MW of headroom, and 4 MW at 4 MW of headroom);
    h15: the UPS starts at 0.1 MWh (its energy is ranked nowhere);
    the genset runs in every hour but h18, h19."""
    n = 24
    imp = [12.0] * n
    head = [20.0] * n
    for h in (0, 1, 2):
        imp[h] = 23.0 + h / 10
    for h in (4, 5, 6):
        head[h], imp[h] = 4.0 + h / 10, 4.0
    head[9], imp[9] = 10.0, 18.0
    gen = [5.0] * n
    gen[18] = gen[19] = 0.0
    e_ups = [1.0] * n
    e_ups[15] = 0.1
    e_bess = [40.0] * n
    bess = [20.0 - x for x in head]
    it = [-6.0] * n
    plant = [-(imp[h] + gen[h] + bess[h] - 6.0) for h in range(n)]
    series = {"BESS": bess, "GEN": gen, "UPS": [0.0] * n, "IT": it, "PLANT": plant}

    def tables(p_imp):
        nan = math.nan
        unit = pd.DataFrame([{"period": 2030, "hour": h, "unit_id": u, "soc_start_mwh": s, "online": on,
                              "headroom_up_mw": hu, "headroom_down_mw": hd, "p_ups_it_mw": pit}
                             for h in range(n) for u, s, on, hu, hd, pit in (
                                 ("BESS", e_bess[h], nan, head[h], 20.0 + bess[h], nan),
                                 # I3a as the app writes it without unit commitment: online = the spinning flag (0)
                                 ("GEN", nan, 0.0, 10.0 - gen[h], gen[h], nan),
                                 ("UPS", e_ups[h], nan, nan, nan, 6.0))])
        hour = pd.DataFrame([{"period": 2030, "hour": h, "scenario": sc, "dp_up_mw": p_imp[h], "dp_down_mw": -p_imp[h],
                              "inertia_mws": 25.0, "k_mw_per_hz": 15.0, "critical_load_mw": 6.0}
                             for h in range(n) for sc in SC])
        return unit, hour

    SC = ["ups_bridged", "planned"]
    for run in pair("island", island_spec(SC), series, tables):
        st = cs.island_static_campus(run)
        fr = cs.island_frequency_campus(run, every_hour=False)
        print(f"-- {run.name}")
        print("  island flow not viable:", st["not_viable_hours"])
        print("  blind relays:", st["blind_relay_hours"])
        r = pd.read_csv(run / "campus_island_relays.csv")
        print("  relay current, islanding, min kA:", round(r[r.case == "islanding"].relay_ka.min(), 4))
        sc = pd.read_csv(run / "campus_island_sc.csv")
        print("  min Ik'' at MV, islanding, kA:", round(sc[(sc.case == "islanding") & (sc.bus == "MV")].ikss_min_ka.min(), 4))
        b = pd.read_csv(run / cs.FREQ_BRIDGE_CSV)
        print("  UPS bridge: failing", fr["bridge_failing_hours"], "worst autonomy s", b.autonomy_s.min())
        p = pd.read_csv(run / cs.FREQ_PLANNED_CSV)
        print("  planned: infeasible", fr["planned_infeasible_hours"], "longest ramp s", p.ramp_s.max(), "shortfall MW", p.shortfall_mw.max())


if __name__ == "__main__":
    for name in sys.argv[1:] or ("reactive_hours", "parallel_hours", "feeder_hours", "long_feeder_hours", "droop_hours", "island_hours"):
        globals()[name]()
