# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""
Summarise a saved ``list_sessions`` result, one line per live session.

Save the Claude Code Remote ``list_sessions`` output to a file (bare JSON, or
the tool-results file as saved, wrapper included), then run::

    python scripts/coord/sessions.py sessions.json

Each line shows the id suffix, status, last update, title, status category,
status detail, context used (``context_usage.used_tokens``) and whether the
session needs action. A session past 300k tokens (owner decisions USE-1, USE-2) of context is flagged
``ROTATE``: the coordinator asks it for a hand-off note and a fresh session.
``list_sessions`` does not report context reliably: ``?`` means unknown.
Before deciding on rotation, the coordinator must read ``get_session``'s
``context_usage``; this script reads a saved file and cannot call tools.
A session whose status or bucket is ``requires_action`` or ``blocked`` gets a
trailing ``BLOCKED <N>m`` (minutes since ``updated_at``); ``--blocked-over MINUTES``
prints only the blocked sessions at least that old (the coordinator's watchdog).
Archived sessions are left out. Missing fields print as ``-``, except context,
which prints ``?``.
"""

import argparse
import json
import math
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

ARCHIVED = {"SESSION_STATUS_ARCHIVED", "archived"}
ROTATE_TOKENS = 300_000
# A row's closing status, as its own phrase; "not yet to archive" is not one.
TO_ARCHIVE = re.compile(r"(?:^|[·,;:(—–])\s*to archive[\s.)*]*$", re.IGNORECASE)


def strip_prefix(value, prefix):
    if isinstance(value, str) and value.startswith(prefix):
        return value[len(prefix) :].lower()
    return value


def sessions_from(payload):
    """Return the session list from the raw tool output, wrapped or not."""
    if isinstance(payload, list):
        return payload
    for key in ("ccr", "result"):
        if isinstance(payload.get(key), dict):
            return sessions_from(payload[key])
    return payload.get("data") or payload.get("sessions") or []


def fmt(value):
    if value is None or value == "":
        return "-"
    if isinstance(value, bool):
        return "yes" if value else "no"
    return str(value).replace("\n", " ")


def load(text):
    """Parse a saved result: bare JSON, or JSON inside the tool's text wrapper."""
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        start = text.index('{"ccr"') if '{"ccr"' in text else text.index("{")
        return json.JSONDecoder().raw_decode(text, start)[0]
    # A result saved as the tool's content blocks: [{"type": "text", "text": ...}].
    if (
        isinstance(payload, list)
        and payload
        and all(isinstance(b, dict) and b.get("type") == "text" for b in payload)
    ):
        return load("".join(b.get("text", "") for b in payload))
    return payload


def context_tokens(session):
    """Used context tokens, or None when missing or reported as zero."""
    for holder in (session, session.get("session_context") or {}):
        tokens = (holder.get("context_usage") or {}).get("used_tokens")
        if (
            isinstance(tokens, (int, float))
            and not isinstance(tokens, bool)
            and math.isfinite(tokens)
            and tokens > 0
        ):
            return int(tokens)
    return None


def fmt_context(tokens):
    if tokens is None:
        return "?"
    flag = " ROTATE" if tokens > ROTATE_TOKENS else ""
    return f"{round(tokens / 1000)}k{flag}"


BLOCKED = {"requires_action", "blocked"}


def blocked_minutes(session, now):
    """Minutes a blocked session has sat since ``updated_at``, else None."""
    summary = session.get("post_turn_summary") or {}
    states = {
        str(
            strip_prefix(strip_prefix(v, "SESSION_STATUS_BUCKET_"), "SESSION_STATUS_")
        ).lower()
        for v in (
            session.get("session_status"),
            session.get("status"),
            session.get("status_bucket"),
            session.get("status_category"),
            summary.get("status_category"),
        )
        if v
    }
    if not states & BLOCKED or not session.get("updated_at"):
        return None
    updated = datetime.fromisoformat(session["updated_at"].replace("Z", "+00:00"))
    return max(0, int((now - updated).total_seconds() // 60))


def row(session, now=None):
    summary = session.get("post_turn_summary") or {}
    status = session.get("session_status") or session.get("status")
    category = (
        summary.get("status_category")
        or session.get("status_category")
        or session.get("status_bucket")
    )
    updated = session.get("updated_at") or ""
    age = blocked_minutes(session, now or datetime.now(timezone.utc))
    return "  ".join(
        [
            fmt(session.get("id", "")[-6:]),
            fmt(strip_prefix(status, "SESSION_STATUS_")),
            fmt(updated[:16].replace("T", " ")),
            fmt(session.get("title")),
            fmt(strip_prefix(category, "SESSION_STATUS_BUCKET_")),
            fmt(
                summary.get("status_detail")
                or session.get("status_detail")
                or (session.get("external_metadata") or {}).get("task_summary")
            ),
            fmt_context(context_tokens(session)),
            fmt(summary.get("needs_action", session.get("needs_action"))),
        ]
        + ([f"BLOCKED {age}m"] if age is not None else [])
    )


def live(sessions):
    return [
        s
        for s in sessions
        if s.get("session_status") not in ARCHIVED and s.get("status") not in ARCHIVED
    ]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("file", type=Path, help="saved list_sessions JSON")
    parser.add_argument(
        "--blocked-over",
        type=int,
        metavar="MINUTES",
        help="only blocked sessions at least this old",
    )
    parser.add_argument("--now", help="ISO time to measure ages from (tests)")
    args = parser.parse_args(argv)
    now = (
        datetime.fromisoformat(args.now.replace("Z", "+00:00"))
        if args.now
        else datetime.now(timezone.utc)
    )
    for session in live(sessions_from(load(args.file.read_text()))):
        if args.blocked_over is not None:
            age = blocked_minutes(session, now)
            if age is None or age < args.blocked_over:
                continue
        print(row(session, now))
    return 0


if __name__ == "__main__":
    sys.exit(main())
