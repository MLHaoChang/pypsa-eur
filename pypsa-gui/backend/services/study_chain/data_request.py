"""The data-request workbook (DC chain 41).

Exports the assumptions ledger as an .xlsx with one sheet per asset class
(generation, BESS and PCS, fuel cell, PV, load, reliability data): each row a
field with required/optional, unit, allowed range, and columns for the answer,
its provenance and its status. ``read_answers`` reads the filled workbook back
and ``apply_answers`` folds the answers into the ledger, so a supplied value
replaces its assumed row and an unfilled required field stays a gap (issue 05).

The cell helpers are the Excel input workbook's (``gridspine.ingest.excel_layout``);
there is no second format: this is the same .xlsx container, validation and
text-safety rules, with the ledger's rows in place of network components.
"""

from __future__ import annotations

import io
import zipfile
import math
from collections.abc import Iterable, Mapping
from typing import Any

from openpyxl.utils.exceptions import InvalidFileException

from services.growth_placeholders import _is_placeholder_ledger
from services.study_chain import record as R

SHEETS = (
    "Generation",
    "BESS and PCS",
    "Fuel cell",
    "PV",
    "Load",
    "Reliability data",
)
#: What a person may call a value's origin; ``assumed`` keeps the row a gap.
PROVENANCE = ("client-supplied", "datasheet", "measured", "assumed")
STATUS = ("confirmed", "provisional")
HEADER = (
    "key",
    "label",
    "unit",
    "required",
    "min",
    "max",
    "answer",
    "provenance",
    "status",
    "note",
)
_ANSWER_COL = HEADER.index("answer") + 1
_HEADER_ROW = 4
#: Allowed range by unit (min, max); a field's own unit decides. Unknown unit: any finite number.
_RANGE_BY_UNIT = {
    "MW": (0.0, 100000.0),
    "MWh": (0.0, 1000000.0),
    "MVA": (0.0, 100000.0),
    "kW": (0.0, 1e8),
    "kWh": (0.0, 1e9),
    "%": (0.0, 100.0),
    "p.u.": (0.0, 1.0),
    "per unit": (0.0, 1.0),
    "h": (0.0, 8760.0),
    "h/yr": (0.0, 8760.0),
    "1/yr": (0.0, 1000.0),
    "per year": (0.0, 1000.0),
    "s": (0.0, 86400.0),
    "EUR/MWh": (-1000.0, 10000.0),
    "EUR/MW": (0.0, 1e8),
    "EUR/kW": (0.0, 1e6),
}
_RELIABILITY_FIELDS = ("outage_rate", "mttr", "forced_outage", "repair", "availability")
_REQUIRED_FIELDS = ("p_nom", "p_nom_mod", "efficiency", "capital_cost", "marginal_cost")


def _layout():
    """The Excel workbook's cell helpers; 503 in a build without gridspine (as `services.excel_workbook`)."""
    from services import excel_workbook

    return excel_workbook._gs()[0]


def sheet_of(row: Mapping) -> str:
    """The asset-class sheet a ledger row belongs on."""
    field = str(row.get("field") or "")
    text = " ".join(
        str(row.get(k) or "") for k in ("entity", "item", "label", "key")
    ).lower()
    if field.startswith(_RELIABILITY_FIELDS) or any(
        w in text for w in ("outage", "mttr", "reliab", "forced")
    ):
        return "Reliability data"
    if "fuel cell" in text or "fuel_cell" in text:
        return "Fuel cell"
    if "pv" in text.split() or "pv_" in text or "_pv" in text or "solar" in text:
        return "PV"
    if any(w in text for w in ("bess", "battery", "pcs", "ups")) or row.get(
        "component"
    ) in ("StorageUnit", "Store"):
        return "BESS and PCS"
    if row.get("component") == "Load" or "load" in text or "pue" in text:
        return "Load"
    return "Generation"


def _range(row: Mapping) -> tuple[float | None, float | None]:
    lo, hi = _RANGE_BY_UNIT.get(str(row.get("unit") or ""), (None, None))
    return row.get("min", lo), row.get("max", hi)


def _required(row: Mapping) -> bool:
    return str(row.get("field") or "") in _REQUIRED_FIELDS or bool(row.get("required"))


