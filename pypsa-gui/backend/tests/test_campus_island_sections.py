"""
E7, the loss of a section of a board in two (integrated design, issue 37), in the app: the verdict of the island check,
the loop of cuts and the report. The runs are written by hand, as gridspine's driver writes them.
"""

import json

import pandas as pd
import pytest

from gridspine.drivers import campus_study as D
from gridspine.schema.island import BOARD_SECTIONS_JSON
from gridspine.static import frequency as F
from gridspine.static import section_loss as S
from services import campus_electrical_service as ce
from services import campus_island_verdict as civ
from services.campus_island_report import island_report
from tests.test_campus_island_cuts import (
    NO_CUT_PROPOSED,
    Script,
    _event,
    _loop,
    _propose,
    _row,
    saved,  # noqa: F401
)  # noqa: F401
from tests.test_campus_island_service import _config, project, user_and_db  # noqa: F401

SECTIONS = [{"section": x, "board": "MV", "lost": [f"gen{x}"]} for x in "AB"]


PASS = f"pass. {S.SCOPE}"


def _e7(ok=True, section="A", hour=0, binding=None, note=None):
    row = _event("E7", hour=hour, ok=ok) | {"unit": section, "note": note}
    return row if binding is None else row | {"binding": binding}


def _run(project, events, sections=SECTIONS, block=True, rows=(), **kw):  # noqa: F811
    _propose(project, list(rows), events=events, **kw)
    run = ce.campus_dir(project) / "run"
    (run / BOARD_SECTIONS_JSON).unlink(missing_ok=True)
    if sections:
        (run / BOARD_SECTIONS_JSON).write_text(json.dumps(sections))
    if block:
        summary = json.loads((run / D.FREQ_SUMMARY_JSON).read_text())
        plan = {
            tuple(h)
            for h in pd.read_csv(run / D.PCC_CSV)[["period", "hour"]].itertuples(
                index=False
            )
        }
        summary["sections"] = S.judged(
            S.read_sections(sections), pd.read_csv(run / D.FREQ_EVENTS_CSV), plan
        )
        summary["sections"].update(block if isinstance(block, dict) else {})
        (run / D.FREQ_SUMMARY_JSON).write_text(json.dumps(summary))
    return run


def test_both_sections_that_hold_pass(saved):  # noqa: F811
    assert civ.judge(_run(saved, [_e7(), _e7(section="B")])).verdict == PASS


@pytest.mark.parametrize("why", S.NOT_APPLICABLE)
def test_a_loss_that_is_no_event_leaves_nothing_open(saved, why):  # noqa: F811
    assert (
        civ.judge(_run(saved, [_e7(), _e7(ok=None, section="B", binding=why)])).verdict
        == PASS
    )


def test_what_is_not_checked_is_named_and_never_a_pass(saved):  # noqa: F811
    found = civ.judge(
        _run(
            saved,
            [_e7(), _e7(ok=None, section="B", binding=f"{F.NOT_CHECKED}: no layout")],
        )
    )
    assert not found.passes and not found.fails
    assert found.verdict == (
        "everything judged passes. Loss of board section “B” (E7) not judged at hour 0 of 2030 because "
        f"no layout. {S.SCOPE}"
    )


def test_a_site_that_is_never_on_the_grid_has_no_outage_that_comes_first(saved):  # noqa: F811
    run = _run(saved, [_e7(), _e7(section="B")], tie_open=(0,))
    assert civ.judge(run).verdict == "pass"


@pytest.mark.parametrize("ok", [False, None])
def test_an_event_the_verdict_does_not_know_is_not_dropped(saved, ok):  # noqa: F811
    row = _event("E99", ok=ok)
    found = civ.judge(_run(saved, [row], sections=(), block=False))
    assert not found.passes and "E99" in found.verdict
    tables = {t["id"]: t for t in island_report(saved)["tables"]}
    assert any("E99" in r for r in tables["freq_events"]["rows"])


def test_a_failing_section_is_never_offered_a_cut(saved):  # noqa: F811
    """Another event of the hour has a cut that can be applied: the section's failure is not one it mends."""
    run = _run(saved, [_e7(ok=False), _e7(section="B")], rows=[_row()])
    new = [{"period": 2030, "hour": 0, "scenario": "seamless"}]
    found = civ.judge(run, new=new)
    assert found.no_cut == ["loss of board section “A” (E7) at hour 0 of 2030"]


