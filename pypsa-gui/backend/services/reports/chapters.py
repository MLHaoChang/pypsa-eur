"""
The report's investment-case, island (control) and grid-readiness chapters
(E2E demo plan 2026-10-14 D8, data center first; DC grid readiness 02).

Pure, as ``evidence``: the route reads the stored investment case report
(``routers.results.get_investment_case_report``) and, for a hub project, the
campus island report and the GFM settings, and passes them here. Each
becomes one ``EvidenceSection`` with code-rendered tables, its numbers in the
number audit's facts (IRRs as percent, ``*_pct``, so "8.5 %" verifies), and
the disclosures a reader must see beside them: the counterfactual's basis,
the island-capability break-even as a threshold, the island study's screening caveat,
the GFM settings as heuristic screening, capacity needed, a re-solve owed.

A chapter is built only when its source was passed (``None`` = the project
has no such source), so a report without them keeps its evidence hash; a
source passed empty is a chapter stated not established.
"""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from services import figure_words as FW
from services.adequacy.lole_verdict import finite
from services.finance import money_text as MT
from services.finance.breakeven import LABEL as ISLAND_BREAKEVEN_LABEL
from services.finance.campus_cost import cost_marks
from services.finance.irr_note import note_of, stored_notes
from services.finance.without_owner import without_owner_words
from services.reports import formatting as F
from services.study_chain import marking
from services.study_chain.record import NEW_ROW, waits_on

INVESTMENT = "investment_case"
ISLAND = "island"
GRID_READINESS = "grid_readiness"
GRID_RISK = "grid_risk"
TEMPLATE_LEDGER = "template_ledger"
STUDY_METHOD = "study_method"
STUDY_LIMITATIONS = "study_limitations"
STUDY_INPUTS = "study_inputs"
STUDY_LOAD = "study_load"
STUDY_TIME_BASE = "study_time_base"
STUDY_RAM_RBD = "study_ram_rbd"
STUDY_RAM_FMECA = "study_ram_fmeca"
STUDY_RAM_SPOFS = "study_ram_spofs"
RAM_CHAPTERS = (STUDY_RAM_RBD, STUDY_RAM_FMECA, STUDY_RAM_SPOFS)
STUDY_RAM_BASIS = "study_ram_basis"
STUDY_RECOMMENDATIONS = "study_recommendations"

TITLES = {
    STUDY_METHOD: "Method and stage pipeline",
    STUDY_LIMITATIONS: "Limitations",
    STUDY_INPUTS: "Inputs and assumptions",
    STUDY_LOAD: "High-resolution load and BESS requirements",
    STUDY_TIME_BASE: "Time base and fidelity",
    STUDY_RAM_RBD: "Reliability block diagram",
    STUDY_RAM_FMECA: "Failure modes and criticality (FMECA)",
    STUDY_RAM_SPOFS: "Single points of failure",
    STUDY_RAM_BASIS: "Appendix: basis of the reliability work",
    STUDY_RECOMMENDATIONS: "Findings and recommendations",
    INVESTMENT: "Investment case",
    ISLAND: "Islanding and control",
    GRID_READINESS: "Grid readiness (screening)",
    GRID_RISK: "Grid risk to production",
    TEMPLATE_LEDGER: "Template assumptions",
}

#: The island report tables a chapter shows (the hourly and per-event ones
#: stay in the campus panel and its export).
ISLAND_TABLES = ("requirements", "costs", "static_summary", "freq_summary")

NO_TEMPLATE_LEDGER = "no template ledger for this project"
NO_STUDY_METHOD = ("no study-chain record for this project: the stage pipeline is not established")
NO_STUDY_INPUTS = ("the study chain's assumptions could not be read for this project: its inputs and "
                   "assumptions are not established")
NO_STUDY_LOAD = ("no current high-resolution load run is available for this project: its load and BESS "
                 "requirements are not established")
NO_STUDY_TIME_BASE = ("the time base and its fidelity could not be read for this project: they are not "
                      "established")
#: The four-stage BESS sizing (DC chain 19) has no stored source yet; its rows are stated, never filled.
NO_BESS_SIZING = ("Four-stage BESS requirement: not run in this server session, so there is no stored requirement table "
                  "to show here (the record is kept in memory and a restart clears it). This report does not start a "
                  "sizing run.")
NO_STUDY_LIMITATIONS = ("no study-chain record for this project: its limitations are not established")

NO_INVESTMENT = ("no investment case has been stored for this project: run it from the "
                 "Investment tab")
NO_GRID_READINESS = ("no grid-readiness scorecard for this project: it needs a saved network")
NO_GRID_RISK = ("no grid risk to production for this project: it needs a solve of the open project")
NO_ISLAND = ("no island check and no grid-forming recommendation for this project: run the "
             "campus study with island requirements")


def _num(v: Any) -> float | None:
    return finite(v)


def _pct(v: Any) -> float | None:
    x = _num(v)
    return None if x is None else round(100.0 * x, 4)


def _g(v: Any) -> str:
    x = _num(v)
    return F.NOT_ESTABLISHED if x is None else f"{x:g}"


# ── the investment case ─────────────────────────────────────────────────────


def investment_payload(report: dict | None, *, stale: bool | None = None) -> dict | None:
    """The chapter's facts from a stored investment case report (JSON), or
    None when it has none."""
    if not isinstance(report, dict) or not report.get("sections"):
        return None
    p = ((report.get("sections") or {}).get("project") or {}).get("payload") or {}
    cf = p.get("counterfactual") if isinstance(p.get("counterfactual"), dict) else {}
    be = p.get("island_breakeven") if isinstance(p.get("island_breakeven"), dict) else {}
    irr_pre = report.get("project_irr_pre_tax", p.get("project_pre_tax_irr"))
    irr_post = report.get("project_irr_post_tax", p.get("project_post_tax_irr"))
    money = MT.stored_block(p)
    warning = MT.other_currency(money, every=True) if money else None
    return {
        "currency": p.get("currency"),
        "owner": p.get("owner"),
        "cod_year": p.get("cod_year"),
        "analysis_years": p.get("analysis_years"),
        "npv_at_wacc_eur": _num(report.get("npv_at_wacc")),
        "project_pre_tax_npv_eur": _num(p.get("project_pre_tax_npv")),
        # Only where the case counts an end value (END-VALUE-1): other reports keep their content.
        **{out: _num(p[key]) for out, key in (("npv_without_end_value_eur", "project_post_tax_npv_without_end_value"),
                                              ("pre_tax_npv_without_end_value_eur", "project_pre_tax_npv_without_end_value"))
           if key in p},
        "project_irr_pre_tax_pct": _pct(irr_pre),
        "project_irr_post_tax_pct": _pct(irr_post),
        "payback_years": _num(p.get("payback_years")),
        "lcoe_eur_per_mwh": _num(report.get("lcoe_finance_consistent_eur_per_mwh")),
        # Only when there is a reason, so a report stored without one keeps its evidence hash.
        **({"lcoe_not_established": why} if (why := p.get("lcoe_not_established")) else {}),
        **({"irr_notes": marked} if (marked := stored_notes(p)) else {}),
        **({"without_owner": left_out} if (left_out := without_owner_words(p.get("flags"))) else {}),
        "min_dscr": _num(report.get("min_dscr")),
        "basis_statement": p.get("basis_statement"),
        # Costs in another currency than the case's, all named (MONEY-YEAR-2). The key is there only with a
        # warning: the evidence hash covers this payload, and stored reports have none.
        **({"currency_warning": warning} if warning else {}),
        "compared_with": cf.get("basis") if cf.get("present", True) else None,
        "no_counterfactual": cf.get("basis") if cf and not cf.get("present", True) else None,
        "counterfactual_notes": [str(n) for n in cf.get("notes") or []],
        "island_breakeven_eur_per_year": _num(be.get("eur_per_year")),
        "island_breakeven_text": be.get("text"),
        "completeness": dict(report.get("completeness") or {}),
        # only when there are any: the evidence of every other report keeps its hash
        **({"campus_cost_marks": marks} if (marks := cost_marks(p)) else {}),
        "stale": stale,
    }


_PAYBACK_COLLECTED = "Payback (years)"


def investment_table_for_display(table):
    """The investment table with the payback named as on the pages: from the financial close."""
    name = f"{FW.name('payback_years')} (years)"
    return table.model_copy(update={"rows": [[name, *r[1:]] if r[0] == _PAYBACK_COLLECTED else r
                                             for r in table.rows]})


def investment_table(payload: dict, source_path: str):
    from services.reports.evidence import EvidenceTable

    # A missing currency reads "report currency", never a silent € (GK B (72) cond. 4).
    cur = FW.unit("project_npv", payload.get("currency"))
    rows = [
        (FW.name("project_npv"), F.fmt_number(payload.get("npv_at_wacc_eur"), unit=cur)),
        *([(FW.name("project_npv_no_end_value"), F.fmt_number(payload["npv_without_end_value_eur"], unit=cur))]
          if "npv_without_end_value_eur" in payload else []),
        (FW.name("project_npv_pre_tax"), F.fmt_number(payload.get("project_pre_tax_npv_eur"), unit=cur)),
        *([(FW.name("project_npv_pre_tax_no_end_value"),
            F.fmt_number(payload["pre_tax_npv_without_end_value_eur"], unit=cur))]
          if "pre_tax_npv_without_end_value_eur" in payload else []),
        ("Project IRR before tax", F.fmt_number(payload.get("project_irr_pre_tax_pct"), unit="%", digits=1)),
        ("Project IRR after tax", F.fmt_number(payload.get("project_irr_post_tax_pct"), unit="%", digits=1)),
        # As collected: the evidence hash of every stored report holds this label. The reader's words
        # (`FW.name("payback_years")`) are put in at assembly (`investment_table_for_display`).
        (_PAYBACK_COLLECTED, F.fmt_number(payload.get("payback_years"), digits=1)),
        # `lcoe_eur_per_mwh` is the finance-consistent NOMINAL figure (`_investment_payload`).
        (FW.name("lcoe_nominal"),
         F.fmt_number(payload.get("lcoe_eur_per_mwh"),
                      unit=FW.unit("lcoe_nominal", payload.get("currency")), digits=1)),
        ("Minimum DSCR", F.fmt_number(payload.get("min_dscr"), digits=2)),
        ("Compared with", F.fmt_text(payload.get("compared_with")) if payload.get("compared_with")
         else "nothing: incremental = total" if payload.get("no_counterfactual")
         else F.fmt_text(None)),
        ("Price basis", F.fmt_text(payload.get("basis_statement"))),
    ]
    if payload.get("currency_warning"):
        rows.append(("Costs in another currency", F.fmt_text(payload["currency_warning"])))
    cod, years = payload.get("cod_year"), _num(payload.get("analysis_years"))
    if isinstance(cod, int) and years is not None and years > 0:
        # Issue 28 (owner option A): the valuation runs from commissioning for the analysis years, which can
        # be longer than the plan's periods the Guided results show; say so in years taken from the inputs.
        rows.append(("Valued over", f"{cod}–{cod + int(years)} ({int(years)} years)"))
    if payload.get("island_breakeven_text"):
        rows.append((ISLAND_BREAKEVEN_LABEL, F.fmt_text(payload["island_breakeven_text"])))
    return EvidenceTable(table_id=INVESTMENT, columns=["Item", "Value"], rows=[list(r) for r in rows],
                         caption="Investment case: headline figures", source_path=source_path)


def investment_disclosures(payload: dict) -> list[str]:
    out = []
    if payload.get("stale"):
        out.append("Investment case — out of date: its inputs or the app's calculation changed since "
                   "the case ran. Its figures are the last run's. Run the investment case again.")
    out += [f"Investment case: {m}" for m in payload.get("campus_cost_marks") or []]
    if payload.get("without_owner"):
        out.append(f"Investment case: {payload['without_owner']}")
    if payload.get("compared_with"):
        out.append(f"Investment case — the incremental figures are {payload['compared_with']}.")
    elif payload.get("no_counterfactual"):
        out.append(f"Investment case — {payload['no_counterfactual']}.")
    if payload.get("lcoe_not_established"):
        out.append(f"Investment case: no LCOE, because {payload['lcoe_not_established']}.")
    for series, when in (("project_pre_tax", "before"), ("project_post_tax", "after")):
        if text := note_of(payload, series):
            out.append(f"Investment case, project IRR {when} tax: {text}")
    out += [f"Investment case — {n}" for n in payload.get("counterfactual_notes") or []]
    if payload.get("island_breakeven_text"):
        out.append(f"Investment case: the {ISLAND_BREAKEVEN_LABEL.lower()} is a threshold the island "
                   "capability would have to reach, not a value the case earns; it is not in the NPV.")
    return out


