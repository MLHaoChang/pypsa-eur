"""
`InvestmentCaseReport` persistence helpers (P0 WP0.5); the single-owner
finance sections (`assemble_finance_sections`, IC P4 WP4.6b); the full
assembler `assemble_investment_case_report` joins this module in P7.

Mirrors `services/adequacy/eh_report.py`: the report lives in the project's
solver state under `investment_case_report` as a JSON dict (never a model
object, so `results_state.pkl` stays readable by the restricted unpickler),
and the HTTP view is the stable `export_investment_case` projection.
"""
from __future__ import annotations

import logging
from typing import Any

import numpy as np

from models.finance import InvestmentCaseReport, export_investment_case
from services.finance import money_text
from services.finance.irr_note import early_income_irr, flag
from services.finance.irr_note import notes as irr_notes
from services.finance.irr_note import stored_notes
from services.finance.added_energy import not_established_words, without_irr
from services.finance.cashflow import STREAM_CLASS
from services.finance.debt import CFADS_DEFINITION
from services.finance.end_value_words import end_value_words
from services.study_chain.lifecycle_cost import LifecycleCostRefused, from_finance_result

logger = logging.getLogger(__name__)

IC_REPORT_STORE_KEY = "investment_case_report"


def store_ic_report(store: dict, report: InvestmentCaseReport) -> None:
    store[IC_REPORT_STORE_KEY] = report.model_dump(mode="json")


def load_ic_report(store: dict) -> InvestmentCaseReport | None:
    raw = store.get(IC_REPORT_STORE_KEY)
    if not raw:
        return None
    if isinstance(raw, InvestmentCaseReport):
        return raw
    return InvestmentCaseReport.model_validate(raw)


def ic_report_http_payload(store: dict) -> tuple[dict[str, Any] | None, int]:
    """(body, status) for GET /results/investment_case/report (204 when absent)."""
    report = load_ic_report(store)
    if report is None:
        return None, 204
    return export_investment_case(report), 200


def add_irr_notes(stored: Any) -> None:
    """Notes on a stored report from before IRR-NOTE-1, in place: its yearly cash and capex lines say all
    that `early_income_irr` reads. No figure changes. A report that lacks them, or has its notes, stays as it is;
    of its notes only what `stored_notes` accepts is kept. The note is an extra: no report that cannot be read may
    stop a project from opening, so every error ends here."""
    try:
        payload = stored["sections"]["project"]["payload"]
        if "irr_notes" in payload:
            if kept := stored_notes(payload):
                payload["irr_notes"] = kept
                return
            del payload["irr_notes"]
        years = [int(y) for y in payload["years"]]
        total: dict[tuple[str, int], float] = {}
        for x in stored["cashflow_lines"]:
            key = (x["provenance"]["source"], int(x["year"]))
            total[key] = total.get(key, 0.0) + float(x["amount"])

        def paid(*sources):
            return [-sum(total.get((source, year), 0.0) for source in sources) for year in years]

        flags = []
        for series, cash in payload["cash"].items():
            if cash is None or None in cash or not series.startswith(("project_", "equity_")):
                continue
            own = paid("capex", "stage_capex", *(["debt_draws"] if series.startswith("equity_") else []))
            if found := early_income_irr(cash, own, payload.get(f"{series}_irr")):
                flags.append(flag(series, found))
        if said := irr_notes(flags, payload):
            payload["irr_notes"] = said
    except Exception:  # noqa: BLE001 — see above
        return


# ── billing frames and commercial terms (review WP0.5 #1) ────────────────────
#
# Both ride `results_state.pkl`, which is read back through a RESTRICTED
# unpickler (bundles can come from anyone). That allow-list admits UTC and
# naive datetime indexes but refuses pytz / zoneinfo objects, pandas
# Timestamp / Period scalars — and one refused value drops EVERY side result
# on reload. The billing pass rates in local time (DST moves TOU windows), so
# the store side converts to naive UTC and records the zone as a string; the
# load side restores it. Keys and values of the commercial terms become plain
# JSON (ISO strings, lists, floats).

BILLING_FRAMES_STORE_KEY = "billing_frames"
COMMERCIAL_TERMS_STORE_KEY = "last_commercial_terms"


def _frame_to_store(df):
    import pandas as pd

    idx = df.index
    if isinstance(idx, pd.DatetimeIndex) and idx.tz is not None:
        out = df.copy()
        out.index = idx.tz_convert("UTC").tz_localize(None)
        return {"__tz__": str(idx.tz), "frame": out}
    return {"__tz__": None, "frame": df}


def _frame_from_store(entry):
    if not isinstance(entry, dict) or "frame" not in entry:
        return entry  # legacy / hand-written: pass through
    df, tz = entry["frame"], entry.get("__tz__")
    if tz:
        df = df.copy()
        df.index = df.index.tz_localize("UTC").tz_convert(tz)
    return df


def store_billing_frames(store: dict, frames: dict | None) -> None:
    store[BILLING_FRAMES_STORE_KEY] = (
        None if frames is None
        else {str(k): _frame_to_store(v) for k, v in frames.items()})


def load_billing_frames(store: dict) -> dict | None:
    raw = store.get(BILLING_FRAMES_STORE_KEY)
    if raw is None:
        return None
    return {k: _frame_from_store(v) for k, v in raw.items()}


def _jsonable(x: Any) -> Any:
    import numpy as np
    import pandas as pd

    if isinstance(x, dict):
        return {_jsonable_key(k): _jsonable(v) for k, v in x.items()}
    if isinstance(x, (list, tuple, set, frozenset)):
        return [_jsonable(v) for v in x]
    if isinstance(x, (pd.Timestamp, pd.Period)):
        return x.isoformat() if isinstance(x, pd.Timestamp) else str(x)
    if isinstance(x, np.generic):
        return x.item()
    if isinstance(x, (str, int, float, bool)) or x is None:
        return x
    raise TypeError(f"commercial terms value of type {type(x).__name__} is not JSON-able")


def _jsonable_key(k: Any) -> str:
    v = _jsonable(k)
    return v if isinstance(v, str) else str(v)


def store_commercial_terms(store: dict, terms: dict | None) -> None:
    store[COMMERCIAL_TERMS_STORE_KEY] = None if terms is None else _jsonable(terms)



# ── the single-owner finance sections (IC P4 WP4.6b) ─────────────────────────
#
# P4 fills the sections the finance engine establishes — `project`, `debt`,
# `tax`, `participants` (the single owner and its counterparties) and `gates`
# (the WACC gate, plan C10); every other section of `IC_REPORT_SECTIONS` is
# `skipped` with the phase that fills it. Headlines are None whenever the engine
# did not establish them (plan C12, ADR-0001) — never 0.

