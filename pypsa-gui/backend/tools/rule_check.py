"""Check whether mapped tests detect mutations to rules changed in committed code."""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
import runpy
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Change:
    line: int
    before: str
    after: str
    source: str
    kind: str


@dataclass
class FilePlan:
    path: str
    source: Path
    runner: str
    tests: list[str]
    changes: list[Change]
    original: bytes
    baseline: tuple[str, float, str] | None = None


@dataclass(frozen=True)
class Trial:
    plan: FilePlan
    change: Change


def _git(repo: Path, *args, check=True):
    return subprocess.run(
        ["git", *args],
        cwd=repo,
        env=_clean_env(),
        capture_output=True,
        text=True,
        check=check,
    )


_SPARSE = {
    "gridspine",
    "test",
    "tests",
    "docs",
    "data",
    "config",
    "resources",
    "templates",
    "envs",
}


def _clean_env() -> dict[str, str]:
    env = dict(os.environ)
    for name in tuple(env):
        if name.startswith("GIT_"):
            env.pop(name)
    return env


def _root() -> Path:
    return Path(
        _git(Path.cwd(), "rev-parse", "--show-toplevel").stdout.strip()
    ).resolve()


def changed_files(repo: Path, merge: str, head: str) -> list[str]:
    return [
        p
        for p in _git(
            repo, "diff", "--name-only", "-z", "--diff-filter=ACMRT", merge, head
        ).stdout.split("\0")
        if p
    ]


def changed_lines_for(repo: Path, path: str, base: str) -> set[int]:
    merge = _git(repo, "merge-base", base, "HEAD").stdout.strip()
    diff = _git(
        repo,
        "diff",
        "--no-ext-diff",
        "--no-textconv",
        "-U0",
        "--no-color",
        merge,
        "HEAD",
        "--",
        f":(literal){path}",
    ).stdout
    return {
        n
        for m in re.finditer(r"@@ -\S+ \+(\d+)(?:,(\d+))? @@", diff)
        for n in range(int(m[1]), int(m[1]) + int(m[2] or 1))
    }


def _eligible(path: str) -> bool:
    p = Path(path)
    bad_name = re.search(
        r"(^test_|^_test|\.d\.ts$|\.(?:test|spec)\.tsx?$|\.generated)", p.name
    )
    return (
        p.suffix in {".py", ".ts", ".tsx"}
        and not bad_name
        and "tests" not in p.parts
        and p.parts[:4] != ("pypsa-gui", "frontend", "src", "test")
    )


def _normalise_arg(value: str, repo: Path) -> str:
    path = Path(value)
    for candidate in [path] if path.is_absolute() else (repo / path, Path.cwd() / path):
        try:
            return candidate.resolve().relative_to(repo).as_posix()
        except ValueError:
            continue
    return path.as_posix()


def _byte_span(raw: bytes, node: ast.AST) -> tuple[int, int]:
    rows = raw.splitlines(keepends=True)
    return (
        sum(map(len, rows[: node.lineno - 1])) + node.col_offset,
        sum(map(len, rows[: node.end_lineno - 1])) + node.end_col_offset,
    )


def python_changes(source: str, lines: set[int], mutate) -> list[Change]:
    """Use the shared Python AST mutator and add arithmetic operator swaps."""
    try:
        generated = list(mutate(source, lines))
    except (SyntaxError, ValueError, UnicodeError):
        generated = []
    result = [
        Change(
            line,
            before,
            after,
            mutated,
            "guard"
            if before.startswith("if ") and after.startswith("if False")
            else "rule",
        )
        for line, before, after, mutated in generated
    ]
    raw = source.encode("utf-8")
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return result
    swaps = {ast.Add: ast.Sub, ast.Sub: ast.Add, ast.Mult: ast.Div, ast.Div: ast.Mult}
    for node in ast.walk(tree):
        if (
            not isinstance(node, ast.BinOp)
            or type(node.op) not in swaps
            or node.lineno not in lines
        ):
            continue
        start, end = _byte_span(raw, node)
        before = ast.unparse(node)
        replacement = ast.unparse(
            ast.BinOp(node.left, swaps[type(node.op)](), node.right)
        )
        changed = (raw[:start] + replacement.encode("utf-8") + raw[end:]).decode(
            "utf-8"
        )
        result.append(Change(node.lineno, before, replacement, changed, "formula"))
    unique = {}
    for change in result:
        unique.setdefault((change.line, change.source), change)
    return sorted(unique.values(), key=lambda change: change.line)


