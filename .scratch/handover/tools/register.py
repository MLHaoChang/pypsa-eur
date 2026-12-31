#!/usr/bin/env python3
"""
Write TASK-REGISTER.json, TASK-REGISTER.md, PRS.md, FILE-OWNERS.md and FIRST-WAVE.md.

    python3 .scratch/handover/tools/register.py            # everything, 3 to 5 minutes
    python3 .scratch/handover/tools/register.py --no-gates # keeps the reviews read last time

Kept by hand in data/: tasks.json (the plan's tasks), assignments.json (who has
what, landing order, batches), first-wave.json, kept-branches.tsv. Read from
GitHub: open pull requests, their files (data/pr-files.tsv), branches, reviews.
Lines that start with CHECK name what no longer fits: a branch or pull request
that is gone, a first-wave file that somebody has made.
"""

import json
import re
import subprocess
import sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import handover as h

STATUS = {
    "UNASSIGNED_READY": "nobody has it, can start", "ASSIGNED_WAITING": "given to someone, not started",
    "IN_DEVELOPMENT": "being built", "UNPUBLISHED_WORK": "being built, code not on GitHub yet",
    "PR_SUBMITTED": "pull request open, no review yet", "CHANGES_REQUESTED": "the builder has to change something",
    "IN_REVIEW": "reviews under way", "APPROVED": "all reviews in, not in a batch", "AWAITING_CI": "tests are running",
    "AWAITING_MERGE": "approved and planned for the next batch", "MERGED": "live on master",
    "BLOCKED": "waits for other work, nobody has started", "OWNER_DECISION": "waits for the owner",
}
WORDS = ("GK", "SECOND PASS", "SECURITY", "UX", "FINANCE")
SPEC = ".scratch/integrated-tool-2026-12-31/issues/"
CACHE = h.HERE / "data" / "reviews.json"


def gh(path):
    return json.loads(h.run("gh", "api", f"repos/{h.REPO}/{path}"))


def files_of(n):
    found, page = [], 1
    while True:
        part = gh(f"pulls/{n}/files?per_page=100&page={page}")
        found += [f["filename"] for f in part]
        if len(part) < 100:
            return found
        page += 1


