"""
Operating cashflows over the finance axis (IC P4 plan WP4.1; C3–C6, C12, C14).

From a `FinanceCase`: each template line escalated from its money year (the
line's own, else its template's, else the base year) by its class (or its contract's own indexation), scaled by its asset's degradation,
stopped after its contract's tenor; capex over the construction years with
contingency and phasing; replacement capex (the one schedule,
`replacements.schedule` — IC S0b plan S4); the terminal value; EBITDA.
Every array is indexed by `Timeline.years` (index 0 = the financial-close
year). A value that cannot be established is None with a reason — never a
substituted 0 (ADR-0001).
"""
from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field

import numpy as np

from models.finance import ESCALATION_CLASSES
from services.finance.money_year import first_instalments
from services.finance.case import (
    CONTRACT_CLASS, UPFRONT_FROM_CAPITAL_COST, FinanceCase, Template, TemplateLine, cod_year_of,
    staged_assets,
)
from services.finance.replacements import (
    Replacement, TerminalTerm, on_axis, remaining_life_terms, schedule,
)
from services.finance.replacements import notes as replacement_notes
from services.finance.degradation import capacity_by_year
from services.finance.metrics import powers
from services.finance.timeline import Timeline

# The escalation class of each ledger stream (plan WP4.1). Contract streams
# use the contract's own indexation (CONTRACT_CLASS), else `ppa`.
STREAM_CLASS: dict[str, str] = {
    "energy_import": "tariff", "network_capacity": "tariff", "network_energy": "tariff",
    "demand_charge": "tariff", "retail_fixed": "tariff", "certificates": "tariff",
    "tax": "tariff",                       # levies (P3 pin: deductible opex)
    "energy_export": "export", "ancillary": "export",
    # The wholesale import (IPP ticket 07) moves with the market, as the export does.
    "energy_wholesale": "export",
    "ppa_settlement": CONTRACT_CLASS, "cfd_settlement": CONTRACT_CLASS, "lease": CONTRACT_CLASS,
    "eaas_fee": CONTRACT_CLASS, "dr_availability": CONTRACT_CLASS, "dr_activation": CONTRACT_CLASS,
    "fom": "opex", "vom": "opex", "other": "opex",
    "fuel": "fuel", "lost_production": "fuel", "capex": "capex",
}
# The business-case line streams (spec §3, G-C1): one row per line category, after the
# ledger's own rows and never changing one (BC 05 plan C8). `models.business_case.
# CATEGORY_STREAM` maps the categories to them and a test pins the two equal. They are
# literals because no engine module imports the business case (BC 04 guard).
BC_STREAM_CLASS: dict[str, str] = {
    "product_revenue": CONTRACT_CLASS, "byproduct_revenue": CONTRACT_CLASS,
    "service_revenue": CONTRACT_CLASS, "lease_revenue": CONTRACT_CLASS,
    "capacity_revenue": CONTRACT_CLASS, "tariff_revenue": CONTRACT_CLASS,
    "power_passthrough": CONTRACT_CLASS, "premium_revenue": CONTRACT_CLASS,
    "other_revenue": CONTRACT_CLASS,
    **{f"bc_{c}": "opex" for c in ("staff", "maintenance", "insurance", "property_tax",
                                   "feedstock", "consumables", "network", "land", "sga",
                                   "other")},
}
if set(BC_STREAM_CLASS) & set(STREAM_CLASS):
    raise RuntimeError("a business-case stream reuses a ledger row")
STREAM_CLASS.update(BC_STREAM_CLASS)


#: The escalation class of a difference line's reference leg (`TemplateLine.price_qty_mwh`):
#: the market price it offsets, as the export revenue (IPP ticket 01; gatekeeper).
REFERENCE_CLASS = "export"


def esc_class_for(stream: str) -> str:
    """The escalation class of a ledger stream (`STREAM_CLASS`); `incentive`
    and `debt_service` are finance-side and have none (ValueError)."""
    try:
        return STREAM_CLASS[stream]
    except KeyError:
        raise ValueError(f"no escalation class for stream {stream!r}") from None


