"""
The single-owner finance engine (IC P4 plan WP4.5; C8–C10, C12, C13).

`run_case(case, pack=None, *, layers=None)` assembles the WPs on a plain
`FinanceCase` (plan C1 — nothing here reads a network):

    timeline → operating cash (total, and the counterfactual's) → incremental
    → debt on the incremental CFADS → incentives → tax (levered, unlevered and
    on the total) → cash series → returns, cover ratios, LCOE, payback,
    lifecycle-cost NPV → the WACC gate; `solve_ppa` re-runs it on a scaled
    contract price.

Cash series (per axis year, index 0 = the financial-close year, SAM's):
- equity pre-tax = EBITDA − capex − replacement − financing fees − debt
  service + draws + reserve interest − DSRA funding + grants (SAM's
  `cf_project_return_pretax`, verified);
- equity post-tax = pre-tax − tax + ITC + PTC (SAM `_aftertax`);
- project (unlevered) = EBITDA − capex − replacement + grants, less the tax
  computed without interest or IDC, plus the credits (C9);
- lifecycle = the equity post-tax cash on the TOTAL (not incremental) cash.

Tax: the depreciable basis = installed capex incl. contingency + IDC − grants
(C6); the ITC reduces the basis of the classes of its assets (`asset:class`
names) on the layers that take it; replacement capex depreciates as a vintage;
the remaining basis is written off in the last year (a book-value terminal
sells at it: no gain). Financing fees: `amortised` over the first tranche's
tenor, `not_deducted`, or — with fees and no choice — not established.

LCOE (SAM's `lcoe_nom`, verified on all oracle cases to 1e-12): (NPV of the
operating revenue − NPV of the post-tax equity cash) / NPV of the degraded
electricity, at the cost of equity (with a comparison site, of the cost and the
electricity the investment adds: `added_energy`); real: the energy discounted at the real
rate (1 + r)/(1 + inflation) − 1.

Every metric whose inputs are not established is None, with the section's
reasons (plan C12, ADR-0001).
"""
from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field

import numpy as np
from scipy.optimize import brentq

from models.finance import TerminalValueRule
from services.finance.added_energy import (
    COST_NOT_ADDED,
    NO_ELECTRICITY,
    NOT_ESTABLISHED,
    added_costs,
    added_energy,
    product_reason,
)
from services.finance.money_year import first_investment_factor
from services.finance.case import (
    base_line,
    CONTRACT_CLASS, CONTRACT_MARKET_SOURCE, DEGRADATION_SOURCE, FinanceCase, FinanceRefused, TemplateLine, staged_assets,
)
from services.finance.cashflow import Operating, build_operating
from services.finance.debt import Debt, build_debt
from services.finance.incentives import Incentives, build_incentives
from services.finance.lcos import storage_lcos
from services.finance.irr_note import early_income_irr
from services.finance.irr_note import flag as early_income_flag
from services.finance.metrics import irr, npv, powers
from services.finance.packs.base import JurisdictionPack
from services.finance.replacements import on_axis, schedule
from services.finance.tax import DepreciationClass, TaxLayer, TaxResult, compute_tax
from services.finance.tax_layers import OwnerAsset, resolve_tax_layers
from services.finance.timeline import Timeline, axis_notes, build_timeline

GATE_TOL = 1e-6


@dataclass
class FinanceResult:
    case: FinanceCase
    tl: Timeline
    op: Operating                          # the owner's total operating cash
    op_incremental: dict[str, np.ndarray | None]
    debt: Debt
    incentives: Incentives
    tax: TaxResult | None
    tax_unlevered: TaxResult | None
    cash: dict[str, np.ndarray | None]
    metrics: dict[str, float | None]
    gate: dict
    sections: dict[str, str] = field(default_factory=dict)
    reasons: dict[str, list[str]] = field(default_factory=dict)
    flags: list[str] = field(default_factory=list)
    # The terminal value the cash series used (book value / incremental EBITDA
    # multiple resolved) and the counterfactual's operating cash — the report's
    # cashflow lines reconcile to the cash series through them (WP4.6b review B2).
    terminal: np.ndarray | None = None
    op_counterfactual: Operating | None = None
    # The storage LCOS block (`services.finance.lcos.storage_lcos`; owner
    # decision 6): per asset and in total; the totals are also in `metrics`.
    lcos: dict = field(default_factory=dict)
    # The LCOE's own inputs per year (checked-results S8b): the added
    # electricity it divides by and the value it starts from, so the figure can be rebuilt
    # from the report. Empty when the LCOE is not established.
    lcoe_inputs: dict = field(default_factory=dict)


# ── metrics ──────────────────────────────────────────────────────────────────

