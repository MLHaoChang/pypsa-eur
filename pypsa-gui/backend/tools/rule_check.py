"""Run mapped tests against small mutations of changed Python and TypeScript rules.

This is an opt-in local check, not a CI gate.  It edits only one source file at a
time and keeps the clean bytes under the worktree's private git directory so a
normal interruption can always restore them.
"""

from __future__ import annotations

import argparse
import ast
import json
import hashlib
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
from typing import Iterable


def _root() -> Path:
    result = subprocess.run(["git", "rev-parse", "--show-toplevel"], check=True,
                            capture_output=True, text=True)
    return Path(result.stdout.strip()).resolve()


TOOL_REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(TOOL_REPO))
from scripts.coord.mutants import changed_lines, mutants, test_python  # noqa: E402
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
    return (starts[node.lineno - 1] + node.col_offset,
            starts[node.end_lineno - 1] + node.end_col_offset)


def python_changes(source: str, lines: set[int]) -> list[Change]:
    """Yield distinct existing AST mutants plus arithmetic operator swaps."""
    result: list[Change] = []
    for line, before, after, mutated in mutants(source, lines):
        kind = "guard" if before.startswith("if ") and after.startswith("if False") else "rule"
        result.append(Change(line, before, after, mutated, kind))
    raw = source.encode("utf-8")
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return result
    swaps = {
        ast.Add: ast.Sub, ast.Sub: ast.Add,
        ast.Mult: ast.Div, ast.Div: ast.Mult,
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
        mutated = (raw[:start] + replacement.encode("utf-8") + raw[end:]).decode("utf-8")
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


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def recover_stale(repo: Path) -> bool:
    """Restore an interrupted prior run; a live owner keeps the lock exclusive."""
    state_dir = _lock_directory(repo)
    state_file = state_dir / "state.json"
    if not state_dir.exists():
        return False
    try:
        state = json.loads(state_file.read_text())
    except (OSError, ValueError):
        raise RuntimeError("rule-check lock exists without recoverable state")
    if _pid_alive(int(state.get("pid", -1))):
        raise RuntimeError("another rule-check run owns this worktree")
    child_pid = int(state.get("child_pid", -1))
    if child_pid > 0:
        try:
            os.killpg(child_pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    if state.get("source"):
        source = repo / state["source"]
        backup = state_dir / state["backup"]
        if backup.exists() and source.exists():
            original = backup.read_bytes()
            head = subprocess.run(["git", "cat-file", "blob", f"HEAD:{state['source']}"],
                                  cwd=repo, capture_output=True)
            if head.returncode or head.stdout != original:
                raise RuntimeError("stale backup does not match tracked HEAD; refusing recovery")
            current = source.read_bytes()
            allowed = {hashlib.sha256(original).hexdigest(), state.get("mutated_sha256")}
            if hashlib.sha256(current).hexdigest() not in allowed:
                raise RuntimeError("source changed outside rule-check; refusing recovery")
            source.write_bytes(original)
    shutil.rmtree(state_dir)
    return True


class SourceLock:
    def __init__(self, repo: Path, source: Path):
        self.repo, self.source = repo, source
        self.directory = _lock_directory(repo)
        self.backup = self.directory / "source.original"
        self.active = False
        self.state = {"pid": os.getpid(), "child_pid": None}

    def acquire(self):
        self.directory.parent.mkdir(parents=True, exist_ok=True)
        try:
            self.directory.mkdir()
        except FileExistsError:
            recover_stale(self.repo)
            self.directory.mkdir()
        self._save()
        self.active = True

    def _save(self):
        pending = self.directory / "state.json.tmp"
        pending.write_text(json.dumps(self.state))
        pending.replace(self.directory / "state.json")

    def set_source(self, source: Path):
        self.source = source
        original = source.read_bytes()
        pending = self.directory / "source.original.tmp"
        pending.write_bytes(original)
        pending.replace(self.backup)
        self.state.update(source=source.relative_to(self.repo).as_posix(),
                          backup=self.backup.name,
                          mutated_sha256=hashlib.sha256(original).hexdigest(),
                          child_pid=None)
        self._save()

    def set_mutation(self, data: bytes):
        self.state["mutated_sha256"] = hashlib.sha256(data).hexdigest()
        self._save()

    def set_child(self, pid: int | None):
        self.state["child_pid"] = pid
        self._save()

    def restore(self):
        if self.active and self.state.get("source"):
            original = self.backup.read_bytes()
            current = self.source.read_bytes()
            allowed = {hashlib.sha256(original).hexdigest(), self.state.get("mutated_sha256")}
            if hashlib.sha256(current).hexdigest() not in allowed:
                raise RuntimeError("source changed outside rule-check; refusing to overwrite it")
            self.source.write_bytes(original)
            self.state.pop("source", None)
            self.state.pop("mutated_sha256", None)
            self.state["child_pid"] = None
            self._save()

    def release(self):
        if self.active:
            if self.state.get("source"):
                self.restore()
            shutil.rmtree(self.directory, ignore_errors=True)
            self.active = False


def _lock_directory(repo: Path) -> Path:
    result = _git(repo, "rev-parse", "--git-path", "rule-check").stdout.strip()
    path = Path(result)
    return path if path.is_absolute() else (repo / path).resolve()


def _run_group(command: list[str], cwd: Path, timeout: float, env=None, lock=None):
    proc = subprocess.Popen(command, cwd=cwd, env=env, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, start_new_session=True)
    if lock:
        lock.set_child(proc.pid)
    try:
        output, _ = proc.communicate(timeout=timeout)
        return ("PASS" if proc.returncode == 0 else "FAIL" if proc.returncode == 1 else "ERROR",
                output, "")
    except subprocess.TimeoutExpired:
        return "NOT RUN", "", "timeout"
    finally:
        if proc.poll() is None:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.communicate()
        if lock:
            lock.set_child(None)


def _mapped_targets(repo: Path, path: str):
    runner, tests = tests_for(repo, path)
    return runner, [t for t in tests if (repo / ("pypsa-gui/backend" if runner == "pytest"
                   else "pypsa-gui/frontend") / t).is_file()]


def _run_tests(repo: Path, runner: str, tests: list[str], timeout: float, lock=None):
    if runner == "pytest":
        backend = repo / "pypsa-gui/backend"
        env = dict(os.environ)
        env["PYTHONPATH"] = os.pathsep.join([str(repo), str(backend)])
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["PYTHONPYCACHEPREFIX"] = tempfile.mkdtemp(prefix="rule-check-pyc-")
        try:
            cmd = [test_python(), "-m", "pytest", "-x", "-q", "-p", "no:cacheprovider", *tests]
            return _run_group(cmd, backend, timeout, env, lock)
        finally:
            shutil.rmtree(env["PYTHONPYCACHEPREFIX"], ignore_errors=True)
    if runner == "vitest":
        cmd = ["node", "./node_modules/vitest/vitest.mjs", "run", "--related", *tests]
        return _run_group(cmd, repo / "pypsa-gui/frontend", timeout, lock=lock)
    return "NOT RUN", "", "no mapped test runner"


def _git(repo: Path, *args, check=True):
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True,
                          check=check)


def changed_files(repo: Path, base: str) -> list[str]:
    merge = _git(repo, "merge-base", base, "HEAD").stdout.strip()
    result = _git(repo, "diff", "--name-only", "--diff-filter=ACMRT", merge, "HEAD")
    return [p for p in result.stdout.splitlines() if _eligible(p)]


def _eligible(path: str) -> bool:
    p = Path(path)
    if p.suffix not in {".py", ".ts", ".tsx"} or p.name.endswith(".d.ts"):
        return False
    return not ("/tests/" in f"/{path}/" or p.name.startswith(("test_", "_test"))
                or ".generated." in p.name or p.name.endswith(".generated.ts"))


def _node_changes(repo: Path, source: Path, lines: set[int], timeout: float):
    script = repo / "pypsa-gui/frontend/scripts/rule-sites.mjs"
    if not script.is_file():
        return None, "rule-sites.mjs missing"
    result = subprocess.run(["node", str(script), str(source), json.dumps(sorted(lines))],
                            cwd=repo, capture_output=True, text=True, timeout=timeout)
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
    text = source.read_text(encoding="utf-8")
    out = []
    for rec in records:
        kind = rec.get("kind", "rule")
        replacements = {"guard": "if (false)", "guard_false": "if (false)"}
        replacement = rec.get("text") or rec.get("replacement") or replacements.get(kind)
        if replacement is None:
            # The scanner owns mutation spelling where it emits it; this fallback
            # supports the simple canonical kinds in the accepted interface.
            replacement = rec.get("after")
        if replacement is None:
            continue
        try:
            mutated = apply_site(text, rec, replacement)
        except (KeyError, ValueError):
            continue
        start = _utf16_index(text, int(rec["start"]))
        end = _utf16_index(text, int(rec["end"]))
        out.append(Change(int(rec["line"]), text[start:end], replacement,
                          mutated, "guard" if kind in {"guard", "guard_false"} else kind))
    out.sort(key=lambda c: (c.kind != "guard", c.line))
    return out, ""


def _report(change: Change, path: str, test: str, status: str):
    print(f"{status} {path}:{change.line} {change.before} -> {change.after} [{test}]", flush=True)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--base", default="origin/master")
    ap.add_argument("--minutes", type=float, default=10)
    ap.add_argument("--max", type=int, default=40)
    ap.add_argument("files", nargs="*")
    args = ap.parse_args(argv)
    repo = _root()
    if args.minutes <= 0 or args.max < 1:
        print("refused: --minutes must be positive and --max at least one", file=sys.stderr)
        return 2
    lock = SourceLock(repo, repo)
    try:
        def interrupt(signum, frame):
            raise KeyboardInterrupt
        signal.signal(signal.SIGINT, interrupt)
        signal.signal(signal.SIGTERM, interrupt)
        # Recover a stale crash before checking cleanliness: the interrupted file
        # may be the only dirty path. Then hold one worktree-wide lock throughout.
        recover_stale(repo)
        lock.acquire()
        if _git(repo, "status", "--porcelain").stdout.strip():
            print("refused: git status --porcelain is not empty", file=sys.stderr)
            return 2
        start = time.monotonic()
        deadline = start + args.minutes * 60
        totals = defaultdict(int)
        omitted = []
        paths = [p for p in (args.files or changed_files(repo, args.base)) if _eligible(p)]
        planned = []
        for path in paths:
            if time.monotonic() >= deadline:
                omitted.append(f"planning stopped at time budget; remaining paths omitted")
                break
            source = repo / path
            if not source.is_file():
                omitted.append(f"{path}: deleted or missing")
                continue
            runner, tests = _mapped_targets(repo, path)
            if not tests:
                omitted.append(f"{path}: without mapped tests")
                continue
            merge = _git(repo, "merge-base", args.base, "HEAD").stdout.strip()
            diff = _git(repo, "diff", "-U0", "--no-color", merge, "--", path).stdout
            lines = set()
            for row in diff.splitlines():
                match = re.match(r"@@ -\S+ \+(\d+)(?:,(\d+))? @@", row)
                if match:
                    begin, count = int(match.group(1)), int(match.group(2) or 1)
                    lines.update(range(begin, begin + count))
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
                    changes, err = _typescript_changes(repo, source, lines,
                                                       max(.1, deadline - time.monotonic()))
                except subprocess.TimeoutExpired:
                    changes, err = [], "site scan timed out"
                if err:
                    omitted.append(f"{path}: {err}")
                    continue
            else:
                omitted.append(f"{path}: no mapped runner")
                continue
            if not changes:
                omitted.append(f"{path}: changed lines without mutation")
                continue
            planned.append((path, source, original, runner, tests, changes))
        all_changes = [(p, s, raw, runner, tests, c)
                       for p, s, raw, runner, tests, cs in planned for c in cs]
        if len(all_changes) > args.max:
            omitted.append(f"{len(all_changes) - args.max} changes left out by cap")
            all_changes = all_changes[:args.max]
        # Baseline once for each mapped file. A red target marks just that file
        # NOT RUN; independent files still receive their own baseline.
        baseline: dict[str, str] = {}
        for path, source, original, runner, tests, _ in planned:
            if time.monotonic() >= deadline:
                baseline[path] = "NOT RUN"
                continue
            lock.set_source(source)
            status, output, detail = _run_tests(repo, runner, tests,
                                                max(.1, deadline - time.monotonic()), lock)
            lock.restore()
            if status == "PASS":
                baseline[path] = "PASS"
            else:
                baseline[path] = status
                omitted.append(f"{path}: baseline {status}; mutations not run")
        for index, (path, source, original, runner, tests, change) in enumerate(all_changes):
            if baseline.get(path) != "PASS":
                continue
            if time.monotonic() >= deadline:
                omitted.append(f"{len(all_changes) - index} changes left out by time budget")
                break
            lock.set_source(source)
            try:
                data = change.source.encode("utf-8")
                lock.set_mutation(data)
                source.write_bytes(data)
                status, output, detail = _run_tests(repo, runner, tests,
                                                    max(.1, deadline - time.monotonic()), lock)
                if status == "FAIL":
                    test = next((line.partition(" ")[2] for line in output.splitlines()
                                 if line.startswith("FAILED ")), tests[0])
                    totals["noticed"] += 1
                    _report(change, path, test, "NOTICED")
                elif status == "PASS":
                    totals["survived"] += 1
                    _report(change, path, tests[0], "SURVIVED")
                else:
                    totals["not_run"] += 1
                    print(f"NOT RUN {path}:{change.line} {detail or status}", flush=True)
                totals["run"] += 1
            finally:
                lock.restore()
        print(f"Counts: noticed={totals['noticed']} survived={totals['survived']} "
              f"not_run={totals['not_run']} run={totals['run']}")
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
