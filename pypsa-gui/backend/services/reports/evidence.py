"""
The evidence collector — one union over everything a study report may quote.

WP2 of docs/superpowers/plans/2026-09-28-llm-report-generation-increment-1.md;
the gap named in the feasibility assessment §1.1: ``build_study_report``
covers the adequacy surfaces, ``ReferenceDesignReport`` covers the Energy
Hub, and neither knows the other. This module joins them, plus the FMEA
worksheet's expert rows, into one ``Evidence`` that the generator (WP3),
the number audit, the figures (WP4) and the writer (WP5) all read.

Rules it holds to:

* **Pure.** The caller passes the dicts; nothing here touches the network,
  the result state or a file, so it is testable with fixtures alone.
* **Every section is present, established or not.** The adequacy sections
  keep their ``engine``/``fidelity``; the EH sections carry their
  ``status`` and ``note`` the same way. A section that has no input at all
  is ``not_established`` with the hint ``get_adequacy_results`` gives, so
  the omission is stated rather than silent.
* **Tables are built here, once, by code**, every cell through
  ``services.reports.formatting`` so ``None`` is "not established" and
  never 0 (ADR-0001). Each table names its ``source_path`` (a JSON pointer
  into the evidence) so the audit and the viewer can cite it.
* **The hash is a function of the evidence alone** — canonical JSON, floats
  to six significant digits, NaN/inf as null — so a report knows when the
  state it was written from has moved.
* **Slices are small.** ``slice_for`` gives a section's prompt its own
  payload, the headline and the disclosures that concern it, and nothing
  from any other section (assessment §7, decision 9).
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
from typing import Any, Literal

from pydantic import BaseModel, Field

from models.energy_hub import REPORT_SECTIONS
from services import figure_words as FW
from services.adequacy.study_report import (
    _SECTION_CAVEATS,
    _SECTION_QUESTION,
    SECTION_ORDER,
)
from services.adequacy.eh_report import CONNECTION_TOL_MW
from services.adequacy.grid_connection import stored_notes as battery_notes
from services.adequacy.eh_review import _stored_text
from services.adequacy.solve_basis import reason_text
from services.adequacy.lole_verdict import STAGES_UNREADABLE, finite, read_stages
from services.finance.irr_note import stored_notes
from services.flow_service import OFF_GRID_WORDS
from services.reports import formatting as F

# ── vocabulary ───────────────────────────────────────────────────────────

WORKSHEET_SECTION = "fmea_expert_rows"

# One id lives in both vocabularies: the EH stage ``frontier`` and the
# adequacy campaign's ``frontier`` study are different runs of the same
# engine. The EH one keeps the bare id (it is the report's first target);
# the adequacy one is keyed by its alias, and ``study_id`` keeps the name
# ``get_adequacy_results`` knows it by.
ADEQUACY_ALIASES: dict[str, str] = {"frontier": "adequacy_frontier"}


def adequacy_section_id(study_id: str) -> str:
    """The evidence key of an adequacy surface (``SECTION_ORDER`` name)."""
    return ADEQUACY_ALIASES.get(study_id, study_id)


ADEQUACY_SECTION_IDS: tuple[str, ...] = tuple(
    adequacy_section_id(s) for s in SECTION_ORDER)

SectionKind = Literal["eh", "adequacy", "worksheet", "investment", "island", "grid_readiness", "grid_risk",
                      "integrated_design", "template_ledger", "network", "harness_run", "study_method", "study_limitations", "study_inputs", "study_load",
                      "study_time_base", "study_ram_rbd", "study_ram_fmeca", "study_ram_spofs", "study_ram_basis",
                      "study_recommendations"]
SectionStatus = Literal["ok", "not_established", "skipped"]

SECTION_TITLES: dict[str, str] = {
    # Energy Hub (REPORT_SECTIONS order).
    "target": "Availability target and achieved adequacy",
    "certification": "Reliability check (sequential Monte Carlo)",
    "cost": "Cost at target",
    "frontier": "Cost-vs-availability frontier",
    "sizing": "Sizing of the least-cost plan",
    "redundancy": "Redundancy options",
    "levers": "Optimisation levers",
    "dtc": "Critical-load (DtC) stress",
    "fmea_top": "Residual failure modes (FMEA top-N)",
    "tea": "Techno-economic summary (LCOE / LCOH)",
    "gates": "Dynamics gates",
    "multi_energy": "Multi-energy adequacy",
    # Adequacy surfaces (SECTION_ORDER).
    "adequacy": "Enforced reliability target (LP proxy)",
    "reserve_margin": "Firm-capacity reserve margin",
    "mc": "Sequential Monte-Carlo LOLE/EUE",
    "copt": "COPT screening",
    "adequacy_frontier": "Cost-of-reliability frontier (adequacy campaign)",
    "coupling_loop": "Coupling loop (ENS-cap lever)",
    "margin_loop": "Margin loop (firm-capacity lever)",
    "fmea_sweep": "Contingency sweep (FMEA classes B/C)",
    # Worksheet.
    WORKSHEET_SECTION: "Expert-entered failure modes (class D)",
    # The investment case and the island (control) chapters (D8).
    "investment_case": "Investment case",
    "island": "Islanding and control",
    "grid_readiness": "Grid readiness (screening)",
    "grid_risk": "Grid risk to production",
    "integrated_design": "Integrated design",
    "template_ledger": "Template assumptions",
    "study_method": "Method and stage pipeline",
    "study_limitations": "Limitations",
    "study_inputs": "Inputs and assumptions",
    "study_load": "High-resolution load and BESS requirements",
    "study_time_base": "Time base and fidelity",
    "study_ram_rbd": "Reliability block diagram",
    "study_ram_fmeca": "Failure modes and criticality (FMECA)",
    "study_ram_spofs": "Single points of failure",
    "study_ram_basis": "Appendix: basis of the reliability work",
    "study_recommendations": "Findings and recommendations",
    # The network-study chapters (LC-21 option A, ``network_chapters``).
    "model_summary": "Model summary",
    "headline_results": "Headline results",
    "capacity": "Capacity",
    "dispatch": "Dispatch",
    "prices_costs": "Prices and costs",
    "emissions": "Emissions",
    "load_flow": "Load flow",
    "harness_run": "How this study was run",
}

# Why a surface can be empty — the sentences ``get_adequacy_results`` gives
# (``services.chat_tools._ADEQUACY_NO_DATA_HINTS``), copied rather than
# imported: that module pulls FastAPI and the network singleton at import,
# and this one must stay importable without either.
NO_DATA_HINTS: dict[str, str] = {
    "copt": (
        "the COPT engine found no dispatchable fleet to convolve — add "
        "conventional generators, or check that outage rates are set"
    ),
    "fmea_sweep": "no class-B/C contingency sweep has run in this session",
    "frontier": "no cost-vs-availability study has run in this session",
    "mc": "no sequential Monte-Carlo study has run in this session",
    "coupling_loop": "no coupling loop has run in this session",
    "margin_loop": "no margin loop has run in this session",
    "adequacy": (
        "nothing has been solved, or the last solve ran without a "
        "reliability target"
    ),
    "reserve_margin": (
        "nothing has been solved, the last solve set no reserve margin, or "
        "it produced no dispatch to judge one against"
    ),
    "eh_reference_design": (
        "no Energy Hub ReferenceDesignReport has been stored — run the "
        "study first (the Goal step in Guided, Results → Reliability in Expert)"
    ),
    WORKSHEET_SECTION: "no expert (class-D) rows have been entered in the "
                       "FMEA worksheet",
}

# What a reader sees in place of the hashed "eh_reference_design" note above.
# The note itself stays as master hashes it, so `evidence_hash` of a stored
# report is unchanged (MASTER-FIXTURE-IMMUTABLE-1); `assemble` swaps the
# wording at render time.
NO_STUDY_HINT_DISPLAY = (
    "no reliability study has been stored. Run it from the Goal step in "
    "Guided, or from Results, Reliability in Expert"
)

NOTHING_MEASURED_DISCLOSURE = (
    "Nothing was measured: no reliability surface and no Energy Hub "
    "reference design were found in this session, so every section of this "
    "report is not established and no number in it may be quoted."
)

HEADLINE_KEYS: tuple[str, ...] = (
    "archetype", "ens_cap_permyriad", "achieved_ens_permyriad",
    "achieved_shed_hours", "mc_lole_h", "cost_at_target_eur", "period_basis",
    "excludes_shed_cost", "tea", "gates", "pack_hash", "assumptions_hash",
)

# tea / gates are blocks on the report even when their section is empty;
# the WP0 writer treats a present block as established evidence, so do we.
_BLOCK_SECTIONS = ("tea", "gates")

_MAX_CELL_CHARS = 200


# ── models ───────────────────────────────────────────────────────────────


class EvidenceTable(BaseModel):
    """One code-rendered table; every cell already a string."""

    table_id: str
    columns: list[str]
    rows: list[list[str]]
    caption: str | None = None
    source_path: str


class NumberFact(BaseModel):
    """A numeric leaf the prose may quote, with where it came from."""

    path: str
    value: float | int | bool
    unit: str | None = None


class EvidenceSection(BaseModel):
    section_id: str
    title: str
    kind: SectionKind
    status: SectionStatus
    note: str | None = None
    engine: str | None = None
    fidelity: str | None = None
    payload: dict[str, Any] | None = None
    # Where a reader can re-read it: the adequacy study name for
    # ``get_adequacy_results``, the EH report key, or the worksheet file.
    study_id: str | None = None
    source: str | None = None


class Evidence(BaseModel):
    sections: dict[str, EvidenceSection] = Field(default_factory=dict)
    headline: dict[str, Any] = Field(default_factory=dict)
    pipeline: dict[str, Any] | None = None
    objective: str | None = None
    campaign: dict[str, Any] | None = None
    required_disclosures: list[str] = Field(default_factory=list)
    not_established: list[str] = Field(default_factory=list)
    evidence_gaps: list[dict[str, Any]] = Field(default_factory=list)
    tables: dict[str, EvidenceTable] = Field(default_factory=dict)
    # A plant with no load (template-e2e 27): the report has no reliability chapters.
    # Not serialised, so every other report's evidence and hash stay byte-equal.
    no_reliability: bool = Field(default=False, exclude=True)
    # `ReportDocument.figures_format` of a report made from this evidence. Not serialised, so it is
    # in no hash.
    figures_format: int | None = Field(default=None, exclude=True)


# ── sections ─────────────────────────────────────────────────────────────


def _provenance(payload: dict | None) -> tuple[str | None, str | None]:
    """Engine + fidelity as the payload states them (top level or result)."""
    if not isinstance(payload, dict):
        return None, None
    engine, fidelity = payload.get("engine"), payload.get("fidelity")
    result = payload.get("result")
    if isinstance(result, dict):
        engine = engine or result.get("engine")
        fidelity = fidelity or result.get("fidelity")
    return (str(engine) if engine else None,
            str(fidelity) if fidelity else None)


def _missing(section_id: str, kind: SectionKind, hint: str, *,
             study_id: str | None = None,
             source: str | None = None) -> EvidenceSection:
    return EvidenceSection(
        section_id=section_id, title=SECTION_TITLES.get(section_id, section_id),
        kind=kind, status="not_established", note=hint, study_id=study_id,
        source=source)


def _adequacy_sections(study_report: dict | None) -> dict[str, EvidenceSection]:
    rows = {}
    if isinstance(study_report, dict):
        for row in study_report.get("sections") or []:
            if isinstance(row, dict) and row.get("id"):
                rows[row["id"]] = row
    out: dict[str, EvidenceSection] = {}
    for study_id in SECTION_ORDER:
        section_id = adequacy_section_id(study_id)
        source = f"get_adequacy_results('{study_id}')"
        row = rows.get(study_id)
        hint = NO_DATA_HINTS.get(study_id, "not run in this session")
        if row is None:
            out[section_id] = _missing(section_id, "adequacy", hint,
                                       study_id=study_id, source=source)
            continue
        if row.get("status") != "ok" or not isinstance(row.get("payload"), dict):
            reason = row.get("reason") or hint
            out[section_id] = _missing(section_id, "adequacy", str(reason),
                                       study_id=study_id, source=source)
            continue
        payload = copy.deepcopy(row["payload"])
        engine, fidelity = _provenance(payload)
        note = row.get("caveat") or _SECTION_CAVEATS.get(study_id)
        if row.get("provenance_note"):
            note = f"{note}. {row['provenance_note']}" if note \
                else row["provenance_note"]
        out[section_id] = EvidenceSection(
            section_id=section_id, title=SECTION_TITLES.get(section_id, section_id),
            kind="adequacy", status="ok", note=note,
            engine=row.get("engine") or engine,
            fidelity=row.get("fidelity") or fidelity, payload=payload,
            study_id=study_id, source=source)
    return out


def _eh_sections(eh_report: dict | None) -> dict[str, EvidenceSection]:
    out: dict[str, EvidenceSection] = {}
    if not isinstance(eh_report, dict):
        for section_id in REPORT_SECTIONS:
            out[section_id] = _missing(
                section_id, "eh", NO_DATA_HINTS["eh_reference_design"],
                source=f"eh_reference_design.sections.{section_id}")
        return out
    sections = eh_report.get("sections") or {}
    completeness = eh_report.get("completeness") or {}
    for section_id in REPORT_SECTIONS:
        state = sections.get(section_id) or {}
        status = completeness.get(section_id) or state.get("status") \
            or "not_established"
        if status not in ("ok", "not_established", "skipped"):
            status = "not_established"
        payload = state.get("payload")
        block = eh_report.get(section_id) if section_id in _BLOCK_SECTIONS \
            else None
        if status == "ok" and not isinstance(payload, dict) and isinstance(
                block, dict):
            payload = block
        if status == "ok" and not isinstance(payload, dict):
            status = "not_established"
        note = state.get("note")
        if status != "ok" and not note:
            note = F.fmt_status(status)
        payload = copy.deepcopy(payload) if status == "ok" else None
        engine, fidelity = _provenance(payload)
        out[section_id] = EvidenceSection(
            section_id=section_id, title=SECTION_TITLES[section_id], kind="eh",
            status=status, note=str(note) if note else None,
            engine=engine, fidelity=fidelity, payload=payload,
            source=f"eh_reference_design.sections.{section_id}")
    return out


def _worksheet_section(worksheet: dict | None) -> EvidenceSection:
    rows = list((worksheet or {}).get("manual_rows") or [])
    source = "adequacy_worksheet.manual_rows"
    if not rows:
        return _missing(WORKSHEET_SECTION, "worksheet",
                        NO_DATA_HINTS[WORKSHEET_SECTION], source=source)
    return EvidenceSection(
        section_id=WORKSHEET_SECTION, title=SECTION_TITLES[WORKSHEET_SECTION],
        kind="worksheet", status="ok", source=source,
        note=("rows entered by the analyst in the FMEA worksheet; engine "
              "'expert', fidelity 'expert_judgement' — never an engine's "
              "provenance"),
        engine="expert", fidelity="expert_judgement",
        payload={
            "manual_rows": copy.deepcopy(rows),
            "overlays": copy.deepcopy(dict((worksheet or {}).get("overlays") or {})),
            "version": (worksheet or {}).get("version"),
        })


def _headline(eh_report: dict | None) -> dict[str, Any]:
    if not isinstance(eh_report, dict):
        return {}
    headline = {key: copy.deepcopy(eh_report.get(key)) for key in HEADLINE_KEYS}
    if not isinstance(headline["tea"], dict):  # an odd value in a stored report counts as absent
        headline["tea"] = None
    if isinstance(note := eh_report.get("cost_note"), str) and note:  # why the cost at target is withheld
        headline["cost_note"] = note
    # Only where there is some, so a report without battery wear keeps its content and hash.
    if isinstance(wear := eh_report.get("battery_wear_eur"), (int, float)) and wear:
        headline["battery_wear_eur"] = wear
    return headline


_PERIOD_BASIS = {"npv_multi_period": "NPV-discounted multi-period"}


def _period_basis(value: Any) -> str:
    """A cost basis in words: a multi-period total is discounted, say so."""
    return _PERIOD_BASIS.get(value, F.fmt_text(value))


def _shed_unit(payload: dict) -> str:
    """The solve weighs shed hours by each period's years, so only a one-period study's count is per year."""
    return "h, sum over all years of the horizon" if payload.get("period_basis") == "npv_multi_period" else "h/yr"


# ── disclosures and the negative space ───────────────────────────────────


def _eh_disclosures(sections: dict[str, EvidenceSection],
                    headline: dict[str, Any]) -> list[str]:
    """The EH engines' own standing warnings and notes, read never asserted."""
    out: list[str] = []
    if headline.get("cost_at_target_eur") is not None:
        out.append(
            f"The cost at target ({F.fmt_number(headline['cost_at_target_eur'], unit='€')}) "
            f"is on a {_period_basis(headline.get('period_basis'))} basis and "
            f"excludes the cost of load shedding; do not add a VoLL term to it.")
    for section_id in REPORT_SECTIONS:
        section = sections.get(section_id)
        if section is None or section.status != "ok" or not section.payload:
            continue
        payload = section.payload
        for key in ("warning", "note", "copt_fidelity_note"):
            text = payload.get(key)
            if text:
                out.append(f"{section_id} — the engine's own standing note, "
                           f"which travels with this result: {text}")
        class_b = payload.get("class_b") if section_id == "fmea_top" else None
        if isinstance(class_b, dict) and class_b.get("status") not in (None, "run"):
            line = (f"fmea_top — the class-B Link sweep was "
                    f"{F.fmt_status(class_b.get('status'))}")
            if class_b.get("reason"):
                line += f": {class_b['reason']}"
            out.append(line + ".")
    tea = headline.get("tea")
    if isinstance(tea, dict) and tea.get("lcoh_note") \
            and tea.get("lcoh_eur_per_kg") is None:
        out.append(f"tea — {tea['lcoh_note']}")
    return out


