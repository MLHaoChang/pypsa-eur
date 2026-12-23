"""Bounded investment-case returns for checked answers (checked-results S8).

NPV and IRR of the post-tax equity and project cash, rebuilt from the stored
investment-case report's own cash rows at the rates that report records as the
ones its returns use (`cost_of_equity`, `wacc_nominal`), with the engine's
timing (`services/finance/metrics.py`): end-of-year discounting, index 0 (the
financial-close year) undiscounted. A figure is given only when it matches the
report's headline; an IRR only when the cash changes sign exactly once (one
root in (-1, inf)) and the root is bracketed in [-0.99, 10]. The LCOE, payback,
cover ratios, the solved PPA price and the counterfactual are not checkable yet.
"""

import math
import re

from harness import answer_numbers
from harness import profile_common as common
from services import figure_words as FW

PROFILE = "investment-case/1"
LCOE_PROFILE = "investment-lcoe/1"
# /2 profiles carry the ruled figure names (AA 28); /1 stays as it was (AA-V1-CHANGE-1).
PROFILE_V2 = "investment-case/2"
LCOE_PROFILE_V2 = "investment-lcoe/2"
PROFILE_V3 = "investment-case/3"
# /3 (E5-19): the real LCOE in the money of the base year; /1 and /2 keep it in the financial-close year's.
LCOE_PROFILE_V3 = "investment-lcoe/3"
LCOE_PROFILES = (LCOE_PROFILE, LCOE_PROFILE_V2, LCOE_PROFILE_V3)
PROFILES = (PROFILE, LCOE_PROFILE, PROFILE_V2, LCOE_PROFILE_V2, PROFILE_V3, LCOE_PROFILE_V3)
LCOE_TOLERANCE = 1e-9  # relative, against the report's headline
REL_TOLERANCE = 1e-6  # of the sum of |cash|
IRR_TOLERANCE = 1e-8  # absolute, against the report's headline
BRACKET = (-0.99, 10.0)
ZERO_CASH = 1e-12  # the engine's sign-change threshold
REFUSALS = frozenset({"network_scope_required", "investment_case_not_current", "unsupported_snapshot_scope"})
# (metric, cash series, recorded rate key, headline key)
SERIES = {
    "equity_npv": ("equity_post_tax", "cost_of_equity", "equity_post_tax_npv"),
    "project_npv": ("project_post_tax", "wacc_nominal", "project_post_tax_npv"),
    "equity_irr": ("equity_post_tax", None, "equity_post_tax_irr"),
    "project_irr": ("project_post_tax", None, "project_post_tax_irr"),
}
METRICS = {
    "equity_npv": {
        "formula_id": "equity-post-tax-npv/1",
        "unit": "report currency",
        "label": "Equity NPV (post tax, at the cost of equity)",
    },
    "project_npv": {
        "formula_id": "project-post-tax-npv/1",
        "unit": "report currency",
        "label": "Project NPV (post tax, at the WACC)",
    },
    "equity_irr": {
        "formula_id": "equity-post-tax-irr/1",
        "unit": "fraction/year",
        "label": "Equity IRR (post tax)",
    },
    "project_irr": {
        "formula_id": "project-post-tax-irr/1",
        "unit": "fraction/year",
        "label": "Project IRR (post tax)",
    },
}
LCOE_METRICS = {
    "lcoe_nominal": {
        "formula_id": "investment-lcoe-nominal/1",
        "unit": "currency/MWh",
        "label": "LCOE, nominal (engine definition)",
    },
    "lcoe_real": {
        "formula_id": "investment-lcoe-real/1",
        "unit": "currency/MWh",
        "label": "LCOE, real (engine definition)",
    },
}
# metric -> the ruled figure (figure_words.json) (/2 only).
RULED_FIGURES = {"project_npv": "project_npv", "lcoe_nominal": "lcoe_nominal", "lcoe_real": "lcoe_real"}
# The other /2 labels are the Investment tab's of the time (/2 keeps them as shipped; /3 reads figure_words.json,
# pinned by financeModel.contractLabels.test.ts); the card prints the unit as is, so IRRs carry display
# words within answerAssurance.ts's 16 characters (UX (32)).
TAB_LABELS = {
    "equity_npv": "Equity NPV, post-tax (at cost of equity)",
    "equity_irr": "Equity IRR, post-tax",
    "project_irr": "Unlevered project IRR, post-tax",
}
IRR_UNIT = "/yr (0.01 = 1 %)"
METRICS_V2 = {
    m: {
        **d,
        "label": FW.name(RULED_FIGURES[m]) if m in RULED_FIGURES else TAB_LABELS[m],
        **({"unit": IRR_UNIT} if m.endswith("_irr") else {}),
    }
    for m, d in METRICS.items()
}
# /3 (AA 35): one word for the tax basis, every label read from figure_words.json.
RULED_FIGURES_V3 = {**RULED_FIGURES, "equity_npv": "equity_npv", "equity_irr": "equity_irr", "project_irr": "project_irr"}
METRICS_V3 = {m: {**d, "label": FW.name(RULED_FIGURES_V3[m])} for m, d in METRICS_V2.items()}
LCOE_METRICS_V2 = {
    m: ({**d, "label": FW.name(RULED_FIGURES[m])} if m in RULED_FIGURES else d) for m, d in LCOE_METRICS.items()
}
LCOE_METRICS_V3 = {**LCOE_METRICS_V2, "lcoe_real": {**LCOE_METRICS_V2["lcoe_real"], "formula_id": "investment-lcoe-real/2"}}