P4_SECTIONS: tuple[str, ...] = ("project", "debt", "tax", "participants", "gates")
# Plain words: the chips show these notes (business-case 20, RAW-NAMES-1: no
# phase codes). They feed no hash or digest, so rewording them leaves every
# stored report current (GK B (80) C9; `test_ic_sensitivity_notes.py`).
_SKIPPED_NOTES: dict[str, str] = {
    "design": "Not part of the investment case: it values the solve as run and "
              "does not optimise the design again",
    "commercial": "Not shown in the investment case yet: it values the stored "
                  "value-flow ledger only",
    "dispatch_modes": "Not valued: the case uses the optimiser's perfect-foresight "
                      "dispatch only",
    "tax_equity": "Not modelled: tax-equity structures",
    "uncertainty": "Sensitivities only: one driver at a time (see Sensitivities). "
                   "Price paths, weather years and probabilities are not modelled",
}
# The dispatch the P4 finance case is valued on: the LP solve (perfect foresight).
_MODE = "pf"


def _num(x) -> float | None:
    """A finite float, else None (NaN / inf / None never become a number)."""
    import math

    if x is None:
        return None
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _series(arr) -> list[float | None] | None:
    if arr is None:
        return None
    return [_num(v) for v in list(arr)]


def _fallback_hash(case) -> str:
    import hashlib
    import json

    blob = json.dumps({"inputs": case.inputs.model_dump(mode="json"), "owner": case.owner},
                      sort_keys=True, default=str)
    return hashlib.sha256(blob.encode()).hexdigest()[:32]


def _cashflow_stream(stream: str) -> str:
    from typing import get_args

    from models.finance import CashflowStream

    allowed: set[str] = set()
    for arg in get_args(CashflowStream):
        allowed.update(get_args(arg) or (arg,))
    return stream if stream in allowed else "other"


def _cashflow_lines(result, case, packs: dict[str, str]) -> list:
    """One `CashflowLine` per (year, stream line) with a non-zero amount: the
    owner's operating lines (their ledger drill-down in the provenance), the
    capex, replacement, the terminal value the engine used, incentives,
    financing flows and the corporate tax — and the counterfactual's lines
    NEGATED (source `counterfactual:*`, C13: returns are on the owner's cash
    minus it), so each year's lines sum to the post-tax equity cash
    (WP4.6b review B2)."""
    import numpy as np

    from models.finance import CashflowLine, Provenance

    tl, op, owner = result.tl, result.op, case.owner
    years = [int(y) for y in tl.years]
    pack_hash = next(iter(packs.values()), None) if packs else None
    out: list[CashflowLine] = []

    def emit(stream, arr, *, counterparty="external", asset=None, tariff_item=None,
             source="finance", source_id=None, contract_id=None, period=None, sign=1.0,
             ph=None):
        if arr is None:
            return
        for i, y in enumerate(years):
            v = _num(arr[i])
            if v is None or v == 0.0:
                continue
            out.append(CashflowLine(
                year=y, participant=owner, counterparty=counterparty,
                value_stream=_cashflow_stream(stream), tariff_item=tariff_item, asset=asset,
                amount=sign * v,
                provenance=Provenance(source=source, mode=_MODE, pack_hash=ph,
                                      source_id=source_id, contract_id=contract_id,
                                      period=period)))

    for key, arr in (op.lines or {}).items():
        ln = op.line_meta.get(key)
        if ln is None:
            continue
        emit(ln.stream, arr, counterparty=ln.counterparty, asset=ln.degrades_with,
             tariff_item=ln.tariff_item, source=ln.source, source_id=ln.source_id or key,
             contract_id=ln.contract_id, period=ln.period)
    emit("capex", op.capex, sign=-1.0, source="capex")
    # Replacements (IC S0b plan S9): a `fixed` entry as before; a generated
    # (`part_lifetimes`) one keeps `source="replacement_capex"` (the chat tools
    # classify on it) with its part in `source_id` (`<asset>:<part>`).
    items = tuple(getattr(op, "replacement_items", ()) or ())
    if not items:
        emit("capex", op.replacement, sign=-1.0, source="replacement_capex")
    else:
        fixed = np.zeros(len(years))
        for x, v in items:
            if x.source == "fixed":
                fixed[tl.index(x.year)] += v
        emit("capex", fixed, sign=-1.0, source="replacement_capex")
        for x, v in items:
            if x.source != "fixed":
                one = np.zeros(len(years))
                one[tl.index(x.year)] = v
                emit("capex", one, sign=-1.0, asset=x.asset, source="replacement_capex",
                     source_id=f"{x.asset}:{x.part}")
    # Later stages (P5): one line per stage, its own source so a reader can
    # tell growth capex (equity-funded, never in CFADS) from the stage-1 capex.
    for asset, _cod, year, v in getattr(op, "stage_items", ()) or ():
        one = np.zeros(len(years))
        one[tl.index(year)] = v
        emit("capex", one, sign=-1.0, asset=asset, source="stage_capex", source_id=asset)
    emit("terminal_value", getattr(result, "terminal", None) if getattr(result, "terminal", None)
         is not None else op.terminal, source="terminal_value")
    cf_op = getattr(result, "op_counterfactual", None)
    if cf_op is not None:
        for key, arr in (cf_op.lines or {}).items():
            ln = cf_op.line_meta.get(key)
            if ln is None:
                continue
            emit(ln.stream, arr, counterparty=ln.counterparty, tariff_item=ln.tariff_item,
                 source=f"counterfactual:{ln.source}", source_id=ln.source_id or key,
                 contract_id=ln.contract_id, period=ln.period, sign=-1.0)
    inc = result.incentives
    emit("incentive", getattr(inc, "itc", None), counterparty="government", source="itc")
    emit("incentive", getattr(inc, "ptc", None), counterparty="government", source="ptc")
    emit("incentive", getattr(inc, "grant", None), counterparty="government", source="grant")
    debt = result.debt
    if debt is not None and debt.established():
        emit("financing_fee", debt.fees, counterparty="lender", sign=-1.0, source="debt")
        emit("interest", debt.interest, counterparty="lender", sign=-1.0, source="debt")
        emit("principal", debt.principal, counterparty="lender", sign=-1.0, source="debt")
        emit("principal", debt.draws, counterparty="lender", source="debt_draws")
        emit("reserve", debt.dsra_funding, counterparty="reserve", sign=-1.0, source="dsra")
        emit("reserve", debt.reserve_interest, counterparty="reserve", source="reserve_interest")
    if result.tax is not None:
        for layer, arr in result.tax.liability.items():
            emit("corporate_tax", arr, counterparty="tax_authority", sign=-1.0,
                 source=f"tax:{layer}", ph=pack_hash)
    return out


def _island_breakeven(result, case) -> dict[str, Any] | None:
    from services.finance.breakeven import island_breakeven

    got = island_breakeven(result, case)
    return None if got is None else {k: _num(v) if isinstance(v, float) else v
                                     for k, v in got.items()}


def _lcoe_inputs_block(result, case) -> dict[str, Any] | None:
    got = getattr(result, "lcoe_inputs", None) or {}
    if not got:
        return None
    return {"energy_mwh": _series(got["energy_mwh"]), "value": _series(got["value"]),
            "inflation": _num(case.inputs.inflation)}


