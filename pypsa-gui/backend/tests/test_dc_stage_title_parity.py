# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""One word per stage (UX rule #1804): the study-chain workflow titles read
the same as the stage labels the records and the run monitor show."""

import re
from pathlib import Path

from services.study_chain import record as R

_WF = Path(__file__).resolve().parents[1] / "harness" / "workflows"
# workflow step id -> record stage id (the ids differ; the titles must not)
_ID_TO_STAGE = {
    "inputs": "inputs",
    "load": "load",
    "time-base": "time_base",
    "reliability": "ram",
    "plan": "planning",
    "operate": "dispatch",
    "dynamics": "dynamics",
    "report": "report",
}


def _titles(path: Path) -> dict[str, str]:
    text = path.read_text()
    return dict(re.findall(r"- id: ([\w-]+)\n  title: (.+)", text))


def test_workflow_titles_match_stage_labels():
    for name in ("dc-study-chain.md",):
        titles = _titles(_WF / name)
        assert set(titles) == set(_ID_TO_STAGE), name
        for step, title in titles.items():
            assert title == R.STAGE_LABELS[_ID_TO_STAGE[step]], (name, step)
