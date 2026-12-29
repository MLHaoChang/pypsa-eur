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

from models.report import (
    Bullets,
    Callout,
    Field,
    FigureRef,
    Paragraph,
    ReportDocument,
    TableRef,
)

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
#: detailed formulation, and stays, also with a remark in brackets behind it: ``MVA = MW / PF (assumed)``.
_EQUATION = re.compile(r"\b[A-Za-z_]\w*(?:\([\w, ]*\))?\s=\s([^=\n]+)")
_OPERATOR = re.compile(r"\s[-+*/^]\s|\*\*|\w[*/^]\w")
_REMARK = re.compile(r"(?<=\w)\s+\(([^()]*)\)")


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
        rhs = _REMARK.sub(
            lambda r: r.group(0) if _OPERATOR.search(r.group(1)) else "",
            _clause(m.group(1)),
        )
        n = len(_OPERATOR.findall(rhs))
        if n >= 2 or (n == 1 and "(" in rhs):
            return m
    return None


NOT_EVALUATED = "not evaluated"


@dataclass(frozen=True)
class Finding:
    section_id: str
    heading: str
    kind: str
    excerpt: str


def _texts(doc: ReportDocument, section) -> list[str]:
    """Every string the writer prints for ``section``: its heading, note, blocks, and the captions, column
    headers and cells of the tables and figures it refers to."""
    out: list[str] = [section.heading, section.note or ""]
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
                out.extend(str(c) for c in table.columns)
                for row in table.rows:
                    out.extend(str(c) for c in row)
        elif isinstance(block, FigureRef):
            figure = doc.figures.get(block.figure_id)
            out.append(block.caption or "")
            if figure is not None:
                out.append(figure.caption or "")
    return [t for t in out if t]


def check(doc: ReportDocument) -> list[Finding]:
    """Every place the report prints code or a detailed formulation; empty when it is deliverable. A report
    with no section text at all compared nothing, so it reads ``not evaluated``, never as a pass."""
    found: list[Finding] = []
    compared = 0

    def scan(section_id: str, heading: str, texts: list[str]) -> None:
        for text in texts:
            hits = [(kind, rule.search(text)) for kind, rule in _RULES]
            hits.append(("a formula", _equation(text)))
            for kind, m in hits:
                if m:
                    found.append(
                        Finding(
                            section_id,
                            heading,
                            kind,
                            text[max(0, m.start() - 20) : m.end() + 20].strip(),
                        )
                    )
                    break

    for section in doc.sections:
        texts = _texts(doc, section)
        compared += len(texts)
        scan(section.section_id, section.heading, texts)
    scan("title", "Report title", [doc.title])
    if compared == 0:
        found.append(Finding("report", "The report", NOT_EVALUATED, ""))
    return found


def refusal_text(findings: list[Finding]) -> str:
    if any(f.kind == NOT_EVALUATED for f in findings):
        return (
            "The report has no section text, so it could not be checked for source code or detailed "
            "formulations, and a PDF is not delivered unchecked."
        )
    seen: dict[str, str] = {}
    for f in findings:
        seen.setdefault(f.section_id, f"{f.heading} ({f.kind})")
    return (
        "The report holds source code or a detailed formulation, which a delivered PDF must not carry: "
        + "; ".join(seen.values())
        + ". Remove it from these sections, then export again."
    )
