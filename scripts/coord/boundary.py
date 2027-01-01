#!/usr/bin/env python3
# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""
Say whether the change between two commits is at a trust boundary (SECURITY-ASK-1).

``gate_files.py`` asks for a SECURITY verdict when it is, so ``premerge.sh`` and
``gates.py`` do. The rule finds places, by path and by the words on added and removed
lines, not the way data flows: a change elsewhere can still matter, so ask Security by
hand too (for example when a number a user sets decides the length of a loop or array).

Where the change cannot be read (binary, not UTF-8, a link, a changed mode) it asks; a
git that cannot answer raises. A new file also asks when it has a server route, takes
an upload, handles keys or environment secrets, or deletes files (NEW). Comments and docstrings alone do not ask, except in the
assistant's code, which reads them.
"""

import ast
import re
import subprocess

BACKEND = "pypsa-gui/backend/"
CODE = f"(?:{BACKEND}|gridspine/)"
# A reason, and the paths it names.
PATHS = {
    "web route or model": rf"{BACKEND}(routers|models|db|alembic)/"
    rf"|{BACKEND}(main|deps|settings|security|app_paths|mcp_stdio|static_gate|local_\w+)\.py$"
    r"|pypsa-gui/desktop/|pypsa-gui/frontend/(src/(api|auth)/|index\.html$|vite\.)",
    "access, keys or network": rf"{BACKEND}services/(\w+/)*(\w*(acl|tenancy|sandbox|egress)\w*"
    r"|\w*project_write\w*|project_registry|safe_names|\w*middleware\w*|live_fetch\w*"
    r"|llm_(provider|config)|storage_paths|fs_permission)\.py$"
    r"|pypsa-gui/.*(auth|secret|password|token|credential|security|permission)",
    "import or file reading": r"gridspine/ingest/"
    rf"|{BACKEND}.*(import|upload|bundle|archive|netcdf|/io\b|_io\b)",
    "stored data of a project or run": rf"{BACKEND}services/(.*/)?(eh_review|project_contents"
    r"|campus_electrical_service|solve_queue|job_\w+|\w+_runner|\w*_store|store|record"
    r"|\w+_records?|\w*persist\w*)\.py$"
    rf"|{BACKEND}services/reports/evidence\.py$",
    "writes a file for others": rf"gridspine/handoff/|{CODE}.*(workbook|docx|excel|csv|pack)[^/]*(/|\.py$)",
    "dependencies or install": r"(.*/)?(pixi\.(lock|toml)|package(-lock)?\.json|requirements[^/]*"
    r"|Dockerfile[^/]*|docker-compose[^/]*|install[^/]*\.(sh|ps1|py))$",
    "assistant tool or prompt": rf"{BACKEND}(harness|chat)/(?!(.*/)?(docs/|README))"
    rf"|{BACKEND}.*prompt",
}
# A reason, and the words that name it on an added or removed line of code.
WORDS = {
    "starts a process": r"subprocess|os\.(system|popen|exec|spawn)|\bpopen\(|child_process"
    r"|processpoolexecutor|multiprocessing|shell=true",
    "reads or writes a file": r"(?<![.\w])open\(|\.(read|write)_(text|bytes)\(|zipfile|tarfile"
    r"|extractall|shutil\.|pickle|yaml\.|json\.load\(|import_from_|load_workbook"
    r"|read_(csv|excel|json|netcdf)\(|resolve\(|is_relative_to",
    "a password or key": r"password|secret|api_?key|(private|access)_key|hmac|cookie"
    r"|authorization|(?<![a-z])token(?!s?_(used|count))",
    "access rights": r"permission|\broles?\b|owner|member|depends\(",
    "network": r"\b(requests|httpx|urllib|socket)\b|fetch\(|verify=false|websocket"
    r"|eventsource|postmessage|localstorage",
    "text shown as markup or link": r"innerhtml|srcdoc|iframe|href=|window\.open"
    r"|createobjecturl|markdown|saniti[sz]|escape",
    "runs text": r"(?<![.\w])(eval|exec)\(|new function|importlib|execute\(|(?<![.\w])text\(",
    "stored or imported data": r"\.meta\b|input_stamp|stamp\.get\(|results_state|eh_study_record",
}
# A reason, and what names it in a file the change adds.
NEW = {
    "a new file with a server route": r"APIRouter|\b(app|router|api)\.(get|post|put|patch"
    r"|delete|head|options|websocket|route|api_route|all|use)\(|add_(api_)?(websocket_)?route",
    "a new file that takes an upload": r"UploadFile|\b(File|Form)\(|multipart|FormData"
    r"|request\.(files|stream\(|form\()|type=[\"'{]*file\b",
    "a new file that handles keys or environment secrets": r"\benviron(b)?\b|getenvb?\b"
    r"|keyring|dotenv|app_secrets|process\.env\b|import\.meta\.env\b|\$env:",
    "a new file that deletes files": r"\.unlink\(|\bunlink(Sync)?\(|rmtree|\.rmdir\("
    r"|\brm(dir)?Sync\b|\bos\.(remove|rmdir|removedirs|unlink)\b|\bfrom os import\b.*"
    r"\b(remove|unlink|rmdir)\b|\bfs(\.promises)?\.rm(dir)?\b|Remove-Item"
    r"|(?m:(^|[;&|]|\bxargs)[ \t]*rm[ \t])|-delete\b",
}
NEW = {why: re.compile(rx) for why, rx in NEW.items()}
PATHS = {why: re.compile(rx, re.IGNORECASE) for why, rx in PATHS.items()}
WORDS = {why: re.compile(rx, re.IGNORECASE) for why, rx in WORDS.items()}
SCRIPT = re.compile(r".*\.(py|tsx?|jsx?|mjs|cjs|sh|ps1|html?)", re.DOTALL)
# A file that names a dependency for access, wherever it lives.
ACCESS_DEP = re.compile(r"^\w+Dep\s*(:[^=\n]*)?=\s*Annotated", re.MULTILINE)
PLAIN = ("000000", "100644")  # git's modes of an absent and of an ordinary file
# Nothing a person's git settings can change, run from any folder.
DIFF = ("--no-renames", "--no-color", "--no-relative", "--no-ext-diff")


def git(*args):
    return subprocess.run(["git", *args], check=True, capture_output=True).stdout


def blob(commit, path):
    """The file at ``commit``, empty when it is not there."""
    if not git("ls-tree", "--full-tree", commit, "--", f":(literal){path}"):
        return b""
    return git("cat-file", "blob", f"{commit}:{path}")


def changed_lines(old, new, path):
    out = git(
        "diff",
        *DIFF,
        "--no-textconv",
        "--text",
        "-U0",
        old,
        new,
        "--",
        f":(top,literal){path}",
    ).decode()
    lines, inside = [], False
    for line in out.split("\n"):
        if line.startswith("@@"):
            inside = True
        elif line.startswith("diff --git "):
            inside = False
        elif inside and line[:1] in ("+", "-"):
            lines.append(line[1:])
    return lines


def without_docstrings(source):
    tree = ast.parse(source)
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if isinstance(body, list) and body and isinstance(body[0], ast.Expr):
            if isinstance(getattr(body[0].value, "value", None), str):
                del body[0]
    return ast.dump(tree)


def only_comments(path, before, after):
    """Whether a Python file the assistant does not read changed in words alone."""
    if not path.endswith(".py") or path.startswith(
        (f"{BACKEND}harness/", f"{BACKEND}chat/")
    ):
        return False
    try:
        return bool(before and after) and without_docstrings(
            before
        ) == without_docstrings(after)
    except (SyntaxError, ValueError, RecursionError):
        return False


def reason(old, new, path, modes):
    """Why the change of one file is at a boundary, or None."""
    named = next((why for why, rx in PATHS.items() if rx.match(path)), None)
    if not set(modes) <= set(PLAIN):
        return "a link, an executable or a changed mode"
    before, after = blob(old, path), blob(new, path)
    if b"\0" in before or b"\0" in after:
        return named or "a binary file"
    try:
        before, after = before.decode(), after.decode()
    except UnicodeDecodeError:
        return named or "not readable as UTF-8"
    if only_comments(path, before, after):
        return None
    if named:
        return named
    if not SCRIPT.fullmatch(path):
        return None
    if modes[0] == "000000":
        why = next((why for why, rx in NEW.items() if rx.search(after)), None)
        if why:
            return why
    if ACCESS_DEP.search(before) or ACCESS_DEP.search(after):
        return "defines an access dependency"
    lines = changed_lines(old, new, path)
    return next((why for why, rx in WORDS.items() if any(map(rx.search, lines))), None)


def asks(old, new, asking=lambda path: True):
    """
    ``(file, why)`` for the first changed file at a boundary, or None.

    ``asking`` says which paths can ask at all: ``gate_files.asks_security``.
    """
    options = ("-z", "--raw", "--ignore-submodules=none", "--no-abbrev")
    fields = git("diff", *DIFF, *options, old, new).decode(errors="surrogateescape")
    fields = fields.split("\0")
    for meta, path in zip(fields[:-1:2], fields[1::2], strict=True):
        if not asking(path):
            continue
        why = reason(old, new, path, meta.lstrip(":").split()[:2])
        if why:
            return path if path.isprintable() else repr(path), why
    return None
