# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""A cable nobody judged does not pass (integrated-design issue 02)."""

import math
from types import SimpleNamespace

import pandas as pd
import pytest

from gridspine.static import campus_invest as ci
from tests.gridspine.test_campus_compliance import campus_compliance, inputs
from tests.gridspine.test_campus_invest import (  # noqa: F401
    H7,
    PROFILE,
    WIDE,
    SizingCriteria,
    cable,
    campus_spec,
    hourly,
    library,
    select_assets,
    tr,
)
from tests.gridspine.test_campus_open_limits import _joint_of


def lib_of(tmp_path):
    return library(
        tmp_path,
        transformers=[tr("T63", 63.0, 1.0e6)],
        cables=[cable("C630", 1.05, 200e3)],
    )


def run(tmp_path, monkeypatch, blank, spec=None):
    """``select_assets`` with CB1's loading taken out of the studies ``blank(call)`` says."""
    real, calls = ci._study, []

    def study(*args, **kw):
        out = real(*args, **kw)
        if blank(len(calls)):
            out.line.loc[out.line["cable"] == "CB1", "loading_pct"] = math.nan
        calls.append(1)
        return out

    monkeypatch.setattr(ci, "_study", study)
    table, sel = hourly((2030, 7, H7, {}))
    return select_assets(
        spec or campus_spec(),
        table,
        sel,
        lib_of(tmp_path),
        WIDE,
        PROFILE,
        SizingCriteria(margin=0.2),
    )


def cable_row(out):
    return out["compliance"].set_index("check").loc["cable_loading"]


@pytest.mark.parametrize(
    "blank,as_is,after",
    [
        (lambda call: True, "unknown", "unknown"),
        (lambda call: call == 0, "unknown", "pass"),  # the measures close the gap
        (lambda call: call > 0, "pass", "unknown"),  # a gap only with the measures
    ],
)
def test_a_cable_without_a_loading_figure_does_not_pass(
    tmp_path, monkeypatch, blank, as_is, after
):
    spec = campus_spec()
    spec["campus"]["cables"]["CB1"]["max_i_ka"]["value"] = (
        5.0  # CB1 itself is wide enough
    )
    out = run(tmp_path, monkeypatch, blank, spec)
    row = cable_row(out)
    assert (row["status_as_is"], row["status_with_measures"]) == (as_is, after)
    named = row["detail"] if as_is == "unknown" else row["detail_with_measures"]
    assert "Not judged: CB1" in named
    assert not any(
        k == "cable" for k in out["investment"]["kind"]
    )  # unknown buys nothing
    assert out["state"].feasible == (after == "pass")


@pytest.mark.parametrize("narrow", [False, True])
def test_the_optimiser_names_the_unjudged_cable_and_does_not_pass_it(
    tmp_path, monkeypatch, narrow
):
    from gridspine.static import campus_milp

    real = campus_milp._compliance

    def compliance(study, *args, **kw):
        study.line.loc[study.line["cable"] == "CB1", "loading_pct"] = math.nan
        return real(study, *args, **kw)

    monkeypatch.setattr(campus_milp, "_compliance", compliance)
    real_c8 = ci._study

    def study(*args, **kw):
        out = real_c8(*args, **kw)
        out.line.loc[out.line["cable"] == "CB1", "loading_pct"] = math.nan
        return out

    monkeypatch.setattr(ci, "_study", study)
    spec = campus_spec()
    if not narrow:
        spec["campus"]["cables"]["CB1"]["max_i_ka"]["value"] = 5.0
    table, sel = hourly((2030, 7, H7, {}))
    out = campus_milp.select_assets_milp(
        spec, table, sel, lib_of(tmp_path), WIDE, PROFILE, SizingCriteria(margin=0.2)
    )
    assert cable_row(out)["status_with_measures"] == "unknown"
    assert [u["need"] for u in out["unresolved"]].count("cable CB1") == 1
    # the same gap on both sides: the costs are compared, and a purchase that is no cheaper does not replace C8's
    assert out["summary"]["reason"].startswith("no AC-feasible point is cheaper")
    assert out["summary"]["milp_cost"] == out["summary"]["c8_cost"]
    assert "set_aside" not in out["summary"]


