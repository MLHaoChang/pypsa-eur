# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""One grid-readiness count (coherence 07, DC-COH-D3 (a)): built once, the PCC
grid checks of the campus run are its after-the-run rows."""

import pytest

from services.adequacy import grid_readiness as G
from services.adequacy.grid_readiness import NO_LIMIT_DETAIL, readiness_count

# Distinct literals so a swapped or dropped addend changes the total.
SUMMARY = {
    "pass": 5,
    "warn": 1,
    "fail": 2,
    "unknown": 3,
    "assumed": 7,
    "red_flags": 3,
    "pass_after_mitigation": 1,
}


def _row(status, detail=""):
    return {"status_with_measures": status, "detail": detail}


def test_before_run_rows_come_from_the_scorecard_summary_and_total_is_the_sum_of_its_buckets():
    c = readiness_count(SUMMARY, None)
    assert c["before_run"] == {
        "red_flags": 3,
        "unknown": 3,
        "assumed": 7,
        "pass": 5,
        "pass_after_mitigation": 1,
        "total": 5 + 1 + 2 + 3,
    }


@pytest.mark.parametrize(
    "bucket,delta", [("pass", 1), ("warn", 10), ("fail", 100), ("unknown", 1000)]
)
def test_each_bucket_adds_to_the_total(bucket, delta):
    more = {**SUMMARY, bucket: SUMMARY[bucket] + delta}
    assert readiness_count(more, None)["before_run"]["total"] == 11 + delta


def test_not_run_is_not_evaluated_never_zero():
    c = readiness_count(SUMMARY, None)
    assert c["after_run"] == {
        "state": "not_run",
        "pass": None,
        "judged": None,
        "without_limit": None,
        "not_checked": None,
    }
    assert c["text"]["guided"] == (
        "3 things to look at, 3 not yet known · 1 pass after battery/UPS"
        " · grid checks fill in after the run"
    )


def test_an_empty_table_is_not_run_too():
    assert readiness_count(SUMMARY, [])["after_run"]["state"] == "not_run"


def test_unreadable_run_is_named_never_zero():
    c = readiness_count(SUMMARY, None, unreadable=True)
    assert c["after_run"] == {
        "state": "unreadable",
        "pass": None,
        "judged": None,
        "without_limit": None,
        "not_checked": None,
    }
    assert c["text"]["expert"].endswith(
        "grid checks could not be read: rerun the study"
    )


def test_ready_counts_only_judged_rows_and_says_why_the_rest_are_left_out():
    rows = [
        _row("pass"),
        _row("pass"),
        _row("fail"),
        _row("unknown", NO_LIMIT_DETAIL),
        _row("unknown", "no PCC P"),
        _row("unknown", "no PCC P"),
    ]
    c = readiness_count(SUMMARY, rows)
    assert c["after_run"] == {
        "state": "ready",
        "pass": 2,
        "judged": 3,
        "without_limit": 1,
        "not_checked": 2,
    }
    assert c["text"]["guided"].endswith("grid checks after the run: 2 of 3 pass")


def test_stale_run_never_reads_ready():
    c = readiness_count(SUMMARY, [_row("pass"), _row("fail")], stale=True)
    assert c["after_run"]["state"] == "stale"
    assert c["text"]["guided"].endswith(
        "grid checks after the run (out of date): 1 of 2 pass"
    )


def test_text_is_built_once_for_every_reader():
    c = readiness_count(SUMMARY, [_row("pass"), _row("fail")])
    assert c["text"]["guided"] == (
        "3 things to look at, 3 not yet known · 1 pass after battery/UPS"
        " · grid checks after the run: 1 of 2 pass"
    )
    assert c["text"]["expert"] == (
        "3 red flags · 3 unknown · 7 assumed · 1 pass after battery/UPS"
        " · grid checks after the run: 1 of 2 pass"
    )
    assert c["text"]["headline"] == "5 of 11 grid-readiness checks pass · 3 red flags"


# ── the after-run source: the invested table wins, a bad file is named ───────
@pytest.fixture
def run_dir(tmp_path, monkeypatch):
    from gridspine.drivers import campus_study as cs
    from services import campus_electrical_service as ce, project_registry

    d = tmp_path / ce.SUBDIR
    (d / "run").mkdir(parents=True)
    monkeypatch.setattr(project_registry, "project_dir", lambda project: tmp_path)
    monkeypatch.setattr(ce, "_stale", lambda project, d_: False)
    return d / "run", cs


def test_the_invested_table_is_preferred_over_the_plain_one(run_dir):
    run, cs = run_dir
    (run / cs.COMPLIANCE_CSV).write_text(
        "check,status_with_measures,detail\na,fail,\nb,fail,\n"
    )
    (run / cs.COMPLIANCE_INVESTED_CSV).write_text(
        "check,status_with_measures,detail\na,pass,\n"
    )
    rows, stale, unreadable = G._campus_after_run("p")
    assert (
        [r["status_with_measures"] for r in rows] == ["pass"]
        and not stale
        and not unreadable
    )


def test_the_plain_table_is_read_when_no_investment_ran(run_dir):
    run, cs = run_dir
    (run / cs.COMPLIANCE_CSV).write_text(
        "check,status_with_measures,detail\na,fail,\nb,pass,\n"
    )
    assert len(G._campus_after_run("p")[0]) == 2


def test_no_run_is_none_and_a_broken_table_is_unreadable(run_dir):
    run, cs = run_dir
    assert G._campus_after_run("p") == (None, False, False)
    (run / cs.COMPLIANCE_CSV).write_bytes(b"")
    assert G._campus_after_run("p") == (None, False, True)
