#!/usr/bin/env python3
"""
Is a package free to be given out or started?

    python3 .scratch/handover/tools/check_assignment.py CX-001-r1
    python3 .scratch/handover/tools/check_assignment.py 'pypsa-gui/backend/services/new/**' tests/x.py
    ... --team CODEX-B   # refuses a package of another Codex team
    ... --prs prs.json   # no network: {"open": {"123": {"branch": "...", "files": ["..."]}}, "merged": [3352]}
    ... --data <folder>  # another handover folder (tests)

Exit code 0: free. 1: not free, one reason per line. 2: the check could not be
made, which is no permission either. A path may end in ``/**`` (a whole folder)
or hold ``*``. It looks at open pull requests, other assignments, files that
tasks reserve, pushed branches without a pull request (data/branch-files.tsv,
as fresh as the last register.py run), files that only the coordinator hands
out (data/shared-files.json) and the parts of the notes in work/ on
unpublished work, next steps and files.
"""

import argparse
import fnmatch
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
HEADING = re.compile(r"unpublished|not pushed|next|to build|reserved|files", re.I)
NAMED = re.compile(r"`([^`\s]*[\w*]\.\w{1,5}|[^`\s]*/(?:\*\*)?)`")

# folders that hold half the code: a note that names one says nothing about a package
BROAD = {"pypsa-gui", "backend", "frontend", "src", "services", "tests", "routers", "models", "scripts", "coord", "gridspine", "doc", "docs", "release-notes.d", ".scratch"}


def meet(a, b):
    """Two paths or patterns that can name the same file."""
    a, b = (p[:-2] if p.endswith("/**") else p for p in (a, b))
    if a.endswith("/") or b.endswith("/"):
        return (a.endswith("/") and b.startswith(a)) or (b.endswith("/") and a.startswith(b))
    return a == b or fnmatch.fnmatchcase(a, b) or fnmatch.fnmatchcase(b, a)


def overlaps(wanted, others):
    return sorted({o for o in others if any(meet(w, o) for w in wanted)})


def note_names(name, wanted):
    """A note often leaves out the start of a path: compare the ends, on whole folders."""
    name = name.removeprefix("./").lstrip("/")
    if not name:
        return False
    if name.endswith(("/", "/**")):
        folder = name.removesuffix("**")
        if folder.strip("/").rsplit("/", 1)[-1] in BROAD:
            return False
        return any(folder in "/" + w.removesuffix("**") if folder.startswith("/") else ("/" + folder) in "/" + w.removesuffix("**") for w in wanted)
    for w in wanted:
        if meet(name, w) or w.endswith("/" + name):
            return True
        # a file inside a wanted folder, written from a later folder on
        parts = w.removesuffix("**").strip("/").split("/") if w.endswith("/**") else []
        if any(name.startswith("/".join(parts[i:]) + "/") for i in range(len(parts))):
            return True
    return False


def from_notes(folder, wanted):
    for note in sorted(folder.glob("*.md")):
        if note.name == "README.md":
            continue
        inside = False
        for line in note.read_text(encoding="utf-8").splitlines():
            if line.startswith("#"):
                inside = bool(HEADING.search(line))
            elif inside:
                for name in NAMED.findall(line):
                    if note_names(name, wanted):
                        yield f"the note work/{note.name} names {name} under its unpublished or next work"


