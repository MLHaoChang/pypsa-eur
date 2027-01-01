"""How many offered packages wait for each Codex team (owner rule CODEX-QUEUE-1: never fewer than five; a pilot team holds one package, so it is never low).

queue_level.py [--channel OWNER/REPO#N]     exit 1 when a team has fewer than five waiting; only reads
"""

import collections
import sys

import channel

LOW, FULL = 5, 8


def levels(events):
    teams = {}
    state = channel.standings(events, teams=teams)
    count = {t: collections.Counter() for t in channel.TEAMS}
    for aid, s in state.items():
        count[teams[aid]]["waiting" if s.startswith("offered") else "work" if s.startswith("ack") or s == "blocked" else "review" if s.startswith("handed") else "ended"] += 1
    return count


def main():
    issue = sys.argv[2] if sys.argv[1:2] == ["--channel"] else "MLHaoChang/gridspine-private#1"
    low = False
    for team, c in levels([channel.parse(x) for x in channel.fetch(issue)]).items():
        need = FULL - c["waiting"] if c["waiting"] < LOW and not channel.TEAM_LIST[team].get("pilot") else 0
        low |= bool(need)
        print(f"{team}: {c['work']} in work, {c['review']} in review, {c['waiting']} waiting" + (f"  LOW: offer {need} more" if need else ""))
    sys.exit(1 if low else 0)


if __name__ == "__main__":
    main()
