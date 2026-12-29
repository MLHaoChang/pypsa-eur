"""Where each GC package's output reaches the report pack (GC-09).

``SOURCES`` maps a package id (``GC-03`` ...) to a provider: called with the
project, it returns the judged tables that package produced, or None while it
has produced nothing. GC-09 owns no engine code; each package registers one
line here as it lands (spec, "How they meet"), reading its output through
``services.campus_electrical_service``. A package with no provider, or whose
provider returns None, shows as pending on the tracker and in the pack; one
whose provider raises shows as unavailable, never as an error of the request.
A provider whose run no longer matches the project returns ``OutOfDate``: its
tables are marked, or withheld when it gives none (GridSpine coherence 09).
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass

from models.report import Table

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class OutOfDate:
    """A provider's answer for an earlier run: why it is out of date, in one sentence, and its tables as that
    run wrote them (None: withheld). ``withheld`` says what brings withheld tables back
    (``campus_judgment.JUDGE_AGAIN`` or ``NEW_RUN``)."""

    reason: str
    tables: list[Table] | None
    withheld: str | None = None


@dataclass(frozen=True)
class Source:
    """One package's source: ``state`` (present, pending, out_of_date or unavailable), its tables and, out of
    date, the reason and, for withheld tables, what brings them back."""

    state: str
    tables: list[Table] | None = None
    reason: str = ""
    withheld: str | None = None


Provider = Callable[[object], "list[Table] | OutOfDate | None"]

#: Why a campus run is out of date (``campus_electrical_service.run_changes``), as the pack prints it.
CAMPUS_CHANGED = "Out of date: the campus file, the network or another input changed after this campus run."
GRID_CODE_CHANGED = (
    "Out of date: the project's grid code changed after this campus run."
)
BOTH_CHANGED = "Out of date: the campus inputs and the project's grid code changed after this campus run."
GRID_CODE_UNKNOWN = (
    "Out of date: this campus run could not be compared with the project's grid code."
)
#: The run is older than a check the app makes now; none of its inputs need have changed.
OLDER_THAN = {
    "chosen_hours": "Out of date: this campus run is from before the app judged every hour.",
    "links_unchecked": "Out of date: this campus run is from before the app checked whether two links are one "
    "connection.",
    "unit_not_built": "Out of date: this campus run counts a unit that the solve did not build.",
    "cable_full_current": "Out of date: this campus run is from before cables were chosen by their usable current.",
}


def judged_against_run(project, tables: list[Table]) -> list[Table] | OutOfDate:
    """``tables`` of the latest campus run, or ``OutOfDate`` with every cause. Raises when it cannot be told.
    What the campus file took from the solve, and what it kept, is one more table."""
    from services import campus_electrical_service as ce
    from services import campus_follow

    if tables and (lines := campus_follow.run_texts(project)):
        tables = [
            *tables,
            Table(
                table_id="campus_file",
                columns=["Campus file and the latest solve"],
                rows=[[x] for x in lines],
                caption="What this campus run took from the solve, and what it kept of the campus file",
            ),
        ]
    changes = ce.run_changes(project)
    if not changes:
        return tables
    inputs, code = (
        c in changes for c in (ce.RUN_INPUTS_CHANGED, ce.RUN_GRID_CODE_CHANGED)
    )
    reasons = (
        [BOTH_CHANGED]
        if inputs and code
        else [CAMPUS_CHANGED]
        if inputs
        else ([GRID_CODE_CHANGED] if code else [])
    )
    reasons += [text for name, text in OLDER_THAN.items() if name in changes]
    if ce.RUN_GRID_CODE_UNKNOWN in changes:
        reasons.append(GRID_CODE_UNKNOWN)
    return OutOfDate(" ".join(reasons), tables)


def _gc08(project) -> list[Table] | OutOfDate | None:
    from services.grid_compliance.ssti_source import gc08_tables

    return gc08_tables(project)


def _gc07(project) -> list[Table] | OutOfDate | None:
    from services.grid_compliance.judgment_source import gc07_tables

    return gc07_tables(project)


#: package id → provider, one line per package as it lands.
SOURCES: dict[str, Provider] = {"GC-07": _gc07, "GC-08": _gc08}


def load(project, package: str) -> Source:
    """The package's source: ``pending`` while it has produced nothing, ``unavailable`` when its provider
    raises, ``out_of_date`` with the reason leading each caption when its run no longer matches the project."""
    provider = SOURCES.get(package)
    if provider is None:
        return Source("pending")
    try:
        got = provider(project)
    except Exception:  # noqa: BLE001 — one package's failure must not fail the tracker or the pack
        log.exception("grid-compliance source %s could not be read", package)
        return Source("unavailable")
    if got is None:
        return Source("pending")
    if not isinstance(got, OutOfDate):
        return Source("present", got)
    tables = got.tables and [
        t.model_copy(update={"caption": f"{got.reason} {t.caption}"})
        for t in got.tables
    ]
    return Source("out_of_date", tables or None, got.reason, got.withheld)


def read(project, package: str) -> tuple[str, list[Table] | None]:
    """``load``'s state and tables."""
    got = load(project, package)
    return got.state, got.tables