# ── the island and its control ──────────────────────────────────────────────


def island_payload(source: dict | None) -> dict | None:
    """The chapter's facts from ``{report: island_report(...), gfm:
    get_settings(...)}``, or None when neither has anything."""
    if not isinstance(source, dict):
        return None
    report = source.get("report") if isinstance(source.get("report"), dict) else None
    gfm = source.get("gfm") if isinstance(source.get("gfm"), dict) else None
    tables = {t["id"]: {"title": t.get("title"), "model": t.get("model"), "columns": list(t.get("columns") or []),
                        "rows": [list(r) for r in t.get("rows") or []],
                        **({"hours_note": t["hours_note"]} if t.get("hours_note") else {})}
              for t in (report or {}).get("tables") or [] if t.get("id") in ISLAND_TABLES}
    rec = (gfm or {}).get("recommendation") if gfm else None
    # the last apply's record outlives the run's recommendation (#310 review)
    applied = (gfm or {}).get("applied") or (rec or {}).get("applied")
    if not tables and not rec and not applied:
        return None
    out: dict[str, Any] = {"caveat": (report or {}).get("caveat"),
                           "missing": list((report or {}).get("missing") or []), "tables": tables}
    if rec:
        out["gfm"] = {
            "state": gfm.get("state"), "status": rec.get("status"), "label": rec.get("label"),
            **{key: rec[key] for key in ("hours_limit", "left_out") if rec.get(key)},
            "simulations": rec.get("simulations"), "max_simulations": rec.get("max_simulations"),
            "margin_pct": _pct(rec.get("margin")),
            "settings": rec.get("settings") or {}, "capacity": list(rec.get("capacity") or []),
            "applied": applied,
        }
    elif gfm:
        out["gfm"] = {"state": gfm.get("state"), "reason": gfm.get("reason")}
        if applied:                       # only with a record: other reports keep their evidence hash
            out["gfm"]["applied"] = applied
    return out


def island_tables(payload: dict, source_path: str) -> dict:
    from services.reports.evidence import EvidenceTable

    out = {}
    for tid in ISLAND_TABLES:
        t = payload["tables"].get(tid)
        if not t:
            continue
        # The costs table says in its status and reason why a cell is empty, so it stays empty.
        rows = [["" if v is None and tid == "costs" else _g(v) if _num(v) is not None else F.fmt_text(v)
                 for v in r] for r in t["rows"]]
        out[f"island_{tid}"] = EvidenceTable(
            table_id=f"island_{tid}", columns=t["columns"], rows=rows,
            caption=(f"{t['title']} ({t['model']})" if t.get("model") else t["title"])
            + (f". {t['hours_note']}" if t.get("hours_note") else ""),
            source_path=f"{source_path}/tables/{tid}")
    gfm = payload.get("gfm") or {}
    rows = []
    for unit, s in sorted((gfm.get("settings") or {}).items()):
        cur, rec = s.get("current") or {}, s.get("recommended") or {}
        for field in ("droop_pct", "tau_f_s", "H_v_s", "i_max_pu", "H_equivalent_s"):
            if field in cur:
                rows.append([unit, s.get("model", ""), field, _g(cur[field]), _g(rec.get(field, cur[field]))])
    if rows:
        out["island_gfm_settings"] = EvidenceTable(
            table_id="island_gfm_settings",
            # an incomplete search is never a verdict (#303): its settings are the best so far
            columns=["Unit", "Control", "Setting", "Current",
                     "Best found so far" if gfm.get("status") == "incomplete" else "Recommended"],
            rows=rows, caption="Grid-forming settings (heuristic screening)",
            source_path=f"{source_path}/gfm/settings")
    # delta None: no finite amount passes (a collapse); the row's note says what it needs instead
    cap = [[c.get("case", ""), c.get("kind", ""),
            f"+{_g(c.get('delta'))} {c.get('unit', '')}".strip() if _num(c.get("delta")) is not None
            else F.fmt_text(c.get("note") or "no finite amount"),
            F.fmt_text(c.get("binding"))] for c in gfm.get("capacity") or []]
    if cap:
        out["island_gfm_capacity"] = EvidenceTable(
            table_id="island_gfm_capacity", columns=["Case", "Kind", "Needed", "Binding check"], rows=cap,
            caption="Capacity needed where no grid-forming setting passes",
            source_path=f"{source_path}/gfm/capacity")
    return out


_GFM_STATUS = {
    "recommended": "grid-forming settings within the bounds make every event this search covers pass with margin",
    "unchanged": "the current grid-forming settings pass with margin in every event this search covers",
    "not_achievable": "no grid-forming setting within the bounds passes: capacity is needed",
    "incomplete": "the grid-forming search stopped at its simulation cap before it could decide",
    "nothing_checked": "nothing was checked, because the run has no event that grid-forming settings can change",
}


def island_disclosures(payload: dict) -> list[str]:
    out = []
    if payload.get("caveat"):
        out.append(f"Islanding and control — {payload['caveat']}")
    if payload.get("missing"):
        out.append("Islanding and control — not established: " + ", ".join(payload["missing"]) + ".")
    gfm = payload.get("gfm") or {}
    if gfm.get("status"):
        line = f"Islanding and control — {gfm.get('label') or 'heuristic screening'}: {_GFM_STATUS.get(gfm['status'], gfm['status'])}"
        if gfm.get("hours_limit"):
            line += f" {gfm['hours_limit']}"
        if gfm.get("state") == "stale":
            line += " (the campus run changed since; the settings are the last recommendation's)"
        out.append(line + "." + (f" {gfm['left_out']}" if gfm.get("left_out") else ""))
    elif gfm.get("reason"):
        out.append(f"Islanding and control — grid-forming settings: {gfm['reason']}.")
    applied = gfm.get("applied")
    if isinstance(applied, dict) and applied.get("hub_resolve_needed"):
        out.append("Islanding and control — the recommended settings were applied to the island data; "
                   "Re-solve the hub: these settings change its island rows.")
    elif isinstance(applied, dict):
        out.append("Islanding and control — the recommended settings were applied to the island data; "
                   "island constraints are off, so the hub solve does not read them.")
    return out


# ── the grid-readiness scorecard (DC grid readiness 02) ────────────────────

_VERDICT_WORD = {"pass": "Pass", "warn": "Warn", "fail": "Fail", "unknown": "Unknown"}


def grid_readiness_payload(source: dict | None) -> dict | None:
    """The chapter's facts from ``grid_readiness(...)``: its rows (limit and
    project value as numbers where they are), the profile and the counts;
    None when there is no scorecard."""
    if not isinstance(source, dict) or not isinstance(source.get("rows"), list):
        return None
    rows = []
    for r in source["rows"]:
        value = r.get("project_value")
        if isinstance(value, dict):          # LOLE: {lole_h_per_year, ci_h_per_year, horizon_years}
            value = value.get("lole_h_per_year")
        row = {"id": r.get("id"), "requirement": r.get("requirement"), "limit": r.get("limit"),
               "unit": r.get("unit"), "project_value": value, "verdict": r.get("verdict"),
               "assumed": bool(r.get("assumed")), "source": r.get("source")}
        after = r.get("after_battery")
        if isinstance(after, dict):          # DC 03: the value once the battery/UPS has smoothed
            row["after_battery"] = {"value": after.get("value"), "verdict": after.get("verdict")}
        rows.append(row)
    payload = {"profile": dict(source.get("profile") or {}), "rows": rows,
               "summary": dict(source.get("summary") or {}), "envelope": bool(source.get("envelope"))}
    # What the scorecard calls the load whose step it reads ("AI-training load", "site load", ...).
    # Only when it names one, so a report without it keeps its evidence hash.
    if isinstance(source.get("load_words"), str) and source["load_words"].strip():
        payload["load_words"] = source["load_words"].strip()
    # Only when there are some, so a report without excluded rows keeps its evidence hash.
    excluded = [{"id": e.get("id"), "requirement": e.get("requirement"), "reason": e.get("reason")}
                for e in source.get("excluded") or [] if isinstance(e, dict)]
    if excluded:
        payload["excluded"] = excluded
    # DC 14 S3: the deployment-unit layout, only with one, so a report without
    # it keeps its evidence hash.
    if isinstance(source.get("dc_layout"), dict):
        payload["campus_layout"] = dict(source["dc_layout"])
    return payload


def _cell(v: Any, unit: str | None) -> str:
    x = _num(v)
    if x is not None:
        return f"{x:.4g}{f' {unit}' if unit else ''}"
    return F.NOT_ESTABLISHED if v is None else F.fmt_text(v)


def _after_cell(row: dict) -> str:
    """``3.2 MW/min, Pass`` once smoothed; "not known yet" without a value;
    blank for a row the battery/UPS does not change."""
    after = row.get("after_battery")
    if after is None:
        return ""
    if _num(after.get("value")) is None:
        return "not known yet"
    verdict = _VERDICT_WORD.get(after.get("verdict"), str(after.get("verdict")))
    return f"{_cell(after['value'], row['unit'])}, {verdict}"


def grid_readiness_table(payload: dict, source_path: str):
    from services.reports.evidence import EvidenceTable

    # The after-battery column only when a row has one, so a report without a
    # smoothing battery/UPS keeps its table (and its evidence hash).
    mitigated = any("after_battery" in r for r in payload["rows"])
    rows = []
    for r in payload["rows"]:
        cells = [F.fmt_text(r["requirement"]), _cell(r["limit"], r["unit"]),
                 _cell(r["project_value"], r["unit"]), _VERDICT_WORD.get(r["verdict"], str(r["verdict"]))]
        if mitigated:
            cells.append(_after_cell(r))
        rows.append([*cells, "assumed" if r["assumed"] else "", F.fmt_text(r["source"])])
    columns = ["Requirement", "Limit", "Project", "Verdict",
               *(["After battery/UPS"] if mitigated else []), "Assumed", "Source"]
    title = payload["profile"].get("title") or payload["profile"].get("id")
    return EvidenceTable(table_id=GRID_READINESS, columns=columns,
                         rows=rows, caption=f"Grid-readiness screening against {title}",
                         source_path=f"{source_path}/rows")


#: The layout tables' ids (DC 14 S3), placed in this chapter by their source path.
CAMPUS_LAYOUT = "grid_readiness_campus_layout"
CAMPUS_LAYOUT_PHASES = "grid_readiness_du_in_service"
#: A layout class in words; an unknown key reads as itself (GK A2 (6) N1).
LAYOUT_CLASS_WORDS = {"compute": "Compute", "support": "Support", "chillers": "Chillers",
                      "mechanical": "Mechanical"}
LAYOUT_UNIT_WORDS = {"du": "Each deployment unit", "core": "Core unit"}