def payback(cash: np.ndarray | None) -> float | None:
    """Years from index 0 (the financial close) until the cumulative cash
    first crosses from negative to ≥ 0, linearly interpolated inside the year
    (stated); 0.0 when it is never negative; None when it never recovers
    (WP4.5 review B6: a zero start is not a payback)."""
    if cash is None:
        return None
    cum = np.cumsum(cash)
    if (cum >= 0.0).all():
        return 0.0
    for i in range(1, len(cum)):
        if cum[i - 1] < 0.0 <= cum[i]:
            return float(i - 1 + (-cum[i - 1]) / cash[i])
    return None


def payback_sustained(cash: np.ndarray | None) -> bool | None:
    """Whether the cumulative cash stays ≥ 0 after the payback year."""
    pb = payback(cash)
    if pb is None:
        return None
    cum = np.cumsum(cash)
    return bool((cum[int(np.ceil(pb)):] >= -1e-9).all())


def _cover_ratio(cfads: np.ndarray | None, rates: list[float], start: int, years: int,
                 debt: float) -> float | None:
    if cfads is None or debt <= 0:
        return None
    pv, disc = 0.0, 1.0
    for m in range(years):
        i = start + m
        if i >= len(cfads):
            break
        disc /= 1.0 + rates[min(m, len(rates) - 1)]
        pv += cfads[i] * disc
    return float(pv / debt)


def _nan_stats(a: np.ndarray) -> tuple[float | None, float | None]:
    v = a[~np.isnan(a)]
    return (float(v.min()), float(v.mean())) if len(v) else (None, None)


# ── assembly ─────────────────────────────────────────────────────────────────

def _with_itc_classes(layers: tuple[TaxLayer, ...], itc_assets: tuple[str, ...]) -> tuple:
    """Classes named `asset:class` take the ITC reduction only for the ITC's
    assets (WP4.4); SAM's class-only names keep their own flags."""
    out = []
    for layer in layers:
        # `<asset>:<class>`: the class has no ':', the asset name may (§8's
        # `campus:<id>#<k>`), so the asset is everything before the LAST ':'.
        classes = tuple(
            dataclasses.replace(c, itc_reduces=c.name.rsplit(":", 1)[0] in itc_assets)
            if ":" in c.name else c for c in layer.depreciation)
        out.append(dataclasses.replace(layer, depreciation=classes))
    return tuple(out)


def _net(op: Operating) -> np.ndarray | None:
    if op.revenue is None or op.costs is None:
        return None
    return op.revenue - op.costs