def test_a_failing_cable_stays_failed_and_the_unjudged_one_is_named(
    tmp_path, monkeypatch
):
    real = ci._study

    def study(*args, **kw):
        out = real(*args, **kw)
        ghost = out.line.iloc[[0]].assign(
            cable="CB1", case="ghost", loading_pct=math.nan
        )
        out.line = pd.concat([out.line, ghost], ignore_index=True)
        out.flows[(2030, 7)]["ghost"] = out.flows[(2030, 7)]["intact"]
        return out

    monkeypatch.setattr(ci, "_study", study)
    table, sel = hourly((2030, 7, H7, {}))
    out = select_assets(
        campus_spec(),
        table,
        sel,
        lib_of(tmp_path),
        WIDE,
        PROFILE,
        SizingCriteria(margin=0.2),
    )
    row = cable_row(out)
    assert row["status_as_is"] == "fail"  # CB1 is overloaded at H7 as drawn
    assert "no loading figure in period 2030 hour 7 ghost" in row["detail"]


def fake(cables, rows, dead=(), open_=(), years=None):
    """A study of cables from bus A with ``rows`` of ``(hour, cable, loading)``."""
    net = SimpleNamespace(
        bus=pd.DataFrame({"name": ["A", "B"]}),
        line=pd.DataFrame({"name": cables, "from_bus": 0, "in_service": True}),
        switch=pd.DataFrame(
            {
                "et": ["l"] * len(open_),
                "closed": False,
                "element": [cables.index(c) for c in open_],
            }
        ),
    )
    line = pd.DataFrame(
        [
            {"period": 2030, "hour": h, "case": "intact", "cable": c, "loading_pct": v}
            for h, c, v in rows
        ],
        columns=["period", "hour", "case", "cable", "loading_pct"],
    )
    flows = {
        (2030, h): {
            "intact": SimpleNamespace(
                converged=True, not_supplied=("A",) if h in dead else ()
            )
        }
        for h in (1, 2)
    }
    return SimpleNamespace(
        campus=SimpleNamespace(net=net, branch_years=years or {}),
        line=line,
        flows=flows,
        reactive={k: SimpleNamespace(converged=True) for k in flows},
    )


NAN = math.nan
TAIL = ", although the load flow was solved and supplies it"


@pytest.mark.parametrize(
    "study,named",
    [
        (
            fake(["C"], [(1, "C", 50.0), (2, "C", NAN)]),
            ["C"],
        ),  # one missing hour counts
        (
            fake(["C"], [(1, "C", 50.0), (2, "C", NAN)], dead=(2,)),
            [],
        ),  # nothing draws there in that hour
        (
            fake(["C"], [(1, "C", NAN), (2, "C", NAN)], dead=(1, 2)),
            ["C"],
        ),  # never supplied: never judged
        (
            fake(["C", "D"], [(1, "C", 50.0), (1, "D", NAN)], open_=("D",)),
            [],
        ),  # a normally open cable
        (fake(["C"], []), ["C"]),  # cables and no result at all
        (
            fake(["C"], [], years={"C": (2040, math.inf)}),
            [],
        ),  # built after every studied year
    ],
)
def test_which_cables_are_not_judged(study, named):
    assert list(ci._cable_gaps(study)) == named


def test_no_cable_is_not_a_gap():
    assert ci._cable_gaps(fake([], [])) == {}


@pytest.mark.parametrize(
    "hours,said",
    [
        ((1,), "C: no loading figure in period 2030 hour 1 intact" + TAIL),
        (
            (1, 2),
            "C: no loading figure in period 2030 hour 1 intact and 1 more case" + TAIL,
        ),
        (
            (1, 2, 2),
            "C: no loading figure in period 2030 hour 1 intact and 2 more cases" + TAIL,
        ),
    ],
)
def test_the_reason_counts_the_cases(hours, said):
    study = fake(["C"], [(1, "C", 50.0), *((h, "C", NAN) for h in hours)])
    assert ci._cable_gaps(study) == {"C": said}


def test_an_unsolved_hour_is_not_named_a_second_time():
    study = fake(["C"], [(1, "C", NAN)])
    study.flows[(2030, 1)]["intact"].converged = False
    assert ci._cable_gaps(study) == {}


@pytest.mark.parametrize(
    "study,why",
    [
        (fake(["C"], [(1, "C", NAN)], dead=(1,)), "its bus is never supplied"),
        (fake(["C"], []), "the load flow gave no result for it"),
    ],
)
def test_a_cable_without_any_figure_says_why(study, why):
    assert ci._cable_gaps(study) == {"C": f"C: no loading figure in any case, {why}"}