def grid_readiness_tables(payload: dict, source_path: str) -> dict:
    """The scorecard table, plus with a DC 14 layout the "Campus layout" table
    and (staged) the DUs in service per phase."""
    from services.dc_layout import SIZING_PF
    from services.reports.evidence import EvidenceTable

    out = {GRID_READINESS: grid_readiness_table(payload, source_path)}
    lay = payload.get("campus_layout")
    if not isinstance(lay, dict) or not isinstance(lay.get("rows"), list):
        return out
    out[CAMPUS_LAYOUT] = EvidenceTable(
        table_id=CAMPUS_LAYOUT,
        columns=["Unit", "Class", "Transformers", "LV", "Peak", "Loading"],
        rows=[[LAYOUT_UNIT_WORDS.get(r["unit"], str(r["unit"])),
               LAYOUT_CLASS_WORDS.get(r["class"], str(r["class"])),
               f"{r['count']} × {r['mva']:g}{_NBSP}MVA", f"{r['lv_kv']:g}{_NBSP}kV",
               f"{r['peak_mw']:.3f}{_NBSP}MW", f"{r['loading_pct']:.1f}{_NBSP}%"]
              for r in lay["rows"]],
        caption=f"Campus layout (deployment units, DU): {lay['du_count']} DUs and a core unit "
                f"(loading is peak over count × MVA × {SIZING_PF:g})",
        source_path=f"{source_path}/campus_layout/rows")
    if isinstance(lay.get("in_service"), list):
        out[CAMPUS_LAYOUT_PHASES] = EvidenceTable(
            table_id=CAMPUS_LAYOUT_PHASES, columns=["Period", "IT", "Deployment units in service"],
            rows=[[str(p["period"]), f"{p['it_mw']:g}{_NBSP}MW", str(p["du_count"])]
                  for p in lay["in_service"]],
            caption="Deployment units in service per phase",
            source_path=f"{source_path}/campus_layout/in_service")
    return out


def grid_readiness_disclosures(payload: dict) -> list[str]:
    head = "Grid readiness"
    s = payload.get("summary") or {}
    out = [f"{head} — an advisory screening, not a compliance study: nothing in it blocks a run, and a "
           "fail is a red flag to take to the network operator. Unknown means an input is missing, "
           "never a pass.",
           f"{head} — {s.get('red_flags', 0)} red flag(s), {s.get('unknown', 0)} unknown, "
           f"{s.get('assumed', 0)} on an assumed limit."]
    if payload.get("excluded"):
        out.append(f"{head} — left out as not applicable to this project, with no verdict and outside "
                   "the counts: " + "; ".join(f"{e['requirement'] or e['id']} ({e['reason']})"
                                                for e in payload["excluded"]) + ".")
    if payload.get("envelope"):
        words = payload.get("load_words") or "AI-training load"
        backup = "BESS" if words == "site load" else "UPS/BESS"   # no UPS on a non-data-centre site
        side = "load-side" if words == "site load" else "IT-side"  # IT is data-centre wording
        out.append(f"{head} — the ramp, oscillation and voltage-change rows read the {words} "
                   f"envelope {side} at the point of connection, before {backup} smoothing: before "
                   "mitigation, not final.")
    if any("after_battery" in r for r in payload["rows"]):
        out.append(f"{head} — {s.get('pass_after_mitigation', 0)} of {s.get('red_flags', 0)} red flag(s) "
                   "pass after the site's battery/UPS smoothing (a closed-form screen, not a dynamic "
                   "study); the Verdict column stays before mitigation.")
    if any(str(r["id"]).startswith("dynamic:") for r in payload["rows"]):
        out.append(f"{head} — the grid code's dynamic requirements need a dynamic (EMT) study; a "
                   "steady-state screening never passes them.")
    assumed = [str(r["requirement"]) for r in payload["rows"] if r["assumed"] and r["limit"] is not None]
    if assumed:
        out.append(f"{head} — assumed limits, to confirm with the network operator: "
                   + "; ".join(assumed) + ".")
    lay = payload.get("campus_layout")
    if isinstance(lay, dict):
        if lay.get("error"):
            out.append(f"{head} — the campus layout is not shown: {lay['error']}.")
        elif lay.get("n1_words"):
            out.append(f"{head} — {lay['n1_words']}")
    return out


# ── template assumptions (metadata, never a measurement) ──────────────────


def template_ledger_payload(meta: dict | None, run: dict | None = None,
                           load_growth: dict | None = None) -> dict | None:
    """Read assumptions as stored; disclose damaged or inconsistent metadata.
    ``run`` is what the last study run fell back on (template-e2e 08):
    ``{"recorded": bool, "rows": [...]}`` (``run_assumptions`` rows); None
    when no study ran, and then the payload is as before. ``load_growth`` is the open
    project's stored load growth (``load_growth_rows`` input; homer-parity 04e):
    its rows follow the ledger's."""
    if not isinstance(meta, dict) or ("ledger" not in meta and "growth_inputs" not in meta):
        return None
    missing_ledger = "ledger" not in meta
    raw = meta.get("ledger", [])
    notices: list[str] = [NO_TEMPLATE_LEDGER] if missing_ledger else []
    if not isinstance(raw, list):
        raw = []
        notices.append("Template ledger integrity: invalid ledger list.")
    rows = []
    seen = set()
    for number, row in enumerate(raw, 1):
        if not isinstance(row, dict) or not isinstance(row.get("item"), str) or not row["item"].strip():
            notices.append(f"Template ledger integrity: invalid row {number}.")
            continue
        item = row["item"]
        if item in seen:
            notices.append(f"Template ledger integrity: duplicate item {item} (all rows retained).")
        seen.add(item)
        rows.append({key: row.get(key) for key in ("item", "label", "value", "unit", "source", "note")})
    growth = meta.get("growth_inputs", [])
    if not isinstance(growth, list):
        notices.append("Template ledger integrity: invalid growth inputs list.")
        growth = []
    unresolved = set()
    for number, record in enumerate(growth, 1):
        if not isinstance(record, dict) or not isinstance(record.get("kind"), str) \
                or not record["kind"].strip() or type(record.get("year")) is not int \
                or type(record.get("set")) is not bool:
            notices.append(f"Template ledger integrity: invalid growth record {number}.")
            continue
        if record["set"] is False:
            item = f"placeholder {record['kind']} {record['year']}"
            if item in unresolved:
                notices.append(f"Template ledger integrity: duplicate growth record {record['kind']} {record['year']}.")
            unresolved.add(item)
            if item not in seen:
                notices.append(f"Template ledger integrity: unresolved {record['kind']} {record['year']} has no ledger row; "
                               "its value is not established.")
    for row in rows:
        if row["item"].startswith("placeholder ") and row["item"] not in unresolved:
            notices.append(f"Template ledger integrity: {row['item']} has no matching unresolved growth record; "
                           "the stored assumption is retained.")
    rows.sort(key=lambda row: row["item"] not in unresolved)
    payload = {"rows": rows, "integrity": notices}
    if isinstance(run, dict):
        payload["run"] = {
            "recorded": bool(run.get("recorded")),
            "rows": [{key: r.get(key) for key in ("label", "shown", "reason")}
                     for r in run.get("rows") or [] if isinstance(r, dict) and r.get("label")]}
    if load_growth:
        payload["load_growth"] = load_growth
    if missing_ledger:
        payload["missing_ledger"] = True
    return payload


def load_growth_rows(cfg, results_current: bool | None = None) -> dict | None:
    """The load growth assumption a report names (homer-parity 04e): per carrier the rate, the year it
    starts from and the multipliers derived from it; ``None`` without a stored rate. Carrier names as
    Model Horizon shows them. The values are the project's current settings, so ``results_current``
    (``solve_freshness``) says whether the results beside them were solved with them; a stored ``None``
    or non-number is left out, never raised on."""
    from services.solver.load_growth import plain_carrier

    def num(v):
        return isinstance(v, (int, float)) and not isinstance(v, bool)

    get = (lambda k: cfg.get(k)) if isinstance(cfg, dict) else (lambda k: getattr(cfg, k, None))
    rates = get("load_growth_pct_per_year") or {}
    if not rates:
        return None
    derived = get("load_scalers_derived") or {}
    scalers = get("load_scalers_by_carrier") or {}
    carriers = []
    for carrier, rate in rates.items():
        if not num(rate):
            continue
        have = scalers.get(carrier) or {}
        periods = {str(p): have.get(str(p)) for p in derived.get(carrier) or []}
        carriers.append({"carrier": plain_carrier(carrier), "rate_pct": rate,
                         "multipliers": {p: v for p, v in periods.items() if num(v)}})
    if not carriers:
        return None
    return {"base_year": get("load_growth_base_year"), "carriers": carriers,
            "results_current": results_current}


def template_ledger_table(payload: dict, source_path: str):
    from services.reports.evidence import EvidenceTable

    rows = [[F.fmt_text(row.get("label") or row.get("item")), F.fmt_text(row.get("value")),
             str(row.get("unit") or ""), F.fmt_text(row.get("source")), F.fmt_text(row.get("note"))]
            for row in payload["rows"]]
    growth = payload.get("load_growth")
    if isinstance(growth, dict):
        start = growth.get("base_year")
        source = "entered (current setting)"
        if growth.get("unreadable"):
            rows.append(["Load growth", "could not be read", "", source,
                         "the stored load growth settings could not be read for this report"])
            growth = {"carriers": []}
        elif growth.get("results_current") is False:
            source += " \u00b7 may differ from the results"
        from_year = f"from {start}" if start else "from the first investment period"
        for c in growth.get("carriers", []):
            rows.append([f"Load growth \u00b7 {c['carrier']}", F.fmt_text(c["rate_pct"]), "% per year", source, from_year])
            rows += [[f"Load multiplier \u00b7 {c['carrier']} \u00b7 {p}", F.fmt_text(round(v, 3)), "\u00d7", "derived from the growth rate", ""]
                     for p, v in c["multipliers"].items()]
    run = payload.get("run")
    if isinstance(run, dict):
        rows += [[F.fmt_text(row.get("label")), F.fmt_text(row.get("shown")), "",
                  "assumed by the run", F.fmt_text(row.get("reason"))]
                 for row in run["rows"]]
        if not run["rows"]:
            # An older study saved no list: "not recorded", never "none".
            rows.append(["Inputs the study run assumed",
                         "none" if run["recorded"] else "not recorded for this study",
                         "", "assumed by the run", ""])
    return EvidenceTable(table_id=TEMPLATE_LEDGER, columns=["Assumption", "Value", "Unit", "Source", "Note"],
                         rows=rows, caption="Template assumptions (not measurements)", source_path=source_path)


def template_ledger_disclosures(payload: dict) -> list[str]:
    growth = payload.get("load_growth")
    stale = [] if not isinstance(growth, dict) or growth.get("results_current") is not False else [
        "The load growth rows show the project's current settings. The results are out of date or not yet run, "
        "so they may not reflect them."]
    return ["Template assumptions are input metadata, not measured or validated results.",
            *payload.get("integrity", []), *stale]


# ── Grid risk to production (grid-to-process ticket 13) ─────────────────────
#
# The same words as the Results tab (`pages/results/GridRiskTab.tsx`, UX 9): the line labels, "out of date" (never
# "stale"), "upper bound" + "the lines may overlap", "Missing: <form word>", "Unavailable: no lost-production value",
# the flags in plain words, "€ 1.2 m" and "350 t/yr" with non-breaking spaces. `test_grid_risk_report` pins the
# parity with the tab's maps.

_NBSP = " "
GRID_RISK_PLACE_WORDS = {"campus_run": "campus study run", "site_transformer": "Site transformer",
                         "grid_import": "Grid connection", "run": "Run",
                         "campus_closed": "dips and restart, which do not support switches yet"}
GRID_RISK_FLAG_WORDS = {
    "no_inventory_credit": "no inventory credit, so it is conservative",
    "lower_bound": "some units are not known, so this is a lower bound",
    "stale": "out of date",
    "lost_production_value_missing": "no lost-production value",
    "several_shortfall_products": "several products, so the EUR cannot be given one value",
    "feedstock_inventory_not_credited": "feedstock tanks are not credited",
    "tank_standing_loss_counted": "the standing loss of the tank is counted in full, so the real loss can be a little lower",
    "repair_time_too_long_counted_in_full": "the repair time is too long against the modelled period to follow the tank, so the whole outage is counted at the largest output and the real loss is lower. Check the repair time",
    "repair_time_too_short_counted_in_full": "the repair time is too short against the time step to follow the tank, so a whole step is counted at the largest output and the real loss is lower. Check the repair time",
    "tank_level_not_repeating": "a tank ends the period at another level than it starts from, though the period is "
                                "taken to repeat, so the figure can be too high or too low",
    "mttr_missing": "no mean time to repair",
    "lost_production_capture_stale": "the network changed since the solve",
    "role_from_name": "the shortfall is read from its name",
}


