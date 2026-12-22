"""The data-gap and assumptions summary (DC chain 05).

One merge of every assumption a run used: the template ledger rows not yet
stated by the person, the data-centre set-up fields still at the template's
value (``dc_assumed``), the load profile's ledger (``dc_load.ledger``), the
run's fallbacks (``run_assumptions``) and the assumptions the stage records
carry. Each row has the stage that used it, its provenance, whether it moves
the result, and the fix target (the real input that edits it, or None where no
GUI field does, UX rule #1252).

Pure: ``merge_rows`` reads its arguments only. ``project_rows`` gathers them.
The Guided "What we assumed" card, the Expert table and the report appendix
all read these rows.
"""

from __future__ import annotations

import math

from typing import Any
from collections.abc import Iterable, Mapping

from services.study_chain import record as R

#: Provenance of a ledger row's ``source`` text; anything else counts as assumed.
_PROVENANCE = {
    "assumed": "assumed",
    "illustrative": "assumed",
    "library": "library",
    "user": "user",
    "imported": "imported",
    "measured": "measured",
    # The data-request workbook's provenance words (DC chain 41).
    "client-supplied": "user",
    "datasheet": "imported",
}
#: Supplied ledger rows (a request answer) show in the table with their status.
_SUPPLIED = frozenset({"client-supplied", "datasheet", "measured"})
#: Only rows still assumed are data gaps.
_GAP = "assumed"

#: ``moves_result`` values: True moves the result, False does not, None is
#: unknown (no driver test or sensitivity yet). Sorted in this order.
_IMPACT_ORDER = {True: 0, None: 1, False: 2}

#: The DC set-up fields: they size or price the load every later stage reads.
_TEMPLATE_VALUE = "template value"
_DC_FIELD_LABELS = {
    "phases": "IT load by phase",
    "pue_at_design": "PUE at design",
    "critical_share": "Critical load share",
    "backup.mode": "Backup mode",
    "architecture": "Power architecture",
}
#: Where each field is edited: the backup mode and architecture sit in Assets
#: (``DcBackupArchFields``), the load fields in the data-centre load's panel.
_DC_FIELD_SECTION = {"backup.mode": "assets", "architecture": "assets"}
#: Descriptive profile-ledger rows that do not change any number.
_NO_EFFECT_ITEMS = ("ignored:", "project start", "grid connection date")


#: Fields no write route is checked to take for the component's entity, so a
#: row for one links nowhere (plain words, #1252) until a test writes and reads
#: it back: the outage basis and rate, and the grid limits' ramp and oscillation.
_UNVERIFIED_FIELDS = frozenset(
    {"outage_rate_basis", "outage_rate_value", "connection_ramp", "oscillation"}
)


def _place(component: Any, entity: Any, field: str, links: frozenset[str]) -> dict:
    """Where a component input is edited: the flow section the component files
    to (``flow_sections.section_for``) and its first entity (a row that names
    several, ``a, b, c``, links to the first). A goal field with no component
    is the reliability goal, in the scenarios section."""
    from services.flow_sections import section_for
    from services.reliability_goal import GOAL_FIELDS

    comp = str(component or "")
    if field in _UNVERIFIED_FIELDS:
        return {"card": "inputs", "section": "", "component": "", "entity": ""}
    first = str(entity or "").split(",")[0].strip()
    if not comp:
        if field in GOAL_FIELDS:
            return {
                "card": "reliability",
                "section": "scenarios",
                "component": "",
                "entity": "",
            }
        return {"card": "inputs", "section": "", "component": "", "entity": ""}
    return {
        "card": "inputs",
        "section": section_for(comp, first, links)["id"],
        "component": comp,
        "entity": first,
    }


def _fix(
    card: str,
    field: str = "",
    *,
    component: str = "",
    entity: str = "",
    section: str = "",
) -> dict:
    return {
        "card": card,
        "section": section,
        "component": component,
        "entity": entity,
        "field": field,
    }


#: Where a ``moves_result`` comes from. ``record``: a current stage record
#: said so. ``static``: an expectation the service or the template declares,
#: never a measurement. ``unknown``: nothing says.
RECORD, STATIC, UNKNOWN = "record", "static", "unknown"