def _utf16_index(text: str, offset: int) -> int:
    raw = text.encode("utf-16-le")
    if offset < 0 or offset * 2 > len(raw):
        raise ValueError("UTF-16 offset outside source")
    try:
        return len(raw[: offset * 2].decode("utf-16-le"))
    except UnicodeDecodeError as exc:
        raise ValueError("offset splits a UTF-16 surrogate pair") from exc


def apply_site(source: str, record: dict, replacement: str) -> str:
    start, end = (
        _utf16_index(source, int(record["start"])),
        _utf16_index(source, int(record["end"])),
    )
    if end < start:
        raise ValueError("site range is reversed")
    if record.get("before") is not None and source[start:end] != record["before"]:
        raise ValueError("site source does not match expected text")
    return source[:start] + replacement + source[end:]


class TemporaryWorktree:
    """Own one disposable, sparse, detached worktree and its live test groups."""

    def __init__(self, repo: Path, head: str, temp_base: Path | None = None):
        self.repo = repo
        self.head = head
        self.temp_base = temp_base or Path(tempfile.gettempdir())
        self.root = Path(tempfile.mkdtemp(prefix="rule-check-", dir=self.temp_base))
        self.path = self.root / "repo"
        self.marker = self.root / ".rule-check-owned.json"
        self.nonce = secrets.token_hex(16)
        self.marker.write_text(json.dumps({"nonce": self.nonce, "repo": str(repo)}))

    @staticmethod
    def report_leftovers(repo: Path, temp_base: Path) -> None:
        for root in sorted(temp_base.glob("rule-check-*")):
            marker = root / ".rule-check-owned.json"
            try:
                data = json.loads(marker.read_text())
            except (OSError, ValueError):
                continue
            if data.get("repo") == str(repo):
                print(
                    f"Prior temporary copy left at {root}; leaving it untouched.",
                    flush=True,
                )

    def _command(self, command: list[str], cwd: Path, timeout: float = 60) -> None:
        status, output, detail = _run_group(command, cwd, timeout, _clean_env())
        if status != "PASS":
            raise RuntimeError(
                detail or output.strip() or f"command failed: {command[0]}"
            )

    def setup(self) -> None:
        self._command(
            [
                "git",
                "worktree",
                "add",
                "--detach",
                "--no-checkout",
                str(self.path),
                self.head,
            ],
            self.repo,
        )
        self._command(["git", "sparse-checkout", "init", "--cone"], self.path)
        tracked = set(
            _git(
                self.repo, "ls-tree", "-d", "--name-only", self.head
            ).stdout.splitlines()
        )
        sparse = ["pypsa-gui", "scripts", *sorted(tracked & _SPARSE)]
        self._command(["git", "sparse-checkout", "set", *sparse], self.path)
        self._command(["git", "reset", "--hard", self.head], self.path)
        deps = self.repo / "pypsa-gui/frontend/node_modules"
        frontend = self.path / "pypsa-gui/frontend"
        if deps.is_dir():
            target = frontend / "node_modules"
            target.mkdir()
            for item in deps.resolve().iterdir():
                if item.name in {".vite", ".vite-temp", ".cache"}:
                    continue
                os.symlink(
                    item.resolve(),
                    target / item.name,
                    target_is_directory=item.is_dir(),
                )

    def cleanup(self) -> None:
        try:
            data = json.loads(self.marker.read_text())
        except (OSError, ValueError):
            print(
                f"Temporary copy left at {self.root}; ownership marker could not be verified."
            )
            return
        if data.get("nonce") != self.nonce or data.get("repo") != str(self.repo):
            print(f"Temporary copy left at {self.root}; ownership marker changed.")
            return
        if self.path.exists():
            if _git(
                self.repo, "worktree", "remove", "--force", str(self.path), check=False
            ).returncode:
                print(f"Temporary copy left at {self.root}; worktree cleanup failed.")
                return
        self.marker.unlink(missing_ok=True)
        shutil.rmtree(self.root, ignore_errors=True)