def grid_risk_flag_words(flag: str) -> str:
    """A flag in plain words, never a key (the tab's `flagWords`)."""
    if flag.startswith("dip_stats_source:"):
        src = flag.split(":")[1]
        return {"demo": "demo dip statistics", "user": "the operator's dip statistics"}.get(
            src, "dip statistics of unknown source")
    if flag.startswith("tier_unset:"):
        return f"no criticality tier on {flag.split(':')[1]}"
    return GRID_RISK_FLAG_WORDS.get(flag, flag.replace("_", " "))


def _form_labels() -> dict[str, str]:
    try:
        from services.asset_schema.fields import fields_for
    except ImportError:                          # pragma: no cover - the schema ships with the backend
        return {}
    out: dict[str, str] = {}
    for comp in ("Link", "Bus", "Generator"):
        out.update({f.key: f.label for f in fields_for(comp)})
    return out


def grid_risk_missing_word(word: str | None, labels: dict[str, str] | None = None) -> str:
    """The form's own word for a missing input: its field label, else the place's name (the tab's `missingWord`)."""
    if not word:
        return "input"
    labels = _form_labels() if labels is None else labels
    return labels.get(word) or GRID_RISK_PLACE_WORDS.get(word) or word.replace("_", " ")


def _sig3(v: float) -> str:
    return f"{float(f'{v:.3g}'):g}"


def fmt_tonnes_year(t: float) -> str:
    """"1.2 kt/yr", "350 t/yr" (the tab's `fmtTonnesYear`)."""
    a = abs(t)
    v, u = (t / 1e6, "Mt") if a >= 1e6 else (t / 1e3, "kt") if a >= 1e3 else (t, "t")
    return f"{_sig3(v)}{_NBSP}{u}/yr"


def _sig(v: float, digits: int) -> str:
    """JS `toLocaleString('en', {maximumSignificantDigits})`: half away from zero, thousands commas."""
    d = Decimal(repr(float(v)))
    if d == 0:
        return "0"
    q = d.quantize(Decimal(1).scaleb(d.adjusted() - digits + 1), rounding=ROUND_HALF_UP)
    return f"{q:,f}".rstrip("0").rstrip(".") if "." in f"{q:f}" else f"{q:,f}"


def fmt_eur_short(eur: float) -> str:
    """The one money notation, unsigned: "€ 1.2 m", "€ 350 k", "€ 900" (the frontend's `utils/money.ts`;
    `money.cases.json` pins both)."""
    return fmt_money_short(eur, "EUR")


# `utils/money.ts` SYMBOL: a code it does not map prints as itself ("CHF 900").
MONEY_SYMBOL = {"EUR": "€", "USD": "$", "GBP": "£"}


def fmt_money_short(v: float, currency: str) -> str:
    """`money.ts` `money(v, currency)`, unsigned: "$ 4.13", "€ 350 k", "CHF 1.2 m"."""
    a = abs(v)
    body = (f"{_sig(a / 1e6, 2)}{_NBSP}m" if a >= 1e6 else f"{_sig(a / 1e3, 3)}{_NBSP}k" if a >= 1e3
            else _sig(a, 3))
    return f"{MONEY_SYMBOL.get(currency, currency)}{_NBSP}{body}"


def _grid_risk_cell(c: Any) -> dict:
    c = c if isinstance(c, dict) else {}
    return {"t_per_year": _num(c.get("t_per_year")), "eur_per_year": _num(c.get("eur_per_year")),
            "eur_flag": c.get("eur_flag")}


def _grid_risk_row_cell(c: Any) -> dict:
    """A sub-row's cell; an N-1 row also keeps its period's flags."""
    cell = _grid_risk_cell(c)
    if isinstance(c, dict) and isinstance(c.get("flags"), list):
        cell["flags"] = list(c["flags"])
    if isinstance(c, dict):
        cell.update({k: _num(c[k]) for k in GRID_RISK_BESIDE_WORDS if _num(c.get(k)) is not None})
    return cell


#: The figures beside an N-1 row's tonnes, in the tab's words (`besideWords`).
GRID_RISK_BESIDE_WORDS = {"gross_t_per_year": "all output lost",
                          "t_per_year_at_mean_length": "if every repair took exactly the average time"}


def grid_risk_beside(cell: dict | None) -> str:
    said = " · ".join(f"{words}: {fmt_tonnes_year(cell[k])}" for k, words in GRID_RISK_BESIDE_WORDS.items()
                      if (cell or {}).get(k) is not None)
    after = grid_risk_after_repair(cell)
    return f"{said}; {after[0].lower()}{after[1:]}" if after else said


def grid_risk_after_repair(cell: dict | None) -> str:
    """What an N-1 figure leaves out (E4-16b), in the tab's words (`afterRepairWords`): nothing where the tank covered
    none of the output lost."""
    from services.results.grid_risk_production import more_may_be_missing

    if not more_may_be_missing(cell):
        return ""
    return ("Counted until the units run again: if the plant has no spare capacity to refill its tank afterwards, "
            f"up to {fmt_tonnes_year(cell['gross_t_per_year'])} are missing")


#: Beside the total where a line may miss more than it counts, in the tab's words (`GridRiskTab.TotalTile`).
MORE_MAY_BE_MISSING = "the lines may overlap, but more is missing if the plant can't refill its tank"


#: The lines whose rows the table lists under them (the island's two, one per N-1 site transformer).
GRID_RISK_SUB_ROW_LINES = ("island", "n_1")


def grid_risk_payload(source: dict | None) -> dict | None:
    """The chapter's facts from `routers.results.grid_risk_production_of`: the lines (label, status, the missing
    inputs in the form's words, flags, basis, source files and stamp, per period), the island's two rows and the
    upper-bound total; None when there is no section (no solve)."""
    if not isinstance(source, dict) or not source.get("available") or not isinstance(source.get("lines"), list):
        return None
    labels = _form_labels()
    lines = []
    for ln in source["lines"]:
        lines.append({
            "key": ln.get("key"), "label": ln.get("label"), "status": ln.get("status"),
            "stale": bool(ln.get("stale")),
            "missing_words": [grid_risk_missing_word(m.get("word"), labels) for m in ln.get("missing_inputs") or []],
            "missing": list(ln.get("missing") or []), "flags": list(ln.get("flags") or []),
            "basis": ln.get("basis") or "", "source_files": list(ln.get("source_files") or []),
            "stamp": dict(ln.get("stamp") or {}),
            "by_period": {k: _grid_risk_row_cell(c) for k, c in (ln.get("by_period") or {}).items()},
            "rows": [{"key": r.get("key"), "label": r.get("label"), "flags": list(r.get("flags") or []),
                      "by_period": {k: _grid_risk_row_cell(c) for k, c in (r.get("by_period") or {}).items()}}
                     for r in ln.get("rows") or []],
        })
    total = source.get("total") or {}
    return {"periods": list(source.get("periods") or ["_"]), "unit": source.get("unit", "t/yr"),
            "overlap_label": source.get("overlap_label"), "lines": lines,
            "total": {"incomplete": bool(total.get("incomplete")),
                      "lower_bound_lines": list(total.get("lower_bound_lines") or []),
                      "by_period": {k: _grid_risk_cell(c) for k, c in (total.get("by_period") or {}).items()}}}


def _grid_risk_status(line: dict) -> str:
    """The tab's `statusWords`: never a raw key."""
    if line["stale"]:
        return "out of date"
    return {"missing": "missing", "partial": "partial"}.get(line["status"], "complete")


def _grid_risk_values(c: dict | None, missing_words: list[str] | None = None) -> tuple[str, str]:
    if missing_words is not None:
        return ("Missing: " + "; ".join(missing_words or ["input"]), "—")
    if not c or c["t_per_year"] is None:
        return ("—", "—")
    if c["eur_per_year"] is not None:
        eur = f"{fmt_eur_short(c['eur_per_year'])}/yr"
    elif c["eur_flag"] == "several_shortfall_products":
        eur = "Unavailable: several products, so the EUR cannot be given one value"
    else:
        eur = "Unavailable: no lost-production value"
    return fmt_tonnes_year(c["t_per_year"]), eur


def _stamp_words(stamp: dict) -> str:
    parts = []
    if stamp.get("run_at"):
        parts.append(f"run {str(stamp['run_at']).replace('T', ' ').replace('+00:00', ' UTC')}")
    if stamp.get("solved_at"):
        parts.append(f"solved {str(stamp['solved_at']).replace('T', ' ')}")
    if stamp.get("network_sha256"):
        parts.append(f"network {stamp['network_sha256']}")
    if stamp.get("revision"):
        parts.append(f"revision {stamp['revision']}")
    return ", ".join(parts)


def _period_word(p: str) -> str:
    return "" if p == "_" else str(p)


def grid_risk_table(payload: dict, source_path: str):
    from services.reports.evidence import EvidenceTable

    periods = payload["periods"]
    multi = len(periods) > 1
    rows = []
    for p in periods:
        lead = [_period_word(p)] if multi else []
        for ln in payload["lines"]:
            cell = ln["by_period"].get(p)
            missing = ln["missing_words"] if ln["status"] == "missing" or not cell or cell["t_per_year"] is None \
                else None
            t, eur = _grid_risk_values(cell, missing)
            source = ", ".join(ln["source_files"])
            stamp = _stamp_words(ln["stamp"])
            if stamp:
                source = f"{source} ({stamp})"
            notes = "; ".join(grid_risk_flag_words(f) for f in dict.fromkeys(ln["flags"]) if f != "stale")
            rows.append([*lead, F.fmt_text(ln["label"]), t, eur, _grid_risk_status(ln), notes, source])
            if ln["key"] in GRID_RISK_SUB_ROW_LINES and missing is None:
                for r in ln["rows"]:
                    rc = r["by_period"].get(p)
                    rt, reur = _grid_risk_values(rc)
                    rflags = dict.fromkeys([*r["flags"], *((rc or {}).get("flags") or [])])
                    rows.append([*lead, f"– {r['label']}", rt, reur, "",
                                 "; ".join(x for x in (grid_risk_beside(rc), *(grid_risk_flag_words(f) for f in rflags)) if x), ""])
        tt, teur = _grid_risk_values(payload["total"]["by_period"].get(p))
        more = any(grid_risk_after_repair(ln["by_period"].get(p)) for ln in payload["lines"])
        status = ("estimate" if more else "upper bound") + (", incomplete" if payload["total"]["incomplete"] else "")
        rows.append([*lead, "Total", tt, teur, status, MORE_MAY_BE_MISSING if more else "the lines may overlap", ""])
    columns = [*(["Period"] if multi else []), "Line", "t/yr", "EUR/yr", "Status", "Notes", "Source"]
    return EvidenceTable(table_id=GRID_RISK, columns=columns, rows=rows,
                         caption="Grid risk to production: lost tonnes, then EUR, per year",
                         source_path=f"{source_path}/lines")


def grid_risk_disclosures(payload: dict) -> list[str]:
    head = "Grid risk to production"
    lines = payload["lines"]
    more = any(grid_risk_after_repair(c) for ln in lines for c in ln["by_period"].values())
    out = [f"{head}: each grid risk as lost tonnes, then EUR, per year, as expected values, not a forecast. "
           + ("The total is an estimate: the lines may overlap (the same event can sit in two lines), but more is "
              "missing if the plant can't refill its tank." if more else
              "The total is an upper bound: the lines may overlap (the same event can sit in two lines).")]
    missing = [ln for ln in lines if ln["status"] == "missing"]
    if missing:
        n = len(missing)
        out.append(f"{head}: incomplete, {n} {'line is' if n == 1 else 'lines are'} missing ("
                   + "; ".join(f"{ln['label']}: Missing: {', '.join(ln['missing_words'] or ['input'])}"
                               for ln in missing) + "). A missing line is not 0.")
    partial = [f"{ln['label']} (some units are not known)" for ln in lines if ln["status"] == "partial"]
    if partial:
        out.append(f"{head}: lower bound for {' · '.join(partial)}.")
    out += [f"{head}: {ln['label']} assumes that the outages' lengths are spread around the repair time, with the same "
            "chance of a repair in every hour, so most outages are shorter than the average and a few much longer." for ln in lines if ln.get("key") == "n_1" and ln["status"] != "missing"]
    for ln in lines:
        for p, c in ln["by_period"].items():
            if after := grid_risk_after_repair(c):
                period = f" in {p}" if _period_word(p) else ""
                out.append(f"{head}: {ln['label']}{period}. {after}. The total holds the lower figure.")
    stale = [ln["label"] for ln in lines if ln["stale"]]
    if stale:
        out.append(f"{head}: out of date for {' · '.join(stale)} (the inputs changed since the run).")
    if any(c["t_per_year"] is not None and c["eur_per_year"] is None
           for ln in lines for c in ln["by_period"].values()):
        out.append(f"{head}: EUR is unavailable where no lost-production value is set; the tonnes stand.")
    if len(payload["periods"]) > 1:
        out.append(f"{head}: one row set per period; a period's figures are per year of that period, "
                   "never a horizon total.")
    return out