def _moves(value: bool | None, source: str | None = None) -> dict:
    """``moves_result`` and its ``moves_source`` (None is always unknown)."""
    if value is None:
        return {"moves_result": None, "moves_source": UNKNOWN}
    return {"moves_result": value, "moves_source": source or STATIC}


def _unreadable(source: str, stage: str, why: str) -> dict:
    """A source that exists but cannot be read is a row, never an empty source."""
    return {
        "key": f"unreadable:{source}",
        "stage": stage,
        "label": source[:1].upper() + source[1:],
        "shown": "",
        "provenance": "assumed",
        **_moves(None),
        "source": why,
        "fix": None,
        "unreadable": True,
    }


def _plain_4sf(value: float, digits: int = 4) -> str:
    """``digits`` significant figures, thousands grouped, never an exponent (12345.6 -> "12,350")."""
    if value != value or value in (float("inf"), float("-inf")):
        return str(value)
    r = float(f"{value:.{digits}g}")
    if r == 0:
        return "0"
    places = max(0, digits - 1 - math.floor(math.log10(abs(r))))
    return f"{r:,.{places}f}".rstrip("0").rstrip(".") if places else f"{r:,.0f}"


def _shown(value: Any, unit: Any = None) -> str:
    """One value format for the Expert table: 4 significant figures, then the unit."""
    if isinstance(value, float):
        text = _plain_4sf(value)
    elif isinstance(value, bool):
        text = "yes" if value else "no"
    else:
        text = str(value)
    return f"{text} {unit}" if unit else text


def outage_rate_text(value: Any) -> str | None:
    """A forced-outage rate as a ledger row shows it: 3 significant figures, since it comes from a
    survey average at best (OUTAGE-DATA-1). None when the value is not a finite number."""
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
    ):
        return None
    return _plain_4sf(float(value), 3)


def _sentence(label: str) -> str:
    """Sentence case for a row label: capitalise the first letter, leave the rest (acronyms) alone."""
    label = label.strip()
    return label[:1].upper() + label[1:]


def _ledger_rows(ledger: Iterable[Any] | None, links: frozenset[str]) -> list[dict]:
    out = []
    for r in ledger or []:
        if not isinstance(r, Mapping):
            continue
        prov = _PROVENANCE.get(str(r.get("source")))
        if prov != _GAP and not ("status" in r and r.get("source") in _SUPPLIED):
            continue
        fix = None
        if r.get("field"):
            where = _place(r.get("component"), r.get("entity"), str(r["field"]), links)
            if where["section"]:  # no home in the GUI: plain words, no link (#1252)
                fix = _fix(where.pop("card"), str(r["field"]), **where)
        out.append(
            {
                "key": f"ledger:{R.ledger_key(r) or r.get('item')}",
                "stage": "inputs",
                "label": _sentence(str(r.get("label") or r.get("item") or "")),
                "shown": _shown(
                    (
                        r.get("field") == "outage_rate_value"
                        and outage_rate_text(r.get("value"))
                    )
                    or r.get("value"),
                    r.get("unit"),
                ),
                "provenance": r.get("source") if prov != _GAP else prov,
                "status": r.get("status"),
                **_moves(
                    r.get("moves_result")
                    if isinstance(r.get("moves_result"), bool)
                    else None
                ),
                "source": r.get("note"),
                "fix": fix,
            }
        )
    return out


def _dc_rows(assumed: Iterable[str] | None) -> list[dict]:
    return [
        {
            "key": f"dc_assumed:{f}",
            "stage": "load",
            "label": _DC_FIELD_LABELS.get(f, f),
            "shown": _TEMPLATE_VALUE,
            "provenance": "assumed",
            **_moves(True),
            "source": "Left to the template when the project was made.",
            "fix": _fix("dc_load", f, section=_DC_FIELD_SECTION.get(f, "loads")),
        }
        for f in assumed or []
    ]


