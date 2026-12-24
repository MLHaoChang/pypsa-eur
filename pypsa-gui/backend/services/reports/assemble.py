"""
The evidence-only report: a code-built ``ReportDocument`` from ``Evidence``.

WP5 of docs/superpowers/plans/2026-09-28-llm-report-generation-increment-1.md
(phase 1, ``POST /{name}/reports`` with ``mode: "evidence_only"``). No prose
and no model: every block references a table the collector built, states a
disclosure it carried, or says that a section was not established. The
generator (WP3) writes prose between the same blocks; this is the document
it starts from and the one the user gets when no model is configured.

Rules:

* **Pure.** Takes the ``Evidence`` and the PNG bytes the caller already
  rendered, returns a document. It writes nothing: the route stores the
  document and the figures (``store.create_report`` / ``store.write_figure``).
* **Gaps before anything numeric** — ``build_study_report``'s own rule: the
  executive summary opens with every evidence gap, then every required
  disclosure, and only then the headline table.
* **Every ``REPORT_SECTIONS`` entry is present**, in order, with the
  completeness status the study gave it; an unestablished one carries
  exactly one ``not_established`` callout with the stage's note.
* **A figure is referenced only when its PNG exists.** ``figure_pngs`` is
  the set of figures actually produced; a section whose figure was not
  rendered simply has no ``FigureRef``, and the writer never sees a dangling
  id.
* ``None`` never becomes ``0``: the tables are the collector's (already
  formatted), and the ``Field`` blocks built here go through
  ``services.reports.formatting`` too.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, UTC
from typing import Any

from models.energy_hub import REPORT_SECTIONS
from models.report import (
    Block,
    Callout,
    Field,
    Figure,
    FigureRef,
    Paragraph,
    ReportDocument,
    Section,
    Table,
    TableRef,
)
from services.adequacy.study_report import SECTION_ORDER
from services.reports import formatting as F
from services.reports.docx_writer import SECTION_TITLES
from services.reports.evidence import (
    NO_DATA_HINTS,
    NO_STUDY_HINT_DISPLAY,
    SUMMARY_FIGURES,
    summary_figures_table,
    WORKSHEET_SECTION,
    Evidence,
    EvidenceSection,
    adequacy_section_id,
    evidence_hash,
    network_lines,
)

# EH section → the figure id WP4 renders for it (`services.reports.figures`).
EH_FIGURE_IDS: dict[str, str] = {
    "fmea_top": "fmea_pareto",
    "frontier": "frontier",
    "sizing": "capacity_mix",
}

# The 3D site view's capture (visual-layers plan 3 S5): the one place the 3D
# view enters a customer document. Not an EH section's figure — it is drawn
# from the model, not from a study — so it sits in the executive summary,
# after the headline, whenever the project's site has a thumbnail.
SITE_FIGURE_ID = "site_3d"

FIGURE_CAPTIONS: dict[str, str] = {
    "fmea_pareto": ("Criticality of the ranked residual failure modes (€/yr), "
                    "cumulative share annotated"),
    "frontier": ("Cost-vs-availability frontier, one full expansion solve per "
                 "target; the knee is marked"),
    "capacity_mix": "Installed capacity of the least-cost plan by carrier",
    SITE_FIGURE_ID: ("The site as generated from the model's assets in the 3D "
                     "site view, seen from the south"),
}

EXECUTIVE_SUMMARY_ID = "executive_summary"
# The charts the user pinned from Results (`chart_snapshots`): code-built, never drafted.
CHARTS_SECTION_ID = "charts_from_results"
#: Sections that no model writes: their text is the code's own and stays as it is.
CODE_ONLY = (CHARTS_SECTION_ID, "integrated_design")

#: The report follows the four categories the screens use (UX review N9, owner decision E):
#: Investment, Grid plan, Reliability, Operation. A section's category is fixed here, by id; the
#: summary and the pipeline appendix belong to none. The campus grid checks have no evidence
#: chapter yet, so the Grid plan heading appears only once one exists.
CATEGORY_ORDER = ("investment", "grid_plan", "reliability", "operation")
_CATEGORY_OF_SECTION = {
    "investment_case": "investment", "cost": "investment", "sizing": "investment",
    "redundancy": "investment", "levers": "investment", "tea": "investment",
    "target": "reliability", "certification": "reliability", "frontier": "reliability",
    "dtc": "reliability", "fmea_top": "reliability", "multi_energy": "reliability",
    "gates": "operation", "island": "operation", "grid_readiness": "grid_plan",
    "grid_risk": "reliability", "integrated_design": "reliability",
    # The network-study chapters (LC-21, ``network_chapters``).
    "headline_results": "investment", "capacity": "investment", "prices_costs": "investment",
    "model_summary": "operation", "dispatch": "operation", "emissions": "operation",
    "load_flow": "grid_plan",
    "option_ranking": "investment", "participant_view": "investment",
}


def section_category(section_id: str) -> str | None:
    """The category of a section by id; the adequacy surfaces, the per-study adequacy
    sections and the expert FMEA worksheet are reliability."""
    if section_id in _CATEGORY_OF_SECTION:
        return _CATEGORY_OF_SECTION[section_id]
    if section_id in (EXECUTIVE_SUMMARY_ID, PIPELINE_ID, CHARTS_SECTION_ID, "template_ledger", "harness_run",
                      "study_method", "study_limitations", "study_inputs", "study_load", "study_time_base",
                      "study_ram_rbd", "study_ram_fmeca", "study_ram_spofs", "study_ram_basis",
                      "study_recommendations"):
        return None
    return "reliability"


def _grouped(sections: list[Section]) -> list[Section]:
    """The summary first, the categories in order, the pipeline last; each group keeps its
    sections' own order."""
    for sec in sections:
        sec.category = section_category(sec.section_id)
    rank = {c: i + 1 for i, c in enumerate(CATEGORY_ORDER)}

    def key(sec: Section) -> int:
        if sec.section_id == EXECUTIVE_SUMMARY_ID:
            return 0
        if sec.category is None:
            return len(CATEGORY_ORDER) + 1
        return rank[sec.category]
    return sorted(sections, key=key)
