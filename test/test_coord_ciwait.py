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
if [ "$1" = --no-replace-objects ] && [ "$2" = ls-tree ]; then
  case "$4" in
    *0015) exit 1 ;;
    *0013|*0014|*0016)
      printf '100644 blob fake\\t.github/workflows/quick-checks.yaml\\n' ;;
  esac
  exit 0
fi
[ "$1" = ls-remote ] || exit 1
n=${3#refs/pull/}; n=${n%/head}
printf '%040d\\trefs/pull/%s/head\\n' "$n" "$n"
"""
FAKE_GH = """#!/bin/sh
# What GitHub shows for a skipped or cut-off backend check: test.yaml's expression.
RAW="needs.changes.outputs.gui_backend == 'true' && 'GUI backend' || 'GUI backend (not run: changes unknown)'"
row() { printf 'completed\\t%s\\t%s\\t\\t%s\\n' "$1" "$2" "$3"; }
head=${2#*/commits/}; head=${head%%/*}; number=${head#00000000000000000000000000000000000000}
case "$number" in
  01) printf 'completed\\tsuccess\\tlint\\t\\t1\\ncompleted\\tsuccess\\tChanges\\t\\t5\\ncompleted\\tsuccess\\tGUI backend (affected tests only)\\t\\t6\\ncompleted\\tskipped\\tGUI frontend\\t\\t7\\n' ;;
  02) printf 'completed\\tfailure\\ttests\\t\\t2\\ncompleted\\tsuccess\\tlint\\t\\t3\\n' ;;
  04) printf 'completed\\tsuccess\\tlint\\t\\t8\\n' ;;
  05) printf 'completed\\tskipped\\tChanges\\t\\t9\\ncompleted\\tskipped\\tGUI backend\\t\\t10\\ncompleted\\tskipped\\tGUI frontend\\t\\t11\\n' ;;
  06) printf 'completed\\tcancelled\\tUnit\\t\\t20\\ncompleted\\tskipped\\tChanges\\t\\t91\\ncompleted\\tskipped\\tGUI backend\\t\\t92\\ncompleted\\tskipped\\tGUI frontend\\t\\t93\\n' ;;
  07) printf 'completed\\tfailure\\tUnit\\t\\t21\\ncompleted\\tskipped\\tChanges\\t\\t91\\ncompleted\\tskipped\\tGUI backend\\t\\t92\\ncompleted\\tskipped\\tGUI frontend\\t\\t93\\n' ;;
  08) printf 'completed\\tsuccess\\tChanges\\t\\t30\\ncompleted\\tsuccess\\tGUI backend (affected tests only)\\t\\t31\\ncompleted\\tsuccess\\tGUI frontend\\t\\t32\\ncompleted\\tskipped\\tChanges\\t\\t91\\ncompleted\\tskipped\\tGUI backend\\t\\t92\\ncompleted\\tskipped\\tGUI frontend\\t\\t93\\n' ;;
  10) printf 'completed\tsuccess\tlint\t\t1\n'; row skipped Changes 91; row skipped "$RAW" 92; row skipped "GUI frontend" 93 ;;
  11) row cancelled Changes 11; row cancelled "$RAW" 14; row skipped Changes 91; row skipped "$RAW" 92; row skipped "GUI frontend" 93 ;;
  12) row success Changes 11; row cancelled "GUI backend shard 1/1" 13; row cancelled "$RAW" 14; row skipped Changes 91; row skipped "$RAW" 92; row skipped "GUI frontend" 93 ;;
  03) printf 'in_progress\\t-\\ttests\\t\\t4\\n' ;;
  1[3-6])
    row skipped Changes 91; row skipped "$RAW" 92; row skipped "GUI frontend" 93
    row success "Quick checks: app build" 94
    case "$number" in
      14|15) row success "Quick checks: lists" 95 ;;
      16) row cancelled "Quick checks: lists" 95 ;;
    esac ;;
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
    assert lines == [f"READY 1 {1:040}", "FAIL 2 tests failure"], lines


def test_all_success_without_the_test_workflow_checks_is_not_ready(tmp_path):
    # sha4 shows only a green quick check: Changes and the GUI checks do not
    # exist yet, so it must not print READY (coord-tooling issue 01).
    rows = [{"board": "prs", "pr": n} for n in (1, 4)]
    lines = watch(tmp_path, rows)
    assert lines == [f"READY 1 {1:040}"], lines


def test_a_skipped_test_workflow_is_untested_not_ready(tmp_path):
    rows = [{"board": "prs", "pr": n} for n in (1, 5, 6, 7, 8)]
    lines = watch(tmp_path, rows)
    assert lines == [
        f"READY 1 {1:040}",
        f"UNTESTED 5 {5:040}",
        f"UNTESTED 6 {6:040}",
        "FAIL 7 Unit failure",  # red, then skipped
        f"READY 8 {8:040}",  # green, then skipped
    ], lines


def test_a_labelled_head_with_raw_check_names_is_untested(tmp_path):
    rows = [{"board": "prs", "pr": n} for n in (10, 11, 12)]
    lines = watch(tmp_path, rows)
    assert lines == [f"UNTESTED {n} {n:040}" for n in (10, 11, 12)], lines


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



def test_a_label_cannot_hide_an_unchecked_or_unreadable_head(tmp_path):
    rows = [{"board": "prs", "pr": n} for n in (13, 14, 15, 16)]
    assert watch(tmp_path, rows) == [f"UNTESTED 14 {14:040}"]