def _profile_rows(ledger: Iterable[Any] | None) -> list[dict]:
    out = []
    for r in ledger or []:
        if not isinstance(r, Mapping) or r.get("source") != "assumed":
            continue
        item = str(r.get("item") or "")
        inert = item.startswith(_NO_EFFECT_ITEMS)
        out.append(
            {
                "key": f"load_profile:{item}",
                "stage": "load",
                "label": _sentence(item),
                "shown": _shown(r.get("value")),
                "provenance": "assumed",
                **_moves(False if inert else None),
                "source": r.get("note"),
                # The profile's own numbers have no GUI field yet: plain words only.
                "fix": None,
            }
        )
    return out


def _run_rows(rows: Iterable[Any] | None, links: frozenset[str]) -> list[dict]:
    out = []
    for r in rows or []:
        if not isinstance(r, Mapping):
            continue
        key = str(r.get("key") or "")
        stage = "ram" if key.startswith(("outage_", "mttr:")) else "planning"
        fix = None
        if r.get("card") and str(r.get("field") or "") not in _UNVERIFIED_FIELDS:
            where = _place(
                r.get("component"), r.get("entity"), str(r.get("field") or ""), links
            )
            fix = _fix(
                str(r["card"]),
                str(r.get("field") or ""),
                component=where["component"],
                entity=where["entity"],
                section=where["section"] or str(r.get("section") or ""),
            )
        out.append(
            {
                "key": f"run:{key}",
                "stage": stage,
                "label": _sentence(str(r.get("label") or key)),
                "shown": str(r["shown"])
                if r.get("shown") is not None
                else _shown(r.get("value"), r.get("unit")),
                "provenance": "assumed",
                **_moves(True),
                "source": r.get("reason"),
                "fix": fix,
            }
        )
    return out


def _record_rows(chain: Mapping | None) -> list[dict]:
    """The assumptions of each stage's record. A record's ``moves_result``
    counts as measured only while the record is current (done and fresh); a
    stale or unchecked one keeps its assumptions, with the flag unknown."""
    out = []
    for st in (chain or {}).get("stages", []):
        stage = st["stage"]
        if st.get("status") == R.UNREADABLE:
            out.append(
                _unreadable(
                    f"{stage} stage record", stage, st.get("problem") or "unreadable"
                )
            )
            continue
        rec = st.get("record") or {}
        current = st.get("status") == R.DONE and st.get("freshness") == R.FRESH
        for a in rec.get("assumptions", []):
            if a.get("provenance") != _GAP:
                continue
            out.append(
                {
                    "key": f"record:{stage}:{a['item']}",
                    "stage": stage,
                    "label": _sentence(str(a["item"])),
                    "shown": _shown(a.get("value"), a.get("unit"))
                    if "value" in a
                    else "",
                    "provenance": a["provenance"],
                    **(_moves(a["moves_result"], RECORD) if current else _moves(None)),
                    "stale": not current,
                    "source": a.get("source"),
                    "fix": None,
                }
            )
    return out


def _check_rows(pq_check: tuple | None) -> list[dict]:
    """The gaps the recorded power-quality check carries (DC chain 46c,
    ``pq_record``), under the load stage for display only, each with the
    field that supplies it where the check named one. The record is compared
    with the live check only by the power-quality card (it needs the open
    network), so here its ``moves_result`` stays unknown and the row reads
    stale: over-reporting staleness, never under (GK A P6)."""
    record, problem = pq_check or (None, None)
    if problem:
        return [_unreadable("power-quality check record", "load", problem)]
    return [
        {
            "key": f"check:{a['key']}",
            "stage": "load",
            "label": _sentence(str(a["item"])),
            "shown": "",
            "provenance": a["provenance"],
            **_moves(None),
            "stale": True,
            "source": a.get("source"),
            "fix": a.get("fix"),
        }
        for a in (record or {}).get("assumptions", [])
        if a.get("provenance") == _GAP
    ]


def _conflicts(rows: list[dict]) -> None:
    """Rows of different sources that name the same input (the same label)
    with different values are each flagged with the other keys. Never merged."""
    by_label: dict[str, list[dict]] = {}
    for r in rows:
        if not r.get("unreadable") and r["shown"] and r["shown"] != _TEMPLATE_VALUE:
            by_label.setdefault(r["label"].strip().lower(), []).append(r)
    for group in by_label.values():
        if len({r["shown"] for r in group}) > 1:
            for r in group:
                r["conflicts_with"] = sorted(o["key"] for o in group if o is not r)