ADEQUACY_SURFACES_ID = "adequacy_surfaces"
PIPELINE_ID = "pipeline"

DEFAULT_TITLE = "Study report"

# Payload keys the engines use for their own standing notes; carried next to
# the table so a section reads whole on its own (the executive summary
# repeats them as required disclosures, on purpose).
_PAYLOAD_NOTE_KEYS = ("warning", "note", "copt_fidelity_note")
_MAX_FIELDS = 40
_MAX_FIELD_CHARS = 200


# ── helpers ──────────────────────────────────────────────────────────────


def _scalar(value: Any) -> str:
    """One payload leaf as a field value; ``None`` is NOT_ESTABLISHED."""
    if value is None or isinstance(value, (bool, int, float)):
        return F.fmt_number(value)
    if isinstance(value, str):
        return F.fmt_text(value)
    if isinstance(value, (list, tuple)) and all(
            v is None or isinstance(v, (str, bool, int, float)) for v in value):
        return F.fmt_text([_scalar(v) for v in value])
    text = json.dumps(value, default=str, separators=(",", ":"))
    if len(text) > _MAX_FIELD_CHARS:
        text = text[:_MAX_FIELD_CHARS - 1] + "…"
    return text


def _is_record_list(value: Any) -> bool:
    """A non-empty list of flat dicts sharing their keys: rows, not a blob (UX review N9)."""
    return (isinstance(value, list) and bool(value) and all(isinstance(r, dict) and r for r in value)
            and all(set(r) == set(value[0]) for r in value)
            and all(v is None or isinstance(v, (str, bool, int, float)) for r in value for v in r.values()))


