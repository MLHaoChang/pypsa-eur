# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""DC chain 31 PR B (GK B (83) Q4, UX (41) 1): the "Three futures" words name
every status and error kind bundle_run.py writes, so a new one cannot fall
silently into the frontend's "Status not recognised" branch."""

from __future__ import annotations

import re
from pathlib import Path

from services.study_chain import bundle_run as BR

ROOT = Path(__file__).resolve().parents[2]
WORDS = ROOT / "frontend" / "src" / "pages" / "scenarioBundle" / "bundleWords.ts"
API = ROOT / "frontend" / "src" / "api" / "scenarioBundle.ts"
SERVER = Path(BR.__file__)

#: The bundle's own lifecycle, not a run's or a step's.
BUNDLE_STATUSES = {"creating", "ready"}
RUN_ONLY = {"done_with_failures", "aborted", "interrupted"}
STEP_ONLY = {"stopped"}


def _keys(name: str) -> set[str]:
    text = WORDS.read_text()
    start = text.index(f"export const {name}")
    body = text[text.index("= {", start) + 3 : text.index("\n}", start)]
    bare = re.findall(r"^\s*([a-z_]+):", body, re.M)
    quoted = re.findall(r"^\s*'([^']+)':", body, re.M)
    return set(bare) | set(quoted)


def _array(name: str) -> list[str]:
    text = API.read_text()
    start = text.index(f"export const {name}")
    body = text[text.index("[", start) : text.index("]", start)]
    return re.findall(r"'([a-z_]+)'", body)


def _server_statuses() -> set[str]:
    src = SERVER.read_text()
    found = set(re.findall(r'status="([a-z_]+)"', src))
    found |= set(re.findall(r'"status": "([a-z_]+)"', src))
    found |= set(re.findall(r'return "([a-z_]+)", _?[A-Za-z"]', src))
    found |= set(re.findall(r'\["status"\] = "([a-z_]+)"', src))
    found.add(BR.DONE_WITH_FAILURES)
    return found


def test_the_scan_finds_the_known_statuses():
    assert {
        "creating",
        "ready",
        "queued",
        "running",
        "done",
        "failed",
        "stopped",
        "aborted",
        "interrupted",
        "done_with_failures",
    } <= _server_statuses()


def test_every_server_status_has_words():
    words = _keys("RUN_STATUS_WORDS") | _keys("STEP_STATUS_WORDS")
    assert _server_statuses() - BUNDLE_STATUSES <= words
    assert RUN_ONLY <= _keys("RUN_STATUS_WORDS")
    assert STEP_ONLY <= _keys("STEP_STATUS_WORDS")


def test_the_typed_unions_match_the_word_maps():
    assert set(_array("RUN_STATUSES")) == _keys("RUN_STATUS_WORDS")
    assert set(_array("STEP_STATUSES")) == _keys("STEP_STATUS_WORDS")
    assert "cancelled" not in _array("RUN_STATUSES")


def test_every_error_kind_has_words():
    kinds = {BR.FORK_DELETED}
    kinds |= set(re.findall(r'error_kind="([a-z_]+)"', SERVER.read_text()))
    assert kinds == {"fork_deleted"}
    assert kinds <= _keys("ERROR_KIND_WORDS")


def test_every_stage_label_has_words():
    """UX (41) 4: the skipped-stage sentence names stages in words."""
    from services.study_chain import record as R

    assert set(R.STAGE_LABELS.values()) <= _keys("STAGE_WORDS")
