"""GC-08's tables in the report pack: the SSTI unit-interaction-factor screen
and the sub-synchronous series-resonance scan of the campus run.

The tables come through the scorecard's own validated read
(``grid_readiness.ssti_screens_for``, GK A2 S1), never a second parser of the
run files. Each caption is the scorecard row's note, so a row the scorecard
refused (a damaged table, a contradicting verdict, a profile moved since the
run) states its reason there, and its Verdict column judges nothing. The
off-grid rule is the scorecard's ``grid_case`` (S2), and the rows judged are
the scorecard's own (``grid_readiness.uif_judged``, GC-08e): a campus the run
screened islanded prints its island rows judged, and for an islanded project
those alone; islanded with no island rows, the UIF rows read "not evaluated
(islanded)" and their UIF "—". Off-grid, the scan from the PCC leaves the pack
as its rows leave the scorecard.

No run with the screens yet gives None (pending). A failed stage or an
unreadable record raises ``SstiSourceUnavailable`` (GK A2 (a)), so the pack
shows the package unavailable rather than a failed run as delivered.
"""

from __future__ import annotations

import math

from models.report import Table
from services.grid_compliance.sources import OutOfDate, judged_against_run

UIF_COLUMNS = ["Bus", "Case", "Machine", "UIF", "Threshold", "Verdict", "Note"]
RESONANCE_COLUMNS = [
    "Case",
    "Machine",
    "Resonance (Hz)",
    "Complement (Hz)",
    "Mode (Hz)",
    "Margin (Hz)",
    "Verdict",
    "Note",
]
#: A row the scorecard did not judge: the table shows what the run wrote, never a verdict.
NOT_JUDGED = "not judged"
ISLANDED = "not evaluated (islanded)"
#: An island row with no UIF (no machine feeds its bus with the grid out), on a judged row, and its reason.
NOT_EVALUATED = "not evaluated"
UNFED_NOTE = "No synchronous machine feeds this bus with the grid out"
#: The caption's last line for an islanded project whose run screened the island: why no grid row prints.
GRID_ROWS_LEFT_OUT = (
    "Grid-connected rows are left out: the project has no grid connection."
)
NON_FINITE = "—"
UNREADABLE_NOTE = "an unreadable note"
#: The caption line that holds the note clauses every UIF row shares, printed once (GC-08c, GK A2 on #1879 Q1).
EVERY_ROW = "Every row: {}"
#: The caption's last line: the pack reads the saved project, as every report chapter does; the scorecard
#: screen reads the loaded network, unsaved edits included (GC-08c, GK A2 N5).
SAVED_READ = "Read from the saved project. The scorecard also shows unsaved edits."
#: A UIF row whose own threshold is not the limit the run judged on (the meta's), GC-08c (GK A2 N4).
OWN_THRESHOLD = "the run's table gives threshold {}"
OWN_THRESHOLD_NON_FINITE = (
    "the run's table gives a threshold that is not a finite number"
)
NO_OWN_THRESHOLD = "the run's table gives no threshold"


class SstiSourceUnavailable(RuntimeError):
    """The SSTI screens failed or their record is unreadable; the message is the scorecard's plain reason."""


def _missing(v) -> bool:
    return (
        v is None
        or (isinstance(v, float) and math.isnan(v))
        or (isinstance(v, str) and not v.strip())
    )


def _number(v) -> str:
    """A number the run wrote, read as the scorecard reads one (``_ssti_hz``), in four significant figures;
    blank when empty, "—" when not a finite number."""
    from services.adequacy.grid_readiness import _ssti_hz

    if _missing(v):
        return ""
    x = _ssti_hz(v)
    return NON_FINITE if x is None else f"{x:.4g}"


def _apart(v, ref) -> tuple[str, str]:
    """``v`` and the limit ``ref`` it is judged against, as ``_number`` shows them, with more figures where
    four would print two different values alike (GK A2 B3: 0.10004 against 0.1 never reads "0.1")."""
    from services.adequacy.grid_readiness import _ssti_hz, ssti_apart

    # a blank or unreadable side never prints like a number, so only two different numbers tie
    x, y = (None if _missing(u) else _ssti_hz(u) for u in (v, ref))
    if x is not None and y is not None:
        return ssti_apart(x, y)
    return _number(v), _number(ref)


def _text(v) -> str:
    """A name the run wrote, as plain text (S4): blank when empty; an id the CSV read as a number prints
    whole (GK A2 B2: bus 110012, never "1.1e+05"), as the scorecard's note prints it."""
    if _missing(v):
        return ""
    if isinstance(v, str):
        return v.strip()
    if isinstance(v, float):
        if not math.isfinite(v):
            return NON_FINITE
        if v.is_integer():
            return str(int(v))
    return str(v)


