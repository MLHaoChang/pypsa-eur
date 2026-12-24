# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""
Say which finished sessions are safe to archive. Reads saved files, archives nothing.

Two steps::

    python3 scripts/coord/cleanup.py list.json --board board/board.json
    python3 scripts/coord/cleanup.py list.json --board board/board.json --details details/

``list.json`` is a saved ``list_sessions`` result, or several pages in a
directory. The first call prints the candidates as ``CHECK``: ``list_sessions``
says nothing about git. Save each candidate's ``get_session`` result as one
file under ``details/`` and call again: a session whose record says
``unpushed_work: false`` prints as ``ARCHIVE``. Anything unknown stays ``CHECK``
with its reason, so a missing record or board row never reads as safe. The flag covers the
session's main checkout only, not other worktrees: the session's "DONE, safe to
archive" covers those.

Never listed:
- a session that is not this project's (no ``team:`` tag and no "<Team> ·" title);
- the coordinator;
- a session that is not idle, or that is blocked on a question;
- a session with a live board row (any row that does not end in "to archive").
"""

import argparse
import json
import re
import sys
from pathlib import Path

from sessions import TO_ARCHIVE, live, load, sessions_from, strip_prefix

PROJECT_TITLE = re.compile(r"^(Lead|Review|Assurance|Build) · ")
COORDINATOR_TITLE = "★"


def ours(session):
    tags = session.get("tags") or []
    return any(str(t).startswith("team:") for t in tags) or bool(
        PROJECT_TITLE.match(session.get("title") or "")
    )


def state(session):
    """(status, bucket), lower case, without the API's prefixes."""
    status = session.get("session_status") or session.get("status")
    return (
        strip_prefix(status, "SESSION_STATUS_"),
        strip_prefix(session.get("status_bucket"), "SESSION_STATUS_BUCKET_"),
    )


def live_rows(board):
    """Ids the board still lists as live."""
    return {
        r.get("session")
        for r in board.get("rows", [])
        if r.get("board") == "sessions"
        and not TO_ARCHIVE.search(str(r.get("doing", "")))
    }


def candidates(sessions, kept):
    out = []
    for s in live(sessions):
        title = s.get("title") or ""
        if not ours(s) or title.startswith(COORDINATOR_TITLE) or s.get("id") in kept:
            continue
        status, bucket = state(s)
        if status != "idle" or bucket in ("blocked", "requires_action", "working"):
            continue
        out.append(s)
    return out


def reason_to_check(detail, has_row):
    """Why the session is not known to be safe, or None when it is."""
    if not has_row:
        # An idle reviewer waiting for a new head looks finished (ARCHIVE-AUTO-1).
        return "no board row: check that nobody still needs it"
    if detail is None:
        return "no get_session record yet"
    status, bucket = state(detail)
    if status != "idle" or bucket in ("blocked", "requires_action", "working"):
        return f"now {status}/{bucket}"
    unpushed = (detail.get("external_metadata") or {}).get("unpushed_work")
    if unpushed is False:
        return None
    return (
        "unpushed work"
        if unpushed
        else "its record does not say whether work is unpushed"
    )


def read(path):
    files = sorted(path.glob("*.json")) if path.is_dir() else [path]
    return [load(f.read_text()) for f in files]


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.strip().split("\n\n")[0])
    p.add_argument(
        "list", type=Path, help="saved list_sessions JSON, file or directory"
    )
    p.add_argument("--board", type=Path, required=True, help="board.json")
    p.add_argument("--details", type=Path, help="directory of saved get_session JSON")
    args = p.parse_args(argv)
    rows = {s["id"]: s for page in read(args.list) for s in sessions_from(page)}
    board = json.loads(args.board.read_text())
    kept = live_rows(board)
    on_board = {
        r.get("session") for r in board.get("rows", []) if r.get("board") == "sessions"
    }
    details = {}
    for d in read(args.details) if args.details else []:
        d = d.get("ccr", d)
        details[d.get("id")] = d
    safe = 0
    found = candidates(rows.values(), kept)
    for s in found:
        why = reason_to_check(details.get(s["id"]), s["id"] in on_board)
        safe += why is None
        print(
            f"{'ARCHIVE' if why is None else 'CHECK'}\t{s['id']}\t{s.get('title')}"
            + (f"\t{why}" if why else "")
        )
    print(
        f"{safe} safe to archive, {len(found) - safe} to check, {len(rows) - len(found)} left alone"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
