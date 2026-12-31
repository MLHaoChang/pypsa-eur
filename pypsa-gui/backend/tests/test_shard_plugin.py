"""
The `--shard-id` / `--num-shards` split that CI's "GUI backend shard i/N" jobs
run (see `tests/_shard.py`).

The property that matters: over all shards, every collected test runs exactly
once. A test that lands in no shard would read as green while never running;
one that lands in two wastes a runner. Both are checked twice — on the pure
assignment, and end to end through a real pytest run of a throwaway suite.
"""

from __future__ import annotations

import json
import os
import pathlib
import re
import subprocess
import sys

import pytest

from tests import _shard
from tools import check_shards, refresh_shard_times

_BACKEND = pathlib.Path(__file__).resolve().parent.parent


def _files(counts: dict[str, int]) -> list[str]:
    return [f"{path}::test_{i}" for path, n in counts.items() for i in range(n)]


def test_every_nodeid_lands_in_exactly_one_shard():
    nodeids = _files(
        {f"tests/test_{c}.py": (ord(c) * 7) % 23 + 1 for c in "abcdefghijklmnop"}
    )
    shards = [_shard.select(nodeids, k, 4) for k in range(4)]
    union = [n for s in shards for n in s]
    assert sorted(union) == sorted(nodeids)
    assert len(union) == len(set(union))


def test_a_file_never_straddles_two_shards():
    nodeids = _files({"tests/test_a.py": 5, "tests/test_b.py": 3, "tests/test_c.py": 9})
    shard_of = {n: k for k in range(3) for n in _shard.select(nodeids, k, 3)}
    for f in ("tests/test_a.py", "tests/test_b.py", "tests/test_c.py"):
        assert len({k for n, k in shard_of.items() if n.startswith(f + "::")}) == 1


def test_selection_keeps_collection_order():
    nodeids = _files({"tests/test_b.py": 2, "tests/test_a.py": 2, "tests/test_c.py": 2})
    for k in range(2):
        chosen = _shard.select(nodeids, k, 2)
        assert chosen == [n for n in nodeids if n in chosen]


def test_split_is_balanced_by_test_count():
    # One heavy file and many light ones: greedy packing puts the heavy file
    # alone and spreads the rest, where a hash split could stack them.
    counts = {"tests/test_big.py": 40} | {
        f"tests/test_s{i:02d}.py": 4 for i in range(30)
    }
    sizes = [len(_shard.select(_files(counts), k, 4)) for k in range(4)]
    assert sum(sizes) == 160
    assert max(sizes) - min(sizes) <= 4


def test_split_does_not_depend_on_collection_order():
    nodeids = _files({f"tests/test_{c}.py": 3 + (ord(c) % 5) for c in "qwertyuiop"})
    forward = [set(_shard.select(nodeids, k, 3)) for k in range(3)]
    backward = [set(_shard.select(list(reversed(nodeids)), k, 3)) for k in range(3)]
    assert forward == backward


@pytest.mark.parametrize("shard_id, num_shards", [(-1, 4), (4, 4), (0, 0)])
def test_out_of_range_shard_is_refused(shard_id, num_shards):
    with pytest.raises(ValueError):
        _shard.select(["tests/test_a.py::test_x"], shard_id, num_shards)


def _in_one_shard(nodeids: list[str], num_shards: int, times) -> bool:
    shards = [_shard.select(nodeids, k, num_shards, times) for k in range(num_shards)]
    return sorted(n for s in shards for n in s) == sorted(nodeids)


def test_the_committed_times_put_every_real_file_in_exactly_one_shard():
    nodeids = [f"{f}::test_x" for f in sorted(check_shards.test_files())]
    times = _shard.read_times()
    assert len(nodeids) > 1000
    assert len(times) > 1000, "tests/shard_times.json is missing or unusable"
    assert _in_one_shard(nodeids, 8, times)