def _run_group(command: list[str], cwd: Path, timeout: float, env=None):
    watched = {signal.SIGINT, signal.SIGTERM, signal.SIGHUP}
    blocked = (
        signal.pthread_sigmask(signal.SIG_BLOCK, watched)
        if hasattr(signal, "pthread_sigmask")
        else None
    )
    proc = None
    try:

        def child_unblock():
            signal.pthread_sigmask(signal.SIG_UNBLOCK, watched)

        proc = subprocess.Popen(
            command,
            cwd=cwd,
            env=env or _clean_env(),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            start_new_session=True,
            preexec_fn=child_unblock if blocked is not None else None,
        )
        if blocked is not None:
            signal.pthread_sigmask(signal.SIG_SETMASK, blocked)
            blocked = None
        output, _ = proc.communicate(timeout=timeout)
        status = (
            "PASS"
            if proc.returncode == 0
            else "FAIL"
            if proc.returncode == 1
            else "ERROR"
        )
        return status, output, ""
    except subprocess.TimeoutExpired:
        return "NOT RUN", "", "timeout"
    finally:
        if proc is not None:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.communicate()
        if blocked is not None:
            signal.pthread_sigmask(signal.SIG_SETMASK, blocked)


def _mapped_targets(repo: Path, path: str, tests_for):
    runner, tests = tests_for(repo, path)
    base = "pypsa-gui/backend" if runner == "pytest" else "pypsa-gui/frontend"
    return runner, [test for test in tests if (repo / base / test).is_file()]


def _run_tests(work: TemporaryWorktree, runner: str, tests: list[str], timeout: float):
    backend = work.path / "pypsa-gui/backend"
    frontend = work.path / "pypsa-gui/frontend"
    if runner == "pytest":
        env = _clean_env()
        env["PYTHONPATH"] = os.pathsep.join((str(work.path), str(backend)))
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        status, output, detail = _run_group(
            [
                sys.executable,
                "-B",
                "-m",
                "pytest",
                "-xq",
                "-rA",
                "-p",
                "no:cacheprovider",
                *tests,
            ],
            backend,
            timeout,
            env,
        )
        if status == "PASS" and not re.search(
            r"\b\d+ passed\b|^PASSED ", output, re.MULTILINE
        ):
            return (
                "NOT RUN",
                output,
                "no tests passed (all mapped tests may be skipped)",
            )
        if status == "FAIL":
            case = next(
                (row[7:] for row in output.splitlines() if row.startswith("FAILED ")),
                "",
            )
            return (
                ("FAIL", output, case)
                if case
                else ("ERROR", output, "pytest did not report a failed test")
            )
        return status, output, detail

    fd, report = tempfile.mkstemp(
        prefix="vitest-report-", suffix=".json", dir=work.root
    )
    os.close(fd)
    try:
        cmd = [
            "node",
            "./node_modules/vitest/vitest.mjs",
            "run",
            "--bail",
            "1",
            "--no-cache",
            "--reporter=json",
            "--outputFile",
            report,
            *tests,
        ]
        status, output, detail = _run_group(cmd, frontend, timeout, _clean_env())
        try:
            data = json.loads(Path(report).read_text())
        except (OSError, ValueError):
            return "NOT RUN", output, "Vitest did not produce a JSON report"
        if not data.get("numTotalTests"):
            return "NOT RUN", output, "no tests ran"
        if status == "FAIL":
            failed = next(
                (
                    case
                    for file in data.get("testResults", [])
                    for case in file.get("assertionResults", [])
                    if case.get("status") == "failed"
                ),
                None,
            )
            if failed:
                return (
                    "FAIL",
                    output,
                    " > ".join(
                        (*failed.get("ancestorTitles", []), failed.get("title", ""))
                    ),
                )
            return "ERROR", output, "Vitest did not report a failed test"
        return status, output, detail
    finally:
        Path(report).unlink(missing_ok=True)


