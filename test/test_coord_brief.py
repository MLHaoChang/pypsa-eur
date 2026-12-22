# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""Brief assembly by ``scripts/coord/brief.py`` from ``docs/agents/session-brief.md``."""

import os
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "coord" / "brief.py"


def brief(tmp_path, *args, env=None):
    out = tmp_path / "brief.md"
    if env is None:  # CI has no session id of its own
        env = {**os.environ, "CLAUDE_CODE_REMOTE_SESSION_ID": "cse_01TESTCOORD"}
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--out", str(out), *args],
        capture_output=True,
        text=True,
        check=True,
        env=env,
    )
    return out.read_text(), result.stdout


def test_fields_filled_and_standard_paragraphs_kept(tmp_path):
    text, stdout = brief(
        tmp_path,
        "--task",
        "Build X. Done when Y.",
        "--decisions",
        "USE-2,OWN-PR",
        "--read",
        "docs/a.md: why",
        "--model",
        "claude-sonnet-5-5",
        "--title",
        "Build · X",
    )
    assert "**Task.** Build X. Done when Y." in text
    assert "**Owner decisions.** `USE-2`, `OWN-PR`" in text
    assert "**Read first.**\n- docs/a.md: why" in text
    assert "**Dependencies.** none" in text
    assert "**Context budget.** Hand off at 300k" in text
    assert "RETRO-QUIET-1" in text
    assert "<" not in text.replace("<full head SHA>", "")
    assert "CONFIDENTIALITY" not in text
    assert "model=claude-sonnet-5-5" in stdout and "team:build" in stdout


def test_dc_stream_appends_sagc_text_verbatim(tmp_path):
    text, _ = brief(tmp_path, "--task", "t", "--stream", "dc")
    assert (
        "CONFIDENTIALITY (owner decision SAGC-1).** DC issues 09–19 derive from a "
        "client's confidential documents. In code, tests, PR text, commits and "
        "messages cite only the public SAGC (May 2026) and generic engineering; "
        "never a client name, network, MW figure or SOW text."
    ) in text


def test_stay_out_from_open_prs_and_sessions(tmp_path):
    prs = tmp_path / "prs.txt"
    prs.write_text(
        "5 pypsa-gui/backend/harness/a.py\n5 pypsa-gui/backend/harness/b.py\n"
        "6 gridspine/solve.py\n7 docs/own.md\n"
    )
    sessions = tmp_path / "s.txt"
    sessions.write_text("abc running Build · RP-04 — tab\n")
    text, _ = brief(
        tmp_path,
        "--task",
        "t",
        "--open-prs",
        str(prs),
        "--sessions",
        str(sessions),
        "--exclude-pr",
        "7",
    )
    assert (
        "open PR #5: `pypsa-gui/backend/harness/a.py`, `pypsa-gui/backend/harness/b.py`"
        in text
    )
    assert "open PR #6: `gridspine/solve.py`" in text
    assert "#7" not in text
    assert "- live sessions: abc running Build · RP-04 — tab" in text


def test_coordinator_id_written_literally(tmp_path):
    text, _ = brief(tmp_path, "--task", "t", "--coordinator", "session_01ABC")
    first = text.split("\n\n")[0]
    assert "coordinator session `session_01ABC`" in first
    assert "send questions to the coordinator `session_01ABC`" in text
    assert "@COORDINATOR@" not in text and "docs/agents/coordinator.md" not in text


def test_coordinator_defaults_to_own_session_id(tmp_path):
    env = {**os.environ, "CLAUDE_CODE_REMOTE_SESSION_ID": "cse_01OWNID"}
    text, _ = brief(tmp_path, "--task", "t", env=env)
    assert "coordinator session `session_01OWNID`" in text


def test_coordinator_required_when_own_id_unknown(tmp_path):
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CODE_REMOTE_SESSION_ID"}
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--task", "t", "--out", str(tmp_path / "b.md")],
        capture_output=True,
        text=True,
        env=env,
    )
    assert result.returncode == 2 and "--coordinator" in result.stderr


def test_stay_out_caps_files_per_pr_and_counts_the_rest(tmp_path):
    prs = tmp_path / "prs.txt"
    prs.write_text("".join(f"5 src/f{i}.py\n" for i in range(9)))
    text, _ = brief(tmp_path, "--task", "t", "--open-prs", str(prs))
    assert "`src/f5.py` +3" in text
    assert "f6.py" not in text


def test_unknown_stream_is_silent(tmp_path):
    out = tmp_path / "brief.md"
    r = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--out",
            str(out),
            "--task",
            "t",
            "--stream",
            "nope",
        ],
        capture_output=True,
        text=True,
        env={**os.environ, "CLAUDE_CODE_REMOTE_SESSION_ID": "cse_01TESTCOORD"},
    )
    assert r.returncode == 0 and "warning" not in r.stderr


def test_prs_flag_briefs_one_pr_per_session(tmp_path):
    text, _ = brief(tmp_path, "--task", "t", "--prs", "3")
    assert "One PR per session: this session covers one PR (one of 3)" in text
    assert "hand off to the coordinator with the next PR's plan" in text
    text, _ = brief(tmp_path, "--task", "t", "--size", "M")
    assert "One PR per session" in text
    text, _ = brief(tmp_path, "--task", "t", "--size", "S")
    assert "One PR per session" not in text


def test_session_labels_cut_at_word_boundary_and_done_rows_dropped(tmp_path):
    sessions = tmp_path / "s.txt"
    long = "abc running DC preset coherence for the cost model and the long label tail"
    sessions.write_text(
        long + "\n"
        "def idle Old work — done, waiting on owner: archive\n"
        "ghi idle Other — handed off to next\n"
        "jkl idle Third — rotated\n"
    )
    text, _ = brief(tmp_path, "--task", "t", "--sessions", str(sessions))
    line = next(l for l in text.splitlines() if l.startswith("- live sessions:"))
    label = line[len("- live sessions: ") :]
    assert label.endswith(" …") and label[:-2] in long
    assert long[len(label) - 2] == " "  # cut fell on a word boundary
    for gone in ("Old work", "Other", "Third"):
        assert gone not in text


def test_sessions_to_archive_stay_out_of_the_brief(tmp_path):
    sessions = tmp_path / "sessions.txt"
    sessions.write_text(
        "abc Build · live package\ndef Build · old package; to archive\n"
    )
    text, _ = brief(tmp_path, "--task", "T", "--sessions", str(sessions))
    assert "live package" in text
    assert "old package" not in text


def test_a_directory_as_likely_file_is_warned_about(tmp_path):
    _, out = brief(
        tmp_path,
        "--task",
        "T",
        "--files",
        "scripts/coord,docs/new/,scripts/coord/brief.py",
    )
    warned = [ln for ln in out.splitlines() if "is a directory" in ln]
    assert [w.split("--files ")[1].split()[0] for w in warned] == [
        "scripts/coord",
        "docs/new/",
    ]
