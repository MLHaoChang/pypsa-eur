# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
The report's chapter "Integrated design".

It prints what the page shows (``services.integrated_design.words.view``), in what the report writer can do:
paragraphs, bullets, plain tables and one picture. It writes no sentence about the result of its own, compares no
figure with a limit and knows no type of site. A link of the page is the name of its place in brackets.

A result that is not known to fit the project as it is now gives no figures, only the reason why not. No model writes
this chapter (``assemble.CODE_ONLY``): it would put its own sentences in the place of these.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from typing import Any

from services.reports.chapters import MONEY_SYMBOL, _defuse

ID = "integrated_design"
TITLE = "Integrated design"
FIGURE_ID = "integrated_design_curve"

#: The page shows fewer; in the report every assumed input stands with its value and source.
MOST_INPUTS = 500

#: Columns of figures stand on the right, unless one of their cells is a sentence.
_FIGURES = ("Cost", "Range", "Size", "Value", "Before", "With this design")
_SHORT = 40

#: What the picture can show beside the plain points, in the words of the page's key.
_KEY = (
    ("hollow", "hollow: another design{by} is cheaper or more reliable, and no worse in the other"),
    ("breaks", "triangle: breaks a rule of the project"),
    ("partial", "arrow up: costs more than drawn, a price is missing"),
    ("open", "arrow to the side: can be less reliable than drawn, not every failure is counted"),
    ("range", "bars: the range of the figure"),
)  # fmt: skip


def payload(view: Mapping | None) -> dict | None:
    """The chapter of a stored design, as blocks and tables of text; without a current result ``{"reason": …}``.
    None when nothing was stored: no chapter."""
    # The page is not in the app's lists yet, so a project whose file cannot be read gets no chapter about it.
    if not view or view["state"] in ("none", "unreadable"):
        return None
    if view["state"] != "current" or not view["answer"]:
        return {"reason": view["text"].rstrip(".")}
    return _Chapter(view).out()