def _record_table(section_id: str, label: str, rows: list[dict],
                  extra_tables: dict[str, Table]) -> TableRef:
    """A list of records as a code-rendered table, never as a line of JSON."""
    table_id = f"{section_id}__{re.sub(r'[^a-z0-9]+', '_', label.lower()).strip('_')}"
    columns = list(rows[0])
    extra_tables[table_id] = Table(
        table_id=table_id, columns=columns, caption=label,
        rows=[[_scalar(r[c]) for c in columns] for r in rows],
        source_path=f"/sections/{section_id}/payload")
    return TableRef(table_id=table_id, caption=label)


# The network Headline results payload keys as a reader names them (reports issue 14); applied at
# assembly only, so `evidence_hash` is unchanged.
_HEADLINE_LABELS = {
    "cost_eur / total": "Total system cost (EUR)",
    "cost_eur / capex": "Capital cost (EUR)",
    "cost_eur / opex": "Operating cost (EUR)",
    "cost_eur / fom": "Fixed operation and maintenance cost (EUR)",
    "emissions_tCO2": "Total emissions (tCO₂)",
    "basis": "Cost basis",
}


def _fields(payload: dict, *, skip: tuple[str, ...] = (), section_id: str = "",
            extra_tables: dict[str, Table] | None = None) -> list[Block]:
    """
    A section's payload as ``Field`` blocks when the collector built no
    table for it: scalars at the top level, one level of nesting joined as
    ``parent / child``. A list of like records becomes a table when ``extra_tables`` is given;
    anything deeper is shown as compact JSON.
    """
    out: list[Block] = []

    def leaf(label: str, value: Any) -> Block:
        if section_id == "headline_results":
            label = _HEADLINE_LABELS.get(label, label)
        if extra_tables is not None and _is_record_list(value):
            return _record_table(section_id, label, value, extra_tables)
        return Field(key=label, value=_scalar(value))

    for key, value in payload.items():
        if key in skip:
            continue
        if isinstance(value, dict):
            for sub, item in value.items():
                out.append(leaf(f"{key} / {sub}", item))
        else:
            out.append(leaf(str(key), value))
        if len(out) >= _MAX_FIELDS:
            break
    return out[:_MAX_FIELDS]


def _tables_for(evidence: Evidence, section_id: str) -> list[str]:
    """The ids of the tables the collector built from this section (``slice_for``'s rule)."""
    own = f"/sections/{section_id}"
    return [t.table_id for t in evidence.tables.values()
            if t.source_path == own or t.source_path.startswith(own + "/")
            or t.source_path == f"/headline/{section_id}"]


def _not_established_text(section: EvidenceSection) -> str:
    status = F.fmt_status(section.status)
    text = f"this section was {status}"
    if section.note and section.note != status:
        text += f" ({section.note})"
    return text + "."


def _not_established_section(section_id: str, heading: str,
                              section: EvidenceSection) -> Section:
    status = section.status if section.status != "ok" else "not_established"
    return Section(
        section_id=section_id, heading=heading, source="code", status=status,
        note=section.note,
        blocks=[Callout(kind="not_established",
                        text=_not_established_text(section))],
    )


def _payload_notes(payload: dict | None) -> list[Block]:
    out: list[Block] = []
    for key in _PAYLOAD_NOTE_KEYS:
        text = (payload or {}).get(key)
        if text:
            out.append(Callout(kind="disclosure", text=str(text)))
    return out


def _figure_block(section_id: str, figure_pngs: dict[str, bytes],
                  figures: dict[str, Figure]) -> FigureRef | None:
    figure_id = EH_FIGURE_IDS.get(section_id)
    if figure_id is None or not figure_pngs.get(figure_id):
        return None
    caption = FIGURE_CAPTIONS.get(figure_id)
    figures[figure_id] = Figure(
        figure_id=figure_id, png_file=f"figures/{figure_id}.png",
        caption=caption, source_path=f"/sections/{section_id}/payload")
    return FigureRef(figure_id=figure_id, caption=caption)


