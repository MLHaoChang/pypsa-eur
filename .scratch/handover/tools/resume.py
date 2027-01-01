"""Where does each Codex assignment stand? Rebuilt from GitHub alone: channel, register, branch, pull request.

resume.py --for TEAM|Codex|Claude [--channel OWNER/REPO#N]     only reads; needs a signed-in gh

For each open assignment: who holds it, the branch's head on GitHub, the pull request, the verdicts on exactly that
head and on older ones, the last message, and the next step. Verdict lines are read like the merge check reads them;
the merge check (scripts/coord/premerge.sh on master) decides, not this tool.

--quick TEAM_CURSOR_FILE prints updates since the last verified comment. Keep the cursor
local to that team. Use full resume for ownership checks.
"""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import channel

REPO = "MLHaoChang/pypsa-eur"
HERE = os.path.dirname(os.path.abspath(__file__))
VERDICT = re.compile(r"^(GK|SECOND PASS|SECURITY|UX|FINANCE) (OK|NOT OK) @([0-9a-f]{40})\b")


def gh(path):
    return json.loads(subprocess.run(["gh", "api", path], check=True, capture_output=True, text=True).stdout)


def verdicts(comments, head):
    """Last verdict per reviewer kind: on this head, and those that name an older one."""
    now, old = {}, {}
    for c in comments:
        m = VERDICT.match(c["body"].lstrip())
        if m:
            (now if m[3] == head else old)[m[1]] = (m[2], c.get("html_url", ""))
    return now, {k: v for k, v in old.items() if k not in now}


def next_step(state, head, pr, now, side):
    """One sentence, from what GitHub shows. Order: the channel, then the branch, then the pull request."""
    codex = side.lower().startswith("codex")
    if state.startswith("offered"):
        return "check it, then ACK or BLOCKED" if codex else "wait for the ACK"
    if state == "blocked":
        return "wait for the coordinator's answer" if codex else "answer the BLOCKED message"
    if not head:
        return "nothing is pushed: start from the specification" if codex else "wait; nothing is pushed yet"
    if not pr:
        return "go on with the branch, then open the draft PR" if codex else "wait for the draft PR"
    if pr["state"] == "closed":
        return "ended" if not codex and pr.get("merged_at") is None else "coordinator sends RELEASE"
    if any(v[0] == "NOT OK" for v in now.values()):
        return "fix the points, push, HANDOFF with the new head" if codex else "wait for the fixes"
    if state.startswith("handed over"):
        return "wait for the reviews" if codex else "call the missing reviewers, then the batch"
    return "finish, then HANDOFF with the full head sha" if codex else "wait for the HANDOFF"



def register_revision():
    path = Path(HERE).parent / "data" / "assignments.json"
    digest = hashlib.sha256(path.read_bytes())
    digest.update(json.dumps(channel.TEAM_LIST, sort_keys=True).encode())
    return digest.hexdigest()


def load_cursor(path, side, issue, register_commit):
    try:
        saved = json.loads(path.read_text())
        if (saved["team"], saved["issue"], saved["register"]) != (
            side, issue, register_commit
        ):
            return None
        anchor = saved["anchor"]
        if not isinstance(anchor["id"], int) or any(
            not isinstance(anchor[k], str) for k in ("created_at", "updated_at", "digest")
        ):
            return None
        return anchor
    except (OSError, ValueError, KeyError, TypeError):
        return None


def save_cursor(path, side, issue, register_commit, rows):
    if rows:
        path.write_text(json.dumps(dict(
            team=side, issue=issue, register=register_commit,
            anchor=channel.comment_cursor(rows[-1]),
        )) + "\n")


