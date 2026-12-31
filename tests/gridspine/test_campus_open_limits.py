# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
The operator's reactive limits that depend on the active power (a curve or a
power factor). The study sizes and dispatches to the constant limit, so a
purchase that leaves one of them unmet says so as an open need.

By hand: a power factor of 0.95 allows tan(acos 0.95) = 0.32868 Mvar per MW,
8.217 Mvar at 25 MW and 13.147 Mvar at 40 MW.
"""

import dataclasses
import io
import math

import pandas as pd
import pytest

from gridspine.static import campus_joint, campus_milp
from gridspine.static.campus_compliance import (
    REACTIVE_NOT_JUDGED,
    band_distance,
    open_reactive_limits,
)
from gridspine.static.campus_invest import SelectionState, leave_open, select_assets
from gridspine.static.campus_joint import JointLimit, select_joint
from gridspine.static.campus_milp import select_assets_milp
from gridspine.static.campus_reactive import ReactiveRequirement
from tests.gridspine.test_campus_invest import (
    PROFILE,
    comp,
    dark_hours,
    library,
    lowpf_spec,
    tr,
)

REQ = {"q_limit_mvar": 15.0, "p_ref_mw": 50.0}
CURVE = {
    "clause": "c",
    "source": "code",
    "points": [[0.4, -0.1, 0.1], [1.0, -0.2, 0.2]],
}
LAGGING = {"value": 0.95, "clause": "c", "source": "code"}


def _limits(profile, *hours, req=REQ):
    """``hours``: ``(hour, P, Q as is, Q with the purchase)``."""
    q = pd.DataFrame(
        [
            {
                "period": 2030,
                "hour": h,
                "converged": True,
                "q0_mvar": q0,
                "q_final_mvar": qf,
            }
            for h, _, q0, qf in hours
        ]
    )
    pcc = pd.DataFrame(
        [
            {
                "period": 2030,
                "hour": h,
                "case": "intact",
                "p_mw": p,
                "q_mvar": qf,
                "converged": True,
            }
            for h, p, _, qf in hours
        ]
    )
    return open_reactive_limits(q, pcc, req, profile)


def test_a_profile_without_such_a_limit_leaves_nothing_open():
    assert _limits({}, (0, 40, 14.9, 14.9)) == {}
    assert _limits({}, (0, 40, 14.9, 14.9), req={**REQ, "p_ref_mw": None}) == {}


def test_the_reason_compares_mvar_with_mvar_at_the_worst_hour():
    out = _limits({"pf_min_lagging": LAGGING}, (3, 40, 13.0, 13.0), (7, 25, 14.4, 14.4))
    assert out == {
        "power_factor": (
            "reactive",
            "in 2030, hour 7, the power factor limit of 0.95 allows 8.217 Mvar when the site draws reactive power, "
            "but it draws 14.400 Mvar. The study can't size equipment for this limit yet; it uses the constant "
            "limit of 15.00 Mvar.",
        )
    }


def test_the_curve_is_judged_in_both_directions():
    """At 50 MW the curve allows 10 Mvar each way."""
    q = {"q_capability_pq": CURVE}
    assert _limits(q, (0, 50, 10.0, 10.0), (1, 50, -10.0, -10.0)) == {}
    assert (
        "allows 10.000 Mvar when the site draws reactive power, but it draws 10.500 Mvar."
        in _limits(q, (0, 50, 10.5, 10.5))["curve"][1]
    )
    assert (
        "allows 10.000 Mvar when the site supplies reactive power, but it supplies 10.500 Mvar."
        in _limits(q, (0, 50, -10.5, -10.5))["curve"][1]
    )


def test_a_purchase_that_repairs_the_exchange_leaves_nothing_open():
    both = {"q_capability_pq": CURVE, "pf_min_lagging": LAGGING}
    assert _limits(both, (0, 40, 14.0, 5.0)) == {}
    assert set(_limits(both, (0, 40, 14.0, 14.0))) == {"curve", "power_factor"}


def test_the_power_factor_counts_from_a_tenth_of_the_connection_capacity():
    """At 5 of 50 MW a power factor of 0.95 allows 1.643 Mvar; below that power the limit is not judged."""
    pf = {"pf_min_lagging": LAGGING}
    assert set(_limits(pf, (0, 5.0, 3.0, 3.0))) == {"power_factor"}
    assert _limits(pf, (0, 4.9, 3.0, 3.0)) == {}


def test_an_unsolved_hour_does_not_hide_the_hour_that_breaks_a_limit():
    both = {"q_capability_pq": CURVE, "pf_min_lagging": LAGGING}
    out = _limits(both, (0, 40, 14.0, float("nan")), (1, 40, 14.0, 14.0))
    assert set(out) == {"curve", "power_factor"}
    assert all("in 2030, hour 1, " in reason for _, reason in out.values())


def test_a_study_wholly_outside_the_curves_range_says_only_that():
    out = _limits({"q_capability_pq": CURVE}, (4, 10, 1.0, 1.0))
    assert set(out) == {"curve_range"} and "(1 hour outside)" in out["curve_range"][1]


def test_an_hour_outside_the_curves_range_has_its_own_reason():
    curve = {**CURVE, "points": [[0.4, -0.1, 0.1], [1.2, -0.2, 0.2]]}
    out = _limits(
        {"q_capability_pq": curve},
        (0, 50, 1.0, 1.0),
        (4, 10, 1.0, 1.0),
        (5, 12, 1.0, 1.0),
    )
    assert out == {
        "curve_range": (
            REACTIVE_NOT_JUDGED,
            "the operator's curve gives no limit at this power: 10.00 MW in 2030, hour 4; it covers "
            "20.00 to 60.00 MW (2 hours outside)",
        )
    }


@pytest.mark.parametrize(
    "limit, key",
    [
        ({"q_capability_pq": CURVE}, "curve"),
        ({"pf_min_lagging": LAGGING}, "power_factor"),
    ],
)
def test_a_limit_that_cannot_be_judged_stays_open(limit, key):
    out = _limits(limit, (0, 40, 1.0, 1.0), req={**REQ, "p_ref_mw": None})
    assert (
        set(out) == {key}
        and out[key][0] == REACTIVE_NOT_JUDGED
        and "cannot be judged: connection capacity (P_ref) unknown" in out[key][1]
    )


def test_a_limit_not_judged_does_not_read_as_one_not_met():
    """The row that says nothing is needed stays true for one that could not be judged."""
    columns = ["need", "status", "reason", "existing", "kind", "units", "capex_eur"]
    row = dict(zip(columns, ["reactive", "not_needed", "", False, "none", 0, 0.0]))
    out = {
        "investment": pd.DataFrame([row], columns=columns),
        "unresolved": [],
        "cost": pd.DataFrame({"period": [2030]}),
    }
    judged, unknown = ("reactive", "over"), (REACTIVE_NOT_JUDGED, "no limit")
    got = leave_open(out, {"curve_range": unknown})["investment"]
    assert list(got["need"]) == ["reactive", REACTIVE_NOT_JUDGED]
    assert list(got["status"]) == ["not_needed", "unresolved"]
    both = leave_open(out, {"curve_range": unknown, "power_factor": judged})
    assert list(both["investment"]["reason"]) == ["over", "no limit"]
    assert [u["need"] for u in both["unresolved"]] == ["reactive", REACTIVE_NOT_JUDGED]


# --- whole studies ----------------------------------------------------------


def _site(tmp_path, **profile):
    """25 MW at power factor 0.85: 17.3 Mvar at the connection, banks of 2.5 and 10 Mvar."""
    lib = library(
        tmp_path,
        transformers=[tr("T40", 40.0, 0.8e6)],
        capacitor_banks=[
            comp("capacitor_banks", "CAP2p5", 2.5, 100e3),
            comp("capacitor_banks", "CAP10", 10.0, 500e3),
        ],
    )
    table, sel = dark_hours((2030, 25.0))
    return lowpf_spec(), table, sel, lib, {**PROFILE, **profile}


def _band(p_ref=50.0, limit=15.0):
    return ReactiveRequirement(limit, "c", "code", p_ref)


def test_the_bank_for_the_constant_limit_leaves_the_power_factor_open(tmp_path):
    spec, table, sel, lib, profile = _site(tmp_path, pf_min_lagging=LAGGING)
    out = select_assets(spec, table, sel, lib, _band(), profile)
    inv = out["investment"]
    bank = inv[inv["need"] == "reactive"].iloc[0]
    assert (bank["library_id"], bank["units"], bank["status"]) == (
        "CAP2p5",
        1,
        "chosen",
    )
    (need,) = out["unresolved"]
    assert need["need"] == "reactive" and "power factor limit of 0.95" in need["reason"]
    assert "constant limit of 15.00 Mvar" in need["reason"]
    assert not out["state"].feasible
    without = select_assets(spec, table, sel, lib, _band(), PROFILE)
    assert without["unresolved"] == [] and without["state"].feasible
    pd.testing.assert_frame_equal(
        inv.iloc[:-1], without["investment"], check_dtype=False
    )
    assert inv.iloc[-1][["need", "status", "reason", "units"]].tolist() == [
        "reactive",
        "unresolved",
        need["reason"],
        0,
    ]
    pd.testing.assert_frame_equal(out["cost"], without["cost"])


def test_a_site_inside_the_constant_limit_can_break_the_curve_without_any_purchase(
    tmp_path,
):
    spec, table, sel, lib, profile = _site(tmp_path, q_capability_pq=CURVE)
    out = select_assets(spec, table, sel, lib, _band(limit=20.0), profile)
    inv = out["investment"].set_index("need")
    assert inv.at["reactive", "status"] == "unresolved"
    (need,) = out["unresolved"]
    assert "the operator's curve allows" in need["reason"]
    assert inv.at["reactive", "reason"] == need["reason"]


def test_the_joint_choice_with_an_open_limit_names_it_and_is_not_finished(tmp_path):
    spec, table, sel, lib, profile = _site(tmp_path, pf_min_lagging=LAGGING)
    hours = list(sel.itertuples(index=False, name=None))
    out = select_joint(spec, table, hours, hours, lib, _band(), profile)
    assert [u["need"] for u in out["unresolved"]] == ["reactive"]
    assert out["investment"].iloc[-1]["status"] == "unresolved"
    assert (
        out["summary"]["stop"] in ("converged", "delta_floor")
        and not out["summary"]["finished"]
    )
    out = select_joint(spec, table, hours, hours, lib, _band(), PROFILE)
    assert out["unresolved"] == [] and out["summary"]["finished"]


def test_the_loops_own_result_names_the_open_limit(tmp_path):
    """The loop finds the transformer that the least-cost choice misses and still leaves the curve open."""
    from tests.gridspine.test_campus_milp import joint_case

    spec, table, sel, lib, req = joint_case(tmp_path)
    req = dataclasses.replace(req, p_ref_mw=50.0)
    tight = {
        **CURVE,
        "points": [[0.0, -0.001, 0.001], [2.0, -0.001, 0.001]],
    }
    out = select_assets_milp(
        spec, table, sel, lib, req, {**PROFILE, "q_capability_pq": tight}
    )
    assert out["fallback"] is None
    assert [u["need"] for u in out["unresolved"]] == ["reactive"]
    assert out["investment"].iloc[-1]["status"] == "unresolved"
    assert out["scope"]["band_distance"][0]["band_mvar"] == pytest.approx(0.05)
    assert list(out["history"].columns)[:3] == ["iteration", "need", "from"]
    assert out["short_circuit"] is not None and len(out["short_circuit"])
    assert "lifetime_a" not in out["investment"]
    # the distance is that of this purchase, not of the least-cost choice it replaces
    limits = {"q_limit_mvar": req.q_limit_mvar, "p_ref_mw": 50.0}
    own = band_distance(out["pcc"], limits, {**PROFILE, "q_capability_pq": tight})
    assert out["scope"]["band_distance"] == own
    least = select_assets(
        spec, table, sel, lib, req, {**PROFILE, "q_capability_pq": tight}
    )
    assert least["scope"]["band_distance"] != own


def test_a_limit_not_judged_stays_an_unmet_need_of_the_whole_study(tmp_path):
    """The curve starts above the site's power: no purchase is called complete, in either method."""
    high = {**CURVE, "points": [[3.0, -0.5, 0.5], [4.0, -0.5, 0.5]]}
    out = _joint_of(tmp_path, {**PROFILE, "q_capability_pq": high})
    assert [u["need"] for u in out["unresolved"]] == [REACTIVE_NOT_JUDGED]
    rows = out["investment"].set_index("need")
    assert rows.at[REACTIVE_NOT_JUDGED, "status"] == "unresolved"
    assert REACTIVE_NOT_JUDGED not in set(out["comparison"]["need"])
    assert out["summary"]["finished"] is False and not out["summary"]["c8_feasible"]


