"""Every number of every energy-hub template, before and after a change (package G0).

A refactor that claims "same results" shows it with this tool. Per template it drives the app's own
routes: create the project, solve, the reliability simulation, the campus study with its hand-off
bundles, and the investment case; then it reads every result route, for each period where the route has
one, and runs the searches on one small template each. It keeps every figure they return, and every
refusal, exactly as written. ``compare`` then lists each value that differs. There is no tolerance: one
changed digit is a difference. What a side could not produce is "not compared", never "the same".

"The same" holds for what the nine templates use. A change that touches another case adds it by hand.
The Guided study is not collected.

    # this checkout against another commit, all templates
    python smoke/template_numbers.py against origin/master --out /tmp/numbers
    # or one side at a time
    python smoke/template_numbers.py collect --out /tmp/numbers/after --templates eh_h2_hub
    python smoke/template_numbers.py compare /tmp/numbers/before /tmp/numbers/after

Run both sides on one machine: a solver may choose another equal-cost plan on another CPU.

It is not part of the ordinary CI run. ``tests/test_template_numbers.py`` holds the collecting code (it
needs the suite's isolated app) and skips it unless ``COLLECT_ENV`` is set.
"""

from __future__ import annotations

import argparse
import collections
import concurrent.futures
import csv
import gzip
import hashlib
import io
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parents[1]
COLLECT_ENV = "PYPSA_GUI_TEMPLATE_NUMBERS_OUT"
COLLECT_TEST = "tests/test_template_numbers.py"
#: What the "before" side needs copied in, since an older commit has neither file.
OWN_FILES = ("smoke/template_numbers.py", COLLECT_TEST)

_CLOCK = "the time of day it ran"
#: Keys that differ between two runs of ONE commit, each with the reason. A key joins this list only when that
#: was seen and explained; a value that carries a result never does. "duration_s", for one, is the length of a
#: voltage dip, so it is compared. ``compare`` prints how many values it left out.
VOLATILE_KEYS = {
    **dict.fromkeys(
        (
            "started_at",
            "finished_at",
            "run_at",
            "solved_at",
            "network_saved_at",
            "study_finished_at",
        ),
        _CLOCK,
    ),
    "wall_time_s": "how long it took",
    "run_id": "the id of one run",
    "network_path": "the folder of one project",
    "project_dir": "the folder of one project",
    # The figures inside each of these are compared one by one.
    "network_sha256": "the hash of a file whose bytes differ each time it is written",
    "data_sha256": "the hash of a record, which may hold one of the values above",
    "fmea_modes_sha256": "the hash of a record, which may hold one of the values above",
    "control_strategy_sha256": "the hash of a record, which may hold one of the values above",
}
#: How a value starts that a side could not produce: a crash, a time-out, an answer in the 500s. It is not a
#: result, so it never counts as the same, not even when both sides have it. A refusal (4xx) is a result.
NOT_COMPARED = "NOT COMPARED: "


class NotCompared:
    """Stands for a value that this side could not produce, with the reason."""

    def __init__(self, why: object):
        self.why = " ".join(str(why).split())[:300]


_UUID = re.compile(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}")


def flatten(value, path: str = "", left_out: dict | None = None) -> dict[str, str]:
    """``{path: exact text}`` of a JSON-like value. A float is its shortest exact form, so two floats
    read the same only when every bit is the same; -0.0, NaN and the infinities keep their own names,
    and 1 (whole), 1.0 (float), True and "1" stay apart. An empty list or mapping is a value too.
    ``left_out`` collects what ``VOLATILE_KEYS`` drops, in the same form."""
    if isinstance(value, NotCompared):
        return {path: NOT_COMPARED + value.why}
    if isinstance(value, dict):
        out: dict[str, str] = {}
        for k in sorted(value, key=str):
            values = flatten(value[k], f"{path}.{k}" if path else str(k), left_out)
            if str(k) not in VOLATILE_KEYS:
                out.update(values)
            elif left_out is not None:
                left_out.update(values)
        return out or {path: "{}"}
    if isinstance(value, (list, tuple)):
        out = {}
        for i, v in enumerate(value):
            out.update(flatten(v, f"{path}[{i}]", left_out))
        return out or {path: "[]"}
    if isinstance(value, float):
        return {path: "nan" if math.isnan(value) else float(value).__repr__()}
    if value is None or isinstance(value, (bool, int)):
        return {path: repr(value)}
    return {path: json.dumps(_UUID.sub("<uuid>", str(value)))}


def without_figure(answers: dict) -> list[str]:
    """The names of the ``answers`` (``{"http", "body"}`` each) that hold no figure: a refusal, an empty answer, or
    words only. Two of those are "the same", but they compare no calculation. What a side could not produce is
    named by ``compare`` already."""
    return [
        k
        for k, a in answers.items()
        if not isinstance(a, NotCompared)
        and not (a["http"] == 200 and _has_figure(a["body"]))
    ]