# ── sections ─────────────────────────────────────────────────────────────


def _site_figure_block(figure_pngs: dict[str, bytes],
                       figures: dict[str, Figure]) -> FigureRef | None:
    """The 3D site capture, referenced only when its PNG was passed (plan 3 S5)."""
    if not figure_pngs.get(SITE_FIGURE_ID):
        return None
    caption = FIGURE_CAPTIONS[SITE_FIGURE_ID]
    figures[SITE_FIGURE_ID] = Figure(
        figure_id=SITE_FIGURE_ID, png_file=f"figures/{SITE_FIGURE_ID}.png",
        caption=caption, source_path="/sites/0/thumbnail")
    return FigureRef(figure_id=SITE_FIGURE_ID, caption=caption)


# The app's cause sentence (`NO_VERDICT_STATEMENT`, `flow_scope._NO_LOAD`), then what it means here.
NO_RELIABILITY_VERDICT = "No reliability verdict for this site type"
NO_RELIABILITY_CHAPTERS = f"{NO_RELIABILITY_VERDICT}, so this report has no reliability chapters."


def _executive_summary(evidence: Evidence, figure_pngs: dict[str, bytes] | None = None,
                       figures: dict[str, Figure] | None = None) -> Section:
    blocks: list[Block] = []
    # The figures that exist lead (owner RPT-04); the caveats follow them.
    if SUMMARY_FIGURES in evidence.tables:
        blocks.append(TableRef(table_id=SUMMARY_FIGURES))
    for gap in evidence.evidence_gaps:
        subject = gap.get("subject") or gap.get("kind") or "evidence"
        detail = gap.get("detail") or gap.get("code") or "unspecified gap"
        blocks.append(Callout(kind="gap", text=f"{subject}: {detail}"))
    for line in evidence.required_disclosures:
        blocks.append(Callout(kind="disclosure", text=line))
    # Chapters left out are said, not dropped silently (UX 2 (1) e); a summary with nothing
    # else to say stays out, as before (template-e2e 27).
    # A stored integrated design has a chapter under "Reliability", and a current one gives a verdict.
    design = evidence.sections.get("integrated_design")
    if evidence.no_reliability and blocks and (design is None or design.status != "ok"):
        blocks.append(Callout(kind="disclosure", text=NO_RELIABILITY_CHAPTERS if design is None
                              else f"{NO_RELIABILITY_VERDICT}."))
    status = "ok"
    if "headline" in evidence.tables:
        blocks.append(TableRef(table_id="headline"))
    elif not evidence.no_reliability:
        # A study that applies and was not run keeps the verdict; the figures still lead.
        status = "not_established"
        blocks.append(Callout(kind="not_established",
                              text="No reliability results: "
                                   f"{NO_STUDY_HINT_DISPLAY}."))
    if "completeness" in evidence.tables:
        blocks.append(TableRef(table_id="completeness"))
    # Last, after everything numeric: the picture never leads the summary.
    if figure_pngs is not None and figures is not None:
        fig = _site_figure_block(figure_pngs, figures)
        if fig is not None:
            blocks.append(fig)
    return Section(section_id=EXECUTIVE_SUMMARY_ID, heading="Executive summary",
                   source="code", status=status, blocks=blocks)