def _lifecycle_cost_block(result) -> dict[str, Any]:
    """The lifecycle-cost block (DC chain 44), or why it is not established."""
    try:
        return from_finance_result(result).to_dict()
    except LifecycleCostRefused as e:
        return {"not_established": str(e)}
    except Exception as e:  # noqa: BLE001 — the block must never fail the report
        logger.warning("lifecycle-cost block not established: %s", e, exc_info=True)
        return {"not_established": f"error: {type(e).__name__}: {e}"}


def _lcoe_reason(result) -> str | None:
    """Why there is no LCOE, in words; beside an IRR with a note it names the NPV alone, if there is one."""
    m, words = result.metrics, not_established_words(result.flags)
    if marked := irr_notes(result.flags, m):
        return without_irr(words, npv_established=any(m.get(f"{s}_npv") is not None for s in marked))
    return words


def _project_payload(result, case) -> dict[str, Any]:
    from services.finance.revenue_streams import revenue_by_stream

    m, fin = result.metrics, case.inputs
    cash = result.cash
    return {
        "owner": case.owner,
        "currency": fin.currency,
        # The price basis (GS Q6; U1 follow-up d): machine-readable and in words.
        "currency_year": fin.currency_year,
        "price_basis": fin.price_basis,
        "basis_statement": basis_statement(fin, case.base_year, _converted(case)),
        "years": [int(y) for y in result.tl.years],
        "cod_year": result.tl.cod_year,
        "base_year": result.tl.base_year,
        "analysis_years": result.tl.analysis_years,
        # Unlevered project returns at the WACC (plan C9).
        "project_pre_tax_irr": _num(m.get("project_pre_tax_irr")),
        "project_post_tax_irr": _num(m.get("project_post_tax_irr")),
        "project_pre_tax_npv": _num(m.get("project_pre_tax_npv")),
        "project_post_tax_npv": _num(m.get("project_post_tax_npv")),
        # The same two without any end value (END-VALUE-1); absent when the case counts none.
        **({k: _num(m[k]) for k in ("project_pre_tax_npv_without_end_value",
                                    "project_post_tax_npv_without_end_value") if k in m}),
        # Equity returns at the cost of equity; SAM's "project" return is this one.
        "equity_pre_tax_irr": _num(m.get("equity_pre_tax_irr")),
        "equity_post_tax_irr": _num(m.get("equity_post_tax_irr")),
        # Beside an IRR that hangs on its early income (IRR-NOTE-1); left out where there is none.
        **({"irr_notes": notes} if (notes := irr_notes(result.flags, m)) else {}),
        "equity_pre_tax_npv": _num(m.get("equity_pre_tax_npv")),
        "equity_post_tax_npv": _num(m.get("equity_post_tax_npv")),
        # The owner's total cash with the investment (C13), always reported.
        "lifecycle_npv": _num(m.get("lifecycle_npv")),
        "payback_years": _num(m.get("payback_years")),
        "lcoe_nominal_per_mwh": _num(m.get("lcoe_nominal_per_mwh")),
        "lcoe_real_per_mwh": _num(m.get("lcoe_real_per_mwh")),
        # Why there is no LCOE, in words (E5-02); None with one, and in older reports.
        "lcoe_not_established": _lcoe_reason(result),
        # Storage LCOS (owner decision 6): the totals and the per-asset block.
        "lcos_nominal_per_mwh": _num(m.get("lcos_nominal_per_mwh")),
        "lcos_real_per_mwh": _num(m.get("lcos_real_per_mwh")),
        "lcos": _lcos_block(result),
        # The LCOE's per-year (added) electricity and value and the inflation its real
        # figure uses (checked-results S8b); readers use `.get` (reports stored
        # before this lack the key: their LCOE cannot be rebuilt until re-run).
        "lcoe_inputs": _lcoe_inputs_block(result, case),
        # The one lifecycle-cost definition (DC chain 44): the cost side before
        # tax, debt and incentives, split by term, technology and year, at the
        # case's WACC on the cash's basis, or `not_established` with the reason.
        "lifecycle_cost": _lifecycle_cost_block(result),
        "solved_ppa_price": _num(m.get("solved_ppa_price")),
        "solve_ppa_status": m.get("solve_ppa_status"),
        # A price that zeroes the NPV but not at the case's own IRR (several
        # IRRs) — information only, never the headline (P4 gate assessor B1).
        "solve_ppa_candidate_price": _num(m.get("solve_ppa_candidate_price")),
        "solved_ppa_price_money_year": m.get("solved_ppa_price_money_year"),
        "cash": {k: _series(v) for k, v in cash.items()},
        "incremental_net": _series(result.op_incremental.get("net")),
        "counterfactual_net": _series(result.op_incremental.get("counterfactual")),
        "has_counterfactual": bool(case.counterfactual),
        "operating_status": _operating_status(result),
        "incentives_status": result.sections.get("incentives"),
        "incentives": [{"kind": ln.kind, "assets": list(ln.assets), "share": _num(ln.share),
                        "rate": _num(ln.rate), "cash": _series(ln.cash)}
                       for ln in getattr(result.incentives, "lines", []) or []],
        "counterfactual": _counterfactual_block(result, case),
        "lines_not_established": _lines_not_established(result),
        # The owner's operating cash by stream per year, a financial PPA as its two legs
        # (IPP ticket 05, G6); None when the operating cash is not established.
        "revenue_streams": revenue_by_stream(result.op, escalation=case.inputs.escalation),
        # The discount rates the returns above use (the chat's cash attribution
        # discounts at the report's own cost of equity).
        "cost_of_equity": _num(fin.cost_of_equity),
        "wacc_nominal": _num(fin.wacc_nominal),
        "cfads_definition": CFADS_DEFINITION,
        # The terminal value's method and, for `remaining_life_annuity`, its
        # per-part terms (IC S0b plan S6).
        "terminal_value": _terminal_block(result, case),
        # Campus equipment bought as owner capex, under its own heading (IC G2 plan
        # G-10); readers use `.get` (older payloads lack the key).
        "extra_assets": _extra_assets_block(case),
        # Which campus result fed the case and the needs it could not meet
        # (campus-IC 02/05); only for a case with a campus study.
        **({"campus_study": _campus_study_block(case.campus)}
           if getattr(case, "campus", None) is not None else {}),
        # The costs recorded in another money year than the case's (MONEY-YEAR-2, -3);
        # only for a case with one, so readers use `.get`.
        **({"money_conversion": _money_conversion_block(case)}
           if getattr(case, "money_conversions", ()) else {}),
        "flags": list(result.flags),
        # What the island capability would have to be worth for the case to
        # break even, beside the NPV (owner decision 2026-10-15); None when
        # the baseline met the island rows or the NPV is not established.
        "island_breakeven": _island_breakeven(result, case),
    }