def _joint_of(tmp_path, profile, **kwargs):
    from tests.gridspine.test_campus_milp import joint_case

    spec, table, sel, lib, req = joint_case(tmp_path)
    hours = list(sel.itertuples(index=False, name=None))
    req = dataclasses.replace(req, p_ref_mw=50.0)
    return select_joint(spec, table, hours, hours, lib, req, profile, **kwargs)


def test_a_joint_purchase_that_wins_still_names_its_open_limit(tmp_path):
    tight = {**CURVE, "points": [[0.0, -0.001, 0.001], [2.0, -0.001, 0.001]]}
    out = _joint_of(tmp_path, {**PROFILE, "q_capability_pq": tight})
    assert out["fallback"] is None and not out["summary"]["finished"]
    assert [u["need"] for u in out["unresolved"]] == ["reactive"]
    assert out["investment"].iloc[-1]["status"] == "unresolved"


def test_a_cheaper_joint_purchase_that_opens_a_limit_does_not_replace_the_least_cost_one(
    tmp_path, monkeypatch
):
    """Only the check of the joint purchase finds the limit open: the round's, then the final one."""
    broken = {"curve": ("reactive", "open")}
    monkeypatch.setattr(campus_joint, "study_open_limits", lambda *a: broken)
    out = _joint_of(tmp_path, PROFILE)
    assert out["fallback"] == campus_milp.SET_ASIDE
    assert out["unresolved"] == [] and not out["summary"]["finished"]
    monkeypatch.setattr(campus_milp, "study_open_limits", lambda *a: broken)
    from tests.gridspine.test_campus_milp import joint_case

    loop = select_assets_milp(*joint_case(tmp_path), PROFILE)
    assert loop["fallback"] == campus_milp.SET_ASIDE