def _eh_section(evidence: Evidence, name: str, figure_pngs: dict[str, bytes],
                figures: dict[str, Figure], extra_tables: dict[str, Table] | None = None) -> Section:
    section = evidence.sections[name]
    heading = SECTION_TITLES.get(name, section.title)
    if section.status != "ok" or section.payload is None:
        return _not_established_section(name, heading, section)
    blocks: list[Block] = []
    table_ids = _tables_for(evidence, name)
    if table_ids:
        blocks.extend(TableRef(table_id=t) for t in table_ids)
    else:
        blocks.extend(_fields(section.payload, skip=_PAYLOAD_NOTE_KEYS, section_id=name,
                              extra_tables=extra_tables))
    fig = _figure_block(name, figure_pngs, figures)
    if fig is not None:
        blocks.append(fig)
    if section.note:
        blocks.append(Callout(kind="disclosure", text=f"Stage note: {section.note}"))
    blocks.extend(_payload_notes(section.payload))
    blocks.extend(_network_note(evidence, name))
    return Section(section_id=name, heading=heading, source="code", status="ok",
                   note=section.note, blocks=blocks)


def _network_note(evidence: Evidence, section_id: str) -> list[Block]:
    text = evidence.network_notes.get(section_id)
    return [Callout(kind="disclosure", text=text)] if text else []


def _adequacy_sections(evidence: Evidence, extra_tables: dict[str, Table] | None = None) -> list[Section]:
    out: list[Section] = []
    if "adequacy_sections" in evidence.tables:
        out.append(Section(
            section_id=ADEQUACY_SURFACES_ID,
            heading="Reliability surfaces of this session",
            source="code", status="ok",
            blocks=[TableRef(table_id="adequacy_sections")]))
    for study_id in SECTION_ORDER:
        section_id = adequacy_section_id(study_id)
        section = evidence.sections.get(section_id)
        if section is None or section.status != "ok" or section.payload is None:
            continue  # stated in the surfaces table, with its reason
        blocks: list[Block] = [
            Field(key="Engine", value=F.fmt_text(section.engine)),
            Field(key="Fidelity", value=F.fmt_text(section.fidelity)),
            Field(key="Source", value=F.fmt_text(section.source)),
        ]
        table_ids = _tables_for(evidence, section_id)
        if table_ids:
            blocks.extend(TableRef(table_id=t) for t in table_ids)
        else:
            blocks.extend(_fields(section.payload, section_id=section_id, extra_tables=extra_tables,
                                  skip=("engine", "fidelity") + _PAYLOAD_NOTE_KEYS))
        if section.note:
            blocks.append(Callout(kind="disclosure", text=section.note))
        blocks.extend(_payload_notes(section.payload))
        blocks.extend(_network_note(evidence, section_id))
        out.append(Section(section_id=section_id, heading=section.title,
                           source="code", status="ok", note=section.note,
                           blocks=blocks))
    return out


def _worksheet_section(evidence: Evidence) -> Section | None:
    section = evidence.sections.get(WORKSHEET_SECTION)
    if section is None or section.status != "ok" \
            or WORKSHEET_SECTION not in evidence.tables:
        return None
    blocks: list[Block] = [TableRef(table_id=WORKSHEET_SECTION)]
    if section.note:
        blocks.append(Callout(kind="disclosure", text=section.note))
    return Section(section_id=WORKSHEET_SECTION,
                   heading="Expert-entered failure modes (class D)",
                   source="code", status="ok", note=section.note, blocks=blocks)


