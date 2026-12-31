"""The assignment register, readable: data/assignments.json -> ASSIGNMENTS.md. Refuses a row that lacks a field.

assignments.py            writes ASSIGNMENTS.md
assignments.py --check    only says what is missing (exit 1)

State here is what the coordinator has written down; `resume.py` shows the state on GitHub.
The full texts of the offers are in the private channel; each row links to its own.
"""

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
NEEDED = ("id", "team", "session", "title", "task", "part", "state", "next", "branch", "base", "files", "not_allowed", "specification", "acceptance", "validation", "reviewers", "depends")
OPEN = ("RESERVED_CODEX", "OFFERED", "IN_DEVELOPMENT", "IN_REVIEW")


def missing(rows):
    return [f"{r.get('id', '?')}: no {k}" for r in rows if r.get("state") != "RELEASED" for k in NEEDED if k not in r or r[k] in ("", None)]


def board(rows):
    out = ["# Codex assignments", "", "Written by `tools/assignments.py` from `data/assignments.json`. Don't edit by hand. Where each one stands on GitHub: `tools/resume.py`.", ""]
    for team in sorted({r["team"] for r in rows}):
        mine = [r for r in rows if r["team"] == team]
        busy = sum(r["state"] == "IN_DEVELOPMENT" for r in mine)
        out += [f"## {team} (`{mine[0]['session']}`)", "", f"In work: {busy}. Waiting in the queue: {sum(r['state'] in ('OFFERED', 'RESERVED_CODEX') for r in mine)}.", "",
                "| Assignment | Package | Task | State | Next step |", "|---|---|---|---|---|"]
        out += [f"| {r['id']} | {r['title']} | {r['task'] or '-'} | {r['state']} | {r['next']} |" for r in mine] + [""]
    out += ["## Details", ""]
    for r in rows:
        link = f" ([offer]({r['offer']}))" if r.get("offer") else ""
        out += [f"### {r['id']}: {r['title']}{link}", "", f"- **Team:** {r['team']}, session `{r['session']}`", f"- **Specification:** {r['specification']}", "- **Accepted when:**"]
        out += [f"  - {a}" for a in r["acceptance"]]
        out += [f"- **Allowed files:** {', '.join(f'`{f}`' for f in r['files'])}", f"- **Not allowed:** {r['not_allowed']}", f"- **Branch and base:** `{r['branch']}` from `{r['base']}`",
                f"- **Depends on:** {', '.join(map(str, r['depends'])) or 'nothing'}", f"- **Tests and mutants:** {r['validation']}", f"- **Reviewers outside Codex:** {r['reviewers']}", ""]
    return "\n".join(out)


def main():
    rows = json.loads((HERE / "data" / "assignments.json").read_text(encoding="utf-8"))["assignments"]
    if gaps := missing(rows):
        sys.exit("\n".join(gaps))
    if "--check" not in sys.argv:
        (HERE / "ASSIGNMENTS.md").write_text(board(rows), encoding="utf-8")
    print(f"{len(rows)} assignments, complete")


if __name__ == "__main__":
    main()