def _with_a_small_bank(tmp_path):
    """``joint_case`` and its library with a bank that brings the dearer transformer to 17.38 Mvar with two units."""
    from tests.gridspine.test_campus_milp import CAP, TA, TB, joint_case

    spec, table, sel, _, req = joint_case(tmp_path)
    lib = library(
        tmp_path,
        transformers=[tr(i, s, capex, vk=vk) for i, s, vk, capex in (TA, TB)],
        capacitor_banks=[
            comp("capacitor_banks", CAP[0], CAP[1], CAP[3], steps=CAP[2]),
            comp("capacitor_banks", "CAP025", 0.25, 30_000.0),
        ],
    )
    return spec, table, sel, lib, dataclasses.replace(req, p_ref_mw=50.0)


def test_a_search_that_set_a_cheaper_purchase_aside_does_not_confirm_the_cost(tmp_path):
    """
    The joint optimisation does not know the curve: it proposes a purchase
    that breaks it and never looks for the one that keeps it. With the same
    17.65 Mvar as the constant limit it finds that one, cheaper than the least-cost choice.
    """
    spec, table, sel, lib, req = _with_a_small_bank(tmp_path)
    hours = list(sel.itertuples(index=False, name=None))
    flat = {
        **CURVE,
        "points": [[0.0, -17.65 / 50, 17.65 / 50], [2.0, -17.65 / 50, 17.65 / 50]],
    }
    curve = {**PROFILE, "q_capability_pq": flat}
    out = select_joint(spec, table, hours, hours, lib, req, curve)
    s = out["summary"]
    assert out["unresolved"] == [] and s["stop"] in ("converged", "delta_floor")
    assert out["fallback"] == campus_milp.SET_ASIDE and s["finished"] is False
    loop = select_assets_milp(spec, table, sel, lib, req, curve)
    assert loop["fallback"] == campus_milp.SET_ASIDE

    known = dataclasses.replace(req, q_limit_mvar=17.65)
    best = select_joint(spec, table, hours, hours, lib, known, PROFILE)
    assert best["fallback"] is None and best["summary"]["finished"] is True
    assert best["summary"]["milp_cost"] < s["milp_cost"] - 10_000


