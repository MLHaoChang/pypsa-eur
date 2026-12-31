"""
refresh_shard_times.py — rebuild tests/shard_times.json from CI's own reports.

    python3 tools/refresh_shard_times.py             # the last 10 full green runs
    python3 tools/refresh_shard_times.py 50974815578 50970224851   # these runs
    python3 tools/refresh_shard_times.py --suite gridspine         # the "Gridspine" job's

The file holds the median seconds per backend test file, or with
`--suite gridspine` per file of tests/gridspine (tests/gridspine/shard_times.json
at the repository root). tests/_shard.py packs the CI shards with it. Times only decide which shard a file goes to, so an old
file costs balance, never a test. Refresh it when the "GUI backend" or "Gridspine" job warns
that the shards are uneven, and commit the result.

Needs an authenticated `gh`. Reads the JUnit reports the shards of the "Test"
workflow upload (GitHub keeps them for 90 days). Standard library only.
"""

from __future__ import annotations

import argparse
import io
import json
import statistics
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
TIMES_FILE = BACKEND / "tests" / "shard_times.json"
RUNS = 10
REPO_ROOT = BACKEND.parent.parent
# Per suite: the folder its test ids start from, its artifacts' prefix, its times file.
SUITES = {
    "gui-backend": (BACKEND, "gui-backend-shard-", TIMES_FILE),
    "gridspine": (
        REPO_ROOT,
        "gridspine-shard-",
        REPO_ROOT / "tests" / "gridspine" / "shard_times.json",
    ),
}


def _gh(path: str) -> bytes:
    return subprocess.run(["gh", "api", path], check=True, capture_output=True).stdout


def file_of(classname: str, root: Path = BACKEND) -> str | None:
    """`tests.sub.test_x.TestY` -> `tests/sub/test_x.py`; None if it is gone."""
    parts = classname.split(".")
    for end in range(len(parts), 0, -1):
        path = "/".join(parts[:end]) + ".py"
        if (root / path).is_file():
            return path
    return None


def seconds_per_file(junit: bytes, root: Path = BACKEND) -> dict[str, float]:
    """Setup, call and teardown time of one report's tests, summed per file."""
    out: dict[str, float] = defaultdict(float)
    for _, case in ET.iterparse(io.BytesIO(junit)):
        if case.tag == "testcase":
            path = file_of(case.get("classname", ""), root)
            if path:
                out[path] += float(case.get("time", 0))
            case.clear()
    return dict(out)


def merge(runs: list[dict[str, float]]) -> dict[str, float]:
    """The median over the runs that have the file, never below 0.1 s."""
    files = sorted(set().union(*runs))
    return {
        f: max(round(statistics.median(r[f] for r in runs if f in r), 1), 0.1)
        for f in files
    }


def _artifacts(repo: str, run: int, prefix: str) -> list[dict]:
    page = json.loads(_gh(f"repos/{repo}/actions/runs/{run}/artifacts?per_page=100"))
    return [
        a
        for a in page["artifacts"]
        if a["name"].startswith(prefix) and not a["expired"]
    ]


def _is_full(artifacts: list[dict]) -> bool:
    # Named `<prefix><i>-of-<N>`. A run without all N would leave files out.
    names = {a["name"] for a in artifacts}
    return bool(names) and len(names) == int(next(iter(names)).rsplit("-", 1)[1])


def _report(repo: str, artifact: dict, root: Path) -> dict[str, float]:
    data = _gh(f"repos/{repo}/actions/artifacts/{artifact['id']}/zip")
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return seconds_per_file(z.read("junit.xml"), root)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "runs", nargs="*", type=int, help="run ids of the Test workflow"
    )
    parser.add_argument("--repo", default="MLHaoChang/pypsa-eur")
    parser.add_argument("--suite", choices=SUITES, default="gui-backend")
    args = parser.parse_args()
    root, prefix, times_file = SUITES[args.suite]

    wanted = args.runs or [
        r["id"]
        for r in json.loads(
            _gh(
                f"repos/{args.repo}/actions/workflows/test.yaml/runs"
                "?status=success&per_page=100"
            )
        )["workflow_runs"]
    ]
    merged = []
    with ThreadPoolExecutor(8) as pool:
        for run in wanted:
            artifacts = _artifacts(args.repo, run, prefix)
            if not _is_full(artifacts):
                if args.runs:
                    sys.exit(f"run {run} has no complete set of shard reports")
                continue  # not a full run
            times: dict[str, float] = {}
            for part in pool.map(lambda a: _report(args.repo, a, root), artifacts):
                times.update(part)
            merged.append(times)
            print(f"run {run}: {len(times)} files, {sum(times.values()) / 3600:.1f} h")
            if len(merged) == RUNS and not args.runs:
                break
    if not merged:
        sys.exit("no run with a complete set of shard reports found")

    times = merge(merged)
    times_file.write_text(json.dumps(times, indent=0) + "\n")
    print(f"wrote {len(times)} files to {times_file.relative_to(root)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
