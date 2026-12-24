# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""board.py --count and inputs.sh: builders split by state; every session row is kept."""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

COORD = Path(__file__).parents[1] / "scripts" / "coord"
sys.path.insert(0, str(COORD))
SPEC = importlib.util.spec_from_file_location("board", COORD / "board.py")
board = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(board)

ROWS = [
    {"board": "prs", "pr": 12, "title": "x"},
    {"board": "sessions", "session": "a", "doing": "Build · A: #12, then B"},
    {"board": "sessions", "session": "b", "doing": "Build · B: writing tests"},
    {"board": "sessions", "session": "c", "doing": "Build · C (held until #9 merges)"},
    {
        "board": "sessions",
        "session": "d",
        "doing": "Build · D: done (#11 merged); to archive",
    },
    {"board": "sessions", "session": "e", "doing": "Build · E: #11 merged, next slice"},
    {"board": "sessions", "session": "r", "doing": "Review · GK A"},
]


def test_count_splits_builders_by_state():
    kinds = {k: len(v) for k, v in board.count(ROWS).items()}
    # E names only a merged PR, so it is building; C names no open PR, so held.
    assert kinds == {"building": 2, "landing": 1, "held": 1, "done": 1}


def test_inputs_keeps_finished_sessions_for_the_frontier(tmp_path):
    (tmp_path / "board.json").write_text(json.dumps({"rows": ROWS[1:]}))
    subprocess.run(
        ["bash", str(COORD / "inputs.sh"), str(tmp_path / "board.json")],
        check=True,
        capture_output=True,
    )
    lines = (tmp_path / "sessions-issues.txt").read_text().splitlines()
    assert [ln.split()[0] for ln in lines] == ["a", "b", "c", "d", "e", "r"]