@pytest.mark.parametrize(
    "cost, confirmed", [(1.0, False), (math.inf, True), (1e9, True)]
)
def test_a_joint_purchase_is_confirmed_unless_a_cheaper_one_was_set_aside(
    tmp_path, monkeypatch, cost, confirmed
):
    search = campus_joint.select_assets_milp
    monkeypatch.setattr(
        campus_joint,
        "select_assets_milp",
        lambda *a, **k: {**search(*a, **k), "set_aside_cost": cost},
    )
    out = _joint_of(tmp_path, PROFILE)
    assert out["fallback"] is None and out["summary"]["finished"] is confirmed
    assert ("set_aside" in out["summary"]) is not confirmed


def test_a_search_at_its_time_limit_is_not_finished(tmp_path):
    out = _joint_of(tmp_path, PROFILE, limit=JointLimit(seconds=0.0))
    assert out["summary"]["stop"] == "limit" and out["unresolved"] == []
    assert not out["summary"]["finished"]


def _state(open_limits, sound=True):
    names = [f.name for f in dataclasses.fields(SelectionState)]
    return SelectionState(
        **{
            **dict.fromkeys(names),
            "open_limits": frozenset(open_limits),
            "else_feasible": sound,
        }
    )


@pytest.mark.parametrize(
    "own, other, cost, stands",
    [
        ((), (), 90, False),  # the same limits: the cheaper one
        ((), (), 100, True),
        ((), (), 99, True),  # one currency unit a year is no difference
        ((), (), 98.9, False),
        (("curve",), ("curve",), 90, False),
        (("curve",), ("curve",), 110, True),
        (("curve",), (), 110, False),  # the dearer joint choice keeps the curve
        ((), ("curve",), 50, True),  # the cheaper joint choice breaks it
        (("curve",), ("power_factor",), 50, True),
    ],
)
def test_costs_are_compared_only_when_the_same_limits_stay_open(
    own, other, cost, stands
):
    assert _state(own).stands_against(frozenset(other), cost, 100) is stands
    assert not _state(own, sound=False).stands_against(frozenset(other), cost, 100)