def _note(v) -> str:
    """A note cell as the scorecard reads one: a string, else an unreadable note (S4)."""
    from services.adequacy.grid_readiness import ssti_words

    if _missing(v):
        return ""
    return ssti_words(v.strip()) if isinstance(v, str) else UNREADABLE_NOTE


def _clauses(note: str) -> list[str]:
    """A note cell's clauses: the engine joins them with "; "."""
    return [c.strip() for c in note.split("; ") if c.strip()]


def _own_threshold(v, limit) -> str:
    """The clause a UIF row adds when its own threshold is not ``limit``, the one the run judged on; ``""``
    when they agree or no limit was read."""
    from services.adequacy.grid_readiness import _ssti_hz

    if _missing(v):
        return "" if limit is None else NO_OWN_THRESHOLD
    x = _ssti_hz(v)
    if limit is None or x == limit:
        return ""
    return (
        OWN_THRESHOLD_NON_FINITE
        if x is None
        else OWN_THRESHOLD.format(_apart(v, limit)[0])
    )


def _sentence(clause: str) -> str:
    clause = clause.rstrip(".")
    return f"{clause[:1].upper()}{clause[1:]}."


def _shared_notes(
    caption: str, columns: list, rows: list, notes: list
) -> tuple[str, list, list]:
    """(caption, columns, rows) with each row's note clauses placed once: a clause every row carries prints
    in the caption, as its own "Every row:" sentence unless the caption already says it; the Note column
    (the last of ``columns``) keeps the clauses that differ between rows, and is left out when none do.
    The caption ends with ``SAVED_READ`` (GC-08c items 6 and 11, GK A2 on #1879 Q1, UX)."""
    shared = [c for c in (notes[0] if notes else ()) if all(c in n for n in notes)]
    said = caption.lower()
    extra = [EVERY_ROW.format(_sentence(c)) for c in shared if c.lower() not in said]
    own = [[c for c in n if c not in shared] for n in notes]
    if any(own):
        rows = [[*r, "; ".join(n)] for r, n in zip(rows, own)]
    else:
        columns = columns[:-1]
    return " ".join([caption, *extra, SAVED_READ]), columns, rows


def _judged(value, row: dict) -> str:
    """One run row's verdict under the scorecard row's own limit and rule (a judged row's values are all
    finite: the scorecard refused the table otherwise)."""
    from services.adequacy.grid_readiness import _judge

    return _judge(float(value), row["limit"], row["rule"])


def _cell(r, column: str, kind):
    return kind(r[column]) if column in r else ""


def _case(text: str) -> str:
    """A UIF row's case as the pack prints it: the engine's island cases ("island max") read "islanded max",
    the word the scorecard note uses (UX 29)."""
    return f"islanded {text[len('island ') :]}" if text.startswith("island ") else text


def _uif_table(row: dict, frame, case: str, path: str) -> Table:
    """The UIF rows the scorecard row judges (``grid_readiness.uif_judged``: the grid rows, then the island
    rows; the island rows alone for an islanded project the run screened islanded), each judged under the
    row's own limit and rule when the row is judged, else "not judged" (GC-08e)."""
    from services.adequacy.grid_readiness import uif_island, uif_islanded, uif_judged

    rows, notes = [], []
    shown = []
    caption = row["note"]
    limit = row.get("limit")
    if frame is not None and "role" in frame:
        judged, island = uif_judged(frame, case), uif_island(frame)
        shown = [frame[judged & ~island], frame[judged & island]]
        islanded = uif_islanded(frame, case)
        # islanded, a run without island rows counted the grid's infeed: no number to show
        unscreened = islanded == "unscreened"
        if islanded == "screened":
            caption = f"{caption} {GRID_ROWS_LEFT_OUT}"
    for part in shown:
        for _, r in part.iterrows():
            # the limit the row was judged on (the meta's), never the table's own copy of it (N4)
            uif, threshold = _apart(r.get("uif"), limit)
            note = _clauses(_cell(r, "note", _note))
            if unscreened:
                verdict, uif = ISLANDED, NON_FINITE
            elif row["verdict"] not in ("pass", "warn"):
                verdict = NOT_JUDGED
            elif _missing(r.get("uif")):
                # an island bus no machine feeds: the scorecard checked it reads "not evaluated"
                verdict, uif = NOT_EVALUATED, NON_FINITE
                note = [UNFED_NOTE, *note]
            elif r.get("verdict") == NOT_EVALUATED:
                # a UIF the run kept from clearing: its links may be one connection
                verdict = NOT_JUDGED
            else:
                verdict = _judged(r["uif"], row)
            if own := _own_threshold(r.get("threshold"), limit):
                note.append(own)
            notes.append(note)
            rows.append(
                [
                    _cell(r, "bus", _text),
                    _case(_cell(r, "case", _text)),
                    _cell(r, "machine", _text),
                    uif,
                    threshold,
                    verdict,
                ]
            )
    caption, columns, rows = _shared_notes(caption, UIF_COLUMNS, rows, notes)
    return Table(
        table_id="ssti_uif",
        columns=columns,
        rows=rows,
        caption=caption,
        source_path=path,
    )