def _node_changes(
    work: TemporaryWorktree, source: Path, lines: set[int], timeout: float
):
    script = work.path / "pypsa-gui/frontend/scripts/rule-sites.mjs"
    if not script.is_file():
        return [], "rule-sites.mjs or node_modules missing"
    status, output, detail = _run_group(
        ["node", str(script), str(source), json.dumps(sorted(lines))],
        work.path,
        timeout,
        env=_clean_env(),
    )
    if status != "PASS":
        return [], detail or output.strip() or "site scanner failed"
    try:
        records = json.loads(output)
    except ValueError:
        return [], "site scanner returned malformed JSON"
    text = source.read_bytes().decode("utf-8")
    changes = []
    for record in records:
        start, end = (
            _utf16_index(text, int(record["start"])),
            _utf16_index(text, int(record["end"])),
        )
        replacement = record["text"]
        try:
            mutated = apply_site(text, record, replacement)
        except (KeyError, ValueError):
            continue
        changes.append(
            Change(
                int(record["line"]),
                text[start:end],
                replacement,
                mutated,
                "guard"
                if record.get("kind") == "guard_false"
                else record.get("kind", "rule"),
            )
        )
    return changes, ""


def _report(status: str, path: str, change: Change, test: str, elapsed: float):
    print(
        f"{status} {path}:{change.line} {json.dumps(change.before, ensure_ascii=False)} -> "
        f"{json.dumps(change.after, ensure_ascii=False)} [{test}] time={elapsed:.2f}s",
        flush=True,
    )


def _fair(plans: list[FilePlan]) -> list[Trial]:
    trials = [Trial(plan, change) for plan in plans for change in plan.changes]
    guards = sorted(
        (trial for trial in trials if trial.change.kind == "guard"),
        key=lambda trial: (trial.plan.path, trial.change.line),
    )
    rest = defaultdict(deque)
    for trial in trials:
        if trial.change.kind != "guard":
            rest[(trial.plan.path, trial.change.line)].append(trial)
    result = list(guards)
    while any(rest.values()):
        for key in sorted(rest):
            if rest[key]:
                result.append(rest[key].popleft())
    return result


def _plan_file(work, path, merge, tests_for, mutate, deadline):
    if time.monotonic() >= deadline:
        return None, 0, "planning time budget exhausted"
    source = work.path / path
    if source.is_symlink():
        return None, 0, "committed source is a symlink"
    try:
        source.resolve().relative_to(work.path.resolve())
    except ValueError:
        return None, 0, "source resolves outside disposable worktree"
    if not source.is_file():
        return None, 0, "missing from committed HEAD"
    lines = changed_lines_for(work.path, path, merge)
    if not lines:
        return None, 0, ""
    runner, tests = _mapped_targets(work.path, path, tests_for)
    if not tests:
        return None, 0, "no mapped tests"
    original = source.read_bytes()
    try:
        text = original.decode("utf-8")
        if runner == "pytest":
            changes = python_changes(text, lines, mutate)
        elif runner == "vitest":
            changes, error = _node_changes(
                work, source, lines, deadline - time.monotonic()
            )
            if error:
                return None, 0, error
        else:
            return None, 0, "no mapped test runner"
    except (UnicodeError, SyntaxError, subprocess.SubprocessError, ValueError) as exc:
        return None, 0, f"cannot scan source: {exc}"
    non_rules = len(lines - {change.line for change in changes})
    return (
        FilePlan(path, source, runner, tests, changes, original) if changes else None,
        non_rules,
        "",
    )