#: Chapters shown to a reader but outside the evidence hash (DC chain 33): the Study chain's stage state
#: depends on whether the network is open, so it must not make a saved report read "evidence changed", and
#: a report saved before these chapters existed stays current (MASTER-FIXTURE-IMMUTABLE-1).
DISPLAY_ONLY_KINDS = ("study_method", "study_limitations", "study_inputs", "study_load", "study_time_base",
                      "study_ram_rbd", "study_ram_fmeca", "study_ram_spofs", "study_ram_basis",
                      "study_recommendations")


def _not_established(sections: dict[str, EvidenceSection]) -> list[str]:
    out: list[str] = []
    for section in sections.values():
        if section.status == "ok" or section.kind in DISPLAY_ONLY_KINDS:
            continue
        if section.kind == "adequacy":
            study_id = section.study_id or section.section_id
            question = _SECTION_QUESTION.get(study_id, section.title)
            out.append(f"{question} — not established ({study_id} "
                       f"was never run in this session: {section.note})")
        else:
            out.append(f"{section.title} — {F.fmt_status(section.status)}"
                       f" ({section.note})")
    return out


# ── tables ───────────────────────────────────────────────────────────────


def _cell(value: Any) -> str:
    """A generic payload leaf as a table cell."""
    if isinstance(value, (dict, list, tuple)):
        text = json.dumps(value, default=str, separators=(",", ":"))
        if len(text) > _MAX_CELL_CHARS:
            text = text[:_MAX_CELL_CHARS - 1] + "…"
        return text
    if value is None or isinstance(value, (bool, int, float)):
        return F.fmt_number(value)
    return F.fmt_text(value)


def _kv(table_id: str, rows: list[tuple[str, str]], caption: str | None,
        source_path: str) -> EvidenceTable:
    return EvidenceTable(table_id=table_id, columns=["Item", "Value"],
                         rows=[[k, v] for k, v in rows], caption=caption,
                         source_path=source_path)


def _headline_shortfall(headline: dict[str, Any], certification: dict) -> str:
    """The hours the goal is held against: the worst period's on a staged plan
    (E4-11), with the average behind it."""
    average = F.fmt_number(headline.get("mc_lole_h"), unit=FW.unit("expected_shortfall"), digits=2)
    read = read_stages(certification)
    if read is None:
        return STAGES_UNREADABLE
    worst = read[1]
    if worst is None:
        return average
    hours = F.fmt_number(worst.get("lole_h_per_year"), unit=FW.unit("expected_shortfall"), digits=2)
    return f"{hours} in the {worst['period']} period, the worst ({average} on average over the plan)"


