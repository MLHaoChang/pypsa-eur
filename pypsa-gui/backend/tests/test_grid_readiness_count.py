# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""One grid-readiness count (coherence 07, DC-COH-D3 (a)): built once, the PCC
grid checks of the campus run are its after-the-run rows."""
from services.adequacy.grid_readiness import NO_LIMIT_DETAIL, readiness_count

SUMMARY = {"pass": 5, "warn": 1, "fail": 1, "unknown": 2, "assumed": 3,
           "red_flags": 2, "pass_after_mitigation": 1}


def _row(status, detail=""):
    return {"status_with_measures": status, "detail": detail}


def test_before_run_rows_come_from_the_scorecard_summary():
    c = readiness_count(SUMMARY, None)
    assert c["before_run"] == {"red_flags": 2, "unknown": 2, "assumed": 3, "pass": 5,
                               "pass_after_mitigation": 1, "total": 9}


def test_no_campus_run_says_the_checks_fill_after_the_run():
    c = readiness_count(SUMMARY, None)
    assert c["after_run"] == {"state": "not_run", "pass": 0, "judged": 0,
                              "without_limit": 0, "not_checked": 0}
    assert "grid checks fill in after the run" in c["text"]["guided"]


def test_after_run_rows_are_the_pcc_checks_counted_with_measures():
    rows = [_row("pass"), _row("pass"), _row("fail"), _row("unknown", NO_LIMIT_DETAIL), _row("unknown", "no PCC P")]
    c = readiness_count(SUMMARY, rows)
    assert c["after_run"] == {"state": "ready", "pass": 2, "judged": 3, "without_limit": 1, "not_checked": 1}


def test_stale_run_is_marked_stale():
    assert readiness_count(SUMMARY, [_row("pass")], stale=True)["after_run"]["state"] == "stale"


def test_text_is_built_once_for_every_reader():
    c = readiness_count(SUMMARY, [_row("pass"), _row("fail")])
    assert c["text"]["guided"] == ("2 things to look at, 2 not yet known · 1 pass after battery/UPS"
                                   " · grid checks after the run: 1 of 2 pass")
    assert c["text"]["expert"] == ("2 red flags · 2 unknown · 3 assumed · 1 pass after battery/UPS"
                                   " · grid checks after the run: 1 of 2 pass")
    assert c["text"]["headline"] == "5 of 9 grid-readiness checks pass · 2 red flags"