def merge_rows(
    *,
    ledger: Iterable[Any] | None = None,
    ledger_problem: str | None = None,
    dc_assumed: Iterable[str] | None = None,
    profile_ledger: Any = None,
    run_assumptions: Iterable[Any] | None = None,
    run_problem: str | None = None,
    chain: Mapping | None = None,
    links: frozenset[str] = frozenset(),
    dc_problem: str | None = None,
    pq_check: tuple | None = None,
) -> list[dict]:
    """Every assumption, one row each, moving rows first, then unknown, then
    not moving; within an impact the chain's stage order, then the label.

    Merge rule: a row's key starts with its source (``ledger:``, ``dc_assumed:``,
    ``load_profile:``, ``run:``, ``record:``, ``check:``), so two sources never overwrite
    each other; inside one source a later duplicate key wins (as
    ``record.ledger_index``). The same input named by two sources with
    different values keeps both rows, each flagged ``conflicts_with``.
    A source that is there but cannot be read gives an ``unreadable`` row."""
    parts = [
        [_unreadable("template ledger", "inputs", ledger_problem)]
        if ledger_problem
        else _ledger_rows(ledger, links),
        [_unreadable("data-centre set-up", "load", dc_problem)]
        if dc_problem
        else _dc_rows(dc_assumed),
        [_unreadable("load profile ledger", "load", "the stored ledger is not a list")]
        if profile_ledger is not None and not isinstance(profile_ledger, list)
        else _profile_rows(profile_ledger),
        [_unreadable("run assumptions", "planning", run_problem)]
        if run_problem
        else _run_rows(run_assumptions, links),
        _record_rows(chain),
        _check_rows(pq_check),
    ]
    merged: dict[str, dict] = {}
    for rows in parts:
        for row in rows:
            merged[row["key"]] = row
    out = list(merged.values())
    _conflicts(out)
    for r in out:  # one shape for every row: the readers never probe for a key
        r.setdefault("status", None)
        r.setdefault("stale", False)
        r.setdefault("unreadable", False)
        r.setdefault("conflicts_with", [])
    return sorted(
        out,
        key=lambda r: (
            _IMPACT_ORDER[r["moves_result"]],
            R.STAGES.index(r["stage"]),
            r["label"],
        ),
    )


def project_rows(
    project_dir,
    *,
    probe=None,
    run_rows: Iterable[Any] | None = None,
    run_problem: str | None = None,
    links: frozenset[str] = frozenset(),
) -> list[dict]:
    """The rows for a project. Reads files only; the run's fallbacks come from
    the caller (``run_rows``, read from the open network under its write epoch,
    never under the mutation lock: READ-EPOCH-1). ``probe`` lets stage records
    count as current."""
    from services import study_chain, template_marker
    from services.dc_assumed import with_assumed
    from services.study_chain import pq_record

    ledger, ledger_problem = study_chain._ledger(project_dir)
    marker = {}
    if not ledger_problem:
        marker = template_marker.read_marker(project_dir) or {}
    try:
        from project_templates import eh_templates as tpl
    except Exception:  # noqa: BLE001 - the template module is optional here
        tpl = None
    raw = marker.get("dc_load") if marker else None
    dc_problem = None
    if raw is not None and not isinstance(raw, dict):
        dc_problem, raw = "the stored data-centre set-up is not an object", None
    block = (with_assumed(marker, tpl).get("dc_load") if raw else None) or {}
    return merge_rows(
        dc_problem=dc_problem,
        links=links,
        ledger=ledger,
        ledger_problem=ledger_problem,
        dc_assumed=block.get("assumed"),
        profile_ledger=block.get("ledger"),
        run_assumptions=run_rows,
        run_problem=run_problem,
        chain=study_chain.chain_state(project_dir, probe),
        pq_check=pq_record.read(project_dir),
    )
