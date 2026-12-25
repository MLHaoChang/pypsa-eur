"""
check_shards.py — fail unless the CI shards ran every test file exactly once.

    python3 tools/check_shards.py <dir with the downloaded shard artifacts> [<files.txt>]

The "GUI backend" job in .github/workflows/test.yaml runs this after all shards
passed. With files.txt, the list from affected-tests.py, it checks that those files
ran instead of every test file on disk. Each shard records what it collected and what it selected
(`--shard-record`, tests/_shard.py), so this checks the split CI really used:
a test file in no shard would read as green while never running.

The record is written before pytest's own filters (`-m`, `-k`) drop tests, so
the check also compares it with the shard's JUnit report: a shard that reports
fewer tests than it selected fails. A test pytest reports as skipped counts as
reported.

It also prints each shard's test time, and a warning when the split has become
uneven, which is the sign to run tools/refresh_shard_times.py. That warning
never fails the job.

Standard library only: the job has no pixi environment.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
UNEVEN = 1.25  # slowest shard / average shard


def problems(records: list[dict], files_on_disk: set[str]) -> list[str]:
    """Everything that is wrong with the split, one line each."""
    if not records:
        return ["no shard records found"]
    out = []
    num = records[0]["num_shards"]
    ids = sorted(r["shard"] for r in records)
    if any(r["num_shards"] != num for r in records) or ids != list(range(num)):
        out.append(f"expected one record per shard 0..{num - 1}, got shards {ids}")

    collected = records[0]["collected"]
    for r in records[1:]:
        if r["collected"] != collected:
            differ = {
                f
                for f in collected.keys() | r["collected"].keys()
                if collected.get(f) != r["collected"].get(f)
            }
            out.append(
                f"shard {r['shard']} collected other tests than shard "
                f"{records[0]['shard']}: {_some(differ)}"
            )

    everything = files_on_disk.union(*(r["collected"] for r in records))
    for f in sorted(everything):
        owners = {r["shard"]: r["selected"][f] for r in records if r["selected"].get(f)}
        if not owners:
            out.append(f"{f} is in no shard")
        elif len(owners) > 1:
            out.append(f"{f} is in more than one shard: {list(owners)}")
        elif [*owners.values()] != [collected.get(f)]:
            out.append(
                f"{f}: {sum(owners.values())} of {collected.get(f)} tests selected"
            )
    return out


def _some(files: set[str]) -> str:
    shown = sorted(files)[:5]
    return ", ".join(shown) + (f" and {len(files) - 5} more" if len(files) > 5 else "")


def test_files() -> set[str]:
    """Every file pytest.ini's `testpaths` and `python_files` make pytest collect."""
    return {
        p.relative_to(BACKEND).as_posix()
        for p in (BACKEND / "tests").rglob("test_*.py")
    }


def _suite_attributes(junit: Path) -> dict[str, str]:
    """The attributes of a pytest JUnit report's <testsuite>, from its head."""
    if not junit.is_file():
        return {}
    with junit.open(errors="replace") as fh:
        found = re.search(r"<testsuite\s([^>]*)>", fh.read(4096))
    return dict(re.findall(r'(\w+)="([^"]*)"', found[1])) if found else {}


def not_reported(artifacts: Path) -> list[str]:
    """The shards whose JUnit report does not account for every selected test."""
    out = []
    for record in sorted(artifacts.glob("*/shard-record.json")):
        selected = sum(json.loads(record.read_text())["selected"].values())
        tests = _suite_attributes(record.with_name("junit.xml")).get("tests", "")
        if not tests.isdecimal():
            out.append(f"{record.parent.name} has no readable junit.xml")
        elif int(tests) < selected:
            out.append(
                f"{record.parent.name} selected {selected} tests but reported {tests}"
            )
    return out


def shard_minutes(artifacts: Path) -> dict[str, float]:
    """Each shard's wall time in its tests, from the head of its JUnit report."""
    out = {}
    for path in sorted(artifacts.glob("*/junit.xml")):
        if seconds := _suite_attributes(path).get("time"):
            out[path.parent.name] = float(seconds) / 60
    return out


def main(artifacts: Path, selection: Path | None = None) -> int:
    records = [
        json.loads(p.read_text()) for p in sorted(artifacts.glob("*/shard-record.json"))
    ]
    files = set(selection.read_text().split()) if selection else test_files()
    found = problems(records, files) + not_reported(artifacts)
    for line in found:
        print(f"::error::{line}")

    minutes = shard_minutes(artifacts)
    for name, m in minutes.items():
        print(f"{name}: {m:.0f} min")
    if minutes:
        slowest, mean = max(minutes.values()), sum(minutes.values()) / len(minutes)
        print(f"slowest {slowest:.0f} min, average {mean:.0f} min")
        if slowest > UNEVEN * mean:
            print(
                "::warning::The backend shards are uneven. If this keeps "
                "happening, run pypsa-gui/backend/tools/refresh_shard_times.py."
            )

    if not found:
        tests = sum(records[0]["collected"].values())
        print(
            f"{tests} tests in {len(records[0]['collected'])} files, each in one shard"
        )
    return 1 if found else 0


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3):
        sys.exit(__doc__)
    sys.exit(main(*map(Path, sys.argv[1:])))