def _chapter_section(evidence: Evidence, section_id: str) -> Section | None:
    """The investment-case, island or grid-readiness chapter (``chapters``): its tables and
    its disclosures, or not established; None when its source was not passed."""
    from services.reports import chapters as C

    section = evidence.sections.get(section_id)
    if section is None:
        return None
    heading = C.TITLES[section_id]
    if section.status != "ok" or not section.payload:
        return _not_established_section(section_id, heading, section)
    blocks: list[Block] = [TableRef(table_id=t) for t in _tables_for(evidence, section_id)]
    notes = {C.INVESTMENT: C.investment_disclosures, C.ISLAND: C.island_disclosures,
             C.GRID_READINESS: C.grid_readiness_disclosures, C.GRID_RISK: C.grid_risk_disclosures,
             C.TEMPLATE_LEDGER: C.template_ledger_disclosures,
             C.STUDY_METHOD: C.study_method_disclosures,
             C.STUDY_LIMITATIONS: C.study_limitations_disclosures,
             C.STUDY_INPUTS: C.study_inputs_disclosures,
             C.STUDY_LOAD: C.study_load_disclosures,
             C.STUDY_TIME_BASE: C.study_time_base_disclosures,
             C.STUDY_RAM_RBD: C.study_ram_disclosures, C.STUDY_RAM_FMECA: C.study_ram_disclosures,
             C.STUDY_RAM_SPOFS: C.study_ram_disclosures,
             C.STUDY_RAM_BASIS: C.study_ram_basis_disclosures,
             C.STUDY_RECOMMENDATIONS: C.study_recommendations_disclosures}[section_id](section.payload)
    blocks.extend(Callout(kind="disclosure", text=n) for n in notes)
    blocks.extend(_network_note(evidence, section_id))
    return Section(section_id=section_id, heading=heading, source="code", status="ok",
                   note=section.note, blocks=blocks)


def _pipeline_section(evidence: Evidence) -> Section:
    if PIPELINE_ID in evidence.tables:
        return Section(section_id=PIPELINE_ID, heading="Study pipeline",
                       source="code", status="ok",
                       blocks=[TableRef(table_id=PIPELINE_ID)])
    return Section(
        section_id=PIPELINE_ID, heading="Study pipeline", source="code",
        status="not_established",
        blocks=[Callout(kind="not_established",
                        text="no study pipeline was recorded in this session: "
                             f"{NO_STUDY_HINT_DISPLAY}.")])


def _charts_section(charts: list, figures: dict[str, Figure]) -> Section | None:
    """The charts the user saved from Results: a figure per readable snapshot (with an
    "out of date" callout when it is from an earlier solve than the one this report
    reads), a gap callout per unreadable one. None when there are none."""
    if not charts:
        return None
    blocks: list[Block] = []
    for chart in charts:
        if chart.png is None:
            blocks.append(Callout(kind="gap", text=chart.gap or "A saved chart could not be read."))
            continue
        figures[chart.figure_id] = Figure(
            figure_id=chart.figure_id, png_file=f"figures/{chart.figure_id}.png", caption=chart.caption)
        blocks.append(FigureRef(figure_id=chart.figure_id, caption=chart.caption))
        if chart.earlier:
            blocks.append(Callout(kind="gap", text="This chart is out of date: it was saved from an earlier "
                                                   "solve than the one this report reads."))
    return Section(section_id=CHARTS_SECTION_ID, heading="Charts from Results", source="code",
                   status="ok", blocks=blocks)


# ── entry point ──────────────────────────────────────────────────────────


def _option_ranking_section(r: Any, extra_tables: dict[str, Table]) -> Section:
    """The "Option ranking" section of a report variant (business-case 19): the rule
    in its caption and a rank / option / NPV / IRR table, code-written."""
    from services.study import option_ranking as OR

    if isinstance(r, OR.ParticipantView):
        return _participant_section(r, extra_tables)
    extra_tables[OR.SECTION_ID] = Table(
        table_id=OR.SECTION_ID, columns=["Rank", "Option", f"NPV ({r.money})", "IRR"],
        rows=OR.table_rows(r), caption=r.rule, right_columns=[0, 2, 3])
    return Section(section_id=OR.SECTION_ID, heading="Option ranking", source="code",
                   status="ok", blocks=[Paragraph(md=r.rule),
                                        TableRef(table_id=OR.SECTION_ID)])


