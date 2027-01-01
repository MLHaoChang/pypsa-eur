"""Read the private coordination issue: what is new for one side, and where each assignment stands. Only reads.

channel.py --issue OWNER/REPO#N [--for Claude|TEAM|Codex|CODEX-0] [--from TEAM|CODEX-0] [--since ISO-TIME] [--watch SECONDS]
channel.py --file comments.json ...        (the same from a saved answer, without a network)

"Codex" means all Codex teams. A comment's sender line says who wrote it; the account is the same for both sides, so it proves nothing.
--watch ends with exit code 10 as soon as a new comment for that side is there, else 0 after 110 minutes.
"""

import argparse
import hashlib
import json
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode

EVENTS = ("OFFER", "ACK", "STATUS", "BLOCKED", "HANDOFF", "RELEASE", "WITHDRAW")
FIELD = re.compile(r"^\*{0,2}([A-Z][A-Za-z /]+?)\*{0,2}:\*{0,2}\s*(.*)$")
NEXT = {"OFFER": "offered, not acknowledged", "ACK": "acknowledged, in work", "BLOCKED": "blocked",
        "HANDOFF": "handed over for review", "RELEASE": "ended", "WITHDRAW": "ended"}

# The one list of teams: who fills each place and which session leads it and sends its ACKs (HYBRID-TEAM-4, TEAM-SWAP-1)
TEAM_LIST = json.loads((Path(__file__).resolve().parents[1] / "data/teams.json").read_text())
TEAMS = {team: row["lead"] for team, row in TEAM_LIST.items()}
# Coordinates on the teams' side: writes and receives messages, never holds or changes an assignment
HELPERS = {"CODEX-0": "gridspine-codex-0"}
BROADCAST = re.compile(r"^all(?:\s+(?:codex(?:\s+teams?)?|teams?))?(?:$|[,;])", re.I)
NAMED_FROM = "2026-12-31T09:15:00Z"  # before this there was one team, and nobody named it


def teams_in(text):
    """The teams a text names, by team or by the session that leads it. Unknown ones come back too."""
    found = set(re.findall(r"(?<![\w-])CODEX-[A-Z0-9]+(?:-[A-Z0-9]+)*(?![\w-])", text.upper()))
    for team, row in TEAM_LIST.items():
        aliases = (row["lead"], *row["earlier_leads"])
        if any(re.search(rf"(?<![\w-]){re.escape(alias)}(?![\w-])", text, re.I) for alias in aliases):
            found.add(team)
    for helper, session in HELPERS.items():
        if re.search(rf"(?<![\w-]){re.escape(session)}(?![\w-])", text, re.I):
            found.add(helper)
    return found


def add_teams(out):
    """out["from"] and out["to"]: sets of teams or {"CLAUDE"}. Returns what is wrong."""
    problems, sender = [], out.get("sender", "")
    old = out["at"] < NAMED_FROM
    if "claude" in sender.lower():
        out["from"] = {"CLAUDE"}
        out["to"] = teams_in(out.get("recipient", "") + " " + out.get("team", ""))
        if BROADCAST.match(out.get("recipient", "")):
            out["to"].update(TEAMS)
        if not out["to"]:
            out["to"] = {"CODEX-A"} if old else set(TEAMS)
            if not old and out.get("event") in ("OFFER", "WITHDRAW"):
                problems.append("names no Codex team as Recipient")
        elif out.get("event") == "OFFER" and len(out["to"]) > 1:
            problems.append("an OFFER goes to one team")
    else:
        out["from"] = teams_in(" ".join(out.get(k, "") for k in ("sender", "team", "session")))
        for helper, session in HELPERS.items():
            if out.get("session", "").strip("` ").casefold() == session:
                out["from"] = {helper}  # its Sender line may name the team it speaks about
        if not out["from"] and old:
            out["from"] = {"CODEX-A"}
        if len(out["from"]) != 1:
            problems.append("names no Codex team as Sender" if not out["from"] else "names two Codex teams as Sender")
        out["to"] = teams_in(out.get("recipient", "")) | ({"CLAUDE"} if "claude" in out.get("recipient", "claude").lower() else set())
        if BROADCAST.match(out.get("recipient", "")):
            out["to"].update(TEAMS)
    if out.get("event") in ("ACK", "HANDOFF", "BLOCKED", "RELEASE") and len(out["from"]) == 1:
        row = TEAM_LIST.get(next(iter(out["from"])), {})
        if (cutover := row.get("lead_since")) and out["at"] >= cutover:
            if out.get("session", "").casefold() != row["lead"].casefold():
                problems.append("assignment event requires the current lead session after cutover")
    if unknown := (out["from"] | out["to"]) - set(TEAMS) - set(HELPERS) - {"CLAUDE"}:
        problems.append("unknown team " + ", ".join(sorted(unknown)))
    return problems


def parse(comment):
    """One comment as a dict; problems name what is missing."""
    out, last = {}, None
    for line in comment["body"].splitlines():
        m = FIELD.match(line.strip())
        if m:
            last = m[1].strip().lower()
            out.setdefault(last, m[2].strip())
        elif last and line.strip() and not line.startswith("---"):
            out[last] = (out[last] + "\n" + line.strip()).strip()
    out["at"], out["url"] = comment["created_at"], comment.get("html_url", "")
    problems = []
    if out.get("event") not in EVENTS:
        problems.append("no known Event")
    if not out.get("sender"):
        problems.append("no Sender")
    if out.get("event") in ("OFFER", "ACK", "HANDOFF", "RELEASE", "WITHDRAW") and not re.fullmatch(
        r"CX-\d{3}-r\d+", out.get("assignment id", "")
    ):
        problems.append("no valid Assignment ID")
    if out.get("event") in ("OFFER", "WITHDRAW") and "claude" not in out.get("sender", "").lower():
        problems.append("only the coordinator offers or withdraws")
    out["problems"] = problems + add_teams(out)
    return out