def run_case(case: FinanceCase, pack: JurisdictionPack | None = None, *,
             layers: tuple[TaxLayer, ...] | None = None, _solve: bool = True) -> FinanceResult:
    fin, layers_in = case.inputs, layers
    tl = build_timeline(case)
    reasons: dict[str, list[str]] = {}
    flags: list[str] = list(case.flags)
    op = build_operating(case, tl)
    flags += op.flags
    flags += _basis_flags(case) + axis_notes(case, tl)
    n = tl.n
    last = n - 1

    # Counterfactual (C13): incremental operating cash = total − counterfactual.
    cf_net = np.zeros(n)
    cf_op = None
    if case.counterfactual:
        cf_case = dataclasses.replace(case, templates=case.counterfactual, counterfactual=())
        cf_op = build_operating(cf_case, tl)
        cf_net = _net(cf_op)
        if cf_net is None:
            reasons["counterfactual"] = cf_op.reasons["operating"]
    net_total = _net(op)
    inc_net = None if (net_total is None or cf_net is None) else net_total - cf_net
    op_inc = dataclasses.replace(
        op, revenue=None if inc_net is None else np.clip(inc_net, 0, None),
        costs=None if inc_net is None else np.clip(-inc_net, 0, None))

    debt = build_debt(fin, op_inc, tl)
    flags += debt.flags
    if not debt.established():
        reasons["debt"] = debt.reasons
    inc = build_incentives(case, tl, op, pack)
    stages = staged_assets(case, tl.cod_year)
    for line in inc.lines:
        # An incentive's eligibility and amount are dated by the case COD, so a
        # later stage's would be wrong (P5; E2E demo plan 2026-10-14 §7.1).
        hit = [a for a in line.assets if a in stages]
        if hit and np.any(line.cash != 0.0):
            raise FinanceRefused(f"staged_incentive_not_supported:{hit[0]}",
                                 f"incentive {line.index} ({line.kind}) applies to {hit[0]}, "
                                 f"built after the case COD (P5)")
    flags += inc.flags
    if not inc.established():
        reasons["incentives"] = inc.reasons

    # ── tax ──
    tax = tax_u = tax_total = None
    tax_reasons: list[str] = []
    if fin.tax_losses is None:
        tax_reasons.append("input_missing:tax_losses")
    capex_total = None if op.capex is None else float(op.capex.sum())
    fees_total = float(debt.fees.sum())
    fee_deduction = np.zeros(n)
    if fees_total > 0:
        if fin.financing_fee_tax is None:
            tax_reasons.append("input_missing:financing_fee_tax")
        elif fin.financing_fee_tax == "amortised" and debt.tranches:
            c = tl.index(tl.cod_year)
            ten = debt.tranches[0].tranche.tenor_years
            fee_deduction[c:c + ten] = fees_total / ten
    vintages = _replacement_vintages(case, tl) + _stage_vintages(case, tl, op)
    if layers is None:
        if pack is None:
            tax_reasons.append("tax_pack_missing")
        elif capex_total is not None:
            idc = debt.idc_total
            paid = first_investment_factor(fin, tl)
            owner_assets = []
            campus = {e.name: e for e in case.extra_assets}
            for a in case.assets:
                if a.overnight_cost is None:
                    continue
                # A later stage is not in the stage-1 basis; its class still
                # resolves, and its capex depreciates as a vintage (P5).
                share = 0.0 if a.name in stages else \
                    a.overnight_cost * (1.0 + (fin.contingency_share or 0.0)) * (paid or 0.0)
                owner_assets.append(OwnerAsset(
                    a.name, a.carrier or "", share + idc * share / capex_total if capex_total else 0.0,
                    campus_kind=campus[a.name].kind if a.name in campus else None,
                    voltage_kv=campus[a.name].voltage_kv if a.name in campus else None,
                    only_plant=a.name in campus and campus[a.name].only_plant))
            bought: dict[str, tuple[int, ...]] = {}
            for i, _amount, asset in vintages:
                bought[asset] = (*bought.get(asset, ()), int(tl.years[i]))
            res = resolve_tax_layers(pack, fin, owner_assets, case.cod, purchases=bought,
                                     staged=tuple(stages))
            flags += res.flags
            if res.missing:
                tax_reasons += [f"tax_input_missing:{m}" for m in res.missing]
            layers = res.layers
    if capex_total is None:
        tax_reasons.append("capex_not_established")
    if inc_net is None or op.terminal is None and fin.terminal_value.method != "book_value":
        tax_reasons.append("operating_not_established")
    if not debt.established():
        tax_reasons.append("debt_not_established")
    if not inc.established():
        tax_reasons.append("incentives_not_established")
    terminal = op.terminal
    if case.counterfactual and fin.terminal_value.method == "multiple_of_ebitda" and \
            inc_net is not None and fin.terminal_value.value is not None:
        # The investment's own EBITDA, not the owner's total with the supply
        # bill (WP4.5 review B1).
        terminal = np.zeros(n)
        terminal[last] = fin.terminal_value.value * float(inc_net[last])
    if layers and stages:
        _refuse_dated_stage_classes(tuple(layers), stages)
    if not tax_reasons and layers:
        layers = _with_itc_classes(tuple(layers), inc.itc_assets)
        basis = capex_total + debt.idc_total - inc.grant_basis_reduction
        basis_u = capex_total - inc.grant_basis_reduction
        if inc.grant_basis_reduction:
            flags.append("grant_reduces_basis_pro_rata")
        if fin.terminal_value.method == "book_value":
            try:
                probe = compute_tax(tl, layers, ebitda=np.zeros(n), basis=basis,
                                    itc_amount=inc.itc_amount, losses="offset_other_income",
                                    vintages=vintages)
                book = probe.remaining_basis[layers[-1].name]
            except ValueError:
                book = 0.0                    # the tax runs below report the invalid basis
            terminal = np.zeros(n)
            terminal[last] = book
            flags.append(f"terminal_book_value:{layers[-1].name}")
        ebitda_inc = inc_net + terminal
        common = dict(itc_amount=inc.itc_amount, losses=fin.tax_losses, vintages=vintages,
                      write_off_remaining=True)
        grant_inc = inc.grant_taxable if inc.grant_taxable is not None else np.zeros(n)
        try:
            tax = compute_tax(tl, layers, ebitda=ebitda_inc, basis=basis, interest=debt.interest,
                              other_income=debt.reserve_interest + grant_inc,
                              other_deductions=fee_deduction, **common)
            tax_u = compute_tax(tl, layers, ebitda=ebitda_inc, basis=basis_u, other_income=grant_inc,
                                **common)
            tax_total = compute_tax(tl, layers, ebitda=ebitda_inc + cf_net, basis=basis,
                                    interest=debt.interest,
                                    other_income=debt.reserve_interest + grant_inc,
                                    other_deductions=fee_deduction, **common)
            flags += tax.flags
            if inc.itc_amount and debt.idc_total > 0:
                flags.append("itc_base_excludes_idc")
            if inc.itc_amount and any(not ly.itc_basis_reduction for ly in layers) and \
                    any(ly.itc_basis_reduction for ly in layers):
                flags.append("state_itc_basis_unreduced")
        except ValueError as e:
            # An impossible basis (e.g. reductions above a class's basis) is a
            # reason, never an exception (WP4.4 review r3-2).
            tax = tax_u = tax_total = None
            tax_reasons.append(f"tax_basis_invalid:{e}")
    elif not tax_reasons:
        tax_reasons.append("tax_layers_missing")
    if tax_reasons:
        reasons["tax"] = sorted(set(tax_reasons))

    # ── cash ──
    cash: dict[str, np.ndarray | None] = dict.fromkeys(
        ("ebitda", "equity_pre_tax", "equity_post_tax", "project_pre_tax", "project_post_tax",
         "lifecycle_post_tax", "cfads", "tax", "credits"))
    if inc_net is not None and terminal is not None and op.capex is not None and \
            inc.established():                   # a grant unresolved → no headline (review B4)
        ebitda = inc_net + terminal
        cash["ebitda"] = ebitda
        # A later stage is equity-funded growth capex (P5): in project and
        # equity cash, never in CFADS (the debt reads `op.capex` only).
        base = ebitda - op.capex - op.stage_capex - op.replacement + inc.grant
        cash["project_pre_tax"] = base
        cash["cfads"] = debt.cfads
        if debt.established():
            cash["equity_pre_tax"] = (base - debt.fees - debt.service + debt.draws
                                      + debt.reserve_interest - debt.dsra_funding)
        credits = inc.itc + inc.ptc
        cash["credits"] = credits
        if tax is not None and cash["equity_pre_tax"] is not None:
            cash["tax"] = tax.total_liability
            cash["equity_post_tax"] = cash["equity_pre_tax"] - tax.total_liability + credits
            cash["lifecycle_post_tax"] = (cash["equity_pre_tax"] + cf_net
                                          - tax_total.total_liability + credits)
        if tax_u is not None:
            cash["project_post_tax"] = base - tax_u.total_liability + credits

    # ── metrics ──
    m: dict[str, float | None] = {}
    flags_m: list[str] = []

    def rate_irr(key, series, rate, rate_name):
        s = cash[series]
        if s is None:
            m[f"{key}_irr"] = m[f"{key}_npv"] = None
            return
        v, f = irr(s)
        m[f"{key}_irr"] = v
        flags_m.extend(f"{key}:{x}" for x in f)
        # Equity pays what debt does not.
        paid = op.capex + op.stage_capex - (debt.draws if key.startswith("equity") else 0.0)
        if found := early_income_irr(s, paid, v):
            flags_m.append(early_income_flag(key, found))
        m[f"{key}_npv"] = npv(rate, s)
        if rate is None:
            flags_m.append(f"{key}_npv_not_established:{rate_name}_missing")

    rate_irr("project_post_tax", "project_post_tax", fin.wacc_nominal, "wacc_nominal")
    rate_irr("project_pre_tax", "project_pre_tax", fin.wacc_nominal, "wacc_nominal")
    rate_irr("equity_post_tax", "equity_post_tax", fin.cost_of_equity, "cost_of_equity")
    rate_irr("equity_pre_tax", "equity_pre_tax", fin.cost_of_equity, "cost_of_equity")
    if _solve and fin.terminal_value.method != "none":
        # The value without any end value always stands beside the NPV (END-VALUE-1).
        bare = dataclasses.replace(case, inputs=fin.model_copy(update={"terminal_value": TerminalValueRule()}))
        without = run_case(bare, pack, layers=layers_in, _solve=False).metrics
        for key in ("project_pre_tax_npv", "project_post_tax_npv"):
            m[f"{key}_without_end_value"] = without[key]
    m["lifecycle_npv"] = (npv(fin.cost_of_equity, cash["lifecycle_post_tax"])
                          if cash["lifecycle_post_tax"] is not None else None)
    m["payback_years"] = payback(cash["equity_post_tax"])
    if payback_sustained(cash["equity_post_tax"]) is False:
        flags_m.append("payback_not_sustained")
    m["min_dscr"], m["avg_dscr"] = _nan_stats(debt.dscr)
    m["min_dscr_senior"], m["avg_dscr_senior"] = _nan_stats(debt.dscr_senior)
    m["debt_size"] = debt.amount if debt.established() else None
    llcr = plcr = None
    if debt.established() and debt.tranches and debt.cfads is not None:
        c = tl.index(tl.cod_year)
        rates = [r for r in _tranche_rates(debt)]
        if len(debt.tranches) > 1:
            flags_m.append("cover_ratios_at_debt_weighted_rate")
        tenor = max(t.tranche.tenor_years for t in debt.tranches)
        llcr = _cover_ratio(debt.cfads, rates, c, tenor, debt.amount)
        plcr = _cover_ratio(debt.cfads, rates, c, tl.analysis_years, debt.amount)
    m["llcr"], m["plcr"] = llcr, plcr
    # LCOE (SAM's definition, generalised — WP4.5 review B2): (PV of the
    # investment's value gross of the operating costs it adds − PV of the
    # post-tax equity cash) / PV of the electricity it adds, i.e. PV of
    # everything that electricity costs (`added_energy`, E5-02). Without a
    # counterfactual it is SAM's revenue and generation exactly.
    lcoe = lcoe_r = None
    lcoe_inputs: dict = {}
    e_tot = why = None
    if (op.electricity() or case.counterfactual) and inc_net is not None and cash["equity_post_tax"] is not None and \
            fin.cost_of_equity is not None:
        e_tot, why = added_energy(case, op, cf_op, fin.cost_of_equity)
    elif not op.electricity() and not case.counterfactual:
        why = product_reason(case) or NO_ELECTRICITY
    if e_tot is not None:
        value = inc_net + added_costs(op, cf_op)
        r = fin.cost_of_equity
        k = np.arange(n)
        d = powers(1.0 + r, k)
        num = float(np.sum(value / d) - np.sum(cash["equity_post_tax"] / d))
        de = float(np.sum(e_tot / d))
        lcoe_inputs = {"energy_mwh": e_tot, "value": value}
        if why is None and case.counterfactual and num <= 0:
            why = COST_NOT_ADDED
        lcoe = num / de if de > 0 and why is None else None
        if lcoe is not None:
            if fin.price_basis == "real":
                # The cash is already constant money (GS Q6): real = nominal.
                lcoe_r = lcoe
                flags_m.append("lcoe_real_equals_nominal:real_basis")
            elif fin.inflation is None:
                flags_m.append("lcoe_real_not_established:inflation_missing")
            else:
                rr = (1.0 + r) / (1.0 + fin.inflation) - 1.0
                de_r = float(np.sum(e_tot / powers(1.0 + rr, k)))
                # The nominal path's guard: net-negative years (a storage-dominated
                # investment) can leave the real denominator at or below zero.
                if de_r > 0:
                    lcoe_r = num / de_r
                else:
                    flags_m.append("lcoe_real_not_established:no_discounted_generation")
        if case.counterfactual and why is None:
            flags_m.append("lcoe_on_incremental_value")
    if why is not None:
        flags_m.append(NOT_ESTABLISHED + why)
    m["lcoe_nominal_per_mwh"], m["lcoe_real_per_mwh"] = lcoe, lcoe_r
    # Storage LCOS (owner decision 6): None with its reasons when not
    # established; a case without storage adds no flag.
    lcos = storage_lcos(case, op, tl)
    m["lcos_nominal_per_mwh"] = lcos["lcos_nominal_per_mwh"]
    m["lcos_real_per_mwh"] = lcos["lcos_real_per_mwh"]
    flags_m += lcos["flags"]
    flags += flags_m

    gate = wacc_gate(case)
    result = FinanceResult(case=case, tl=tl, op=op, op_incremental={"net": inc_net, "counterfactual": cf_net},
                           debt=debt, incentives=inc, tax=tax, tax_unlevered=tax_u, cash=cash,
                           metrics=m, gate=gate, reasons=reasons, flags=sorted(set(flags)),
                           terminal=terminal, op_counterfactual=cf_op, lcos=lcos, lcoe_inputs=lcoe_inputs)
    sections = {"operating": "ok" if inc_net is not None and terminal is not None else "not_established",
                "debt": "ok" if debt.established() else "not_established",
                "incentives": "ok" if inc.established() else "not_established",
                "tax": "ok" if tax is not None else "not_established"}
    result.sections = sections
    if _solve:
        _npv_without_ageing(case, pack, layers, m)
    if _solve and fin.solve_ppa is not None:
        sol = solve_ppa(case, pack, layers=layers)
        result.flags = sorted(set(result.flags) | set(sol.pop("solve_ppa_flags", [])))
        m.update(sol)
    return result