TERMINAL_RATE_BASIS = ("each part's remaining life is valued on an annuity at the asset's own discount "
                       "rate (else the LP's), discounted at the LP's discount rate, both with the inflation "
                       "taken off, as the sizing does: the LP's rates, not the WACC")
TERMINAL_BASE_BASIS = ("a part's base is what it costs in the money of the last operating year: the "
                       "part's overnight cost, or a replacement's, raised once at the capex "
                       "escalation (no contingency), annuitised at the asset's own discount rate, else the "
                       "LP's. Under replacement_rule fixed, a single-part asset's last "
                       "replacement_capex entry is valued as a full re-purchase, so a partial "
                       "overhaul replaces the initial purchase's remaining value")


TERMINAL_EXTRA_ASSETS_BASIS = (
    "; the extra (campus) assets' terms are valued at the case's LP basis but were never "
    "charged by the LP, so the guided study's by-construction identity (NPV = LP saving x the "
    "annuity factor) does not hold with extra assets")


def _extra_assets_block(case) -> list[dict[str, Any]]:
    """Each extra asset (IC G2 plan G-10): what it is, its quantity and parts, its
    overnight cost READ FROM `case.assets` (so `scale_capex` is reflected) — per
    part too, beside the per-unit cost as passed (review note 1) — its build
    year, its source and `source_hash`, and its money year and COD (typed in
    `cod_by_asset`, or within its build year — review note 2)."""
    fin = case.inputs
    assets = {a.name: a for a in case.assets}
    if fin.currency_year is not None:
        # IC G3 gate C3: the investment-case route refuses a campus study in another
        # currency; one in another price year is converted (MONEY-YEAR-2), said per asset.
        read = (f"upfront {costs_money_words(fin, case.base_year)}, as passed"
                if int(case.base_year) != int(fin.currency_year)
                else f"upfront costs in the case's money, {fin.currency_year} {fin.currency}, "
                     "as passed")
        money = f"{read}: the investment-case route refuses a campus study in another currency"
    else:
        # IC G2 gate r1 note 5 (flag `extra_asset_money_year_unstated`): nothing to claim.
        money = (f"upfront costs as passed, read as {fin.currency}; the case's currency year is "
                 "not stated, so their price year is not checked against it (the "
                 "investment-case route still checks their currency)")
    recorded = {(c.asset, c.item): c for c in _converted(case)}
    summary = getattr(case, "campus", None)          # a stand-in case may lack it, as extra_assets
    tags = {name: (prov, ill) for name, prov, ill in (summary.assets if summary else ())}
    out = []
    for e in getattr(case, "extra_assets", ()) or ():
        a = assets.get(e.name)
        scaled = {} if a is None else {p.name: p.overnight_cost for p in a.parts}
        was = {p.name: recorded[e.name, p.name] for p in e.parts if (e.name, p.name) in recorded}
        if e.name in fin.cod_by_asset:
            cod = (f"taken at the case COD {case.cod.isoformat()}, typed in cod_by_asset "
                   f"(build year {e.build_year})")
        else:
            cod = (f"taken at the case COD {case.cod.isoformat()}, within its build year "
                   f"{e.build_year}")
        out.append({
            "name": e.name, "kind": e.kind, "basis": e.basis, "quantity": e.quantity,
            "overnight_cost": None if a is None else _num(a.overnight_cost),
            "parts": [{"name": p.name,
                       "upfront_per_unit_as_passed": _num(
                           was[p.name].amount / e.quantity if p.name in was else p.upfront_per_unit),
                       "overnight_cost": _num(scaled.get(p.name)),
                       "lifetime": _num(p.lifetime), "fom_share": _num(p.fom_share)}
                      for p in e.parts],
            "build_year": e.build_year, "source": e.source, "source_hash": e.source_hash,
            "money_year": money_text.upfront(next(iter(was.values()))) if was else money,
            "cod": cod,
            # The campus library's cost tag (campus-IC 02): `illustrative` is true
            # for an `assumed` cost; both None when the source did not say.
            **dict(zip(("provenance", "illustrative"), tags.get(e.name, (None, None)))),
        })
    return out


def _converted(case) -> tuple:
    return tuple(c for c in getattr(case, "money_conversions", ()) or () if c.converted is not None)



def _reference_year(note: str | None) -> dict:
    """Whether the cost's reference corrected its money year since (library review T4), and to which year."""
    flag, _, right = (note or "").partition(":")
    on = flag == "reference_year_corrected" and right.isdigit()
    return {"reference_year_corrected": on, "reference_right_year": int(right) if on else None}


def _money_conversion_block(case) -> dict[str, Any]:
    """The costs recorded in another money year than the case's (MONEY-YEAR-2, -3): the
    `converted` ones with what they were, and the `kept` ones, used as recorded, with the
    reason (`MoneyConversion.note`). `assumed`: the rate is the case's capex escalation,
    not a price index (owner decision). `sized_as_recorded`: the optimisation chose the
    capacities on the recorded costs, which this conversion does not change (GK finance,
    condition 7); false when only equipment outside the network was converted. The
    sentences are `services.finance.money_text`'s: `warning` names a cost in another
    currency than the case's, counted without conversion."""
    fin = case.inputs
    outside = {e.name for e in getattr(case, "extra_assets", ()) or ()}
    converted = _converted(case)

    def row(c):
        out = {"asset": c.asset, "item": c.item, "period": c.period, "amount": _num(c.amount),
               "currency": c.currency, "money_year": c.money_year}
        return {**out, "item_text": money_text.item(out)}

    def kept(c):
        price, per = c.price or (None, None)
        out = {**row(c), "reason": c.note, "price": _num(price), "price_per": per}
        return {**out, "text": money_text.kept(out, fin.currency_year)}

    block = {
        "to_year": fin.currency_year, "currency": fin.currency,
        "rate": _num(converted[0].rate) if converted else None,
        "assumed": bool(converted),
        "sized_as_recorded": any(c.asset not in outside for c in converted),
        "converted": [{**row(c), "converted": _num(c.converted),
                       "year_from_investment": c.note == "year_from_investment",
                       **_reference_year(c.note)} for c in converted],
        "kept": [kept(c) for c in case.money_conversions if c.converted is None],
    }
    return money_text.with_sentences(block)


def _campus_study_block(summary) -> dict[str, Any]:
    """The campus study's summary (campus-IC 02/05): its method and its unmet
    needs, as the route passed them (already cut; data, never interpreted)."""
    return {"study_method": summary.study_method, "preliminary": summary.preliminary,
            "unresolved": [{"need": n, "reason": r} for n, r in summary.unresolved]}