def _participant_section(v: Any, extra_tables: dict[str, Table]) -> Section:
    """The "Participant view" section (business-case 19b): one declared participant's NPV,
    or the words for why it has none, and its cash per year, code-written."""
    from services.study import option_ranking as OR

    head = (f"NPV ({v.money}): {OR.num(v.npv)}" if v.npv is not None
            else f"No NPV: {v.reason}.")
    blocks: list[Any] = [Paragraph(md=v.rule), Paragraph(md=head)]
    rows = OR.participant_table_rows(v)
    if rows:
        extra_tables[OR.PARTICIPANT_SECTION_ID] = Table(
            table_id=OR.PARTICIPANT_SECTION_ID, columns=["Year", f"Cash ({v.money})"],
            rows=rows, caption=(f"{v.name}: operating cash with the owner, as the participant sees it"
                     + (". Cash with the case, not the change against the counterfactual"
                        if v.incremental else "")),
            right_columns=[1])
        blocks.append(TableRef(table_id=OR.PARTICIPANT_SECTION_ID))
    else:
        blocks.append(Callout(kind="not_established", text=v.cash_note or OR.NO_CASH_REASON))
    return Section(section_id=OR.PARTICIPANT_SECTION_ID, heading=f"Participant view: {v.name}",
                   source="code", status="ok", blocks=blocks)


_PLAIN_LEADS = ("Investment case", "Islanding and control", "Grid readiness")


def _plain_line(text: str) -> str:
    """A chapter caveat line without its em-dash lead-in (reports issue 16): the chapter name takes a
    colon. An engine section id ("tea", "fmea_top") leads with that section's reader title, and a
    "not established" line takes the colon too. Other lines keep their wording."""
    head, sep, rest = text.partition(" — ")
    if not sep:
        return text
    if head in SECTION_TITLES and head not in _PLAIN_LEADS:
        head = SECTION_TITLES[head]
    elif not (head in _PLAIN_LEADS or rest.startswith("not established (")):
        return text
    return head + ": " + rest


def _right_columns(table_id: str, columns: list[str]) -> list[int]:
    """The figure columns of a table, right-aligned in the viewer and the exports (reports issues
    15 and 20): the summary's figures, the assumptions Value and the grid-readiness limit,
    project value and after-battery columns."""
    from services.reports import chapters as C

    if table_id in (SUMMARY_FIGURES, C.TEMPLATE_LEDGER):
        return [1]
    if table_id == C.GRID_READINESS:
        return [i for i, c in enumerate(columns) if c in ("Limit", "Project", "After battery/UPS")]
    if table_id in (C.CAMPUS_LAYOUT, C.CAMPUS_LAYOUT_PHASES):   # DC 14 S3: unit and class stay left
        return [i for i, c in enumerate(columns) if c not in ("Unit", "Class", "Period")]
    return []


def _for_display(evidence: Evidence) -> Evidence:
    """The evidence as a reader sees it: the no-study note and the payback in their current
    wording and the headline figures table. All are applied here and not at collection,
    so `evidence_hash` stays what master computes (MASTER-FIXTURE-IMMUTABLE-1)."""
    old = NO_DATA_HINTS["eh_reference_design"]
    sections = {sid: (sec.model_copy(update={"note": NO_STUDY_HINT_DISPLAY})
                      if sec.note == old else sec)
                for sid, sec in evidence.sections.items()}
    tables = dict(evidence.tables)
    if (figs := summary_figures_table(sections)) is not None:
        tables[SUMMARY_FIGURES] = figs
    from services.reports import chapters as C

    if C.INVESTMENT in tables:
        tables[C.INVESTMENT] = C.investment_table_for_display(tables[C.INVESTMENT])
    return evidence.model_copy(update={
        "sections": sections, "tables": tables,
        "required_disclosures": [*(_plain_line(t) for t in evidence.required_disclosures),
                                 *network_lines(evidence)]})