#: Every name `_npv_without_ageing` writes. A reader of a stored report asks for
#: these and no others: an imported report can hold any key.
NPV_WITHOUT_AGEING = tuple(f"{k}_without_ageing" for k in (
    "project_pre_tax_npv", "project_post_tax_npv", "equity_pre_tax_npv", "equity_post_tax_npv",
    "lifecycle_npv", "project_pre_tax_npv_without_end_value", "project_post_tax_npv_without_end_value"))


def _npv_without_ageing(case: FinanceCase, pack, layers, m: dict) -> None:
    """E5-21: where the effect of ageing is not established, the NPVs of the same
    case without it, each under its own name (finance: never shown as the NPV),
    with the project's without any end value beside them (END-VALUE-1)."""
    def aged(ln: TemplateLine) -> bool:
        return ln.key.startswith("ageing_not_established:")

    if not any(aged(ln) for t in case.templates for ln in t.lines):
        return
    plain = dataclasses.replace(case, templates=tuple(
        dataclasses.replace(t, lines=tuple(ln for ln in t.lines if not aged(ln)))
        for t in case.templates))
    other = run_case(plain, pack, layers=layers, _solve=False).metrics
    m.update({f"{k}_without_ageing": v for k, v in other.items() if k.endswith("_npv")})
    if plain.inputs.terminal_value.method != "none":
        bare = dataclasses.replace(plain, inputs=plain.inputs.model_copy(
            update={"terminal_value": TerminalValueRule()}))
        without = run_case(bare, pack, layers=layers, _solve=False).metrics
        for key in ("project_pre_tax_npv", "project_post_tax_npv"):
            m[f"{key}_without_end_value_without_ageing"] = without[key]