_LCOE_DISCLOSURE = (
    "The investment case's LCOE as its engine defines it (SAM, generalised): the present value of the "
    "investment's value less that of the post-tax equity cash, divided by the present value of its "
    "electricity, all at the cost of equity (with a comparison site, of the electricity the investment "
    "adds), rebuilt from the report's retained per-year series. The real "
    "LCOE {} On a real price basis it equals the nominal one."
)


def lcoe_disclosure(profile):
    return _LCOE_DISCLOSURE.format(
        "is the constant price in base-year money that, raised by inflation each year, is worth the same."
        if profile == LCOE_PROFILE_V3 else
        "discounts the electricity at (1 + r) / (1 + inflation) - 1.")


DISCLOSURE = (
    "Rebuilt from the stored investment-case report's cash rows. Discounting is end-of-year, with the "
    "financial-close year undiscounted, at the rates the report records. An IRR is given only when the "
    "cash changes sign once. LCOE, payback, DSCR, LLCR, PLCR, the solved PPA price and the counterfactual "
    "are not checkable yet."
)


def current(ctx):
    """The investment-case status as its own tab reads it: the run, and the stored
    report's staleness against its own assumptions key. Read outside the network
    lock, as the route does (the campus source is read outside it)."""
    from routers.results import get_investment_case

    body = get_investment_case()
    if getattr(body, "status_code", None) == 204:
        return None
    report = body.get("report") or {}
    return {"status": body.get("status"), "present": report.get("present"), "stale": report.get("stale"),
            "assumptions_hash": report.get("assumptions_hash"), "current_hash": report.get("current_hash")}


def is_current(state):
    return bool(state and state["present"] and state["stale"] is False and state["status"] != "running"
                and state["assumptions_hash"] and state["assumptions_hash"] == state["current_hash"])


def source(ctx, entity, state, profile=PROFILE):
    from harness.calculations import _number

    if entity != "network":
        raise ValueError("network_scope_required")
    stored = ctx.solver_state.get("investment_case_report")
    if stored is not None and hasattr(stored, "model_dump"):
        stored = stored.model_dump(mode="json")
    if not is_current(state) or not stored or stored.get("assumptions_hash") != state["assumptions_hash"]:
        raise ValueError("investment_case_not_current")
    payload = ((stored.get("sections") or {}).get("project") or {}).get("payload") or {}
    cash = payload.get("cash") or {}
    years = [str(y) for y in payload.get("years") or []]
    if not years:
        raise ValueError("investment_case_not_current")
    raw = {
        "version": 1,
        "profile": profile,
        "entity_id": entity,
        "index": years,
        "assumptions_hash": stored["assumptions_hash"],
        "cash": {k: (None if cash.get(k) is None else [_number(v) for v in cash[k]])
                 for k in ("equity_post_tax", "project_post_tax")},
        "rates": {k: _number(payload.get(k)) for k in ("cost_of_equity", "wacc_nominal")},
        "headlines": {h: _number(payload.get(h)) for _s, _r, h in SERIES.values()},
        "currency": str(payload.get("currency") or ""),
        "currency_year": payload.get("currency_year"),
        "basis_statement": str(payload.get("basis_statement") or ""),
        "price_basis": str(payload.get("price_basis") or ""),
    }
    if profile in LCOE_PROFILES:
        inputs = payload.get("lcoe_inputs")  # absent from reports stored before S8b

        def series(key):
            values = inputs.get(key)
            return [_number(v) for v in values] if isinstance(values, list) else None

        raw.update(
            lcoe_inputs=None if not isinstance(inputs, dict) else {
                "energy_mwh": series("energy_mwh"), "value": series("value"),
                "inflation": _number(inputs.get("inflation")),
                "base_year": _number(inputs.get("base_year")),
            },
            lcoe_headlines={k: _number(payload.get(k)) for k in ("lcoe_nominal_per_mwh", "lcoe_real_per_mwh")},
            # The report's own reason for having no LCOE (E5-02); absent from older reports.
            lcoe_not_established=payload.get("lcoe_not_established"),
            has_counterfactual=bool(payload.get("has_counterfactual")),
        )
    return raw