def _t_headline(headline: dict[str, Any], certification: dict | None = None,
                cost_note: str | None = None) -> EvidenceTable:
    """``cost_note``: the cost section's note, why it has no figure."""
    tea = headline.get("tea") or {}
    cost = F.fmt_number(headline.get("cost_at_target_eur"), unit="€")
    if cost != F.NOT_ESTABLISHED:
        cost += (f" ({_period_basis(headline.get('period_basis'))}; "
                 f"excludes load-shedding cost)")
        if headline.get("battery_wear_eur"):
            cost += (f"; {F.fmt_number(headline['battery_wear_eur'], unit='€')} of it is the wear of battery "
                     "cells, not a payment")
    elif headline.get("cost_note"):
        cost = headline["cost_note"].removeprefix("The cost at target is ")
    elif cost_note:
        cost = cost_note
    lcoh = F.fmt_number(tea.get("lcoh_eur_per_kg"), unit="€/kg", digits=2)
    if lcoh == F.NOT_ESTABLISHED and tea.get("lcoh_note"):
        lcoh = f"{F.NOT_ESTABLISHED} — {tea['lcoh_note']}"
    rows = [
        ("Archetype", F.fmt_text(headline.get("archetype"))),
        ("ENS cap (‱ of demand)", F.fmt_number(headline.get("ens_cap_permyriad"), digits=2)),
        ("Achieved ENS (‱ of demand)", F.fmt_number(headline.get("achieved_ens_permyriad"), digits=2)),
        (f"Achieved shed hours ({_shed_unit(headline)})", F.fmt_number(headline.get("achieved_shed_hours"), digits=1)),
        (FW.label("expected_shortfall"), _headline_shortfall(headline, certification or {})),
        ("Cost at target", cost),
        # eh_report's TEA figure: cost at target / served energy, not the investment-case LCOE
        (FW.name("study_cost_per_mwh"),
         _study_cost_per_mwh(tea)),
        ("LCOH", lcoh),
        ("Pack hash", F.fmt_text(headline.get("pack_hash"))),
        ("Assumptions hash", F.fmt_text(headline.get("assumptions_hash"))),
    ]
    return _kv("headline", rows, "Headline results of the reference design",
               "/headline")


def _t_completeness(sections: dict[str, EvidenceSection]) -> EvidenceTable:
    rows = [[sections[name].title, F.fmt_status(sections[name].status)]
            for name in REPORT_SECTIONS]
    return EvidenceTable(
        table_id="completeness", columns=["Section", "Status"], rows=rows,
        caption="What this study established, and what it did not",
        source_path="/sections")


def _t_adequacy_sections(sections: dict[str, EvidenceSection]) -> EvidenceTable:
    rows = []
    for name in SECTION_ORDER:
        s = sections[adequacy_section_id(name)]
        rows.append([
            name, _SECTION_QUESTION.get(name, s.title), F.fmt_status(s.status),
            F.fmt_text(s.engine), F.fmt_text(s.fidelity), F.fmt_text(s.note),
        ])
    return EvidenceTable(
        table_id="adequacy_sections",
        columns=["Section", "Question", "Status", "Engine", "Fidelity",
                 "Caveat / reason"],
        rows=rows,
        caption="Reliability surfaces of this session, each with its engine "
                "and fidelity — a screening convolution, an LP proxy and a "
                "sampler are not interchangeable",
        source_path="/sections")


def _open_interval(ci, unit: str) -> str:
    """A LOLE interval; a missed goal's range is open at the top (E4-32)."""
    if isinstance(ci, (list, tuple)) and len(ci) == 2 and ci[1] is None and finite(ci[0]) is not None:
        return f"above {F.fmt_number(ci[0], digits=2)} {unit}"
    return F.fmt_ci(ci, unit=unit)


def _battery_rows(payload: dict) -> list[tuple[str, str]]:
    """BATTERY-RELIEF-2: how the study counts the batteries, and the figure the
    other way where it differs; no row without a battery."""
    batteries = payload.get("batteries")
    notes = battery_notes(batteries)
    if not notes:
        return []
    rows = [("Batteries after a failure", F.fmt_text(" ".join(notes)))]
    beside = batteries.get("beside")
    names = {"battery_help": "with the batteries' help", "without_control": "without the control"}
    which = beside.get("id") if isinstance(beside, dict) else None
    if isinstance(which, str) and which in names:
        rows.append((f"{FW.name('expected_shortfall')}, {names[which]}",
                     F.fmt_number(beside.get("lole_h_per_year"), unit=FW.unit("expected_shortfall"), digits=2)))
    return rows


#: A period's stored word in the words of the results page (UX (68)).
_GOAL_WORDS = {"pass": "goal reached", "fail": "goal not reached", "inconclusive": "not decided"}


def _stage_rows(payload: dict) -> list[tuple[str, str]]:
    """One row per period of a staged plan; the one the verdict comes from says so."""
    read = read_stages(payload)
    if read is None:
        return [("Periods", STAGES_UNREADABLE)]
    stages, worst = read
    worst = worst and worst["period"]
    # On assumed failure data the hours are one case's; the report's ranges stand without brackets.
    said = payload.get("assumed_ranges")
    note = said.get("stages_note") if isinstance(said, dict) else None
    note = _stored_text(note, 300).replace(" in brackets", "") if stages else ""
    return [
        (f"Period {s.get('period')}" + (" (worst, gives the verdict)" if s.get("period") == worst else ""),
         f"{F.fmt_number(s.get('lole_h_per_year'), unit='h/yr', digits=2)}, "
         f"{_open_interval(s.get('lole_ci_h_per_year'), 'h/yr')}, "
         f"over {s['years']:.3g} {'year' if s['years'] == 1 else 'years'}"
         + (f": {_GOAL_WORDS.get(s['verdict'], 'not checked')}" if s.get("verdict") else ""))
        for s in stages
    ] + ([("Periods, on assumed failure data", note)] if note else [])


def _t_certification(payload: dict) -> EvidenceTable:
    # The sampler's interval and EUE count the whole horizon; the LOLE and its target are per year.
    years, ci = finite(payload.get("horizon_years")) or 0.0, payload.get("lole_ci")
    ends = [finite(x) for x in ci] if isinstance(ci, (list, tuple)) and len(ci) == 2 else []
    # Only the top may be open, and only when it is stored so.
    ci = None if None in ends and not (ends[0] is not None and ci[1] is None) or not ends else [
        None if x is None else x / years if years > 0 else x for x in ends]
    whole = f" over {years:g} years" if years > 0 and years != 1 else ""
    # E4-11: no verdict stands on periods that cannot be read.
    verdict = None if read_stages(payload) is None else payload.get("verdict")
    average = " on average over the plan" if payload.get("stages") else ""
    rows = [
        ("Metric", F.fmt_text(payload.get("metric"))),
        ("Target LOLE", F.fmt_number(payload.get("target_lole_h"), unit="h/yr", digits=2)),
        (FW.name("expected_shortfall"),
         F.fmt_number(payload.get("mc_lole_h"), unit=FW.unit("expected_shortfall"), digits=2)
         + average),
        ("LOLE interval", _open_interval(ci, "h/yr" if years > 0 else "h over the whole horizon")
         + (average if ci and years > 0 else "")),
        # E4-11: a staged plan is judged period by period; the figure above is the average.
        *_stage_rows(payload),
        (f"EUE{whole}", F.fmt_number(payload.get("eue_mwh"), unit="MWh", digits=1)),
        (f"EUE interval{whole}", F.fmt_ci(payload.get("eue_ci"), unit="MWh", digits=1)),
        ("Draws (sampled / at the first look)" if "limit_draws" in payload
         else "Draws (sampled / requested)",
         f"{F.fmt_number(payload.get('n_samples'))} / "
         f"{F.fmt_number(payload.get('draws_requested'))}"),
        ("Converged", F.fmt_number(payload.get("converged"))),
        ("ENS target met by the plan", F.fmt_number(payload.get("ens_met"))),
        ("Verdict", F.fmt_text(verdict)),
        ("Engine / fidelity",
         f"{F.fmt_text(payload.get('engine'))} / {F.fmt_text(payload.get('fidelity'))}"),
    ]
    clock = payload.get("clock")
    if isinstance(clock, dict):  # E4-03: only when a step is not one hour
        notes = clock.get("notes")
        notes = notes if isinstance(notes, list) else []
        rows.append(("Time steps", F.fmt_text(
            " ".join(x for x in notes if isinstance(x, str)))))
    rows += _battery_rows(payload)
    if payload.get("repair_note"):
        rows.append(("Longest repair", F.fmt_text(payload["repair_note"])))
    return _kv("certification", rows,
               "MC LOLE reliability check of the fixed plan (sampled: the "
               "interval travels with the mean)",
               "/sections/certification/payload")


def _t_frontier(payload: dict) -> EvidenceTable:
    knee = payload.get("knee_index")
    rows = []
    for i, pt in enumerate(payload.get("points") or []):
        pt = pt if isinstance(pt, dict) else {}
        point = pt.get("point") or {}
        status = F.fmt_text(pt.get("status"))
        if knee is not None and i == knee:
            status += " (knee)"
        rows.append([
            F.fmt_number(pt.get("target_permyriad"), digits=2),
            status,
            (f"Not established: {why}" if (why := reason_text(pt.get("cost_reason")))
             else F.fmt_number(point.get("total_system_cost_eur"), unit="€")),
            F.fmt_number(point.get("achieved_ens_mwh")),
            F.fmt_number(point.get("achieved_shed_hours"), digits=1),
        ])
    return EvidenceTable(
        table_id="frontier",
        columns=["Target (‱)", "Status", "Total system cost", "ENS (MWh)",
                 f"Shed hours ({_shed_unit(payload)})"],
        rows=rows,
        caption=(f"Cost of reliability, one full expansion solve per target; "
                 f"{_period_basis(payload.get('period_basis'))}; excludes "
                 f"load-shedding cost; VoLL "
                 f"{F.fmt_number(payload.get('voll_eur_per_mwh'), unit='€/MWh')}"
                 + (f". {F.fmt_text(note)}" if (note := payload.get("reserves_note")) else "")),
        source_path="/sections/frontier/payload/points")


