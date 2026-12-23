"""
The PCC exchange a site has with the equipment it owns (``campus_compliance.own_exchange``, E6-01).

Checked against the power flow itself: ``reactive_need(residual=False)`` solves the same hour with the site's own
inverters and banks and no compensation still to be bought.
"""

import math

import pandas as pd
import pytest

from gridspine.ingest.campus import build_campus
from gridspine.static.campus_compliance import Q_TOL, own_exchange
from gridspine.static.campus_reactive import (
    ReactiveRequirement,
    proposed_entries,
    reactive_need,
)
from tests.gridspine.test_campus import campus_spec
from tests.gridspine.test_campus_flow import HOUR, rows
from tests.gridspine.test_campus_reactive import (
    DARK,
    DARK_HOUR,
    comp_campus,
    lowpf_campus,
)

COLUMNS = ("converged", "q0_mvar", "q_final_mvar", "q_inverters_mvar", "q_comp_mvar")


def table(*results):
    return pd.DataFrame(
        [
            {"period": 2030, "hour": h, **{c: getattr(r, c) for c in COLUMNS}}
            for h, r in enumerate(results)
        ]
    )


def exporting(*comp):
    """A campus whose long cable pushes 8.4 Mvar into the grid, every inverter at full active power."""
    spec = campus_spec()
    spec["campus"]["cables"]["CB1"]["c_nf_per_km"]["value"] = 4000.0
    spec["campus"]["cables"]["CB1"]["length_km"]["value"] = 20.0
    for uid in ("BESS1", "PV1", "GEN1"):
        spec["campus"]["units"][uid]["s_mva"]["value"] = spec["campus"]["units"][uid][
            "p_mw"
        ]["value"]
    spec["campus"]["compensation"] = list(comp)
    return build_campus(spec), rows(
        hour=dict(HOUR, DC_LOAD=-2.0, BESS1=20.0, PV1=15.0, GEN1=10.0)
    )


def bank(name, kind, q, steps=1):
    # Only a capacitor bank has steps in the campus file.
    return {
        "name": name,
        "bus": "MV1",
        "kind": kind,
        "q_mvar": {"value": q, "source": "assumed"},
        **({"steps": steps} if kind == "capacitor_bank" else {}),
    }


def too_little():
    return lowpf_campus(pf=0.7), rows(), 2.0


def too_much():
    return *exporting(), 1.0


@pytest.mark.parametrize("case, sign", [(too_little, 1), (too_much, -1)])
def test_the_exchange_is_the_power_flows_own_without_what_is_still_to_be_bought(
    case, sign
):
    camp, hour, lim = case()
    req = ReactiveRequirement(lim, "c", "code")
    own = own_exchange(table(reactive_need(camp, hour, req)), lim)
    solved = reactive_need(camp, hour, req, residual=False).q_final_mvar
    assert own.status == "fail" and own.q_mvar * sign > lim and solved * sign > lim
    # About, not exactly: the transformer's own reactive losses move with the flow.
    assert own.q_mvar == pytest.approx(solved, rel=0.08)


@pytest.mark.parametrize(
    "kind, camp, hour, lim",
    [
        (
            "capacitor_bank",
            lambda *c: comp_campus(*c),
            rows(hour=DARK_HOUR, status=DARK),
            15.0,
        ),
        ("shunt_reactor", lambda *c: exporting(*c)[0], exporting()[1], 1.0),
    ],
)
def test_the_bank_that_is_still_needed_turns_the_site_to_pass_once_it_has_it(
    kind, camp, hour, lim
):
    req = ReactiveRequirement(lim, "c", "code")
    before = reactive_need(camp(), hour, req)
    assert own_exchange(table(before), lim).status == "fail"
    size = math.ceil(abs(before.q_comp_mvar))
    after = reactive_need(camp(bank("NEW", kind, float(size))), hour, req)
    got = own_exchange(table(after), lim)
    assert got.status == "pass" and abs(got.q_mvar) <= lim + Q_TOL
    assert after.q0_mvar == pytest.approx(
        before.q0_mvar
    )  # why q0 can't be the site as it is


def test_a_step_larger_than_the_band_overshoots_and_fails_on_the_other_side():
    camp, hour = exporting(
        bank("SR1", "shunt_reactor", 10.0)
    )  # 8.4 Mvar out, 1 Mvar band
    res = reactive_need(camp, hour, ReactiveRequirement(1.0, "c", "code"))
    solved = reactive_need(
        camp, hour, ReactiveRequirement(1.0, "c", "code"), residual=False
    ).q_final_mvar
    got = own_exchange(table(res), 1.0)
    assert got.status == "fail" and got.q_mvar * res.q0_mvar < 0
    assert got.q_mvar == pytest.approx(solved, rel=0.08)


def frame(*hours):
    """``(converged, q_final, q_comp, q_inverters)`` an hour."""
    return pd.DataFrame(
        [
            {
                "period": 2030,
                "hour": h,
                "converged": ok,
                "q0_mvar": 99.0,
                "q_final_mvar": q,
                "q_comp_mvar": c,
                "q_inverters_mvar": inv,
            }
            for h, (ok, q, c, inv) in enumerate(hours)
        ]
    )


