"""Run mapped tests against small mutations of changed Python and TypeScript rules.

This is an opt-in local check, not a CI gate.  It edits only one source file at a
time and keeps the clean bytes under the worktree's private git directory so a
normal interruption can always restore them.
"""

from __future__ import annotations

import argparse
import ast
import fcntl
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from pathlib import Path


def _root() -> Path:
    result = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        check=True,
        capture_output=True,
        text=True,
    )
    return Path(result.stdout.strip()).resolve()


TOOL_REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(TOOL_REPO))
from scripts.coord.mutants import mutants, test_python  # noqa: E402
from scripts.coord.overlap_tests import tests_for  # noqa: E402


@dataclass(frozen=True)
class Change:
    line: int
    before: str
    after: str
    source: str
    kind: str


def _byte_span(raw: bytes, node: ast.AST) -> tuple[int, int]:
    starts = [0]
    for row in raw.splitlines(keepends=True):
        starts.append(starts[-1] + len(row))
    return (
        starts[node.lineno - 1] + node.col_offset,
        starts[node.end_lineno - 1] + node.end_col_offset,
    )


def python_changes(source: str, lines: set[int]) -> list[Change]:
    """Yield distinct existing AST mutants plus arithmetic operator swaps."""
    result: list[Change] = []
    try:
        generated = list(mutants(source, lines))
    except (SyntaxError, ValueError, UnicodeError):
        generated = []
    for line, before, after, mutated in generated:
        kind = (
            "guard"
            if before.startswith("if ") and after.startswith("if False")
            else "rule"
        )
        result.append(Change(line, before, after, mutated, kind))
    raw = source.encode("utf-8")
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return result
    swaps = {
        ast.Add: ast.Sub,
        ast.Sub: ast.Add,
        ast.Mult: ast.Div,
        ast.Div: ast.Mult,
    }
    for node in ast.walk(tree):
        if not isinstance(node, ast.BinOp) or type(node.op) not in swaps:
            continue
        if node.lineno not in lines:
            continue
        start, end = _byte_span(raw, node)
        text = ast.unparse(node)
        changed = ast.BinOp(left=node.left, op=swaps[type(node.op)](), right=node.right)
        replacement = ast.unparse(changed)
        mutated = (raw[:start] + replacement.encode("utf-8") + raw[end:]).decode(
            "utf-8"
        )
        result.append(Change(node.lineno, text, replacement, mutated, "formula"))
    # Deduplicate equivalent source edits while retaining guard mutations first.
    unique = {}
    for c in result:
        unique.setdefault((c.line, c.source), c)
    by_line: dict[int, deque[Change]] = defaultdict(deque)
    for c in unique.values():
        by_line[c.line].append(c)
    ordered: list[Change] = []
    # A guard receives priority; remaining sites are round-robin across lines.
    guards = [c for c in unique.values() if c.kind == "guard"]
    ordered.extend(sorted(guards, key=lambda c: c.line))
    for c in guards:
        by_line[c.line].remove(c)
    while any(by_line.values()):
        for line in sorted(by_line):
            if by_line[line]:
                ordered.append(by_line[line].popleft())
    return ordered


def _utf16_index(text: str, offset: int) -> int:
    """Translate an absolute UTF-16 code-unit offset to a Python string index."""
    units = 0
    for i, char in enumerate(text):
        if units == offset:
            return i
        units += 2 if ord(char) > 0xFFFF else 1
        if units > offset:
            raise ValueError("offset splits a UTF-16 surrogate pair")
    if units == offset:
        return len(text)
    raise ValueError("UTF-16 offset outside source")


def apply_site(source: str, record: dict, replacement: str) -> str:
    """Replace a rule-sites.mjs UTF-16 range, retaining every other character."""
    start = _utf16_index(source, int(record["start"]))
    end = _utf16_index(source, int(record["end"]))
    if end < start:
        raise ValueError("site range is reversed")
    expected = record.get("before")
    if expected is not None and source[start:end] != expected:
        raise ValueError("site source does not match expected text")
    return source[:start] + replacement + source[end:]


