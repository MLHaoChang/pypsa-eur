"""Every number of every energy-hub template, before and after a change (package G0).

A refactor that claims "same results" shows it with this tool. Per template it drives the app's own
routes: create the project, solve, the reliability simulation, the campus study with its hand-off
bundles, and the investment case; then it reads every result route. It keeps every figure they return, and every refusal,
exactly as written. ``compare`` then lists each value that differs. There is no tolerance: one changed
digit is a difference.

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

#: Keys that name one run or say when it ran, so two runs of the same code differ in them. A key joins
#: this list only when two runs of ONE commit differ in it; a value that carries a result never does.
VOLATILE_KEYS = frozenset({
    "at", "created_at", "updated_at", "started_at", "finished_at", "completed_at", "run_at", "solved_at",
    "generated_at", "enqueued_at", "saved_at", "timestamp", "job_id", "run_id", "project_id", "project_uuid",
    "elapsed_s", "duration_s", "solve_time", "solve_time_s", "wall_s", "wall_time_s", "runtime_s", "seconds", "solver_seconds",
    # Where a run was stored, and the hash of that file: the figures inside it are compared one by one.
    "network_path", "project_dir", "network_sha256",
    # Hashes over a record that also holds the project's id or the hash of its network file. The record's own
    # figures are compared one by one.
    "data_sha256", "control_strategy_sha256",
})
_UUID = re.compile(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}")


def flatten(value, path: str = "", volatile=VOLATILE_KEYS) -> dict[str, str]:
    """``{path: exact text}`` of a JSON-like value. A float is its shortest exact form, so two floats
    read the same only when every bit is the same; -0.0, NaN and the infinities keep their own names,
    and 1 (whole), 1.0 (float), True and "1" stay apart. An empty list or mapping is a value too."""
    if isinstance(value, dict):
        out: dict[str, str] = {}
        for k in sorted(value, key=str):
            if str(k) not in volatile:
                out.update(flatten(value[k], f"{path}.{k}" if path else str(k), volatile))
        return out or {path: "{}"}
    if isinstance(value, (list, tuple)):
        out = {}
        for i, v in enumerate(value):
            out.update(flatten(v, f"{path}[{i}]", volatile))
        return out or {path: "[]"}
    if isinstance(value, float):
        return {path: "nan" if math.isnan(value) else float(value).__repr__()}
    if value is None or isinstance(value, (bool, int)):
        return {path: repr(value)}
    return {path: json.dumps(_UUID.sub("<uuid>", str(value)))}


def file_values(name: str, data: bytes) -> dict[str, str]:
    """A written file as values: a CSV cell by cell, a JSON file flattened, any other file its SHA-256."""
    try:
        if name.endswith(".csv"):
            rows = list(csv.reader(io.StringIO(data.decode())))
            out = {f"{name}#rows": repr(len(rows))}
            for i, row in enumerate(rows):
                out.update({f"{name}[{i}][{j}]": json.dumps(_UUID.sub("<uuid>", c)) for j, c in enumerate(row)})
            return out
        if name.endswith(".json"):
            return {f"{name}:{k}": v for k, v in flatten(json.loads(data)).items()}
    except (UnicodeDecodeError, ValueError, csv.Error):
        pass
    return {name: "sha256 " + hashlib.sha256(data).hexdigest()}


def write(out: Path, template: str, stages: dict[str, dict[str, str]], seconds: dict[str, float]) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{template}.json.gz"
    with gzip.open(path, "wt") as f:
        json.dump({"template": template, "stages": stages, "seconds": seconds}, f)
    return path


def read(path: Path) -> dict:
    with gzip.open(path, "rt") as f:
        return json.load(f)


def differences(before: dict, after: dict) -> list[tuple[str, str, str | None, str | None]]:
    """``(stage, path, before, after)`` of every value that is not the same on both sides; None is a
    value only one side has."""
    out = []
    a, b = before["stages"], after["stages"]
    for stage in sorted(a.keys() | b.keys()):
        x, y = a.get(stage, {}), b.get(stage, {})
        out += [(stage, k, x.get(k), y.get(k)) for k in sorted(x.keys() | y.keys()) if x.get(k) != y.get(k)]
    return out


def compare(before: Path, after: Path, limit: int = 20) -> tuple[str, bool]:
    """The Markdown table of two result folders, then up to ``limit`` differences per template, and
    whether all is the same. A template or a stage only one side has is a difference, and two empty
    folders are not "the same"."""
    names = sorted({p.name for d in (before, after) for p in d.glob("*.json.gz")})
    lines = ["| Template | Stage | Values | Different |", "|---|---|---|---|"]
    detail, same = [], bool(names)
    for name in names:
        tid = name.removesuffix(".json.gz")
        missing = [str(d) for d in (before, after) if not (d / name).is_file()]
        if missing:
            same = False
            lines.append(f"| {tid} | - | - | no result in {', '.join(missing)} |")
            continue
        a, b = read(before / name), read(after / name)
        diff = differences(a, b)
        same = same and not diff
        for stage in sorted(a["stages"].keys() | b["stages"].keys()):
            n = len(a["stages"].get(stage, {}).keys() | b["stages"].get(stage, {}).keys())
            lines.append(f"| {tid} | {stage} | {n} | {sum(d[0] == stage for d in diff)} |")
        if diff:
            detail += ["", f"{tid}: {len(diff)} different"]
            detail += [f"  {s}  {k}: {x} -> {y}" for s, k, x, y in diff[:limit]]
            if len(diff) > limit:
                detail.append(f"  ... and {len(diff) - limit} more")
    return "\n".join(lines + detail), same


def templates(backend: Path = BACKEND) -> list[str]:
    """The template folders of a checkout: a template added later is covered without a change here."""
    return sorted(p.parent.name for p in (backend / "project_templates").glob("eh_*/eh_template.json"))


def _collect_one(backend: Path, out: Path, tid: str) -> tuple[str, int, float, str]:
    env = {**os.environ, COLLECT_ENV: str(out), "PYTHONPATH": str(backend.parents[1]), "OMP_NUM_THREADS": "1",
           "PYTHONHASHSEED": "0"}
    t = time.time()
    done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-s", "-W", "ignore", "-p", "no:cacheprovider", COLLECT_TEST,
                           "-k", f"collect and {tid}-end"], cwd=backend, env=env, capture_output=True, text=True)
    log = done.stdout[-6000:] + done.stderr[-2000:]
    code = done.returncode or int(not (out / f"{tid}.json.gz").is_file())
    return tid, code, time.time() - t, log


def collect(backend: Path, out: Path, tids: list[str], jobs: int) -> bool:
    """Collect ``tids`` from the checkout at ``backend``, ``jobs`` at a time, each in its own process.
    An earlier result of a template is removed first, so a failed run cannot pass for a new one."""
    ok = True
    for tid in tids:
        (out / f"{tid}.json.gz").unlink(missing_ok=True)
    with concurrent.futures.ThreadPoolExecutor(jobs) as pool:
        for tid, code, seconds, log in pool.map(lambda t: _collect_one(backend, out, t), tids):
            print(f"{tid}: {'ok' if code == 0 else 'FAILED'} in {seconds:.0f} s", flush=True)
            if code:
                ok = False
                print(log, flush=True)
    return ok


def against(ref: str, out: Path, tids: list[str] | None, jobs: int) -> bool:
    """``ref`` (in a throwaway worktree, with this tool's own files copied in) against this checkout."""
    base = Path(tempfile.mkdtemp(prefix="template-numbers-"))
    tree = base / "tree"
    subprocess.run(["git", "worktree", "add", "--detach", str(tree), ref], cwd=REPO, check=True,
                   capture_output=True)
    try:
        backend = tree / BACKEND.relative_to(REPO)
        for f in OWN_FILES:
            shutil.copy2(BACKEND / f, backend / f)
        wanted = {side: tids or templates(root) for side, root in (("before", backend), ("after", BACKEND))}
        done = [collect(root, out / side, wanted[side], jobs)
                for side, root in (("before", backend), ("after", BACKEND))]
    finally:
        subprocess.run(["git", "worktree", "remove", "--force", str(tree)], cwd=REPO, check=False,
                       capture_output=True)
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
