# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The lines of the engines that name a template or a data-centre word (package G, G1).

An engine asks ``services.site_facts`` for a fact and never branches on a template. The lines that do so today are
stored under ``tests/template_names.d/``, one file per module, and the list may only shrink:
``tests/test_template_names_in_engines.py`` fails on a line that is not stored and on a stored line that is gone.

Only code counts, names and strings; comments and docstrings do not.

Run from ``pypsa-gui/backend`` to store the lines as they are now: ``python -m smoke.template_names --write``. A new
line needs a reviewer's reason.
"""

from __future__ import annotations

import ast
import io
import re
import sys
import tokenize
from collections import Counter
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parents[1]
STORE = BACKEND / "tests/template_names.d"
COMMAND = "python -m smoke.template_names --write"

_SERVICES = "pypsa-gui/backend/services"
#: Every module under these folders is an engine.
ENGINES = (_SERVICES, "gridspine")
#: Except the place for the facts, and the modules about the IT load itself (class D in the plan of package G).
LEFT_OUT = (
    f"{_SERVICES}/site_facts.py",
    f"{_SERVICES}/dc_layout.py",
    f"{_SERVICES}/dc_load_*.py",
    f"{_SERVICES}/dc_it_energy.py",
    f"{_SERVICES}/dc_cooling_plant.py",
    f"{_SERVICES}/dc_compute.py",
    f"{_SERVICES}/dc_rack_breakdown.py",
    f"{_SERVICES}/dc_hires_*.py",
    f"{_SERVICES}/dc_workload_shapes.py",
    f"{_SERVICES}/solver/dc_curtailment.py",
)


def template_ids() -> list[str]:
    folders = (BACKEND / "project_templates").glob("*/eh_template.json")
    return sorted({f.parent.name for f in folders} | {"eh_site"})


_NAMES = re.compile(
    rf"\b(?:{'|'.join(template_ids())})\b"
    r"|(?i:data[ _-]?cent(?:re|er))"
    r"|\bIT[ -]loads?\b|(?<![a-zA-Z])it_loads?(?![a-zA-Z])"
    r"|\bUPS\b"
)
_CODE = {tokenize.NAME, tokenize.STRING, tokenize.FSTRING_MIDDLE}


def _docstring_lines(tree: ast.AST) -> set[int]:
    out: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            if ast.get_docstring(node, clean=False) is not None:
                out.update(range(node.body[0].lineno, node.body[0].end_lineno + 1))
    return out


def lines_in(code: str) -> list[str]:
    """The lines of ``code`` with such a name, trimmed and without their comment, in order; a line with two of them
    once."""
    if not _NAMES.search(code):
        return []
    skip, source = _docstring_lines(ast.parse(code)), code.splitlines()
    found = set()
    for token in tokenize.generate_tokens(io.StringIO(code).readline):
        row, column = token.start
        if token.type == tokenize.COMMENT:
            source[row - 1] = source[row - 1][:column]
        elif token.type in _CODE:
            for i, part in enumerate(token.string.split("\n"), row):
                if i not in skip and _NAMES.search(part):
                    found.add(i)
    return [source[i - 1].strip() for i in sorted(found)]


def _now() -> dict[str, list[str]]:
    """``{module: lines}`` for every engine module that has such a line."""
    left_out = {f for pattern in LEFT_OUT for f in ROOT.glob(pattern)}
    out = {}
    for folder in ENGINES:
        for f in sorted((ROOT / folder).rglob("*.py")):
            if f not in left_out and (lines := lines_in(f.read_text(encoding="utf-8"))):
                out[f.relative_to(ROOT).as_posix()] = lines
    return out


def _file(module: str) -> Path:
    return STORE / (module.replace("/", "--") + ".txt")


def _stored() -> dict[str, list[str]]:
    return {
        f.name.removesuffix(".txt").replace("--", "/"): f.read_text(encoding="utf-8").splitlines()
        for f in sorted(STORE.glob("*.txt"))
    }


def problems() -> list[str]:
    """One sentence per line that is new, or stored and gone."""
    now, stored = _now(), _stored()
    out = []
    for module in sorted({*now, *stored}):
        a, b = Counter(now.get(module, [])), Counter(stored.get(module, []))
        out += [
            f"{module} names a template or a data-centre word: {line!r}. Ask services.site_facts for the fact instead; "
            f"if it must stay, give the reviewer the reason and run `{COMMAND}`."
            for line in (a - b).elements()
        ]
        out += [f"{module}: a stored line is no longer there: {line!r}. Run `{COMMAND}`." for line in (b - a).elements()]
    return out


def write() -> None:
    now = _now()
    STORE.mkdir(exist_ok=True)
    for f in STORE.glob("*.txt"):
        f.unlink()
    for module, lines in now.items():
        _file(module).write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    if sys.argv[1:] == ["--write"]:
        write()
    for problem in problems():
        print(problem)