def _terminal_block(result, case) -> dict[str, Any]:
    """The terminal value as the engine used it: the method, the amount at the
    last operating year (None when not established), the reasons, and the
    `remaining_life_annuity` per-part terms with their bases (IC S0b plan S6)."""
    tv = case.inputs.terminal_value
    used = getattr(result, "terminal", None)
    if used is None:
        used = result.op.terminal
    out: dict[str, Any] = {
        "method": tv.method,
        "value": None if used is None else _num(used[-1]),
        "reasons": list((getattr(result.op, "reasons", {}) or {}).get("terminal") or []),
        "terms": [{"asset": t.asset, "part": t.part, "lifetime_years": _num(t.lifetime_years),
                   "start_year": _num(t.start_year), "remaining_years": _num(t.remaining_years),
                   "base": _num(t.base), "asset_rate": _num(t.asset_rate), "rate": _num(t.rate),
                   "annuity": _num(t.annuity), "pv_factor": _num(t.pv_factor),
                   "value": _num(t.value)}
                  for t in getattr(result.op, "terminal_terms", ()) or ()],
    }
    if tv.method == "remaining_life_annuity":
        out["rate_basis"] = TERMINAL_RATE_BASIS + (TERMINAL_EXTRA_ASSETS_BASIS
                                                   if getattr(case, "extra_assets", ()) else "")
        out["base_basis"] = TERMINAL_BASE_BASIS
    return out


def basis_statement(fin, base_year: int | None = None, converted=()) -> str:
    """The price basis in words (IC plan C4; GS Q6): "real basis, 2020 EUR",
    "nominal basis, 2024 USD", or the currency alone with "(currency year
    not stated)" — never a guessed year.

    The engine reads the typed costs as REAL prices in the case's base-year money
    (held flat to the base year, escalated from it at the case's rates), so when
    the currency year is not the base year the statement says that: "nominal
    basis, costs in real 2027 EUR (2020 price data)".

    `converted` (a case's converted `MoneyConversion`s, MONEY-YEAR-2) adds the years the
    case brought to its currency year: "nominal basis, 2030 EUR. Costs in 2025 money are
    converted at 2 % a year."."""
    said = f"{fin.price_basis} basis, {money_words(fin.currency, fin.currency_year, base_year)}"
    if not converted:
        return said
    return f"{said}. {money_text.basis((c.money_year for c in converted), converted[0].rate)}"


def money_year(currency_year: int | None, base_year: int | None = None) -> int | None:
    """The year whose money the case's real figures are in: the base year when the
    price data states another year (the money-year convention, `costs_money_words`),
    the currency year otherwise, and None when no currency year is stated — never a
    guessed year."""
    if currency_year is None:
        return None
    return int(base_year) if base_year is not None else int(currency_year)


def money_words(currency: str, currency_year: int | None, base_year: int | None = None) -> str:
    """The money half of `basis_statement`: "2020 EUR", "costs in real 2027 EUR
    (2020 price data)" or "EUR (currency year not stated)"."""
    if currency_year is None:
        return f"{currency} (currency year not stated)"
    if base_year is not None and int(base_year) != int(currency_year):
        return _costs_words(currency, currency_year, base_year)
    return f"{currency_year} {currency}"


def costs_money_words(fin, base_year: int) -> str:
    """"costs in real 2027 EUR (2020 price data)": how the typed upfront and
    operating costs are read — as real money of the base year, whatever year their
    price data states (the money-year convention: from the currency year to the base year
    no price index is applied)."""
    return _costs_words(fin.currency, fin.currency_year, base_year)


def _costs_words(currency: str, currency_year, base_year: int) -> str:
    return f"costs in real {int(base_year)} {currency} ({currency_year} price data)"


def _lcos_block(result) -> dict[str, Any]:
    """The storage LCOS per asset and in total, with its basis and reasons
    (`services.finance.lcos`); every unknown figure None."""
    lc = getattr(result, "lcos", None) or {}
    assets = {}
    for name, rec in (lc.get("assets") or {}).items():
        assets[name] = {k: (_num(v) if not isinstance(v, list) else list(v))
                        for k, v in rec.items()}
    return {"lcos_nominal_per_mwh": _num(lc.get("lcos_nominal_per_mwh")),
            "lcos_real_per_mwh": _num(lc.get("lcos_real_per_mwh")),
            "assets": assets,
            "reasons": list(lc.get("reasons") or []),
            "basis": lc.get("basis"),
            "charging_basis": lc.get("charging_basis"),
            "discount_rate": _num(lc.get("discount_rate"))}


def _operating_status(result) -> dict[str, str]:
    """The operating stage's sub-statuses, with the terminal value as the
    ENGINE resolved it: the cash stage defers a book value (it needs the tax
    basis) and an EBITDA multiple (it needs the incremental EBITDA), so its own
    `terminal` status reads not established where the engine then established
    it (WP4.7 review round 2)."""
    status = dict(getattr(result.op, "status", {}) or {})
    if "terminal" in status and getattr(result, "terminal", None) is not None:
        status["terminal"] = "ok"
    return status


#: The counterfactual basis in words, shown next to the NPV.
BASIS_TEXT = {
    "site_today": "compared with the site as it stands today (existing assets kept, new "
                  "builds removed, re-solved)",
    # The baseline re-solved without the island rows (it cannot meet them).
    "site_today_no_island": "compared with the site as it stands today without island "
                            "capability (existing assets kept, new builds removed, re-solved "
                            "without the island requirements)",
    "analytic": "compared with the same site's bill, commodity and connection lines without "
                "the owner's assets (analytic basis: existing assets not re-dispatched)",
    # A plant with no load: no bill to compare with (owner decision TRIAGE-1201,
    # template-e2e 64). The words are pinned with the panel's in
    # frontend/src/pages/results/investment/comparedWith.json.
    "no_plant": "compared with no plant",
    "existing_only": "compared with the existing equipment only",
}



def _basis_key(flags, site_today: bool) -> str:
    """The BASIS_TEXT key of a counterfactual with a load: site today (without
    island capability when its island rows were relaxed), or analytic."""
    if not site_today:
        return "analytic"
    return "site_today_no_island" if "baseline_island_rows_relaxed" in flags else "site_today"


