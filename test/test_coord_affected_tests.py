# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""``affected-tests.py --ci``: which backend tests a PR that is no batch runs in CI."""

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/coord/affected-tests.py"
BACKEND = "pypsa-gui/backend"
JOBS = yaml.safe_load((ROOT / ".github/workflows/test.yaml").read_text())["jobs"]

spec = importlib.util.spec_from_file_location("affected_tests", SCRIPT)
affected_tests = importlib.util.module_from_spec(spec)
spec.loader.exec_module(affected_tests)
CONTRACT = set(affected_tests.CONTRACT_TESTS)
import gate_files  # noqa: E402  (affected-tests.py puts its folder on the path)

pytestmark = pytest.mark.skipif(
    shutil.which("bash") is None or shutil.which("git") is None,
    reason="needs bash and git",
)


def git(cwd, *args):
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout.strip()


def write(repo, files):
    for name, text in files.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


def commit(repo):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "x")


@pytest.fixture
def repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "master")
    git(repo, "config", "user.email", "t@example.com")
    git(repo, "config", "user.name", "t")
    shutil.copytree(
        ROOT / "scripts/coord",
        repo / "scripts/coord",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    tests = {t: "def test_a(): pass\n" for t in CONTRACT}
    tests["tests/test_costs.py"] = "from services.costs import f\n"
    tests["tests/test_far.py"] = "from services.wrap import g\n"
    tests["tests/test_other.py"] = "def test_a(): pass\n"
    write(
        repo,
        {
            **{f"{BACKEND}/{name}": text for name, text in tests.items()},
            f"{BACKEND}/tests/shard_times.json": json.dumps(dict.fromkeys(tests, 10)),
            f"{BACKEND}/services/costs.py": "f = 1\n",
            f"{BACKEND}/services/wrap.py": "from gridspine.net import g\n",
            "gridspine/__init__.py": "",
            "gridspine/net.py": "g = 1\n",
            "notes.md": "x\n",
            ".gitignore": "__pycache__/\n",
        },
    )
    commit(repo)
    return repo


def select(repo, tmp_path):
    """Run the workflow's own selection step on the last commit."""
    step = next(
        s for s in JOBS["gui-backend-select"]["steps"] if s.get("id") == "select"
    )
    assert step["shell"] == "bash"  # GitHub then adds the options used below
    out = tmp_path / "out"
    for name in ("GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY"):
        (tmp_path / name).write_text("")
    res = subprocess.run(
        ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", step["run"]],
        cwd=repo,
        env={
            "PATH": f"{Path(sys.executable).parent}{os.pathsep}{os.environ['PATH']}",
            "RUNNER_TEMP": str(out),
            "GITHUB_OUTPUT": str(tmp_path / "GITHUB_OUTPUT"),
            "GITHUB_STEP_SUMMARY": str(tmp_path / "GITHUB_STEP_SUMMARY"),
        },
        capture_output=True,
        text=True,
    )
    files = out / "selection/files.txt"
    return (
        res,
        set(files.read_text().splitlines()) if files.exists() else None,
        (tmp_path / "GITHUB_STEP_SUMMARY").read_text(),
        (tmp_path / "GITHUB_OUTPUT").read_text(),
    )


def test_a_change_selects_its_tests_and_the_contract_tests(repo, tmp_path):
    write(repo, {f"{BACKEND}/services/costs.py": "f = 2\n"})
    commit(repo)
    res, files, summary, output = select(repo, tmp_path)
    assert res.returncode == 0, res.stderr
    assert files == CONTRACT | {"tests/test_costs.py"}
    assert f"| {BACKEND}/services/costs.py | 1 |" in summary
    assert "Warning" not in summary
    assert output == "count=1\njobs=[1]\n"


def test_a_gridspine_change_is_followed_through_the_services(repo, tmp_path):
    write(repo, {"gridspine/net.py": "g = 2\n"})
    commit(repo)
    _, files, _, _ = select(repo, tmp_path)
    assert files == CONTRACT | {"tests/test_far.py"}


def test_only_test_files_in_the_tests_folder_are_selected(repo):
    text = "from gridspine.net import g\n"
    write(
        repo,
        {
            f"{BACKEND}/tests/helper.py": text,
            f"{BACKEND}/services/test_bench.py": text,
        },
    )
    found = affected_tests.affected_by_file(repo, ["gridspine/net.py"])
    assert found == {"gridspine/net.py": ["tests/test_far.py"]}


def test_a_package_s_init_file_passes_a_change_on(repo, tmp_path):
    write(
        repo,
        {
            "gridspine/pkg/__init__.py": "from .core import g\n",
            "gridspine/pkg/core.py": "g = 1\n",
            f"{BACKEND}/services/wrap.py": "from gridspine.pkg import g\n",
        },
    )
    commit(repo)
    write(repo, {"gridspine/pkg/core.py": "g = 2\n"})
    commit(repo)
    _, files, _, _ = select(repo, tmp_path)
    assert files == CONTRACT | {"tests/test_far.py"}


@pytest.mark.parametrize(
    "line, found",
    [
        ("from services.costs import f", True),
        ("from services import costs", True),
        ("    import services.costs", True),
        ("import services.costs_old", False),
        ("from services.other import costs", False),
    ],
)
def test_a_test_with_another_name_is_found_by_its_import(repo, tmp_path, line, found):
    text = f"def f():\n    pass\n{line}\n" if line[0] != " " else f"def f():\n{line}\n"
    write(repo, {f"{BACKEND}/tests/test_bills.py": text})
    commit(repo)
    write(repo, {f"{BACKEND}/services/costs.py": "f = 2\n"})
    commit(repo)
    _, files, _, _ = select(repo, tmp_path)
    assert ("tests/test_bills.py" in files) is found


@pytest.mark.parametrize("path", ["services/__init__.py", "tests/conftest.py"])
def test_a_package_or_conftest_change_finds_the_tests_that_import_it(
    repo, tmp_path, path
):
    write(
        repo,
        {
            f"{BACKEND}/{path}": "x = 1\n",
            f"{BACKEND}/__init__.py": "",
            f"{BACKEND}/tests/test_bills.py": "from services import costs\n",
            f"{BACKEND}/tests/test_fixtures.py": "from conftest import x\n",
        },
    )
    commit(repo)
    write(repo, {f"{BACKEND}/{path}": "x = 2\n"})
    commit(repo)
    want = "test_bills" if "services" in path else "test_fixtures"
    assert select(repo, tmp_path)[1] == CONTRACT | {f"tests/{want}.py"}
    write(repo, {f"{BACKEND}/__init__.py": "x = 1\n"})
    commit(repo)
    assert select(repo, tmp_path)[1] == CONTRACT


def test_a_common_file_name_counts_only_with_its_folder(repo, tmp_path):
    write(
        repo,
        {
            f"{BACKEND}/tests/test_bills.py": 'p = "alpha/README.md"\n',
            "alpha/README.md": "x\n",
            "beta/README.md": "x\n",
        },
    )
    commit(repo)
    write(repo, {"beta/README.md": "y\n"})
    commit(repo)
    assert select(repo, tmp_path)[1] == CONTRACT
    write(repo, {"alpha/README.md": "y\n"})
    commit(repo)
    assert select(repo, tmp_path)[1] == CONTRACT | {"tests/test_bills.py"}


def test_a_deleted_file_counts_as_changed(repo, tmp_path):
    (repo / BACKEND / "services/costs.py").unlink()
    commit(repo)
    _, files, summary, _ = select(repo, tmp_path)
    assert files == CONTRACT | {"tests/test_costs.py"}
    assert f"| {BACKEND}/services/costs.py | 1 |" in summary


def test_a_renamed_file_counts_under_both_names(repo, tmp_path):
    git(repo, "mv", f"{BACKEND}/services/costs.py", f"{BACKEND}/services/prices.py")
    commit(repo)
    _, files, summary, _ = select(repo, tmp_path)
    assert files == CONTRACT | {"tests/test_costs.py"}  # it names the old one
    assert f"| {BACKEND}/services/costs.py | 1 |" in summary
    assert f"| {BACKEND}/services/prices.py | none |" in summary


def test_a_deleted_test_file_is_not_selected(repo, tmp_path):
    (repo / BACKEND / "tests/test_costs.py").unlink()
    commit(repo)
    res, files, _, _ = select(repo, tmp_path)
    assert res.returncode == 0, res.stderr
    assert files == CONTRACT


def test_a_file_without_a_test_is_a_warning_not_a_pass_in_silence(repo, tmp_path):
    write(repo, {"notes.md": "y\n"})
    commit(repo)
    _, files, summary, _ = select(repo, tmp_path)
    assert files == CONTRACT
    assert "no backend test found for 1 changed files" in summary
    assert "| notes.md | none |" in summary


HOSTILE = [
    "-rf.py",
    "--collect-only",
    "a\nb.py",
    "a\njobs=[].py",
    "$(touch pwned).py",
    "`touch pwned`.py",
    "a | b](x) <img src=x>.md",
]


@pytest.mark.parametrize("name", HOSTILE)
@pytest.mark.parametrize("folder", ["", f"{BACKEND}/services/", "gridspine/"])
def test_a_hostile_file_name_is_only_ever_text(repo, tmp_path, folder, name):
    write(repo, {folder + name: "x = 1\n"})
    commit(repo)
    res, files, summary, output = select(repo, tmp_path)
    assert res.returncode == 0, res.stderr
    assert files == CONTRACT
    assert output == "count=1\njobs=[1]\n"
    assert not list(repo.rglob("pwned"))
    rows = [line for line in summary.splitlines() if line.endswith("| none |")]
    assert len(rows) == 1  # one line, one table row
    assert not re.search(r"[<>`$\[\]]", rows[0])


@pytest.mark.parametrize(
    "name",
    [
        "tests/test_$(touch pwned).py",
        "tests/test_a\nb.py",
        "tests/-x/test_a.py",
        "tests/test_a b.py",
    ],
)
def test_a_test_file_with_an_unusual_name_fails_the_job(repo, tmp_path, name):
    write(repo, {f"{BACKEND}/{name}": "def test_a(): pass\n"})
    commit(repo)
    res, files, _, output = select(repo, tmp_path)
    assert res.returncode != 0
    assert "unusual name" in res.stderr
    assert files is None
    assert output == ""
    assert not list(repo.rglob("pwned"))


@pytest.mark.parametrize("damage", ["crash", "no contract test", "no times"])
def test_a_selection_that_fails_fails_the_job(repo, tmp_path, damage):
    if damage == "crash":
        write(repo, {"scripts/coord/overlap_tests.py": "raise RuntimeError\n"})
    elif damage == "no contract test":
        (repo / BACKEND / min(CONTRACT)).unlink()
    else:
        (repo / BACKEND / "tests/shard_times.json").unlink()
    commit(repo)
    res, files, _, output = select(repo, tmp_path)
    assert res.returncode != 0
    assert files is None
    assert "count" not in output


@pytest.mark.parametrize("seconds, jobs", [(1, 1), (1201, 2), (3601, 4), (99999, 4)])
def test_the_number_of_jobs_follows_the_test_time(repo, tmp_path, seconds, jobs):
    times = {"tests/test_costs.py": seconds, **dict.fromkeys(CONTRACT, 0)}
    write(
        repo,
        {
            f"{BACKEND}/services/costs.py": "f = 2\n",
            f"{BACKEND}/tests/shard_times.json": json.dumps(times),
        },
    )
    commit(repo)
    output = select(repo, tmp_path)[3]
    assert output == f"count={jobs}\njobs={list(range(1, jobs + 1))}\n"


def test_what_a_conftest_loads_from_the_tests_is_a_gate_file():
    """Not followed into a ``test_*.py`` file: those are the tests themselves."""
    backend = ROOT / BACKEND
    todo, loaded = [*backend.rglob("conftest.py")], set()
    while todo:
        file = todo.pop()
        text = file.read_text()
        module = affected_tests.dotted(file.relative_to(backend).as_posix())
        names = affected_tests.imports(file, module)
        names |= set(re.findall(r"[\"'](tests\.[\w.]+)[\"']", text))
        for parts in (n.split(".") for n in names if n.split(".")[0] == "tests"):
            for i in range(1, len(parts) + 1):
                path = backend.joinpath(*parts[:i])
                for found in (path / "__init__.py", path.with_suffix(".py")):
                    if found.is_file() and found not in loaded:
                        loaded.add(found)
                        if not found.name.startswith("test_"):
                            todo.append(found)
    helpers = {
        f.relative_to(ROOT).as_posix() for f in loaded if not f.name.startswith("test_")
    }
    assert f"{BACKEND}/tests/_shard.py" in helpers
    assert [h for h in sorted(helpers) if not gate_files.is_gate_file(h)] == []


def test_the_contract_tests_are_prepush_s():
    text = (ROOT / "scripts/coord/prepush.sh").read_text()
    listed = re.search(r'^contract_py="([^"]*)"$', text, re.M)[1].split()
    assert list(affected_tests.CONTRACT_TESTS) == listed
    assert all((ROOT / BACKEND / t).is_file() for t in listed)


def test_the_workflow_never_puts_a_file_name_in_a_command():
    run = next(
        s["run"]
        for s in JOBS["gui-backend-affected"]["steps"]
        if "gui-tests" in s.get("run", "")
    )
    assert '-- "@$RUNNER_TEMP/selection/files.txt"' in run
    assert "pipefail" in run  # `tee` must not hide a failed test
    assert "${{" not in run
