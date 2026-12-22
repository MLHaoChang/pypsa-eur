# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""
Fill ``docs/agents/session-brief.md`` from flags and write the brief to a file.

    python3 scripts/coord/brief.py --task-file task.md --decisions USE-2,OWN-PR \\
        --read "path: why" --review "none required" --stream dc \\
        --open-prs prs.txt --sessions sessions.txt --out brief.md

The first fenced block of the template is the brief; the paragraphs labelled
Task, Owner decisions, Read first, Stay out of, Dependencies and Review are
fields, filled from their flags (an unset field reads "none"). The other
paragraphs (Context budget, Process) are kept as they are. ``--stream NAME`` appends the fenced block under the
template's ``## Stream NAME`` heading. "Stay out of" is built from the open PRs'
changed files (``--open-prs``, the file ``frontier.py`` takes: the files each PR
changes, the first 6 and "+N" for the rest) and the live
sessions (``--sessions``, ``sessions.py`` output or issue paths), plus
``--stay-out`` text. ``--files`` names the package's likely files (paths or
directory prefixes); each code file an open PR also changes prints an ``OVERLAP``
line and the script exits 3, because the package is not ready until that PR
merges. Docs and catalogue overlap (``waivers.conf``, the list ``premerge.sh``
waives) prints as ``soft`` and does not block. A ``--stream`` with no template
block adds nothing (no warning). Next to the brief, ``<out>.create``
holds the ``create_session`` arguments as JSON; ``spawn.py <out>`` prints them.
``--coordinator`` is the coordinator's session id, written literally into the
brief (default: the caller's own id from ``CLAUDE_CODE_REMOTE_SESSION_ID``;
required when that is unset), so a session never depends on reading
``docs/agents/coordinator.md`` while a rotation PR is unmerged.
``--prs N`` (PRs in the package) and ``--size`` (S/M/L): a package of Size M or
larger, or with 2+ PRs, is briefed one PR per session. Live-session labels are cut
at a word boundary, and sessions whose row says done, handed off or rotated are left out.
``--model``, ``--title`` and ``--team`` are only echoed back as the
``create_session`` arguments to pass.
"""

import argparse
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from frontier import is_soft, load_waivers, read_prs  # noqa: E402
from sessions import TO_ARCHIVE  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = ROOT / "docs" / "agents" / "session-brief.md"
SOURCE_URL = "https://github.com/MLHaoChang/pypsa-eur"
FENCE = re.compile(r"```markdown\n(.*?)\n```", re.S)


def template_blocks(text):
    """(brief block, {stream name: block}) from the template document."""
    brief = FENCE.search(text).group(1)
    streams = {}
    for m in re.finditer(r"^## Stream (\S+)\n(.*?)(?=^## |\Z)", text, re.S | re.M):
        block = FENCE.search(m.group(2))
        if block:
            streams[m.group(1).lower()] = block.group(1)
    return brief, streams


CAP = 6  # files named per open PR in "Stay out of"


LABEL_MAX = 70  # characters of a live-session label in "Stay out of"
DONE_RE = re.compile(
    r"\b(done|handed[ -]off|hand-?off|rotated|waiting on owner:\s*archive)\b",
    re.I,
)


def short_label(text, limit=LABEL_MAX):
    """``text`` cut at a word boundary within ``limit`` characters (never mid-word)."""
    text = text.strip()
    if len(text) <= limit:
        return text
    cut = text[: limit + 1]
    head = cut.rsplit(None, 1)[0] if re.search(r"\s", cut) else cut[:limit]
    return head.rstrip(" ,;:-—·") + " …"


def stay_out(prs, session_lines, extra):
    """One line per open PR naming its changed files (first CAP, then "+N"), one line of live session titles."""
    out = []
    for pr in sorted(prs, key=int):
        files = sorted(set(prs[pr]))
        top = ", ".join(f"`{f}`" for f in files[:CAP])
        more = f" +{len(files) - CAP}" if len(files) > CAP else ""
        out.append(f"- open PR #{pr}: {top}{more}")
    if session_lines:
        out.append(
            "- live sessions: " + ", ".join(short_label(t) for t in session_lines)
        )
    if extra:
        out.append(f"- {extra}")
    return "\n".join(out) if out else "none"


def overlaps(prs, likely):
    """(likely path, PR, changed file) for each changed file under a likely path."""
    hits = []
    for path in likely:
        prefix = path.rstrip("/")
        for pr in sorted(prs, key=int):
            for f in sorted(prs[pr]):
                if f == prefix or f.startswith(prefix + "/"):
                    hits.append((path, pr, f))
    return hits


def own_session_id():
    """The caller's session id (``session_...``), or "" when it cannot be found."""
    raw = os.environ.get("CLAUDE_CODE_REMOTE_SESSION_ID", "")
    return "session_" + raw[len("cse_") :] if raw.startswith("cse_") else raw