@pytest.mark.parametrize(
    "times",
    [
        pytest.param({}, id="no-times"),
        pytest.param({"tests/test_gone.py": 900.0}, id="only-a-deleted-file"),
        pytest.param({"tests/test_a.py": 900.0}, id="one-known-file"),
        pytest.param(
            {f"tests/test_{c}.py": 1e9 for c in "abcdefgh"}, id="absurd-times"
        ),
    ],
)
def test_stale_times_never_change_which_tests_run(times):
    nodeids = _files({f"tests/test_{c}.py": ord(c) % 7 + 1 for c in "abcdefghijkl"})
    assert _in_one_shard(nodeids, 4, times)


def test_split_is_balanced_by_time():
    # By test count, the big quick file would fill one shard and all four slow
    # files would share the other.
    slow = [f"tests/test_slow{i}.py" for i in range(4)]
    nodeids = _files({"tests/test_quick.py": 10} | dict.fromkeys(slow, 1))
    times = {"tests/test_quick.py": 5.0} | dict.fromkeys(slow, 300.0)
    table = _shard.assign(nodeids, 2, times)
    assert sorted(table[f] for f in slow) == [0, 0, 1, 1]


def test_a_file_without_a_time_is_weighed_by_its_test_count():
    nodeids = _files({"tests/test_a.py": 10, "tests/test_new.py": 4})
    weights = _shard.weigh(nodeids, {"tests/test_a.py": 30.0})
    assert weights == {"tests/test_a.py": 30.0, "tests/test_new.py": 12.0}


@pytest.mark.parametrize("text", ["", "not json", "[1, 2]", "null"])
def test_an_unusable_times_file_falls_back_to_test_counts(tmp_path, text):
    path = tmp_path / "shard_times.json"
    path.write_text(text)
    assert _shard.read_times(path) == {}
    assert _shard.read_times(tmp_path / "missing.json") == {}


def test_unusable_times_are_ignored_one_by_one(tmp_path):
    path = tmp_path / "shard_times.json"
    path.write_text('{"a": NaN, "b": -1, "c": "7", "d": 2, "e": Infinity, "f": 0}')
    assert _shard.read_times(path) == {"d": 2.0}


def _collect(root: pathlib.Path, *args: str) -> list[str]:
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-p",
            "tests._shard",
            "-p",
            "no:cacheprovider",
            "--collect-only",
            "-q",
            *args,
        ],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=120,
        env={**os.environ, "PYTHONPATH": str(_BACKEND)},
    )
    assert proc.returncode in (0, 5), proc.stdout + proc.stderr  # 5: shard got nothing
    return [line for line in proc.stdout.splitlines() if "::" in line]


def test_shards_partition_a_real_collection(tmp_path):
    (tmp_path / "pytest.ini").write_text("[pytest]\n")
    for i in range(7):
        body = "".join(f"def test_{j}():\n    pass\n" for j in range(i + 1))
        (tmp_path / f"test_m{i}.py").write_text(body)

    full = _collect(tmp_path)
    assert len(full) == 28
    shards = [_collect(tmp_path, f"--shard-id={k}", "--num-shards=3") for k in range(3)]
    union = [n for s in shards for n in s]
    assert sorted(union) == sorted(full)
    assert len(union) == len(set(union))
    assert all(shards)


def test_a_shard_runs_its_longest_files_first_and_keeps_each_file_in_order(tmp_path):
    (tmp_path / "pytest.ini").write_text("[pytest]\n")
    for name, n in (("a", 1), ("b", 3), ("c", 2)):
        body = "".join(f"def test_{j}():\n    pass\n" for j in range(n))
        (tmp_path / f"test_{name}.py").write_text(body)
    assert _collect(tmp_path, "--shard-id=0", "--num-shards=1") == [
        "test_b.py::test_0",
        "test_b.py::test_1",
        "test_b.py::test_2",
        "test_c.py::test_0",
        "test_c.py::test_1",
        "test_a.py::test_0",
    ]


