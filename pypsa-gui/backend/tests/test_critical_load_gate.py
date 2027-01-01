# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""No reliability pass on a critical load that is too small (E6-04): the gate
itself, on stored results of every shape. ``test_dc_critical_load`` has the
load, the runs and the readers."""

from __future__ import annotations

import json

import pytest


@pytest.mark.parametrize(
    "verdict, note, want",
    [
        ("pass", "short", "inconclusive"),
        ("pass", None, "pass"),
        ("fail", "short", "fail"),
        ("inconclusive", "short", "inconclusive"),
    ],
)
def test_a_stored_pass_is_withheld_and_a_miss_stays(verdict, note, want):
    from services.adequacy.critical_load_gate import withheld_report
    from services.adequacy.eh_review import review_report

    body = {
        "certified": verdict == "pass",
        "sections": {
            "certification": {
                "status": "ok",
                "note": None,
                "payload": {
                    "verdict": verdict,
                    "confident": verdict == "pass",
                    "mc_lole_h": 0.0,
                    "target_lole_h": 1.0,
                    "lole_ci": [0.0, 0.1],
                    "horizon_years": 1.0,
                },
            }
        },
    }
    kept = json.dumps(body)
    out = withheld_report(body, note)
    assert json.dumps(body) == kept
    cert = out["sections"]["certification"]["payload"]
    assert cert["verdict"] == want
    changed = verdict == "pass" and note is not None
    assert (out is body) is not changed
    assert ("critical_load_note" in cert) is changed
    assert out["certified"] is (want == "pass")
    review = review_report(out)
    assert review["summary"].get("critical_load_note") == (note if changed else None)
    if changed:
        assert cert["confident"] is False
        titles = [f["title"] for f in review["findings"]]
        assert "Certification not decided. short" in titles


def test_a_report_without_a_certification_is_left_alone():
    from services.adequacy.critical_load_gate import withheld_report

    for body in (
        {},
        {"sections": {}},
        {"sections": {"certification": {"payload": None}}},
    ):
        assert withheld_report(body, "short") is body


def _stage(period, verdict, hours):
    return {
        "period": period,
        "years": 1.0,
        "lole_h_per_year": hours,
        "lole_ci_h_per_year": [hours / 2, hours * 2],
        "verdict": verdict,
    }


def test_no_period_of_a_staged_plan_shows_a_pass():
    """E4-11 judges the goal in every period, and each says its own word."""
    from services.adequacy.critical_load_gate import FIELD, withheld
    from services.adequacy.lole_verdict import read_stages

    first, last = _stage("2030", "pass", 0.2), _stage("2040", "pass", 0.6)
    cert = {"verdict": "pass", "stages": [first, last], "worst_stage": last}
    held = withheld(cert, "short")
    stages, worst = read_stages(held)
    assert [s["verdict"] for s in stages] == ["inconclusive", "inconclusive"]
    assert worst["period"] == "2040" and worst["verdict"] == "inconclusive"
    assert held["worst_stage"]["verdict"] == held["verdict"] == "inconclusive"
    assert held[FIELD] == "short"
    assert first["verdict"] == cert["verdict"] == "pass"  # the stored one is left

    missed = _stage("2040", "fail", 9.0)
    held = withheld(
        {"verdict": "fail", "stages": [first, missed], "worst_stage": missed}, "short"
    )
    assert [s["verdict"] for s in held["stages"]] == ["inconclusive", "fail"]
    assert held["verdict"] == held["worst_stage"]["verdict"] == "fail"
    assert FIELD not in held  # a miss stays a miss, for its own reason
    # No period passes: nothing to change, and nothing is copied.
    cert = {"verdict": "fail", "stages": [missed], "worst_stage": missed}
    assert withheld(cert, "short") is cert


@pytest.mark.parametrize("odd", [3, "x", [1], [None], {"a": 1}])
def test_a_damaged_period_or_range_never_raises(odd):
    from services.adequacy.critical_load_gate import withheld

    cert = {"verdict": "pass", "stages": odd, "worst_stage": odd, "assumed_ranges": odd}
    held = withheld(cert, "short")
    assert held["verdict"] == "inconclusive"
    assert held["stages"] == odd and held["assumed_ranges"] is None


def _said(verdict):
    """Both cases of one unit on assumed failure data reach the goal."""
    from services.adequacy import range_certificate as RC
    from services.adequacy.assumed_ranges import Bracket

    good, bad = (
        {"lole_h_per_year": h, "lole_ci_h_per_year": [h / 2, 2 * h]} for h in (0.1, 0.6)
    )
    # The engine's own type, so its new fields come along.
    found = Bracket(result={}, good=good, verdict=verdict)
    return RC._said(found, {}, good, bad, verdict=verdict, shared=False)


def test_assumed_failure_data_does_not_call_a_withheld_goal_reached():
    from services.adequacy.critical_load_gate import NEXT, withheld, withheld_goal

    said = _said("pass")
    assert said["text"].startswith("Reliability goal reached")
    held = withheld({"verdict": "pass", "assumed_ranges": said}, "short")
    assert "eached" not in json.dumps(held)
    assert held["assumed_ranges"]["bad_case"] == said["bad_case"]
    goal = {"verdict": "pass", "confident": True, "settle_draws": None}
    goal, said = withheld_goal(goal, said, "short")
    assert goal["verdict"] == "not_confident" and goal["confident"] is False
    assert goal["settle_reason"] == goal["withheld"] == f"short {NEXT}"
    assert "Reached" not in json.dumps(said)


def test_the_check_keeps_a_miss_and_any_other_reason():
    from services.adequacy.critical_load_gate import withheld_goal

    miss = {"verdict": "miss", "settle_draws": None}
    battery = {
        "verdict": "not_confident",
        "settle_draws": None,
        "undecided_by_battery": True,
        "settle_reason": "the goal is met by only one of the two results",
    }
    said = _said("fail")
    for goal in (miss, battery, None):
        assert withheld_goal(goal, said, "short") == (goal, said)
    assert withheld_goal({"verdict": "pass"}, None, "short")[1] is None
    first, last = _stage("2030", "pass", 0.2), _stage("2040", "miss", 9.0)
    staged = {**miss, "stages": [first, last], "worst_stage": last}
    held = withheld_goal(staged, None, "short")[0]
    assert [s["verdict"] for s in held["stages"]] == ["not_confident", "miss"]
    assert held["verdict"] == "miss" and held["worst_stage"] == last
    draws = {"verdict": "not_confident", "settle_draws": 900, "settle_reason": None}
    assert withheld_goal(draws, None, None) == (draws, None)
    held = withheld_goal(draws, None, "short")[0]  # no draw count settles it
    assert held["settle_draws"] is None and held["settle_reason"].startswith("short")


@pytest.mark.parametrize("sections", [None, [], {"certification": "x"}])
def test_a_damaged_certification_beside_a_pass_shows_none(sections):
    from services.adequacy.critical_load_gate import withheld_report

    body = {"certified": True, "sections": sections}
    assert withheld_report(body, "short") == {**body, "certified": False}
    assert withheld_report(body, None) is body


@pytest.mark.parametrize(
    "marker", ["[1]", "3", '{"id": []}', '{"id": "eh_datacenter", "dc_load": 4}']
)
def test_an_odd_set_up_withholds_nothing_and_never_raises(tmp_path, marker):
    from services.adequacy.critical_load_gate import short_note

    (tmp_path / "eh_template.json").write_text(marker)
    assert short_note(tmp_path) is None