def _counterfactual_block(result, case) -> dict[str, Any]:
    """The counterfactual's provenance (plan C13; WP4.6b review B6): what it is,
    its lines' sources, and whether it was established. Its per-year cash is
    `counterfactual_net`; its lines are the `counterfactual:*` cashflow lines."""
    if not case.counterfactual:
        return {"present": False,
                "basis": "no counterfactual in the case (the adapter builds one only when "
                         "the owner is the site party): incremental = total"}
    lines = [ln for t in case.counterfactual for ln in t.lines]
    site_today = "counterfactual_basis:site_today" in result.flags
    from services.finance.baseline_text import NO_LOAD_BASIS, flag_text

    no_load = next((b for f, b in NO_LOAD_BASIS.items() if f in result.flags), None)

    return {
        "present": True,
        # Which counterfactual the incremental figures are against (owner
        # decision 2026-10-15): the site as it stands today (a baseline
        # re-solve), or the analytic one (no re-dispatch).
        "counterfactual_basis": "site_today" if site_today else "analytic",
        # A plant with no load (template-e2e 64): `no_plant` or `existing_only`; None otherwise.
        "no_load_basis": no_load,
        "basis": BASIS_TEXT[no_load or _basis_key(result.flags, site_today)],
        "notes": [t for t in (flag_text(f) for f in result.flags) if t],
        # The template starts: one per period, plus one at each listed CO2
        # price year inside a period's span (H2e sub-templates); `n_lines`
        # counts every template's lines.
        "first_years": sorted({int(t.first_year) for t in case.counterfactual}),
        "n_lines": len(lines),
        "sources": sorted({f"{ln.source}:{ln.source_id}" if ln.source_id else ln.source
                           for ln in lines}),
        "lines_not_established": sorted({ln.key for ln in lines if ln.amount is None}),
        "reasons": list(result.reasons.get("counterfactual", [])),
        "flags": sorted(f for f in result.flags if f.startswith("counterfactual")),
        # What it was built from — tariff, served load, connection, commodity
        # (plan C13; WP4.6a review B9). None for a hand-built case.
        "hash": getattr(case, "counterfactual_hash", None),
        # Of which avoided CO2 cost (H2e): the `co2:*` lines, actual minus
        # counterfactual per year — cash the site would otherwise pay at the
        # stated CO2 price. None when there is none or one is not established.
        "avoided_co2_cost": None
        if any(f.startswith("co2_price_not_applied:") for f in result.flags)
        else _avoided_co2(result),
        # Grid-to-process 11: the incremental operating cash per year split
        # into the energy bill, the lost production and the rest (they sum to
        # it), and the lost product behind the lost-production line.
        "incremental_split": _incremental_split(result),
        "lost_product": _lost_product(case),
        # Whether the case prices CO2 at all, so a None above reads "not
        # established", never "none" (gatekeeper review of #305).
        "co2_priced": any(ln.key.startswith("co2:")
                          for t in (*case.templates, *case.counterfactual) for ln in t.lines)
        or any(f.startswith("co2_price_not_applied:") for f in result.flags),
    }


#: The streams the incremental split counts as the energy bill: the tariff
#: class (`cashflow.STREAM_CLASS`), the commodity and the network charges.
ENERGY_BILL_STREAMS = tuple(sorted(k for k, v in STREAM_CLASS.items() if v == "tariff"))
#: Each split part's streams; any other stream is `other`.
_SPLIT_PART = {**dict.fromkeys(ENERGY_BILL_STREAMS, "energy_bill"), "lost_production": "lost_production"}


def _incremental_split(result) -> dict[str, list[float]] | None:
    """Grid-to-process 11: the incremental operating cash per year (actual −
    counterfactual, undiscounted, `op_incremental.net`'s sign and basis) split
    by stream: `energy_bill` (ENERGY_BILL_STREAMS), `lost_production` (the
    shortfall's ledgered value: the line is split out of the opex delta,
    never added beside it) and `other` (the rest), which sum to `net`
    exactly. None when either side's operating cash is not established."""
    cf_op = getattr(result, "op_counterfactual", None)
    net = (getattr(result, "op_incremental", None) or {}).get("net")
    if cf_op is None or net is None:
        return None
    parts = {"energy_bill": np.zeros(len(net)), "lost_production": np.zeros(len(net))}
    for op, sign in ((result.op, 1.0), (cf_op, -1.0)):
        for key, arr in (op.lines or {}).items():
            meta = op.line_meta.get(key)
            if arr is None or meta is None:
                continue
            part = _SPLIT_PART.get(meta.stream)
            if part is not None:
                parts[part] += sign * np.asarray(arr, dtype=float)
    net = np.asarray(net, dtype=float)
    other = net - parts["energy_bill"] - parts["lost_production"]
    return {"net": [float(x) for x in net],
            "energy_bill": [float(x) for x in parts["energy_bill"]],
            "lost_production": [float(x) for x in parts["lost_production"]],
            "other": [float(x) for x in other],
            "energy_bill_streams": list(ENERGY_BILL_STREAMS)}


def _lost_product(case) -> list[dict[str, Any]] | None:
    """Grid-to-process 11: each shortfall slack's lost product per period and
    per year of it, project and site-today baseline, and the delta (project −
    baseline: < 0 = the investment loses less). None without a record."""
    rows = getattr(case, "product_shortfall", ()) or ()
    if not rows:
        return None
    out = []
    for r in rows:
        project, base = r.project_per_year, r.counterfactual_per_year
        out.append({"period": r.period, "generator": r.generator, "bus": r.bus, "unit": r.unit,
                    "years": _num(r.years),
                    "project_per_year": _num(project), "counterfactual_per_year": _num(base),
                    "delta_per_year": None if project is None or base is None else _num(project - base)})
    return out


def _avoided_co2(result) -> list[float] | None:
    act = getattr(getattr(result, "op", None), "lines", None) or {}
    cf_op = getattr(result, "op_counterfactual", None)
    cf = getattr(cf_op, "lines", None) or {}
    keys = sorted(k for k in set(act) | set(cf) if k.startswith("co2:"))
    if not keys:
        return None
    total = None
    for key in keys:
        a, c = act.get(key, 0.0), cf.get(key, 0.0)
        if (key in act and a is None) or (key in cf and c is None):
            return None
        a = np.zeros_like(c) if key not in act else np.asarray(a, dtype=float)
        c = np.zeros_like(a) if key not in cf else np.asarray(c, dtype=float)
        total = (a - c) if total is None else total + (a - c)
    return [float(x) for x in total]


def _project_reasons(result) -> list[str]:
    op = result.op
    by = getattr(op, "reasons", {}) or {}
    # What the end value lacks: its sentence alone, one thing to fix at a time, as the business case names its first
    # blocker (END-VALUE-1). The codes of the rest stay in the payload and on the result.
    if words := end_value_words(by.get("terminal", [])):
        return [words]
    out = []
    for key in ("operating", "capex", "terminal"):
        out += [f"{key}:{r}" for r in by.get(key, [])]
    out += [f"counterfactual:{r}" for r in result.reasons.get("counterfactual", [])]
    out += [f"incentives:{r}" for r in result.reasons.get("incentives", [])]
    return out


