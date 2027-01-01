#!/usr/bin/env python3
"""heartbeat.py [--limit 30] [--watch 600] [--skip B]: which Codex team has shown no sign of life?
A sign of life is a commit on the team's branch state/codex-<x> in the private repository (STATE.md) or a message on the channel.
A team whose STATE.md starts with "IDLE" is not reported. Exit 10 when a team is silent for longer than the limit (minutes)."""
import argparse, base64, datetime as dt, json, re, subprocess, sys, time

import channel

R = "repos/MLHaoChang/gridspine-private"

def api(path):
    p = subprocess.run(["gh", "api", path], capture_output=True, text=True)
    if p.returncode == 0:
        return json.loads(p.stdout)
    if "404" in p.stderr:
        return None
    raise RuntimeError(p.stderr.strip()[:200])

def when(s): return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))

def silent(now, limit, skip=""):
    since = (now - dt.timedelta(hours=6)).strftime("%Y-%m-%dT%H:%M:%SZ")
    talk = {}
    for page in range(1, 6):
        got = api(f"{R}/issues/1/comments?since={since}&per_page=100&page={page}") or []
        for c in got:
            m = re.search(r"Sender:\W*(CODEX-[A-Z0-9]+(?:-[A-Z0-9]+)*)(?![\w-])", c["body"])
            if m: talk[m[1]] = max(talk.get(m[1], since), c["created_at"])
        if len(got) < 100: break
    skipped_teams = {team.strip().upper() for team in skip.split(",")}
    skipped_teams |= {f"CODEX-{team}" for team in skipped_teams if len(team) == 1}
    out = []
    for t in channel.TEAMS:
        if t in skipped_teams: continue
        f = api(f"{R}/contents/STATE.md?ref=state/{t.lower()}")
        if f and base64.b64decode(f["content"]).decode(errors="replace").lstrip("# \n").upper().startswith("IDLE"): continue
        c = api(f"{R}/commits?sha=state/{t.lower()}&per_page=1") if f else None
        last = max([x for x in (talk.get(t), c and c[0]["commit"]["committer"]["date"]) if x], default=None, key=when)
        age = (now - when(last)).total_seconds() / 60 if last else None
        if age is None or age > limit: out.append(f"{t}: no sign of life since {last or 'more than 6 hours'}")
    return out

if __name__ == "__main__":
    a = argparse.ArgumentParser(); a.add_argument("--limit", type=int, default=30); a.add_argument("--watch", type=int, default=0)
    a.add_argument("--skip", default="", help="teams already reported, for example B"); a = a.parse_args()
    while True:
        try: out = silent(dt.datetime.now(dt.timezone.utc), a.limit, a.skip)
        except (RuntimeError, json.JSONDecodeError) as e: out = []; print("could not ask:", e, flush=True)
        if out: print("\n".join(out)); sys.exit(10)
        if not a.watch: print("all teams alive or idle"); sys.exit(0)
        time.sleep(a.watch)