def fill(block, values):
    """Replace the body of each field paragraph (its label is a key of ``values``)."""
    paragraphs = []
    for para in block.split("\n\n"):
        m = re.match(r"\*\*([^*]+?)\.\*\*", para)
        if m and m.group(1) in values:
            value = values.get(m.group(1), "none") or "none"
            sep = "\n" if value.startswith("- ") else " "
            para = f"**{m.group(1)}.**{sep}{value}"
        paragraphs.append(para)
    return "\n\n".join(paragraphs)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    task = ap.add_mutually_exclusive_group(required=True)
    task.add_argument("--task", help="task text")
    task.add_argument("--task-file", type=Path, help="file holding the task text")
    ap.add_argument(
        "--decisions", default="", help="comma-separated owner decision keys"
    )
    ap.add_argument(
        "--read", action="append", default=[], help="'path: why', repeatable"
    )
    ap.add_argument(
        "--prs",
        type=int,
        default=1,
        help="PRs in the package (default 1)",
    )
    ap.add_argument(
        "--size",
        default="",
        help="package size: S, M, L ... (M or larger: one PR per session)",
    )
    ap.add_argument("--dependencies", default="none")
    ap.add_argument("--review", default="none required")
    ap.add_argument("--stream", default="", help="stream name, e.g. dc")
    ap.add_argument("--open-prs", help="file: '<pr> <changed path>' per line, or JSON")
    ap.add_argument(
        "--exclude-pr", action="append", default=[], help="PR number to leave out"
    )
    ap.add_argument("--sessions", help="file: live sessions, one per line")
    ap.add_argument("--stay-out", default="", help="extra text for Stay out of")
    ap.add_argument(
        "--files", default="", help="comma-separated likely files or directories"
    )
    ap.add_argument("--sha", default="", help="master SHA the session starts from")
    ap.add_argument(
        "--coordinator",
        default="",
        help="coordinator session id (default: this session's)",
    )
    ap.add_argument("--model", default="")
    ap.add_argument("--title", default="")
    ap.add_argument("--team", default="build")
    ap.add_argument("--source-url", default=SOURCE_URL)
    ap.add_argument("--template", type=Path, default=TEMPLATE)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(argv)

    coordinator = args.coordinator or own_session_id()
    if not coordinator.startswith("session_"):
        ap.error(
            "--coordinator <session id> is required: this session's id was not found"
        )
    task = args.task if args.task is not None else args.task_file.read_text().strip()
    prs = read_prs(args.open_prs) if args.open_prs else {}
    for n in args.exclude_pr:
        prs.pop(n.lstrip("#"), None)
    live = []
    if args.sessions:
        live = [
            l.strip()
            for l in Path(args.sessions).read_text().splitlines()
            if l.strip()
            and "archived" not in l.lower()
            and not DONE_RE.search(l)
            and not TO_ARCHIVE.search(l)
        ]
    keys = [k.strip() for k in args.decisions.split(",") if k.strip()]
    if args.sha:
        task += f"\n\nStarts from master at `{args.sha}`."
    if args.prs >= 2 or args.size.strip().upper()[:1] in {"M", "L", "X"}:
        of = f" (one of {args.prs})" if args.prs >= 2 else ""
        task += (
            f"\n\nOne PR per session: this session covers one PR{of} and ends when it "
            "merges; hand off to the coordinator with the next PR's plan (steward, Rotation)."
        )
    values = {
        "Task": task,
        "Owner decisions": ", ".join(f"`{k}`" for k in keys),
        "Read first": "\n".join(f"- {r}" for r in args.read),
        "Stay out of": stay_out(prs, live, args.stay_out),
        "Dependencies": args.dependencies,
        "Review": args.review,
    }
    brief, streams = template_blocks(args.template.read_text())
    text = fill(brief, values).replace("@COORDINATOR@", coordinator)
    if args.stream:
        if args.stream.lower() in streams:
            text += "\n\n" + streams[args.stream.lower()]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(text + "\n")
    tags = f"team:{args.team}"
    print(f"wrote {args.out} ({len(text.split())} words)")
    print(
        f"create_session: model={args.model or '?'} title={args.title or '?'} tags=[{tags}]"
    )
    create = {
        "model": args.model,
        "title": args.title,
        "tags": [tags],
        "source_url": args.source_url,
    }
    Path(f"{args.out}.create").write_text(json.dumps(create) + "\n")
    likely = [f.strip() for f in args.files.split(",") if f.strip()]
    for f in likely:
        if f.endswith("/") or Path(f).is_dir():
            print(
                f"warning: --files {f} is a directory; it overlaps every open PR under it."
                " Name the package's likely files (the hand-off note's 'Likely files:' line)"
            )
    waivers = load_waivers()
    hard = 0
    for path, pr, f in overlaps(prs, likely):
        if is_soft(f, waivers):
            print(
                f"soft: {path} is also changed by open PR #{pr} ({f}); docs or catalogue, not blocking"
            )
        else:
            hard += 1
            print(
                f"OVERLAP: {path} is changed by open PR #{pr} ({f}); open after it merges"
            )
    return 3 if hard else 0


if __name__ == "__main__":
    sys.exit(main())
