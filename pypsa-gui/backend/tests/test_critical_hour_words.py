# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""Every reason for which the grid study picks an hour has words on the page."""

import re
from pathlib import Path

from gridspine.ranking.campus import BASE_CRITERIA, ISLAND_CRITERIA
from gridspine.static.campus_hours import REASONS

WORDS = Path(__file__).parents[2] / "frontend/src/pages/criticalHourWords.ts"


def test_every_reason_the_study_picks_an_hour_for_has_words():
    named = re.findall(r"^  (\w+): '", WORDS.read_text(encoding="utf-8"), re.M)
    supply = "max_no_supply_mw"  # only with switches
    assert set(named) == {
        supply,
        *REASONS,
        *dict(BASE_CRITERIA),
        *dict(ISLAND_CRITERIA),
    }