def _has_figure(value) -> bool:
    if isinstance(value, dict):
        return any(map(_has_figure, value.values()))
    if isinstance(value, list | tuple):
        return any(map(_has_figure, value))
    return isinstance(value, int | float) and not isinstance(value, bool)


def file_values(name: str, data: bytes, left_out: dict | None = None) -> dict[str, str]:
    """A written file as values: a CSV cell by cell, a JSON file flattened, any other file its SHA-256."""
    try:
        if name.endswith(".csv"):
            rows = list(csv.reader(io.StringIO(data.decode())))
            out = {f"{name}#rows": repr(len(rows))}
            for i, row in enumerate(rows):
                out.update(
                    {
                        f"{name}[{i}][{j}]": json.dumps(_UUID.sub("<uuid>", c))
                        for j, c in enumerate(row)
                    }
                )
            return out
        if name.endswith(".json"):
            dropped: dict[str, str] = {}
            values = {
                f"{name}:{k}": v
                for k, v in flatten(json.loads(data), "", dropped).items()
            }
            if left_out is not None:
                left_out.update({f"{name}:{k}": v for k, v in dropped.items()})
            return values
    except (UnicodeDecodeError, ValueError, csv.Error):
        pass
    return {name: "sha256 " + hashlib.sha256(data).hexdigest()}


def write(
    out: Path,
    template: str,
    stages: dict[str, dict[str, str]],
    seconds: dict[str, float],
    left_out: dict[str, str] | None = None,
    not_covered: list[str] | None = None,
) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{template}.json.gz"
    with gzip.open(path, "wt") as f:
        json.dump(
            {
                "template": template,
                "stages": stages,
                "seconds": seconds,
                "left_out": left_out or {},
                "not_covered": not_covered or [],
            },
            f,
        )
    return path


def read(path: Path) -> dict:
    with gzip.open(path, "rt") as f:
        return json.load(f)


def differences(before: dict, after: dict) -> list[tuple[str, str, str, str]]:
    """``(stage, path, before, after)`` of every value that is not the same on both sides, by name. A value,
    route or stage that only one side has is one, and so is a value that either side could not produce."""
    out = []
    a, b = before["stages"], after["stages"]
    for stage in sorted(a.keys() | b.keys()):
        x, y = a.get(stage, {}), b.get(stage, {})
        for k in sorted(x.keys() | y.keys()):
            v, w = x.get(k, "(not there)"), y.get(k, "(not there)")
            if v != w or v.startswith(NOT_COMPARED):
                out.append((stage, k, v, w))
    return out


def _failed(row) -> bool:
    return any(v.startswith(NOT_COMPARED) for v in row[2:])


def _key(path: str) -> str:
    """The key of ``VOLATILE_KEYS`` that a left-out ``path`` is under."""
    return next(k for k in re.findall(r"\w+", path) if k in VOLATILE_KEYS)


def compare(before: Path, after: Path, limit: int = 20) -> tuple[str, bool]:
    """The Markdown table of two result folders, then per template what is not compared and up to ``limit``
    differences, then what was left out, and whether all is the same. A template or a stage only one side has
    is a difference, a value that a side could not produce is never "the same", and neither are two empty
    folders."""
    names = sorted({p.name for d in (before, after) for p in d.glob("*.json.gz")})
    lines = [
        "| Template | Stage | Values | Different | Not compared |",
        "|---|---|---|---|---|",
    ]
    detail, same, holes = [], bool(names), {}
    total, dropped = [0, 0, 0], collections.Counter()
    for name in names:
        tid = name.removesuffix(".json.gz")
        missing = [str(d) for d in (before, after) if not (d / name).is_file()]
        if missing:
            same = False
            lines.append(f"| {tid} | - | - | - | no result in {', '.join(missing)} |")
            continue
        a, b = read(before / name), read(after / name)
        diff = differences(a, b)
        same = same and not diff
        for stage in sorted(a["stages"].keys() | b["stages"].keys()):
            n = len(
                a["stages"].get(stage, {}).keys() | b["stages"].get(stage, {}).keys()
            )
            rows = [d for d in diff if d[0] == stage]
            failed = sum(map(_failed, rows))
            lines.append(
                f"| {tid} | {stage} | {n - failed} | {len(rows) - failed} | {failed} |"
            )
            total = [
                t + x
                for t, x in zip(
                    total, (n - failed, len(rows) - failed, failed), strict=True
                )
            ]
        for title, rows in (
            ("not compared", [d for d in diff if _failed(d)]),
            ("different", [d for d in diff if not _failed(d)]),
        ):
            if rows:
                detail += ["", f"{tid}: {len(rows)} {title}"]
                detail += [f"  {s}  {k}: {x} -> {y}" for s, k, x, y in rows[:limit]]
                if len(rows) > limit:
                    detail.append(f"  ... and {len(rows) - limit} more")
        dropped.update(map(_key, a["left_out"].keys() | b["left_out"].keys()))
        for what in (*a["not_covered"], *b["not_covered"]):
            holes.setdefault(what, {})[tid] = None
    lines.append(f"| all | | {total[0]} | {total[1]} | {total[2]} |")
    if dropped:
        detail += ["", f"Left out: {sum(dropped.values())} values"]
        detail += [
            f"  {k}: {n}, {VOLATILE_KEYS[k]}" for k, n in sorted(dropped.items())
        ]
    if holes:
        detail += [
            "",
            "Not covered:",
            *(f"  {what}: {', '.join(tids)}" for what, tids in holes.items()),
        ]
    return "\n".join(lines + detail), same