def _basis_flags(case: FinanceCase) -> list[str]:
    """A real price basis (GS Q6, IC plan C4) states constant money: any
    non-zero escalation class, inflation or contract indexation contradicts it
    — flagged `real_basis_with_escalation:<class>` (`contract:<id>` for a
    contract's own indexation), never silently zeroed."""
    fin = case.inputs
    if fin.price_basis != "real":
        return []
    out = [f"real_basis_with_escalation:{c}" for c, v in sorted(fin.escalation.items())
           if v not in (None, 0.0)]
    if fin.inflation not in (None, 0.0):
        out.append("real_basis_with_escalation:inflation")
    for t in case.templates:
        for ln in t.lines:
            if ln.esc_class == CONTRACT_CLASS and ln.indexation not in (None, 0.0):
                out.append(f"real_basis_with_escalation:contract:{ln.contract_id or ln.key}")
    return sorted(set(out))


def _stage_vintages(case: FinanceCase, tl: Timeline, op: Operating) -> tuple:
    """(axis index, amount, asset) per later stage (P5): its capex, placed in
    service and depreciated from its own COD year on its own classes."""
    return tuple((tl.index(cod), amount, asset) for asset, cod, _year, amount in op.stage_items)


def _refuse_dated_stage_classes(layers: tuple[TaxLayer, ...], stages: tuple[str, ...]) -> None:
    """A later stage on a dated depreciation schedule is refused (P5) when the layers were
    given by the caller: only the resolver works out a schedule for the stage's own year
    (`TaxLayer.later`), so a bonus share or a declining-balance election here is the first
    build's (`staged_tax_schedule_not_supported:<asset>`)."""
    for layer in layers:
        if layer.later:
            continue
        for c in layer.depreciation:
            asset, sep, cls = c.name.rpartition(":")
            if sep and asset in stages and (c.bonus > 0 or cls.startswith("db_")):
                raise FinanceRefused(f"staged_tax_schedule_not_supported:{asset}",
                                     f"{asset} is built after the case COD on the dated "
                                     f"schedule {cls} of layer {layer.name} (P5)")


