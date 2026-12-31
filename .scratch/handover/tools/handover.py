#!/usr/bin/env python3
"""
Write the generated part of MASTER-STATUS.md, then everything of register.py (tasks, pull requests, files, first wave).

    python3 .scratch/handover/tools/handover.py            # everything, about 7 minutes
    python3 .scratch/handover/tools/handover.py --no-gates # keeps the reviews read last time, about a minute
    python3 .scratch/handover/tools/handover.py --check    # only look for secrets in this folder

Needs git, Python 3.11 or newer and the GitHub command ``gh``, signed in to an
account that may read the repository. What it can't read from GitHub comes from
data/, kept by hand: see register.py.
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
    r"[\w.+-]+@(?!example\.(?:com|org|net)\b)[\w-]+\.[A-Za-z]{2,}|(?<![A-Za-z])sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}"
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
    now = datetime.now(UTC).strftime("%d %B %Y, %H:%M UTC")
    state = (HERE / "MASTER-STATUS.md").read_text(encoding="utf-8")
    if BEGIN not in state or END not in state:
        sys.exit("MASTER-STATUS.md has lost its markers; nothing written.")
    before, rest = state.split(BEGIN, 1)
    texts = {"MASTER-STATUS.md": before + state_part(now, prs, heads) + rest.split(END, 1)[1]}
    refuse_secrets({**folder_texts(), **texts})
    for name, text in texts.items():
        (HERE / name).write_text(text, encoding="utf-8")
    subprocess.run([sys.executable, HERE / "tools" / "register.py", *sys.argv[1:]], check=True)


if __name__ == "__main__":
    main()
