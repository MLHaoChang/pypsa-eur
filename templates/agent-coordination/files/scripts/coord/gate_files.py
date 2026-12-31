#!/usr/bin/env python3
# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""
Say which reviews the files changed between two commits need.

    python3 scripts/coord/gate_files.py <from> <to> [<tree>...]

Prints "<reviewer><TAB><a file that asks for it>", and "GATE<TAB><file>" for the first
gate file. premerge.sh asks for these reviews and gates.py shows them.

Every file needs GK and a SECOND PASS, and a screen UX as well, with two exceptions. A
test file or pixi.lock needs GK alone, also when nothing else changes (owner decision
TEST-REVIEW-1). A note, which is a text or image file under docs/, doc/ or .scratch/ or a
.md file in the root, needs no review. An executable or a link is no note, and neither is
what agents work by: docs/agents/ and the files in FILES and NAME.

One more exception (owner decision ONE-READER-1): a change that only adds new parts that
nothing uses yet needs no SECOND PASS. All of these hold, or the second reader stays:
every file that is no test and no note is an added module under UNREAD_FOLDERS; none is a
gate file or one ``boundary.py`` asks about; and in <to> and every <tree>, no other file
than the change's own and the tests names a new module. A name counts wherever it stands
as a word, so an import of any form and a list of file names are all found. Where a file
that loads modules by a computed name or by a pattern lies in a new module's folder or
names that folder, it cannot be decided. Then
"UNREAD<TAB><file>" lists each such file.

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
# ONE-READER-1: where a new module can be read by one reader, and as what kind of file.
UNREAD_FOLDERS = re.compile(
    r"(pypsa-gui/backend/services|gridspine)/.+\.py|pypsa-gui/frontend/src/.+\.tsx?"
)
# Words of a line that loads whatever files a folder holds.
DISCOVERS = r"iter_modules|walk_packages|import\.meta\.glob|glob\([^)]*\.(py|tsx?)\b"
ROOTS = ("pypsa-gui/backend/services", "gridspine", "pypsa-gui/frontend/src")
# A line that lists the files of one of those folders.
LISTS_ROOT = r"\b(services|gridspine|src)(\.__path__|[\"')]*\.r?glob\()"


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


def required(files, gate=None, odd=(), asked=None, unread=()):
    """
    ``{reviewer: a file that asks for it}`` for the changed ``files``.

    ``gate`` is the first gate file, for a caller that has compared the contents, and
    ``odd`` the executables and links, which no name shows. ``asked`` is the ``(file,
    why)`` that ``boundary.asks`` found: a SECURITY verdict, with no exact head.
    ``unread`` is what ``unread_parts`` returned: any file there means no SECOND PASS.
    """
    gate = gate or next(filter(is_gate_file, files), None)
    code = next((f for f in files if is_code(f) or f in odd and not is_test(f)), None)
    test = next(filter(is_test, files), None)
    screen = next((f for f in files if SCREEN.match(f) and is_code(f)), None)
    need = {
        "GK": gate or code or test,
        "SECOND PASS": None if unread else code,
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


def naming(tree, pattern, *options):
    """The files of ``tree`` with a match of ``pattern``."""
    run = subprocess.run(
        ["git", "grep", "-z", "-l", "-I", *options, "-e", pattern, tree],
        capture_output=True,
        text=True,
        errors="replace",
    )
    if run.returncode > 1:
        raise RuntimeError(f"git grep: {run.stderr.strip()[-200:]}")
    return [name.split(":", 1)[1] for name in run.stdout.split("\0") if name]


def unread_parts(old, new, trees=()):
    """
    The new modules that one reader is enough for (ONE-READER-1), or ``[]``.

    ``trees`` are searched besides ``new`` for a file that names one of them.
    """
    fields = git("diff", "-z", "--raw", "--no-renames", old, new).split("\0")
    status = {
        name: entry.split()[-1]
        for entry, name in zip(fields[:-1:2], fields[1::2], strict=True)
    }
    odd = changes(old, new)
    parts = [
        name for name in status if is_code(name) or odd[name] and not is_test(name)
    ]
    if not parts or gate_files(old, new) or boundary.asks(old, new, asks_security):
        return []
    for name in parts:
        if status[name] != "A" or odd[name] or not UNREAD_FOLDERS.fullmatch(name):
            return []
    for name in parts:
        path = PurePosixPath(name)
        # A package or an index file goes by the name of its folder.
        module = path.parent.name if path.stem in ("__init__", "index") else path.stem
        folder = path.parent
        for tree in (new, *trees):
            users = set(naming(tree, module, "-F", "-w"))
            found = {PurePosixPath(f) for f in naming(tree, DISCOVERS, "-E")}
            if str(folder) in ROOTS:
                near = {f for f in found if f.parent == folder}
                near |= set(map(PurePosixPath, naming(tree, LISTS_ROOT, "-E")))
            else:
                # The folder as a package or a path of its own, and a module path built under it.
                own = re.escape(folder.name)
                package = rf"""["']([A-Za-z_]+[./])?{own}(/\*)?["']|{own}\.__path__"""
                built = rf"""(^|["'./]){own}[./](\{{|%|\$\{{|["'] *\+)"""
                near = found & set(map(PurePosixPath, naming(tree, package, "-E")))
                near |= set(map(PurePosixPath, naming(tree, built, "-E")))
                near |= {
                    f
                    for f in found
                    if f.parent in path.parents and str(f.parent).startswith(ROOTS)
                }
            # The coordination scripts and their template name the folders and load no part.
            near = {
                f
                for f in near
                if not str(f).startswith(("scripts/coord/", "templates/"))
            }
            for user in users | {str(f) for f in near}:
                if user.startswith(".scratch/") or user in status:
                    continue
                if not is_test(user) and is_code(user):
                    return []
    return parts


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    old, new, *trees = sys.argv[1:]
    gate = next(iter(gate_files(old, new)), None)
    files = changes(old, new)
    asked = None if gate else boundary.asks(old, new, asks_security)
    unread = unread_parts(old, new, trees)
    odd = [name for name, is_odd in files.items() if is_odd]
    rows = [
        *([("GATE", gate)] if gate else []),
        *required(files, gate, odd, asked, unread).items(),
        *(("UNREAD", name) for name in unread),
    ]
    for who, name in rows:
        print(f"{who}\t{name if name.isprintable() else repr(name)}")


if __name__ == "__main__":
    main()