def npv(rate, cash):
    return math.fsum(c / (1.0 + rate) ** t for t, c in enumerate(cash))


def sign_changes(cash):
    signs = [c > 0 for c in cash if abs(c) > ZERO_CASH]
    return sum(1 for a, b in zip(signs, signs[1:]) if a != b)


def unique_irr(cash):
    """(root, None) or (None, reason): one sign change has one root in (-1, inf)."""
    changes = sign_changes(cash)
    if changes == 0:
        return None, "irr_no_sign_change"
    if changes > 1:
        return None, "irr_not_unique"
    lo, hi = BRACKET
    f_lo, f_hi = npv(lo, cash), npv(hi, cash)
    if f_lo == 0:
        return lo, None
    if f_hi == 0:
        return hi, None
    if (f_lo > 0) == (f_hi > 0):
        return None, "irr_not_bracketed"
    for _ in range(200):
        mid = (lo + hi) / 2
        f_mid = npv(mid, cash)
        if f_mid == 0 or hi - lo < 1e-15:
            break
        if (f_mid > 0) == (f_lo > 0):
            lo, f_lo = mid, f_mid
        else:
            hi = mid
    # The float nearest the root: the smallest residual over the last bracket and a
    # few floats either side; among equal residuals, the shortest decimal form.
    candidates = {lo, hi, mid}
    for x in (lo, hi):
        for direction in (-math.inf, math.inf):
            y = x
            for _ in range(16):
                y = math.nextafter(y, direction)
                candidates.add(y)
    return min(sorted(candidates), key=lambda r: (abs(npv(r, cash)), len(repr(r)))), None


def _pv(rate, series):
    return math.fsum(v / (1.0 + rate) ** k for k, v in enumerate(series))


def _close(value, headline):
    return headline is not None and abs(value - headline) <= LCOE_TOLERANCE * max(1.0, abs(headline))


def _lcoe(raw, scope, currency):
    """The engine's LCOE (`services/finance/engine.py`) from the retained inputs."""
    inputs, heads = raw["lcoe_inputs"], raw["lcoe_headlines"]
    rate, equity = raw["rates"]["cost_of_equity"], raw["cash"].get("equity_post_tax")
    available, reasons = {}, {}
    n = len(raw["index"])
    if raw.get("lcoe_not_established"):
        reasons = dict.fromkeys(LCOE_METRICS, "lcoe_not_established")
    elif inputs is None or inputs["energy_mwh"] is None or inputs["value"] is None:
        reasons = dict.fromkeys(LCOE_METRICS, "lcoe_inputs_not_retained")
    elif rate is None or rate <= -1:
        reasons = dict.fromkeys(LCOE_METRICS, "npv_rate_not_recorded")
    elif not (equity and len(equity) == n and common.finite(equity)):
        reasons = dict.fromkeys(LCOE_METRICS, "cash_not_established")
    elif not (len(inputs["energy_mwh"]) == len(inputs["value"]) == n
              and common.finite(inputs["energy_mwh"]) and common.finite(inputs["value"])):
        reasons = dict.fromkeys(LCOE_METRICS, "lcoe_inputs_not_established")
    else:
        numerator = _pv(rate, inputs["value"]) - _pv(rate, equity)
        energy = _pv(rate, inputs["energy_mwh"])
        if energy <= 0:  # the engine gives no LCOE then
            reasons = dict.fromkeys(LCOE_METRICS, "no_discounted_generation")
        else:
            figures, real_energy = {"lcoe_nominal": numerator / energy}, None
            if raw["price_basis"] == "real":
                figures["lcoe_real"] = figures["lcoe_nominal"]
            elif inputs["inflation"] is None or inputs["inflation"] <= -1:
                reasons["lcoe_real"] = "inflation_not_recorded"
            elif raw["profile"] != LCOE_PROFILE_V3:
                real_energy = _pv((1.0 + rate) / (1.0 + inputs["inflation"]) - 1.0, inputs["energy_mwh"])
            elif inputs["base_year"] is None:  # stored before the real LCOE was in base-year money
                reasons["lcoe_real"] = "lcoe_inputs_not_retained"
            else:
                # The constant price p in base-year money whose value, raised by inflation each year from
                # the base year, is the numerator: PV(p x (1 + i)^(year - base year) x energy).
                growth = 1.0 + inputs["inflation"]
                real_energy = _pv(rate, [e * growth ** (int(raw["index"][k]) - inputs["base_year"])
                                         for k, e in enumerate(inputs["energy_mwh"])])
            if real_energy is not None:
                if real_energy > 0:
                    figures["lcoe_real"] = numerator / real_energy
                else:
                    reasons["lcoe_real"] = "no_discounted_generation"
            for metric, value in figures.items():
                headline = heads[metric + "_per_mwh"]
                if headline is None:
                    reasons[metric] = "headline_not_established"
                elif not _close(value, headline):
                    reasons[metric] = "headline_mismatch"
                else:
                    available[metric] = value
    lcoe_metrics = {LCOE_PROFILE_V3: LCOE_METRICS_V3, LCOE_PROFILE_V2: LCOE_METRICS_V2}.get(raw["profile"], LCOE_METRICS)
    definitions = {m: {**d, "unit": currency + "/MWh"} for m, d in lcoe_metrics.items()}
    return common.facts_and_slots(scope, definitions, available, reasons, n)


