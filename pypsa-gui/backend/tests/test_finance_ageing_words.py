"""E5-21: one sentence for an ageing effect that is not known, wherever it is named."""

from __future__ import annotations

import json
import time
from pathlib import Path
from types import SimpleNamespace

import openpyxl
import pytest

from services.finance import ageing_words as W
from services.finance.export_xlsx import _put, say_ageing
from services.results_workbook.business_case import reason_words
from services.solver import stopped_solves

_LEAD = "Not established: the effect of solar and wind ageing is not known, because "
_CODE = "line_not_established:ageing_not_established:"


def test_each_reason_has_its_sentence_and_next_step():
    assert W.ageing_words("no_solve_left_in_run_budget") == (
        _LEAD + "this run had no optimisation left for it. "
        "Run the investment case again from Results."
    )
    assert W.ageing_words(
        "aged_solve_failed:infeasible:targets=min_renewable_fraction,ens_cap_permyriad"
    ) == (
        _LEAD
        + "with less output from solar and wind, this design can't serve the load "
        "or keep its yearly targets (“Minimum renewable fraction”, “ENS target”). "
        "Add capacity or relax a target, then run again."
    )
    assert W.ageing_words("aged_solve_failed:time_limit") == (
        _LEAD + "the optimisation with aged output ended without an answer. "
        "Run the investment case again; if it ends the same way, use the NPV "
        "without ageing as a guide."
    )
    assert W.ageing_words("aged_solve_stopped:time_limit") == (
        _LEAD + "the optimisation with aged output reached its time limit. "
        "Raise the time limit in Solver settings (Expert), on the Solver tab or "
        "under “Unit Commitment (MIP)” on the Dispatch tab, then run again."
    )
    assert W.ageing_words("today_solve_stopped:iteration_limit") == (
        _LEAD + "the optimisation of the site as it stands today stopped before "
        "it found the cheapest run."
    )
    assert (
        W.ageing_words("aged_solve_failed:infeasible:targets=a,b,c,d,e,f,g").count(
            "“a”, “b”, “c”, “d”, “e” and 2 more"
        )
        == 1
    )
    assert W.ageing_words("island_rule_dropped:no_critical_load") == (
        _LEAD + "the optimisation with aged output left out the reserves "
        "for running without the grid."
    )
    assert W.ageing_words("aged_case_periods_differ") == (
        _LEAD + "the case could not be built with aged output."
    )


def test_a_note_says_each_sentence_once_and_keeps_the_rest():
    note = f"operating:{_CODE}island_rule_dropped:x; counterfactual:{_CODE}island_rule_dropped:x; capex:other"
    said = W.ageing_words("island_rule_dropped:x")
    assert W.ageing_note(note) == f"{said}; capex:other"


def test_the_business_case_workbook_says_the_sentence():
    code = f"operating_not_established: {_CODE}aged_solve_failed:infeasible:targets=co2_limit_t_per_yr,cap"
    assert reason_words(code) == W.ageing_words(
        "aged_solve_failed:infeasible:targets=co2_limit_t_per_yr,cap"
    )


def test_the_frontend_says_the_same():
    path = (
        Path(__file__).resolve().parents[2]
        / "frontend/src/pages/results/investment/ageingReasons.json"
    )
    assert json.loads(path.read_text(encoding="utf-8")) == {
        "sentence": W.SENTENCE,
        "reasons": {k: list(v) for k, v in W.REASONS.items()},
        "targets": W.TARGETS,
    }


def test_a_long_note_without_a_code_is_read_at_once():
    text = "ageing_not_established:x, " + "a:" * 20_000 + " " + "b" * 40_000
    start = time.perf_counter()
    W.ageing_note(text)
    assert time.perf_counter() - start < 1.0
    assert (
        W.ageing_note("1:ageing_not_established:no_solve_left_in_run_budget")[:2]
        == "1:"
    )


def test_the_export_keeps_a_note_that_looks_like_a_formula_as_text():
    wb = openpyxl.Workbook()
    ws = wb.active
    _put(ws, 1, 1, "=1+1 ageing_not_established:no_solve_left_in_run_budget")
    say_ageing(wb)
    assert ws["A1"].data_type == "s"
    assert "ageing_not_established:" not in ws["A1"].value


@pytest.mark.parametrize("kept", ["=cmd|' /C calc'!A0", "x" * 500, {"a": 1}, 7])
def test_a_stop_read_from_a_project_file_is_a_plain_condition(kept):
    n = SimpleNamespace(meta={stopped_solves.META_KEY: kept})
    assert stopped_solves.stopped(n) == "unknown"
    n.meta[stopped_solves.META_KEY] = "time_limit"
    assert stopped_solves.stopped(n) == "time_limit"