def _resonance_table(row: dict, frame, path: str) -> Table:
    try:
        from gridspine.static.subsync_scan import SERIES
    except ImportError as exc:  # pragma: no cover - build-shape branch
        raise SstiSourceUnavailable(
            f"The SSTI screens need the grid study engine ({exc})"
        ) from exc

    from services.adequacy.grid_readiness import subsync_judged

    rows, notes = [], []
    series = (
        frame[frame["kind"].astype(str) == SERIES]
        if frame is not None and "kind" in frame
        else None
    )
    # a row the card skips (GK A2 H1: undecided, or no resonance in the band) is never judged here either
    judged = subsync_judged(series) if series is not None else None
    for i, r in series.iterrows() if series is not None else ():
        verdict = (
            _judged(r["margin_hz"], row)
            if row["verdict"] in ("pass", "warn") and judged[i]
            else NOT_JUDGED
        )
        rows.append(
            [
                _cell(r, "case", _text),
                _cell(r, "machine", _text),
                _cell(r, "f_er_hz", _number),
                _cell(r, "f_comp_hz", _number),
                _cell(r, "mode_hz", _number),
                _apart(r.get("margin_hz"), row["limit"])[0],
                verdict,
            ]
        )
        notes.append(_clauses(_cell(r, "note", _note)))
    caption, columns, rows = _shared_notes(row["note"], RESONANCE_COLUMNS, rows, notes)
    return Table(
        table_id="subsync_series_resonance",
        columns=columns,
        rows=rows,
        caption=caption,
        source_path=path,
    )


def gc08_tables(project) -> list[Table] | OutOfDate | None:
    """The ``SOURCES["GC-08"]`` provider (``grid_compliance.sources``)."""
    from services.adequacy import grid_readiness as G

    screens = G.ssti_screens_for(project)
    read = screens["read"]
    if read["state"] == "pending":
        return None
    if read["state"] != "read":
        raise SstiSourceUnavailable(read["reason"])
    rows = {r["id"]: r for r in screens["rows"]}
    shown = [
        (
            "uif",
            G.SSTI_UIF,
            UIF_COLUMNS,
            lambda: _uif_table(
                rows[G.SSTI_UIF], read["uif"], screens["case"], read["files"]["uif"]
            ),
        ),
    ]
    if screens["case"] == "grid":
        shown.append(
            (
                "subsync",
                G.SUBSYNC_SR,
                RESONANCE_COLUMNS,
                lambda: _resonance_table(
                    rows[G.SUBSYNC_SR], read["resonance"], read["files"]["resonance"]
                ),
            )
        )
    # a screen whose record is not a record (``grid_readiness.ssti_record``, the card's own test) has no rows
    # to show: its table is empty, with the card's reason, never rows all "not judged"; with no readable
    # record at all GC-08 is unavailable (GC-08c, GK A2 N3, ruling (7))
    if all(G.ssti_record(read["meta"], key) is None for key, *_ in shown):
        raise SstiSourceUnavailable(G.SSTI_RECORD_UNREADABLE)
    tables = [
        build()
        if G.ssti_record(read["meta"], key) is not None
        else _unreadable_table(
            rows[rid], columns, read["files"][key if key == "uif" else "resonance"]
        )
        for key, rid, columns, build in shown
    ]
    return judged_against_run(project, tables)


def _unreadable_table(row: dict, columns: list, path: str) -> Table:
    """A screen's table when its record is unreadable: no rows, the card's reason as the caption."""
    table_id = "ssti_uif" if columns is UIF_COLUMNS else "subsync_series_resonance"
    return Table(
        table_id=table_id,
        columns=columns,
        rows=[],
        caption=f"{row['note']} {SAVED_READ}",
        source_path=path,
    )
