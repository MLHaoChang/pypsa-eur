"""DC 26 PR4: the frontend's copy of GET /api/results/contingency_dispatch (GK B (110) P3).

``ContingencyResult.test.tsx`` renders from ``frontend/src/test/fixtures/contingencyDispatch.json``. This test
builds it from the real reader, `contingency_dispatch_view.read`, on the PR3 fixture site (one grid-loss event),
rounds each float to 9 significant figures (solver noise), and fails when the committed file differs. Regenerate
it after a shape change with
``CD_UI_FIXTURE_WRITE=1 python -m pytest tests/test_contingency_dispatch_ui_fixture.py`` run from
pypsa-gui/backend.
"""

from __future__ import annotations

import json
import os
import pathlib

from services.solver import contingency_dispatch_view as V
from tests.test_contingency_dispatch_view import solved  # noqa: F401

FIXTURE = (
    pathlib.Path(__file__).resolve().parents[2]
    / "frontend"
    / "src"
    / "test"
    / "fixtures"
    / "contingencyDispatch.json"
)


def _round(x):
    if isinstance(x, float):
        return float(f"{x:.9g}")
    if isinstance(x, dict):
        return {k: _round(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_round(v) for v in x]
    return x


def test_the_frontend_fixture_is_the_readers_output(solved):  # noqa: F811
    text = json.dumps(_round(V.read(solved)), indent=1, sort_keys=True) + "\n"
    if os.environ.get("CD_UI_FIXTURE_WRITE"):
        FIXTURE.write_text(text)
    assert FIXTURE.read_text() == text, (
        "frontend/src/test/fixtures/contingencyDispatch.json is out of date; regenerate it (see this module)"
    )
