"""The campus equipment's cost goes nowhere without its mark (owner decision
MILP-FRESH-2): "preliminary" until a finished joint optimisation confirms it,
"incomplete" while a need is unmet. An older stored case says neither and so
reads as preliminary."""

from __future__ import annotations

import io
from pathlib import Path

import openpyxl
import pytest

from services import chat_tools
from services.finance.campus_cost import BOTH, INCOMPLETE, PRELIMINARY, cost_marks
from services.finance.export_xlsx import build_workbook
from services.reports import chapters

ASSET = {
    "name": "Transformer",
    "kind": "transformer",
    "quantity": 1,
    "overnight_cost": 1.0,
}
NEED = {"need": "reactive", "reason": "the curve allows less"}
FRONTEND = (
    Path(__file__).resolve().parents[2]
    / "frontend/src/pages/results/investment/financeModel.ts"
)


@pytest.mark.parametrize(
    "payload, marks",
    [
        ({}, []),
        (None, []),
        ({"extra_assets": [ASSET]}, [PRELIMINARY]),  # an older case
        (
            {"extra_assets": [ASSET], "campus_study": {"preliminary": None}},
            [PRELIMINARY],
        ),
        (
            {"extra_assets": [ASSET], "campus_study": {"preliminary": True}},
            [PRELIMINARY],
        ),
        ({"extra_assets": [ASSET], "campus_study": {"preliminary": False}}, []),
        (
            {
                "extra_assets": [ASSET],
                "campus_study": {"preliminary": False, "unresolved": [NEED]},
            },
            [INCOMPLETE],
        ),
        (
            {"extra_assets": [ASSET], "campus_study": {"unresolved": [NEED]}},
            [BOTH],
        ),
        (
            {
                "extra_assets": [ASSET],
                "campus_study": {
                    "preliminary": False,
                    "unresolved": [
                        {"need": "reactive limit, not judged", "reason": "r"}
                    ],
                },
            },
            [INCOMPLETE],
        ),  # not judged is unmet too
        ({"flags": 3}, []),  # a damaged stored case still gets its chapter
        (
            {"flags": ["campus_needs_unresolved"]},
            [INCOMPLETE],
        ),  # nothing was bought at all
    ],
)
def test_a_cost_is_marked_unless_the_case_says_that_it_is_confirmed_and_complete(
    payload, marks
):
    assert cost_marks(payload) == marks


def test_the_page_says_the_same_sentences():
    text = FRONTEND.read_text(encoding="utf-8")
    assert f"CAMPUS_COST_PRELIMINARY = '{PRELIMINARY}'" in text
    assert f"CAMPUS_COST_INCOMPLETE = '{INCOMPLETE}'" in text
    assert BOTH.replace(INCOMPLETE, "`${CAMPUS_COST_INCOMPLETE}") + "`" in text


def test_the_page_knows_a_limit_that_could_not_be_judged_by_its_name():
    compliance = pytest.importorskip("gridspine.static.campus_compliance")
    text = FRONTEND.read_text(encoding="utf-8")
    assert f"CAMPUS_NOT_JUDGED = '{compliance.REACTIVE_NOT_JUDGED}'" in text


def test_the_workbook_the_report_and_the_assistant_carry_both_marks():
    from tests.test_chat_tools_investment_case import _report as _ic_report
    from tests.test_finance_export_xlsx import _report, _values
    from tests.test_report_chapters import _collect

    added = {
        "extra_assets": [ASSET],
        "campus_study": {"preliminary": True, "unresolved": [NEED]},
    }
    report = _report()
    report.sections["project"].payload.update(added)
    summary = openpyxl.load_workbook(io.BytesIO(build_workbook(report)))["Summary"]
    caveats = [r[1] for r in _values(summary) if r[0] == "Caveat"]
    assert caveats[-1:] == [BOTH] and PRELIMINARY not in caveats

    stored = _ic_report()
    payload = stored["sections"]["project"]["payload"]
    payload.update(added)
    payload["flags"] = [
        f"flag_{i}_{'x' * 140}" for i in range(9)
    ]  # the list is cut at its budget
    lines = chapters.investment_disclosures(
        _collect(ic_report=stored).sections[chapters.INVESTMENT].payload
    )
    assert [ln for ln in lines if "campus equipment" in ln] == [
        f"Investment case: {BOTH}",
    ]
    out = chat_tools._ic_summary({"status": "done"}, stored)
    assert len(out["flags"]) < 9 and out["campus_cost"] == [BOTH]
    del payload["extra_assets"], payload["campus_study"]
    assert "campus_cost" not in chat_tools._ic_summary({"status": "done"}, stored)