class _Chapter:
    def __init__(self, view: Mapping):
        self.view, self.a, self.t = view, view["answer"], view["answer"]["tables"]
        self.blocks: list[dict] = []
        self.tables: dict[str, dict] = {}
        self.curve: dict | None = None

    def out(self) -> dict:
        for part in (self.answer, self.before_after, self.adds, self.cost, self.rests_on, self.checks):  # fmt: skip
            part()
        if (when := _when(self.view["stored_at"])) is not None:
            self.say(f"Run of {when}.")
        caveat = {x["id"] for x in self.a["marks"]} - {"reached", "validated"}
        return {
            "blocks": self.blocks,
            "tables": self.tables,
            "curve": self.curve,
            "disclosure": f"{TITLE}: {self.marks()}" if caveat else "",
        }

    def marks(self) -> str:
        return ". ".join(x["text"] for x in self.a["marks"]) + "."

    # ── the four kinds of block ──

    def say(self, *texts: str) -> None:
        self.blocks += [{"paragraph": _defuse(x)} for x in texts if x]

    def head(self, text: str) -> None:
        self.blocks.append({"paragraph": f"**{_defuse(text)}**"})

    def list(self, of: Mapping, what: str, read=str) -> None:
        if of["rows"]:
            self.blocks.append({"bullets": [_defuse(read(x)) for x in of["rows"]]})
        self.more(of, what)

    def table(self, name: str, columns: list[str], rows: Iterable[Iterable], caption: str, right: Iterable[str] = ()) -> None:  # fmt: skip
        """Without the columns that are empty in every row."""
        rows = [["" if x is None else str(x) for x in row] for row in rows]
        kept = [i for i in range(len(columns)) if any(row[i] for row in rows)]
        right = {*_FIGURES, *right}
        self.tables[f"{ID}_{name}"] = {
            "columns": [columns[i] for i in kept],
            "rows": [[row[i] for i in kept] for row in rows],
            "caption": caption,
            "right": [
                n
                for n, i in enumerate(kept)
                if columns[i] in right and all(len(row[i]) <= _SHORT for row in rows)
            ],
        }
        self.blocks.append({"table": f"{ID}_{name}"})

    def more(self, of: Mapping, what: str) -> None:
        """Nothing is left out without a word."""
        if of["more"]:
            shown = len(of["rows"])
            self.say(f"Showing the first {shown} of {shown + of['more']:,} {what}.")

    # ── the parts, in the order of the page ──

    def answer(self) -> None:
        a = self.a
        self.head(self.marks())
        self.say(_stop(a["headline"]), a["upgrades"], a["text"])
        if len(a["goals"]["rows"]) > 1:
            staged = any(x["period"] for x in a["goals"]["rows"])
            self.table(
                "goals",
                ["Goal", "Worst period", "Limit", "Before", "With this design", "Range", "Result"],
                (
                    (x["name"], x["period"], x["limit"], x["before"] or "not judged", x["after"] or "not judged", x["range"], _join(x["word"], x["note"]))
                    for x in a["goals"]["rows"]
                ),
                f"The goals{', each in its worst period' if staged else ''}.",
            )  # fmt: skip
            self.more(a["goals"], "goals")
            if staged:
                self.say(f"All periods are under “{self.changes()}”.")
        for part in ("why", "switchgear", "beside"):
            self.say(*(_line(x) for x in a[part]["rows"]))
            self.more(a[part], "lines")
        self.say(f"Goal: {a['goal']}")

    def changes(self) -> str:
        return "Before and after" if self.t["before"] else "Figures and cost"

    def before_after(self) -> None:
        t, one = self.t, not self.t["before"]
        self.head(self.changes())
        self.say(f"{t['before'] or t['after']}: {t['baseline']}")
        before = "" if one else t["before"]
        rows = [
            (
                _join(x["name"], x["of"]),
                x["period"],
                "" if one else _figure(x["before"], x["unit"]),
                _figure(x["after"], x["unit"]),
                x["goal"] or "no goal",
                x["word"],
                x["source"],
            )
            for x in t["figures"]["rows"]
        ] + [
            (_join(x["name"], x["note"]), "", "" if one else x["before"], x["after"], "", "", "")
            for x in t["costs"]
        ]  # fmt: skip
        self.table(
            "figures",
            ["Figure", "Period", before, t["after"], "Goal", "Result", "Source"],
            rows,
            "Every figure and the cost.",
            right=(before, t["after"]),
        )
        self.more(t["figures"], "figures")

    def adds(self) -> None:
        adds = self.t["adds"]
        self.head("What the design adds")
        if not adds["rows"]:
            self.say("Nothing: this is the site without upgrades.")
        else:
            rows = [
                (x["name"], x["size"], x["stage"], x["cost"], _all(x["without"]))
                for x in adds["rows"]
            ]
            if len(rows) + adds["more"] > 1:
                rows.append(("Together", "", "", adds["total"], ""))
            self.table("adds", ["Unit", "Size", "Bought for", "Cost", "With one fewer"], rows, "The units added.")  # fmt: skip
        self.more(adds, "kinds of units")
        self.say(adds["note"])

    def cost(self) -> None:
        curve = self.a["curve"]
        if curve is None:
            return
        self.head("Cost against reliability")
        goals = curve["goals"]
        goal = goals["rows"][0]
        self.curve = _picture(curve, goal)
        if self.curve is not None:
            self.blocks.append({"figure": self.curve["caption"]})
        else:
            self.say("Too few designs have a figure for a picture. The table lists them all.")  # fmt: skip
        # Two goals can have two such sentences with different figures.
        several = len(goals["rows"]) > 1
        better = [(x["name"], x["better"]) for x in goals["rows"] if x["better"]]
        self.say(*(f"{name}: {text}" if several else text for name, text in better), goal["left_out"], *curve["notes"])  # fmt: skip
        for n, g in enumerate(goals["rows"]):
            points = zip(curve["sets"], g["points"])
            self.table(
                f"designs_{n + 1}" if n else "designs",
                ["Upgrades", curve["cost"], f"Figure ({g['unit']})", "Range", "Worst period", "This goal", "Rules of the project"],
                (
                    (f"{s['name']} ({s['tag']})" if s["tag"] not in ("", s["name"]) else s["name"], s["cost"], p["value"], p["range"], p["period"], p["word"], s["rules"])
                    for s, p in points
                ),
                f"{curve['count']}: {g['name']}, {g['limit']}.",
                right=(curve["cost"], f"Figure ({g['unit']})"),
            )  # fmt: skip
        self.more(goals, "goals")

    def rests_on(self) -> None:
        a = self.a
        self.head("Validated" if a["validated"] else "Missing for “Validated”")
        if a["validated"]:
            self.say(a["validated"])
        else:
            self.list(a["missing"], "reasons", _line)
        if a["not_covered"]["rows"]:
            self.head("Not covered by this result")
            self.list(a["not_covered"], "lines")
        for n, x in enumerate(a["added"]["rows"]):
            rows = [*([x["first"]] if x["first"] else []), *x["rows"], x["last"]]
            self.table(
                f"added_{n + 1}",
                ["Effect", "Value"],
                ((r["text"], r["value"]) for r in rows),
                _stop(": ".join(filter(None, (x["title"], x["goal"])))),
            )
            self.more(x, "effects")
        self.more(a["added"], "goals")
        of = a["assumed"]
        if of["rows"]:
            self.head("Assumed inputs")
            kinds = {x["kind"]: x["title"] for x in of["kinds"]}
            self.table(
                "assumed",
                ["Kind", "Assumed input", "Value", "Source"],
                ((kinds[x["kind"]], x["name"], x["value"], x["source"]) for x in of["rows"]),
                "Assumed inputs.",
            )  # fmt: skip
            self.more(of, "assumed inputs")
        self.say(of["note"] or ("" if of["rows"] else "No input is assumed."))

    def checks(self) -> None:
        c = self.t["checks"]
        self.head("Grid checks")
        self.say(_stop(c["summary"]), c["reason"])
        if c["rows"]:
            self.table(
                "checks",
                ["Result", "Check", "Period", "Value", "Limit", "Note", "Source"],
                (
                    (x["word"], x["name"], x["period"], x["value"], x["limit"], _note(x), x["engine"])
                    for x in c["rows"]
                ),
                "Grid checks, a failure first.",
            )  # fmt: skip
        self.more(c, "checks")
        self.say(*c["skipped"]["rows"])
        self.more(c["skipped"], "reasons")
        self.say(
            f"Grid code: {c['grid_code']}" if c["grid_code"] else "",
            f"Control strategy: {c['strategy']}" if c["strategy"] else "",
            c["note"],
        )