def calculate(raw, scope):
    if (raw.get("version") != 1 or raw.get("profile") not in PROFILES or raw["profile"] != scope["profile"]
            or raw["entity_id"] != scope["entity_id"]):
        raise ValueError("investment_source_identity")
    if "start" in scope:
        raise ValueError("unsupported_snapshot_scope")
    if raw["profile"] in LCOE_PROFILES:
        code = raw["currency"] if re.fullmatch(r"[A-Z]{3}", raw["currency"]) else "currency"
        return _lcoe(raw, scope, code)
    available, reasons = {}, {}
    for metric, (series, rate_key, headline_key) in SERIES.items():
        cash, headline = raw["cash"].get(series), raw["headlines"][headline_key]
        if not cash or not common.finite(cash):
            reasons[metric] = "cash_not_established"
            continue
        tolerance = REL_TOLERANCE * math.fsum(abs(c) for c in cash)
        if rate_key:
            rate = raw["rates"][rate_key]
            if rate is None or rate <= -1:
                reasons[metric] = "npv_rate_not_recorded"
                continue
            value = npv(rate, cash)
            # The headline is the engine's NPV at the rate it applied: a mismatch
            # means the recorded rate is not the one used.
            matches = headline is not None and abs(value - headline) <= max(tolerance, 1e-9)
        else:
            value, why = unique_irr(cash)
            if value is None:
                reasons[metric] = why
                continue
            matches = (headline is not None and abs(npv(value, cash)) <= max(tolerance, 1e-9)
                       and abs(value - headline) <= IRR_TOLERANCE)
        if headline is None:
            reasons[metric] = "headline_not_established"
        elif not matches:
            reasons[metric] = "headline_mismatch"
        else:
            available[metric] = value
    # The currency is a user string: only an ISO-style code becomes a unit.
    currency = raw["currency"] if re.fullmatch(r"[A-Z]{3}", raw["currency"]) else "report currency"
    metrics = {PROFILE_V3: METRICS_V3, PROFILE_V2: METRICS_V2}.get(raw["profile"], METRICS)
    definitions = {m: ({**d, "unit": currency} if m.endswith("_npv") else d) for m, d in metrics.items()}
    return common.facts_and_slots(scope, definitions, available, reasons, len(raw["index"]))


def notes(raw, label):
    rates = raw["rates"]

    def pct(v):
        return "not recorded" if v is None else answer_numbers.percent(v)

    first = str(raw["index"][0]) if raw["index"] else "The first year"
    # The report's own statement of its money basis (nominal cash is in each
    # year's money; costs may be real money of the base year).
    return [
        "Money basis, as the report states it: " + label(raw["basis_statement"] or "not stated") + ".",
        f"Cost of equity, for the equity: {pct(rates['cost_of_equity'])}. WACC, for the project: "
        f"{pct(rates['wacc_nominal'])}. Both as the report records them.",
        f"Discounting is end-of-year. {first}, the financial close, is undiscounted.",
    ] + ([
        "The LCOE divides the cost the investment adds by the electricity it adds, against the comparison site."
    ] if raw["profile"] in LCOE_PROFILES and raw.get("has_counterfactual") else []) + ([] if raw["profile"] in LCOE_PROFILES else [
        "The LCOE is checked as a question of its own, from the series the report retains.",
    ])