def _debt_payload(result) -> dict[str, Any]:
    d, m = result.debt, result.metrics
    return {
        "amount": _num(d.amount) if d.established() else None,
        "idc_total": _num(d.idc_total),
        "min_dscr": _num(m.get("min_dscr")), "avg_dscr": _num(m.get("avg_dscr")),
        "min_dscr_senior": _num(m.get("min_dscr_senior")),
        "avg_dscr_senior": _num(m.get("avg_dscr_senior")),
        "llcr": _num(m.get("llcr")), "plcr": _num(m.get("plcr")),
        "tranches": [{"index": t.index, "kind": t.tranche.kind, "amount": _num(t.amount),
                      "principal_drawn": _num(t.principal_drawn),
                      "rate": t.tranche.rate, "tenor_years": t.tranche.tenor_years,
                      "sculpting": t.tranche.sculpting, "balance": _series(t.balance),
                      "interest": _series(t.interest), "principal": _series(t.principal),
                      "flags": list(t.flags)} for t in d.tranches],
        "cfads": _series(d.cfads), "interest": _series(d.interest),
        "principal": _series(d.principal), "service": _series(d.service),
        "draws": _series(d.draws), "idc": _series(d.idc), "fees": _series(d.fees),
        "dsra_balance": _series(d.dsra_balance), "dsra_funding": _series(d.dsra_funding),
        "reserve_interest": _series(d.reserve_interest),
        "dscr": _series(d.dscr), "dscr_senior": _series(d.dscr_senior),
        "sources": {k: _num(v) for k, v in d.sources.items()},
        "uses": {k: _num(v) for k, v in d.uses.items()},
        "iterations": d.iterations, "residual": _num(d.residual),
        "flags": list(d.flags),
    }


def _tax_payload(result, case, packs: dict[str, str]) -> dict[str, Any]:
    fin, t = case.inputs, result.tax
    out: dict[str, Any] = {"tax_pack_id": fin.tax_pack_id, "packs": dict(packs),
                           "tax_losses": fin.tax_losses,
                           "financing_fee_tax": fin.financing_fee_tax}
    if t is not None:
        out.update({
            "layers": {name: {"depreciation": _series(t.depreciation.get(name)),
                              "taxable": _series(t.taxable.get(name)),
                              "liability": _series(t.liability.get(name)),
                              "loss_pool": _series(t.loss_pool.get(name)),
                              "remaining_basis": _num(t.remaining_basis.get(name))}
                       for name in t.liability},
            "total_liability": _series(t.total_liability),
            "unlevered_total_liability": _series(getattr(result.tax_unlevered,
                                                         "total_liability", None)),
            "flags": list(t.flags),
        })
    return out


def _lines_not_established(result) -> list[dict[str, Any]]:
    """Every operating line whose amount is not established (C12): it has no
    `CashflowLine` (an amount is a number), so it is listed here — key,
    stream, counterparty, source and the operating years it would cover — and
    the report, the xlsx and the frontend show it as not established instead
    of silently leaving it out (P4 gate assessor B2)."""
    tl = result.tl
    years = [int(y) for y in tl.years if tl.cod_year <= int(y) < tl.cod_year + tl.analysis_years]
    out: list[dict[str, Any]] = []
    for op, prefix in ((result.op, ""), (getattr(result, "op_counterfactual", None),
                                         "counterfactual:")):
        if op is None:
            continue
        for key, arr in (op.lines or {}).items():
            if arr is not None:
                continue
            ln = op.line_meta.get(key)
            out.append({"key": f"{prefix}{key}",
                        "value_stream": _cashflow_stream(ln.stream) if ln else None,
                        "counterparty": ln.counterparty if ln else None,
                        "source": f"{prefix}{ln.source}" if ln else None,
                        "years": years})
    return out


def _cash_by_counterparty(op, n: int) -> dict[str, list[float] | None]:
    """The owner's operating cash per counterparty and year; None for a
    counterparty with an unknown line (never the sum of the rest)."""
    by_cp: dict[str, list[float] | None] = {}
    for key, arr in (op.lines or {}).items():
        ln = op.line_meta.get(key)
        if ln is None:
            continue
        if arr is None:
            by_cp[ln.counterparty] = None
            continue
        if ln.counterparty in by_cp and by_cp[ln.counterparty] is None:
            continue
        acc = by_cp.setdefault(ln.counterparty, [0.0] * n)
        for i in range(n):
            acc[i] += float(arr[i])
    return by_cp


#: What a party's NPV is (K4), in words: the report states it beside the number.
PARTY_NPV_BASIS = ("pre-tax operating cash with the owner, at the owner case's WACC "
                   "(assumed; the party's own rate is not modelled)")


def _party_npv(result, case) -> list[dict[str, Any]]:
    """K4: each non-owner participant's NPV from the owner case — the owner's
    cash with it, negated (against the counterfactual's when there is one, as
    the owner's own NPV), discounted by `metrics.npv` at `wacc_nominal`. None
    with a reason when the party has cash outside this case
    (`case.party_scope`), an unknown year, or no rate."""
    from services.finance.metrics import npv

    scope = getattr(case, "party_scope", ()) or ()
    if not scope:
        return []
    n = result.tl.n
    actual = _cash_by_counterparty(result.op, n)
    cf_op = getattr(result, "op_counterfactual", None)
    cf = _cash_by_counterparty(cf_op, n) if cf_op is not None else {}
    rate = case.inputs.wacc_nominal
    cf_net = (getattr(result, "op_incremental", None) or {}).get("counterfactual")
    owner_blocked = cf_net is None or any(
        str(f).startswith("counterfactual_not_established") for f in case.flags)
    out = []
    for party, reason in scope:
        def _of(by: dict) -> list[float] | None:
            hits = [v for k, v in by.items() if str(k).strip().casefold() == party.strip().casefold()]
            if any(v is None for v in hits):
                return None
            return [sum(v[i] for v in hits) for i in range(n)]

        a, c = _of(actual), _of(cf)
        value = None
        if reason is None and (a is None or c is None):
            reason = "party_amount_unknown"
        if reason is None and cf_op is not None and owner_blocked:
            # The owner's own incremental view is not established: the
            # parties' shares of it would not add up to the site's.
            reason = "counterfactual_not_established"
        if reason is None and rate is None:
            reason = "wacc_nominal_missing"
        if reason is None:
            value = npv(rate, [-(a[i] - c[i]) for i in range(n)])
            if value is None:
                reason = "party_npv_not_established"
        out.append({"participant": party, "npv": value,
                    "incremental": cf_op is not None, "reason": reason,
                    "basis": PARTY_NPV_BASIS})
    return out


def _participants_payload(result, case) -> dict[str, Any]:
    by_cp = _cash_by_counterparty(result.op, result.tl.n)
    return {
        "structure": "multi_party" if getattr(case, "party_scope", ()) else "single_owner",
        "owner": case.owner,
        "counterparties": sorted(by_cp),
        "operating_cash_by_counterparty": {k: None if v is None else _series(v)
                                           for k, v in sorted(by_cp.items())},
        "counterparties_not_established": sorted(k for k, v in by_cp.items() if v is None),
        "declared_participants": [p.model_dump(mode="json") for p in case.inputs.participants],
        "party_npv": _party_npv(result, case),
    }


