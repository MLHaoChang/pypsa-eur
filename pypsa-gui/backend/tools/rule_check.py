"""Check whether mapped tests detect mutations to rules changed in committed code."""

from __future__ import annotations

import argparse
import ast
import importlib.util
import json
import os
import re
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

TOOL_REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(TOOL_REPO))
from scripts.coord.mutants import mutants as parent_mutants  # noqa: E402


@dataclass(frozen=True)
class Change:
    line: int
    before: str
    after: str
    source: str
    kind: str


def _git(repo: Path, *args, check=True):
    return subprocess.run(
        ["git", *args], cwd=repo, env=_clean_env(), capture_output=True, text=True, check=check
    )


_GIT_ENV = (
    "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR",
    "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_PREFIX",
    "GIT_QUARANTINE_PATH", "GIT_NAMESPACE", "GIT_SHALLOW_FILE",
)


def _clean_env() -> dict[str, str]:
    env = dict(os.environ)
    for name in _GIT_ENV:
        env.pop(name, None)
    return env


def _root() -> Path:
    return Path(_git(Path.cwd(), "rev-parse", "--show-toplevel").stdout.strip()).resolve()


def changed_files(repo: Path, merge: str, head: str) -> list[str]:
    result = subprocess.run(
        ["git", "diff", "--name-only", "-z", "--diff-filter=ACMRT", merge, head],
        cwd=repo,
        capture_output=True,
        check=True,
    )
    return [p.decode("utf-8", "surrogateescape") for p in result.stdout.split(b"\0") if p]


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
    lines = set()
    for row in diff.splitlines():
        match = re.match(r"@@ -\S+ \+(\d+)(?:,(\d+))? @@", row)
        if match:
            first, count = int(match.group(1)), int(match.group(2) or 1)
            lines.update(range(first, first + count))
    return lines


def _eligible(path: str) -> bool:
    p = Path(path)
    if p.suffix not in {".py", ".ts", ".tsx"} or p.name.endswith(".d.ts"):
        return False
    if p.name.endswith((".test.ts", ".test.tsx", ".spec.ts", ".spec.tsx")):
        return False
    return not (
        "tests" in p.parts
        or p.parts[:4] == ("pypsa-gui", "frontend", "src", "test")
        or p.name.startswith(("test_", "_test"))
        or ".generated." in p.name
        or p.name.endswith(".generated.ts")
    )


def _normalise_arg(value: str, repo: Path) -> str:
    path = Path(value)
    candidates = [path] if path.is_absolute() else [repo / path, Path.cwd() / path]
    for candidate in candidates:
        try:
            return candidate.resolve().relative_to(repo).as_posix()
        except ValueError:
            continue
    if path.is_absolute():
        return path.as_posix()
    return path.as_posix()


