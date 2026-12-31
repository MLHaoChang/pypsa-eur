# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""``scripts/coord/cleanup.py`` never offers a session that may still be needed."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts" / "coord"))
import cleanup  # noqa: E402


def session(sid="s1", title="Build · DC 1", status="IDLE", bucket="COMPLETED", **kw):
    return {
        "id": sid,
        "title": title,
        "session_status": f"SESSION_STATUS_{status}",
        "status_bucket": f"SESSION_STATUS_BUCKET_{bucket}",
        **kw,
    }


def detail(unpushed, **kw):
    return session(external_metadata={"unpushed_work": unpushed}, **kw)


def ids(*sessions, kept=()):
    return [s["id"] for s in cleanup.candidates(sessions, set(kept))]


def test_a_finished_project_session_is_a_candidate():
    assert ids(session()) == ["s1"]
    assert ids(session(title="Coordinator v91 onboarding", tags=["team:lead"])) == [
        "s1"
    ]


@pytest.mark.parametrize(
    "kw",
    [
        {"title": "Holiday plans"},
        {"title": "★ Coordinator", "tags": ["team:lead"]},
        {"status": "RUNNING"},
        {"status": "ARCHIVED"},
        {"bucket": "BLOCKED"},
        {"bucket": "WORKING"},
    ],
)
def test_never_a_candidate(kw):
    assert ids(session(**kw)) == []


def test_a_live_board_row_keeps_a_session_and_an_archive_row_does_not():
    rows = [
        {"board": "sessions", "session": "held", "doing": "Build · DC 27 PR2 (held)"},
        {"board": "sessions", "session": "old", "doing": "Build · DC 1; to archive"},
    ]
    kept = cleanup.live_rows({"rows": rows})
    assert ids(session("held"), session("old"), kept=kept) == ["old"]


@pytest.mark.parametrize(
    "doing",
    [
        "waits for new head, not to archive",
        "to archive once #30 merges",
        "not yet to archive",
        "not ready to archive",
        "never to archive",
        "nothing to archive",
        "done; ok to archive?",
        "done; to archive?",
        "owner decides whether to archive",
    ],
)
def test_only_a_closing_to_archive_ends_a_row(doing):
    assert not cleanup.TO_ARCHIVE.search(doing)
    row = {"board": "sessions", "session": "s1", "doing": doing}
    assert cleanup.live_rows({"rows": [row]}) == {"s1"}


@pytest.mark.parametrize(
    "doing",
    [
        "to archive",
        "Build · x, to archive.",
        "x (#11 merged; to archive)",
        "x · To archive",
    ],
)
def test_a_closing_to_archive_ends_a_row(doing):
    row = {"board": "sessions", "session": "s1", "doing": doing}
    assert cleanup.live_rows({"rows": [row]}) == set()


@pytest.mark.parametrize(
    "record, why",
    [
        (None, "no get_session record yet"),
        (session(), "its record does not say whether work is unpushed"),
        (detail(None), "its record does not say whether work is unpushed"),
        (detail(True), "unpushed work"),
        (detail(False, status="RUNNING"), "now running/completed"),
        (detail(False, bucket="BLOCKED"), "now idle/blocked"),
        (detail(False), None),
    ],
)
def test_only_a_session_known_to_be_pushed_is_safe(record, why):
    assert cleanup.reason_to_check(record, has_row=True) == why


def test_main_prints_check_until_the_details_are_saved(tmp_path, capsys):
    (tmp_path / "list.json").write_text(json.dumps({"ccr": {"data": [session()]}}))
    (tmp_path / "board.json").write_text('{"rows": []}')
    board = tmp_path / "board.json"
    args = [str(tmp_path / "list.json"), "--board", str(tmp_path / "board.json")]
    cleanup.main(args)
    assert capsys.readouterr().out.startswith("CHECK\ts1")
    (tmp_path / "d").mkdir()
    (tmp_path / "d" / "s1.json").write_text(json.dumps({"ccr": detail(False)}))
    cleanup.main([*args, "--details", str(tmp_path / "d")])
    out = capsys.readouterr().out
    assert out.startswith("CHECK\ts1") and "no board row" in out
    board.write_text(json.dumps({"rows": [{"board": "prs", "session": "s1"}]}))
    cleanup.main([*args, "--details", str(tmp_path / "d")])
    assert "no board row" in capsys.readouterr().out
    row = {"board": "sessions", "session": "s1", "doing": "Build · DC 1; to archive"}
    board.write_text(json.dumps({"rows": [row]}))
    cleanup.main([*args, "--details", str(tmp_path / "d")])
    assert "ARCHIVE\ts1" in capsys.readouterr().out