def _trial_result(work, trial, deadline):
    plan = trial.plan
    if plan.baseline is None:
        if time.monotonic() >= deadline:
            return "NOT RUN", "global time budget exhausted", 0.0
        before = time.monotonic()
        status, _, detail = _run_tests(work, plan.runner, plan.tests, deadline - before)
        plan.baseline = (status, time.monotonic() - before, detail)
        print(
            f"Baseline {plan.path}: {status} time={plan.baseline[1]:.2f}s tests={','.join(plan.tests)}",
            flush=True,
        )
    status, duration, detail = plan.baseline
    if status != "PASS":
        return "NOT RUN", detail or "baseline did not pass", 0.0
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        return "NOT RUN", "global time budget exhausted", 0.0
    before = time.monotonic()
    plan.source.write_bytes(trial.change.source.encode("utf-8"))
    try:
        status, _, detail = _run_tests(
            work, plan.runner, plan.tests, min(remaining, max(1.0, duration * 3))
        )
    finally:
        plan.source.write_bytes(plan.original)
    elapsed = time.monotonic() - before
    if status == "FAIL" and detail:
        return "NOTICED", detail, elapsed
    if status == "PASS":
        return "SURVIVED", plan.tests[0], elapsed
    return "NOT RUN", detail or status, elapsed


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default="origin/master")
    parser.add_argument("--minutes", type=float, default=10)
    parser.add_argument("--max", type=int, default=40)
    parser.add_argument("files", nargs="*")
    args = parser.parse_args(argv)
    repo = _root()
    if args.minutes <= 0 or args.max < 1:
        print(
            "refused: --minutes must be positive and --max at least one",
            file=sys.stderr,
        )
        return 2
    head = _git(repo, "rev-parse", "HEAD").stdout.strip()
    merge = _git(repo, "merge-base", args.base, head).stdout.strip()
    paths = args.files or changed_files(repo, merge, head)
    paths = [_normalise_arg(path, repo) for path in paths]
    paths = [path for path in paths if _eligible(path)]
    temp_base = Path(tempfile.gettempdir()).resolve()
    try:
        temp_base.relative_to(repo.resolve())
    except ValueError:
        pass
    else:
        print("refused: TMPDIR resolves inside the developer checkout", file=sys.stderr)
        return 2
    TemporaryWorktree.report_leftovers(repo, temp_base)
    work = TemporaryWorktree(repo, head, temp_base)
    old_handlers = {}
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        old_handlers[sig] = signal.signal(
            sig, lambda signum, frame: (_ for _ in ()).throw(KeyboardInterrupt())
        )
    totals = defaultdict(int)
    deadline = time.monotonic() + args.minutes * 60
    try:
        work.setup()
        mutate = runpy.run_path(str(work.path / "scripts/coord/mutants.py"))["mutants"]
        tests_for = runpy.run_path(str(work.path / "scripts/coord/overlap_tests.py"))[
            "tests_for"
        ]
        plans = []
        for path in paths:
            try:
                plan, non_rules, error = _plan_file(
                    work, path, merge, tests_for, mutate, deadline
                )
            except (
                OSError,
                RuntimeError,
                subprocess.SubprocessError,
                ValueError,
            ) as exc:
                plan, non_rules, error = None, 0, str(exc)
            totals["non_rule_lines"] += non_rules
            if error:
                totals["left_out"] += 1
                print(f"LEFT OUT {path}: {error}")
            if plan:
                plans.append(plan)
        ordered = _fair(plans)
        if len(ordered) > args.max:
            cap_left = len(ordered) - args.max
            totals["left_out"] += cap_left
            ordered = ordered[: args.max]
        print(
            f"Committed-only check: HEAD {head[:12]}, base {merge[:12]}; "
            f"planned {len(ordered)} rule changes, {totals['non_rule_lines']} non-rule lines, "
            f"left out {totals['left_out']}. Parent worktree edits are ignored.",
            flush=True,
        )
        timed = total_time = max_time = 0.0
        for index, trial in enumerate(ordered):
            status, detail, elapsed = _trial_result(work, trial, deadline)
            totals[
                {"NOTICED": "noticed", "SURVIVED": "survived", "NOT RUN": "not_run"}[
                    status
                ]
            ] += 1
            if status == "NOT RUN" and detail == "global time budget exhausted":
                totals["left_out"] += len(ordered) - index
                break
            timed += elapsed > 0
            total_time += elapsed
            max_time = max(max_time, elapsed)
            _report(status, trial.plan.path, trial.change, detail, elapsed)
        print(
            f"Counts: noticed={totals['noticed']} survived={totals['survived']} "
            f"not_run={totals['not_run']} non_rule_lines={totals['non_rule_lines']} "
            f"left_out={totals['left_out']}"
        )
        print(
            f"Per-rule time: n={int(timed)} "
            f"average={total_time / timed if timed else 0:.2f}s max={max_time:.2f}s"
        )
        success = (
            totals["survived"] == 0
            and totals["not_run"] == 0
            and totals["left_out"] == 0
        )
        return 0 if success else 1
    except KeyboardInterrupt:
        print("NOT RUN interrupted; cleaning disposable worktree", flush=True)
        return 1
    except (OSError, RuntimeError, subprocess.SubprocessError, ValueError) as exc:
        print(f"rule-check failed: {exc}", file=sys.stderr)
        return 2
    finally:
        work.cleanup()
        for sig, handler in old_handlers.items():
            signal.signal(sig, handler)


if __name__ == "__main__":
    raise SystemExit(main())