def _numeric(row: Mapping) -> bool:
    """A row takes a number when its unit has a range, it states a limit, or its
    value is one; an unset value (None) of a unit-ed field is still numeric."""
    if str(row.get("unit") or "") in _RANGE_BY_UNIT or "min" in row or "max" in row:
        return True
    v = row.get("value")
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def request_rows(ledger: Iterable[Any] | None) -> dict[str, list[dict]]:
    """Per sheet, the ledger rows that still need an answer (source assumed)."""
    out: dict[str, list[dict]] = {s: [] for s in SHEETS}
    for r in ledger or []:
        if not isinstance(r, Mapping) or r.get("source") != "assumed":
            continue
        key = R.ledger_key(r)
        # A growth placeholder is set in the growth panel; a later undo of a growth edit
        # restores its row, so an answer here would be silently reverted.
        if key is None or _is_placeholder_ledger(r):
            continue
        lo, hi = _range(r) if _numeric(r) else (None, None)
        out[sheet_of(r)].append(
            {
                "key": key,
                "label": str(r.get("label") or r.get("item") or ""),
                "unit": str(r.get("unit") or ""),
                "required": _required(r),
                "min": lo,
                "max": hi,
                "answer": None,
                "note": r.get("note"),
                "numeric": _numeric(r),
            }
        )
    return out


def export_workbook(ledger: Iterable[Any] | None) -> bytes:
    """The request workbook for a ledger, as .xlsx bytes."""
    L = _layout()
    from openpyxl import Workbook
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.datavalidation import DataValidation

    wb = Workbook()
    wb.remove(wb.active)
    rows = request_rows(ledger)
    for name in SHEETS:
        ws = wb.create_sheet(name)
        L.put(ws, 1, 1, f"Data request: {name}")
        L.put(
            ws,
            2,
            1,
            "Fill the answer, provenance and status columns. Required rows are "
            "listed as gaps until answered; the allowed range is in min and max.",
        )
        for j, h in enumerate(HEADER, start=1):
            L.put(ws, _HEADER_ROW, j, h)
        for i, r in enumerate(rows[name], start=_HEADER_ROW + 1):
            vals = {**r, "required": "required" if r["required"] else "optional"}
            if not vals["unit"] and not vals["numeric"]:
                vals["unit"] = (
                    "text"  # a described setting, answered in words (reports issue 11)
                )
            for j, h in enumerate(HEADER, start=1):
                L.put(ws, i, j, vals.get(h))
        last = _HEADER_ROW + max(len(rows[name]), 1) + 200
        for col, options in (("provenance", PROVENANCE), ("status", STATUS)):
            j = HEADER.index(col) + 1
            dv = DataValidation(
                type="list",
                formula1='"' + ",".join(options) + '"',
                allow_blank=True,
                showErrorMessage=True,
            )
            dv.add(
                f"{get_column_letter(j)}{_HEADER_ROW + 1}:{get_column_letter(j)}{last}"
            )
            ws.add_data_validation(dv)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _number(value: Any) -> float | None:
    """The finite float a cell holds, or None (text, a bool, nan and inf are not numbers)."""
    if isinstance(value, bool):
        return None
    try:
        num = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return num if math.isfinite(num) else None


class NotAWorkbook(Exception):
    """The upload is not a readable data-request workbook (the user's file, not ours)."""


#: What a file that is not a workbook raises while it is parsed. An OSError and the 503 of a
#: build without gridspine are ours and are not in this tuple.
_PARSE_ERRORS = (
    zipfile.BadZipFile,
    InvalidFileException,
    ValueError,
    KeyError,
    SyntaxError,
)


