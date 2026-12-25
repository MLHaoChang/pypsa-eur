# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The sizing's reactive power over every hour, on sites that own banks, reactors and a long cable (E6-17)."""

import copy
import json

import numpy as np
import pandas as pd
import pytest
import yaml

from gridspine.drivers import campus_study as cs
from gridspine.ingest.campus import build_campus
from gridspine.schema.campus import HOURLY_CSV, PCC_CSV
from gridspine.static.campus_flow import solve_cases
from gridspine.static.campus_reactive import ReactiveRequirement, reactive_need
from gridspine.templates.grid_codes import load_grid_code
from tests.gridspine.test_campus import campus_spec
from tests.gridspine.test_campus_flow import rows


def _comp(name, kind, q, **more):
    return {
        "name": name,
        "bus": "MV1",
        "kind": kind,
        "q_mvar": {"value": q, "source": "assumed"},
        **more,
    }


OWNED = (
    _comp("CAP1", "capacitor_bank", 12.0, steps=4),
    _comp("SR1", "shunt_reactor", 10.0),
)


def _spec(comp=(), cable=False, pf=0.85):
    spec = copy.deepcopy(campus_spec())
    spec["campus"]["units"]["DC_LOAD"]["pf"]["value"] = pf
    if cable:  # long and charged: it feeds Mvar in at light load
        spec["campus"]["cables"]["CB1"]["c_nf_per_km"]["value"] = 4000.0
        spec["campus"]["cables"]["CB1"]["length_km"]["value"] = 20.0
    if comp:
        spec["campus"]["compensation"] = [copy.deepcopy(c) for c in comp]
    return spec


def _hours(n):
    """Every mix of load, charging, sun and genset, some units off."""
    r = np.random.default_rng(3)
    out = []
    for h in range(n):
        p = {
            "DC_LOAD": -r.uniform(0, 45),
            "BESS1": r.uniform(-20, 20),
            "PV1": r.choice([0.0, r.uniform(0, 15)]),
            "GEN1": r.choice([0.0, r.uniform(2, 10)]),
        }
        status = {u: 0 for u in ("BESS1", "GEN1") if r.random() < 0.3}
        for u in status:
            p[u] = 0.0
        out.append(rows(hour=p, status=status, period=2030, h=h))
    return out


def _run(path, spec, hours):
    path.mkdir()
    hourly = pd.concat(hours, ignore_index=True)
    pcc = -hourly.groupby(["period", "hour"])["p_mw"].sum()
    hourly.to_csv(path / HOURLY_CSV, index=False)
    pcc.rename("import_mw").reset_index().assign(weight=1.0).to_csv(
        path / PCC_CSV, index=False
    )
    (path / cs.CAMPUS_YAML).write_text(yaml.safe_dump(spec))
    gone = {"network_path": str(path / "gone.nc"), "network_sha256": ""}
    (path / cs.CAMPUS_MANIFEST).write_text(json.dumps(gone))
    return path


def test_the_battery_that_leaves_the_site_short_in_one_hour_sets_the_compensation(
    tmp_path,
):
    """
    40 MW in hours 0 to 2 and 39 MW in the others, power factor 0.8. The battery of 31 MVA covers the need, but
    at hour 10 it discharges 30 MW and has 7.8 Mvar left.
    """
    spec = _spec(pf=0.8)
    battery = spec["campus"]["units"]["BESS1"]
    battery["p_mw"]["value"], battery["s_mva"]["value"] = 30.0, 31.0
    hours = []
    for h in range(24):
        p = {"DC_LOAD": -40.0 if h < 3 else -39.0, "PV1": 0.0, "GEN1": 0.0}
        p["BESS1"] = {10: 30.0}.get(h, 0.0)
        hours.append(rows(hour=p, status={"GEN1": 0}, period=2030, h=h))
    run = _run(tmp_path / "run", spec, hours)
    chosen = pd.DataFrame(
        {"period": 2030, "hour": range(3), "reasons": "max_import_mw"}
    )
    chosen.to_csv(run / cs.SELECTED_CSV, index=False)  # hour 10 is not among them
    need = cs.size_campus(run)["compensation"].set_index("direction").loc["capacitive"]
    assert need["worst_hour"] == 10
    assert need["required_mvar"] == pytest.approx(4.2, abs=0.01)
    assert need["recommended_mvar"] == 6.0


