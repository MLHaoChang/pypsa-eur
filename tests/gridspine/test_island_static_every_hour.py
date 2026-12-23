# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E9-01, part 3: the island load flow, fault levels, relays and earth reference at every hour of a study.

The hand case of the engine check (``repro/e9/handcases.py``, ``island_hours``): 24 hours whose worst ones no
ranked quantity picks. At hour 9 the site imports 18 MW and the battery has 10 MW of headroom, so the island
cannot form. At hours 18 and 19 the genset stands, and the battery's fault current alone does not reach the
relay's pickup."""

from __future__ import annotations

import json
import math

import pandas as pd
import pytest
import yaml

from gridspine.drivers import campus_study as cs
from gridspine.schema.island import ISLAND_HOURLY_CSV, ISLAND_UNIT_HOURLY_CSV
from gridspine.static import every_hour, parallel
from gridspine.static import island_hours as IH
from tests.gridspine.test_island_schema import (
    genset,
    gfm_bess,
    limits,
    requirements,
    t,
    ups,
)

HOURS = 24


def _spec():
    def unit(kind, p, s, **kw):
        return {"kind": kind, "bus": "MV", "p_mw": t(p), "s_mva": t(s), **kw}

    def load(p, pf):
        return {"kind": "load", "bus": "FB", "p_mw": t(p), "pf": t(pf)}

    req = requirements()
    req.update(
        scenarios=["ups_bridged", "planned"],
        genset_redundancy_n=t(0),
        pickup_blocks=t([4.0, 4.0]),
        bridge_s=t(120.0),
        frequency_limits=limits(),
    )
    pcc = {"bus": "PCC", "vn_kv": 110.0, "vm_pu": t(1.0), "p_connection_mw": t(32.0)}
    pcc |= {"sk_max_mva": t(2000.0), "sk_min_mva": t(2000.0)}
    pcc |= {"rx_max": t(0.1), "rx_min": t(0.1)}
    trafo = {"hv_bus": "PCC", "lv_bus": "MV", "sn_mva": t(63.0), "vn_hv_kv": t(110.0)}
    trafo |= {"vn_lv_kv": t(20.0), "vk_percent": t(10.0), "vkr_percent": t(0.5)}
    trafo |= {"pfe_kw": t(20.0), "i0_percent": t(0.1)}
    cable = {"from_bus": "MV", "to_bus": "FB", "length_km": t(1.0)}
    cable |= {"r_ohm_per_km": t(0.125), "x_ohm_per_km": t(0.11), "c_nf_per_km": t(300.0)}
    gen = {"kind": "genset", "bus": "MV", "p_mw": t(10.0), "s_mva": t(12.5)}
    gen |= {"xd_pp": t(0.15), "rx_sc": t(0.07), "island": genset()}
    relay = {"name": "R1", "branch": "CB", "fault_bus": "FB", "timing": "time_delayed"}
    return {
        "campus": {
            "name": "H3",
            "f_hz": 50,
            "pcc": pcc,
            "buses": {"MV": {"vn_kv": 20.0}, "FB": {"vn_kv": 20.0}},
            "transformers": {"TR1": trafo},
            "cables": {"CB": {**cable, "max_i_ka": t(1.2)}},
            "units": {
                "BESS": unit(
                    "bess", 20.0, 22.0, k_sc=t(1.1), rx_sc=t(0.1), e_mwh=t(40.0), island=gfm_bess()
                ),
                "GEN": gen,
                "UPS": unit("ups", 8.0, 9.0, e_mwh=t(1.0), island={**ups(), "it_load": ["IT"]}),
                "IT": {**load(8.0, 0.99), "island": {"critical": True}},
                "PLANT": load(22.0, 0.95),
            },
            "relays": [{**relay, "i_pickup_ka": t(0.55, "datasheet")}],
            "island": req,
        }
    }


