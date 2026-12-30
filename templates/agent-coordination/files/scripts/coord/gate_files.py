#!/usr/bin/env python3
# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""
Say which reviews the files changed between two commits need.

    python3 scripts/coord/gate_files.py <from> <to>

Prints "<reviewer><TAB><a file that asks for it>", and "GATE<TAB><file>" for the first
gate file. premerge.sh asks for these reviews and gates.py shows them.

Every file needs GK and a SECOND PASS, and a screen UX as well, with two exceptions. A
test file or pixi.lock needs GK alone, also when nothing else changes (owner decision
TEST-REVIEW-1). A note, which is a text or image file under docs/, doc/ or .scratch/ or a
.md file in the root, needs no review. An executable or a link is no note, and neither is
what agents work by: docs/agents/ and the files in FILES and NAME.

Gate files are the workflows, the coordination scripts, the agent settings, hooks and
instructions, the template copies of all these, and what could make a test run pass
without running the tests. A lock file is one when its packages come from other places
than before. A change at a trust boundary needs a SECURITY verdict as well (``boundary.py``, owner
decision SECURITY-ASK-1); it may be "SECURITY OK @<sha>: no review needed", which only
Security writes, and it carries like any OK.

A PR that changes a gate file needs a SECURITY OK too, and both that
and the GK OK on its exact head (owner decision GATE-FILES-1). A deleted file counts, and
a renamed one counts under both names.
"""

import json
import re
import subprocess
import sys
import tomllib
from pathlib import Path, PurePosixPath

sys.path.append(str(Path(__file__).resolve().parent))  # also under python3 -I
import boundary  # noqa: E402

TEMPLATE = "templates/agent-coordination/files/"  # its dot-github/ is a .github/
SKILLS = ".claude/skills/"  # of .claude/, only these two skills are gate files:
PREFIXES = (
    ".github/",
    f"{SKILLS}coordinator/",
    f"{SKILLS}steward/",
    "scripts/coord/",
    # The browser journeys CI runs.
    "pypsa-gui/frontend/scripts/smoke-",
    "pypsa-gui/frontend/scripts/template-journeys",
)
TESTS = "pypsa-gui/backend/tests"
FILES = (
    ".mcp.json",
    ".pixi/config.toml",
    f"{TESTS}/run_qa_drivers.py",
    # What the conftest.py files load, before any test runs.
    f"{TESTS}/__init__.py",
    f"{TESTS}/_shard.py",
    f"{TESTS}/_source_watch.py",
    f"{TESTS}/netcdf_guard.py",
    f"{TESTS}/assurance_acceptance/__init__.py",
    f"{TESTS}/assurance_acceptance/support.py",
    "pypsa-gui/backend/tools/check_shards.py",
    "pypsa-gui/backend/tools/run_pilot_evaluation.py",
)
# In any folder: what decides which tests run or what they load, and what agents work by.
NAME = re.compile(
    r"\.gitattributes|\.?pytest\.(ini|toml)|tox\.ini|setup\.cfg|conftest\.py"
    r"|(vite|vitest)\.(config|setup|workspace)\.\w+|tsconfig(\.\w+)?\.json|\.npmrc"
    r"|(site|user)customize\.py|.*\.pth|AGENTS\.md|CLAUDE(\.local)?\.md"
)
# The folders the test runs collect from, and no other of the same name.
TEST = re.compile(rf"({TESTS}|tests?)/|pypsa-gui/frontend/.*\.test\.tsx?$", re.DOTALL)
SCREEN = re.compile(r"pypsa-gui/frontend/src/(?!test/)")
NOTE = re.compile(
    r"(docs?|\.scratch)/.*\.(md|rst|txt|png|jpe?g|gif|webp|svg|license)|[^/]*\.md",
    re.DOTALL,
)
AGENT_NOTES = "docs/agents/"
LOCK = "pixi.lock"
NPM_LOCK = "package-lock.json"
PLAIN = ("000000", "100644")  # git's modes of an absent and of an ordinary file


def is_test(path):
    """A test file, or the lock file that decides which versions the tests run with."""
    return path == LOCK or bool(TEST.match(path))


def is_code(path):
    """Everything that is no test and no note."""
    note = NOTE.fullmatch(path) and not path.startswith(AGENT_NOTES)
    return not is_test(path) and (not note or is_gate_file(path))


def is_gate_file(path):
    if path.startswith(TEMPLATE):
        path = re.sub(r"^dot-", ".", path.removeprefix(TEMPLATE))
    if path.startswith(".claude/") and not path.startswith(SKILLS):
        return True
    name = PurePosixPath(path).name
    return path.startswith(PREFIXES) or path in FILES or bool(NAME.fullmatch(name))


def is_partly_gate(path):
    """Whether only some parts of the file count: the ones ``gate_part`` reads."""
    name = PurePosixPath(path).name
    named = ("pyproject.toml", "package.json", NPM_LOCK)
    return path in ("pixi.toml", LOCK) or name in named


def asks_security(path):
    """A file that can be at a trust boundary: no test and no note, but dependency lists."""
    listed = boundary.PATHS["dependencies or install"].match(path)
    return bool(listed) or is_code(path) and not path.startswith(".scratch/")


def required(files, gate=None, odd=(), asked=None):
    """
    ``{reviewer: a file that asks for it}`` for the changed ``files``.

    ``gate`` is the first gate file, for a caller that has compared the contents, and
    ``odd`` the executables and links, which no name shows. ``asked`` is the ``(file,
    why)`` that ``boundary.asks`` found: a SECURITY verdict, with no exact head.
    """
    gate = gate or next(filter(is_gate_file, files), None)
    code = next((f for f in files if is_code(f) or f in odd and not is_test(f)), None)
    test = next(filter(is_test, files), None)
    screen = next((f for f in files if SCREEN.match(f) and is_code(f)), None)
    need = {
        "GK": gate or code or test,
        "SECOND PASS": code,
        "SECURITY": gate or asked and ", ".join(asked),
        "UX": screen,
    }
    return {who: file for who, file in need.items() if file}


def git(*args):
    return subprocess.run(
        ["git", *args], check=True, capture_output=True, text=True
    ).stdout


def pixi_gate_parts(config):
    """
    The tables of pixi.toml that decide what CI runs and where packages come from.

    Tasks are the commands CI runs; activation sets the environment they run in. An
    ordinary dependency counts only when it names its own source.
    """
    parts = {name: config.get(name, {}) for name in ("workspace", "project")}
    parts |= {"": config}
    parts |= {f"feature.{name}": t for name, t in config.get("feature", {}).items()}
    for name, part in list(parts.items()):
        for target, table in part.get("target", {}).items():
            parts[f"{name}.target.{target}"] = table
    keys = ("tasks", "activation", "channels", "channel-priority", "pypi-options")
    sources = {"git", "url", "path", "index", "channel"}
    kept = {}
    for name, part in parts.items():
        kept[name] = {key: part[key] for key in keys if part.get(key)}
        for table in (key for key in part if key.endswith("dependencies")):
            for package, spec in part[table].items():
                if isinstance(spec, dict) and sources & set(spec):
                    kept[name][f"{table}.{package}"] = spec
    return {name: part for name, part in kept.items() if part}


def npm_gate_parts(config):
    """The scripts, the overrides and the dependencies that name their own source."""
    kept = {key: config[key] for key in ("scripts", "overrides") if config.get(key)}
    for table, packages in config.items():
        if not table.endswith("ependencies") or not isinstance(packages, dict):
            continue
        for package, spec in packages.items():
            # A version range has no colon or slash; "npm:" is the ordinary registry.
            if re.search("[:/]", spec) and not spec.startswith("npm:"):
                kept[f"{table}.{package}"] = spec
    return kept


def lock_sources(path, text):
    """Where a lock file has its packages from: the hosts, for pixi.lock the channels too."""
    if path == LOCK:
        # The file as pixi writes it has no backslash, and its addresses start with
        # https:// and hold no ".." or "%". Anything else counts in full.
        kept = set(re.findall(r".*\\.*", text))
        for address in re.findall(r"[\w+.-]+:(?=\S)\S*", text):
            short = re.match(r"[\w+.-]+://[^/\s]+(?:/[^/\s]+)?", address)
            plain = short and ".." not in address and "%" not in address
            if not address.startswith("pkg:"):  # a package's name, not where it is from
                kept.add(short[0] if plain else address)
        places = re.findall(r"\b(?:conda|pypi|url)[\"']?:\s*(\S+)", text)
        return sorted(kept | {p for p in places if not p.startswith("https://")})
    found, todo = set(), [json.loads(text)] if text else []
    while todo:
        value = todo.pop()
        if isinstance(value, dict):
            source = value.get("resolved")
            if isinstance(source, str):
                host = re.match(r"https?://[^/]+", source)
                found.add(host[0] if host else source)
            # An older form of the file names the source as the version.
            version = value.get("version")
            if isinstance(version, str) and re.search("[:/]", version):
                found.add(version)
        todo += value.values() if isinstance(value, dict) else ()
        todo += value if isinstance(value, list) else ()
    return sorted(found)


def gate_part(commit, path):
    """What counts of ``path`` at ``commit``: its git entry, or the parts CI tests use."""
    entry = git("ls-tree", "--full-tree", commit, "--", path)
    is_lock = path == LOCK or PurePosixPath(path).name == NPM_LOCK
    if not is_partly_gate(path) or not entry and not is_lock:
        return entry
    text = git("show", f"{commit}:{path}") if entry else ""
    try:
        if is_lock:
            return json.dumps(lock_sources(path, text))
        config = (json if path.endswith(".json") else tomllib).loads(text)
        if path == "pixi.toml":
            part = pixi_gate_parts(config)
        elif path.endswith(".json"):
            part = npm_gate_parts(config)
        else:
            part = config.get("tool", {}).get("pytest")
    except (ValueError, AttributeError, TypeError):  # not in the form its tool reads
        return entry
    return json.dumps(part, default=str)


def changes(old, new):
    """``{changed path: whether it is or was an executable or a link}``"""
    options = ("-z", "--raw", "--no-renames", "--ignore-submodules=none")
    fields = git("diff", *options, old, new).split("\0")
    modes = [entry[1:].split()[:2] for entry in fields[:-1:2]]
    return {
        name: any(mode not in PLAIN for mode in pair)
        for pair, name in zip(modes, fields[1::2], strict=True)
    }


def gate_files(old, new):
    return [
        n
        for n in changes(old, new)
        if is_gate_file(n)
        or (is_partly_gate(n) and gate_part(old, n) != gate_part(new, n))
    ]


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    old, new = sys.argv[1:]
    gate = next(iter(gate_files(old, new)), None)
    files = changes(old, new)
    asked = None if gate else boundary.asks(old, new, asks_security)
    rows = {
        **({"GATE": gate} if gate else {}),
        **required(files, gate, [name for name, odd in files.items() if odd], asked),
    }
    for who, name in rows.items():
        print(f"{who}\t{name if name.isprintable() else repr(name)}")


if __name__ == "__main__":
    main()