def test_the_worst_hour_names_itself_and_what_its_inverters_supply():
    got = own_exchange(
        frame(
            (True, 5.0, 0.0, 1.0), (True, 19.2, 10.8, 7.0), (True, -19.2, -3.0, -2.0)
        ),
        19.2,
    )
    assert got == ("fail", 30.0, 2030, 1, 7.0, ())


def test_the_worst_hour_can_be_one_in_which_the_site_supplies_the_grid():
    got = own_exchange(
        frame((True, 5.0, 0.0, 1.0), (True, -25.0, 0.0, -2.0)),
        19.2,
    )
    assert got == ("fail", -25.0, 2030, 1, -2.0, ())


def test_an_unsolved_hour_never_passes_and_never_hides_a_failure():
    nan = float("nan")
    unsolved = (False, nan, 0.0, 0.0)
    assert own_exchange(frame((True, 5.0, 0.0, 0.0), unsolved), 19.2)[:1] == (
        "unknown",
    )
    assert own_exchange(frame((True, 5.0, 0.0, 0.0), unsolved), 19.2).unsolved == (
        (2030, 1),
    )
    assert own_exchange(frame((True, 19.2, 1.0, 0.0), unsolved), 19.2).status == "fail"
    # solved by its own word, but without a figure
    for bare in ((True, nan, 0.0, 0.0), (True, 5.0, nan, 0.0)):
        got = own_exchange(frame((True, 5.0, 0.0, 0.0), bare), 19.2)
        assert (got.status, got.q_mvar, got.unsolved) == ("unknown", 5.0, ((2030, 1),))
        assert own_exchange(frame(bare), 19.2).hour is None
    got = own_exchange(frame(unsolved), 19.2)
    assert got.status == "unknown" and got.hour is None and math.isnan(got.q_mvar)


@pytest.mark.parametrize(
    "q, status",
    [
        (19.2 + Q_TOL / 2, "pass"),
        (-19.2 - Q_TOL / 2, "pass"),
        (19.2 + 2 * Q_TOL, "fail"),
        (-19.2 - 2 * Q_TOL, "fail"),
    ],
)
def test_the_band_edge_has_the_solvers_tolerance(q, status):
    assert own_exchange(frame((True, q, 0.0, 0.0)), 19.2).status == status


def proposal(cap, ind, lim, taken=()):
    comp = pd.DataFrame(
        {"direction": ["capacitive", "inductive"], "recommended_mvar": [cap, ind]}
    )
    return proposed_entries(comp, lim, "MV1", taken)


def test_no_step_of_a_proposed_bank_can_jump_across_the_band():
    (cap,) = proposal(13.0, 0.0, 5.0)
    assert (cap["kind"], cap["q_mvar"]["value"], cap["steps"]) == (
        "capacitor_bank",
        13.0,
        3,
    )
    reactors = proposal(0.0, 13.0, 5.0, taken={"REACTOR2"})
    assert [r["name"] for r in reactors] == ["REACTOR1", "REACTOR3", "REACTOR4"]
    assert all(r["kind"] == "shunt_reactor" and "steps" not in r for r in reactors)
    assert 13.0 <= sum(r["q_mvar"]["value"] for r in reactors) <= 13.01
    assert [e["kind"] for e in proposal(4.0, 4.0, 5.0)] == [
        "capacitor_bank",
        "shunt_reactor",
    ]
    assert proposal(5.0, 0.0, 5.0)[0]["steps"] == 1 and proposal(0.0, 0.0, 5.0) == []


@pytest.mark.parametrize("lim", [0.0, 0.1])
@pytest.mark.parametrize("cap, ind", [(9.0, 4.0), (4.0, 9.0)])
def test_a_band_too_narrow_for_steps_gets_a_statcom(lim, cap, ind):
    """It covers the larger of the two directions."""
    assert proposal(cap, ind, lim) == [
        {
            "name": "STATCOM1",
            "bus": "MV1",
            "kind": "statcom",
            "q_mvar": {"value": 9.0, "source": "assumed"},
        }
    ]


def test_a_bank_of_the_most_steps_allowed_is_still_a_bank():
    comp = pd.DataFrame(
        {"direction": ["capacitive", "inductive"], "recommended_mvar": [20.0, 0.0]}
    )
    (e,) = proposed_entries(comp, 1.0, "MV1")
    assert (e["kind"], e["steps"]) == ("capacitor_bank", 20)
    (e,) = proposed_entries(comp, 0.99, "MV1")
    assert e["kind"] == "statcom"


def test_every_proposed_entry_is_one_the_campus_file_takes():
    for q in ((13.0, 0.0, 5.0), (0.0, 13.0, 5.0), (9.0, 4.0, 0.0)):
        assert len(comp_campus(*proposal(*q)).compensation) == len(proposal(*q))