def evidence_only_document(evidence: Evidence, *, title: str, report_id: str,
                           figure_pngs: dict[str, bytes],
                           option_ranking: Any = None) -> ReportDocument:
    """
    The code-only report (``mode="evidence_only"``) for ``evidence``.

    ``figure_pngs`` maps a figure id (``fmea_pareto``, ``frontier``,
    ``capacity_mix``) to the PNG the caller rendered; only those figures are
    referenced, and the caller writes them under ``figures/<id>.png``.
    """
    # The hash is of the evidence as collected (what `_refuse_stale` recomputes), never of the display copy.
    collected_hash = evidence_hash(evidence)
    evidence = _for_display(evidence)
    figures: dict[str, Figure] = {}
    extra_tables: dict[str, Table] = {}
    from services.reports import chapters as C, integrated_design_chapter as D

    # D8's order: the summary, the investment case, the reliability case, then
    # the island and its control, and the pipeline last.
    # A plant with no load (template-e2e 27) has no reliability case and no study.
    reliability = not evidence.no_reliability
    summary = _executive_summary(evidence, figure_pngs, figures)
    # With no reliability case the summary holds only the disclosures: none, no summary.
    sections: list[Section] = [summary] if reliability or summary.blocks else []
    if (inv := _chapter_section(evidence, C.INVESTMENT)) is not None:
        sections.append(inv)
    if option_ranking is not None:
        sections.append(_option_ranking_section(option_ranking, extra_tables))
    if (design := D.section(evidence, figure_pngs, figures)) is not None:
        sections.append(design)
    if reliability:
        for name in REPORT_SECTIONS:
            sections.append(_eh_section(evidence, name, figure_pngs, figures, extra_tables))
        sections.extend(_adequacy_sections(evidence, extra_tables))
    worksheet = _worksheet_section(evidence)
    if worksheet is not None:
        sections.append(worksheet)
    if (isl := _chapter_section(evidence, C.ISLAND)) is not None:
        sections.append(isl)
    if (gr := _chapter_section(evidence, C.GRID_READINESS)) is not None:
        sections.append(gr)
    if (risk := _chapter_section(evidence, C.GRID_RISK)) is not None:
        sections.append(risk)
    ledger = _chapter_section(evidence, C.TEMPLATE_LEDGER)
    sections.append(ledger if ledger is not None else Section(
        section_id=C.TEMPLATE_LEDGER, heading=C.TITLES[C.TEMPLATE_LEDGER], source="code",
        status="not_established", blocks=[Callout(kind="not_established", text=C.NO_TEMPLATE_LEDGER)]))
    # The method and limitations chapters (DC chain 33), only when the study chain was passed.
    for chapter in (C.STUDY_METHOD, C.STUDY_INPUTS, C.STUDY_TIME_BASE, C.STUDY_LOAD, *C.RAM_CHAPTERS, C.STUDY_LIMITATIONS,
                    C.STUDY_RECOMMENDATIONS, C.STUDY_RAM_BASIS):
        if (sec := _chapter_section(evidence, chapter)) is not None:
            sections.append(sec)
    # The network-study chapters (LC-21) and a run's harness chapter (study
    # harness issue 07), each only when its source was passed.
    sections.extend(_eh_section(evidence, sid, figure_pngs, figures, extra_tables)
                    for sid, sec in evidence.sections.items() if sec.kind in ("network", "harness_run"))
    if (charts := _charts_section(list(getattr(figure_pngs, "charts", ())), figures)) is not None:
        sections.append(charts)
    if reliability:
        sections.append(_pipeline_section(evidence))
    sections = _grouped(sections)

    tables = {
        table_id: Table(table_id=t.table_id, columns=list(t.columns),
                        rows=[list(r) for r in t.rows], caption=t.caption,
                        source_path=t.source_path,
                        right_columns=_right_columns(table_id, t.columns)
                        or D.right_columns(evidence, table_id))
        for table_id, t in evidence.tables.items()
    }
    tables.update(extra_tables)
    return ReportDocument(
        report_id=report_id, version=1, title=title or DEFAULT_TITLE,
        created_at=datetime.now(tz=UTC).isoformat(),
        evidence_hash=collected_hash,
        profile_id=None, model=None, mode="evidence_only",
        sections=sections, tables=tables, figures=figures,
        figures_format=evidence.figures_format,
    )
