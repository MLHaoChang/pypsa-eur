"""The ``SOURCES["GC-07"]`` provider: the pack read-back judgment the campus
run stores (``services.campus_judgment``), as report tables.

The tables carry the judgment as the read-back wrote it: the case summary
(each case's status) and every judged row. Nothing is re-judged here, so an
unknown case or row stays unknown, and a status the read-back does not write
reads unknown. A measured value is printed only for a row judged pass or
fail, and never alike its limit when the two differ. A run with no stored
judgment is pending (None). One whose judgment no longer matches its pack is
out of date with no tables; one whose campus run no longer matches the project
is out of date with its tables marked.
"""

from __future__ import annotations

from models.report import Table
from services.grid_compliance.sources import OutOfDate, judged_against_run

WITHHELD = (
    "Out of date: the stored judgment no longer matches the pack it judged, "
    "so its tables are left out."
)

CASE_COLUMNS = ["Case", "Kind", "Status", "Detail"]
ROW_COLUMNS = [
    "Case",
    "Check",
    "Role",
    "Status",
    "Measured",
    "Limit",
    "Margin",
    "Unit",
    "Clause",
    "Source",
    "Detail",
]


def _status(value) -> str:
    from services.campus_judgment import STATUSES

    return value if value in STATUSES else "unknown"


def _row(case_id, r: dict) -> list[str]:
    from services.grid_compliance.ssti_source import _apart, _number, _text

    status = _status(r.get("status"))
    if status in ("pass", "fail"):
        measured, limit = _apart(r.get("measured"), r.get("limit"))
        margin = _number(r.get("margin"))
    else:  # a value the judgment did not judge is not shown
        measured, limit, margin = "", _number(r.get("limit")), ""
    return [
        _text(case_id),
        _text(r.get("check")),
        _text(r.get("role")),
        status,
        measured,
        limit,
        margin,
        _text(r.get("unit")),
        _text(r.get("clause")),
        _text(r.get("source")),
        _text(r.get("detail")),
    ]


def gc07_tables(project) -> list[Table] | OutOfDate | None:
    """The case summary and the judged rows of the stored judgment; None when
    the latest campus run has none. An unreadable judgment, or one whose run lost its manifest,
    raises, so the tracker shows the source as unavailable, never present."""
    from services import campus_electrical_service as ce
    from services import campus_judgment
    from services.grid_compliance.ssti_source import _text

    got = campus_judgment.stored(project)
    if got is None:
        if campus_judgment.judgment_without_run(project):
            raise ValueError("the judged campus run has no manifest")
        return None
    if ce.closed_now(campus_judgment._run_dir(project)):
        return None  # the file has switches now, which no pack covers yet: a new run brings none back
    if got["stale"]:
        return OutOfDate(WITHHELD, None, campus_judgment.remedy(project, got))
    cases = got["judgment"]["cases"]
    n = campus_judgment.counts(cases)
    caption = (
        f"Pack read-back: {n['pass']} pass, {n['fail']} fail, {n['unknown']} unknown."
    )
    tables = [
        Table(
            table_id="gc07_cases",
            columns=CASE_COLUMNS,
            caption=caption,
            rows=[
                [
                    _text(c.get("case_id")),
                    _text(c.get("kind")),
                    _status(c.get("status")),
                    _text(c.get("detail")),
                ]
                for c in cases
            ],
            source_path="/compliance/judgment.json/cases",
        ),
        Table(
            table_id="gc07_rows",
            columns=ROW_COLUMNS,
            caption="Judged rows, per case.",
            rows=[
                _row(c.get("case_id"), r) for c in cases for r in (c.get("rows") or [])
            ],
            source_path="/compliance/judgment.json/cases/rows",
        ),
    ]
    return judged_against_run(project, tables)