def _load_module(root: Path, relative: str, name: str):
    spec = importlib.util.spec_from_file_location(name, root / relative)
    if not spec or not spec.loader:
        raise RuntimeError(f"cannot load committed helper {relative}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _byte_span(raw: bytes, node: ast.AST) -> tuple[int, int]:
    starts = [0]
    for row in raw.splitlines(keepends=True):
        starts.append(starts[-1] + len(row))
    return (
        starts[node.lineno - 1] + node.col_offset,
        starts[node.end_lineno - 1] + node.end_col_offset,
    )


def python_changes(source: str, lines: set[int], mutate=None) -> list[Change]:
    """Use the shared Python AST mutator and add arithmetic operator swaps."""
    mutate = mutate or parent_mutants
    try:
        generated = list(mutate(source, lines))
    except (SyntaxError, ValueError, UnicodeError):
        generated = []
    result = [
        Change(line, before, after, mutated,
               "guard" if before.startswith("if ") and after.startswith("if False") else "rule")
        for line, before, after, mutated in generated
    ]
    raw = source.encode("utf-8")
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return result
    swaps = {ast.Add: ast.Sub, ast.Sub: ast.Add, ast.Mult: ast.Div, ast.Div: ast.Mult}
    for node in ast.walk(tree):
        if not isinstance(node, ast.BinOp) or type(node.op) not in swaps or node.lineno not in lines:
            continue
        start, end = _byte_span(raw, node)
        before = ast.unparse(node)
        replacement = ast.unparse(ast.BinOp(node.left, swaps[type(node.op)](), node.right))
        changed = (raw[:start] + replacement.encode("utf-8") + raw[end:]).decode("utf-8")
        result.append(Change(node.lineno, before, replacement, changed, "formula"))
    unique = {}
    for change in result:
        unique.setdefault((change.line, change.source), change)
    return sorted(unique.values(), key=lambda change: change.line)


def _utf16_index(text: str, offset: int) -> int:
    units = 0
    for index, char in enumerate(text):
        if units == offset:
            return index
        units += 2 if ord(char) > 0xFFFF else 1
        if units > offset:
            raise ValueError("offset splits a UTF-16 surrogate pair")
    if units == offset:
        return len(text)
    raise ValueError("UTF-16 offset outside source")


def apply_site(source: str, record: dict, replacement: str) -> str:
    start, end = _utf16_index(source, int(record["start"])), _utf16_index(source, int(record["end"]))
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
        self.processes: set[subprocess.Popen] = set()
        self.pycache = self.root / "pycache"
        self.sequence = 0
        self.mtime_base = int(time.time()) + 60
        self.marker.write_text(json.dumps({
            "version": 1,
            "nonce": self.nonce,
            "repo": str(repo),
            "head": head,
            "worktree": str(self.path),
        }))

    @staticmethod
    def report_leftovers(repo: Path, temp_base: Path) -> None:
        for root in sorted(temp_base.glob("rule-check-*")):
            marker = root / ".rule-check-owned.json"
            try:
                data = json.loads(marker.read_text())
            except (OSError, ValueError):
                continue
            if data.get("repo") == str(repo):
                print(f"Prior temporary copy left at {root}; leaving it untouched.", flush=True)

    def _command(self, command: list[str], cwd: Path, timeout: float = 60) -> tuple[str, str]:
        status, output, detail = _run_group(command, cwd, timeout, env=_clean_env(), lock=self)
        if status != "PASS":
            raise RuntimeError(detail or output.strip() or f"command failed: {command[0]}")
        return status, output

    def setup(self) -> None:
        self._command(
            ["git", "worktree", "add", "--detach", "--no-checkout", str(self.path), self.head],
            self.repo,
        )
        self._command(["git", "sparse-checkout", "init", "--cone"], self.path)
        tracked_dirs = set(
            _git(self.repo, "ls-tree", "-d", "--name-only", self.head).stdout.splitlines()
        )
        sparse = ["pypsa-gui", "scripts"]
        sparse.extend(
            name
            for name in (
                "gridspine", "test", "tests", "docs", "data", "config",
                "resources", "templates", "envs",
            )
            if name in tracked_dirs
        )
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
                os.symlink(item.resolve(), target / item.name, target_is_directory=item.is_dir())
        self.pycache.mkdir()

    def touch_source(self, source: Path) -> None:
        self.sequence += 1
        stamp = self.mtime_base + self.sequence * 2
        os.utime(source, (stamp, stamp))

    def cleanup(self) -> None:
        for process in tuple(self.processes):
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            try:
                process.communicate(timeout=5)
            except (subprocess.TimeoutExpired, OSError):
                pass
        try:
            data = json.loads(self.marker.read_text())
        except (OSError, ValueError):
            print(f"Temporary copy left at {self.root}; ownership marker could not be verified.")
            return
        if data.get("nonce") != self.nonce or data.get("repo") != str(self.repo):
            print(f"Temporary copy left at {self.root}; ownership marker changed.")
            return
        if self.path.exists():
            result = subprocess.run(
                ["git", "worktree", "remove", "--force", str(self.path)],
                cwd=self.repo,
                capture_output=True,
                text=True,
            )
            if result.returncode:
                print(f"Temporary copy left at {self.root}; worktree cleanup failed.")
                return
        self.marker.unlink(missing_ok=True)
        shutil.rmtree(self.root, ignore_errors=True)


def _run_group(command: list[str], cwd: Path, timeout: float, env=None, lock=None):
    watched = {signal.SIGINT, signal.SIGTERM, signal.SIGHUP}
    blocked = signal.pthread_sigmask(signal.SIG_BLOCK, watched) if hasattr(signal, "pthread_sigmask") else None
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
        if lock is not None:
            lock.processes.add(proc)
        if blocked is not None:
            signal.pthread_sigmask(signal.SIG_SETMASK, blocked)
            blocked = None
        output, _ = proc.communicate(timeout=timeout)
        status = "PASS" if proc.returncode == 0 else "FAIL" if proc.returncode == 1 else "ERROR"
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
            if lock is not None:
                lock.processes.discard(proc)
        if blocked is not None:
            signal.pthread_sigmask(signal.SIG_SETMASK, blocked)


def _mapped_targets(repo: Path, path: str, tests_for):
    runner, tests = tests_for(repo, path)
    base = "pypsa-gui/backend" if runner == "pytest" else "pypsa-gui/frontend"
    return runner, [test for test in tests if (repo / base / test).is_file()]


def _run_tests(work: TemporaryWorktree, runner: str, tests: list[str], timeout: float):
    if runner == "pytest":
        backend = work.path / "pypsa-gui/backend"
        env = _clean_env()
        env["PYTHONPATH"] = os.pathsep.join([str(work.path), str(backend)])
        env.pop("PYTHONDONTWRITEBYTECODE", None)
        env["PYTHONPYCACHEPREFIX"] = str(work.pycache)
        status, output, detail = _run_group(
            [sys.executable, "-m", "pytest", "-x", "-q", "-rA", "-p", "no:cacheprovider", *tests],
            backend,
            timeout,
            env,
            work,
        )
        if status == "PASS" and not (
            re.search(r"\b\d+ passed\b", output)
            or re.search(r"(?m)^PASSED ", output)
        ):
            return "NOT RUN", output, "no tests passed (all mapped tests may be skipped)"
        if status == "FAIL":
            failure = next((line.partition(" ")[2] for line in output.splitlines()
                            if line.startswith("FAILED ")), "")
            return ("FAIL", output, failure) if failure else ("ERROR", output, "pytest did not report a failed test")
        return status, output, detail
    if runner == "vitest":
        fd, report = tempfile.mkstemp(prefix="vitest-report-", suffix=".json", dir=work.root)
        os.close(fd)
        try:
            command = [
                "node", "./node_modules/vitest/vitest.mjs", "run", "--bail", "1",
                "--no-cache", "--reporter=json", "--outputFile", report, *tests,
            ]
            status, output, detail = _run_group(
                command, work.path / "pypsa-gui/frontend", timeout,
                env=_clean_env(), lock=work
            )
            try:
                data = json.loads(Path(report).read_text())
            except (OSError, ValueError):
                data = {}
            if not data:
                return "NOT RUN", output, "Vitest did not produce a JSON report"
            if not data.get("numTotalTests", 0):
                return "NOT RUN", output, "no tests ran"
            if status == "FAIL":
                failures = [
                    item
                    for result in data.get("testResults", [])
                    for item in result.get("assertionResults", [])
                    if item.get("status") == "failed"
                ]
                if failures:
                    failure = failures[0]
                    return "FAIL", output, " > ".join(
                        [*failure.get("ancestorTitles", []), failure.get("title", "")]
                    )
                return "ERROR", output, "Vitest did not report a failed test"
            return status, output, detail
        finally:
            Path(report).unlink(missing_ok=True)
    return "NOT RUN", "", "no mapped test runner"


def _node_changes(work: TemporaryWorktree, source: Path, lines: set[int], timeout: float):
    script = work.path / "pypsa-gui/frontend/scripts/rule-sites.mjs"
    if not script.is_file():
        return [], "rule-sites.mjs or node_modules missing"
    status, output, detail = _run_group(
        ["node", str(script), str(source), json.dumps(sorted(lines))],
        work.path,
        timeout,
        env=_clean_env(),
        lock=work,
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
        start = _utf16_index(text, int(record["start"]))
        end = _utf16_index(text, int(record["end"]))
        replacement = record["text"]
        try:
            mutated = apply_site(text, record, replacement)
        except (KeyError, ValueError):
            continue
        changes.append(Change(
            int(record["line"]), text[start:end], replacement, mutated,
            "guard" if record.get("kind") == "guard_false" else record.get("kind", "rule"),
        ))
    return changes, ""


def _report(status: str, path: str, change: Change, test: str, elapsed: float):
    before = json.dumps(change.before, ensure_ascii=False)
    after = json.dumps(change.after, ensure_ascii=False)
    print(f"{status} {path}:{change.line} {before} -> {after} [{test}] time={elapsed:.2f}s", flush=True)


def _fair(changes):
    guards = sorted((row for row in changes if row[-1].kind == "guard"),
                    key=lambda row: (row[0], row[-1].line))
    rest = defaultdict(deque)
    for row in changes:
        if row[-1].kind != "guard":
            rest[(row[0], row[-1].line)].append(row)
    result = list(guards)
    while any(rest.values()):
        for key in sorted(rest):
            if rest[key]:
                result.append(rest[key].popleft())
    return result


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default="origin/master")
    parser.add_argument("--minutes", type=float, default=10)
    parser.add_argument("--max", type=int, default=40)
    parser.add_argument("files", nargs="*")
    args = parser.parse_args(argv)
    repo = _root()
    if args.minutes <= 0 or args.max < 1:
        print("refused: --minutes must be positive and --max at least one", file=sys.stderr)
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
        old_handlers[sig] = signal.signal(sig, lambda signum, frame: (_ for _ in ()).throw(KeyboardInterrupt()))
    totals = {"noticed": 0, "survived": 0, "not_run": 0, "non_rule_lines": 0, "left_out": 0}
    started = time.monotonic()
    deadline = started + args.minutes * 60
    try:
        work.setup()
        mutants_module = _load_module(work.path, "scripts/coord/mutants.py", "rule_check_committed_mutants")
        overlap = _load_module(work.path, "scripts/coord/overlap_tests.py", "rule_check_committed_overlap")
        all_changes = []
        for path in paths:
            if time.monotonic() >= deadline:
                totals["left_out"] += 1
                print(f"LEFT OUT {path}: planning time budget exhausted")
                continue
            source = work.path / path
            if source.is_symlink():
                totals["left_out"] += 1
                print(f"LEFT OUT {path}: committed source is a symlink")
                continue
            try:
                source.resolve().relative_to(work.path.resolve())
            except ValueError:
                totals["left_out"] += 1
                print(f"LEFT OUT {path}: source resolves outside disposable worktree")
                continue
            if not source.is_file():
                totals["left_out"] += 1
                print(f"LEFT OUT {path}: missing from committed HEAD")
                continue
            lines = changed_lines_for(work.path, path, merge)
            if not lines:
                totals["non_rule_lines"] += 1
                continue
            runner, tests = _mapped_targets(work.path, path, overlap.tests_for)
            if not tests:
                totals["left_out"] += 1
                print(f"LEFT OUT {path}: no mapped tests")
                continue
            try:
                source_text = source.read_bytes().decode("utf-8")
                if runner == "pytest":
                    changes = python_changes(source_text, lines, mutants_module.mutants)
                elif runner == "vitest":
                    changes, error = _node_changes(work, source, lines, deadline - time.monotonic())
                    if error:
                        totals["left_out"] += 1
                        print(f"LEFT OUT {path}: {error}")
                        continue
                else:
                    totals["left_out"] += 1
                    print(f"LEFT OUT {path}: no mapped test runner")
                    continue
            except (UnicodeError, SyntaxError, subprocess.SubprocessError, ValueError) as exc:
                totals["left_out"] += 1
                print(f"LEFT OUT {path}: cannot scan source: {exc}")
                continue
            covered = {change.line for change in changes}
            totals["non_rule_lines"] += len(lines - covered)
            if not changes:
                continue
            all_changes.extend((path, source, runner, tests, change) for change in changes)
        ordered = _fair(all_changes)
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
        baseline = {}
        selected = {}
        for path, source, runner, tests, _ in ordered:
            selected.setdefault(path, (source, runner, tests))
        for path, (source, runner, tests) in selected.items():
            if time.monotonic() >= deadline:
                baseline[path] = ("NOT RUN", 0.0, "global time budget exhausted")
                totals["left_out"] += 1
                continue
            if runner == "pytest":
                work.touch_source(source)
            before = time.monotonic()
            status, output, detail = _run_tests(work, runner, tests, deadline - before)
            duration = time.monotonic() - before
            baseline[path] = (status, duration, detail)
            print(f"Baseline {path}: {status} time={duration:.2f}s tests={','.join(tests)}", flush=True)
        rule_times = []
        for index, (path, source, runner, tests, change) in enumerate(ordered):
            bstatus, baseline_time, baseline_detail = baseline.get(
                path, ("NOT RUN", 0.0, "baseline unavailable")
            )
            if bstatus != "PASS":
                totals["not_run"] += 1
                _report("NOT RUN", path, change, baseline_detail or "baseline did not pass", 0.0)
                continue
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                totals["not_run"] += 1
                totals["left_out"] += len(ordered) - index
                _report("NOT RUN", path, change, "global time budget exhausted", 0.0)
                continue
            if runner == "pytest":
                source.write_bytes(change.source.encode("utf-8"))
                work.touch_source(source)
            else:
                source.write_bytes(change.source.encode("utf-8"))
            limit = min(remaining, max(1.0, baseline_time * 3))
            before = time.monotonic()
            status, output, detail = _run_tests(work, runner, tests, limit)
            elapsed = time.monotonic() - before
            rule_times.append(elapsed)
            if status == "FAIL" and detail:
                totals["noticed"] += 1
                _report("NOTICED", path, change, detail, elapsed)
            elif status == "PASS":
                totals["survived"] += 1
                _report("SURVIVED", path, change, tests[0], elapsed)
            else:
                totals["not_run"] += 1
                _report("NOT RUN", path, change, detail or status, elapsed)
        print(
            f"Counts: noticed={totals['noticed']} survived={totals['survived']} "
            f"not_run={totals['not_run']} non_rule_lines={totals['non_rule_lines']} "
            f"left_out={totals['left_out']}"
        )
        print(f"Per-rule time: {rule_times}")
        success = totals["survived"] == 0 and totals["not_run"] == 0 and totals["left_out"] == 0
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