def recover_stale(repo: Path) -> bool:
    """Restore an interrupted run under the persistent worktree flock."""
    state_dir = _lock_directory(repo)
    state_dir.mkdir(parents=True, exist_ok=True)
    lock_path = state_dir / "lock"
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError("another rule-check run owns this worktree") from exc
        return _recover_stale_locked(repo, state_dir)
    finally:
        os.close(fd)


def _recover_stale_locked(repo: Path, state_dir: Path) -> bool:
    state_file = state_dir / "state.json"
    if not state_file.exists():
        _clean_recovery_files(state_dir)
        return False
    try:
        state = json.loads(state_file.read_text())
    except (OSError, ValueError) as exc:
        raise RuntimeError("rule-check state is malformed") from exc
    child_pid = int(state.get("child_pid") or -1)
    if child_pid > 0:
        try:
            os.killpg(child_pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    if state.get("source"):
        rel = Path(state["source"])
        backup_name = Path(state.get("backup", ""))
        if (
            rel.is_absolute()
            or ".." in rel.parts
            or backup_name.name != state.get("backup")
        ):
            raise RuntimeError("unsafe recovery journal paths")
        source = repo / rel
        backup = state_dir / backup_name
        if (
            source.is_symlink()
            or backup.is_symlink()
            or not source.is_file()
            or not backup.is_file()
        ):
            raise RuntimeError("recovery journal source or backup is missing or unsafe")
        original = backup.read_bytes()
        head = subprocess.run(
            ["git", "cat-file", "blob", f"HEAD:{rel.as_posix()}"],
            cwd=repo,
            capture_output=True,
        )
        if head.returncode or head.stdout != original:
            raise RuntimeError(
                "stale backup does not match tracked HEAD; refusing recovery"
            )
        current = source.read_bytes()
        allowed = {
            hashlib.sha256(original).hexdigest(),
            state.get("mutated_sha256"),
        }
        if hashlib.sha256(current).hexdigest() not in allowed:
            raise RuntimeError("source changed outside rule-check; refusing recovery")
        if source.stat().st_dev != state_dir.stat().st_dev:
            raise RuntimeError("unsafe source path or recovery filesystem")
        fd, temp_name = tempfile.mkstemp(prefix="rule-check-restore-", dir=state_dir)
        temp = Path(temp_name)
        try:
            with os.fdopen(fd, "wb") as out:
                out.write(original)
                out.flush()
                os.fsync(out.fileno())
            os.chmod(temp, int(state.get("mode", source.stat().st_mode & 0o777)))
            os.replace(temp, source)
        finally:
            try:
                temp.unlink()
            except FileNotFoundError:
                pass
    _clean_recovery_files(state_dir)
    return True


def _clean_recovery_files(state_dir: Path) -> None:
    for name in (
        "state.json",
        "state.json.tmp",
        "source.original",
        "source.original.tmp",
    ):
        try:
            (state_dir / name).unlink()
        except FileNotFoundError:
            pass
    for temp in state_dir.glob("rule-check-*"):
        try:
            temp.unlink()
        except FileNotFoundError:
            pass


class SourceLock:
    def __init__(self, repo: Path, source: Path):
        self.repo, self.source = repo, source
        self.directory = _lock_directory(repo)
        self.backup = self.directory / "source.original"
        self.active = False
        self.state = {"pid": os.getpid(), "child_pid": None}

    def acquire(self):
        self.directory.parent.mkdir(parents=True, exist_ok=True)
        self.directory.mkdir(exist_ok=True)
        self.lock_fd = os.open(self.directory / "lock", os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(self.lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            os.close(self.lock_fd)
            self.lock_fd = None
            raise RuntimeError("another rule-check run owns this worktree") from exc
        try:
            _recover_stale_locked(self.repo, self.directory)
            self.state = {"pid": os.getpid(), "child_pid": None}
            self._save()
            self.active = True
        except BaseException:
            fcntl.flock(self.lock_fd, fcntl.LOCK_UN)
            os.close(self.lock_fd)
            self.lock_fd = None
            raise

    def _save(self):
        pending = self.directory / "state.json.tmp"
        pending.write_text(json.dumps(self.state))
        pending.replace(self.directory / "state.json")

    def set_source(self, source: Path):
        if source.is_symlink():
            raise RuntimeError("refusing a symlink source")
        rel = source.relative_to(self.repo).as_posix()
        head = subprocess.run(
            ["git", "cat-file", "blob", f"HEAD:{rel}"],
            cwd=self.repo,
            capture_output=True,
        )
        if head.returncode:
            raise RuntimeError("source is not tracked at HEAD")
        original = source.read_bytes()
        if original != head.stdout:
            raise RuntimeError("source bytes do not match committed HEAD")
        if source.stat().st_dev != self.directory.stat().st_dev:
            raise RuntimeError("source and recovery copy are on different filesystems")
        self.source = source
        pending = self.directory / "source.original.tmp"
        pending.write_bytes(original)
        pending.replace(self.backup)
        self.state.update(
            source=rel,
            backup=self.backup.name,
            mutated_sha256=hashlib.sha256(original).hexdigest(),
            mode=source.stat().st_mode & 0o777,
            child_pid=None,
        )
        self._save()

    def set_mutation(self, data: bytes):
        self.state["mutated_sha256"] = hashlib.sha256(data).hexdigest()
        self._save()

    def write_source(self, data: bytes):
        if self.source.is_symlink():
            raise RuntimeError("source became a symlink during rule-check")
        fd, temp_name = tempfile.mkstemp(prefix="rule-check-", dir=self.directory)
        temp = Path(temp_name)
        try:
            with os.fdopen(fd, "wb") as out:
                out.write(data)
                out.flush()
                os.fsync(out.fileno())
            os.chmod(temp, int(self.state["mode"]))
            os.replace(temp, self.source)
        finally:
            try:
                temp.unlink()
            except FileNotFoundError:
                pass

    def set_child(self, pid: int | None):
        self.state["child_pid"] = pid
        self._save()

    def restore(self):
        if self.active and self.state.get("source"):
            original = self.backup.read_bytes()
            current = self.source.read_bytes()
            allowed = {
                hashlib.sha256(original).hexdigest(),
                self.state.get("mutated_sha256"),
            }
            if hashlib.sha256(current).hexdigest() not in allowed:
                raise RuntimeError(
                    "source changed outside rule-check; refusing to overwrite it"
                )
            self.write_source(original)
            self.state.pop("source", None)
            self.state.pop("mutated_sha256", None)
            self.state["child_pid"] = None
            self._save()

    def release(self):
        if self.active:
            if self.state.get("source"):
                self.restore()
            _clean_recovery_files(self.directory)
            fcntl.flock(self.lock_fd, fcntl.LOCK_UN)
            os.close(self.lock_fd)
            self.lock_fd = None
            self.active = False


def _lock_directory(repo: Path) -> Path:
    result = _git(repo, "rev-parse", "--git-path", "rule-check").stdout.strip()
    path = Path(result)
    return path if path.is_absolute() else (repo / path).resolve()


def _run_group(command: list[str], cwd: Path, timeout: float, env=None, lock=None):
    blocked = None
    if hasattr(signal, "pthread_sigmask"):
        blocked = signal.pthread_sigmask(
            signal.SIG_BLOCK, {signal.SIGINT, signal.SIGTERM}
        )
    proc = None
    registered = False
    read_fd, write_fd = os.pipe()
    try:
        proc = subprocess.Popen(
            [sys.executable, "-c", _CHILD_GATE, str(read_fd), *command],
            cwd=cwd,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            start_new_session=True,
            pass_fds=(read_fd,),
        )
        os.close(read_fd)
        read_fd = -1
        if lock:
            lock.set_child(proc.pid)
            registered = True
        os.write(write_fd, b"G")
        os.close(write_fd)
        write_fd = -1
        if blocked is not None:
            signal.pthread_sigmask(signal.SIG_SETMASK, blocked)
            blocked = None
        output, _ = proc.communicate(timeout=timeout)
        return (
            "PASS"
            if proc.returncode == 0
            else "FAIL"
            if proc.returncode == 1
            else "ERROR",
            output,
            "",
        )
    except subprocess.TimeoutExpired:
        return "NOT RUN", "", "timeout"
    finally:
        try:
            if proc is not None:
                # Kill the owned group even if its leader exited: descendants can
                # outlive it while retaining stdout/stderr pipes.
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                proc.communicate()
        finally:
            for fd in (read_fd, write_fd):
                if fd >= 0:
                    os.close(fd)
            if lock and registered:
                lock.set_child(None)
            if blocked is not None:
                signal.pthread_sigmask(signal.SIG_SETMASK, blocked)


_CHILD_GATE = """
import os, signal, sys
gate = int(sys.argv[1])
command = sys.argv[2:]
try:
    proceed = os.read(gate, 1)
finally:
    os.close(gate)
if proceed != b'G':
    raise SystemExit(0)
signal.pthread_sigmask(signal.SIG_UNBLOCK, {signal.SIGINT, signal.SIGTERM})
os.execvpe(command[0], command, os.environ)
"""


def _mapped_targets(repo: Path, path: str):
    runner, tests = tests_for(repo, path)
    return runner, [
        t
        for t in tests
        if (
            repo
            / ("pypsa-gui/backend" if runner == "pytest" else "pypsa-gui/frontend")
            / t
        ).is_file()
    ]


def _run_tests(repo: Path, runner: str, tests: list[str], timeout: float, lock=None):
    if runner == "pytest":
        backend = repo / "pypsa-gui/backend"
        env = dict(os.environ)
        env["PYTHONPATH"] = os.pathsep.join([str(repo), str(backend)])
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["PYTHONPYCACHEPREFIX"] = tempfile.mkdtemp(prefix="rule-check-pyc-")
        try:
            candidate = test_python()
            python = (
                candidate
                if os.path.isfile(candidate) and os.access(candidate, os.X_OK)
                else sys.executable
            )
            cmd = [python, "-m", "pytest", "-x", "-q", "-p", "no:cacheprovider", *tests]
            return _run_group(cmd, backend, timeout, env, lock)
        finally:
            shutil.rmtree(env["PYTHONPYCACHEPREFIX"], ignore_errors=True)
    if runner == "vitest":
        fd, report_name = tempfile.mkstemp(prefix="rule-check-vitest-", suffix=".json")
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
                report_name,
                *tests,
            ]
            status, output, detail = _run_group(
                cmd, repo / "pypsa-gui/frontend", timeout, lock=lock
            )
            if status == "FAIL":
                try:
                    report = json.loads(Path(report_name).read_text())
                    failed = [
                        assertion
                        for result in report.get("testResults", [])
                        for assertion in result.get("assertionResults", [])
                        if assertion.get("status") == "failed"
                    ]
                except (OSError, ValueError):
                    failed = []
                if failed:
                    first = failed[0]
                    names = [*first.get("ancestorTitles", []), first.get("title", "")]
                    return status, output, " > ".join(name for name in names if name)
                return "ERROR", output, "Vitest did not report a failed test case"
            return status, output, detail
        finally:
            try:
                Path(report_name).unlink()
            except FileNotFoundError:
                pass
    return "NOT RUN", "", "no mapped test runner"


def _git(repo: Path, *args, check=True):
    return subprocess.run(
        ["git", *args], cwd=repo, capture_output=True, text=True, check=check
    )


def changed_files(repo: Path, base: str) -> list[str]:
    merge = _git(repo, "merge-base", base, "HEAD").stdout.strip()
    result = subprocess.run(
        ["git", "diff", "--name-only", "-z", "--diff-filter=ACMRT", merge, "HEAD"],
        cwd=repo,
        capture_output=True,
        check=True,
    )
    return [
        p.decode("utf-8", "surrogateescape") for p in result.stdout.split(b"\0") if p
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
    lines = set()
    for row in diff.splitlines():
        match = re.match(r"@@ -\S+ \+(\d+)(?:,(\d+))? @@", row)
        if match:
            begin, count = int(match.group(1)), int(match.group(2) or 1)
            lines.update(range(begin, begin + count))
    return lines


def _eligible(path: str) -> bool:
    p = Path(path)
    if p.suffix not in {".py", ".ts", ".tsx"} or p.name.endswith(".d.ts"):
        return False
    if p.name.endswith((".test.ts", ".test.tsx", ".spec.ts", ".spec.tsx")):
        return False
    if p.parts[:4] == ("pypsa-gui", "frontend", "src", "test"):
        return False
    return not (
        "/tests/" in f"/{path}/"
        or p.name.startswith(("test_", "_test"))
        or ".generated." in p.name
        or p.name.endswith(".generated.ts")
    )


def _node_changes(repo: Path, source: Path, lines: set[int], timeout: float):
    script = repo / "pypsa-gui/frontend/scripts/rule-sites.mjs"
    if not script.is_file():
        return None, "rule-sites.mjs missing"
    result = subprocess.run(
        ["node", str(script), str(source), json.dumps(sorted(lines))],
        cwd=repo,
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    if result.returncode:
        return None, result.stderr.strip() or "site scanner failed"
    try:
        return json.loads(result.stdout), ""
    except ValueError:
        return None, "site scanner returned malformed JSON"


def _typescript_changes(repo: Path, source: Path, lines: set[int], timeout: float):
    records, error = _node_changes(repo, source, lines, timeout)
    if records is None:
        return [], error
    text = source.read_bytes().decode("utf-8")
    out = []
    for rec in records:
        kind = rec.get("kind", "rule")
        replacement = rec["text"]
        try:
            mutated = apply_site(text, rec, replacement)
        except (KeyError, ValueError):
            continue
        start = _utf16_index(text, int(rec["start"]))
        end = _utf16_index(text, int(rec["end"]))
        out.append(
            Change(
                int(rec["line"]),
                text[start:end],
                replacement,
                mutated,
                "guard" if kind in {"guard", "guard_false"} else kind,
            )
        )
    out.sort(key=lambda c: (c.kind != "guard", c.line))
    return out, ""


def _report(change: Change, path: str, test: str, status: str):
    before = json.dumps(change.before, ensure_ascii=False)
    after = json.dumps(change.after, ensure_ascii=False)
    print(f"{status} {path}:{change.line} {before} -> {after} [{test}]", flush=True)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--base", default="origin/master")
    ap.add_argument("--minutes", type=float, default=10)
    ap.add_argument("--max", type=int, default=40)
    ap.add_argument("files", nargs="*")
    args = ap.parse_args(argv)
    repo = _root()
    if args.minutes <= 0 or args.max < 1:
        print(
            "refused: --minutes must be positive and --max at least one",
            file=sys.stderr,
        )
        return 2
    lock = SourceLock(repo, repo)
    try:

        def interrupt(signum, frame):
            raise KeyboardInterrupt

        signal.signal(signal.SIGINT, interrupt)
        signal.signal(signal.SIGTERM, interrupt)
        # Acquire the stable flock before recovery, cleanliness checks, or planning.
        lock.acquire()
        if _git(repo, "--no-optional-locks", "status", "--porcelain").stdout.strip():
            print("refused: git status --porcelain is not empty", file=sys.stderr)
            return 2
        start = time.monotonic()
        deadline = start + args.minutes * 60
        totals = defaultdict(int)
        omitted = []
        paths = [
            p for p in (args.files or changed_files(repo, args.base)) if _eligible(p)
        ]
        planned = []
        for path in paths:
            if time.monotonic() >= deadline:
                omitted.append(
                    "planning stopped at time budget; remaining paths omitted"
                )
                break
            source = repo / path
            if not source.is_file():
                omitted.append(f"{path}: deleted or missing")
                continue
            runner, tests = _mapped_targets(repo, path)
            if not tests:
                omitted.append(f"{path}: without mapped tests")
                continue
            lines = changed_lines_for(repo, path, args.base)
            if not lines:
                omitted.append(f"{path}: no changed lines")
                continue
            original = source.read_bytes()
            try:
                text = original.decode("utf-8")
            except UnicodeDecodeError:
                omitted.append(f"{path}: source is not UTF-8")
                continue
            if runner == "pytest":
                changes = python_changes(text, lines)
            elif runner == "vitest":
                try:
                    changes, err = _typescript_changes(
                        repo, source, lines, max(0.1, deadline - time.monotonic())
                    )
                except subprocess.TimeoutExpired:
                    changes, err = [], "site scan timed out"
                if err:
                    omitted.append(f"{path}: {err}")
                    continue
            else:
                omitted.append(f"{path}: no mapped runner")
                continue
            if not changes:
                omitted.append(
                    f"{path}: changed lines without mutation: {','.join(map(str, sorted(lines)))}"
                )
                continue
            covered = {change.line for change in changes}
            missing = sorted(lines - covered)
            if missing:
                omitted.append(
                    f"{path}: changed lines without mutation: {','.join(map(str, missing))}"
                )
            planned.append((path, source, original, runner, tests, changes))
        all_changes = [
            (p, s, raw, runner, tests, c)
            for p, s, raw, runner, tests, cs in planned
            for c in cs
        ]
        guard_changes = [item for item in all_changes if item[-1].kind == "guard"]
        rest = defaultdict(deque)
        for item in all_changes:
            if item[-1].kind != "guard":
                rest[(item[0], item[-1].line)].append(item)
        fair = sorted(guard_changes, key=lambda item: (item[0], item[-1].line))
        while any(rest.values()):
            for key in sorted(rest):
                if rest[key]:
                    fair.append(rest[key].popleft())
        all_changes = fair
        if len(all_changes) > args.max:
            omitted.append(f"{len(all_changes) - args.max} changes left out by cap")
            all_changes = all_changes[: args.max]
        # Baseline once for each mapped file. A red target marks just that file
        # NOT RUN; independent files still receive their own baseline.
        baseline: dict[str, str] = {}
        selected_paths = {item[0] for item in all_changes}
        for path, source, original, runner, tests, _ in planned:
            if path not in selected_paths:
                continue
            if time.monotonic() >= deadline:
                baseline[path] = "NOT RUN"
                omitted.append(f"{path}: baseline left out by time budget")
                continue
            lock.set_source(source)
            status, output, detail = _run_tests(
                repo, runner, tests, max(0.1, deadline - time.monotonic()), lock
            )
            lock.restore()
            if status == "PASS":
                baseline[path] = "PASS"
            else:
                baseline[path] = status
                omitted.append(
                    f"{path}: baseline {status}; mutations not run; "
                    f"{detail or output.strip()[:240]}"
                )
        for index, (path, source, original, runner, tests, change) in enumerate(
            all_changes
        ):
            if baseline.get(path) != "PASS":
                continue
            if time.monotonic() >= deadline:
                omitted.append(
                    f"{len(all_changes) - index} changes left out by time budget"
                )
                break
            lock.set_source(source)
            try:
                data = change.source.encode("utf-8")
                lock.set_mutation(data)
                lock.write_source(data)
                status, output, detail = _run_tests(
                    repo, runner, tests, max(0.1, deadline - time.monotonic()), lock
                )
                failed_test = next(
                    (
                        line.partition(" ")[2]
                        for line in output.splitlines()
                        if line.startswith("FAILED ")
                    ),
                    None,
                )
                is_failed_test = (
                    bool(failed_test) if runner == "pytest" else bool(detail)
                )
                if status == "FAIL" and is_failed_test:
                    test = failed_test or detail or tests[0]
                    totals["noticed"] += 1
                    _report(change, path, test, "NOTICED")
                elif status == "PASS":
                    totals["survived"] += 1
                    _report(change, path, tests[0], "SURVIVED")
                else:
                    totals["not_run"] += 1
                    reason = detail or (
                        "test collection/load failure"
                        if status == "ERROR" or status == "FAIL"
                        else status
                    )
                    print(f"NOT RUN {path}:{change.line} {reason}", flush=True)
                totals["run"] += 1
            finally:
                lock.restore()
        print(
            f"Counts: noticed={totals['noticed']} survived={totals['survived']} "
            f"not_run={totals['not_run']} run={totals['run']}"
        )
        print("Left out:")
        for item in omitted:
            print(f"- {item}")
        return 1 if totals["survived"] or omitted or totals["not_run"] else 0
    except KeyboardInterrupt:
        print("NOT RUN interrupted; source restored", flush=True)
        return 1
    except (OSError, RuntimeError, subprocess.SubprocessError, ValueError) as exc:
        print(f"refused/error: {exc}", file=sys.stderr)
        return 2
    finally:
        lock.release()


if __name__ == "__main__":
    raise SystemExit(main())