#: The key only a sizing payload that leaves the grid supply and the product
#: slacks out of the total carries (issue template-e2e 20). An older stored
#: payload lacks it and renders as it always did (GK A 33 S4).
NEW_SIZING_KEY = "grid_connection_mw"


def _and(items: list[str]) -> str:
    """"2030", "2030 and 2035", "2027, 2030 and 2035"."""
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}"


def _connection_cell(payload: dict) -> str:
    """The connection's limit and the peak import checked against it, its
    figures apart by "·"; the refusal's own sentence where the network fixes
    no limit, never a number (issue template-e2e 20, UX 34, GK A 40 P3). The
    verdict is the payload's (``peak > limit + 1e-6``); only the excess's
    words round, and every period over the limit is named."""
    check = payload.get("connection_check")
    if check == "unbounded":
        return ("unbounded connection: a grid generator sits at the point of "
                "connection with no import link, so no limit applies")
    if check == "off_grid":
        # A tie that carries no power, in te 18's words (template-e2e 51).
        return OFF_GRID_WORDS
    limit = payload.get("grid_connection_mw")
    if limit is None:
        return ("Not established: "
                f"{payload.get('grid_connection_refusal') or 'the network sets no connection limit.'}")
    breaches = payload.get("grid_connection_breaches")
    if breaches is not None and not _breaches_readable(breaches):
        # A stored payload in no shape this reads: said, never raised (GK A 46).
        return BREACHES_UNREADABLE
    cell = F.fmt_number(limit, unit="MW", digits=1)
    if breaches is not None:
        # A limit that moves over time: its largest value, checked per hour
        # (GK A 46 T1); each period over it at its worst hour.
        cell = f"up to {cell}"
    peak = payload.get("grid_import_peak_mw")
    if peak is None or check not in ("within", "exceeds"):
        return cell
    each = _each_period_cell(payload, breaches)
    if each is not None:
        return each
    cell += f" · peak import {F.fmt_number(peak, unit='MW', digits=1)}"
    if check == "within":
        return cell + " · within the limit"
    if breaches is not None:
        return cell + "".join(f" · {_breach_words(b)}" for b in breaches)
    cell += f" · exceeds the limit {_excess_words(peak - limit)}"
    over = [k for k, v in (payload.get("grid_import_peak_by_period") or {}).items()
            if v > limit + CONNECTION_TOL_MW]
    return cell + (f" · in {_and(over)}" if over else "")


def _each_period_cell(payload: dict, breaches) -> str | None:
    """A staged plan whose limit moves: each period's peak against that period's own limit, never the
    overall peak against the largest limit (coherence 07, S19). None where either per-period figure is missing."""
    limits = payload.get("grid_connection_by_period")
    peaks = payload.get("grid_import_peak_by_period")
    if breaches is None or not limits or not peaks:
        return None
    periods = [p for p in sorted(limits, key=lambda k: (len(str(k)), str(k))) if p in peaks]
    if not periods:
        return None
    cell = " · ".join(f"{p}: peak import {F.fmt_number(peaks[p], unit='MW', digits=1)} "
                      f"of {F.fmt_number(limits[p], unit='MW', digits=1)}" for p in periods)
    if payload.get("connection_check") == "within":
        return cell + " · within each period's limit"
    return cell + "".join(f" · {_breach_words(b)}" for b in breaches)


def _excess_words(excess: float) -> str:
    # Rounded first: 40.05 - 40 is 0.04999..., an excess of 0.05 all the same.
    excess = round(excess, 9)
    return ("by less than 0.1 MW" if excess < 0.05 else
            f"by {F.fmt_number(excess, unit='MW', digits=1)}")


#: The connection cell for a stored breach list this can't read.
BREACHES_UNREADABLE = "Not established: the stored connection check can't be read."


def _breaches_readable(breaches) -> bool:
    """Each breach a ``{period, at, margin_mw}`` with a numeric margin."""
    return isinstance(breaches, list) and all(
        isinstance(b, dict)
        and isinstance(b.get("at"), str)
        and isinstance(b.get("margin_mw"), (int, float))
        and not isinstance(b.get("margin_mw"), bool)
        and (b.get("period") is None or isinstance(b.get("period"), str))
        for b in breaches)


def _breach_words(b: dict) -> str:
    """One period over a moving limit: "exceeds the limit in 2040 by 2.0 MW
    at 1 Jan 01:00" (on one period, no period and "1 Jan 2030, 01:00")."""
    where = f" in {b['period']}" if b.get("period") else ""
    return f"exceeds the limit{where} {_excess_words(b['margin_mw'])} at {b['at']}"


def _slack_rows(payload: dict) -> list[list[str]]:
    """A product's shortfall or buy-in that delivered energy: its own row,
    never in the total and never hidden (GK A 33 S3). Its size and energy in
    their bus's units, and the horizon the energy is over (never discounted,
    unlike the cost)."""
    words = {"shortfall": "Shortfall", "buy_in": "Bought in"}
    horizon = payload.get("horizon")
    over = (f"over the horizon ({horizon})" if horizon else "over the horizon") + ", undiscounted"
    rows = []
    for s in payload.get("product_slacks") or []:
        energy, note = s.get("energy"), reason_text(s.get("energy_note"))
        if not note and (energy is None or abs(energy) < 1e-9):
            continue
        rows.append([f"{words.get(s.get('process_role'), s.get('process_role'))}, "
                     f"{s.get('carrier') or s.get('name')} (not counted)",
                     f"{F.fmt_number(s.get('p_nom'), unit=s.get('unit'), digits=1)} · "
                     + (note if note else
                        f"{F.fmt_number(energy, unit=s.get('energy_unit'), digits=1)} {over}")])
    for line in payload.get("grid_supply_counted") or []:
        rows.append(["Grid supply counted", str(line)])
    return rows


def _t_sizing(payload: dict) -> EvidenceTable:
    """Installed capacity by carrier and its total: the site's own
    generation. The grid connection's limit rides below, not summed: the
    supply behind it is a placeholder price source (issue template-e2e 20)."""
    by_carrier = payload.get("by_carrier") or {}
    rows = [[str(k), F.fmt_number(v, unit="MW", digits=1)]
            for k, v in by_carrier.items()]
    rows.append(["Total", F.fmt_number(payload.get("total_p_nom_mw"),
                                       unit="MW", digits=1)])
    if NEW_SIZING_KEY in payload:
        rows.append(["Grid connection (import limit, not counted)", _connection_cell(payload)])
        rows += _slack_rows(payload)
    caption = "Installed capacity of the least-cost plan by carrier"
    if NEW_SIZING_KEY in payload:
        # A report stored before the key existed counted the grid supply:
        # only a payload that left it out says so, and an old one renders as
        # it did (GK A 33 S4).
        caption += (": the site's own generation. Not counted: the grid supply "
                    "behind the connection, a product's buy-in or shortfall, "
                    "and load shedding")
    return EvidenceTable(
        table_id="sizing", columns=["Carrier", "Installed capacity"],
        rows=rows, caption=caption, source_path="/sections/sizing/payload")


#: ``componentLabel`` (frontend ``utils/componentLabels.ts``) for the sized
#: classes: the Kind cell reads as Guided and Expert's.
_KIND = {"Generator": "Generator", "StorageUnit": "Storage", "Link": "Link", "Store": "Store"}
#: A power unit's stock unit (``SizedDesignTable.STOCK_OF``).
_STOCK_OF = {"MW": "MWh", "t/h": "t"}