def _read_answers(
    data: bytes, ledger: Iterable[Any] | None
) -> tuple[list[dict], list[dict]]:
    """(answers, problems) read from a filled workbook, checked against the
    ledger the request was made from: the range, the unit's type and the key
    come from the ledger row, never from the returned cells. An answer is
    ``{key, value, provenance, status, sheet}``; a problem names the sheet, the
    cell and the allowed range or the reason. A bad row is not applied."""
    L = _layout()
    from openpyxl import load_workbook
    from gridspine.ingest.xlsx_safe import check_excel

    check_excel(data, full_load=True)
    wb = load_workbook(io.BytesIO(data), read_only=False, data_only=True)
    asked = {r["key"]: r for rows in request_rows(ledger).values() for r in rows}
    seen: set[str] = set()
    answers: list[dict] = []
    problems: list[dict] = []
    for name in SHEETS:
        if name not in wb.sheetnames:
            continue
        ws = wb[name]
        for i in range(_HEADER_ROW + 1, ws.max_row + 1):
            cells = {
                h: ws.cell(row=i, column=j).value for j, h in enumerate(HEADER, start=1)
            }
            value = cells["answer"]
            if cells["key"] is None or value is None or value == "":
                continue
            key = str(cells["key"])
            cell = f"{name}!{ws.cell(row=i, column=_ANSWER_COL).coordinate}"

            def bad(why: str, **extra):
                problems.append(
                    {"sheet": name, "cell": cell, "key": key, "problem": why, **extra}
                )

            row = asked.get(key)
            if row is None:
                bad("not a row of this request")
                continue
            if key in seen:
                bad("answered twice")
                continue
            seen.add(key)
            prov = str(cells["provenance"] or "").strip()
            if prov not in PROVENANCE:
                bad(f"provenance must be one of {', '.join(PROVENANCE)}")
                continue
            status = cells["status"]
            status = str(status).strip() if status not in (None, "") else None
            if status is not None and status not in STATUS:
                bad(f"status must be one of {', '.join(STATUS)}")
                continue
            if row["numeric"]:
                lo, hi = row["min"], row["max"]
                num = _number(value)
                if num is None:
                    bad("a number is needed", allowed=[lo, hi])
                    continue
                if (lo is not None and num < lo) or (hi is not None and num > hi):
                    bad(
                        f"{num:g} is outside the allowed range {lo} to {hi}",
                        allowed=[lo, hi],
                    )
                    continue
                value = num
            else:
                value = L.safe_text(str(value))
            answers.append(
                {
                    "key": key,
                    "value": value,
                    "provenance": prov,
                    "status": status,
                    "sheet": name,
                }
            )
    return answers, problems


def read_answers(
    data: bytes, ledger: Iterable[Any] | None
) -> tuple[list[dict], list[dict]]:
    """``_read_answers`` with a file that cannot be parsed raised as ``NotAWorkbook``;
    only the reading is guarded, never the write that follows."""
    try:
        return _read_answers(data, ledger)
    except _PARSE_ERRORS as exc:
        raise NotAWorkbook(str(exc)) from exc


def apply_answers(
    ledger: Iterable[Any] | None, answers: Iterable[Mapping]
) -> list[dict]:
    """The ledger with each answer folded into its row: value, ``source`` = the
    provenance (an ``assumed`` answer stays assumed, so still a gap), and
    ``status``. Rows without an answer are unchanged; an unknown key is ignored."""
    by_key = {a["key"]: a for a in answers}
    out = []
    for r in ledger or []:
        row = dict(r) if isinstance(r, Mapping) else r
        a = by_key.get(R.ledger_key(row)) if isinstance(row, dict) else None
        if a:
            row.update(value=a["value"], source=a["provenance"], status=a["status"])
        out.append(row)
    return out


def unfilled_required(ledger: Iterable[Any] | None) -> list[str]:
    """Keys of required fields still assumed: they stay data gaps."""
    return [
        r["key"]
        for rows in request_rows(ledger).values()
        for r in rows
        if r["required"]
    ]


def apply_upload(project_dir, data: bytes) -> dict:
    """Read a filled workbook against the project's ledger and store the good
    answers in its template marker, under the marker's write lock. Returns
    ``{"applied": n, "problems": [...]}``; a bad row is reported and not
    applied. ``TimeoutError`` when the marker stays busy."""
    from services.adequacy.dc_backup import _meta, _write_meta
    from services.template_marker import write_lock

    with write_lock(project_dir):
        meta = _meta(project_dir)
        ledger = meta.get("ledger", [])
        answers, problems = read_answers(data, ledger)
        if answers:
            meta["ledger"] = apply_answers(ledger, answers)
            _write_meta(project_dir, meta)
    return {"applied": len(answers), "problems": problems}