PF = {"pf_min_lagging": 0.97, "pf_min_leading": 0.99}
BAND = {"q_capability_pq": 0.3}


@pytest.mark.parametrize(
    "cable, comp, code",
    [
        (False, (), {}),
        (True, (), PF),
        (False, (), BAND),
        (True, OWNED, {}),
        (False, OWNED, PF),
        (True, OWNED, BAND),
    ],
)
def test_the_sizes_are_the_worst_of_every_hour_solved_on_its_own(
    tmp_path, monkeypatch, cable, comp, code
):
    """Two periods whose hours are solved here one by one, with nothing kept between them."""
    profile = dict(load_grid_code(cs.DEFAULT_PROFILE))
    said = {"clause": "c", "source": "assumed"}
    for key, x in code.items():
        profile[key] = (
            {**said, "value": x}
            if key != "q_capability_pq"
            else {**said, "points": [(-1.0, -x, x), (0.0, -0.05, 0.05), (1.2, -x, x)]}
        )
    monkeypatch.setattr(cs, "load_grid_code", lambda *a, **k: profile)
    hours = [h.assign(period=p) for p in (2030, 2035) for h in _hours(60)]
    if cable:  # with this cable the campus has no solution at some hours of much load
        hours = [h for h in hours if h["p_mw"].sum() > -22]
    spec = _spec(comp, cable, pf=0.93)
    run = _run(tmp_path / "run", spec, hours)
    cs.rank_campus(run)
    out = cs.size_campus(run)
    assert len(cs.selected_hours(run)) < 0.6 * len(hours)

    campus = build_campus(spec)
    need = out["requirement"]
    req = ReactiveRequirement(need["q_limit_mvar"], need["clause"], need["source"])
    alone, flows = [], []
    for h in hours:
        at = (int(h["period"].iloc[0]), int(h["hour"].iloc[0]))
        r = reactive_need(campus, h, req)
        alone.append((*at, r.converged, r.q0_mvar, r.q_final_mvar, r.q_comp_mvar))
        flows += [
            (*at, case, f.converged, f.pcc_p_mw, f.pcc_q_mvar)
            for case, f in solve_cases(campus, h).items()
        ]
    alone = pd.DataFrame(
        alone,
        columns="period hour converged q0_mvar q_final_mvar q_comp_mvar".split(),
    )
    flows = pd.DataFrame(
        flows, columns="period hour case converged p_mw q_mvar".split()
    )
    for name, want, by in (
        (cs.REACTIVE_CSV, alone, ["period", "hour"]),
        (cs.LF_PCC_CSV, flows, ["period", "hour", "case"]),
    ):
        got = pd.read_csv(run / name)[list(want)]
        pd.testing.assert_frame_equal(
            got.sort_values(by, ignore_index=True),
            want.sort_values(by, ignore_index=True),
            atol=1e-5,
            rtol=0,
        )

    solved = alone[alone["converged"]]
    table = out["compensation"].set_index("direction")["required_mvar"]
    most = solved["q_comp_mvar"].max(), -solved["q_comp_mvar"].min()
    assert table["capacitive"] == pytest.approx(max(most[0], 0.0), abs=1e-5)
    assert table["inductive"] == pytest.approx(max(most[1], 0.0), abs=1e-5)
    row = out["compliance"].set_index("check").loc["pcc_reactive"]
    assert row["value"] == pytest.approx(alone["q0_mvar"].abs().max(), abs=1e-5)
    assert (row["status_as_is"] != "pass") or alone["converged"].all()