def github():
    import register as r

    prs = [p for p in r.h.open_prs()]
    # one GitHub account has one limit for all of us: the files of a head that didn't change are kept on this machine
    store = Path.home() / ".cache" / "gridspine-pr-files.json"
    try:
        old = json.loads(store.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        old = {}
    key = {p["number"]: f"{p['number']} {p['head']['sha']} {p['base']['sha']}" for p in prs}
    with ThreadPoolExecutor(8) as pool:
        files = list(pool.map(lambda p: old.get(key[p["number"]]) or r.files_of(p["number"]), prs))
    store.parent.mkdir(parents=True, exist_ok=True)
    store.write_text(json.dumps({key[p["number"]]: f for p, f in zip(prs, files)}), encoding="utf-8")
    return {"open": {str(p["number"]): {"branch": p["head"]["ref"], "files": f} for p, f in zip(prs, files)}, "merged": None}


def pr_merged(number, prs):
    if str(number) in prs["open"]:
        return False
    if prs.get("merged") is not None:
        return number in prs["merged"]
    import register as r

    return bool(r.gh(f"pulls/{number}")["merged"])


def reasons(targets, kept, prs, folder, team=None):
    """Every reason why the package is not free; an empty list when it is."""
    known = {a["id"]: a for a in kept["assignments"]}
    me = known.get(targets[0]) if len(targets) == 1 else None
    if me is None and any(re.fullmatch(r"[A-Z]+-\d+(-r\d+)?", t) for t in targets):
        return [f"{targets[0]} is not in data/assignments.json: an older or unknown assignment gives no permission"]
    # "released": files the coordinator gave this one package although others hold them, each with the exact places or reason
    wanted = [f for f in me["files"] if f not in me.get("released", {})] if me else targets
    found = []
    if me and me["state"] == "RELEASED":
        found.append(f"{me['id']} has been released")
    if me and team and me.get("team", "CODEX-A") != team.upper():
        found.append(f"{me['id']} belongs to {me.get('team', 'CODEX-A')}, not to {team.upper()}")
    if me:
        base, rev = me["id"].rsplit("-r", 1)
        for other in known.values():
            same, newer = other["id"].rsplit("-r", 1)
            if same == base and int(newer) > int(rev):
                found.append(f"{other['id']} has replaced it")
            if other is not me and me["branch"].startswith("codex/") and other["branch"] == me["branch"] and same != base:
                found.append(f"assignment {other['id']} has the same branch")
    table = folder / "data" / "shared-files.json"
    shared = json.loads(table.read_text(encoding="utf-8")) if table.exists() else {}
    for pattern, how in shared.items():
        # files with rules are never part of a package, even if its row names them
        if (how.startswith("rules") or pattern not in (me or {}).get("shared", [])) and overlaps(wanted, [pattern]):
            found.append(f"{pattern} is a shared file: {how}")
    for number, pr in prs["open"].items():
        if me and pr["branch"] == me["branch"]:
            continue
        if hit := overlaps(wanted, pr["files"]):
            found.append(f"open pull request #{number} changes {', '.join(hit[:5])}")
    for other in known.values():
        if other is me or other["state"] == "RELEASED" or (me and other["id"].rsplit("-r", 1)[0] == me["id"].rsplit("-r", 1)[0]):
            continue
        if hit := overlaps(wanted, other["files"]):
            found.append(f"assignment {other['id']} has {', '.join(hit[:5])}")
    for number, task in kept["tasks"].items():
        if task["status"] != "MERGED" and not (me and int(number) == me["task"]):
            if hit := overlaps(wanted, task.get("files", [])):
                found.append(f"task {number} ({task['platform']}) reserves {', '.join(hit[:5])}")
    table = folder / "data" / "branch-files.tsv"
    by_branch = {}
    for row in table.read_text(encoding="utf-8").splitlines()[1:] if table.exists() else []:
        branch, file = row.split("\t")
        by_branch.setdefault(branch, []).append(file)
    for branch, files in by_branch.items():
        if not (me and branch == me["branch"]) and (hit := overlaps(wanted, files)):
            found.append(f"branch {branch}, without a pull request, changes {', '.join(hit[:5])}")
    found += dict.fromkeys(from_notes(folder / "work", wanted))
    for need in me["depends"] if me else []:
        if str(need).startswith("#"):
            live = pr_merged(int(need[1:]), prs)
        else:
            live = kept["tasks"].get(str(int(need)), {}).get("status") == "MERGED"
        if not live:
            found.append(f"it depends on {need}, which is not merged")
    return found


def main(argv=None):
    parser = argparse.ArgumentParser(description="Is a package free to be given out or started?")
    parser.add_argument("target", nargs="+", help="one assignment id, or paths")
    parser.add_argument("--team", help="the Codex team that asks: CODEX-A, CODEX-B or CODEX-C")
    parser.add_argument("--prs", help="file with the open pull requests; then no network is used")
    parser.add_argument("--data", default=str(HERE), help="handover folder")
    args = parser.parse_args(argv)
    folder = Path(args.data)
    try:
        kept = json.loads((folder / "data" / "assignments.json").read_text(encoding="utf-8"))
        prs = json.loads(Path(args.prs).read_text(encoding="utf-8")) if args.prs else github()
        found = reasons(args.target, kept, prs, folder, args.team)
    except Exception as err:  # noqa: BLE001 - whatever went wrong, the answer must not read as "free"
        print(f"NOT CHECKED: {type(err).__name__}: {err}", file=sys.stderr)
        return 2
    print("\n".join(f"NOT FREE: {r}" for r in found) or "free: " + " ".join(args.target))
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