def _ui_num(v: float) -> str:
    """``SizedDesignTable.num``: en-GB grouping, at most two decimals, no
    trailing zeros; a solver's -0 or 1e-9 reads 0."""
    from decimal import ROUND_HALF_UP, Decimal

    if abs(v) < 0.005:
        v = 0.0
    d = Decimal(repr(float(v))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    text = f"{d:,.2f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def _ui_with_unit(v: float, unit: str | None) -> str:
    return f"{_ui_num(v)} {unit}" if unit else _ui_num(v)


def _sized_built(a: dict) -> str:
    """The Built cell, as ``SizedDesignTable.sizedBuilt`` writes it."""
    unit = a.get("unit")
    if a.get("component") == "Store":
        mwh = a.get("built_mwh")
        if mwh is None:
            return "not reported"
        return "none built" if abs(mwh) < 0.005 else _ui_with_unit(mwh, unit)
    mw = a.get("built_mw")
    if mw is None:
        return "not reported"
    if abs(mw) < 0.005:
        return "none built"
    power = _ui_with_unit(mw, unit)
    if a.get("component") != "StorageUnit" or a.get("built_mwh") is None:
        return power
    hours = f" ({_ui_num(a['max_hours'])} h)" if a.get("max_hours") is not None else ""
    stock = _STOCK_OF.get(unit) if unit else None
    return f"{power} · {_ui_with_unit(a['built_mwh'], stock)}{hours}"


def _sized_range(a: dict) -> str:
    """The Allowed range cell, as ``SizedDesignTable.sizedRange`` writes it."""
    unit = a.get("unit")
    store = a.get("component") == "Store"
    lo = a.get("min_mwh" if store else "min_mw")
    hi = a.get("max_mwh" if store else "max_mw")
    if hi is not None:
        return f"up to {_ui_with_unit(hi, unit)}" if lo is None \
            else f"{_ui_num(lo)}–{_ui_with_unit(hi, unit)}"
    if lo is not None and lo > 0:
        return f"at least {_ui_with_unit(lo, unit)}"
    return "no limit"


def sized_rows(assets: list[dict]) -> list[dict]:
    """The sized assets in the order every view lists them: by stage (a
    staged build's period), then as the network lists them."""
    return sorted(assets, key=lambda a: a.get("stage") or 0)


def _t_sized_assets(payload: dict) -> EvidenceTable:
    """Every asset the study sized, with what it built (issue template-e2e
    20): the rows and figures Guided and Expert's sized-design table shows,
    with a Period column (the build year) on a staged template."""
    assets = sized_rows([a for a in payload.get("assets") or [] if isinstance(a, dict)])
    staged = any(a.get("stage") is not None for a in assets)
    rows = []
    for a in assets:
        kind = _KIND.get(str(a.get("component")), str(a.get("component")))
        if a.get("carrier"):
            kind += f", {a['carrier']}"
        row = [str(a.get("name")), kind, _sized_built(a), _sized_range(a)]
        rows.append(([str(a.get("stage") or "")] if staged else []) + row)
    return EvidenceTable(
        table_id="sized_assets",
        columns=(["Period"] if staged else []) + ["Asset", "Kind", "Built", "Allowed range"],
        rows=rows,
        caption="What the study chose to build: every asset it sized, per stage on a staged plan",
        source_path="/sections/sizing/payload/assets")


def fmea_top_modes(payload: dict | None) -> list[dict]:
    """
    The ranked failure modes of an ``fmea_top`` payload, whichever build
    wrote it. Since master's per-class ranks (19e9460) the study writes the
    Class-B Link sweep under ``rows`` and the zero-solve class-A COPT
    screening under ``class_a.rows``; builds before that merged both into
    one list under ``top``. A stored report is read as it was written, in
    the order the Energy Hub panel's ``fmeaTopModes`` shows it: ``top`` when
    present, else the class-B rows then the class-A rows, each ranked by
    position within its class (the two criticalities come from different
    engines, which is why they are not interleaved). Rows are copied; the
    report is never mutated. A payload saved before LC-30 has its rows
    marked ``criticality_basis="per_horizon_legacy"`` (``mark_legacy_fmea_top``).
    """
    from services.adequacy.eh_report import mark_legacy_fmea_top

    payload = mark_legacy_fmea_top(payload if isinstance(payload, dict) else {})
    top = payload.get("top")
    if isinstance(top, list):
        return [dict(r) for r in top if isinstance(r, dict)]

    def _ranked(rows: object, default_class: str, **defaults: str) -> list[dict]:
        out: list[dict] = []
        for r in rows if isinstance(rows, list) else []:
            if not isinstance(r, dict):
                continue
            mode = {**r}
            mode.setdefault("failure_class", default_class)
            for key, value in defaults.items():
                mode.setdefault(key, value)
            if mode.get("name") is None:
                mode["name"] = mode.get("mode_id")
            mode["rank"] = len(out) + 1
            out.append(mode)
        return out

    class_a = payload.get("class_a")
    class_a_rows = class_a.get("rows") if isinstance(class_a, dict) else None
    return (_ranked(payload.get("rows"), "B", component_class="Link")
            + _ranked(class_a_rows, "A"))


def _legacy_caveat(payload: dict) -> str:
    from services.adequacy.eh_report import mark_legacy_fmea_top

    marked = mark_legacy_fmea_top(payload) or {}
    # C#14: a class-B ΔEUE saved before the expected basis is blanked; say why.
    caveats = [c for c in (marked.get("criticality_caveat"),
                           marked.get("delta_eue_caveat")) if c]
    return "".join(f"{c} " for c in caveats)


def _t_fmea_top(payload: dict) -> EvidenceTable:
    rows = []
    for r in fmea_top_modes(payload):
        rows.append([
            F.fmt_number(r.get("rank")),
            F.fmt_text(r.get("failure_class")),
            F.fmt_text(r.get("component_class")),
            F.fmt_text(r.get("name")),
            F.fmt_number(r.get("occurrence_per_year"), unit="/yr", digits=2),
            F.fmt_number(r.get("severity_eur"), unit="€"),
            F.fmt_number(r.get("criticality_eur_per_year"), unit="€/yr"),
            F.fmt_number(r.get("delta_eue_mwh"), digits=2),
            f"{F.fmt_text(r.get('engine'))} / {F.fmt_text(r.get('fidelity'))}",
        ])
    return EvidenceTable(
        table_id="fmea_top",
        columns=["Rank", "Class", "Component", "Name", "Occurrence",
                 "Severity", "Criticality", "ΔEUE (MWh)", "Engine / fidelity"],
        rows=rows,
        caption=(_legacy_caveat(payload)
                 + f"Ranked by criticality (€/yr) then mode id; classes "
                 f"included: {F.fmt_text(payload.get('classes_included'))}; "
                 f"{F.fmt_number(payload.get('n_total_modes'))} modes in "
                 f"total; VoLL "
                 f"{F.fmt_number(payload.get('voll_eur_per_mwh'), unit='€/MWh')}"),
        source_path=("/sections/fmea_top/payload/top"
                     if isinstance(payload.get("top"), list)
                     else "/sections/fmea_top/payload/rows"))


def _t_expert_rows(payload: dict) -> EvidenceTable:
    overlays = payload.get("overlays") or {}
    rows = []
    for r in payload.get("manual_rows") or []:
        r = r if isinstance(r, dict) else {}
        overlay = overlays.get(r.get("mode_id")) or {}
        rows.append([
            F.fmt_text(r.get("component_class")),
            F.fmt_text(r.get("name")),
            F.fmt_number(r.get("occurrence_per_year"), unit="/yr", digits=2),
            F.fmt_number(r.get("severity_eur"), unit="€"),
            F.fmt_number(r.get("criticality_eur_per_year"), unit="€/yr"),
            F.fmt_text(r.get("rate_source")),
            F.fmt_text(r.get("mitigability") or overlay.get("mitigability")),
        ])
    return EvidenceTable(
        table_id=WORKSHEET_SECTION,
        columns=["Component", "Name", "Occurrence", "Severity", "Criticality",
                 "Rate source", "Mitigability"],
        rows=rows,
        caption="Rows entered by the analyst in the FMEA worksheet (engine: "
                "expert; fidelity: expert judgement)",
        source_path=f"/sections/{WORKSHEET_SECTION}/payload/manual_rows")


def _study_cost_per_mwh(tea: dict) -> str:
    """The study's cost per MWh, or why it has none."""
    value = F.fmt_number(tea.get("lcoe_eur_per_mwh"), unit=FW.unit("study_cost_per_mwh"), digits=1)
    note = tea.get("lcoe_note")
    if value != F.NOT_ESTABLISHED or not (isinstance(note, str) and note):
        return value
    return note.removeprefix("The cost per MWh is ")


def _t_tea(tea: dict) -> EvidenceTable:
    rows = [
        # eh_report's TEA figure: cost at target / served energy, not the investment-case LCOE
        (FW.name("study_cost_per_mwh"),
         _study_cost_per_mwh(tea)),
        ("LCOH", F.fmt_number(tea.get("lcoh_eur_per_kg"), unit="€/kg", digits=2)),
        ("LCOH status", F.fmt_status(tea.get("lcoh_status"))),
        ("Notes", F.fmt_text(tea.get("notes"))),
    ]
    return _kv("tea", rows, "Techno-economic summary", "/headline/tea")


def _t_gates(gates: dict) -> EvidenceTable:
    rows = [
        ("Short-circuit ratio gate", F.fmt_text(gates.get("scr"))),
        ("EMT study recommended", F.fmt_number(gates.get("emt_recommended"))),
    ]
    return _kv("gates", rows, "Dynamics gates", "/headline/gates")


def _t_pipeline(pipeline: dict) -> EvidenceTable:
    rows = [[
        F.fmt_text(s.get("stage")),
        F.fmt_status(s.get("status")),
        F.fmt_number(s.get("solves_charged")),
        F.fmt_text(s.get("note")) if s.get("note") else "",
    ] for s in pipeline.get("stages") or [] if isinstance(s, dict)]
    caption = (f"Solves consumed {F.fmt_number(pipeline.get('solves_consumed'))} "
               f"of a budget of {F.fmt_number(pipeline.get('budget_solves'))}")
    if pipeline.get("aborted"):
        caption += "; the study was aborted"
    return EvidenceTable(
        table_id="pipeline", columns=["Stage", "Status", "Solves", "Note"],
        rows=rows, caption=caption, source_path="/pipeline/stages")


def _t_generic(section_id: str, payload: dict) -> EvidenceTable:
    rows = [(str(k), _cell(v)) for k, v in payload.items()]
    # The options cell is cut short, so why an option has no cost gets a row.
    reasons = [why for v in payload.values() if isinstance(v, list)
               for o in v if isinstance(o, dict) and (why := reason_text(o.get("cost_reason")))]
    rows += [("Cost not established", why) for why in list(dict.fromkeys(reasons))[:20]]
    return _kv(section_id, rows, SECTION_TITLES.get(section_id, section_id),
               f"/sections/{section_id}/payload")


def _tables(sections: dict[str, EvidenceSection], headline: dict[str, Any],
            pipeline: dict | None, *, has_eh: bool,
            has_study: bool) -> dict[str, EvidenceTable]:
    out: dict[str, EvidenceTable] = {}

    def ok(section_id: str) -> dict | None:
        s = sections.get(section_id)
        return s.payload if s is not None and s.status == "ok" and s.payload \
            is not None else None

    if has_eh:
        cost = sections.get("cost")
        out["headline"] = _t_headline(
            headline, ok("certification"),
            _stored_text(cost.note, 500) if cost is not None and cost.status == "not_established" else None)
        out["completeness"] = _t_completeness(sections)
    if has_study:
        out["adequacy_sections"] = _t_adequacy_sections(sections)

    if (p := ok("certification")) is not None:
        out["certification"] = _t_certification(p)
    if (p := ok("frontier")) is not None:
        out["frontier"] = _t_frontier(p)
    if (p := ok("sizing")) is not None:
        out["sizing"] = _t_sizing(p)
        if p.get("assets") and NEW_SIZING_KEY in p:
            out["sized_assets"] = _t_sized_assets(p)
    if (p := ok("fmea_top")) is not None:
        out["fmea_top"] = _t_fmea_top(p)
    if (p := ok(WORKSHEET_SECTION)) is not None:
        out[WORKSHEET_SECTION] = _t_expert_rows(p)
    for section_id in ("redundancy", "levers", "dtc"):
        if (p := ok(section_id)) is not None:
            out[section_id] = _t_generic(section_id, p)
    tea = headline.get("tea")
    if isinstance(tea, dict) and (tea or ok("tea") is not None):
        out["tea"] = _t_tea(tea)
    elif isinstance(p := ok("tea"), dict):
        out["tea"] = _t_tea(p)
    gates = headline.get("gates")
    if isinstance(gates, dict) and (gates or ok("gates") is not None):
        out["gates"] = _t_gates(gates)
    elif (p := ok("gates")) is not None:
        out["gates"] = _t_gates(p)
    if isinstance(pipeline, dict) and pipeline.get("stages"):
        out["pipeline"] = _t_pipeline(pipeline)
    return out


# ── entry points ─────────────────────────────────────────────────────────


def _chapter_sections(ic_report, ic_stale, island, grid_readiness=None, template_ledger=None,
                      grid_risk=None, run_assumptions=None, load_growth=None,
                      study_chain=None, study_assumptions=None,
                      dc_load=None, time_base=None, ram=None, bess_record=None,
                      ram_record=None, integrated_design=None) -> dict[str, EvidenceSection]:
    """The investment-case, island and grid-readiness chapters
    (``services/reports/chapters``), each only when its source was passed."""
    from services.reports import chapters as C, integrated_design_chapter as D

    out: dict[str, EvidenceSection] = {}
    if ic_report is not None:
        payload = C.investment_payload(ic_report, stale=ic_stale)
        source = "investment_case_report"
        out[C.INVESTMENT] = _missing(C.INVESTMENT, "investment", C.NO_INVESTMENT, source=source) \
            if payload is None else EvidenceSection(
                section_id=C.INVESTMENT, title=SECTION_TITLES[C.INVESTMENT], kind="investment",
                status="ok", source=source, engine="finance_engine", payload=payload,
                note=("out of date: its inputs or the app's calculation changed since the case ran"
                      if ic_stale else None))
    if island is not None:
        payload = C.island_payload(island)
        source = "campus island report and GFM settings"
        out[C.ISLAND] = _missing(C.ISLAND, "island", C.NO_ISLAND, source=source) \
            if payload is None else EvidenceSection(
                section_id=C.ISLAND, title=SECTION_TITLES[C.ISLAND], kind="island",
                status="ok", source=source, engine="gridspine", payload=payload)
    if grid_readiness is not None:
        payload = C.grid_readiness_payload(grid_readiness)
        source = "grid-readiness scorecard (services.adequacy.grid_readiness)"
        out[C.GRID_READINESS] = _missing(C.GRID_READINESS, "grid_readiness", C.NO_GRID_READINESS,
                                         source=source) \
            if payload is None else EvidenceSection(
                section_id=C.GRID_READINESS, title=SECTION_TITLES[C.GRID_READINESS],
                kind="grid_readiness", status="ok", source=source, engine="grid_readiness",
                payload=payload, note="advisory screening; never blocks a run")
    if grid_risk is not None:
        payload = C.grid_risk_payload(grid_risk)
        source = "grid risk to production (services.results.grid_risk_production)"
        out[C.GRID_RISK] = _missing(C.GRID_RISK, "grid_risk", C.NO_GRID_RISK, source=source) \
            if payload is None else EvidenceSection(
                section_id=C.GRID_RISK, title=SECTION_TITLES[C.GRID_RISK], kind="grid_risk", status="ok",
                source=source, engine="grid_risk_production", payload=payload,
                note="expected values per year; the total is an upper bound (the lines may overlap)")
    if (payload := D.payload(integrated_design)) is not None:
        source = "the stored integrated design (services.integrated_design)"
        out[D.ID] = _missing(D.ID, "integrated_design", payload["reason"], source=source) \
            if "reason" in payload else EvidenceSection(
                section_id=D.ID, title=SECTION_TITLES[D.ID], kind="integrated_design", status="ok",
                source=source, engine="integrated_design", payload=payload)
    if template_ledger is not None:
        payload = C.template_ledger_payload(template_ledger, run_assumptions, load_growth)
        source = "eh_template.json (template ledger)"
        out[C.TEMPLATE_LEDGER] = _missing(C.TEMPLATE_LEDGER, "template_ledger", C.NO_TEMPLATE_LEDGER,
                                         source=source) \
            if payload is None else EvidenceSection(
                section_id=C.TEMPLATE_LEDGER, title=SECTION_TITLES[C.TEMPLATE_LEDGER],
                kind="template_ledger", status="not_established" if payload.get("missing_ledger") else "ok",
                source=source, engine="template_metadata", payload=payload,
                note=" ".join(C.template_ledger_disclosures(payload)) if payload.get("missing_ledger") else None)
    if study_chain is not None:
        stages = C.study_stages_payload(study_chain)
        source = "study-chain stage record (services.study_chain.chain_state)"
        out[C.STUDY_METHOD] = _missing(C.STUDY_METHOD, "study_method", C.NO_STUDY_METHOD, source=source) \
            if stages is None else EvidenceSection(
                section_id=C.STUDY_METHOD, title=SECTION_TITLES[C.STUDY_METHOD], kind="study_method",
                status="ok", source=source, engine="study_chain", payload=stages)
        limits = C.study_limitations_payload(
            stages, (run_assumptions or {}).get("rows") if isinstance(run_assumptions, dict) else None)
        out[C.STUDY_LIMITATIONS] = _missing(C.STUDY_LIMITATIONS, "study_limitations", C.NO_STUDY_LIMITATIONS,
                                            source=source) \
            if limits is None else EvidenceSection(
                section_id=C.STUDY_LIMITATIONS, title=SECTION_TITLES[C.STUDY_LIMITATIONS],
                kind="study_limitations", status="ok", source=source, engine="study_chain", payload=limits)
    if study_assumptions is not None:
        rows = C.study_inputs_payload(study_assumptions)
        source = "study-chain assumptions (GET /study-chain/assumptions)"
        out[C.STUDY_INPUTS] = _missing(C.STUDY_INPUTS, "study_inputs", C.NO_STUDY_INPUTS, source=source) \
            if rows is None else EvidenceSection(
                section_id=C.STUDY_INPUTS, title=SECTION_TITLES[C.STUDY_INPUTS], kind="study_inputs",
                status="ok", source=source, engine="study_chain", payload=rows)
        basis = C.study_ram_basis_payload(study_assumptions)
        out[C.STUDY_RAM_BASIS] = _missing(C.STUDY_RAM_BASIS, "study_ram_basis", C.NO_STUDY_RAM_BASIS,
                                          source=source) \
            if basis is None else EvidenceSection(
                section_id=C.STUDY_RAM_BASIS, title=SECTION_TITLES[C.STUDY_RAM_BASIS], kind="study_ram_basis",
                status="ok", source=source, engine="study_chain", payload=basis)
    if dc_load is not None:
        load = C.study_load_payload(dc_load, bess_record)
        source = "stored load-smoothing run (GET /dc-load/smoothing)"
        reason = C.study_load_reason(dc_load) + " " + " ".join(C.bess_payload(bess_record)["bess_lines"])
        out[C.STUDY_LOAD] = _missing(C.STUDY_LOAD, "study_load", reason, source=source) \
            if load is None else EvidenceSection(
                section_id=C.STUDY_LOAD, title=SECTION_TITLES[C.STUDY_LOAD], kind="study_load", status="ok",
                source=source, engine="load_smoothing", payload=load)
    if time_base is not None:
        figures = C.study_time_base_payload(time_base)
        source = "time-base fidelity view (GET /time-base-fidelity)"
        out[C.STUDY_TIME_BASE] = _missing(C.STUDY_TIME_BASE, "study_time_base", C.study_time_base_reason(time_base),
                                          source=source) \
            if figures is None else EvidenceSection(
                section_id=C.STUDY_TIME_BASE, title=SECTION_TITLES[C.STUDY_TIME_BASE], kind="study_time_base",
                status="ok", source=source, engine="time_base_fidelity", payload=figures)
    if ram is not None:
        source = "FMECA worksheet view (GET /results/fmeca)"
        for kind in C.RAM_CHAPTERS:
            body = C.study_ram_payload(kind, ram, ram_record)
            reason = C.study_ram_reason(kind, ram)
            if kind == C.STUDY_RAM_RBD:
                reason = " ".join([reason, *C.ram_record_lines(ram_record)])
            out[kind] = _missing(kind, kind, reason, source=source) \
                if body is None else EvidenceSection(
                    section_id=kind, title=SECTION_TITLES[kind], kind=kind, status="ok", source=source,
                    engine="fmeca_worksheet", payload=body)
    if study_chain is not None:
        # Display only; a number in a line stays only when the audit verifies it against the other chapters.
        facts: list[NumberFact] = []
        for sid, sec in out.items():
            if sec.payload is not None:
                _walk(sec.payload, f"/sections/{_escape(sid)}/payload", "", facts)
        recs = C.study_recommendations_payload(
            stages, limits, [SECTION_TITLES[k] for k in C.RAM_CHAPTERS if ram is not None and out[k].status != "ok"],
            facts)
        out[C.STUDY_RECOMMENDATIONS] = _missing(
            C.STUDY_RECOMMENDATIONS, "study_recommendations", C.NO_STUDY_RECOMMENDATIONS,
            source="study-chain stage record (services.study_chain.chain_state)") \
            if recs is None else EvidenceSection(
                section_id=C.STUDY_RECOMMENDATIONS, title=SECTION_TITLES[C.STUDY_RECOMMENDATIONS],
                kind="study_recommendations", status="ok",
                source="study-chain stage record (services.study_chain.chain_state)", engine="study_chain",
                payload=recs)
    return out


def _network_sections(network: dict | None, sections: dict[str, EvidenceSection]) -> dict[str, dict | None]:
    """Add the network-study chapters to ``sections``; their payloads by id."""
    from services.reports import network_chapters as NC

    if not isinstance(network, dict):
        return {}
    out: dict[str, dict | None] = {}
    for sid, (payload, reason) in NC.payloads(network).items():
        source = "project_summary (LC-15)" if sid == NC.MODEL_SUMMARY else "retained_results (LC-03)"
        sections[sid] = _missing(sid, "network", reason or "", source=source) if payload is None else \
            EvidenceSection(section_id=sid, title=SECTION_TITLES[sid], kind="network", status="ok",
                            source=source, engine="pypsa", payload=payload)
        out[sid] = payload
    return out


def _harness_section(harness_run: dict | None,
                     sections: dict[str, EvidenceSection]) -> dict[str, EvidenceTable]:
    """Add a run's harness chapter to ``sections``; its tables by id. A
    requested chapter that is missing or not established is a gap (SC-15)."""
    from services.reports import harness_chapter as H

    if not isinstance(harness_run, dict):
        return {}
    from harness import run_ic

    missing = []
    # Study harness 36 (GK B (60) follow-up (a)): the run's own case that did
    # not end done is the chapter's gap with its typed error, whatever case
    # the project stored before (that one is not this run's).
    for sid, error in run_ic.chapter_gaps(harness_run.get("task") or {}).items():
        sections[sid] = _missing(sid, "investment", error, source="the run's investment-case step")
    for sid in harness_run.get("chapters") or []:
        sec = sections.get(sid)
        if sec is None or sec.status != "ok":
            missing.append((sid, SECTION_TITLES.get(sid, sid), sec.note if sec is not None else "no source"))
    payload, tables = H.build(harness_run.get("task") or {}, harness_run.get("envelope"), missing,
                              harness_run.get("coverage"), fuel=harness_run.get("fuel"))
    sections[H.SECTION_ID] = EvidenceSection(
        section_id=H.SECTION_ID, title=H.TITLE, kind="harness_run", status="ok", source=H.SOURCE,
        engine="study_harness", payload=payload)
    return {tid: EvidenceTable(table_id=tid, columns=cols, rows=rows, caption=caption,
                               source_path=f"/sections/{H.SECTION_ID}/payload/{tid}")
            for tid, (cols, rows, caption) in tables.items()}


SUMMARY_FIGURES = "summary_figures"


def summary_figures_table(sections: dict[str, EvidenceSection]) -> EvidenceTable | None:
    """Built at assembly, not collected: it is derived from `sections`, and a
    table in `Evidence.tables` would change `evidence_hash` of every stored report.
    The Executive summary's lead (owner RPT-04): the headline figures that
    exist, read from the chapters that hold them: the solve's cost
    (`cost_breakdown`, as the workbook Overview's total) and the investment
    case's NPV and IRR (the investment table's). The reliability study's own
    headline table follows the caveats, as before. None when none exists."""
    from services.reports import chapters as C
    from services.reports import network_chapters as NC

    def ok(section_id: str, kind: str) -> dict | None:
        s = sections.get(section_id)
        return s.payload if s is not None and s.kind == kind and s.status == "ok" \
            and isinstance(s.payload, dict) else None

    rows: list[list[str]] = []
    cost = (ok(NC.HEADLINE, "network") or {}).get("cost_eur") or {}
    # The workbook Overview's "Total system cost" (`cost_breakdown.total`); its capex and opex
    # rows read other services, so the split stays in the chapters (GK B R1).
    if _finite_number(cost.get("total")):
        rows.append(["Total system cost", F.fmt_number(cost["total"], unit="EUR")])
    inv = ok(C.INVESTMENT, "investment")
    if inv:
        cur = FW.unit("project_npv", inv.get("currency"))
        # The state sits in the value cell, never stacked on the name (UX 2 (1) 3).
        stale = " · Out of date" if inv.get("stale") else ""
        if _finite_number(inv.get("npv_at_wacc_eur")):
            rows.append([FW.name("project_npv"), F.fmt_number(inv["npv_at_wacc_eur"], unit=cur) + stale])
            if _finite_number(inv.get("npv_without_end_value_eur")):
                rows.append([FW.name("project_npv_no_end_value"),
                             F.fmt_number(inv["npv_without_end_value_eur"], unit=cur) + stale])
        # GK B (73): the after-tax name only over an after-tax number, else the pre-tax one under its own.
        # An IRR that hangs on its early income is no headline (IRR-NOTE-1): the chapter shows it with its note.
        marked = stored_notes(inv)
        for key, label, series in (("project_irr_post_tax_pct", "Project IRR after tax", "project_post_tax"),
                                   ("project_irr_pre_tax_pct", "Project IRR before tax", "project_pre_tax")):
            if _finite_number(inv.get(key)) and series not in marked:
                rows.append([label, F.fmt_number(inv[key], unit="%", digits=1) + stale])
                break
    if not rows:
        return None
    return EvidenceTable(table_id=SUMMARY_FIGURES, columns=["Figure", "Value"], rows=rows,
                         caption="Headline figures", source_path="/tables/summary_figures")


def _finite_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _chapter_tables(sections: dict[str, EvidenceSection]) -> dict[str, EvidenceTable]:
    from services.reports import chapters as C, integrated_design_chapter as D

    out: dict[str, EvidenceTable] = {}
    inv = sections.get(C.INVESTMENT)
    if inv is not None and inv.status == "ok" and inv.payload:
        out[C.INVESTMENT] = C.investment_table(inv.payload, f"/sections/{C.INVESTMENT}/payload")
    isl = sections.get(C.ISLAND)
    if isl is not None and isl.status == "ok" and isl.payload:
        out.update(C.island_tables(isl.payload, f"/sections/{C.ISLAND}/payload"))
    gr = sections.get(C.GRID_READINESS)
    if gr is not None and gr.status == "ok" and gr.payload:
        out.update(C.grid_readiness_tables(gr.payload, f"/sections/{C.GRID_READINESS}/payload"))
    risk = sections.get(C.GRID_RISK)
    if risk is not None and risk.status == "ok" and risk.payload:
        out[C.GRID_RISK] = C.grid_risk_table(risk.payload, f"/sections/{C.GRID_RISK}/payload")
    design = sections.get(D.ID)
    if design is not None and design.status == "ok" and design.payload:
        out.update(D.evidence_tables(design.payload))
    ledger = sections.get(C.TEMPLATE_LEDGER)
    if ledger is not None and ledger.status == "ok" and ledger.payload:
        out[C.TEMPLATE_LEDGER] = C.template_ledger_table(ledger.payload, f"/sections/{C.TEMPLATE_LEDGER}/payload")
    method = sections.get(C.STUDY_METHOD)
    if method is not None and method.status == "ok" and method.payload:
        out[C.STUDY_METHOD] = C.study_method_table(method.payload, f"/sections/{C.STUDY_METHOD}/payload")
    for kind, table in ((C.STUDY_INPUTS, C.study_inputs_table), (C.STUDY_LOAD, C.study_load_table),
                         (C.STUDY_TIME_BASE, C.study_time_base_table),
                         (C.STUDY_RAM_RBD, C.study_ram_rbd_table), (C.STUDY_RAM_FMECA, C.study_ram_fmeca_table),
                         (C.STUDY_RAM_SPOFS, C.study_ram_spofs_table),
                         (C.STUDY_RAM_BASIS, C.study_ram_basis_table),
                         (C.STUDY_RECOMMENDATIONS, C.study_recommendations_table)):
        sec = sections.get(kind)
        if sec is not None and sec.status == "ok" and sec.payload:
            out[kind] = table(sec.payload, f"/sections/{kind}/payload")
    limits = sections.get(C.STUDY_LIMITATIONS)
    if limits is not None and limits.status == "ok" and limits.payload is not None:
        out[C.STUDY_LIMITATIONS] = C.study_limitations_table(limits.payload,
                                                              f"/sections/{C.STUDY_LIMITATIONS}/payload")
    return out


def _chapter_disclosures(sections: dict[str, EvidenceSection]) -> list[str]:
    from services.reports import chapters as C, integrated_design_chapter as D

    out: list[str] = []
    inv, isl = sections.get(C.INVESTMENT), sections.get(C.ISLAND)
    if inv is not None and inv.status == "ok" and inv.payload:
        out += C.investment_disclosures(inv.payload)
    if isl is not None and isl.status == "ok" and isl.payload:
        out += C.island_disclosures(isl.payload)
    gr = sections.get(C.GRID_READINESS)
    if gr is not None and gr.status == "ok" and gr.payload:
        out += C.grid_readiness_disclosures(gr.payload)
    risk = sections.get(C.GRID_RISK)
    if risk is not None and risk.status == "ok" and risk.payload:
        out += C.grid_risk_disclosures(risk.payload)
    if design := D.disclosure(sections):
        out.append(design)
    ledger = sections.get(C.TEMPLATE_LEDGER)
    if ledger is not None and ledger.payload:
        out += C.template_ledger_disclosures(ledger.payload)
    return out


def collect_evidence(*, study_report: dict | None, eh_report: dict | None,
                     worksheet: dict | None, ic_report: dict | None = None,
                     ic_stale: bool | None = None, island: dict | None = None,
                     grid_readiness: dict | None = None, template_ledger: dict | None = None,
                     grid_risk: dict | None = None, network: dict | None = None, harness_run: dict | None = None,
                     run_assumptions: dict | None = None, no_reliability: bool = False,
                     load_growth: dict | None = None, study_chain: dict | None = None,
                     study_assumptions: dict | None = None, dc_load: dict | None = None,
                     time_base: dict | None = None, ram: dict | None = None,
                     bess_record: dict | None = None, ram_record: dict | None = None,
                     figures_format: int | None = None, integrated_design: dict | None = None) -> Evidence:
    """
    Union the adequacy write-up, the EH reference design and the worksheet.

    Pure: the caller passes the dicts (``build_study_report(...)``,
    ``export_reference_design(report)`` or a ``ReferenceDesignReport``
    dump, ``load_worksheet(project_dir)``) and gets back one ``Evidence``
    with every known section present, established or stated as not.
    ``ic_report`` (the stored investment case report, ``ic_stale`` its
    staleness) and ``island`` (``{report, gfm}``) add the investment and
    island chapters when passed (``chapters``), and ``grid_readiness`` (the
    scorecard, DC grid readiness 02) its chapter, ``grid_risk`` (the grid risk to
    production payload, grid-to-process 13) its; None leaves them out.
    ``integrated_design`` (``routers.integrated_design.stored_design``) adds
    its chapter once a design is stored (``integrated_design_chapter``).
    ``network`` (``network_chapters.read_sources``) adds the network-study
    chapters (LC-21); None, a network never solved, adds none.
    ``harness_run`` (``{task, envelope, chapters, coverage}``, a harness
    run's report stage) adds the harness chapter (study harness issue 07).
    ``run_assumptions`` (``{"recorded", "rows"}`` from the EH study record's
    ``assumptions``, template-e2e 08) joins the template-assumptions chapter
    as the run's own rows; None, no study run, adds nothing.
    ``no_reliability`` (a generation-only plant with no load, template-e2e 27):
    no study is offered, so the EH reference design and the adequacy write-up
    are left out with their disclosures, never stated as "run the study first".
    """
    if no_reliability:
        study_report = eh_report = None
    has_study = isinstance(study_report, dict)
    has_eh = isinstance(eh_report, dict)

    sections: dict[str, EvidenceSection] = {}
    if not no_reliability:
        sections.update(_eh_sections(eh_report))
        sections.update(_adequacy_sections(study_report))
    sections[WORKSHEET_SECTION] = _worksheet_section(worksheet)
    sections.update(_chapter_sections(ic_report, ic_stale, island, grid_readiness, template_ledger, grid_risk,
                                      run_assumptions, load_growth, study_chain, study_assumptions, dc_load, time_base, ram,
                                      bess_record, ram_record, integrated_design))
    network_payloads = _network_sections(network, sections)
    harness_tables = _harness_section(harness_run, sections)

    headline = _headline(eh_report)
    pipeline = copy.deepcopy(eh_report.get("pipeline")) if has_eh else None

    disclosures: list[str] = []
    if cuts_note := (network or {}).get("frequency_cuts_note"):     # every cost of the report rests on that solve
        from services.solver import cut_origin

        disclosures.append(cut_origin.with_meaning(cuts_note))
    if has_study:
        disclosures += [str(d) for d in study_report.get("required_disclosures") or []]
    disclosures += _eh_disclosures(sections, headline)
    disclosures += _chapter_disclosures(sections)
    if network_payloads:
        from services.reports import network_chapters as NC
        disclosures += NC.disclosures(network_payloads)
    # The grid-readiness screening measures nothing (an advisory read of the inputs).
    if not any(s.status == "ok" for s in sections.values()
               if s.kind not in ("worksheet", "grid_readiness", "template_ledger", *DISPLAY_ONLY_KINDS)):
        disclosures.insert(0, NOTHING_MEASURED_DISCLOSURE)

    not_established: list[str] = []
    if has_study:
        not_established += [str(x) for x in study_report.get("not_established") or []]
    for line in _not_established(sections):
        if line not in not_established:
            not_established.append(line)

    gaps = copy.deepcopy(study_report.get("evidence_gaps") or []) \
        if has_study else []

    return Evidence(
        sections=sections,
        headline=headline,
        pipeline=pipeline,
        objective=study_report.get("objective") if has_study else None,
        campaign=copy.deepcopy(study_report.get("campaign")) if has_study else None,
        required_disclosures=disclosures,
        not_established=not_established,
        evidence_gaps=[g for g in gaps if isinstance(g, dict)],
        tables={**_tables(sections, headline, pipeline, has_eh=has_eh,
                          has_study=has_study), **_chapter_tables(sections), **harness_tables},
        no_reliability=no_reliability,
        figures_format=figures_format,
    )


def _canonical(value: Any) -> Any:
    """Floats to six significant digits, NaN/inf to null, keys sorted."""
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return None
        if value == 0.0:
            return 0.0
        return float(f"{value:.6g}")
    if isinstance(value, dict):
        return {str(k): _canonical(v) for k, v in sorted(
            value.items(), key=lambda kv: str(kv[0]))}
    if isinstance(value, (list, tuple)):
        return [_canonical(v) for v in value]
    return str(value)


#: Words renamed by GOAL-REACHED-1, and what the hash still reads for them: a rename is no new evidence, and
#: `_refuse_stale` would otherwise refuse every stored export.
_HASHED_AS: tuple[tuple[str, str], ...] = (
    ("Reliability check (sequential Monte Carlo)", "Certification (sequential Monte Carlo)"),
    ("MC LOLE reliability check of the fixed plan", "MC LOLE certification of the fixed plan"),
)


def evidence_hash(evidence: Evidence) -> str:
    """sha256 of the canonical JSON — what a report compares to know it is stale."""
    shown = {sid: s for sid, s in evidence.sections.items() if s.kind not in DISPLAY_ONLY_KINDS}
    if len(shown) != len(evidence.sections):
        evidence = evidence.model_copy(update={
            "sections": shown,
            "tables": {t: v for t, v in evidence.tables.items() if t not in DISPLAY_ONLY_KINDS}})
    payload = _canonical(evidence.model_dump(mode="python"))
    # A Monte Carlo run from before it named its solve says so (dc-expert 02), but that is no change of
    # the evidence: a report stored before that sentence existed stays current.
    mc = (payload["sections"].get("mc") or {}).get("payload") or {}
    if mc.get("solve_match") == "unknown":
        del mc["solve_match"]
        note = mc.pop("solve_note")
        payload["required_disclosures"] = [d for d in payload["required_disclosures"] if d != note]
    # Only when set (GK B3 P2): every other report's hash stays byte-equal.
    if evidence.no_reliability:
        payload["no_reliability"] = True
    # An IRR's note says what the figures already say: a report from before it is no older study.
    said = tuple(text for section in payload["sections"].values()
                 for text in stored_notes(section.get("payload")).values())
    for section in payload["sections"].values():
        (section.get("payload") or {}).pop("irr_notes", None)
    if said:
        payload["required_disclosures"] = [d for d in payload["required_disclosures"] if not d.endswith(said)]
    for row in (payload["tables"].get("certification") or {}).get("rows", ()):
        row[1] = row[1].replace(": goal not reached", ": goal missed")
    text = json.dumps(payload, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True, allow_nan=False)
    for new, old in _HASHED_AS:
        text = text.replace(new, old)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# ── numbers ──────────────────────────────────────────────────────────────

_COUNT_KEYS = {"rank", "top_n"}
_COUNT_PREFIXES = ("n_", "draws_")
_COUNT_SUFFIXES = ("_count",)
_UNIT_SUFFIXES: tuple[tuple[str, str], ...] = (
    ("_pct", "%"),
    ("_eur_per_mwh", "€/MWh"),
    ("_eur_per_kg", "€/kg"),
    ("_eur_per_year", "€/yr"),
    ("_mwh_per_year", "MWh/yr"),
    ("_per_year", "/yr"),
    ("_eur", "€"),
    ("_mwh", "MWh"),
    ("_permyriad", "‱"),
    ("_hours", "h"),
    ("_h", "h"),
    ("_mw", "MW"),
)


# Bare metric names whose unit the key does not spell out (``lole_ci``,
# ``eue_ci`` bound ``mc_lole_h`` / ``eue_mwh``).
_METRIC_UNITS: dict[str, str] = {"lole": "h", "eue": "MWh"}


def unit_hint(key: str) -> str | None:
    """A unit guessed from the key name; ``count`` for ranks and counts."""
    k = key.lower()
    if k in _COUNT_KEYS or k.startswith(_COUNT_PREFIXES) \
            or k.endswith(_COUNT_SUFFIXES):
        return "count"
    if k.endswith("_ci"):
        k = k[:-3]
    for suffix, unit in _UNIT_SUFFIXES:
        if k.endswith(suffix):
            return unit
    for name, unit in _METRIC_UNITS.items():
        if k == name or k.endswith("_" + name):
            return unit
    return None


def _escape(token: str) -> str:
    return token.replace("~", "~0").replace("/", "~1")


def _walk(value: Any, path: str, key: str, out: list[NumberFact]) -> None:
    if isinstance(value, bool):
        out.append(NumberFact(path=path, value=value, unit="count"))
    elif isinstance(value, (int, float)):
        if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
            return
        out.append(NumberFact(path=path, value=value, unit=unit_hint(key)))
    elif isinstance(value, dict):
        for k, v in value.items():
            _walk(v, f"{path}/{_escape(str(k))}", str(k), out)
    elif isinstance(value, (list, tuple)):
        for i, v in enumerate(value):
            _walk(v, f"{path}/{i}", key, out)


def flatten_numbers(evidence: Evidence) -> list[NumberFact]:
    """Every numeric leaf of the headline and the section payloads, with its path."""
    out: list[NumberFact] = []
    _walk(evidence.headline, "/headline", "", out)
    for section_id, section in evidence.sections.items():
        if section.payload is not None:
            _walk(section.payload, f"/sections/{_escape(section_id)}/payload",
                  "", out)
    return out


# ── slices ───────────────────────────────────────────────────────────────


def _mentions(text: str, section: EvidenceSection) -> bool:
    lowered = text.lower()
    names = {section.section_id, section.study_id or section.section_id}
    needles = {section.title.lower()}
    for name in names:
        needles.add(name.lower())
        needles.add(name.replace("_", " ").lower())
    return any(n in lowered for n in needles)


def slice_for(evidence: Evidence, section_id: str) -> dict:
    """
    What one section's prompt needs and nothing more: its own payload, note
    and status, the headline, the disclosures and not-established lines
    that mention it, and the ids of the tables built from it.
    """
    section = evidence.sections.get(section_id)
    if section is None:
        section = _missing(section_id, "eh", "unknown section")
    headline = {k: copy.deepcopy(v) for k, v in evidence.headline.items()
                if k not in _BLOCK_SECTIONS or k == section_id}
    own_path = f"/sections/{section_id}"
    own = section.payload or {}  # its own sentences name the section in words, not by id
    left_out = own.get("left_out")  # the findings chapter keeps a count under this name
    own_notes = (own.get("solve_note"), left_out.get("text") if isinstance(left_out, dict) else None)
    table_ids = [t.table_id for t in evidence.tables.values()
                 if t.source_path == own_path
                 or t.source_path.startswith(own_path + "/")
                 or t.source_path == f"/headline/{section_id}"]
    return {
        "section_id": section.section_id,
        "title": section.title,
        "kind": section.kind,
        "status": section.status,
        "note": section.note,
        "engine": section.engine,
        "fidelity": section.fidelity,
        "payload": copy.deepcopy(section.payload),
        "headline": headline,
        "required_disclosures": [d for d in evidence.required_disclosures
                                 if d in own_notes or _mentions(d, section)],
        "not_established": [d for d in evidence.not_established
                            if _mentions(d, section)],
        "table_ids": table_ids,
    }