def templates(backend: Path = BACKEND) -> list[str]:
    """The template folders of a checkout: a template added later is covered without a change here."""
    return sorted(
        p.parent.name
        for p in (backend / "project_templates").glob("eh_*/eh_template.json")
    )


def _collect_one(backend: Path, out: Path, tid: str) -> tuple[str, int, float, str]:
    env = {
        **os.environ,
        COLLECT_ENV: str(out),
        "PYTHONPATH": str(backend.parents[1]),
        "OMP_NUM_THREADS": "1",
        "PYTHONHASHSEED": "0",
    }
    t = time.time()
    done = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-s",
            "-W",
            "ignore",
            "-p",
            "no:cacheprovider",
            COLLECT_TEST,
            "-k",
            f"collect and {tid}-end",
        ],
        cwd=backend,
        env=env,
        capture_output=True,
        text=True,
    )
    log = done.stdout[-6000:] + done.stderr[-2000:]
    code = done.returncode or int(not (out / f"{tid}.json.gz").is_file())
    return tid, code, time.time() - t, log


def collect(backend: Path, out: Path, tids: list[str], jobs: int) -> bool:
    """Collect ``tids`` from the checkout at ``backend``, ``jobs`` at a time, each in its own process.
    An earlier result of a template is removed first, so a failed run cannot pass for a new one; a run that
    leaves none is written down as not compared."""
    ok = True
    for tid in tids:
        (out / f"{tid}.json.gz").unlink(missing_ok=True)
    with concurrent.futures.ThreadPoolExecutor(jobs) as pool:
        for tid, code, seconds, log in pool.map(
            lambda t: _collect_one(backend, out, t), tids
        ):
            print(
                f"{tid}: {'ok' if code == 0 else 'FAILED'} in {seconds:.0f} s",
                flush=True,
            )
            if code:
                ok = False
                print(log, flush=True)
                if not (out / f"{tid}.json.gz").is_file():
                    write(
                        out,
                        tid,
                        {
                            "all": flatten(
                                {"collection": NotCompared(f"exit code {code}")}
                            )
                        },
                        {},
                    )
    return ok


def against(ref: str, out: Path, tids: list[str] | None, jobs: int) -> bool:
    """``ref`` (in a throwaway worktree, with this tool's own files copied in) against this checkout."""
    base = Path(tempfile.mkdtemp(prefix="template-numbers-"))
    tree = base / "tree"
    subprocess.run(
        ["git", "worktree", "add", "--detach", str(tree), ref],
        cwd=REPO,
        check=True,
        capture_output=True,
    )
    try:
        backend = tree / BACKEND.relative_to(REPO)
        for f in OWN_FILES:
            shutil.copy2(BACKEND / f, backend / f)
        wanted = {
            side: tids or templates(root)
            for side, root in (("before", backend), ("after", BACKEND))
        }
        done = [
            collect(root, out / side, wanted[side], jobs)
            for side, root in (("before", backend), ("after", BACKEND))
        ]
    finally:
        subprocess.run(
            ["git", "worktree", "remove", "--force", str(tree)],
            cwd=REPO,
            check=False,
            capture_output=True,
        )
        shutil.rmtree(base, ignore_errors=True)
    text, same = compare(out / "before", out / "after")
    print(text)
    return same and all(done)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("against", "collect"):
        s = sub.add_parser(name)
        if name == "against":
            s.add_argument("ref")
        s.add_argument("--out", type=Path, required=True)
        s.add_argument("--templates", nargs="+", metavar="ID")
        s.add_argument("--jobs", type=int, default=3)
    s = sub.add_parser("compare")
    s.add_argument("before", type=Path)
    s.add_argument("after", type=Path)
    a = p.parse_args(argv)
    if a.cmd == "compare":
        text, same = compare(a.before, a.after)
        print(text)
        return 0 if same else 1
    out = a.out.resolve()
    if a.cmd == "collect":
        return 0 if collect(BACKEND, out, a.templates or templates(), a.jobs) else 1
    return 0 if against(a.ref, out, a.templates, a.jobs) else 1


if __name__ == "__main__":
    sys.exit(main())
