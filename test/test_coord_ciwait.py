# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""``scripts/coord/ciwait.sh --board``: one process, one line per PR, keeps watching."""

import json
import os
import subprocess
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "coord" / "ciwait.sh"

FAKE_GIT = """#!/bin/sh
[ "$1" = ls-remote ] || exit 1
n=${3#refs/pull/}; n=${n%/head}
printf 'sha%s\\trefs/pull/%s/head\\n' "$n" "$n"
"""
FAKE_GH = """#!/bin/sh
# What GitHub shows for a skipped or cut-off backend check: test.yaml's expression.
RAW="needs.changes.outputs.gui_backend == 'true' && 'GUI backend' || 'GUI backend (not run: changes unknown)'"
row() { printf 'completed\\t%s\\t%s\\t\\t%s\\n' "$1" "$2" "$3"; }
case "$2" in
  *commits/sha1/*) printf 'completed\\tsuccess\\tlint\\t\\t1\\ncompleted\\tsuccess\\tChanges\\t\\t5\\ncompleted\\tsuccess\\tGUI backend (not run: no file in its filter changed)\\t\\t6\\ncompleted\\tskipped\\tGUI frontend\\t\\t7\\n' ;;
  *commits/sha2/*) printf 'completed\\tfailure\\ttests\\t\\t2\\ncompleted\\tsuccess\\tlint\\t\\t3\\n' ;;
  *commits/sha4/*) printf 'completed\\tsuccess\\tlint\\t\\t8\\n' ;;
  *commits/sha5/*) printf 'completed\\tskipped\\tChanges\\t\\t9\\ncompleted\\tskipped\\tGUI backend\\t\\t10\\ncompleted\\tskipped\\tGUI frontend\\t\\t11\\n' ;;
  *commits/sha6/*) printf 'completed\\tcancelled\\tUnit\\t\\t20\\ncompleted\\tskipped\\tChanges\\t\\t91\\ncompleted\\tskipped\\tGUI backend\\t\\t92\\ncompleted\\tskipped\\tGUI frontend\\t\\t93\\n' ;;
  *commits/sha7/*) printf 'completed\\tfailure\\tUnit\\t\\t21\\ncompleted\\tskipped\\tChanges\\t\\t91\\ncompleted\\tskipped\\tGUI backend\\t\\t92\\ncompleted\\tskipped\\tGUI frontend\\t\\t93\\n' ;;
  *commits/sha8/*) printf 'completed\\tsuccess\\tChanges\\t\\t30\\ncompleted\\tsuccess\\tGUI backend (not run: no file in its filter changed)\\t\\t31\\ncompleted\\tsuccess\\tGUI frontend\\t\\t32\\ncompleted\\tskipped\\tChanges\\t\\t91\\ncompleted\\tskipped\\tGUI backend\\t\\t92\\ncompleted\\tskipped\\tGUI frontend\\t\\t93\\n' ;;
  *commits/sha10/*) printf 'completed\tsuccess\tlint\t\t1\n'; row skipped Changes 91; row skipped "$RAW" 92; row skipped "GUI frontend" 93 ;;
  *commits/sha11/*) row cancelled Changes 11; row cancelled "$RAW" 14; row skipped Changes 91; row skipped "$RAW" 92; row skipped "GUI frontend" 93 ;;
  *commits/sha12/*) row success Changes 11; row cancelled "GUI backend shard 1/1" 13; row cancelled "$RAW" 14; row skipped Changes 91; row skipped "$RAW" 92; row skipped "GUI frontend" 93 ;;
  *commits/sha3/*) printf 'in_progress\\t-\\ttests\\t\\t4\\n' ;;
esac
"""


def watch(tmp_path, rows, seconds=6):
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    for name, text in (("git", FAKE_GIT), ("gh", FAKE_GH)):
        (bin_ / name).write_text(text)
        (bin_ / name).chmod(0o755)
    board = tmp_path / "board.json"
    board.write_text(json.dumps({"rows": rows}))
    env = {**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}", "CIWAIT_INTERVAL": "1"}
    try:
        subprocess.run(
            [str(SCRIPT), "--board", str(board), "1"],
            env=env,
            capture_output=True,
            text=True,
            timeout=seconds,
        )
    except subprocess.TimeoutExpired as e:  # it keeps watching: stopped by the test
        return (e.stdout or b"").decode().splitlines()
    raise AssertionError("board mode must keep watching until the limit")


def test_each_pr_is_reported_once_and_the_pending_one_keeps_being_watched(tmp_path):
    rows = [{"board": "prs", "pr": n} for n in (1, 2, 3)] + [
        {"board": "merged", "pr": 9}
    ]
    lines = watch(tmp_path, rows)
    assert lines == ["READY 1 sha1", "FAIL 2 tests failure"], lines


def test_all_success_without_the_test_workflow_checks_is_not_ready(tmp_path):
    # sha4 shows only a green quick check: Changes and the GUI checks do not
    # exist yet, so it must not print READY (coord-tooling issue 01).
    rows = [{"board": "prs", "pr": n} for n in (1, 4)]
    lines = watch(tmp_path, rows)
    assert lines == ["READY 1 sha1"], lines


def test_a_skipped_test_workflow_is_untested_not_ready(tmp_path):
    rows = [{"board": "prs", "pr": n} for n in (1, 5, 6, 7, 8)]
    lines = watch(tmp_path, rows)
    assert lines == [
        "READY 1 sha1",
        "UNTESTED 5 sha5",
        "UNTESTED 6 sha6",
        "FAIL 7 Unit failure",  # red, then skipped
        "READY 8 sha8",  # green, then skipped
    ], lines


def test_a_labelled_head_with_raw_check_names_is_untested(tmp_path):
    rows = [{"board": "prs", "pr": n} for n in (10, 11, 12)]
    lines = watch(tmp_path, rows)
    assert lines == [f"UNTESTED {n} sha{n}" for n in (10, 11, 12)], lines


def test_board_mode_refuses_a_missing_board(tmp_path):
    r = subprocess.run(
        [str(SCRIPT), "--board", str(tmp_path / "none.json")],
        capture_output=True,
        text=True,
    )
    assert r.returncode == 2 and "no such board" in r.stderr


def test_list_mode_still_exits_on_the_first_hit(tmp_path):
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    for name, text in (("git", FAKE_GIT), ("gh", FAKE_GH)):
        (bin_ / name).write_text(text)
        (bin_ / name).chmod(0o755)
    env = {**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}", "CIWAIT_INTERVAL": "1"}
    r = subprocess.run(
        [str(SCRIPT), "5", "3", "2", "1"],
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert r.stdout.strip() == "FAIL 2 tests failure", r.stdout


def test_a_failing_ls_remote_is_retried_not_fatal(tmp_path):
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    (bin_ / "git").write_text("#!/bin/sh\nexit 128\n")
    (bin_ / "git").chmod(0o755)
    env = {**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}", "CIWAIT_INTERVAL": "1"}
    try:
        r = subprocess.run(
            [str(SCRIPT), "5", "1", "2"],
            env=env,
            capture_output=True,
            text=True,
            timeout=4,
        )
    except subprocess.TimeoutExpired:
        return  # still polling: the failure did not kill it
    raise AssertionError(f"exited early: {r.returncode} {r.stderr}")