# ── cells and lines ──────────────────────────────────────────────────────────


def _stop(text: str) -> str:
    return text if not text or text[-1] in ".!?…" else text + "."


def _join(*parts: str) -> str:
    out = ""
    for x in filter(None, parts):
        # A sentence after a name or a figure stands on its own.
        gap = " " if out[-1:] in (*".!?…",) else ". " if x[0].isupper() else "; "
        out += (gap if out else "") + x
    return out


def _all(of: Mapping) -> str:
    return _join(*of["rows"], f"and {of['more']:,} more" if of["more"] else "")


def _line(x: Mapping) -> str:
    """A line of the page; where in the app it can be put right stands in brackets."""
    if not x["places"]:
        return x["text"]
    return f"{x['text'].rstrip('.')} (in the app: {', '.join(p['name'] for p in x['places'])})."


def _figure(x: Mapping, unit: str) -> str:
    value = "" if x["value"] is None else f"{x['value']} {unit}"
    if x["range"]:
        value = f"{value} ({x['range']})"
    return _join(value, x["note"], _all(x["beside"]))


def _note(x: Mapping) -> str:
    remedy = f"What would make it pass: {x['remedy']}" if x["remedy"] else ""
    assumed = f"Assumed: {_all(x['assumed'])}" if x["assumed"]["rows"] else ""
    return _join(x["detail"], remedy, assumed)


def _when(at: str | None) -> str | None:
    try:
        when = datetime.fromisoformat(at or "").astimezone(UTC)
    except (ValueError, OverflowError):
        return None
    return f"{when.day} {when:%b %Y, %H:%M} UTC"


# ── the picture ──────────────────────────────────────────────────────────────


_SIZES = ((1e9, " bn"), (1e6, " m"), (1e3, " k"))