def test_the_sizing_ends_unresolved_while_a_section_still_fails(saved):  # noqa: F811
    class After(Script):
        def rerun(self, project):  # noqa: F811
            self.calls.append(("rerun",))
            _run(project, [_e7(ok=False), _e7(section="B")])

    _run(saved, [_event("E1"), _e7(ok=False), _e7(section="B")], rows=[_row()])
    script = After(saved, proposals=[[]])
    out = _loop(saved, script)
    assert [c[0] for c in script.calls] == ["solve", "rerun"]
    assert out["stopped"] == NO_CUT_PROPOSED
    assert out["trials"][0]["judged"]["passes"] is False
    assert "loss of board section “A” (E7)" in out["trials"][0]["verdict"]


@pytest.mark.parametrize(
    "sections, block, events, why",
    [
        (
            SECTIONS,
            False,
            [_event("E1", ok=True)],
            "the loss of a board section is not checked in this run",
        ),
        (
            SECTIONS,
            {"rule": "older"},
            [_e7(), _e7(section="B")],
            "an app update changed how the loss of a board section is",
        ),
        (
            SECTIONS,
            {"list": []},
            [_e7(), _e7(section="B")],
            "the board's sections changed after this run",
        ),
        (
            SECTIONS,
            True,
            [_e7()],
            "the loss of board section “B” has no result at hour 0 of 2030",
        ),
    ],
)
def test_a_run_that_does_not_say_it_of_the_design_as_it_is_leaves_it_open(
    saved,  # noqa: F811
    sections,
    block,
    events,
    why,
):  # noqa: F811
    found = civ.judge(_run(saved, events, sections, block))
    assert not found.passes and any(why.lower() in g.lower() for g in found.gaps), (
        found.gaps
    )


def test_a_list_that_cannot_be_read_leaves_it_open(saved):  # noqa: F811
    run = _run(saved, [_e7(), _e7(section="B")])
    (run / BOARD_SECTIONS_JSON).write_text("{")
    assert "the list of the board's sections cannot be read" in civ.judge(run).gaps


def test_a_site_with_one_board_is_told_nothing_of_it(saved):  # noqa: F811
    assert (
        civ.judge(
            _run(saved, [_event("E1", ok=True)], sections=(), block=False)
        ).verdict
        == "pass"
    )


def test_the_report_says_what_fails_what_is_open_and_what_no_result_covers(saved):  # noqa: F811
    sections = [
        SECTIONS[0] | {"apart": ["clinic"], "lost": ["genA", "clinic"]},
        SECTIONS[1],
    ]
    _run(
        saved,
        [
            _e7(ok=False),
            _e7(ok=None, section="B", binding=f"{F.NOT_CHECKED}: no layout"),
        ],
        sections,
    )
    tables = {t["id"]: t for t in island_report(saved)["tables"]}
    said = dict(map(tuple, tables["freq_summary"]["rows"]))["sections"]
    assert said.startswith(
        "0 of 1 hours judged. The loss of section “A” fails in 1 hour (p2030 h0). “clinic” would then run on a "
        "source of its own, which is not checked. The loss of section “B” is not checked in 1 hour, because no layout."
    )
    assert said.endswith(
        "In hours with the grid, a board fault during a grid outage is not checked."
    )


@pytest.mark.parametrize(
    "block", [3, {}, {"rule": S.SECTION_RULE}, {"rule": S.SECTION_RULE, "list": [3]}]
)
def test_a_damaged_block_does_not_break_the_report(saved, block):  # noqa: F811
    run = _run(saved, [_e7(), _e7(section="B")])
    summary = json.loads((run / D.FREQ_SUMMARY_JSON).read_text())
    (run / D.FREQ_SUMMARY_JSON).write_text(json.dumps({**summary, "sections": block}))
    tables = {t["id"]: t for t in island_report(saved)["tables"]}
    assert "sections" in dict(map(tuple, tables["freq_summary"]["rows"]))
    assert not civ.judge(run).passes
