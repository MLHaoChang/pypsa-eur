"""
The deliverable-safe check (DC chain 51): no source code, script or detailed formulation reaches the PDF.

A report is read the way the writer prints it: every paragraph, bullet, callout, field, table caption and
table cell. A hit names the section and the kind of text found. The check looks for the shapes code and
formulas take in running text (a fenced block, a shell prompt, a ``def``/``import``/``class`` line, an
assignment from a call, LaTeX, a typeset sum or integral sign, an equation with an operator between named
terms); it does not read prose for meaning. Pure: no I/O.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from models.report import Bullets, Callout, Field, Paragraph, ReportDocument, TableRef

_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("a code block", re.compile(r"```|~~~")),
    ("a script line", re.compile(r"(?m)^\s*(?:\$ |#!|>>> )\S")),
    (
        "source code",
        re.compile(
            r"(?m)^\s*(?:def \w+\(|class \w+.*:\s*$|import \w[\w.]* as \w+\s*$|import \w+(?:\.\w+)+\s*$|from \w[\w.]* import \w.*$|"
            r"(?:const|let|var) \w+\s*=|function \w*\()"
        ),
    ),
    (
        "source code",
        re.compile(r"\b[A-Za-z_]\w*\s*=\s*[A-Za-z_][\w.]*\([^)]*\)\s*;?\s*$", re.M),
    ),
    ("source code", re.compile(r"\blambda\b[^:\n]*:|=>\s*\{")),
    (
        "a formula",
        re.compile(
            r"\\(?:frac|sum|int|sqrt|begin|left|alpha|lambda|mu|sigma)\b|\$[^$\n]+\$"
        ),
    ),
    ("a formula", re.compile(r"[∑∫√∏∂∇]")),
)


#: An equation: a named term, ``=``, then a right-hand side with two operators, or one operator beside a
#: parenthesised group. A single relation such as ``losses = 1 - efficiency`` is a definition in words, not a
#: detailed formulation, and stays.
_EQUATION = re.compile(r"\b[A-Za-z_]\w*(?:\([\w, ]*\))?\s=\s([^=\n]+)")
_OPERATOR = re.compile(r"\s[-+*/^]\s|\*\*|\w[*/^]\w")


def _clause(rhs: str) -> str:
    """The right-hand side up to the first unmatched ``)``, ``;`` or sentence end."""
    depth = 0
    for i, c in enumerate(rhs):
        if c == "(":
            depth += 1
        elif c == ")":
            if depth == 0:
                return rhs[:i]
            depth -= 1
        elif c == ";" or (c == "." and rhs[i + 1 : i + 2] == " "):
            return rhs[:i]
    return rhs


def _equation(text: str) -> re.Match[str] | None:
    for m in _EQUATION.finditer(text):
        rhs = _clause(m.group(1))
        n = len(_OPERATOR.findall(rhs))
        if n >= 2 or (n == 1 and "(" in rhs):
            return m
    return None


@dataclass(frozen=True)
class Finding:
    section_id: str
    heading: str
    kind: str
    excerpt: str


def _texts(doc: ReportDocument, section) -> list[str]:
    out: list[str] = []
    for block in section.blocks:
        if isinstance(block, Paragraph):
            out.append(block.md)
        elif isinstance(block, Bullets):
            out.extend(block.items)
        elif isinstance(block, Callout):
            out.append(block.text)
        elif isinstance(block, Field):
            out.append(f"{block.key} {block.value}")
        elif isinstance(block, TableRef):
            table = doc.tables.get(block.table_id)
            out.append(block.caption or "")
            if table is not None:
                out.append(table.caption or "")
                for row in table.rows:
                    out.extend(str(c) for c in row)
    if section.note:
        out.append(section.note)
    return [t for t in out if t]


def check(doc: ReportDocument) -> list[Finding]:
    """Every place the report prints code or a detailed formulation; empty when it is deliverable."""
    found: list[Finding] = []
    for section in doc.sections:
        for text in _texts(doc, section):
            hits = [(kind, rule.search(text)) for kind, rule in _RULES]
            hits.append(("a formula", _equation(text)))
            for kind, m in hits:
                if m:
                    found.append(
                        Finding(
                            section.section_id,
                            section.heading,
                            kind,
                            text[max(0, m.start() - 20) : m.end() + 20].strip(),
                        )
                    )
                    break
    return found


def refusal_text(findings: list[Finding]) -> str:
    seen: dict[str, str] = {}
    for f in findings:
        seen.setdefault(f.section_id, f"{f.heading} ({f.kind})")
    return (
        "The report holds source code or a detailed formulation, which a delivered PDF must not carry: "
        + "; ".join(seen.values())
        + ". Remove it from these sections, then export again."
    )