def _series():
    imports, headroom = [12.0] * HOURS, [20.0] * HOURS
    for h in (0, 1, 2):
        imports[h] = 23.0 + h / 10
    for h in (4, 5, 6):
        headroom[h], imports[h] = 4.0 + h / 10, 4.0
    headroom[9], imports[9] = 10.0, 18.0
    gen = [0.0 if h in (18, 19) else 5.0 for h in range(HOURS)]
    bess = [20.0 - x for x in headroom]
    plant = [-(imports[h] + gen[h] + bess[h] - 6.0) for h in range(HOURS)]
    p = {"BESS": bess, "GEN": gen, "UPS": [0.0] * HOURS, "IT": [-6.0] * HOURS, "PLANT": plant}
    return p, imports, headroom


@pytest.fixture
def run(tmp_path):
    run = tmp_path / "run"
    run.mkdir()
    (run / cs.CAMPUS_YAML).write_text(yaml.safe_dump(_spec(), sort_keys=False))
    (run / cs.CAMPUS_MANIFEST).write_text('{"period_weightings": {"2030": 10}}')
    p, imports, headroom = _series()
    pd.DataFrame(
        [
            {"unit_id": u, "period": 2030, "hour": h, "p_mw": x, "status": 1}
            for u, xs in p.items()
            for h, x in enumerate(xs)
        ]
    ).to_csv(run / cs.HOURLY_CSV, index=False)
    pd.DataFrame(
        {"period": 2030, "hour": range(HOURS), "weight": 1.0, "import_mw": imports}
    ).to_csv(run / cs.PCC_CSV, index=False)
    nan = math.nan
    cols = ("unit_id", "soc_start_mwh", "online", "headroom_up_mw", "headroom_down_mw", "p_ups_it_mw")
    units = [
        {"period": 2030, "hour": h, **dict(zip(cols, r))}
        for h in range(HOURS)
        for r in (
            ("BESS", 40.0, nan, headroom[h], 20.0 + p["BESS"][h], nan),
            ("GEN", nan, 0.0, 10.0 - p["GEN"][h], p["GEN"][h], nan),
            ("UPS", 0.1 if h == 15 else 1.0, nan, nan, nan, 6.0),
        )
    ]
    pd.DataFrame(units).to_csv(run / ISLAND_UNIT_HOURLY_CSV, index=False)
    rest = {"inertia_mws": 25.0, "k_mw_per_hz": 15.0, "critical_load_mw": 6.0}
    pd.DataFrame(
        [
            {"period": 2030, "hour": h, "scenario": sc, "dp_up_mw": x, "dp_down_mw": -x, **rest}
            for h, x in enumerate(imports)
            for sc in ("ups_bridged", "planned")
        ]
    ).to_csv(run / ISLAND_HOURLY_CSV, index=False)
    cs.rank_campus(run, k=3)
    return run


def test_no_ranked_quantity_picks_the_failing_hours(run):
    """What the whole file rests on: the old choice of hours leaves these out."""
    chosen = {h for _, h in cs.island_hours(run)}
    assert not chosen & {9, 18, 19}


def test_the_island_that_cannot_form_and_the_blind_relay_are_found(run):
    said = cs.island_static_campus(run)
    assert [x[:2] for x in said["not_viable_hours"]] == [[2030, "9"]]
    assert said["blind_relay_hours"] == [[2030, "18-19", "islanding", "R1"]]
    sc = pd.read_csv(run / "campus_island_sc.csv")
    low = sc[(sc["case"] == "islanding") & (sc["bus"] == "FB")].set_index("hours")["ikss_min_ka"]
    assert low.idxmin() == "18-19"
    checks = {c["check"]: c for c in said["checks"]}
    relays = checks["relays"]
    assert (relays["hours_failed"], relays["worst_hour"], relays["where"]) == (2, [2030, 18], ["islanding", "R1"])
    assert relays["worst_value"] == pytest.approx(low["18-19"] / (1.5 * 0.55), rel=1e-3)
    assert checks["island_forms"]["failing_hours"] == [[2030, "9"]]


def test_the_summary_says_how_many_hours_were_due_and_judged(run):
    said = cs.island_static_campus(run)
    assert every_hour.judged_every_hour(said)
    assert said["hours_total"] == said["hours_judged"] == HOURS
    assert said["not_judged_hours"] == []
    flow = pd.read_csv(run / "campus_island_flow.csv")
    assert flow["hour"].tolist() == list(range(HOURS))
    assert json.loads((run / cs.ISLAND_STATIC_SUMMARY_JSON).read_text()) == said