@dataclass
class Operating:
    tl: Timeline
    lines: dict[str, np.ndarray | None]
    line_meta: dict[str, TemplateLine]
    revenue: np.ndarray | None
    costs: np.ndarray | None
    ebitda: np.ndarray | None                  # operating revenue − costs + terminal value
    capex: np.ndarray | None                   # initial capex (construction years; or y0)
    replacement: np.ndarray                    # replacement capex (escalated)
    terminal: np.ndarray | None
    energy_mwh: dict[str, np.ndarray | None]   # per asset, degraded (None = not established)
    status: dict[str, str] = field(default_factory=dict)
    reasons: dict[str, list[str]] = field(default_factory=dict)
    flags: list[str] = field(default_factory=list)
    # Each replacement the cash booked, with its escalated amount (IC S0b plan
    # S4, S9: the report's per-part lines).
    replacement_items: tuple[tuple[Replacement, float], ...] = ()
    # The `remaining_life_annuity` terms (IC S0b plan S6; empty otherwise).
    terminal_terms: tuple[TerminalTerm, ...] = ()
    # Later stages' capex (P5): paid `stage_capex_lead_years` before each
    # stage's COD, escalated by `capex` from the base year, with contingency;
    # equity-funded, so it is NOT in `capex` (what debt and the stage-1 tax
    # basis read). Zeros without a later stage.
    stage_capex: np.ndarray | None = None
    # (asset, COD year, capex year, amount) per later-stage asset.
    stage_items: tuple[tuple[str, int, int, float], ...] = ()
    # A difference line's (price leg, reference leg) per year, degraded, summing to its
    # line (`_two_legs`): only for the revenue-by-stream reader (IPP ticket 05).
    legs: dict[str, tuple[np.ndarray, np.ndarray]] = field(default_factory=dict)
    # The lines a battery's wear reaches, before it (E5-23): the storage LCOS fades them in full.
    unfaded: dict[str, np.ndarray] = field(default_factory=dict)
    # `Template.electricity_mwh` per year, degraded; None when no template states it.
    electricity_mwh: dict[str, np.ndarray | None] | None = None

    def electricity(self) -> dict[str, np.ndarray | None]:
        """The electricity per unit the LCOE counts (E5-02): a hand case's `energy_mwh`."""
        return self.energy_mwh if self.electricity_mwh is None else self.electricity_mwh

    def established(self, section: str) -> bool:
        return self.status.get(section) == "ok"


def _templates_by_year(case: FinanceCase, tl: Timeline) -> list[Template | None]:
    """The template in force per axis year (plan C3): the latest whose first
    year is ≤ y; years before the first template use the first."""
    ts = sorted(case.templates, key=lambda t: t.first_year)
    out: list[Template | None] = []
    for y in tl.years:
        cur = ts[0]
        for t in ts:
            if t.first_year <= y:
                cur = t
        out.append(cur)
    return out


def degradation_factor(spec, k: np.ndarray) -> np.ndarray:
    """The generation factor per operating year k (k = 0: not operating → 0).
    A constant rate d: (1 − d)^(k − 1) (SAM, verified). A list: annual STEPS —
    entry j is the loss from operating year j+1 to j+2, compounded, the last
    entry repeating (so year 1 is 1.0). This is not SAM's schedule semantics
    (SAM's list is a cumulative loss vs nameplate incl. year 1); stated in the
    `FinanceInputs.degradation_by_asset` docs (WP4.1 review #8)."""
    k = np.asarray(k, dtype=int)
    out = np.zeros(len(k))
    if isinstance(spec, list):
        steps = np.array(spec, dtype=float)
        kmax = int(k.max()) if len(k) else 0
        cum = [1.0]
        for m in range(1, max(kmax, 1)):
            cum.append(cum[-1] * (1.0 - steps[min(m - 1, len(steps) - 1)]))
        for i, kk in enumerate(k):
            if kk > 0:
                out[i] = cum[kk - 1]
        return out
    d = float(spec)
    return np.where(k > 0, powers(1.0 - d, np.maximum(k - 1, 0)), 0.0)


