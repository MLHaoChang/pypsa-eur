#!/usr/bin/env python3
"""
Write TASKS.md, PRS.md and the generated part of MASTER-STATUS.md in .scratch/handover/.

    python3 .scratch/handover/tools/handover.py            # everything, about 5 minutes
    python3 .scratch/handover/tools/handover.py --no-gates # without the reviews, a few seconds
    python3 .scratch/handover/tools/handover.py --check    # only look for secrets in this folder

Needs git, Python 3.11 or newer and the GitHub command ``gh``, signed in to an
account that may read the repository. What it can't read from GitHub comes from
data/ (kept by hand): state.json (stage and note per task), links.json
(branches and PRs per task), extra-tasks.json, pr-notes.json, kept-branches.tsv.
It writes nothing when a text holds an e-mail address or something like a key.
"""

import json
import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

REPO = "MLHaoChang/pypsa-eur"
HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[1]
URL = f"https://github.com/{REPO}"
ISSUES = "../integrated-tool-2026-12-31/issues/"
OLD = 1000  # PRs below this number are old drafts: listed, reviews not read
BEGIN, END = "<!-- generated: begin -->", "<!-- generated: end -->"
SECRETS = re.compile(
    r"[\w.+-]+@[\w-]+\.[A-Za-z]{2,}|(?<![A-Za-z])sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}"
    r"|github_pat_|AKIA[0-9A-Z]{12,}|AIza[\w-]{20,}|xox[abprs]-|eyJ[\w-]{20,}\."
    r"|-----BEGIN [A-Z ]*PRIVATE KEY|[Bb]earer [\w.-]{20,}"
)


def run(*cmd, ok=(0,), cwd=ROOT):
    done = subprocess.run(cmd, capture_output=True, text=True, cwd=cwd)
    if done.returncode not in ok:
        sys.exit(f"{' '.join(cmd[:4])} failed:\n{done.stderr[-800:]}")
    return done.stdout


def data(name):
    return json.loads((HERE / "data" / name).read_text(encoding="utf-8"))


def refuse_secrets(texts):
    bad = [
        f"{name}:{text.count(chr(10), 0, m.start()) + 1}"
        for name, text in texts.items()
        for m in SECRETS.finditer(text)
    ]
    if bad:  # the place only, never the text itself
        sys.exit("Nothing written. Looks like a key or an e-mail address: " + ", ".join(bad))


def folder_texts():
    return {
        str(p.relative_to(HERE)): p.read_text(encoding="utf-8")
        for p in sorted(HERE.rglob("*"))
        if p.is_file() and p.suffix in (".md", ".json", ".tsv", ".txt")
    }


def open_prs():
    prs, page = [], 1
    while True:
        part = json.loads(
            run("gh", "api", f"repos/{REPO}/pulls?state=open&per_page=100&page={page}")
        )
        prs += part
        if len(part) < 100:
            return sorted(prs, key=lambda p: -p["number"])
        page += 1


def gates(numbers):
    """{number: (reviews, what is missing)} from master's scripts/coord/gates.py."""
    with tempfile.TemporaryDirectory() as tmp:
        tar = subprocess.run(
            ["git", "archive", "origin/master", "scripts/coord"], cwd=ROOT, capture_output=True, check=True
        ).stdout
        subprocess.run(["tar", "x", "-C", tmp], input=tar, check=True)
        env = {"PREMERGE_REVIEWER_LOGINS": REPO.split("/")[0], **os.environ}

        def one(part):
            return subprocess.run(
                [sys.executable, f"{tmp}/scripts/coord/gates.py", *map(str, part)],
                cwd=ROOT, env=env, capture_output=True, text=True, timeout=400,
            )

        parts = [numbers[i::4] for i in range(4) if numbers[i::4]]  # more at once only wait for each other
        with ThreadPoolExecutor(4) as pool:
            done = list(pool.map(one, parts))
    found = {}
    for d in done:
        for m in re.finditer(r"^#(\d+) .*\n  @\w+ +(.*)\n  needs: (.*)$", d.stdout, re.M):
            found[int(m[1])] = (re.sub(r"\s{2,}", ", ", m[2].strip()), m[3].strip())
    if numbers and not found:
        sys.exit("gates.py gave no answer:\n" + done[0].stderr[-800:])
    return found


def cell(text):
    return str(text).replace("|", "/").replace("\n", " ").strip() or "-"


def link(n):
    return f"[#{n}]({URL}/pull/{n})"


