# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E8, reactive dispatch of one hour: does the engine miss a setting that
keeps the PCC inside its band?

  python e8_reactive_dispatch.py SEED N      (repo root on PYTHONPATH)

Load, one battery with free reactive headroom, one capacitor bank. Brute force
on the hand-built pandapower network: every step count, the battery anywhere
between nothing and full (the direction the engine allows) or between full in
both directions.
"""
import math, random, sys, warnings
warnings.filterwarnings("ignore")
import pandapower as pp
from gridspine.ingest.campus import build_campus
from gridspine.static.campus_reactive import ReactiveRequirement, reactive_need
from tests.gridspine.test_campus import campus_spec, direct_net
from tests.gridspine.test_campus_flow import HOUR, rows


def case(load, pf, p_bess, s_bess, step, n, lim):
    spec = campus_spec()
    spec["campus"]["units"]["DC_LOAD"]["pf"]["value"] = pf
    spec["campus"]["units"]["BESS1"]["s_mva"]["value"] = s_bess
    spec["campus"]["units"]["BESS1"]["p_mw"]["value"] = 1.0
    spec["campus"]["cables"]["CB1"]["max_i_ka"]["value"] = 3.0
    spec["campus"]["compensation"] = [{"name": "CAP1", "bus": "MV1", "kind": "capacitor_bank",
                                       "q_mvar": {"value": n * step, "source": "assumed"}, "steps": n}]
    hour = dict(HOUR, DC_LOAD=-load, BESS1=p_bess, PV1=0.0, GEN1=0.0)
    got = reactive_need(build_campus(spec), rows(hour=hour, status={"PV1": 0, "GEN1": 0}),
                        ReactiveRequirement(lim, "c", "code"), residual=False)
    head = math.sqrt(max(s_bess ** 2 - p_bess ** 2, 0.0))
    net = direct_net()
    li = net.load.index[net.load["name"] == "DC_LOAD"][0]
    net.load.at[li, "p_mw"], net.load.at[li, "q_mvar"] = load, load * math.tan(math.acos(pf))
    net.sgen.loc[net.sgen["name"].isin(["PV1", "GEN1"]), "in_service"] = False
    b = net.sgen.index[net.sgen["name"] == "BESS1"][0]
    net.sgen.at[b, "p_mw"] = p_bess
    sh = pp.create_shunt(net, net.bus.index[net.bus["name"] == "MV1"][0], q_mvar=-step, step=0, max_step=n)
    table = []
    for k in range(n + 1):
        net.shunt.at[sh, "step"] = k
        qs = []
        for q in (head, 0.0, -head):
            net.sgen.at[b, "q_mvar"] = q
            pp.runpp(net)
            qs.append(float(net.res_ext_grid["q_mvar"].sum()))
        table.append((k, *qs))
    tol = 0.01
    one = [k for k, full, zero, back in table if full <= lim + tol and zero >= -lim - tol]
    both = [k for k, full, zero, back in table if full <= lim + tol and back >= -lim - tol]
    ok = got.converged and abs(got.q_final_mvar) <= lim + 0.02
    return dict(ok=ok, q=got.q_final_mvar, steps=got.dispatch.get("CAP1", {}).get("steps"), q_inv=got.q_inverters_mvar,
                same_direction=one, any_direction=both, table=[tuple(round(x, 2) for x in t) for t in table], head=head)


if __name__ == "__main__":
    rng, n = random.Random(int(sys.argv[1])), int(sys.argv[2])
    missed, missed_both, fine, wrong = [], 0, 0, 0
    for _ in range(n):
        a = dict(load=round(rng.uniform(20, 50), 1), pf=round(rng.uniform(.85, .95), 3), p_bess=0.0,
                 s_bess=round(rng.uniform(1, 12), 1), step=round(rng.uniform(1, 12), 1), n=rng.randint(1, 4),
                 lim=round(rng.uniform(1, 12), 1))
        r = case(**a)
        if r["ok"] and not r["any_direction"]:
            wrong += 1; print("ENGINE OK, BRUTE FORCE NOT", a, r)
        elif not r["ok"] and r["same_direction"]:
            missed.append((a, r))
        elif not r["ok"] and r["any_direction"]:
            missed_both += 1
        else:
            fine += 1
    print(f"cases {n}: agree {fine}; engine misses a setting with the battery in the same direction {len(missed)}, "
          f"only with the battery the other way {missed_both}; engine passes what brute force cannot {wrong}")
    for a, r in missed[:4]:
        print(a, r)
