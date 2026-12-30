"""E5-21: one sentence for an ageing effect that is not known, wherever it is named."""

from __future__ import annotations

import json
from pathlib import Path

from services.finance import ageing_words as W
from services.results_workbook.business_case import reason_words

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