def section(text, name):
    m = re.search(rf"^## {name}\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    return re.sub(r"\s+", " ", m[1]).strip() if m else ""


def reviews(numbers):
    if "--no-gates" in sys.argv:
        return json.loads(CACHE.read_text(encoding="utf-8"))
    got = {}
    for n, (states, need) in h.gates(numbers).items():
        got[str(n)] = {"states": dict(re.findall(r"(GK|SECOND PASS|SECURITY|UX|FINANCE)=([^,]+)", states)), "needs": need}
    return got


def fresh(review, sha):
    """A review read on another version says nothing about this one."""
    return review if review.get("sha") == sha else {}


def pr_status(n, review, hand, batch, upcoming):
    need = review.get("needs", "")
    if n in batch["members"] or n == batch["pr"]:
        return "AWAITING_CI"
    if hand.get("status"):
        return hand["status"]
    if n in upcoming["members"]:
        return "AWAITING_MERGE"
    if not need:
        return "PR_SUBMITTED"  # reviews not read yet
    if "builder fixes" in need or "CI failed" in need:
        return "CHANGES_REQUESTED"
    if "review" in need or "re-check" in need:
        return "IN_REVIEW" if any(v != "-" for v in review.get("states", {}).values()) else "PR_SUBMITTED"
    return "AWAITING_CI" if "CI running" in need else "APPROVED"


def pr_codex(status, hand, number, batch):
    if number == batch["pr"]:
        return "WAIT", "one process merges; it changes hands at the cutover", "land it"
    if status in ("AWAITING_CI", "AWAITING_MERGE"):
        return "WAIT", "in a batch: nobody pushes to it", "merge it with its batch"
    if status == "OWNER_DECISION":
        return "WAIT", "the owner has to say yes to this version", "same"
    if status == "APPROVED":
        return "WAIT", "approved; the merge lead takes it", "merge it in the landing order"
    if status in ("IN_REVIEW", "PR_SUBMITTED"):
        return "REVIEW", "a fresh reader can review it; its builder answers", "review it, then drive it"
    return "CONTINUE", "its builder changes it", "continue from its branch"


def main():
    h.run("git", "fetch", "-q", "origin", "master")
    A, tasks = h.data("assignments.json"), h.data("tasks.json")
    who, batch, upcoming = A["sessions"], A["batch"], A["next_batch"]
    heads = dict(
        (ref.split("refs/heads/")[1], sha)
        for sha, ref in (r.split("\t") for r in h.run("git", "ls-remote", "--heads", "origin").splitlines())
    )
    prs = {p["number"]: p for p in h.open_prs()}
    now = datetime.now(UTC).strftime("%d %B %Y, %H:%M UTC")
    live = [n for n in prs if n >= h.OLD]
    with ThreadPoolExecutor(8) as pool:
        files = dict(zip(live, pool.map(files_of, live)))
    read = reviews(live)
    if "--no-gates" not in sys.argv:
        for n in live:
            read.setdefault(str(n), {})["sha"] = prs[n]["head"]["sha"]
    CACHE.write_text(json.dumps(read, indent=0, sort_keys=True), encoding="utf-8")
    (h.HERE / "data" / "pr-files.tsv").write_text(
        "pr\tfile\n" + "".join(f"#{n}\t{f}\n" for n in sorted(files, reverse=True) for f in files[n]), encoding="utf-8")
    problems = []

    def session(key):
        return who.get(key, "")

    order = {n: i for i, n in enumerate(A["landing_order"])}
    entries, of_task = {}, defaultdict(list)
    for t, a in A["tasks"].items():
        for n in a.get("prs", []):
            of_task[n].append(int(t))
    for n in sorted(live, reverse=True):
        p, hand, review = prs[n], A["prs"].get(str(n), {}), fresh(read.get(str(n), {}), prs[n]["head"]["sha"])
        status = pr_status(n, review, hand, batch, upcoming)
        now_, why, after = pr_codex(status, hand, n, batch)
        if hand.get("codex"):
            now_, why = hand["codex"], "its builder rests; nobody works on it now"
        if not hand:
            problems.append(f"#{n} has no line in assignments.json")
        entries[n] = {
            "id": f"#{n}", "kind": "task-pr" if of_task[n] else "open-change", "title": p["title"], "tasks": of_task[n],
            "status": status, "assigned_to": session(hand.get("builder", "")), "branch": p["head"]["ref"],
            "sha": p["head"]["sha"], "base": p["base"]["ref"], "draft": p["draft"],
            "batch": batch["name"] if n in batch["members"] else upcoming["name"] if n in upcoming["members"] else "",
            "verdicts": review.get("states", {}), "missing": review.get("needs") or "reviews of this version not read yet",
            "waits_for": hand.get("waits", ""), "next_step": hand.get("next", "") or "see what is missing",
            "overlap": hand.get("overlap", ""), "landing_place": order.get(n, 999) + 1, "files_changed": len(files[n]),
            "codex": now_, "codex_why": why, "after_cutover": after,
        }

    number = {t["k"]: t["n"] for t in tasks}
    merged = {int(k) for k, v in A["tasks"].items() if v["status"] == "MERGED"}
    register = []
    for t in sorted(tasks, key=lambda t: t["n"]):
        n = t["n"]
        path = h.HERE.parents[1] / SPEC / t["f"]
        text = path.read_text(encoding="utf-8")
        deps = [d for d in (number.get(b) for b in t["by"]) if d]
        unmet = [d for d in deps if d not in merged]
        a = A["tasks"].get(str(n)) or {
            "status": "BLOCKED", "codex": "WAIT", "why": "waits for " + ", ".join(f"{d:02d}" for d in unmet),
            "after_cutover": "free to take when they are live", "remaining": "everything",
        }
        if str(n) not in A["tasks"] and not unmet:
            problems.append(f"task {n:02d} has no dependency left and no line in assignments.json")
        for b in a.get("branches", []):
            if b not in heads:
                problems.append(f"task {n:02d}: branch {b} does not exist")
        for q in a.get("prs", []):
            if q not in prs and a["status"] != "MERGED":
                problems.append(f"task {n:02d}: #{q} is not open")
        named = sorted(set(re.findall(r"`((?:pypsa-gui|gridspine|services|tests|scripts|project_templates|routers|harness)/[\w./-]+\.\w+)", text)))
        reviewers = re.search(r"Reviewed by: (.*?)(?:\.\s|\.$|\n)", text)
        blocked = re.search(r"^Blocked by: (.*)", text, re.M)
        register.append({
            "id": f"{n:02d}" if n < 100 else str(n), "kind": "task", "title": t["t"], "spec": SPEC + t["f"],
            "step": t["o"], "track": t["tr"], "status": a["status"], "assigned_to": session(a.get("assigned", "")),
            "session_started": a.get("assigned") not in A["not_started"] if a.get("assigned") else None,
            "branches": [{"name": b, "sha": heads.get(b, "")} for b in a.get("branches", [])],
            "prs": [{"number": q, "sha": entries[q]["sha"] if q in entries else "merged", "status": entries[q]["status"] if q in entries else "MERGED",
                     "verdicts": entries[q]["verdicts"] if q in entries else {}, "missing": entries[q]["missing"] if q in entries else ""} for q in a.get("prs", [])],
            "depends_on": [f"{d:02d}" for d in deps], "not_live_yet": [f"{d:02d}" for d in unmet],
            "blocked_by_text": blocked[1] if blocked else "", "files_reserved": a.get("files", []), "files_named_in_spec": named,
            "done": a.get("done", ""), "remaining": a.get("remaining", ""), "done_when": section(text, "Done when"),
            "tests": section(text, "Tests") or "as in `Done when`; scripts/coord/prepush.sh, and the before and after table of the templates if a figure can move",
            "reviewers": reviewers[1] if reviewers else t["rev"], "findings": a.get("findings", ""),
            "owner_decision": a.get("owner", ""), "codex": a["codex"], "codex_why": a.get("why", ""), "after_cutover": a.get("after_cutover", ""),
        })
    old = [
        {"id": f"#{n}", "kind": "old-draft", "title": p["title"], "status": "UNASSIGNED_READY", "assigned_to": "", "branch": p["head"]["ref"],
         "sha": p["head"]["sha"], "codex": "MAY_START", "codex_why": "check whether its test or text is still missing on master, take it over in a small PR, then close it",
         "after_cutover": "same"}
        for n, p in sorted(prs.items()) if n < h.OLD
    ]
    loose = []
    for b, (key, belongs, what) in A["branches_without_pr"].items():
        if b not in heads:
            problems.append(f"branch {b} does not exist")
        if any(e["branch"] == b for e in entries.values()):
            problems.append(f"branch {b} has a pull request now: take it out of branches_without_pr")
        loose.append({"id": b, "kind": "branch-without-pr", "title": what, "status": "IN_DEVELOPMENT", "assigned_to": session(key), "belongs_to": belongs,
                      "branch": b, "sha": heads.get(b, ""), "codex": "CONTINUE", "codex_why": "its builder works on it", "after_cutover": "continue from this branch"})

    counts = Counter(t["status"] for t in register)
    changes = [e for e in entries.values() if e["kind"] == "open-change"]
    texts = {}
    texts["TASK-REGISTER.json"] = json.dumps({
        "written": now, "master": heads["master"], "driver": "Claude until the owner confirms the cutover",
        "status_meaning": STATUS,
        "codex_meaning": {"MAY_START": "nobody has it; may start at the cutover, or before it if the owner says so", "CONTINUE": "work exists on a branch: continue there after the cutover, never write it again",
                          "REVIEW": "an open pull request that a fresh reader can review", "WAIT": "don't start"},
        "task_counts": dict(counts), "batch": batch, "next_batch": upcoming, "tasks": register,
        "pull_requests": list(entries.values()), "branches_without_pr": loose, "old_drafts": old,
    }, ensure_ascii=False, indent=1) + "\n"

    def name(s):
        return f"`{s[-8:]}`" if s else "-"

    # ---- readable board
    out = [
        f"# Task register\n\nWritten by `tools/register.py` on {now}; don't edit by hand. Everything here, with tests and findings, is in `TASK-REGISTER.json`; the files of each pull request are in `data/pr-files.tsv`. master is `{heads['master'][:12]}`.\n\n"
        f"**{len(register)} tasks**, and {len(changes)} open pull requests that belong to no task, {len(loose)} branches without a pull request, {len(old)} old drafts.\n\n"
        "**Ready does not mean free.** Only UNASSIGNED_READY is free. \"Who\" is the end of the session's id; its note is `work/<id>.md`. All reservations end at the cutover.\n\n"
        "| Status | Tasks | Meaning |\n|---|---|---|\n" + "".join(f"| {s} | {counts.get(s, 0)} | {m} |\n" for s, m in STATUS.items())
    ]
    for status in STATUS:
        rows = [t for t in register if t["status"] == status]
        if not rows:
            continue
        out.append(f"\n## {status} ({len(rows)})\n\n| No. | Task | Who | Change | Waits for | Still to do | Codex | After the cutover |\n|---|---|---|---|---|---|---|---|\n")
        for t in rows:
            change = ", ".join([h.link(p["number"]) for p in t["prs"]] + [f"`{b['name']}`" for b in t["branches"] if not any(e["branch"] == b["name"] for e in entries.values())])
            waits = ", ".join(t["not_live_yet"]) or (t["blocked_by_text"] if t["blocked_by_text"].startswith("#") else "")
            if t["owner_decision"] and status == "OWNER_DECISION":
                waits = (waits + "; " if waits else "") + t["owner_decision"]
            out.append(f"| [{t['id']}](../../{t['spec']}) | {h.cell(t['title'])} | {name(t['assigned_to'])}{' (not started)' if t['session_started'] is False else ''} | {change or '-'} | {h.cell(waits)} | "
                       f"{h.cell(t['remaining'])} | {t['codex']}: {h.cell(t['codex_why'])} | {h.cell(t['after_cutover'])} |\n")
    out.append("\n## Branches without a pull request, in work\n\n| Branch | Version | Belongs to | What | Who |\n|---|---|---|---|---|\n" + "".join(
        f"| `{b['branch']}` | {b['sha'][:10]} | {b['belongs_to']} | {h.cell(b['title'])} | {name(b['assigned_to'])} |\n" for b in loose))
    out.append("\nOpen pull requests: `PRS.md`. Who may change which file: `FILE-OWNERS.md`. What to start first: `FIRST-WAVE.md`.\n")
    texts["TASK-REGISTER.md"] = "".join(out)

    # ---- pull requests
    pc = Counter(e["status"] for e in entries.values())
    out = [
        f"# Open pull requests\n\nWritten by `tools/register.py` on {now}; don't edit by hand. {len(live)} open, {len(old)} old drafts. "
        + ", ".join(f"{s} {c}" for s, c in pc.most_common()) + ".\n\n"
        "In the order they are planned to land. **Reviews**: ok = approved on this version; old ok = approved on an earlier one, look again; - = not read. "
        "**Missing** is what the merge check asks for. \"own tests skipped\" means that the batch's full test counts. **Waits for** = must land first. "
        "**Who** = builder now (end of the session's id, note in `work/`). Hand-kept: `data/assignments.json`.\n\n"
        "| PR | Title | Version, base | Task | Who | Status | Reviews | Missing | Waits for | Next step | Overlap or replaced |\n|---|---|---|---|---|---|---|---|---|---|---|\n"
    ]
    for n, e in sorted(entries.items(), key=lambda x: (x[1]["landing_place"], x[0])):
        base = "" if e["base"] == "master" else f", base `{e['base']}`"
        out.append(f"| {h.link(n)} | {h.cell(e['title'])}{' (draft)' if e['draft'] else ''} | `{e['branch']}` @{e['sha'][:10]}{base} | {', '.join(f'{t:02d}' for t in e['tasks']) or '-'} | {name(e['assigned_to'])} | "
                   f"{e['status']}{' (' + e['batch'] + ')' if e['batch'] else ''} | {', '.join(f'{k}: {v}' for k, v in e['verdicts'].items() if v != '-') or '-'} | {h.cell(e['missing'])[:260]} | "
                   f"{h.cell(e['waits_for'])} | {h.cell(e['next_step'])} | {h.cell(e['overlap'])} |\n")
    out.append("\n## Old drafts: check, then close\n\nIs its test or text still missing on master? Then a new small PR takes it over; then it is closed with a note.\n\n| PR | Title | Branch |\n|---|---|---|\n")
    out += [f"| {h.link(int(o['id'][1:]))} | {h.cell(o['title'])} | `{o['branch']}` |\n" for o in old]
    out.append("\n## Branches without a pull request: keep, don't delete\n\n| Branch | Version | What it holds |\n|---|---|---|\n")
    for line in (h.HERE / "data" / "kept-branches.tsv").read_text(encoding="utf-8").splitlines():
        b, what = line.split("\t")
        if b not in heads:
            problems.append(f"kept branch {b} is gone")
        out.append(f"| `{b}` | {heads.get(b, 'GONE')[:10]} | {h.cell(what)} |\n")
    texts["PRS.md"] = "".join(out)

    # ---- file owners
    touched = defaultdict(list)
    for n, e in entries.items():
        if n != batch["pr"]:
            for f in files[n]:
                touched[f].append(n)
    shared = {f: sorted(ns, key=lambda n: order.get(n, 999)) for f, ns in touched.items() if len(ns) > 1}
    product = {f: ns for f, ns in shared.items() if "/tests/" not in f and not f.startswith(("tests/", "doc", ".scratch")) and ".test." not in f}
    owner = {f: next((n for n in ns if n not in batch["members"]), ns[0]) for f, ns in shared.items()}
    h.HERE.joinpath("data", "file-owners.tsv").write_text(
        "file\topen_prs\towner_pr\tlanding_order\n" + "".join(f"{f}\t{len(ns)}\t#{owner[f]}\t{' '.join(f'#{n}' for n in ns)}\n" for f, ns in sorted(shared.items(), key=lambda x: (-len(x[1]), x[0]))), encoding="utf-8")
    hand = (h.HERE / "data" / "file-owners-hand.md").read_text(encoding="utf-8")
    out = [
        f"# Who may change which file\n\nThe tables are written by `tools/register.py` on {now}. {len(shared)} files are touched by more than one open pull request, {len(product)} of them code. "
        "All of them: `data/file-owners.tsv`.\n\n" + hand +
        "\n## Code files that 8 or more open pull requests touch\n\n**Owner** is the next one to land; the others take master in after it. "
        "A pull request built on another one lists that one's files too, so the counts are upper limits.\n\n| File | PRs | Owner now | Landing order |\n|---|---|---|---|\n"
    ]
    out += [f"| `{f}` | {len(ns)} | #{owner[f]} | {' '.join(f'#{n}' for n in ns)} |\n" for f, ns in sorted(product.items(), key=lambda x: (-len(x[1]), x[0])) if len(ns) >= 8]
    texts["FILE-OWNERS.md"] = "".join(out)

    # ---- first wave
    wave = h.data("first-wave.json")
    known = set(h.run("git", "ls-tree", "-r", "--name-only", "origin/master").splitlines())
    rows, detail = [], []
    for w in wave:
        clash = {f: touched[f] for f in w["new"] if f in touched}
        there = [f for f in w["new"] if f in known]
        if clash or there:
            problems.append(f"first wave {w['id']}: {clash or there} is not free any more")
        free = "new files only, checked: no open pull request touches them" if w["new"] else "; ".join(w["files"]) or "no file of its own"
        rows.append(f"| {w['id']} | {h.cell(w['title'])} | {h.cell(w['start'])} | {h.cell(w['depends'])} | {h.cell(w['size'])} | {h.cell(w['reviewers'])} |\n")
        detail.append(f"\n### {w['id']}: {w['title']}\n\n{w['why']}\n\n- **Files owned:** {', '.join(f'`{f}`' for f in w['new']) or free}{' (' + free + ')' if w['new'] else ''}\n- **Depends on:** {w['depends']}\n- **Tests:** {w['tests']}\n- **Reviewers:** {w['reviewers']}\n")

    def listed(rows_, extra=lambda t: ""):
        return "".join(f"- **{t['id']}** {t['title']}{extra(t)}\n" for t in rows_) or "- none\n"

    by = defaultdict(list)
    for t in register:
        by[t["codex"]].append(t)
    out = [
        f"# First wave for Codex\n\nWritten by `tools/register.py` on {now}. Nothing here starts before the owner says so: one driver at a time (first line of `MASTER-STATUS.md`).\n\n"
        "| Package | What | Start | Depends on | Size | Reviewers |\n|---|---|---|---|---|---|\n" + "".join(rows) +
        "\n**What may run beside what:** W2, W3, W4, W5, W9 and W10 share no file and can run at the same time. W6 follows W5. W7 and W8 stay on their own branches and land in the order of `PRS.md`. "
        "W1 is one process and never two.\n" + "".join(detail),
        "\n## The seven lists\n\n### Free to start at once (nobody has them)\n\n" + listed(by["MAY_START"], lambda t: f": {t['remaining']}"),
        "\n### Continue from an existing branch, never write again\n\n" + listed(by["CONTINUE"], lambda t: ": " + (", ".join(f"`{b['name']}`" for b in t["branches"]) or "see PRS.md")),
        "\nAlso: every open pull request marked CONTINUE in the register, and the branches without a pull request in `TASK-REGISTER.md`.\n",
        "\n### Already have a pull request\n\n" + listed([t for t in register if t["prs"] and t["status"] != "MERGED"], lambda t: ": " + ", ".join(f"#{p['number']} ({p['status']})" for p in t["prs"])),
        "\n### Reserved for running Claude sessions until the cutover\n\n" + listed([t for t in register if t["assigned_to"] and t["status"] != "MERGED"], lambda t: f" (`{t['assigned_to'][-8:]}`{', not started' if t['session_started'] is False else ''})"),
        "\n### Wait for work that is not live yet\n\n" + listed([t for t in register if t["status"] == "BLOCKED"], lambda t: ": " + (", ".join(t["not_live_yet"]) or t["blocked_by_text"])),
        "\n### Need the owner\n\n" + listed([t for t in register if t["owner_decision"]], lambda t: f": {t['owner_decision']}") + "- **#3630**: yes to the pointer for a takeover in `AGENTS.md`\n- **#3385**, **#3408**: tables with old and new figures before they land\n",
        "\n### Overlapping or replaced pull requests\n\n" + "".join(f"- {h.link(n)}: {e['overlap']}\n" for n, e in sorted(entries.items()) if e["overlap"]),
    ]
    texts["FIRST-WAVE.md"] = "".join(out)
    texts["TASKS.md"] = "# Task board\n\nThis list is `TASK-REGISTER.md` now (readable) and `TASK-REGISTER.json` (complete).\n"

    h.refuse_secrets({**h.folder_texts(), **texts})
    for f, text in texts.items():
        (h.HERE / f).write_text(text, encoding="utf-8")
    print(f"{len(register)} tasks: {dict(counts)}\n{len(live)} open PRs: {dict(pc)}; {len(changes)} without a task")
    print("\n".join("CHECK: " + p for p in problems) or "every branch and pull request named here exists")


if __name__ == "__main__":
    main()