# ── Method and limitations (DC chain 33) ────────────────────────────────────
#
# Both chapters read the stage rows the Study chain stepper shows (`study_chain.chain_state`, the
# same object `GET /study-chain` returns) and use its words (`StudyChainStepper.tsx`, `ResultState.tsx`):
# "Not run yet", "Out of date", "Not available for this run". `test_report_study_chapters` pins the parity with
# the route.

STAGE_STATUS_WORDS = {"done": "Done", "skipped": "Skipped", "failed": "Failed", "running": "Running",
                      "not_run": "Not run yet", "out_of_date": "Out of date", "not_applicable": "Does not apply",
                      "unreadable": "Not available for this run"}


#: The setting a study read, as its page names it (``SETTING_WORDS`` of ``stageChain.tsx``).
_SETTING_WORDS = {
    "study_settings:island": "the island settings have changed",
    "study_settings:frequency_cuts": "the frequency cuts have changed",
    "study_settings:frequency": "the site's grid frequency has changed",
    "study_settings:connection_limits": "the connection limits have changed",
    "study_settings:site": "the project's site data has changed",
}


def _because_words(code: str, label: dict[str, str]) -> str:
    """One cause of "out of date" as the stepper's clause (``becauseWords``)."""
    import re

    if code == "network":
        return "the network changed since it ran"
    if code == "solve_rules":
        return "the app now solves this project more accurately"
    if code.startswith("ledger:"):
        return "an assumption it read has changed"
    if code.startswith("basis:"):
        return "a study-basis criterion it judged has changed"
    if code == "load_run":
        return "the load, its settings, the ramp limit or the battery has changed"
    if code == "load_run_gone":
        return "the load profile is not in this copy of the project"
    if code == "sizes":
        return "the unit sizes differ from the ones the study used"
    if code.startswith("study_settings"):
        return _SETTING_WORDS.get(code, "a reliability setting has changed")
    if code == "study_rules":
        return "an app update changed the reliability calculation"
    if code == "all_periods":
        return "its availability was not worked out for each investment period"
    if code == "connection_schedule":
        return ("an app update corrected the availability, which left out the connection schedule. "
                "Run the RAM stage again")
    if code == "branch_limits":
        return ("an app update corrected how the reliability diagram counts a limited connection or feeder. "
                "Run the RAM stage again")
    m = re.fullmatch(r"upstream:([^:]+):(.+)", code)
    if m:
        name = label.get(m.group(1), m.group(1))
        if m.group(2) == "not_applicable":
            return f"it ran before the app could tell that “{name}” does not apply here"
        return f"{name} ran again" if m.group(2) == "changed" else f"{name} is not up to date"
    return "an input it read has changed"


def _status_words(st: dict) -> str:
    """A stage's state as the page words it."""
    return st.get("state") or STAGE_STATUS_WORDS.get(st["status"], "Not available for this run")


def _added_words(names: list[str]) -> list[str]:
    """The assumptions added since the stage ran, as the stepper names them (``addedWords``)."""
    if len(names) < 2:
        return [f"the assumption “{n}” was added after it ran" for n in names]
    shown, more = [f"“{n}”" for n in names[:3]], len(names) - 3
    listed = f"{', '.join(shown)} and {more} more" if more > 0 else f"{', '.join(shown[:-1])} and {shown[-1]}"
    return [f"these assumptions were added after it ran: {listed}"]


def _stage_note(row: dict, label: dict[str, str]) -> str:
    status = row.get("status")
    if status == "out_of_date":
        added = [c.removeprefix(NEW_ROW) for c in row.get("stale_because") or [] if c.startswith(NEW_ROW)]
        causes = list(dict.fromkeys(_because_words(c, label) for c in row.get("stale_because") or []
                                    if not waits_on(c)
                                    and not c.startswith(NEW_ROW))) + _added_words(added)
        waiting = list(dict.fromkeys(label.get(s, s) for s in map(waits_on, row.get("stale_because") or []) if s))
        text = f"Out of date: {causes[0]}." if causes else "Out of date."
        text += "".join(f" {c[0].upper()}{c[1:]}." for c in causes[1:])
        text += f" Waiting on: {', '.join(waiting)}." if waiting else ""
        return text + (f" {asked}" if (asked := (row.get("next_run") or {}).get("text")) else "")
    if status == "skipped":
        reason = ((row.get("record") or {}).get("reason") or "").strip()
        return f"Skipped: {reason}" if reason else "Skipped."
    if status == "failed" and not marking.covers(row):
        reason = ((row.get("attempt") or {}).get("reason") or "").strip()
        return f"Failed: {reason}" if reason else "Failed: the run did not finish."
    if status == "unreadable":
        return "Its stored result could not be read."
    said = marking.covers(row) or (row.get("marking") or {}).get("line") or ""
    return " ".join(said.splitlines())


def study_stages_payload(chain: dict | None) -> dict | None:
    """The stage rows of the Study chain as stored; None when the chain could not be read at all."""
    if not isinstance(chain, dict) or not isinstance(chain.get("stages"), list):
        return None
    label = {r.get("stage"): r.get("label") for r in chain["stages"] if isinstance(r, dict)}
    stages = []
    for row in chain["stages"]:
        if not isinstance(row, dict) or not row.get("stage"):
            continue
        record = row.get("record") if isinstance(row.get("record"), dict) else {}
        stages.append({
            "stage": row["stage"], "label": row.get("label") or row["stage"],
            "status": row.get("status"), "state": row.get("state"), "again": (row.get("next_run") or {}).get("text"), "freshness": row.get("freshness"),
            "ran_at": record.get("ran_at"), "note": _stage_note(row, label),
            "assumed": [{"item": a.get("item"), "value": a.get("value"), "unit": a.get("unit"),
                         "moves_result": bool(a.get("moves_result"))}
                        for a in record.get("assumptions") or []
                        if isinstance(a, dict) and a.get("provenance") == "assumed"],
        })
    if not stages:
        return None
    return {"stages": stages, "started": bool(chain.get("started")), "problems": list(chain.get("problems") or [])}


def study_method_table(payload: dict, source_path: str):
    from services.reports.evidence import EvidenceTable

    rows = []
    for st in payload["stages"]:
        status = _status_words(st)
        ran = str(st["ran_at"])[:10] if st.get("ran_at") else ""
        rows.append([st["label"], status, ran, st["note"]])
    return EvidenceTable(table_id=STUDY_METHOD, columns=["Stage", "Status", "Ran", "Note"], rows=rows,
                         caption="The study stages in run order, as the Study chain shows them",
                         source_path=source_path)


def study_method_disclosures(payload: dict) -> list[str]:
    out = []
    if not payload["started"]:
        out.append("No study stage has run for this project yet.")
    if any(st.get("state") == marking.UNTRACKED for st in payload["stages"]):
        out.append(f"The app does not track the stages marked “{marking.UNTRACKED}”, so they stay open here even when "
                   "they were run on their own pages.")
    out += [f"Study chain: {p}" for p in payload["problems"]]
    return out


def study_limitations_payload(chain_payload: dict | None, run_assumed: list[dict] | None = None) -> dict | None:
    """What the report cannot yet stand behind: stages not done, and assumed rows. ``chain_payload`` is
    ``study_stages_payload``'s; None when the chain was not read. ``uncompared`` names the done stages whose
    freshness could not be compared (the network not open or busy); ``problems`` says the chain reported one."""
    if chain_payload is None:
        return None
    gaps = [{"stage": st["label"], "status": _status_words(st),
             "note": st["note"]} for st in chain_payload["stages"] if st["status"] not in marking.NEEDS_NO_MARK]
    assumed = [{"stage": st["label"], **a} for st in chain_payload["stages"] for a in st["assumed"]]
    assumed += [{"stage": "Study run", "item": r.get("label"), "value": r.get("shown"), "unit": None,
                 "moves_result": None} for r in run_assumed or [] if isinstance(r, dict) and r.get("label")]
    return {"gaps": gaps, "assumed": assumed,
            "uncompared": [st["label"] for st in chain_payload["stages"]
                           if st["status"] == "done" and st.get("freshness") != "fresh"],
            "problems": bool(chain_payload["problems"])}


def study_limitations_table(payload: dict, source_path: str):
    from services.reports.evidence import EvidenceTable

    rows = [[g["stage"], g["status"], g["note"] or "Not established"] for g in payload["gaps"]]
    for a in payload["assumed"]:
        moves = {True: "moves the result", False: "does not move the result", None: ""}[a["moves_result"]]
        shown = " ".join(x for x in (F.fmt_text(a.get("value")), str(a.get("unit") or "")) if x)
        rows.append([a["stage"], "Assumed", f"{F.fmt_text(a.get('item'))}: {shown}" + (f" ({moves})" if moves else "")])
    return EvidenceTable(table_id=STUDY_LIMITATIONS, columns=["Stage", "Limitation", "Detail"], rows=rows,
                         caption="Stages not done and values assumed, listed from the study chain",
                         source_path=source_path)


def study_limitations_disclosures(payload: dict) -> list[str]:
    """Each line says only what the chain recorded: a stage's record with no assumed value is "none recorded",
    never "none assumed"."""
    out = []
    if not payload["gaps"] and not payload["assumed"]:
        out.append("Every stage is recorded as done and no assumed value is recorded.")
    else:
        out.append("Stage status is as the Study chain recorded it when this report was made.")
    if payload.get("uncompared"):
        out.append("Whether these stages are still current could not be compared: "
                   + ", ".join(payload["uncompared"]) + ".")
    if payload.get("problems"):
        out.append("The Study chain reported a problem (see the method chapter), so this list may be incomplete.")
    return out


def study_inputs_payload(source: dict | None) -> dict | None:
    """The rows of ``GET /study-chain/assumptions``, as returned; None when they could not be read."""
    if not isinstance(source, dict) or not isinstance(source.get("rows"), list):
        return None
    return {"rows": [dict(r) for r in source["rows"] if isinstance(r, dict)]}


_PROVENANCE_WORDS = {"assumed": "Assumed", "library": "Library", "user": "Entered", "imported": "Imported",
                     "measured": "Measured"}


def study_inputs_table(payload: dict, source_path: str):
    from services.reports.evidence import EvidenceTable

    rows = []
    for r in payload["rows"]:
        if r.get("unreadable"):
            shown = "Not readable"
        else:
            shown = F.fmt_text(r.get("shown"))
        moves = {True: "Moves the result", False: "Does not move the result"}.get(r.get("moves_result"),
                                                                                  "Not known")
        prov = _PROVENANCE_WORDS.get(r.get("provenance"), F.fmt_text(r.get("provenance")))
        rows.append([F.fmt_text(r.get("stage")), F.fmt_text(r.get("label")), shown, prov, moves,
                     F.fmt_text(r.get("source"))])
    return EvidenceTable(table_id=STUDY_INPUTS,
                         columns=["Stage", "Input", "Value", "Provenance", "Effect", "Source"], rows=rows,
                         caption="Every input the study used and where it came from, as the Study chain lists it",
                         source_path=source_path)


