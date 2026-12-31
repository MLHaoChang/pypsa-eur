import json
import pathlib

import pytest

from services.adequacy.verdict_line import verdict_line

CASES = json.loads(
    (pathlib.Path(__file__).parent / "data" / "verdict_line_cases.json").read_text()
)


@pytest.mark.parametrize("case", CASES, ids=lambda c: c["lead"][:40])
def test_lead_matches_the_shared_case(case):
    assert verdict_line(case["summary"]) == case["lead"]


def test_no_summary_has_no_line():
    assert verdict_line(None) is None


def test_a_study_saved_before_the_rename_keeps_the_unit_note():
    one = ', if the 40 MW of "gas" are one unit (assumed)'
    saved = 'Not decided. The goal is reached if "grid" never fails.'
    line = verdict_line(
        {"one_unit": one, "no_failure_data": saved, "no_failure_data_holds": True}
    )
    assert line == f'Not decided{one}. The goal is reached if "grid" never fails.'