def _picture(curve: Mapping, goal: Mapping) -> dict | None:
    """What ``figures.design_curve_png`` draws for the first goal. None with fewer than two points."""
    amounts = [abs(s["amount"]) for s in curve["sets"] if s["amount"] is not None]
    size, letter = next((x for x in _SIZES if max(amounts, default=0) >= x[0]), (1, ""))
    points = [
        {
            "cost": s["amount"] / size,
            "tag": s["tag"],
            "chosen": s["chosen"],
            "partial": s["partial"],
            "breaks": s["breaks"],
            "hollow": not s["chosen"] and p["line"] is None,
            **{k: p[k] for k in ("at", "low", "high", "open", "line")},
        }
        for s, p in zip(curve["sets"], goal["points"])
        if None not in (s["amount"], p["at"], p["low"], p["high"])
    ]
    if len(points) < 2:
        return None
    chosen = next((x["tag"] for x in points if x["chosen"]), "")
    shown = {k for k in ("hollow", "breaks", "partial", "open") if any(x[k] for x in points)}  # fmt: skip
    if any(x["low"] != x["high"] for x in points):
        shown.add("range")
    key = [f"Black: “{chosen}”."] if chosen else []
    key += [f"{words[0].upper()}{words[1:]}." for k, words in _KEY if k in shown]
    by = " (also one that breaks a rule)" if goal["beaten_by_broken"] else ""
    key = [x.replace("{by}", by) for x in key]
    name = f"Cost against reliability: {goal['name']}, {len(points)} designs."
    worst = (
        ", each in its worst period" if any(p["period"] for p in goal["points"]) else ""
    )
    return {
        "caption": " ".join([name, *key]),
        "x": f"{goal['axis']}{worst}: {'lower' if goal['lower'] else 'higher'} is more reliable",
        "y": f"{curve['cost']} ({MONEY_SYMBOL.get(curve['currency'], curve['currency'])}{letter})",
        "limit": goal["at"],
        "goal": f"Goal: {goal['limit']}",
        "lower": goal["lower"],
        "percent": goal["unit"] == "%",
        "points": points,
    }  # fmt: skip


# ── for the report ───────────────────────────────────────────────────────────


def evidence_tables(found: Mapping[str, Any]) -> dict:
    from services.reports.evidence import EvidenceTable

    return {
        k: EvidenceTable(
            table_id=k, columns=x["columns"], rows=x["rows"], caption=x["caption"],
            source_path=f"/sections/{ID}/payload/tables/{k}",
        )
        for k, x in found["tables"].items()
    }  # fmt: skip


def section(evidence: Any, pngs: Mapping[str, bytes], figures: dict) -> Any:
    """The chapter's section, or None when no design was stored."""
    from models.report import (
        Bullets,
        Callout,
        Figure,
        FigureRef,
        Paragraph,
        Section,
        TableRef,
    )

    found = evidence.sections.get(ID)
    if found is None:
        return None
    if found.status != "ok" or not found.payload:
        why = Callout(kind="not_established", text=found.note or "")
        return Section(section_id=ID, heading=TITLE, source="code", status="not_established", note=found.note, blocks=[why])  # fmt: skip
    blocks: list[Any] = []
    for x in found.payload["blocks"]:
        if "paragraph" in x:
            blocks.append(Paragraph(md=x["paragraph"]))
        elif "bullets" in x:
            blocks.append(Bullets(items=x["bullets"]))
        elif "table" in x:
            blocks.append(TableRef(table_id=x["table"]))
        elif pngs.get(FIGURE_ID):
            figures[FIGURE_ID] = Figure(
                figure_id=FIGURE_ID, png_file=f"figures/{FIGURE_ID}.png", caption=x["figure"],
                source_path=f"/sections/{ID}/payload/curve",
            )  # fmt: skip
            blocks.append(FigureRef(figure_id=FIGURE_ID, caption=x["figure"]))
    return Section(section_id=ID, heading=TITLE, source="code", status="ok", blocks=blocks)  # fmt: skip


def disclosure(sections: Mapping[str, Any]) -> str:
    """What the summary says of the chapter: its caveat, or why it gives no figures; "" when there is neither."""
    found = sections.get(ID)
    if found is None:
        return ""
    if found.status != "ok" or not found.payload:
        return f"{TITLE}: not established. {_stop(found.note or '')}".rstrip()
    return found.payload["disclosure"]


def right_columns(evidence: Any, table_id: str) -> list[int]:
    found = evidence.sections.get(ID)
    tables = (found.payload or {}).get("tables", {}) if found else {}
    return list(tables.get(table_id, {}).get("right", ()))


def png(evidence: Any) -> bytes | None:
    """The chapter's picture; None without one."""
    from services.reports.figures import design_curve_png

    found = evidence.sections.get(ID)
    curve = (found.payload or {}).get("curve") if found else None
    return design_curve_png(curve) if curve else None