def study_inputs_disclosures(payload: dict) -> list[str]:
    rows = payload["rows"]
    if not rows:
        return ["The assumptions summary lists no input row for this project."]
    out = ["Rows are as the study chain's assumptions summary lists them when this report was made; they are "
           "not covered by the report's staleness check."]
    if any(r.get("unreadable") for r in rows):
        out.append("A source that could not be read is listed as not readable, so this list may be incomplete.")
    return out


def study_load_payload(view: dict | None, bess_record: dict | None = None) -> dict | None:
    """DC 07's stored smoothing run (``load_smoothing_view.state_view``), only for a current run; None for
    none, stale or an unreadable view. Its rows are stored as computed."""
    if not isinstance(view, dict) or view.get("state") != "current" \
            or not isinstance(view.get("requirements"), list):
        return None
    return {"digest": view.get("digest"),
            "requirements": [dict(r) for r in view["requirements"] if isinstance(r, dict)],
            "reconciliation": [dict(r) for r in view.get("reconciliation") or [] if isinstance(r, dict)],
            "soc_band": view.get("soc_band"), "soc_source": view.get("soc_source"),
            "ramp_as_run": view.get("ramp_as_run"), "windows": len(view.get("windows") or []),
            "schedule_note": view.get("schedule_note"), "notes": [str(n) for n in view.get("notes") or []],
            "bess_sizing": None, **bess_payload(bess_record)}


def study_load_reason(view: dict | None) -> str:
    """Why there is no current run to report, naming the run's state in DC 07's own words."""
    if not isinstance(view, dict):
        return NO_STUDY_LOAD
    state, own = view.get("state"), str(view.get("message") or "").strip()
    if state == "none":
        words = "the high-resolution run has not been generated"
    elif state == "stale":
        why = f" ({view['reason']})" if view.get("reason") else ""
        words = f"the high-resolution run is out of date{why}"
    elif state == "current":
        words = "the high-resolution run is current but its figures could not be read"
    elif state:
        words = f"the high-resolution run's state is not known ({state})"
    else:
        return own or NO_STUDY_LOAD
    return f"{words}: not established. {own}".strip()


_DEFUSE = str.maketrans({"*": "\u2217", "`": "\u2035", "[": "\uff3b"})


def _defuse(text: str) -> str:
    """Stored free text printed as data: the report writer's inline markup (bold, italic, code, link) is turned
    into look-alike characters so a stored note can never format the report or add a link."""
    return text.translate(_DEFUSE)


def _t(value: Any) -> str:
    return _defuse(F.fmt_text(value))


def _stored(value: Any, unit: str | None = None) -> str:
    """A stored value as stored (``str`` of the number, never rounded again); None is not established."""
    if value is None:
        return F.NOT_ESTABLISHED
    text = _t(value)
    return f"{text} {_defuse(str(unit))}" if unit else text


def study_load_table(payload: dict, source_path: str):
    from services.reports.evidence import EvidenceTable

    rows = []
    for r in payload["requirements"]:
        rows.append([F.fmt_text(r.get("quantity")), _stored(r.get("value"), r.get("unit")),
                     F.fmt_text(r.get("source")), F.fmt_text(r.get("note"))])
    for r in payload["reconciliation"]:
        rows.append([f"{F.fmt_text(r.get('id'))}: closed-form floor",
                     _stored(r.get("floor"), r.get("unit")), "closed form",
                     f"simulated {_stored(r.get('simulated'), r.get('unit'))}, "
                     f"{F.fmt_text(r.get('status'))}" + (f". {r['reason']}" if r.get("reason") else "")])
    rows += payload.get("bess_rows") or []
    return EvidenceTable(table_id=STUDY_LOAD, columns=["Quantity", "Value", "Basis", "Note"], rows=rows,
                         caption="Battery operating requirements from the high-resolution load windows",
                         source_path=source_path)