def tasks_md(now, open_numbers):
    rows, state, links = data("tasks.json"), data("state.json"), data("links.json")
    number = {t["k"]: t["n"] for t in rows}
    live = {t["n"] for t in rows if state.get(str(t["n"]), [""])[0] == "Done"}
    groups = {g: [] for g in ("next", "work", "owner", "blocked", "live")}
    for t in rows:
        n = t["n"]
        waits = [w for w in (number.get(b) for b in t["by"]) if w and w not in live]
        stage, note = state.get(str(n), ["", ""])
        branches, prs = links.get(str(n), [[], []])
        stage = {
            "Done": "live", "In progress": "building", "In review": "review",
            "Ready": "planned", "Needs owner": "planned", "Blocked": "planned", "": "planned",
        }.get(stage, stage)
        key = state.get(str(n), [""])[0]
        group = (
            "live" if key == "Done" else "work" if key in ("In progress", "In review")
            else "owner" if key == "Needs owner" else "blocked" if waits else "next"
        )
        where = ", ".join(
            [link(p) + ("" if p in open_numbers or not open_numbers else " (closed or live)") for p in prs]
            + [f"`{b}`" for b in branches if not prs]
        )
        groups[group].append(
            (t["o"], n, f"| {n:02d} | {cell(t['t'])} | {t['o']} | {stage} | "
             f"{', '.join(f'{w:02d}' for w in waits) or '-'} | {where or '-'} | {cell(note)} | "
             f"[file]({ISSUES}{t['f']}) |")
        )
    for t in data("extra-tasks.json"):
        group = {"In progress": "work", "Needs owner": "owner", "Done": "live"}.get(t["stage"], "blocked")
        stage = {"work": "building", "live": "live"}.get(group, "planned")
        groups[group].append(
            (9, 999, f"| - | {cell(t['t'])} ({t['id']}) | - | {stage} | {cell(t['waits'])} | - | {cell(t['note'])} | no file yet |")
        )
    head = "| No. | Task | Step | Stage | Waits for | Change | Note | Issue |\n|---|---|---|---|---|---|---|---|\n"
    titles = {
        "next": "Next up: nothing in the way, not started",
        "work": "Being built or reviewed: finish these first",
        "owner": "Waits for the owner",
        "blocked": "Waits for other tasks, in the order of the plan",
        "live": "Live",
    }
    total = sum(map(len, groups.values()))
    out = [
        f"# Task board\n\nWritten by `tools/handover.py` on {now}; don't edit by hand. "
        f"{total} tasks: {len(groups['live'])} live, {len(groups['work'])} in work, {len(groups['next'])} next up.\n\n"
        "**Step** is the step of the order in `../integrated-tool-2026-12-31/plan.md` (1 first, 6 last). "
        "**Waits for** names the tasks that must be live first. A task's file says what to build, when it is done and who reviews it. "
        "Work that is not one of these tasks (about 70 changes on their way) is in `PRS.md`; "
        "findings that wait for a task are in `../integrated-tool-2026-12-31/open-changes.md` and in the `.scratch/` folders on master.\n\n"
        "To change a stage: edit `data/state.json` (and `data/links.json` for a branch or PR), then run the script.\n"
    ]
    for g, rows_ in groups.items():
        out.append(f"\n## {titles[g]} ({len(rows_)})\n\n" + head + "\n".join(r for *_, r in sorted(rows_)) + "\n")
    return "".join(out)


def next_step(need, note, draft):
    if note.get("next"):
        return note["next"]
    if draft:
        return "draft: the builder finishes it"
    waits = note.get("waits", "")
    if not need:
        return "read its reviews"
    if "builder fixes" in need:
        return "builder fixes what the review asked"
    if "review" in need or "re-check" in need:
        return "reviewers read this head" + (f"; lands after {waits}" if waits else "")
    return "merge lead takes it into a batch" + (f", after {waits}" if waits.startswith("#") else "")