def _replacement_vintages(case: FinanceCase, tl: Timeline) -> tuple:
    """(axis index, escalated amount, asset) per replacement (plan C6), from
    the one schedule (IC S0b plan S4)."""
    r = case.inputs.escalation.get("capex") or 0.0
    return tuple((tl.index(x.year), x.amount * (1.0 + r) ** (x.year - tl.base_year), x.asset)
                 for x in schedule(case, tl) if on_axis(tl, x.year))


def _tranche_rates(debt: Debt) -> list[float]:
    """Per-year rates for cover ratios: the single tranche's, or the
    debt-weighted average per year (stated)."""
    ts = debt.tranches
    tenor = max(t.tranche.tenor_years for t in ts)
    out = []
    for m in range(tenor):
        num = den = 0.0
        for t in ts:
            rates = t.tranche.rate if isinstance(t.tranche.rate, list) else [t.tranche.rate]
            r = rates[min(m, len(rates) - 1)]
            num += r * t.amount
            den += t.amount
        out.append(num / den if den else 0.0)
    return out


# ── the WACC gate (C10) ──────────────────────────────────────────────────────

def _assets_with_other_rates(fin, lp) -> list[str]:
    """The assets the sizing annuitised at another rate than the finance inputs'."""
    if lp is None or fin.wacc_nominal is None:
        return []
    return [a for a, r in sorted(lp.asset_discount_rates.items())
            if r is not None and abs(_as_stated(r, fin, lp) - fin.wacc_nominal) > GATE_TOL]


def _in_real_money(fin) -> bool:
    """A case in real money that states no inflation: its WACC is a real rate."""
    return fin.inflation is None and fin.price_basis == "real"


def _as_stated(rate, fin, lp):
    """A rate of the sizing on the basis the case states its WACC on."""
    return (1 + rate) / (1 + lp.inflation_rate) - 1 if _in_real_money(fin) and lp.inflation_rate else rate