def _obj(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _items(value: Any) -> list:
    return value if isinstance(value, list) else []


def _bess_group(intent: str, gname: Any, group: dict, rows: list, lines: list) -> None:
    where = f"{_t(intent)} / {_t(gname)}"
    if group.get("note"):
        lines.append(f"{where}: {_t(group['note'])}")
    for key, q in _obj(group.get("quantities")).items():
        q = _obj(q)
        sized = q.get("status") == "sized"
        basis = (f"set by stage {_stored(q.get('binding_stage'))}" if sized
                 else f"not sized: {_t(q.get('reason'))}")
        held = ""
        if q.get("held") is not None:
            held = f"held {_stored(q['held'], q.get('unit'))}"
            if q.get("shortfall") is not None:
                held += f", shortfall {_stored(q['shortfall'], q.get('unit'))}"
        rows.append([f"{where}: {_t(q.get('label', key))}",
                     _stored(q.get("value"), q.get("unit")) if sized else "not sized", basis,
                     held or F.NOT_ESTABLISHED])
    a = group.get("availability")
    if isinstance(a, dict):
        line = (f"{where}: {_t(a.get('label'))}: {_stored(a.get('value_pct'), '%')} with "
                f"{_stored(a.get('strings'))} strings against a target of {_stored(a.get('target_pct'), '%')}")
        if a.get("indicative"):
            line += "; indicative only"
        for k in ("verdict_note", "note"):
            if a.get(k):
                line += f". {_t(a[k])}"
        lines.append(line)


def bess_payload(rec: dict | None) -> dict:
    """The load chapter's BESS requirement rows and lines from ``intent_jobs.bess_requirements`` (DC 19's stored
    table, ``bess_four_stage`` SCHEMA 1), read as stored: nothing is recomputed, no job is started, and the
    figures are outside the staleness check. Any schema other than the int 1 is named unknown and shows no
    figures; no record in this server process says so."""
    if not isinstance(rec, dict):
        return {"bess_rows": [], "bess_lines": [NO_BESS_SIZING]}
    lines = [f"BESS requirement from comparison {_t(rec.get('job_id'))}, finished "
             f"{_t(rec.get('finished_at'))} (status {_t(rec.get('status'))}), as stored: not covered "
             "by the report's staleness check; currency not checked here."]
    rows: list[list[str]] = []
    intents = rec.get("intents")
    if not isinstance(intents, list):
        return {"bess_rows": [], "bess_lines": lines + ["The stored BESS requirement could not be read."]}
    for entry in intents:
        entry = _obj(entry)
        name, table = entry.get("intent"), entry.get("bess_requirement")
        tag = f"Intent {_t(name)}"
        if table is None:
            lines.append(f"{tag}: no requirement table is held (its loop solved no round, or was aborted or "
                         "failed): not established.")
        elif not isinstance(table, dict):
            lines.append(f"{tag}: the stored requirement could not be read.")
        elif "refused" in table and "schema" not in table:
            lines.append(f"{tag}: refused: {_t(table['refused'])}")
        elif type(table.get("schema")) is not int or table["schema"] != 1:
            lines.append(f"{tag}: unknown schema ({_t(table.get('schema'))}); no figures shown.")
        else:
            lines += [f"{tag}: {_t(n)}" for n in _items(table.get("notes"))]
            for gname, group in _obj(table.get("groups")).items():
                _bess_group(str(name), gname, _obj(group), rows, lines)
    return {"bess_rows": rows, "bess_lines": lines}


_RAM_RECORD_KEYS = (("target_availability", "Target availability"), ("floor", "Floor"), ("check", "Check"))


def _record_value(value: Any) -> str:
    import json

    if isinstance(value, (dict, list)):
        try:
            return _defuse(json.dumps(value, ensure_ascii=False, default=str))
        except (TypeError, ValueError, RecursionError):
            return "could not be shown"
    return _stored(value)


def ram_record_lines(src: dict | None) -> list[str]:
    """The study-chain RAM stage record (``scenario_bundle_ram.json``) as stored: run, artefact, target, floor,
    check. None (no file) adds nothing; a file that could not be read says so."""
    from services.study_chain.record import LIMITS_KEY, SCHEDULE_KEY, lists_periods

    if not isinstance(src, dict):
        return []
    rec = src.get("record")
    if not isinstance(rec, dict):
        return ["The study-chain RAM stage record (scenario_bundle_ram.json) could not be read."]
    out = [f"Study-chain RAM stage record, run {_stored(rec.get('run_id'))}, artefact "
           f"{_stored(rec.get('artefact_id'))}, as stored: not covered by the report's staleness check."]
    per = rec.get("by_period")
    listed = lists_periods(per)
    counted = bool(rec.get(SCHEDULE_KEY))
    if not listed and not counted and "staged" in src and src["staged"] is None:
        out.append("Not checked: the project is not open or its study chain could not be read, so the report cannot "
                   "tell whether it has investment periods or a connection schedule. If it has either, run the RAM "
                   "stage again.")
    elif not listed and src.get("staged"):
        out.append("Out of date: its availability was not worked out for each investment period. Run the RAM "
                   "stage again.")
    elif src.get("scheduled") and not counted:
        out.append("Out of date: an app update corrected the availability, which left out the connection schedule. "
                   "Run the RAM stage again.")
    elif src.get("limited") and not rec.get(LIMITS_KEY):
        out.append("Out of date: an app update corrected how the reliability diagram counts a limited connection or "
                   "feeder. Run the RAM stage again.")
    elif listed and per.get("not_derated"):
        names = ", ".join(_stored(g) for g in _items(per["not_derated"]))
        out.append(f"No derate, because in service only in periods without critical load: {names}.")
    for key, label in _RAM_RECORD_KEYS:
        v = rec.get(key)
        form = "" if key == "target_availability" or v is None or isinstance(v, dict) \
            else " (stored in an unexpected form)"
        out.append(f"{label}: {_record_value(v)}{form}")
    return out


def study_load_disclosures(payload: dict) -> list[str]:
    out = [f"Run {F.fmt_text(payload.get('digest'))} over {payload['windows']} stored load windows. The figures are "
           "as the run recorded them, not recomputed, and are not covered by the report's staleness check."]
    if payload.get("schedule_note"):
        out.append(str(payload["schedule_note"]))
    out += payload["notes"]
    out += payload.get("bess_lines") or [NO_BESS_SIZING]
    return out


#: The states the time-base source reads as, each worded for the reader. The source is a live read of the open
#: network (there is no stored run, so no staleness state): a refusal is named, never filled.
_TIME_BASE_STATES = {
    "not_open": "the project is not open, so its time base cannot be read",
    "not_linked": "this project does not use linked representative days, so there is no time base to judge",
    "unreadable": "the time base could not be read from the project's network",
    "busy": "the project's network was being written to, so its time base could not be read just now",
}
_TIME_BASE_KEYS = ("n_days", "steps_linked", "steps_full", "total_hours", "metrics", "score", "stress_cases", "notes")


def study_time_base_payload(src: dict | None) -> dict | None:
    """The figures GET /time-base-fidelity returns, only for state ``current`` and the expected shape; None
    otherwise (the reason says which). The figures are kept as stored; the two plot series are not carried."""
    if not isinstance(src, dict) or src.get("state") != "current":
        return None
    fig = src.get("figures")
    if not isinstance(fig, dict) or any(k not in fig for k in _TIME_BASE_KEYS) \
            or not isinstance(fig["metrics"], list) or not isinstance(fig["score"], dict) \
            or not isinstance(fig["stress_cases"], list) or not isinstance(fig["notes"], list) \
            or not all(isinstance(m, dict) for m in fig["metrics"]) \
            or not all(isinstance(c, dict) and isinstance(c.get("days"), list) for c in fig["stress_cases"]):
        return None
    return {**{k: fig[k] for k in _TIME_BASE_KEYS}, "network_revision": src.get("network_revision")}


def study_time_base_reason(src: dict | None) -> str:
    """Why there are no figures to report, naming the source's state."""
    if not isinstance(src, dict) or not src.get("state"):
        return NO_STUDY_TIME_BASE
    state = src["state"]
    own = str(src.get("message") or "").strip()
    if state == "current":
        words = "the time base was read but its figures are not in the expected form"
    elif state in _TIME_BASE_STATES:
        words = _TIME_BASE_STATES[state]
    else:
        words = f"the time base's state is not known ({state})"
    return f"{words}: not established. {own}".strip()


def study_time_base_table(payload: dict, source_path: str):
    from services.reports.evidence import EvidenceTable

    rows = [["Representative days", _stored(payload["n_days"]), "linked days standing in for the year"],
            ["Steps, linked days", _stored(payload["steps_linked"]), ""],
            ["Steps, full year", _stored(payload["steps_full"]), ""],
            ["Total hours", _stored(payload["total_hours"], "h"), "equal on both sides"]]
    for m in payload["metrics"]:
        label = F.fmt_text(m.get("label"))
        rows.append([f"{label}, full year", _stored(m.get("full")), ""])
        rows.append([f"{label}, linked days", _stored(m.get("linked")), ""])
        rows.append([f"{label}, error", _stored(m.get("error_pct"), "%"), F.fmt_text(m["reason"]) if m.get("reason") else ""])
    sc = payload["score"]
    rows.append(["Fidelity score", _stored(sc.get("value")),
                 f"band {F.fmt_text(sc.get('band'))}; {F.fmt_text(sc.get('basis'))}"
                 + (f"; {sc['reason']}" if sc.get("reason") else "")])
    rows.append(["Fidelity score: worst metric", F.fmt_text(sc.get("worst_metric")), ""])
    rows.append(["Fidelity score: worst error", _stored(sc.get("worst_error_pct"), "%"), ""])
    rows.append(["Fidelity score: good within", _stored(sc.get("tolerance_pct"), "%"), ""])
    rows.append(["Fidelity score: fair within", _stored(sc.get("fair_pct"), "%"), ""])
    for c in payload["stress_cases"]:
        cid = F.fmt_text(c.get("id"))
        for key, unit in (("probability", None), ("severity_mwh", "MWh"), ("peak_net_load_mw", "MW"),
                          ("renewable_yield_mwh", "MWh")):
            rows.append([f"Stress case {cid}: {key}", _stored(c.get(key), unit), F.fmt_text(c.get("name"))])
        for d in c["days"]:
            rows.append([f"Stress case {cid}: day {F.fmt_text(d.get('date'))}",
                         _stored(d.get("weight_days"), "days"),
                         f"month {F.fmt_text(d.get('month'))}; stress {F.fmt_text(d.get('stress_id'))}; "
                         f"load x{_stored(d.get('load_multiplier'))}; "
                         f"availability x{_stored(d.get('availability_multiplier'))}"])
    return EvidenceTable(table_id=STUDY_TIME_BASE, columns=["Quantity", "Value", "Note"], rows=rows,
                         caption="How well the linked representative days stand in for the year, and the "
                                 "stress cases built on them",
                         source_path=source_path)


def study_time_base_disclosures(payload: dict) -> list[str]:
    out = [f"Read live from the project's open network (network revision {F.fmt_text(payload.get('network_revision'))}, "
           "unchanged during the read) when this report was made, as the time-base view returns it: not a stored "
           "run, not recomputed here, and not covered by the report's staleness check."]
    out += [str(n) for n in payload["notes"]]
    return out


#: The three RAM chapters (reliability block diagram, FMECA, single points of failure) read one live view of the
#: open network, the FMECA worksheet's own payload. Each is its own chapter with its own identity line and its own
#: "not established": the figures are printed as stored and never combined, converted, re-ranked or totalled.
NO_STUDY_RAM = {
    STUDY_RAM_RBD: "the reliability block diagram could not be read for this project: it is not established",
    STUDY_RAM_FMECA: "the failure modes and criticality could not be read for this project: they are not established",
    STUDY_RAM_SPOFS: "the single points of failure could not be read for this project: they are not established",
}
_RAM_STATES = {
    "not_open": "the project is not the open network, so its reliability model cannot be read",
    "busy": "the project's network or its saved reliability inputs were being written to, so they could not be "
            "read just now",
    "unreadable": "the project's reliability diagram or its saved reliability inputs could not be read",
    "refused": "the project's network has no reliability diagram to read",
}
_RAM_ROW_KEYS = {
    STUDY_RAM_RBD: ("path", "depth", "name", "kind", "rule", "capacity_mw", "availability", "unavailability",
                    "downtime_h_per_year", "mttr_hours", "source", "note"),
    STUDY_RAM_FMECA: ("mode_id", "name", "role", "failure_mode", "effect", "parent_block", "lowest_cut_order",
                      "spof", "occurrence_per_year", "severity_eur", "detection", "unavailability_contribution",
                      "criticality_eur_per_year", "criticality_basis", "redundancy_scenario", "recommendation"),
    STUDY_RAM_SPOFS: ("name", "role", "failure_mode", "effect", "lowest_cut_order", "redundancy_scenario",
                      "recommendation"),
}
_RAM_FMECA_KEYS = ("critical_bus", "critical_peak_mw", "voll_eur_per_mwh", "system_availability",
                   "criticality_basis", "criticality_basis_text", "max_cut_order", "truncated", "capped",
                   "sweep_reference", "assumptions")


def _ram_identity(src: dict) -> dict:
    out = {"network_revision": src.get("network_revision"), "inputs_digests": dict(src.get("digests") or {})}
    figs = src["figures"]
    if figs.get("solve_source"):
        out["solve_source"] = figs["solve_source"]
    if figs.get("left_out"):  # what an out-of-date study sized and the figures leave out (dc-expert 02)
        out["left_out_text"] = figs["left_out"]["text"]
    return out


def _ram_stages(figs: dict) -> dict:
    """A plan built in stages: which stage the chapter's figures are for, and every stage's own (E4-55)."""
    from services.adequacy.fmea_sweep_runner import STAGE_KEYS

    if not figs.get("stages"):
        return {}
    return {"stage": figs["stage"], "stages": [{k: s[k] for k in STAGE_KEYS if k in s} for s in figs["stages"]]}


def _ram_rows(figs: dict, key: str, kind: str) -> list[dict] | None:
    rows = figs.get(key)
    if not isinstance(rows, list) or not rows or not all(isinstance(r, dict) for r in rows):
        return None
    return [{k: r.get(k) for k in _RAM_ROW_KEYS[kind]} for r in rows]


def study_ram_payload(kind: str, src: dict | None, record: dict | None = None) -> dict | None:
    """One RAM chapter's payload from the live read, only for state ``current`` and the expected shape; None
    otherwise (the reason says which). Rows are kept as stored; nothing is derived."""
    if not isinstance(src, dict) or src.get("state") != "current" or not isinstance(src.get("figures"), dict):
        return None
    figs = src["figures"]
    ident = _ram_identity(src)
    if kind == STUDY_RAM_RBD:
        rows = _ram_rows(figs, "rbd_rows", kind)
        nc = figs.get("not_credited")
        if rows is None or not isinstance(nc, list):
            return None
        return {**ident, "rows": rows, "not_credited": nc, **_ram_stages(figs),
                **({"stage_record_lines": lines} if (lines := ram_record_lines(record)) else {})}
    if kind == STUDY_RAM_FMECA:
        rows = _ram_rows(figs, "rows", kind)
        if rows is None or any(k not in figs for k in _RAM_FMECA_KEYS) or not isinstance(figs["assumptions"], list):
            return None
        out = {**ident, "rows": rows, **{k: figs[k] for k in _RAM_FMECA_KEYS}}
        if figs["sweep_reference"] == "current":
            out["sweep_finished_at"] = src.get("sweep_finished_at")
            for r_out, r_in in zip(out["rows"], figs["rows"]):
                r_out["sweep_criticality_eur_per_year"] = r_in.get("sweep_criticality_eur_per_year")
                r_out["sweep_criticality_basis"] = r_in.get("sweep_criticality_basis")
        out.update(_ram_stages(figs))
        if figs.get("damage_by_stage"):
            from services.adequacy.fmea_sweep_runner import damage_cells

            out["damage_by_stage"] = [{**m, "cells": damage_cells(figs, m)} for m in figs["damage_by_stage"]]
        for k in ("maintenance", "maintenance_note", "damage_text"):
            if k in figs:
                out[k] = figs[k]
        return out
    spofs = figs.get("spofs")
    rows = figs.get("rows")
    if not isinstance(spofs, list) or not isinstance(rows, list) or not rows \
            or not all(isinstance(r, dict) for r in rows):
        return None
    flagged = [{k: r.get(k) for k in _RAM_ROW_KEYS[kind]} for r in rows if r.get("spof")]
    return {**ident, "spofs": spofs, "rows": flagged, **_ram_stages(figs)}


def study_ram_reason(kind: str, src: dict | None) -> str:
    """Why a RAM chapter has no figures, naming the source's state."""
    if not isinstance(src, dict) or not src.get("state"):
        return NO_STUDY_RAM[kind]
    state = src["state"]
    own = str(src.get("message") or "").strip()
    if state == "current":
        words = "the reliability model was read but its figures are not in the expected form"
    elif state in _RAM_STATES:
        words = _RAM_STATES[state]
    else:
        words = f"the reliability model's state is not known ({state})"
    return f"{words}: not established. {own}".strip()


def _ram_table(kind: str, columns: list[str], rows: list[list[str]], caption: str, source_path: str):
    from services.reports.evidence import EvidenceTable

    return EvidenceTable(table_id=kind, columns=columns, rows=rows, caption=caption, source_path=source_path)


def _text_or_blank(value: Any) -> str:
    """A stored text as stored; an empty one stays empty (it is not a missing figure)."""
    return "" if value == "" else F.fmt_text(value)


def study_ram_rbd_table(payload: dict, source_path: str):
    rows = [[F.fmt_text(r["path"]), F.fmt_text(r["kind"]), _text_or_blank(r["rule"]), _stored(r["capacity_mw"], "MW"),
             _stored(r["availability"]), _stored(r["unavailability"]), _stored(r["downtime_h_per_year"], "h/year"),
             _stored(r["mttr_hours"], "h"), _text_or_blank(r["source"]), _text_or_blank(r["note"])]
            for r in payload["rows"]]
    for nc in payload["not_credited"]:
        rows.append([F.fmt_text(nc.get("name")), "not credited", "", _stored(nc.get("capacity_mw"), "MW"), "", "", "",
                     "", F.fmt_text(nc.get("component")), F.fmt_text(nc.get("note"))])
    return _ram_table(STUDY_RAM_RBD, ["Block", "Kind", "Rule", "Capacity", "Availability", "Unavailability",
                                      "Downtime", "MTTR", "Source", "Note"], rows,
                      "The site's reliability block diagram, with each block's stored availability",
                      source_path)


def study_ram_fmeca_table(payload: dict, source_path: str):
    swept = payload["sweep_reference"] == "current"
    rows = []
    for r in payload["rows"]:
        row = [F.fmt_text(r["name"]), F.fmt_text(r["role"]), F.fmt_text(r["failure_mode"]),
               F.fmt_text(r["effect"]), _stored(r["lowest_cut_order"]), _stored(r["spof"]),
               _stored(r["occurrence_per_year"], "per year"), _stored(r["severity_eur"], "EUR"),
               F.fmt_text(r["detection"]), _stored(r["unavailability_contribution"]),
               _stored(r["criticality_eur_per_year"], "EUR/year"), F.fmt_text(r["criticality_basis"]),
               F.fmt_text(r["redundancy_scenario"]), F.fmt_text(r["recommendation"])]
        if swept:
            row += [_stored(r.get("sweep_criticality_eur_per_year"), "EUR/year"),
                    F.fmt_text(r.get("sweep_criticality_basis"))]
        rows.append(row)
    cols = ["Component", "Role", "Failure mode", "Effect", "Lowest cut order", "SPOF", "Occurrence", "Severity",
            "Detection", "Unavailability contribution", "Criticality", "Criticality basis", "Redundancy step",
            "Recommendation"]
    if swept:
        cols += ["Sweep criticality", "Sweep basis"]
    if payload.get("damage_by_stage"):
        cols += [*(f"Criticality in {s['stage']}" for s in payload["stages"]), "Criticality over the plan"]
        damage = {m["mode_id"]: m for m in payload["damage_by_stage"]}
        own = {r["mode_id"] for r in payload["rows"]}

        def cells(m):
            return [*(e if isinstance(e, str) else _stored(e, "EUR/year") for e in m["cells"]),
                    _stored(m["total_eur"], "EUR")]

        rows = [row + cells(damage[r["mode_id"]]) for row, r in zip(rows, payload["rows"])]
        # An element that stands only in other stages than the one shown.
        blank = [""] * (len(cols) - 4 - len(payload["stages"]))
        rows += [[F.fmt_text(m["name"]), "", F.fmt_text(m["failure_mode"]), *blank, *cells(m)]
                 for m in payload["damage_by_stage"] if m["mode_id"] not in own]
    head = [["Critical bus", F.fmt_text(payload["critical_bus"])],
            ["Critical peak", _stored(payload["critical_peak_mw"], "MW")],
            ["Value of lost load", _stored(payload["voll_eur_per_mwh"], "EUR/MWh")],
            ["System availability", _stored(payload["system_availability"])],
            ["Highest cut order", _stored(payload["max_cut_order"])],
            ["Truncated", _stored(payload["truncated"])], ["Capped", _stored(payload["capped"])]]
    rows = [r + [""] * (len(cols) - 2) for r in head] + rows
    return _ram_table(STUDY_RAM_FMECA, cols, rows,
                      "The failure modes of the site's reliability diagram, each criticality on its own stated basis",
                      source_path)


def study_ram_spofs_table(payload: dict, source_path: str):
    rows = [[F.fmt_text(r["name"]), F.fmt_text(r["role"]), F.fmt_text(r["failure_mode"]), F.fmt_text(r["effect"]),
             _stored(r["lowest_cut_order"]), F.fmt_text(r["redundancy_scenario"]), F.fmt_text(r["recommendation"])]
            for r in payload["rows"]]
    if not rows:
        rows = [["none listed", "", "", "", "", "", ""]]
    return _ram_table(STUDY_RAM_SPOFS, ["Component", "Role", "Failure mode", "Effect", "Lowest cut order",
                                        "Redundancy step", "Recommendation"], rows,
                      "Components whose single failure takes the critical bus down, as the worksheet flags them",
                      source_path)


def study_ram_disclosures(payload: dict) -> list[str]:
    from services.adequacy.fmea_sweep_runner import stage_lines

    d = payload["inputs_digests"]
    files = "; ".join(f"{name}: {digest if digest else 'no file'}" for name, digest in d.items())
    read = ("Read from the solve of the project's last reliability study, which is up to date with its open network"
            if payload.get("solve_source") == "study" else "Read live from the project's open network")
    out = [f"{read} (network revision {F.fmt_text(payload['network_revision'])}, "
           f"saved reliability inputs {files}; none changed during the read) when this report was made, as the "
           "worksheet view returns it: not a stored run, not recomputed here, and not covered by the report's "
           "staleness check. Figures are shown as stored, not combined across the three RAM chapters."]
    if payload.get("left_out_text"):
        out.append(F.fmt_text(payload["left_out_text"]))
    out += [f"{k}: {v}." for k, v in stage_lines(payload)]
    if payload.get("damage_text"):
        out.append(payload["damage_text"])
    if "criticality_basis_text" in payload:
        out.append(F.fmt_text(payload["criticality_basis_text"]))
        out.append(f"Sweep cross-check: {F.fmt_text(_ram_sweep_words(payload))}")
        out += [f"{F.fmt_text(a.get('label'))}: {F.fmt_text(a.get('shown'))} ({F.fmt_text(a.get('source'))}); "
                f"{F.fmt_text(a.get('reason'))}" if isinstance(a, dict) else F.fmt_text(a)
                for a in payload["assumptions"]]
        if payload.get("maintenance_note"):
            out.append("Maintenance note: " + F.fmt_text(payload["maintenance_note"]))
        m = payload.get("maintenance")
        if isinstance(m, dict):
            out.append("Maintenance calendar, shown as stored and separate from the rows above: "
                       f"availability {_stored(m.get('availability'))}, overlap {_stored(m.get('overlap_h'), 'h')}, "
                       f"maintenance {_stored(m.get('maintenance_h'), 'h')}, windows {_stored(m.get('windows'))}. "
                       + F.fmt_text(m.get("text")))
    if "spofs" in payload:
        out.append("Flagged by the worksheet as single points of failure: "
                   + ("; ".join(F.fmt_text(n) for n in payload["spofs"]) or "none")
                   + ". The table lists the worksheet rows carrying that flag.")
    out += payload.get("stage_record_lines") or []
    if "not_credited" in payload and payload["not_credited"]:
        out.append("Not credited in the diagram: " + "; ".join(
            f"{F.fmt_text(nc.get('name'))} ({F.fmt_text(nc.get('note'))})" for nc in payload["not_credited"]))
    return out


def _ram_sweep_words(payload: dict) -> str:
    from services.adequacy.fmea_sweep_runner import SWEEP_REFERENCE_WORDS

    state = payload["sweep_reference"]
    words = SWEEP_REFERENCE_WORDS.get(state, f"state not known ({state})")
    if state == "none":
        # The sweep record is kept for the server session only, so "none" does not say none was ever run.
        words = "no finished contingency sweep in this server session"
    if state == "current":
        words += f" (finished {F.fmt_text(payload.get('sweep_finished_at'))})"
    return words


# ── RAM-basis appendix and recommendations (DC chain 51) ─────────────────────────────────────

NO_STUDY_RAM_BASIS = ("the study chain's assumptions could not be read for this project: the inputs of the "
                      "reliability work are not established")
NO_STUDY_RECOMMENDATIONS = ("no study-chain record for this project: findings and recommendations are not "
                            "established")

#: The basis of the reliability work in words: method, workflow, interfaces and assumptions. Prose only, no
#: code, no formulas and no figure (the deliverable-safe check refuses both; the number audit sees none).
RAM_BASIS_TEXT: tuple[tuple[str, str], ...] = (
    ("Method", "Reliability is assessed on a reliability block diagram of the supply path from the grid "
               "connection to the critical bus. Failure modes are ranked by criticality (FMECA), single "
               "points of failure follow from the lowest cut order of each mode, and the achieved availability "
               "is compared with the project's availability target."),
    ("Workflow", "The inputs are read from the project's open network and its saved reliability settings; the "
                 "diagram, the failure-mode worksheet and the single-point list are read from the worksheet "
                 "view; an optional contingency sweep is shown beside the worksheet as a cross-check; the "
                 "study chain records the stage and its freshness."),
    ("Interfaces", "The report reads the worksheet view, the saved common-cause and maintenance settings, the "
                   "study-chain stage record and the study-chain assumptions summary. It starts no run and "
                   "recomputes nothing."),
    ("Assumptions", "Failure rates and repair times come from the library unless the user entered them; "
                    "common-cause and maintenance treatment are as saved; the table below lists each input "
                    "the reliability stage used and its source."),
)


def study_ram_basis_payload(source: dict | None) -> dict | None:
    """The reliability stage's inputs, from ``GET /study-chain/assumptions`` as returned: the rows whose
    stage is ``ram``. None when the summary could not be read."""
    rows = study_inputs_payload(source)
    if rows is None:
        return None
    return {"rows": [r for r in rows["rows"] if r.get("stage") == "ram"]}


def study_ram_basis_table(payload: dict, source_path: str):
    from services.reports.evidence import EvidenceTable

    rows = []
    for r in payload["rows"]:
        shown = "Not readable" if r.get("unreadable") else F.fmt_text(r.get("shown"))
        prov = _PROVENANCE_WORDS.get(r.get("provenance"), F.fmt_text(r.get("provenance")))
        rows.append([F.fmt_text(r.get("label")), shown, prov, F.fmt_text(r.get("source"))])
    return EvidenceTable(table_id=STUDY_RAM_BASIS, columns=["Input", "Value", "Provenance", "Source"], rows=rows,
                         caption="Every input of the reliability stage and its source, as the Study chain lists it",
                         source_path=source_path)


def study_ram_basis_disclosures(payload: dict) -> list[str]:
    out = [f"{head}: {text}" for head, text in RAM_BASIS_TEXT]
    if not payload["rows"]:
        out.append("The assumptions summary lists no reliability input row for this project: the inputs of the "
                   "reliability work are not established.")
    if any(r.get("unreadable") for r in payload["rows"]):
        out.append("A source that could not be read is listed as not readable, so this list may be incomplete.")
    out.append("Rows are as the assumptions summary lists them when this report was made; they are not covered "
               "by the report's staleness check.")
    return out


_ACTION_RANK = {"failed": 0, "out_of_date": 1, "not_run": 2, "running": 3, "skipped": 4}
_ACTION_WORDS = {"failed": "Fix and re-run", "out_of_date": "Re-run", "not_run": "Run", "running": "Wait for",
                 "skipped": "Decide whether to run"}


def study_recommendations_payload(stages: dict | None, limits: dict | None, ram_missing: list[str],
                                  facts: list | None = None) -> dict | None:
    """Findings, ranked actions and open items from the stage rows and the limitations, in words. A line
    carrying a number is kept only when the number audit verifies it against ``facts``; otherwise it is left
    out and ``left_out`` says so. None when the chain could not be read."""
    from services.reports import number_audit

    if stages is None or limits is None:
        return None
    findings: list[str] = []
    done = [st["label"] + (f" ({said})" if (said := str(st.get("state") or "").removeprefix("Done, ")) else "")
            for st in stages["stages"] if st["status"] == "done"]
    if done:
        findings.append("Recorded as done: " + ", ".join(done) + ".")
    for st in stages["stages"]:
        if st["status"] != "done":
            findings.append(f"{st['label']}: {_status_words(st)}"
                            + (f". {st['note'].removesuffix('.')}" if st.get("note") else "") + ".")
    ranked = sorted((st for st in stages["stages"]
                     if st["status"] not in marking.NEEDS_NO_MARK and st.get("state") not in (marking.UNTRACKED, marking.UNREAD_NOW)),
                    key=lambda st: _ACTION_RANK.get(st["status"], len(_ACTION_RANK)))
    actions = [st["again"] if st.get("again") else
               f"{_ACTION_WORDS.get(st['status'], 'Check')} {st['label']}." for st in ranked]
    actions += [f"Replace the assumed value of {F.fmt_text(a.get('item'))} ({a['stage']}) with a measured or "
                "entered one." for a in limits["assumed"] if a.get("moves_result")]
    open_items = [f"{g['stage']}: {(g['note'] or 'not established').removesuffix('.')}." for g in limits["gaps"]]
    open_items += [f"{n}: not established." for n in ram_missing]
    if limits.get("uncompared"):
        open_items.append("Freshness could not be compared for: " + ", ".join(limits["uncompared"]) + ".")
    if limits.get("problems"):
        open_items.append("The Study chain reported a problem; this list may be incomplete.")
    left_out = 0

    def audited(lines: list[str]) -> list[str]:
        nonlocal left_out
        kept = []
        for line in lines:
            if number_audit.audit([line], facts or []).unverified:
                left_out += 1
            else:
                kept.append(line)
        return kept

    findings, actions, open_items = audited(findings), audited(actions), audited(open_items)
    return {"findings": findings, "actions": actions, "open_items": open_items, "left_out": left_out}


def study_recommendations_table(payload: dict, source_path: str):
    from services.reports.evidence import EvidenceTable

    rows = [[str(i), a] for i, a in enumerate(payload["actions"], 1)]
    return EvidenceTable(table_id=STUDY_RECOMMENDATIONS, columns=["Rank", "Action"], rows=rows,
                         caption="Actions in the order the Study chain's state calls for them",
                         source_path=source_path)


def study_recommendations_disclosures(payload: dict) -> list[str]:
    out = ["Findings: " + (" ".join(payload["findings"]) or "none recorded.")]
    out.append("Open items: " + (" ".join(payload["open_items"]) or "none recorded."))
    if not payload["actions"]:
        out.append("No action is called for by the recorded stage state.")
    if payload.get("left_out"):
        out.append("A line holding a figure that the number audit could not verify was left out.")
    out.append("Stated from the Study chain's stage state when this report was made; not covered by the "
               "report's staleness check.")
    return out