def test_an_unjudged_cable_stays_in_the_optimisers_overload_checks(
    tmp_path, monkeypatch
):
    """One hour without a figure does not take the cable out of the search's limits or the other hours' verdicts."""
    spec = campus_spec()
    spec["campus"]["cables"]["CB1"]["max_i_ka"]["value"] = 5.0
    out = run(tmp_path, monkeypatch, lambda call: True, spec)
    assert "CB1" not in out["state"].not_judged
    state = out[
        "state"
    ]  # open like a limit, so the same gap on both sides is compared by cost
    assert (
        state.feasible is False
        and state.else_feasible is True
        and "cable CB1" in state.open_limits
    )
    assert state.stands_against(state.open_limits, 100.0, 50.0)
    assert not state.stands_against(state.open_limits, 40.0, 50.0)
    row = out["investment"].set_index("need").loc["cable CB1"]
    # one row for the cable; nothing is bought for an open limit, so its cost is empty, never 0
    assert row["status"] == "unresolved" and math.isnan(row["capex_eur"])
    assert "Not judged: CB1" in row["reason"]


def test_a_gap_that_only_the_recheck_of_every_hour_sees_keeps_the_search_unfinished(
    tmp_path, monkeypatch
):
    from gridspine.static import campus_joint

    real = campus_joint._compliance

    def compliance(study, *args, **kw):
        study.line.loc[study.line["cable"] == "CB1", "loading_pct"] = math.nan
        return real(study, *args, **kw)

    monkeypatch.setattr(campus_joint, "_compliance", compliance)
    out = _joint_of(tmp_path, PROFILE)  # without the gap the joint choice wins here
    assert (
        out["fallback"] == campus_joint.GAP_ASIDE
    )  # the judged choice stands, though dearer
    assert out["summary"]["finished"] is False and "set_aside" not in out["summary"]


def test_a_cheaper_purchase_the_inner_search_set_aside_for_a_gap_keeps_the_joint_result_unfinished(
    tmp_path, monkeypatch
):
    from gridspine.static import campus_joint, campus_milp

    real = campus_milp._compliance

    def compliance(study, *args, **kw):
        study.line.loc[study.line["cable"] == "CB1", "loading_pct"] = math.nan
        return real(study, *args, **kw)

    monkeypatch.setattr(
        campus_milp, "_compliance", compliance
    )  # every point of the search, not C8's
    out = _joint_of(tmp_path, PROFILE)
    assert out["fallback"] == out["summary"]["reason"] == campus_joint.GAP_ASIDE
    assert out["summary"]["finished"] is False


def test_a_standing_joint_choice_is_not_confirmed_over_a_cheaper_one_set_aside_for_a_gap(
    tmp_path, monkeypatch
):
    from gridspine.static import campus_joint

    real = campus_joint.select_assets_milp
    monkeypatch.setattr(
        campus_joint,
        "select_assets_milp",
        lambda *args, **kw: {**real(*args, **kw), "gap_aside_cost": 0.0},
    )
    out = _joint_of(tmp_path, PROFILE)
    summary = out["summary"]
    assert out["fallback"] is None and summary["finished"] is False
    assert summary["reason"] == summary["set_aside"] == campus_joint.GAP_ASIDE


@pytest.mark.parametrize("s_mva,status", [(3.0, "unknown"), (0.0, "pass")])
def test_a_transformer_without_a_loading_figure_does_not_pass(s_mva, status):
    """0 MVA is what the load flow writes where there is no supply; with power through it the figure is missing."""
    given = inputs()
    trafo = given["trafo"].assign(
        loading_pct=lambda t: t["loading_pct"].clip(upper=90.0)
    )
    name = str(trafo["trafo"].iloc[0])
    extra = trafo.iloc[[0]].assign(loading_pct=NAN, s_mva=s_mva)
    given["trafo"] = pd.concat([trafo, extra], ignore_index=True)
    row = campus_compliance(**given).set_index("check").loc["transformer_loading"]
    assert row["status_as_is"] == status
    assert (f"no loading figure for {name}" in row["detail"]) == (status == "unknown")


def test_a_cable_out_of_service_is_named_apart_and_does_not_turn_the_row_unknown(
    tmp_path, monkeypatch
):
    real = ci._out_of_service
    monkeypatch.setattr(ci, "_out_of_service", lambda study: real(study) | {"CB1"})
    out = run(tmp_path, monkeypatch, lambda call: False)
    row = out["compliance"].set_index("check").loc["cable_loading"]
    assert row["status_with_measures"] == "pass" and row[
        "detail_with_measures"
    ].endswith("Out of service, carries nothing: CB1.")


def test_a_cable_already_named_is_not_listed_twice(tmp_path, monkeypatch):
    out = run(tmp_path, monkeypatch, lambda call: False)
    out = {**out, "unresolved": [{"need": "cable CB1", "reason": "overloaded"}]}
    again = ci.leave_open(out, {"cable CB1": ("cable CB1", "Not judged: CB1.")})
    assert again["unresolved"] == out["unresolved"] and len(again["investment"]) == len(
        out["investment"]
    )
