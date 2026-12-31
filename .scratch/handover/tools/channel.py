"""Read the private coordination issue: what is new for one side, and where each assignment stands. Only reads.

channel.py --issue OWNER/REPO#N [--for Codex|Claude] [--since ISO-TIME] [--watch SECONDS]
channel.py --file comments.json ...        (the same from a saved answer, without a network)

A comment's sender line says who wrote it; the account is the same for both sides, so it proves nothing.
--watch ends with exit code 10 as soon as a new comment for that side is there, else 0 after 110 minutes.
"""

import argparse
import json
import re
import subprocess
import sys
import time

EVENTS = ("OFFER", "ACK", "STATUS", "BLOCKED", "HANDOFF", "RELEASE", "WITHDRAW")
FIELD = re.compile(r"^\*{0,2}([A-Z][A-Za-z /]+?)\*{0,2}:\*{0,2}\s*(.*)$")
NEXT = {"OFFER": "offered, not acknowledged", "ACK": "acknowledged, in work", "BLOCKED": "blocked",
        "HANDOFF": "handed over for review", "RELEASE": "ended", "WITHDRAW": "ended"}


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
    out["problems"] = problems
    return out


def standings(events, holders=None):
    """Assignment id -> state. An older revision is void once a newer one is offered.

    The first valid ACK holds the assignment; ``holders`` receives its Session line. A second ACK from another
    session is a problem and changes nothing."""
    state, holders = {}, {} if holders is None else holders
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
        elif aid not in state:
            e["problems"].append("names an assignment that was never offered")
        elif state[aid].startswith(("void", "ended")):
            e["problems"].append("names an assignment that is " + state[aid])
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


def new_for(events, side, since):
    return [e for e in events if e["at"] > since and side.lower() in e.get("recipient", side).lower()
            and side.lower() not in e.get("sender", "").lower()]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--issue")
    p.add_argument("--file")
    p.add_argument("--for", dest="side", default="Claude")
    p.add_argument("--since", default="")
    p.add_argument("--watch", type=int, default=0)
    a = p.parse_args()
    end = time.time() + 110 * 60
    while True:
        try:
            events = [parse(c) for c in (json.load(open(a.file)) if a.file else fetch(a.issue))]
        except subprocess.CalledProcessError as e:
            if not a.watch or time.time() > end:
                sys.exit("cannot read the issue: " + e.stderr.strip()[:200])
            time.sleep(a.watch)
            continue
        state, new = standings(events), new_for(events, a.side, a.since)
        if new or not a.watch or time.time() > end:
            break
        time.sleep(a.watch)
    for e in new:
        print(f"{e['at']} {e.get('event')} {e.get('assignment id', '')} from {e.get('sender')} {e['url']}"
              + (f"  PROBLEM: {'; '.join(e['problems'])}" if e["problems"] else ""))
    for aid, s in sorted(state.items()):
        print(f"{aid}: {s}")
    sys.exit(10 if new and a.watch else 0)


if __name__ == "__main__":
    main()
