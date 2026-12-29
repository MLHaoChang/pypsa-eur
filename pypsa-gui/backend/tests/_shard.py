"""
Split the suite across CI runners: `pytest --shard-id=K --num-shards=N`.

CI runs the backend suite as N parallel jobs (".github/workflows/test.yaml",
"GUI backend shard K+1/N"). Each job collects the whole suite, then keeps only
its own share; the others are reported as deselected.

Whole files are assigned, never single tests, so a module's fixtures and
module-level state stay in one process. Files are packed greedily by expected
seconds — longest first, each into the shard with the least so far, ties broken
by path and shard index — so the result depends only on the set of collected
nodeids and the times file, not on collection order. Every shard computes the
same table, and each file lands in exactly one shard (checked by
tests/test_shard_plugin.py, and on what each run selected and reported by
tools/check_shards.py in the "GUI backend" job).

The seconds come from `shard_times.json`, which tools/refresh_shard_times.py
rebuilds from CI's own reports. They only weigh files that were collected: a
file without a time is weighed by its test count, a time without a file is
ignored, and with no usable times file the split is by test count. So stale
times make shards uneven; they never decide whether a test runs.

Each shard job also runs its share under pytest-xdist (`-n auto --dist loadfile
--no-loadscope-reorder`), so a file stays in one worker process. A shard's
longest files come first, so that its workers finish together; without
`--no-loadscope-reorder` xdist would sort the files by test count again. Workers are separate processes, and the
suite's process state is per process: the context registry, the app-data and
projects directories (tests/conftest.py makes each with mkdtemp), the in-memory
database, and ports bound to 0.

Loaded by `pypsa-gui/backend/conftest.py`, and by path by
`tests/gridspine/conftest.py`, whose CI job names its own times file with
`--shard-times`. Without `--num-shards` it does nothing.
"""

from __future__ import annotations

import json
import math
import os
import pathlib
from collections import Counter
from collections.abc import Iterable, Mapping

import pytest

TIMES_FILE = pathlib.Path(__file__).with_name("shard_times.json")


def _file_of(nodeid: str) -> str:
    return nodeid.split("::", 1)[0]


def read_times(path: pathlib.Path = TIMES_FILE) -> dict[str, float]:
    """Recorded seconds per test file; empty if the file is missing or unusable."""
    try:
        raw = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    if not isinstance(raw, dict):
        return {}
    return {
        f: float(s)
        for f, s in raw.items()
        if isinstance(s, int | float) and math.isfinite(s) and s > 0
    }


def weigh(nodeids: Iterable[str], times: Mapping[str, float]) -> dict[str, float]:
    """Expected seconds of every collected file.

    A file without a recorded time gets its test count times the average
    seconds per test of the files that have one (1 when none has).
    """
    counts = Counter(_file_of(n) for n in nodeids)
    timed = [f for f in counts if f in times]
    per_test = (
        sum(times[f] for f in timed) / sum(counts[f] for f in timed) if timed else 1.0
    )
    return {f: times[f] if f in times else n * per_test for f, n in counts.items()}


def assign(
    nodeids: Iterable[str], num_shards: int, times: Mapping[str, float] | None = None
) -> dict[str, int]:
    """Map each test file to a shard index in `range(num_shards)`."""
    if num_shards < 1:
        raise ValueError(f"--num-shards must be at least 1, got {num_shards}")
    weights = weigh(nodeids, times or {})
    loads = [0.0] * num_shards
    table: dict[str, int] = {}
    for path, w in sorted(weights.items(), key=lambda kv: (-kv[1], kv[0])):
        k = min(range(num_shards), key=lambda i: (loads[i], i))
        table[path] = k
        loads[k] += w
    return table


def select(
    nodeids: list[str],
    shard_id: int,
    num_shards: int,
    times: Mapping[str, float] | None = None,
) -> list[str]:
    """The nodeids shard `shard_id` runs, in their original order."""
    if not 0 <= shard_id < max(num_shards, 1):
        raise ValueError(f"--shard-id must be in [0, {num_shards}), got {shard_id}")
    table = assign(nodeids, num_shards, times)
    return [n for n in nodeids if table[_file_of(n)] == shard_id]


def pytest_addoption(parser):
    group = parser.getgroup("shard", "split the suite across CI jobs")
    group.addoption(
        "--num-shards",
        type=int,
        default=None,
        help="split the collected tests into this many shards (by file)",
    )
    group.addoption(
        "--shard-id",
        type=int,
        default=0,
        help="0-based index of the shard to run (with --num-shards)",
    )
    group.addoption(
        "--shard-record",
        default=None,
        help="write what this shard collected and selected to this JSON file "
        "(with --num-shards), for tools/check_shards.py",
    )
    group.addoption(
        "--shard-times",
        type=pathlib.Path,
        default=TIMES_FILE,
        help="the recorded seconds per test file (default: tests/shard_times.json)",
    )


def pytest_configure(config):
    num = config.getoption("num_shards")
    if num is not None:
        shard = config.getoption("shard_id")
        if not 0 <= shard < num:
            raise pytest.UsageError(f"--shard-id must be in [0, {num}), got {shard}")


def pytest_collection_modifyitems(config, items):
    num = config.getoption("num_shards")
    if num is None:
        return
    shard = config.getoption("shard_id")
    nodeids = [item.nodeid for item in items]
    times = read_times(config.getoption("shard_times"))
    keep = set(select(nodeids, shard, num, times))
    selected = [item for item in items if item.nodeid in keep]
    deselected = [item for item in items if item.nodeid not in keep]
    if record := config.getoption("shard_record"):
        _write_record(config, record, nodeids, [item.nodeid for item in selected])
    if deselected:
        config.hook.pytest_deselected(items=deselected)
    # Longest file first. The sort is stable, so a file's tests keep their order;
    # the path in the key keeps two files of equal weight from interleaving.
    weights = weigh(nodeids, times)
    selected.sort(
        key=lambda i: (-weights[_file_of(i.nodeid)], _file_of(i.nodeid)),
    )
    items[:] = selected


def _write_record(config, path: str, collected: list[str], selected: list[str]):
    # Under xdist every worker collects and selects the same tests, so each
    # writes the same record: one that dies early must not leave it missing.
    target = pathlib.Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(f"{target.name}.{os.getpid()}")
    partial.write_text(
        json.dumps(
            {
                "shard": config.getoption("shard_id"),
                "num_shards": config.getoption("num_shards"),
                "collected": Counter(_file_of(n) for n in collected),
                "selected": Counter(_file_of(n) for n in selected),
            }
        )
    )
    partial.replace(target)


def pytest_report_header(config):
    num = config.getoption("num_shards")
    if num is not None:
        return f"shard: {config.getoption('shard_id')} of {num} (0-based)"
    return None