def test_the_loop_prefers_the_point_that_keeps_more_limits(monkeypatch):
    monkeypatch.setattr(
        campus_milp, "study_open_limits", lambda study, req, profile: study
    )
    prob = type("P", (), {"req": None, "st": type("S", (), {"profile": {}})})

    def rank(open_limits, cost):
        point = type("E", (), {"study": dict.fromkeys(open_limits, ""), "cost": cost})
        return campus_milp._rank(prob, point)

    assert rank([], 200) < rank(["curve"], 100) < rank(["curve"], 150)


@pytest.mark.parametrize("plant", [False, True])
@pytest.mark.parametrize(
    "profile, limit, rows",
    [({"q_capability_pq": CURVE}, 20.0, 1), ({"pf_min_lagging": LAGGING}, 15.0, 2)],
)
def test_an_operators_limit_left_open_is_never_for_the_limit_of_demand_sites_only(
    tmp_path, plant, profile, limit, rows
):
    """
    GK on #3269: the row added for an open limit had no value in ``demand_limit_only``, which read as true.
    Both ways a limit is left open: on the idle row (the curve) and on a row of its own (beside the bank).
    """
    spec, table, sel, lib, profile = _site(tmp_path, **profile)
    spec["campus"]["pcc"]["generating_plant"] = plant
    out = select_assets(spec, table, sel, lib, _band(limit=limit), profile)
    inv = out["investment"]
    assert len(inv[inv["need"] == "reactive"]) == rows
    assert inv["demand_limit_only"].dtype == bool
    left = inv[(inv["need"] == "reactive") & (inv["status"] == "unresolved")]
    assert len(left) == 1 and not left["demand_limit_only"].any()
    # as the app reads it: from the stored table
    stored = pd.read_csv(io.StringIO(inv.to_csv(index=False)))
    assert not stored["demand_limit_only"].astype(str).str.lower().eq("true").any()
    (need,) = out["unresolved"]
    assert "demand_limit_only" not in need