def prs_md(now, prs, needs, heads):
    notes = data("pr-notes.json")
    new = [p for p in prs if p["number"] >= OLD]
    out = [
        f"# Open pull requests\n\nWritten by `tools/handover.py` on {now}; don't edit by hand. {len(new)} open, "
        f"and {len(prs) - len(new)} old drafts.\n\n"
        "**Reviews**: ok = approved on this version; old ok = approved on an earlier version, look again; - = nobody has read it. "
        "GK is the first reviewer (gatekeeper). Not every change needs every review: **Still missing** says what this one needs. "
        "**Belongs to** is the piece of work; every branch was built by a Claude session. "
        "Order of landing: `MASTER-STATUS.md`. Hand-kept columns: `data/pr-notes.json`.\n\n"
        "| PR | Title | Branch and version | Reviews | Still missing | Waits for | Belongs to | Next step |\n|---|---|---|---|---|---|---|---|\n"
    ]
    for p in new:
        n = p["number"]
        note = notes.get(str(n), {"by": "new, no note yet"})
        reviews, need = needs.get(n, ("", ""))
        reviews = re.sub(r"(\w[\w ]*)=-(, |$)", "", reviews).strip(", ").replace("=", ": ")
        out.append(
            f"| {link(n)} | {cell(p['title'])} | `{p['head']['ref']}` @{p['head']['sha'][:10]} | {cell(reviews)} | "
            f"{cell(need)} | {cell(note.get('waits', ''))} | {cell(note['by'])} | {cell(next_step(need, note, p['draft']))} |\n"
        )
    out.append(
        "\n## Old drafts: check, then close\n\nEach is checked once: is its test or text still missing on master? "
        "Then a new small PR takes it over; then it is closed with a note.\n\n| PR | Title | Branch |\n|---|---|---|\n"
    )
    out += [f"| {link(p['number'])} | {cell(p['title'])} | `{p['head']['ref']}` |\n" for p in prs if p["number"] < OLD]
    out.append(
        "\n## Branches without a pull request: keep, don't delete\n\n| Branch | Version | What it holds |\n|---|---|---|\n"
    )
    for line in (HERE / "data" / "kept-branches.tsv").read_text(encoding="utf-8").splitlines():
        branch, what = line.split("\t")
        out.append(f"| `{branch}` | {heads.get(branch, 'GONE')[:10]} | {cell(what)} |\n")
    return "".join(out)


def state_part(now, prs, heads):
    log = run("git", "log", "origin/master", "--first-parent", "-8", "--format=%h|%cd|%s", "--date=format-local:%d %b %H:%MZ")
    batches = [p for p in prs if p["head"]["ref"].startswith("claude/batch-")]
    lines = [
        BEGIN, "", f"Read from GitHub on {now} by `tools/handover.py`.", "",
        f"- **master:** `{heads['master']}`",
        f"- **Open pull requests:** {len([p for p in prs if p['number'] >= OLD])}, and {len([p for p in prs if p['number'] < OLD])} old drafts",
        "- **Batches open:** " + ("; ".join(f"{link(p['number'])} {p['title']} @{p['head']['sha'][:10]}" for p in batches) or "none"),
        "- **Last landings on master:**",
    ]
    for row in log.splitlines():
        sha, when, subject = row.split("|", 2)
        n = re.search(r"#(\d+)", subject)
        lines.append(f"  - {when} {link(n[1]) if n else subject} ({sha})")
    return "\n".join([*lines, "", END])


def main():
    os.environ["TZ"] = "UTC"
    if "--check" in sys.argv:
        refuse_secrets(folder_texts())
        print("no key or e-mail address found")
        return
    run("git", "fetch", "-q", "origin", "master")
    heads = {
        ref.split("refs/heads/")[1]: sha
        for sha, ref in (row.split("\t") for row in run("git", "ls-remote", "--heads", "origin").splitlines())
    }
    prs = open_prs()
    numbers = [p["number"] for p in prs if p["number"] >= OLD]
    needs = {} if "--no-gates" in sys.argv else gates(numbers)
    now = datetime.now(UTC).strftime("%d %B %Y, %H:%M UTC")
    state = (HERE / "MASTER-STATUS.md").read_text(encoding="utf-8")
    if BEGIN not in state or END not in state:
        sys.exit("MASTER-STATUS.md has lost its markers; nothing written.")
    before, rest = state.split(BEGIN, 1)
    texts = {
        "TASKS.md": tasks_md(now, {p["number"] for p in prs}),
        "MASTER-STATUS.md": before + state_part(now, prs, heads) + rest.split(END, 1)[1],
    }
    if "--no-gates" not in sys.argv:  # PRS.md without the reviews would lose what the last full run read
        texts["PRS.md"] = prs_md(now, prs, needs, heads)
    refuse_secrets({**folder_texts(), **texts})
    for name, text in texts.items():
        (HERE / name).write_text(text, encoding="utf-8")
    missing = [n for n in numbers if needs and n not in needs]
    print(f"written: {', '.join(texts)}; {len(numbers)} open PRs" + (f"; reviews not read for {missing}" if missing else ""))
    if behind := [n for n in numbers if str(n) not in data("pr-notes.json")]:
        print(f"no line in data/pr-notes.json yet: {behind}")


if __name__ == "__main__":
    main()
