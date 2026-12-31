"""Which contracts the party board shows as offsite PPA cards: one case table for
the backend rule and the board (SCU04 K7b, GK B plan condition 1).

`frontend/src/pages/commercial/offsitePpaCases.json` holds every case;
`offsitePpaCards.test.ts` runs the same file through the board's `offsiteKind`.
Here each case is validated as the stored model and run through
`contracts.is_offsite_ppa`.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from models.commercial import CommercialConfig
from services.commercial import contracts as K

TABLE = json.loads(
    (
        Path(__file__).resolve().parents[2]
        / "frontend"
        / "src"
        / "pages"
        / "commercial"
        / "offsitePpaCases.json"
    ).read_text()
)


@pytest.mark.parametrize(
    "case", TABLE["cases"], ids=[c["name"] for c in TABLE["cases"]]
)
def test_the_offsite_rule_matches_the_case_table(case):
    (contract,) = CommercialConfig.model_validate(
        {"poc_link": "import", "contracts": [case["contract"]]}
    ).contracts
    expected = case["expected"]
    assert K.offsite_ppa_kind(contract) == expected
    assert K.is_offsite_ppa(contract) is (expected is not None)


def test_the_table_covers_both_cards_and_the_contracts_that_are_not_cards():
    kinds = {c["expected"] for c in TABLE["cases"]}
    types = {c["contract"]["type"] for c in TABLE["cases"]}
    assert kinds == {None, "financial", "sleeved"} and {"ppa", "cfd"} <= types
