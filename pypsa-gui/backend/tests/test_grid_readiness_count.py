# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""One grid-readiness count (coherence 07, DC-COH-D3 (a)): built once, the PCC
grid checks of the campus run are its after-the-run rows."""

import pytest

from services.adequacy import grid_readiness as G
from gridspine.static.campus_compliance import NO_LIMIT as NO_LIMIT_DETAIL
from gridspine.static.unbalance import NO_LIMIT as NO_UNBALANCE_LIMIT
from services.adequacy.grid_readiness import readiness_count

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
        "not_decided": None,
        "not_checked": None,
    }
    assert c["text"]["guided"] == (
        "3 things to look at · 3 not yet known · 1 pass with the battery or UPS"
        " · grid study not run yet"
    )


def test_unreadable_wins_over_rows_that_were_read():
    c = readiness_count(SUMMARY, [_row("pass")], unreadable=True)
    assert c["after_run"]["state"] == "unreadable" and c["after_run"]["pass"] is None


def test_an_empty_table_is_not_run_too():
    assert readiness_count(SUMMARY, [])["after_run"]["state"] == "not_run"


def test_unreadable_run_is_named_never_zero():
    c = readiness_count(SUMMARY, None, unreadable=True)
    assert c["after_run"] == {
        "state": "unreadable",
        "pass": None,
        "judged": None,
        "without_limit": None,
        "not_decided": None,
        "not_checked": None,
    }
    assert c["text"]["expert"].endswith(
        "grid checks could not be read: run the study again"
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
        "not_decided": 0,
        "not_checked": 2,
    }
    assert c["text"]["guided"].endswith(
        "grid checks after the run: 2 of 3 pass, 2 not judged"
    )


def test_blank_nan_or_unknown_status_is_never_judged():
    rows = [
        _row("pass"),
        _row(""),
        _row(float("nan")),
        _row(None),
        _row("unknown", NO_LIMIT_DETAIL),
        _row("unknown", NO_UNBALANCE_LIMIT + " for this bus"),
        _row("fail"),
    ]
    a = readiness_count(SUMMARY, rows)["after_run"]
    assert a == {
        "state": "ready",
        "pass": 1,
        "judged": 2,
        "without_limit": 2,
        "not_decided": 0,
        "not_checked": 3,
    }


def test_a_check_between_the_two_ends_of_the_motors_is_counted_by_itself():
    """MOTOR-RANGE-1: it was checked, so it is not "not checked", and it is no pass."""
    c = readiness_count(SUMMARY, [_row("pass"), _row("not_decided"), _row("unknown")])
    a = c["after_run"]
    assert (a["pass"], a["judged"], a["not_decided"], a["not_checked"]) == (1, 1, 1, 1)
    assert c["text"]["guided"].endswith(
        "1 of 1 pass, 1 not decided until the motors are stated, 1 not judged"
    )


def test_stale_run_never_reads_ready():
    c = readiness_count(SUMMARY, [_row("pass"), _row("fail")], stale=True)
    assert c["after_run"]["state"] == "stale"
    assert c["text"]["guided"].endswith(
        "grid checks after the run (out of date): 1 of 2 pass"
    )


def test_text_is_built_once_for_every_reader():
    c = readiness_count(SUMMARY, [_row("pass"), _row("fail")])
    assert c["text"]["guided"] == (
        "3 things to look at · 3 not yet known · 1 pass with the battery or UPS"
        " · grid checks after the run: 1 of 2 pass"
    )
    assert c["text"]["expert"] == (
        "3 red flags · 3 unknown · 7 assumed · 1 pass with the battery or UPS"
        " · grid checks after the run: 1 of 2 pass"
    )
    assert c["text"]["headline"] == (
        "5 of 11 grid-readiness checks pass · 3 red flags"
        " · grid checks after the run: 1 of 2 pass"
    )


@pytest.mark.parametrize(
    "rows, over, says",
    [
        (None, {}, "grid study not run yet"),
        ([_row("fail")], {}, "grid checks after the run: 0 of 1 pass"),
        (
            [_row("fail")],
            {"stale": True},
            "grid checks after the run (out of date): 0 of 1 pass",
        ),
        ([_row("unknown")], {}, "grid checks after the run: none could be judged"),
        (
            [_row("pass")] * 2 + [_row("unknown")] * 8,
            {},
            "grid checks after the run: 2 of 2 pass, 8 not judged",
        ),
        (
            [_row("pass")] * 2 + [_row("unknown")] * 8,
            {"stale": True},
            "grid checks after the run (out of date): 2 of 2 pass, 8 not judged",
        ),
        (
            [_row("pass"), _row("unknown", NO_LIMIT_DETAIL)],
            {},
            "grid checks after the run: 1 of 1 pass",
        ),
        (
            [_row("unknown")],
            {"stale": True},
            "grid checks after the run (out of date): none could be judged",
        ),
        (
            None,
            {"unreadable": True},
            "grid checks could not be read: run the study again",
        ),
    ],
)
def test_every_sentence_says_how_the_checks_after_the_run_stand(rows, over, says):
    """E6-12: the Results Summary read "5 of 7 pass" while checks after the run failed."""
    text = readiness_count(SUMMARY | {"red_flags": 0}, rows, **over)["text"]
    assert {k: v.endswith(f" · {says}") for k, v in text.items()} == dict.fromkeys(
        ("guided", "expert", "headline"), True
    )


# ── the after-run source: the invested table wins, a bad file is named ───────
@pytest.fixture
def run_dir(tmp_path, monkeypatch):
    from gridspine.drivers import campus_study as cs
    from services import campus_electrical_service as ce, project_registry

    d = tmp_path / ce.SUBDIR
    (d / "run").mkdir(parents=True)
    monkeypatch.setattr(project_registry, "project_dir", lambda project: tmp_path)
    monkeypatch.setattr(ce, "_stale", lambda project, d_: False)
    # a complete run: its manifest, the campus file it ran on and the network it read
    (d / "run" / cs.CAMPUS_MANIFEST).write_text("{}")
    (d / ce.CAMPUS_FILE).write_text("x")
    (tmp_path / ce.NETWORK_FILE).write_text("x")
    return d / "run", cs


def test_the_invested_table_is_preferred_over_the_plain_one(run_dir):
    run, cs = run_dir
    (run / cs.COMPLIANCE_CSV).write_text(
        "check,status_with_measures,detail\na,fail,\nb,fail,\n"
    )
    (run / cs.COMPLIANCE_INVESTED_CSV).write_text(
        "check,status_with_measures,detail\na,pass,\n"
    )
    scope = run / cs.INVEST_SCOPE_JSON
    scope.write_text(
        '{"hours_rule": "every-hour-1", "hours_total": 12, "hours_judged": 12}'
    )
    rows, stale, unreadable = G._campus_after_run("p")
    assert (
        [r["status_with_measures"] for r in rows] == ["pass"]
        and not stale
        and not unreadable
    )
    # E9-01: purchases checked at the selected hours only are out of date
    scope.write_text('{"pcc_switchgear": "campus"}')
    assert G._campus_after_run("p")[1:] == (True, False)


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


def test_a_missing_file_or_a_corrupt_manifest_is_unreadable_never_fresh(
    run_dir, tmp_path, monkeypatch
):
    from services import campus_electrical_service as ce

    run, cs = run_dir
    (run / cs.COMPLIANCE_CSV).write_text("check,status_with_measures,detail\na,pass,\n")
    assert G._campus_after_run("p")[1:] == (False, False)  # complete: fresh
    for gone in (
        run / cs.CAMPUS_MANIFEST,
        run.parent / ce.CAMPUS_FILE,
        tmp_path / ce.NETWORK_FILE,
    ):
        gone.rename(gone.with_suffix(".away"))  # ``ce._stale`` would read this as fresh
        assert G._campus_after_run("p") == (None, False, True), gone.name
        gone.with_suffix(".away").rename(gone)
    # a corrupt manifest raises in the real ``_stale``: named unreadable, not a crash
    (run / cs.CAMPUS_MANIFEST).write_text("{")
    monkeypatch.undo()
    monkeypatch.setattr(
        "services.project_registry.project_dir", lambda project: tmp_path
    )
    assert G._campus_after_run("p") == (None, False, True)


@pytest.mark.parametrize("content", [b"campus: [", b"a: \xff"])
def test_a_campus_file_that_cannot_be_read_is_unreadable_not_stale(
    run_dir, monkeypatch, content
):
    from services import campus_electrical_service as ce

    run, cs = run_dir
    (run / cs.COMPLIANCE_CSV).write_text("check,status_with_measures,detail\na,pass,\n")
    (run.parent / ce.CAMPUS_FILE).write_bytes(content)
    monkeypatch.setattr(ce, "_stale", lambda project, d_: True)
    assert G._campus_after_run("p") == (None, False, True)


def test_a_header_only_table_is_not_run_even_with_no_manifest(run_dir):
    run, cs = run_dir
    (run / cs.COMPLIANCE_CSV).write_text("check,status_with_measures,detail\n")
    (run / cs.CAMPUS_MANIFEST).unlink()
    assert G._campus_after_run("p") == ([], False, False)


# Coherence 07 (GK B M15): grid_readiness_for passes the run's real state to the count.
@pytest.mark.parametrize(
    "after, state",
    [
        ((None, True, False), "stale"),
        ((None, False, True), "unreadable"),
    ],
)
def test_grid_readiness_for_passes_the_runs_stale_and_unreadable_state(
    monkeypatch, after, state
):
    from services import campus_electrical_service as ce

    rows = [{"check": "a", "status_with_measures": "pass"}]
    after = (rows if state == "stale" else None, after[1], after[2])
    monkeypatch.setattr(
        G, "_project_inputs", lambda p, prof, src: ("d", "n", "prof", "codes", "live")
    )
    monkeypatch.setattr(G, "_active_study", lambda d: (None, False))
    monkeypatch.setattr(
        G, "grid_readiness", lambda *a, **k: {"summary": {}, "profile": {}}
    )
    monkeypatch.setattr(ce, "grid_code_since_run", lambda project, profile: None)
    monkeypatch.setattr(G, "_campus_after_run", lambda project: after)
    seen = {}
    monkeypatch.setattr(
        G,
        "readiness_count",
        lambda summary, rows_, *, stale=False, unreadable=False: (
            seen.update(stale=stale, unreadable=unreadable) or {}
        ),
    )
    G.grid_readiness_for("p")
    assert seen == {"stale": after[1], "unreadable": after[2]}


# Coherence 07 (GK B F1): a build without gridspine cannot read a run, and says so.
def test_without_gridspine_a_run_that_is_there_reads_unreadable_and_none_reads_not_run(
    run_dir, monkeypatch, tmp_path
):
    import sys

    monkeypatch.setitem(sys.modules, "gridspine.drivers", None)
    assert G._campus_after_run("p") == (None, False, True)  # campus/run/ exists
    import shutil

    shutil.rmtree(run_dir[0])
    assert G._campus_after_run("p") == (None, False, False)  # no run at all


def test_without_gridspine_no_check_detail_reads_as_no_limit(monkeypatch):
    import sys

    monkeypatch.setitem(sys.modules, "gridspine.static", None)
    assert G._no_limit_details() == ()
