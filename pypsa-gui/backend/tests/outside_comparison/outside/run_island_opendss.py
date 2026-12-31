# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The island's three load-flow hours in OpenDSS (opendssdirect.py 0.9.4). Imports nothing from the app.

Run once, in an environment of its own, not by the tests::

    python run_island_opendss.py ../published/island_case.json \
        ../published/island_outside.json ../published/island_loadflow_outside.json
"""

import json
import math
import sys
from importlib.metadata import version

import opendssdirect as dss


def solve(case: dict, hour: dict) -> dict:
    net = case["network"]
    kv, lv, cable, trafo = net["kv"], net["lv_kv"], net["cable"], net["transformer"]
    r = trafo["vkr_percent"]
    x = math.sqrt(trafo["vk_percent"] ** 2 - r**2)
    cmds = [
        "Clear",
        "Set DefaultBaseFrequency=50",
        f"New Circuit.island basekv={kv} pu=1.0 bus1={net['slack_bus']} phases=3 MVAsc3=1e9 MVAsc1=1e9",
    ]
    for a, z, km in net["cables"]:
        cmds.append(
            f"New Line.{a}_{z} bus1={a} bus2={z} phases=3 length={km} units=km "
            f"r1={cable['r_ohm_per_km']} x1={cable['x_ohm_per_km']} c1={cable['c_nf_per_km']} "
            f"r0={cable['r_ohm_per_km']} x0={cable['x_ohm_per_km']} c0={cable['c_nf_per_km']}"
        )
    for site, n in net["transformers"].items():
        kva = n * trafo["sn_mva"] * 1000
        cmds.append(
            f"New Transformer.{site} phases=3 windings=2 buses=[{site} {site}_lv] conns=[wye wye] "
            f"kvs=[{kv} {lv}] kvas=[{kva} {kva}] xhl={x} %rs=[{r / 2} {r / 2}] "
            "%noloadloss=0 %imag=0 ppm_antifloat=0"
        )
    q_load = hour["load"] * math.tan(math.acos(net["load_power_factor"]))
    injections = {
        "town": (hour["load"], q_load),
        "pv": (-hour["pv"], 0.0),
        "wind": (-hour["wind"], 0.0),
        "battery": (hour["charge"] - hour["discharge"], 0.0),
    }
    for site, (p, q) in injections.items():
        cmds.append(
            f"New Load.{site} bus1={site}_lv phases=3 kv={lv} kw={p * 1000} kvar={q * 1000} "
            "model=1 vminpu=0.5 vmaxpu=1.5"
        )
    cmds += [
        f"Set VoltageBases=[{kv} {lv}]",
        "CalcVoltageBases",
        "Set tolerance=1e-10",
        "Set maxiterations=100",
        "Solve",
    ]
    for cmd in cmds:
        dss.Text.Command(cmd)
    assert dss.Solution.Converged()

    voltages = {}
    for bus in [
        net["slack_bus"],
        *net["transformers"],
        *(f"{s}_lv" for s in net["transformers"]),
    ]:
        dss.Circuit.SetActiveBus(bus)
        voltages[bus] = dss.Bus.puVmagAngle()[0]
    flows = {}
    for a, z, _ in net["cables"]:
        dss.Circuit.SetActiveElement(f"Line.{a}_{z}")
        flows[f"{a}_{z}"] = (
            sum(dss.CktElement.Powers()[0:6:2]) / 1000
        )  # MW into the first end
    return {
        "v_pu": voltages,
        "cable_mw": flows,
        "losses_mw": dss.Circuit.Losses()[0] / 1e6,
        "slack_mw": -dss.Circuit.TotalPower()[0] / 1000,
    }


def main(case_path: str, outside_path: str, out_path: str) -> None:
    with open(case_path, encoding="utf-8") as fh:
        case = json.load(fh)
    with open(outside_path, encoding="utf-8") as fh:
        hours = json.load(fh)["flow_hours"]
    out = {
        "source": "run_island_opendss.py on island_case.json and the flow hours of island_outside.json",
        "versions": {"opendssdirect.py": version("opendssdirect.py")},
        "hours": {name: solve(case, hour) for name, hour in hours.items()},
    }
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=1)
    print(json.dumps(out["hours"], indent=1))


if __name__ == "__main__":
    main(*sys.argv[1:4])