def rate_legs(fin, lp) -> dict[str, str | None]:
    """The sizing's rates against the finance inputs', one leg each, so two errors that cancel in the real rate
    stay visible: `ok`, `differs`, or None when a needed value is unknown. The inflation counts whether or not
    periods are discounted: it is in every annuity (REAL-RATE-1). A case in real money that states no inflation is
    compared by the real rates alone: the sizing's inflation is then in its rate."""
    wacc = fin.wacc_nominal
    known = lp is not None and wacc is not None

    def same(a, b) -> str | None:
        return None if a is None or b is None else "ok" if abs(a - b) <= GATE_TOL else "differs"

    return {
        "discount_rate": same(wacc, None if lp is None or lp.discount_rate is None else _as_stated(lp.discount_rate, fin, lp)),
        "asset_rates": None if not known else
        "differs" if _assets_with_other_rates(fin, lp) else "ok",
        "inflation": None if lp is None else "ok" if _in_real_money(fin) else same(fin.inflation, lp.inflation_rate),
        "annuity_basis": None if lp is None else
        "differs" if lp.inflation_rate and lp.annuity_rate_basis != "real" else "ok",
    }


def wacc_gate(case: FinanceCase) -> dict:
    """`wacc_vs_discount_rate_consistent` per plan C10, with each leg's state
    (`rate_legs`) and the
    bases the LP used; never feeds back into the LP."""
    fin, lp = case.inputs, case.lp_basis
    legs = rate_legs(fin, lp)
    consistent = None if any(v is None for v in legs.values()) else all(v == "ok" for v in legs.values())
    return {
        "wacc_vs_discount_rate_consistent": consistent,
        "legs": legs,
        "assets_with_other_rates": _assets_with_other_rates(fin, lp),
        "values": {"wacc_nominal": fin.wacc_nominal,
                   "lp_discount_rate": None if lp is None else lp.discount_rate,
                   "inflation": fin.inflation,
                   "lp_inflation_rate": None if lp is None else lp.inflation_rate,
                   "asset_discount_rates": {} if lp is None else dict(lp.asset_discount_rates)},
        "annuity_basis": ("the LP annualised capex at its nominal discount rate on real costs"
                          if legs["annuity_basis"] == "differs" else
                          "the LP annualised capex at the real rate of its discount rate and inflation"),
        "pv_basis": ("real (Fisher), auto_discount_periods on" if lp is not None and
                     lp.auto_discount_periods else "not used (auto_discount_periods off)"),
    }


# ── solve-for-PPA (C9) ───────────────────────────────────────────────────────

def _scaled(case: FinanceCase, keys: set[str], s: float) -> FinanceCase:
    def scale(ln: TemplateLine) -> TemplateLine:
        if ln.key in keys and ln.amount is not None:
            if ln.price_leg is not None:
                # A difference line: only its price leg scales (IPP ticket 01).
                return dataclasses.replace(
                    ln, amount=ln.amount + (s - 1.0) * ln.price_leg, price=ln.price * s,
                    battery=tuple(dataclasses.replace(b, amount=b.amount + (s - 1.0) * ln.price * b.price_qty_mwh)
                                  for b in ln.battery))
            return dataclasses.replace(ln, amount=ln.amount * s,
                                       price=None if ln.price is None else ln.price * s,
                                       battery=tuple(b.scaled(s) for b in ln.battery))
        return ln
    temps = tuple(dataclasses.replace(t, lines=tuple(scale(ln) for ln in t.lines))
                  for t in case.templates)
    return dataclasses.replace(case, templates=temps)