def _two_legs(ln: TemplateLine, r: float, r_ref: float | None, dy: int, dy_ref: int
              ) -> tuple[float, float]:
    """A difference line's two legs escalated `dy` years from its money year, before
    degradation: the price leg (price × volume) at the contract's rate `r`, the
    reference leg (the rest of the amount, −ref × volume) at the market's `r_ref`
    (REFERENCE_CLASS) for `dy_ref` years: a market price is in base-year money in every
    template, as the export price is, while a contract's price is indexed to its template's. The cash is their sum; the revenue-by-stream reader shows them
    apart (IPP tickets 01, 05)."""
    leg_p = ln.price_leg
    leg_r = ln.amount - leg_p
    return leg_p * (1.0 + r) ** dy, leg_r * (1.0 + (r_ref or 0.0)) ** dy_ref


def build_operating(case: FinanceCase, tl: Timeline) -> Operating:
    """Operating cash, capex, replacement, terminal value and EBITDA over the
    axis (plan WP4.1). Unknown inputs make their section not established with
    the reason (plan C12); flags carry disclosures (`contract_ends:<id>:<year>`)."""
    fin = case.inputs
    years = tl.years
    op = tl.operating_mask()
    reasons: dict[str, list[str]] = {"operating": [], "capex": [], "terminal": []}
    flags: list[str] = []
    lines: dict[str, np.ndarray | None] = {}
    meta: dict[str, TemplateLine] = {}
    legs: dict[str, tuple[np.ndarray, np.ndarray]] = {}
    energy: dict[str, np.ndarray | None] = {}
    by_year = _templates_by_year(case, tl)
    line_by_year = [({ln.key: ln for ln in t.lines} if t is not None else {}) for t in by_year]
    money_year = [(t.money_year if t.money_year is not None else case.base_year) for t in by_year]
    deg_cache: dict[str | None, np.ndarray | None] = {None: np.where(op, 1.0, 0.0)}

    storages = {name for t in case.templates for name in t.storage}

    def degr(asset: str | None) -> np.ndarray | None:
        if asset not in deg_cache and asset in storages:
            # No rate and no curve: nothing says that it fades, so it does not.
            fade = capacity_by_year(case, tl, asset)
            deg_cache[asset] = deg_cache[None] if fade is None else fade
        if asset not in deg_cache:
            spec = fin.degradation_by_asset.get(asset)
            # Operating year k from the asset's own COD (P5: a later stage is
            # new in its COD year).
            cod = cod_year_of(case, asset, tl.cod_year)
            k_asset = np.where(years >= cod, years - cod + 1, 0)
            deg_cache[asset] = None if spec is None else degradation_factor(spec, k_asset)
        return deg_cache[asset]

    def rate_of(line: TemplateLine) -> tuple[float | None, str]:
        if line.esc_class == CONTRACT_CLASS:
            if line.indexation is not None:
                return line.indexation, "contract"
            return fin.escalation.get("ppa"), "ppa"
        if line.esc_class not in ESCALATION_CLASSES:
            raise ValueError(f"unknown escalation class {line.esc_class!r}")
        return fin.escalation.get(line.esc_class), line.esc_class

    keys: dict[str, TemplateLine] = {}
    for t in case.templates:
        for ln in t.lines:
            keys.setdefault(ln.key, ln)
    # The years a line's contract runs, (first, last), and per contract over its lines: it ends
    # with its longest (review r2 #3).
    runs = {key: (ln.start_year or tl.cod_year, (ln.start_year or tl.cod_year) + ln.tenor_years - 1)
            for key, ln in keys.items() if ln.tenor_years is not None}
    contracts: dict[str, tuple[int, int]] = {}
    for key, (first_y, last_y) in runs.items():
        cid = keys[key].contract_id or key
        a, b = contracts.get(cid, (first_y, last_y))
        contracts[cid] = (min(a, first_y), max(b, last_y))
    paying: dict[str, int] = {}                     # each contract's first paid year
    # E5-23: what the batteries bring in each year with no wear, and what the wear takes off each line.
    brings = np.zeros(tl.n)
    lost: list[tuple[str, int, float, float]] = []
    for key, first in keys.items():
        arr = np.zeros(tl.n)
        ok = True
        for i, y in enumerate(years):
            if not op[i]:
                continue
            ln = line_by_year[i].get(key)
            if ln is None or ln.inert:
                continue
            if ln.source == "extra_asset_fom" and y < cod_year_of(case, ln.source_id, tl.cod_year):
                continue        # a later extra's fixed O&M starts in its COD year (P5; campus-IC 04)
            if ln.tenor_years is not None:
                if not runs[key][0] <= y <= runs[key][1]:
                    continue
                cid = ln.contract_id or key
                paying[cid] = min(paying.get(cid, int(y)), int(y))
            if ln.amount is None:
                reasons["operating"].append(f"line_not_established:{key}")
                ok = False
                break
            r, rclass = rate_of(ln)
            if r is None:
                reasons["operating"].append(f"escalation_missing:{rclass}:{key}")
                ok = False
                break
            f_deg = degr(ln.degrades_with)
            if f_deg is None:
                reasons["operating"].append(f"degradation_missing:{ln.degrades_with}")
                ok = False
                break
            my = ln.money_year if ln.money_year is not None else money_year[i]
            leg_p = ln.price_leg
            r_ref = fin.escalation.get(REFERENCE_CLASS)
            if leg_p is not None and r_ref is None and ln.amount - leg_p != 0.0:
                reasons["operating"].append(f"escalation_missing:{REFERENCE_CLASS}:{key}")
                ok = False
                break

            def grown(part) -> tuple[float, float] | None:
                """(price leg, the rest) of the line, or of a battery's part of it, in year `y`."""
                if ln.amount_by_year:
                    v = dict(part.amount_by_year).get(int(y))
                    return None if v is None else (0.0, v)
                if leg_p is not None:
                    # Two legs in one line: the price leg at the contract's rate, the
                    # reference leg at the market's (REFERENCE_CLASS).
                    whole = dataclasses.replace(ln, amount=part.amount, price_qty_mwh=part.price_qty_mwh)
                    return _two_legs(whole, r, r_ref, int(y) - my, int(y) - case.base_year)
                return 0.0, part.amount * (1.0 + r) ** (int(y) - my)

            got = grown(ln)
            if got is None:
                reasons["operating"].append(f"year_not_priced:{key}:{int(y)}")
                ok = False
                break
            f_year = f_deg[i] * (dict(ln.year_weight).get(int(y), 0.0) if ln.year_weight else 1.0)
            arr[i] = sum(got) * f_year
            if leg_p is not None:
                pl, rl = legs.setdefault(key, (np.zeros(tl.n), np.zeros(tl.n)))
                pl[i], rl[i] = got[0] * f_year, got[1] * f_year
            for part in ln.battery:
                p_leg, rest = (v * f_deg[i] for v in grown(part) or (0.0, 0.0))
                brings[i] += p_leg + rest
                gone = degr(part.asset)[i] - 1.0
                lost.append((key, i, p_leg * gone, rest * gone))
        lines[key] = arr if ok else None
        meta[key] = first
    unfaded = {key: lines[key] for key, *_ in lost if lines.get(key) is not None}
    lines.update({key: arr.copy() for key, arr in unfaded.items()})
    # A year in which the batteries' whole contribution is a loss: a smaller battery would lose less,
    # so an owner would stop those cycles, and the wear must not raise the value. Nothing fades.
    losing = brings < -1e-6
    worn = False
    for key, i, p_leg, rest in lost:
        if losing[i] or lines.get(key) is None:
            worn = worn or p_leg != 0.0 or rest != 0.0
            continue
        lines[key][i] += p_leg + rest
        if key in legs:
            legs[key][0][i] += p_leg
            legs[key][1][i] += rest
    if losing.any() and worn:
        flags.append(f"battery_fade_losing_years:{'+'.join(str(int(y)) for y in years[losing])}")
    horizon = tl.cod_year + tl.analysis_years - 1
    for cid, (_first_y, last_y) in sorted(contracts.items()):
        if cid not in paying:
            flags.append(f"contract_never_paid:{cid}")
            continue
        flags.append(f"contract_paid:{cid}:{paying[cid]}:{min(last_y, horizon)}")
        if last_y < horizon:
            flags.append(f"contract_ends:{cid}:{last_y}")
        elif last_y > horizon:
            flags.append(f"contract_cut_by_horizon:{cid}:{horizon}")
    flags.extend(f"asset_lifetime_unknown:{a.name}" for a in case.assets
                 if a.lifetime_years is None)
    # Generation per asset (degraded) — the PTC and LCOE read it. An asset
    # without a degradation entry is not established (plan C5, C12).
    assets_e = sorted({a for t in case.templates for a in t.energy_mwh})
    for a in assets_e:
        f = degr(a)
        if f is None:
            energy[a] = None
            reasons["operating"].append(f"degradation_missing:{a}")
            continue
        arr = np.zeros(tl.n)
        for i in range(tl.n):
            t = by_year[i]
            if op[i] and t is not None:
                arr[i] = t.energy_mwh.get(a, 0.0) * f[i]
        energy[a] = arr
    electricity: dict[str, np.ndarray | None] | None = None
    if any(t.electricity_mwh is not None for t in case.templates):
        electricity = {}
        for u in sorted({u for t in case.templates for u in t.electricity_mwh or {}}):
            f = degr(u)
            if f is None:           # a Link: its output is read as stated, a Generator is refused above
                f = np.where(years >= cod_year_of(case, u, tl.cod_year), 1.0, 0.0)
            per_year = [(t.electricity_mwh or {}).get(u, 0.0) if op[i] and t is not None else 0.0
                        for i, t in enumerate(by_year)]
            electricity[u] = None if None in per_year else np.array(per_year) * f
    reasons["operating"] = sorted(set(reasons["operating"]))

    if reasons["operating"]:
        revenue = costs = None
    else:
        vals = [v for v in lines.values() if v is not None]
        revenue = np.sum([np.clip(v, 0, None) for v in vals], axis=0) if vals else np.zeros(tl.n)
        costs = np.sum([np.clip(-v, 0, None) for v in vals], axis=0) if vals else np.zeros(tl.n)

    # Capex (plan C6). A later stage (P5) is paid on its own, below.
    capex: np.ndarray | None = np.zeros(tl.n)
    stages = set(staged_assets(case, tl.cod_year))
    total = 0.0
    for a in case.assets:
        if a.overnight_cost is None:
            reasons["capex"].append(f"overnight_cost_missing:{a.name}")
            if f"{UPFRONT_FROM_CAPITAL_COST}:{a.name}" in case.flags:    # IC S0b S1
                reasons["capex"].append(f"{UPFRONT_FROM_CAPITAL_COST}:{a.name}")
        elif a.name not in stages:
            total += a.overnight_cost
    if fin.contingency_share is None:
        reasons["capex"].append("contingency_share_missing")
    r_capex = fin.escalation.get("capex")
    instalments = first_instalments(fin, tl)
    if r_capex is None and (stages or total and any(v is None for _y, v in instalments)):
        reasons["capex"].append("escalation_missing:capex")
    stage_capex = np.zeros(tl.n)
    stage_items: list[tuple[str, int, int, float]] = []
    if reasons["capex"]:
        capex = None
    else:
        total *= 1.0 + fin.contingency_share
        if total:
            for y, paid in instalments:
                capex[tl.index(y)] += total * paid
        # Each later stage: its overnight cost with contingency, escalated by
        # `capex` from the base year to its capex year, `stage_capex_lead_years`
        # before its COD (the timeline refuses a year before financial close).
        for a in case.assets:
            if a.name not in stages:
                continue
            cod = cod_year_of(case, a.name, tl.cod_year)
            year = cod - fin.stage_capex_lead_years
            v = a.overnight_cost * (1.0 + fin.contingency_share) * \
                (1.0 + r_capex) ** (year - tl.base_year)
            stage_capex[tl.index(year)] += v
            stage_items.append((a.name, cod, year, v))
        if stage_items:
            flags.append("staged_capex_equity_funded")
    # Replacements: the one schedule (IC S0b plan S4), escalated by `capex`
    # from the base year, no contingency, on the operating axis.
    replacement = np.zeros(tl.n)
    items: list[tuple[Replacement, float]] = []
    for x in schedule(case, tl):
        if not on_axis(tl, x.year):
            reasons["capex"].append(f"replacement_outside_axis:{x.asset}:{x.year}")
            continue
        if r_capex is None:
            reasons["capex"].append("escalation_missing:capex")
            continue
        v = x.amount * (1.0 + r_capex) ** (x.year - tl.base_year)
        replacement[tl.index(x.year)] += v
        items.append((x, v))
    sched_reasons, sched_flags = replacement_notes(case, tl)
    reasons["capex"] += sched_reasons
    flags += sched_flags
    if any(r.startswith(("replacement_outside_axis", "escalation_missing", "part_lifetime_missing"))
           for r in reasons["capex"]):
        capex = None
    reasons["capex"] = sorted(set(reasons["capex"]))

    # Terminal value at the last operating year (plan WP4.1; SAM salvage =
    # `fixed`, not escalated, inside EBITDA and taxed; `remaining_life_annuity`
    # the same place and treatment — IC S0b plan S6).
    terminal: np.ndarray | None = np.zeros(tl.n)
    terminal_terms: tuple[TerminalTerm, ...] = ()
    tv = fin.terminal_value
    last = tl.n - 1
    if tv.method == "fixed":
        if tv.value is None:
            reasons["terminal"].append("terminal_value_missing")
            terminal = None
        else:
            terminal[last] = tv.value
    elif tv.method == "multiple_of_ebitda":
        if tv.value is None or revenue is None:
            reasons["terminal"].append("terminal_value_missing" if tv.value is None
                                       else "terminal_needs_operating")
            terminal = None
        else:
            terminal[last] = tv.value * float(revenue[last] - costs[last])
    elif tv.method == "book_value":
        # The remaining tax basis: filled by the tax engine (WP4.3a).
        terminal = None
        reasons["terminal"].append("book_value_needs_tax_basis")
    elif tv.method == "remaining_life_annuity":
        # Each part's purchase alive at the horizon on an annuity at the LP's stated rate (IC S0b
        # plan S6, D10: GS's salvage), placed and taxed as `fixed`.
        terminal_terms, tv_reasons = remaining_life_terms(case, tl)
        if tv_reasons:
            reasons["terminal"] += ["terminal_value_missing", *tv_reasons]
            terminal = None
        else:
            terminal[last] = sum(t.value for t in terminal_terms)

    ebitda = None
    if revenue is not None and terminal is not None:
        ebitda = revenue - costs + terminal
    status = {s: ("ok" if not reasons[s] else "not_established") for s in reasons}
    return Operating(tl=tl, lines=lines, line_meta=meta, revenue=revenue, costs=costs,
                     ebitda=ebitda, capex=capex, replacement=replacement, terminal=terminal,
                     energy_mwh=energy, status=status, reasons=reasons, flags=flags,
                     replacement_items=tuple(items), terminal_terms=terminal_terms,
                     stage_capex=stage_capex, stage_items=tuple(stage_items),
                     legs={k: v for k, v in legs.items() if lines.get(k) is not None},
                     electricity_mwh=electricity, unfaded=unfaded)