def test_the_records_of_a_real_split_pass_the_check(tmp_path):
    (tmp_path / "pytest.ini").write_text("[pytest]\n")
    for i in range(5):
        (tmp_path / f"test_m{i}.py").write_text("def test_a():\n    pass\n")
    records = []
    for k in range(2):
        path = tmp_path / "out" / f"{k}.json"
        _collect(
            tmp_path, f"--shard-id={k}", "--num-shards=2", f"--shard-record={path}"
        )
        records.append(json.loads(path.read_text()))
    on_disk = {f"test_m{i}.py" for i in range(5)}
    assert check_shards.problems(records, on_disk) == []
    assert check_shards.problems(records, on_disk | {"test_lost.py"}) == [
        "test_lost.py is in no shard"
    ]


def _records() -> list[dict]:
    collected = {"tests/test_a.py": 2, "tests/test_b.py": 1}
    return [
        {
            "shard": k,
            "num_shards": 2,
            "collected": dict(collected),
            "selected": {f: collected[f]},
        }
        for k, f in enumerate(collected)
    ]


def _drop(r):
    r[1]["selected"] = {}


def _double(r):
    r[1]["selected"]["tests/test_a.py"] = 2


def _partial(r):
    r[0]["selected"]["tests/test_a.py"] = 1


def _disagree(r):
    r[1]["collected"]["tests/test_a.py"] = 3


def _renumber(r):
    r[1]["num_shards"] = 3


@pytest.mark.parametrize(
    "damage, expected",
    [
        (_drop, "tests/test_b.py is in no shard"),
        (_double, "tests/test_a.py is in more than one shard: [0, 1]"),
        (_partial, "tests/test_a.py: 1 of 2 tests selected"),
        (_disagree, "shard 1 collected other tests than shard 0: tests/test_a.py"),
        (_renumber, "expected one record per shard 0..1, got shards [0, 1]"),
        (list.pop, "expected one record per shard 0..1, got shards [0]"),
        (list.clear, "no shard records found"),
    ],
)
def test_the_check_names_what_is_wrong_with_a_split(damage, expected):
    records = _records()
    on_disk = set(records[0]["collected"])
    assert check_shards.problems(records, on_disk) == []
    damage(records)
    assert expected in check_shards.problems(records, on_disk)


def _write_artifacts(
    root: pathlib.Path, selected: list[list[str]], minutes, collected=None
) -> None:
    collected = dict.fromkeys(collected or sorted(check_shards.test_files()), 1)
    for k, files in enumerate(selected):
        folder = root / f"gui-backend-shard-{k + 1}-of-{len(selected)}"
        folder.mkdir()
        record = {
            "shard": k,
            "num_shards": len(selected),
            "collected": collected,
            "selected": dict.fromkeys(files, 1),
        }
        (folder / "shard-record.json").write_text(json.dumps(record))
        (folder / "junit.xml").write_text(
            '<?xml version="1.0"?><testsuites name="pytest tests">'
            f'<testsuite name="pytest" tests="{len(files)}" time="{minutes[k] * 60}">'
        )


