"""A cable pass judged before a missing loading counted reads as out of date."""

from __future__ import annotations

import json

import pytest

from services import campus_electrical_service as ce


@pytest.mark.parametrize("stored, stale", [(None, True), (1, True), (2, False)])
def test_a_cable_pass_judged_before_missing_loading_counted_is_stale(
    tmp_path, stored, stale
):
    run = tmp_path / "run"
    run.mkdir()
    (run / ce.cs.COMPLIANCE_INVESTED_CSV).write_text(
        "check,status_as_is,status_with_measures,detail\ncable_loading,pass,pass,CB1: 40 %\n"
    )
    (run / ce.cs.INVEST_SCOPE_JSON).write_text(
        json.dumps({} if stored is None else {"cable_judging": stored})
    )
    assert ce.pin_stale("cable rule", ce._cable_rule_pins(run)) is stale


def test_a_campus_without_a_cable_is_not_stale_for_the_cable_rule(tmp_path):
    (tmp_path / ce.cs.COMPLIANCE_INVESTED_CSV).write_text(
        "check,status_as_is,status_with_measures,detail\ncable_loading,pass,pass,no cable\n"
    )
    assert ce._cable_rule_pins(tmp_path) == []


@pytest.mark.parametrize(
    "rows, pinned",
    [
        (
            "cable_loading,fail,unknown,CB1: 140 %\nvoltage,pass,pass,fine\n",
            False,
        ),  # no cable pass to doubt
        ("cable_loading,fail,pass,CB1: 140 %\n", True),  # a pass with the measures
        ("cable_loading,pass,fail,CB1: 40 %\n", True),
        ("voltage,pass,pass,fine\n", False),
        (None, False),  # the run did not buy
    ],
)
def test_only_a_stored_cable_pass_is_doubted(tmp_path, rows, pinned):
    if rows is not None:
        (tmp_path / ce.cs.COMPLIANCE_INVESTED_CSV).write_text(
            "check,status_as_is,status_with_measures,detail\n" + rows
        )
    assert bool(ce._cable_rule_pins(tmp_path)) is pinned


def test_the_cable_rule_marker_is_not_shown():
    assert ce._shown_scope({"cable_judging": 2, "pcc_switchgear": "campus"}) == {
        "pcc_switchgear": "campus"
    }
    assert ce._shown_scope(None) is None


def test_an_optimisation_with_an_older_cable_pass_is_stale(tmp_path, monkeypatch):
    milp = tmp_path / ce.MILP_SUBDIR
    milp.mkdir()
    (milp / ce.MILP_SUMMARY_FILE).write_text('{"summary": {}}')
    (milp / ce.cs.COMPLIANCE_INVESTED_CSV).write_text(
        "check,status_as_is,status_with_measures,detail\ncable_loading,pass,pass,CB1: 40 %\n"
    )
    monkeypatch.setattr(ce, "_stale", lambda project, d: False)
    monkeypatch.setattr(ce, "hours_out_of_date", lambda summary: False)
    (milp / ce.MILP_BASIS_FILE).write_text(json.dumps({"settings": {}, "inputs": {}}))
    (tmp_path / ce.SETTINGS_FILE).write_text("{}")
    assert ce._milp_stale(None, tmp_path, rules=False) is True
    (milp / ce.cs.INVEST_SCOPE_JSON).write_text(
        json.dumps({"cable_judging": ce.CABLE_JUDGING_RULE})
    )
    assert ce._milp_stale(None, tmp_path, rules=False) is False


@pytest.mark.parametrize(
    "campus,doubted",
    [
        ("campus: {cables: {CB1: {}}}", False),
        ("campus: {cables: {CB1: {build_year: {value: 2030}}}}", True),
        ("campus: {switches: [{name: S1}]}", True),
        ("campus: [", True),
    ],
)
def test_only_a_campus_that_can_leave_a_cable_without_supply_is_doubted(
    tmp_path, campus, doubted
):
    (tmp_path / ce.CAMPUS_FILE).write_text(campus)
    assert ce._cables_can_lack_supply(tmp_path / ce.CAMPUS_FILE) is doubted