def standings(events, holders=None, teams=None):
    """Assignment id -> state. An older revision is void once a newer one is offered.

    The first valid ACK holds the assignment; ``holders`` receives its Session line. A second ACK from another
    session is a problem and changes nothing. ``teams`` receives the team it was offered to; only that team can
    acknowledge, hand over, block or give back."""
    state, holders, teams = {}, {} if holders is None else holders, {} if teams is None else teams
    for e in events:
        aid = e.get("assignment id")
        if e["problems"] or not aid:
            continue
        kind = e["event"]
        if kind == "OFFER":
            base, rev = aid.rsplit("-r", 1)
            for other in state:
                if other.startswith(base + "-r") and int(other.rsplit("-r", 1)[1]) < int(rev):
                    state[other] = "void (newer revision)"
            state[aid] = NEXT[kind]
            teams[aid] = next(iter(e["to"]))
        elif aid not in state:
            e["problems"].append("names an assignment that was never offered")
        elif state[aid].startswith(("void", "ended")):
            e["problems"].append("names an assignment that is " + state[aid])
        elif e["from"] <= set(HELPERS) and kind == "STATUS":
            continue  # may speak about any assignment, changes none
        elif e["from"] != {"CLAUDE"} and e["from"] != {teams[aid]}:
            e["problems"].append(f"it belongs to {teams[aid]}, not to {', '.join(sorted(e['from']))}")
        elif kind == "ACK" and holders.setdefault(aid, e.get("session", "")) != e.get("session", ""):
            e["problems"].append("already held by session " + (holders[aid] or "(not named)"))
        elif kind != "ACK" and state[aid].startswith("offered") and kind in ("HANDOFF", "RELEASE"):
            e["problems"].append(kind + " without an ACK")
        elif kind in NEXT:
            state[aid] = NEXT[kind]
    return state


def fetch(issue):
    repo, number = issue.split("#")
    out, page = [], 1
    while True:
        got = json.loads(subprocess.run(
            ["gh", "api", f"repos/{repo}/issues/{number}/comments?per_page=100&page={page}"],
            check=True, capture_output=True, text=True).stdout)
        out += got
        if len(got) < 100:
            return out
        page += 1



def comment_cursor(row):
    """Identify the anchor and detect edits, including edits in the same second."""
    return {
        "id": row["id"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "digest": hashlib.sha256(row["body"].encode()).hexdigest(),
    }


def fetch_since(issue, anchor, page_size=100):
    """Return all unseen comments or None when a full read is required."""
    repo, number = issue.split("#")
    start = datetime.fromisoformat(anchor["created_at"]) - timedelta(seconds=1)
    since = start.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    def pages():
        rows, page = [], 1
        while True:
            query = urlencode(dict(since=since, per_page=page_size, page=page,
                                   sort="created", direction="asc"))
            path = f"repos/{repo}/issues/{number}/comments?{query}"
            batch = json.loads(subprocess.check_output(["gh", "api", path], text=True))
            rows.extend(batch)
            if len(batch) < page_size:
                return rows, page
            page += 1

    rows, page = pages()
    # Offset pages can shift if a comment is deleted during retrieval.
    if page > 1 and rows != pages()[0]:
        return None
    ids = [row["id"] for row in rows]
    if ids != sorted(set(ids)) or anchor["id"] not in ids:
        return None
    i = ids.index(anchor["id"])
    if comment_cursor(rows[i]) != anchor:
        return None
    if any(row["updated_at"] >= anchor["created_at"] for row in rows[:i]):
        return None
    return rows[i + 1:]


def new_for(events, side, since):
    side = side.upper()
    mine = set(TEAMS) if side == "CODEX" else {side}
    return [e for e in events if e["at"] > since and e["to"] & mine and not e["from"] & mine]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--issue")
    p.add_argument("--file")
    p.add_argument("--for", dest="side", default="Claude")
    p.add_argument("--since", default="")
    p.add_argument("--from", dest="sender", default="", help="only messages of this team or helper")
    p.add_argument("--watch", type=int, default=0)
    a = p.parse_args()
    if a.side.upper() not in {"CLAUDE", "CODEX", *TEAMS, *HELPERS}:
        sys.exit(f"--for takes Claude, Codex or one of {', '.join([*TEAMS, *HELPERS])}")
    end = time.time() + 110 * 60
    while True:
        try:
            events = [parse(c) for c in (json.load(open(a.file)) if a.file else fetch(a.issue))]
        except subprocess.CalledProcessError as e:
            if not a.watch or time.time() > end:
                sys.exit("cannot read the issue: " + e.stderr.strip()[:200])
            time.sleep(a.watch)
            continue
        teams = {}
        state, new = standings(events, teams=teams), new_for(events, a.side, a.since)
        new = [e for e in new if not a.sender or a.sender.upper() in e["from"]]
        if new or not a.watch or time.time() > end:
            break
        time.sleep(a.watch)
    for e in new:
        print(f"{e['at']} {e.get('event')} {e.get('assignment id', '')} from {e.get('sender')} {e['url']}"
              + (f"  PROBLEM: {'; '.join(e['problems'])}" if e["problems"] else ""))
    for aid, s in sorted(state.items()):
        if a.side.upper() in ("CLAUDE", "CODEX", teams[aid]):
            print(f"{aid} {teams[aid]}: {s}")
    sys.exit(10 if new and a.watch else 0)


if __name__ == "__main__":
    main()