def _run_check(root: pathlib.Path, *files) -> subprocess.CompletedProcess:
    # As CI runs it: a plain script, `-I` keeping this environment's path out.
    script = _BACKEND / "tools" / "check_shards.py"
    return subprocess.run(
        [sys.executable, "-I", str(script), str(root), *map(str, files)],
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_the_check_passes_a_full_split_and_warns_only_when_it_is_uneven(tmp_path):
    files = sorted(check_shards.test_files())
    for name, minutes, uneven in (("a", (50, 30), False), ("b", (51, 29), True)):
        root = tmp_path / name
        root.mkdir()
        _write_artifacts(root, [files[::2], files[1::2]], minutes)
        proc = _run_check(root)
        assert proc.returncode == 0, proc.stdout + proc.stderr
        assert f"slowest {minutes[0]} min, average 40 min" in proc.stdout
        assert ("::warning::" in proc.stdout) is uneven
        assert f"{len(files)} files, each in one shard" in proc.stdout


def test_the_check_fails_when_a_file_on_disk_ran_nowhere(tmp_path):
    files = sorted(check_shards.test_files())
    _write_artifacts(tmp_path, [files[2::2], files[1::2]], (1, 1))
    proc = _run_check(tmp_path)
    assert proc.returncode == 1
    assert f"::error::{files[0]} is in no shard" in proc.stdout


def test_the_check_holds_affected_tests_to_the_list_of_selected_files(tmp_path):
    # `GUI backend (affected tests only)`: pytest was given only the listed files.
    ran = ["tests/test_a.py", "tests/test_b.py"]
    shards = tmp_path / "shards"
    shards.mkdir()
    _write_artifacts(shards, [ran[:1], ran[1:]], (1, 1), collected=ran)
    listed = tmp_path / "files.txt"
    listed.write_text("".join(f"{f}\n" for f in ran))
    proc = _run_check(shards, listed)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "2 tests in 2 files" in proc.stdout
    # pytest passes over a file without tests in silence when others have some.
    listed.write_text(listed.read_text() + "tests/test_empty.py\n")
    proc = _run_check(shards, listed)
    assert proc.returncode == 1
    assert "::error::tests/test_empty.py is in no shard" in proc.stdout


def test_the_check_exits_non_zero_without_records(tmp_path, capsys):
    assert check_shards.main(tmp_path) == 1
    assert "::error::no shard records found" in capsys.readouterr().out


def _set_reported(junit: pathlib.Path, change: int) -> None:
    junit.write_text(
        re.sub(
            r'tests="(\d+)"',
            lambda m: f'tests="{int(m[1]) + change}"',
            junit.read_text(),
        )
    )


@pytest.mark.parametrize(
    "damage, expected",
    [
        (lambda junit: _set_reported(junit, 0), None),
        (lambda junit: _set_reported(junit, -1), "tests but reported"),
        (pathlib.Path.unlink, "has no readable junit.xml"),
        (lambda junit: junit.write_text(""), "has no readable junit.xml"),
        (lambda junit: junit.write_text("<testsuite >"), "has no readable junit.xml"),
    ],
    ids=["equal", "one-short", "missing", "empty", "no-count"],
)
def test_the_check_compares_selected_with_reported(tmp_path, damage, expected):
    files = sorted(check_shards.test_files())
    _write_artifacts(tmp_path, [files[::2], files[1::2]], (1, 1))
    damage(tmp_path / "gui-backend-shard-2-of-2" / "junit.xml")
    proc = _run_check(tmp_path)
    assert proc.returncode == (1 if expected else 0), proc.stdout + proc.stderr
    if expected:
        assert "::error::gui-backend-shard-2-of-2 " in proc.stdout
        assert expected in proc.stdout


def test_a_marker_filter_that_drops_tests_is_noticed(tmp_path):
    # pytest applies `-m` after the shard record is written.
    suite = tmp_path / "suite"
    suite.mkdir()
    (suite / "pytest.ini").write_text(
        "[pytest]\naddopts = -m 'not slow'\nmarkers = slow: x\n"
    )
    (suite / "test_a.py").write_text(
        "import pytest\n\n\ndef test_x():\n    pass\n\n\n"
        "@pytest.mark.slow\ndef test_y():\n    pass\n"
    )
    shard = tmp_path / "artifacts" / "shard-1"
    proc = subprocess.run(
        [
            *(sys.executable, "-m", "pytest", "-p", "tests._shard"),
            *("-p", "no:cacheprovider", "--num-shards=1"),
            f"--shard-record={shard}/shard-record.json",
            f"--junitxml={shard}/junit.xml",
        ],
        cwd=suite,
        capture_output=True,
        text=True,
        timeout=120,
        env={**os.environ, "PYTHONPATH": str(_BACKEND)},
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert check_shards.not_reported(tmp_path / "artifacts") == [
        "shard-1 selected 2 tests but reported 1"
    ]


def test_times_are_read_from_junit_and_merged_by_median():
    junit = b"""<testsuites><testsuite name="pytest">
      <testcase classname="tests.test_shard_plugin" name="a" time="1.5"/>
      <testcase classname="tests.test_shard_plugin.TestX" name="b" time="2.5"/>
      <testcase classname="tests.test_deleted_long_ago" name="c" time="9"/>
    </testsuite></testsuites>"""
    here = "tests/test_shard_plugin.py"
    assert refresh_shard_times.seconds_per_file(junit) == {here: 4.0}
    assert refresh_shard_times.merge(
        [{here: 4.0}, {here: 10.0}, {here: 5.0, "tests/test_new.py": 0.01}]
    ) == {here: 5.0, "tests/test_new.py": 0.1}


def test_no_shard_options_runs_everything(tmp_path):
    (tmp_path / "pytest.ini").write_text("[pytest]\n")
    (tmp_path / "test_x.py").write_text(
        "def test_a():\n    pass\ndef test_b():\n    pass\n"
    )
    assert len(_collect(tmp_path)) == 2


def test_ci_keeps_one_check_named_gui_backend():
    """
    Sessions and premerge.sh look for the exact check "GUI backend". With the
    suite sharded, that name belongs to the aggregate job, which must wait on
    every shard and on the QA job, or it could go green ahead of them. The job
    has the name only on a full run (test/test_ci_full_suite.py).

    Text, not YAML, for the reason given in test_qa_driver_coverage.py.
    """
    text = (_BACKEND.parent.parent / ".github" / "workflows" / "test.yaml").read_text()
    job = text.split("\n  gui-backend:\n", 1)
    assert len(job) == 2, "the aggregate `gui-backend` job is gone from test.yaml"
    body = job[1].split("\n\n  ", 1)[0]
    assert "      || 'GUI backend' }}\n" in body
    assert "needs: [changes, gui-backend-tests, gui-backend-qa, " in body
    assert text.count("'GUI backend'") == 1
    assert "name: GUI backend\n" not in text
    assert "--num-shards=8" in text


def test_ci_starts_all_eight_shards_and_checks_the_split():
    text = (_BACKEND.parent.parent / ".github" / "workflows" / "test.yaml").read_text()
    shards = text.split("\n  gui-backend-tests:\n", 1)[1].split(
        "\n  gui-backend-qa:", 1
    )[0]
    matrix = re.search(r"^ +shard: \[([\d, ]+)\]$", shards, re.M)
    assert [int(k) for k in matrix[1].split(",")] == list(range(1, 9))
    # Without this flag xdist sorts the files by test count again.
    assert "--dist loadfile --no-loadscope-reorder" in shards
    assert "--shard-record=test-results/shard-record.json" in shards
    aggregate = text.split("\n  gui-backend:\n", 1)[1].split(
        "\n  gui-frontend-tests:", 1
    )[0]
    assert "tools/check_shards.py" in aggregate


# ── the gridspine suite's shards use the same plugin and tools ──


def test_another_times_file_can_be_named_and_the_default_is_unchanged(tmp_path):
    (tmp_path / "pytest.ini").write_text("[pytest]\n")
    for name in ("a", "b", "c"):
        (tmp_path / f"test_{name}.py").write_text("def test_0():\n    pass\n")
    times = tmp_path / "times.json"
    times.write_text(json.dumps({"test_a.py": 1, "test_b.py": 1, "test_c.py": 9}))
    split = ("--shard-id=0", "--num-shards=2")
    named = _collect(tmp_path, *split, f"--shard-times={times}")
    assert named == ["test_c.py::test_0"]
    # Without the option the backend's committed times: none of these files is in
    # it, so by test count.
    assert _collect(tmp_path, *split) == ["test_a.py::test_0", "test_c.py::test_0"]


def test_the_check_can_compare_with_another_folder_s_files(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "suite").mkdir()
    (tmp_path / "suite" / "test_x.py").write_text("")
    assert check_shards.test_files(pathlib.Path("suite")) == {"suite/test_x.py"}
    shards = tmp_path / "shards"
    shards.mkdir()
    _write_artifacts(shards, [["suite/test_x.py"]], (1,), ["suite/test_x.py"])
    assert check_shards.main(shards, tests=pathlib.Path("suite")) == 0


def test_the_check_fails_on_a_folder_without_test_files(tmp_path, capsys):
    _write_artifacts(tmp_path, [[]], (1,))
    assert check_shards.main(tmp_path, tests=tmp_path / "typo") == 1
    assert "no test files to check in" in capsys.readouterr().out