def solve_ppa(case: FinanceCase, pack: JurisdictionPack | None = None, *,
              layers=None) -> dict[str, float | str | None]:
    """The price of an owner-sold PPA for the target after-tax equity IRR in
    the target operating year (SAM `ppa_soln_mode=0`): `brentq` on the price
    scale of the contract's lines; the stored inputs are never mutated."""
    sp = case.inputs.solve_ppa
    out: dict[str, float | str | None] = {"solved_ppa_price": None, "solve_ppa_status": None}
    lines = [ln for t in case.templates for ln in t.lines if ln.contract_id is not None or
             ln.stream == "ppa_settlement"]
    # The market revenue a contract replaces does not move with the contract's price (E5-09).
    # Nor the ageing pairs (E5-21): they follow their line, scaled with it below.
    lines = [ln for ln in lines if ln.source not in (CONTRACT_MARKET_SOURCE, DEGRADATION_SOURCE)]
    if sp.contract_id is not None:
        lines = [ln for ln in lines if ln.contract_id == sp.contract_id]
    else:
        lines = [ln for ln in lines if ln.stream == "ppa_settlement"]
        if len({ln.contract_id for ln in lines}) > 1:
            out["solve_ppa_status"] = "solve_ppa_ambiguous_contract"
            return out
    if not lines:
        out["solve_ppa_status"] = "solve_ppa_contract_not_found"
        return out
    lines = [ln for ln in lines if not ln.inert]
    if not lines:
        out["solve_ppa_status"] = "solve_ppa_contract_not_found"
        return out
    for ln in lines:
        if ln.stream != "ppa_settlement" or ln.esc_class != CONTRACT_CLASS:
            out["solve_ppa_status"] = "solve_ppa_not_linear"
            return out
        # A difference line is owner-sold when its price leg is an inflow (its year-1
        # difference may be negative); any other line when its amount is.
        sold = ln.price_leg if ln.price_leg is not None else ln.amount
        if ln.amount is None or sold is None or sold <= 0:
            out["solve_ppa_status"] = "solve_ppa_not_owner_sold"
            return out
        if ln.changes_dispatch:
            out["solve_ppa_status"] = "solve_ppa_needs_redispatch"
            return out
        if ln.price is None:
            out["solve_ppa_status"] = "solve_ppa_price_unknown"
            return out
    keys = {ln.key for ln in lines}
    keys |= {ln.key for t in case.templates for ln in t.lines
             if ln.source == DEGRADATION_SOURCE and base_line(ln).key in keys}
    # The reported price is the earliest template's (its money year stated).
    first_t = min(case.templates, key=lambda t: t.first_year)
    ref = [ln for ln in first_t.lines if ln.key in keys and ln.price is not None]
    price0 = (ref or lines)[0].price
    out["solved_ppa_price_money_year"] = first_t.money_year or case.base_year
    tl = build_timeline(case)
    end = tl.index(tl.cod_year) + sp.target_year      # exclusive: operating years 1 … target
    if sp.target_year > tl.analysis_years:
        out["solve_ppa_flags"] = ["solve_ppa_target_year_clamped"]
        end = tl.n

    def g(s: float) -> float | None:
        """NPV at the target of the truncated equity cash, or None when the
        case is not established at that price (e.g. sculpted debt above the
        uses — WP4.5 review B3)."""
        try:
            r = run_case(_scaled(case, keys, s), pack, layers=layers, _solve=False)
        except FinanceRefused:
            return None
        eq = r.cash["equity_post_tax"]
        return None if eq is None else npv(sp.target_irr, eq[:end])

    lo, f_lo = 0.0, g(0.0)
    if f_lo is None:
        out["solve_ppa_status"] = "solve_ppa_cash_not_established"
        return out
    if f_lo > 0:
        out["solve_ppa_status"] = "solve_ppa_no_root:target_met_at_zero_price"
        return out
    hi, f_hi = 1.0, g(1.0)
    while f_hi is not None and f_hi < 0 and hi < 1e4:
        lo, f_lo = hi, f_hi
        hi *= 1.5
        f_hi = g(hi)
    if f_hi is None:
        # Shrink back towards the last established point until established.
        top = hi
        for _ in range(60):
            mid = 0.5 * (lo + top)
            v = g(mid)
            if v is None:
                top = mid
            elif v < 0:
                lo, f_lo = mid, v
            else:
                hi, f_hi = mid, v
                break
            if top - lo < 1e-9 * max(1.0, top):
                break
        if f_hi is None:
            out["solve_ppa_status"] = "solve_ppa_no_root:cash_not_established_above"
            return out
    if f_hi < 0:
        out["solve_ppa_status"] = "solve_ppa_no_root"
        return out
    s = brentq(lambda x: g(x), lo, hi, xtol=1e-12, rtol=1e-12, maxiter=200)
    solved = run_case(_scaled(case, keys, s), pack, layers=layers, _solve=False)
    v, irr_flags = irr(solved.cash["equity_post_tax"][:end])
    out["solved_equity_irr_at_target_year"] = v
    # NPV = 0 at the target is necessary, not sufficient: truncated equity cash
    # with several sign changes has several IRRs, and the engine's own (C9:
    # the root closest to 0) may be another one. Then the price does NOT give
    # the target IRR as the report states it — not established (P4 gate
    # assessor B1: S3 at 15 % / year 12 gave 71.01 at an IRR of −10.5 %).
    if v is None or abs(v - sp.target_irr) > 1e-6:
        out["solve_ppa_status"] = ("solve_ppa_irr_ambiguous:"
                                   f"{'none' if v is None else round(v, 6)}")
        out["solve_ppa_candidate_price"] = price0 * s
        out["solve_ppa_flags"] = sorted(set(out.get("solve_ppa_flags", [])) | set(irr_flags))
        return out
    out["solved_ppa_price"] = price0 * s
    out["solve_ppa_status"] = "ok"
    if irr_flags:                     # the target IS the C9 IRR, but say it is not unique
        out["solve_ppa_flags"] = sorted(set(out.get("solve_ppa_flags", [])) |
                                        {f"solve_ppa_{f}" for f in irr_flags})
    return out


__all__ = ["FinanceResult", "run_case", "solve_ppa", "rate_legs", "wacc_gate", "payback", "payback_sustained",
           "DepreciationClass"]
