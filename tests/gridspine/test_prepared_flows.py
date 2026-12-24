# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
``PreparedFlows`` gives the results of a load flow made from nothing, whatever hours came before. The oracle is the
same call without it.
"""

import copy
import dataclasses
import random

import pandapower as pp
import pandas as pd
import pytest

from gridspine.ingest.campus import build_campus
from gridspine.schema.contracts import ContractError
from gridspine.static.campus_flow import PreparedFlows, solve_cases
from gridspine.static.campus_reactive import ReactiveRequirement, reactive_need
from tests.gridspine.test_campus import campus_spec, t
from tests.gridspine.test_campus_flow import HOUR, rows

BAND = ReactiveRequirement(5.0, "c", "code")


def site():
    spec = campus_spec()
    spec["campus"]["units"]["DC_LOAD"]["pf"]["value"] = 0.85
    spec["campus"]["compensation"] = [
        {"name": "CAP1", "bus": "MV1", "kind": "capacitor_bank", "q_mvar": t(12.0), "steps": 4},
        {"name": "ST1", "bus": "MV2", "kind": "statcom", "q_mvar": t(3.0)},
    ]  # fmt: skip
    return build_campus(spec)


def hours(n=40):
    """Hours with every unit on, some off, and three where the load is too much for the cable to carry."""
    r = random.Random(3)
    out = []
    for k in range(n):
        hour = {u: p * r.uniform(0.1, 1.0) for u, p in HOUR.items()}
        if k in (5, 6, 20):
            hour["DC_LOAD"] = 5000.0 * (1 if HOUR["DC_LOAD"] > 0 else -1)
        out.append(
            rows(
                hour=hour,
                status={u: r.choice((0, 1, 1)) for u in ("BESS1", "PV1", "GEN1")},
            )
        )
    return out


def same(a, b):
    for x in (a, b):
        assert dataclasses.is_dataclass(x) or isinstance(x, dict)
    a, b = (x if isinstance(x, dict) else dataclasses.asdict(x) for x in (a, b))
    assert a.keys() == b.keys()
    for k in a:
        if isinstance(a[k], pd.DataFrame):
            pd.testing.assert_frame_equal(
                a[k], b[k], check_exact=False, rtol=0, atol=1e-6
            )
        elif isinstance(a[k], dict) or dataclasses.is_dataclass(a[k]):
            same(a[k], b[k])
        else:
            assert a[k] == pytest.approx(b[k], abs=1e-6, nan_ok=True), k


def test_every_hour_reads_as_solved_from_nothing_also_after_one_without_a_solution():
    campus, flows = site(), PreparedFlows()
    before = copy.deepcopy(campus.net)
    unsolved, switched = 0, 0
    for r in hours():
        plain, ours = solve_cases(campus, r), solve_cases(campus, r, flows=flows)
        same(plain, ours)
        need, mine = (
            reactive_need(campus, r, BAND),
            reactive_need(campus, r, BAND, flows=flows),
        )
        same(need, mine)
        unsolved += not plain["intact"].converged
        switched += bool(
            need.converged and need.dispatch and need.dispatch["CAP1"]["steps"]
        )
    assert unsolved == 3 and switched > 5
    assert pp.nets_equal(campus.net, before, check_only_results=False)


def test_an_hour_does_not_depend_on_the_hours_before_it():
    campus, alike = site(), {"BESS1": 1, "PV1": 1, "GEN1": 1}
    some = [rows(hour=dict(HOUR, PV1=0.5 * k), status=alike) for k in range(12)]
    there, back = PreparedFlows(), PreparedFlows()
    first = [solve_cases(campus, r, flows=there) for r in some]
    second = [solve_cases(campus, r, flows=back) for r in reversed(some)][::-1]
    for a, b in zip(first, second):
        for case in a:
            assert a[case].pcc_q_mvar == b[case].pcc_q_mvar
            pd.testing.assert_frame_equal(a[case].bus, b[case].bus, check_exact=True)


def test_the_tables_are_made_once_for_each_state(monkeypatch):
    campus, flows, made = site(), PreparedFlows(), []
    whole = pp.runpp
    monkeypatch.setattr(
        pp, "runpp", lambda net, **o: made.append("recycle" in o) or whole(net, **o)
    )
    for k in range(5):
        solve_cases(campus, rows(hour=dict(HOUR, PV1=float(k))), flows=flows)
    assert (
        made == [False, True] * 3 + [True] * 12
    )  # intact and one for each transformer out


def test_what_needs_the_whole_net_is_refused():
    with pytest.raises(ContractError, match="no inspection"):
        solve_cases(
            site(), rows(), inspect=lambda case, net: None, flows=PreparedFlows()
        )


def test_a_switch_that_moves_gets_its_own_tables():
    campus, flows = site(), PreparedFlows()
    net = campus.net
    mv1, mv2 = (int(net.bus.index[net.bus["name"] == b][0]) for b in ("MV1", "MV2"))
    behind = pp.create_bus(net, 20.0, name="BEHIND")
    net.load["bus"] = behind
    pp.create_switch(net, mv1, behind, et="b", closed=True, name="S1")
    two = pp.create_switch(net, mv2, behind, et="b", closed=False, name="S2")
    at_one = solve_cases(campus, rows(), flows=flows)
    net.switch["closed"] = False
    assert "No supply" in solve_cases(campus, rows(), flows=flows)["intact"].no_supply
    net.switch.at[two, "closed"] = True
    at_two = solve_cases(campus, rows(), flows=flows)
    same(solve_cases(campus, rows()), at_two)
    assert not at_one["intact"].bus["vm_pu"].equals(at_two["intact"].bus["vm_pu"])
    net.switch["closed"] = [True, False]
    same(solve_cases(campus, rows(), flows=flows), at_one)


def test_a_tap_that_moves_gets_its_own_tables():
    campus, flows = site(), PreparedFlows()
    trafo = campus.net.trafo
    trafo["tap_side"], trafo["tap_step_percent"], trafo["tap_neutral"] = "hv", 1.5, 0
    trafo["tap_changer_type"], trafo["tap_step_degree"] = "Ratio", 0.0
    trafo["tap_pos"] = 0
    middle = solve_cases(campus, rows(), flows=flows)
    trafo["tap_pos"] = -4
    raised = solve_cases(campus, rows(), flows=flows)
    same(solve_cases(campus, rows()), raised)
    assert (
        raised["intact"].bus["vm_pu"].max()
        > middle["intact"].bus["vm_pu"].max() + 0.005
    )


def test_an_hour_the_prepared_tables_do_not_solve_is_solved_from_nothing(monkeypatch):
    campus, whole, failed = site(), pp.runpp, []

    def no_shortcut(net, **o):
        if "recycle" in o:
            failed.append(1)
            raise pp.LoadflowNotConverged
        return whole(net, **o)

    plain = solve_cases(campus, rows())
    monkeypatch.setattr(pp, "runpp", no_shortcut)
    same(plain, solve_cases(campus, rows(), flows=PreparedFlows()))
    assert len(failed) == len(plain) and plain["intact"].converged