#: The tax section's reasons in words, each naming the input it lacks and where it is set
#: (DC coherence 04): the codes stay in `result.reasons`, the note is what the user reads.
_TAX_WORDS = {
    "tax_pack_missing": "no tax pack is set: choose one in Finance inputs › Tax pack",
    "input_missing:tax_losses": "tax losses are not set: choose how they are used in Finance inputs › Tax losses",
    "input_missing:financing_fee_tax": (
        "the financing fees' tax treatment is not set: choose it in Finance inputs › Financing fee tax"),
    "capex_not_established": "the capital cost is not established, so nothing depreciates",
    "operating_not_established": "the operating cash flow is not established, so there is no taxable income",
    "debt_not_established": "the debt is not established, so its interest cannot be deducted",
    "incentives_not_established": "the incentives are not established",
    "tax_layers_missing": "the tax pack gives no tax layer for this case",
}


def tax_note(reasons) -> str:
    """The tax section's note: each reason as a sentence part naming the missing input, never a code."""
    words = []
    for code in reasons or ():
        if code in _TAX_WORDS:
            words.append(_TAX_WORDS[code])
        elif code.startswith("tax_input_missing:depreciation_class:"):
            asset, _, why = code.split(":", 2)[2].partition(": ")
            words.append(f"the tax pack needs a depreciation class for “{asset}”{f' ({why})' if why else ''}: "
                         "set it in Finance inputs")
        elif code.startswith("tax_input_missing:"):
            name = code.split(":", 1)[1].replace("_", " ")
            words.append(f"the tax pack needs {name}: set it in Finance inputs")
        elif code.startswith("tax_basis_invalid:"):
            words.append(f"the depreciation basis is not valid ({code.split(':', 1)[1].replace('_', ' ')})")
        else:
            words.append(code.replace("_", " "))
    return "; ".join(words) or "not established"


def _state(status: str, payload=None, note: str | None = None):
    from models.finance import IcSectionState

    return IcSectionState(status=status, payload=payload, note=note)


def _pipeline(*, finance: str, note: str | None = None):
    from models.finance import IcStudyPipeline

    pl = IcStudyPipeline()
    for rec in pl.stages:
        if rec.stage == "finance":
            rec.status, rec.note = finance, note
        elif rec.stage == "assemble":
            rec.status = "run" if finance == "run" else finance
        else:
            rec.status = "skipped"
            rec.note = "not part of the single-owner investment case run"
    pl.aborted = finance == "aborted"
    return pl


def _skipped_sections() -> dict:
    return {name: _state("skipped", note=note) for name, note in _SKIPPED_NOTES.items()}


def assemble_finance_sections(result, case, *, case_id: str = "investment_case",
                              assumptions_hash: str | None = None,
                              packs: dict[str, str] | None = None,
                              provenance: dict[str, Any] | None = None,
                              network_fingerprint: str | None = None) -> InvestmentCaseReport:
    """The P4 report from a `FinanceResult` (`services.finance.engine.run_case`)
    and its `FinanceCase`. `assumptions_hash` is the staleness key the runner
    computed from the inputs (finance, value flows, commercial, dispatch
    digest, packs); `provenance` (the input digests, the `FinanceCase` hash)
    is recorded in the project payload. `network_fingerprint` is the input
    fingerprint of the network the case was built on (study harness 53)."""
    from models.finance import GatesBlock, IC_REPORT_SECTIONS

    packs = dict(packs or {})
    m = result.metrics
    sections: dict = _skipped_sections()

    project_ok = result.cash.get("ebitda") is not None
    payload = _project_payload(result, case)
    if provenance:
        payload["provenance"] = dict(provenance)
    reasons = _project_reasons(result)
    sections["project"] = _state("ok" if project_ok else "not_established", payload,
                                 None if project_ok else "; ".join(reasons) or "not established")

    debt_ok = result.sections.get("debt") == "ok"
    sections["debt"] = _state("ok" if debt_ok else "not_established", _debt_payload(result),
                              None if debt_ok else "; ".join(result.reasons.get("debt", []))
                              or "not established")

    tax_ok = result.sections.get("tax") == "ok"
    sections["tax"] = _state("ok" if tax_ok else "not_established",
                             _tax_payload(result, case, packs),
                             None if tax_ok else tax_note(result.reasons.get("tax", [])))

    op_ok = (getattr(result.op, "status", {}) or {}).get("operating") == "ok"
    sections["participants"] = _state(
        "ok" if op_ok else "not_established", _participants_payload(result, case),
        None if op_ok else "; ".join((getattr(result.op, "reasons", {}) or {})
                                     .get("operating", [])) or "not established")

    gate = result.gate or {}
    consistent = gate.get("wacc_vs_discount_rate_consistent")
    sections["gates"] = _state(
        "ok" if consistent is not None else "not_established", _jsonable(gate),
        None if consistent is not None else
        "the WACC gate needs wacc_nominal and the LP's discount rate: "
        + ", ".join(f"{k}={v}" for k, v in (gate.get("legs") or {}).items() if v is None))

    assert set(sections) == set(IC_REPORT_SECTIONS)
    pl = _pipeline(finance="run")
    return InvestmentCaseReport(
        case_id=case_id,
        assumptions_hash=assumptions_hash or _fallback_hash(case),
        packs=packs,
        network_fingerprint=network_fingerprint,
        project_irr_pre_tax=_num(m.get("project_pre_tax_irr")),
        project_irr_post_tax=_num(m.get("project_post_tax_irr")),
        npv_at_wacc=_num(m.get("project_post_tax_npv")),
        lcoe_finance_consistent_eur_per_mwh=_num(m.get("lcoe_nominal_per_mwh")),
        ppa_price_for_target_irr_eur_per_mwh=_num(m.get("solved_ppa_price")),
        min_dscr=_num(m.get("min_dscr")), avg_dscr=_num(m.get("avg_dscr")),
        llcr=_num(m.get("llcr")), plcr=_num(m.get("plcr")),
        gates=GatesBlock(wacc_vs_discount_rate_consistent=consistent,
                         conservation_ok=getattr(case, "conservation_ok", None)),
        sections=sections,
        completeness={k: v.status for k, v in sections.items()},
        pipeline=pl,
        cashflow_lines=_cashflow_lines(result, case, packs),
    )


def refused_finance_report(code: str, detail: str = "", *, case_id: str = "investment_case",
                           assumptions_hash: str, packs: dict[str, str] | None = None,
                           owner: str | None = None,
                           network_fingerprint: str | None = None) -> InvestmentCaseReport:
    """The report of a case the engine refused (`FinanceRefused`): every P4
    section `not_established` with the code, every headline None — so the
    stored report never keeps showing a previous run's numbers as current."""
    note = f"refused:{code}" + (f" ({detail})" if detail else "")
    sections: dict = _skipped_sections()
    for name in P4_SECTIONS:
        sections[name] = _state("not_established",
                                {"refusal": {"code": code, "detail": detail}, "owner": owner}
                                if name == "project" else None, note)
    return InvestmentCaseReport(
        case_id=case_id, assumptions_hash=assumptions_hash, packs=dict(packs or {}),
        network_fingerprint=network_fingerprint, sections=sections, completeness={k: v.status for k, v in sections.items()},
        pipeline=_pipeline(finance="run", note=note))