def print_updates(rows, side):
    for event in channel.new_for([channel.parse(row) for row in rows], side, ""):
        print(event["url"], event.get("event", ""), event.get("assignment id", ""))
        for key in ("evidence", "next action"):
            if value := event.get(key):
                print(value)
    print("Use full resume and fresh ownership checks before ACK or push.")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--for", dest="side", default="Codex")
    p.add_argument("--channel", default="MLHaoChang/gridspine-private#1")
    p.add_argument("--quick", type=Path, metavar="TEAM_CURSOR_FILE",
                   help="read new messages using a team-local cursor; fall back to full resume")
    a = p.parse_args()
    if a.side.upper() not in {"CLAUDE", "CODEX", *channel.TEAMS}:
        sys.exit(f"--for takes Claude, Codex or one of {', '.join(channel.TEAMS)}")
    side = a.side.upper()
    if a.quick and side not in channel.TEAMS:
        p.error("--quick requires --for with a registered team")
    register_commit = None
    anchor = None
    try:
        if a.quick:
            register_commit = register_revision()
            if anchor := load_cursor(a.quick, side, a.channel, register_commit):
                try:
                    updates = channel.fetch_since(a.channel, anchor)
                except (subprocess.CalledProcessError, ValueError, KeyError, TypeError):
                    updates = None
                if updates is not None:
                    print_updates(updates, side)
                    save_cursor(a.quick, side, a.channel, register_commit, updates)
                    return
        if a.quick:
            print("Cursor unavailable or stale. Running full resume.")
        channel_comments = channel.fetch(a.channel)
        events = [channel.parse(c) for c in channel_comments]
    except subprocess.CalledProcessError as e:
        sys.exit("cannot read the channel: " + (e.stderr or str(e)).strip()[:200])
    holders, teams = {}, {}
    states = channel.standings(events, holders, teams)
    given = json.load(open(os.path.join(HERE, "..", "data", "assignments.json")))["assignments"]
    given = given if isinstance(given, list) else [dict(v, id=k) for k, v in given.items()]
    register = {g.get("assignment_id") or g.get("id"): g for g in given}
    for aid in sorted(set(states) | set(register)):
        state = states.get(aid, "in the register, not offered")
        team = teams.get(aid) or register[aid].get("team", "CODEX-A")
        if state.startswith(("void", "ended")) or a.side.upper() not in ("CLAUDE", "CODEX", team):
            continue
        mine = [e for e in events if e.get("assignment id") == aid]
        offer = next((e for e in mine if e.get("event") == "OFFER"), {})
        branch = offer.get("branch") or register.get(aid, {}).get("branch", "")
        branch = branch.strip("`").split()[0] if branch else ""
        branch = branch if branch.startswith("codex/") else ""  # a package of reading has none
        head = pr = None
        now = old = {}
        if branch:
            refs = gh(f"repos/{REPO}/git/matching-refs/heads/{branch}")
            head = next((r["object"]["sha"] for r in refs if r["ref"] == "refs/heads/" + branch), None)
            prs = gh(f"repos/{REPO}/pulls?state=all&head={REPO.split('/')[0]}:{branch}")
            pr = prs[0] if prs else None
        if pr:
            comments, page = [], 1
            while True:
                got = gh(f"repos/{REPO}/issues/{pr['number']}/comments?per_page=100&page={page}")
                comments += got
                if len(got) < 100:
                    break
                page += 1
            now, old = verdicts(comments, pr["head"]["sha"])
        print(f"\n{aid} {team}: {state}" + (f", held by {holders[aid]}" if holders.get(aid) else ""))
        if aid not in register:
            print("  PROBLEM: offered but not in the register")
        elif register[aid].get("team", "CODEX-A") != team:
            print(f"  PROBLEM: offered to {team}, but the register says {register[aid]['team']}")
        print(f"  specification: {offer.get('specification path', '-')}")
        print(f"  branch: {branch or '-'} @ {head or 'nothing pushed'}")
        if pr:
            print(f"  PR: {pr['html_url']} {pr['state']}{' draft' if pr.get('draft') else ''}")
        for kind, (v, url) in now.items():
            print(f"  {kind} {v} on this head {url}")
        for kind, (v, url) in old.items():
            print(f"  {kind} {v} on an OLDER head {url}")
        if mine:
            print(f"  last message: {mine[-1]['at']} {mine[-1].get('event')} from {mine[-1].get('sender')} {mine[-1]['url']}")
        print(f"  next: {next_step(state, head, pr, now, a.side)}")
    for e in events:
        if e["problems"]:
            print(f"\nmessage not understood: {e['url']}: {'; '.join(e['problems'])}")
    if a.quick:
        since = anchor["created_at"] if anchor else ""
        print_updates(
            [row for row in channel_comments if row["updated_at"] >= since],
            side,
        )
        try:
            stable = channel.fetch(a.channel) == channel_comments
        except (subprocess.CalledProcessError, ValueError):
            stable = False
        if stable:
            save_cursor(a.quick, side, a.channel, register_commit, channel_comments)
        else:
            print("Channel changed during full read. Cursor unchanged.")


if __name__ == "__main__":
    main()
