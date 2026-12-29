"""
One lifecycle-cost definition for the study chain (DC chain 44).

Planning, mix comparison, dispatch modes, scenarios and the report each used
to total cost with their own term set: `cost_totals.horizon_system_cost` sums
PyPSA's capital and operational expenditure, the finance engine's NPV and LCOE
are financing metrics on owner cash, and the storage LCOS has its own
numerator. This module is the one place that says what a lifecycle cost is,
so every caller gets the same split and the same total.

    lifecycle cost = Σ over technology, year and term of
                     amount × discount factor

Terms (`TERMS`):

* ``capex`` — annualised CAPEX: each investment's overnight cost times the
  capital recovery factor at the study's rate over its life
  (`replacements.annuity`, the LP's annuity), booked in every year of service
  inside the horizon. Years past the horizon are not counted, so an asset
  whose life outruns the study carries only the share it serves.
* ``fixed_opex`` — fixed O&M, per year whether the plant runs or not.
* ``variable_opex`` — O&M per MWh, and purchased energy (never in ``fuel``).
* ``fuel`` — fuel and feedstock, excluding purchased electricity.
* ``replacement`` — replacement purchases, annualised over the replaced
  part's life from the year bought, as ``capex`` is: an investment's annuity
  ends with its life, so a re-buy is counted once, never as both a lump and
  a continued annuity.
* ``unserved_energy`` — the cost of unserved energy, where the study prices
  it; `LifecycleCost.unserved_energy_basis` says on what basis (VOLL on the
  network, the lost product's value in a finance case).

Discounting follows `services.finance.metrics.npv` (SAM's convention, used by
the finance engine): end-of-year, the base year undiscounted,
``(1 + r) ** -(year - base_year)``. A rate of 0 is the plain sum. The
discount rate, its basis (nominal or real, which must be the cash's basis),
the base year and the currency year are inputs, and `LifecycleCost.to_dict`
shows them beside the figures with whose cost it is and what it excludes.

The total is the exact sum (`math.fsum`) of the per-term present values, and
each term's value the exact sum of its rows, by construction: a caller cannot
get a total that its split does not explain. A term the caller cannot
separate is `unavailable` with its reason (shown as None, never as 0).

Adapters (`from_network`, `from_finance_result`) turn a solved network or a
finance result into `CostItem`s and `Investment`s; the arithmetic stays here.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from services.finance.replacements import annuity

CAPEX = "capex"
FIXED_OPEX = "fixed_opex"
VARIABLE_OPEX = "variable_opex"
FUEL = "fuel"
REPLACEMENT = "replacement"
UNSERVED_ENERGY = "unserved_energy"

TERMS: tuple[str, ...] = (
    CAPEX,
    FIXED_OPEX,
    VARIABLE_OPEX,
    FUEL,
    REPLACEMENT,
    UNSERVED_ENERGY,
)

#: The Guided four-line split: each line and the terms it sums. Every term is
#: in exactly one line, so the four lines add up to the total.
GUIDED_LINES: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("capital", "Capital (annualised CAPEX and replacements)", (CAPEX, REPLACEMENT)),
    (
        "operation",
        "Operation and maintenance (incl. purchased electricity)",
        (FIXED_OPEX, VARIABLE_OPEX),
    ),
    ("fuel", "Fuel (excl. purchased electricity)", (FUEL,)),
    ("unserved_energy", "Unserved energy", (UNSERVED_ENERGY,)),
)

BASES = ("nominal", "real")

#: The flag a network carrier shared by a VOLL slack and a real generator
#: carries (`cost_totals.horizon_cost_cells`): its unserved energy is not
#: separated from its operation.
UNSERVED_NOT_SEPARATED = "unserved_energy_not_separated"


class LifecycleCostRefused(ValueError):
    """The inputs cannot give a lifecycle cost; the message names what is
    missing (never a silent zero)."""


@dataclass(frozen=True)
class CostItem:
    """A cost of one technology in one term: ``amount`` per year, in the
    currency year's money, for ``years`` consecutive years from ``year``
    (``years`` > 1 is a multi-year investment period, each year paying
    ``amount``). Positive is a cost."""

    technology: str
    year: int
    term: str
    amount: float
    years: float = 1.0

    def __post_init__(self) -> None:
        if self.term not in TERMS:
            raise ValueError(
                f"unknown lifecycle-cost term {self.term}; one of {', '.join(TERMS)}"
            )
        if not math.isfinite(self.amount):
            raise ValueError(
                f"{self.technology} {self.term} {self.year}: amount "
                f"{self.amount} is not a finite number"
            )
        if not (math.isfinite(self.years) and self.years > 0):
            raise ValueError(
                f"{self.technology} {self.term} {self.year}: years must be > 0, "
                f"not {self.years}"
            )


@dataclass(frozen=True)
class Investment:
    """An overnight purchase first in service in ``first_year`` with a
    ``life`` in years (``math.inf``: never replaced); `lifecycle_cost`
    annualises it into ``term`` rows (``capex``, or ``replacement`` for a
    re-buy)."""

    technology: str
    first_year: int
    overnight: float
    life: float
    term: str = CAPEX

    def __post_init__(self) -> None:
        if self.term not in (CAPEX, REPLACEMENT):
            raise ValueError(
                f"{self.technology}: an investment is capex or replacement, not {self.term}"
            )
        if not math.isfinite(self.overnight):
            raise ValueError(
                f"{self.technology}: overnight cost {self.overnight} is not finite"
            )
        if not (self.life > 0):
            raise ValueError(
                f"{self.technology}: life must be > 0 years, not {self.life}"
            )


@dataclass(frozen=True)
class CostRow:
    """One Expert row: a technology's term in one year (or period), its
    undiscounted amount over the row's years and its present value."""

    technology: str
    year: int
    term: str
    amount: float
    years: float
    present_value: float


@dataclass(frozen=True)
class LifecycleCost:
    discount_rate: float
    rate_basis: str
    base_year: int
    currency_year: int | None
    horizon_years: int | None
    rows: tuple[CostRow, ...]
    by_term: dict[str, float]
    total: float
    scope: str
    excludes: tuple[str, ...]
    unavailable: dict[str, str] = field(default_factory=dict)
    unserved_energy_basis: str | None = None
    energy_mwh_pv: float | None = None
    flags: tuple[str, ...] = field(default_factory=tuple)
    #: Each cycling battery's degradation (DC chain 45,
    #: `finance.degradation.BessDegradation.to_dict`): the parameters and
    #: their source, cycles, depth of discharge and fade by year, and the
    #: replacement year it sets; empty without one.
    degradation: tuple[dict[str, Any], ...] = field(default_factory=tuple)

    def degradation_guided(self) -> list[str]:
        """The Guided line per battery: the year it is replaced, or that it
        is not inside the horizon."""
        end = (
            None if self.horizon_years is None else self.base_year + self.horizon_years
        )
        out = []
        for d in self.degradation:
            y = d["first_replacement_year"]
            past = y is None or (end is not None and y >= end)
            if d.get("not_scheduled") == "sunk":
                out.append(
                    f"{d['asset']}: existing battery does not reach end of life "
                    "within the study"
                    if past
                    else f"{d['asset']}: end of life in year {y}; re-buy not costed "
                    "(existing battery at zero cost)"
                )
            elif not d.get("scheduled", True):
                out.append(
                    f"{d['asset']}: battery reaches end of life in year {y}, not "
                    "scheduled (the stated replacement entries govern)"
                )
            elif past:
                out.append(f"{d['asset']}: battery not replaced within the study")
            else:
                out.append(f"{d['asset']}: battery replaced in year {y}")
        return out

    @property
    def levelised_per_mwh(self) -> float | None:
        """Total over the discounted energy; None without energy or at ≤ 0."""
        if self.energy_mwh_pv is None or self.energy_mwh_pv <= 0:
            return None
        return self.total / self.energy_mwh_pv

    @property
    def presentation(self) -> str:
        if self.discount_rate == 0:
            return "undiscounted sum over the plan"
        return (
            f"present value over the plan at {self.discount_rate:.4%} "
            f"({self.rate_basis}) from {self.base_year}"
        )

    def term_value(self, term: str) -> float | None:
        """A term's present value; None when the caller could not separate it."""
        return None if term in self.unavailable else self.by_term[term]

    def guided(self) -> list[dict[str, Any]]:
        """The Guided split: total cost in four lines (`GUIDED_LINES`). A
        line whose terms are all unavailable reads None with the reason."""
        out = []
        for key, label, terms in GUIDED_LINES:
            gone = [t for t in terms if t in self.unavailable]
            line: dict[str, Any] = {"key": key, "label": label}
            if len(gone) == len(terms):
                line["value"] = None
                line["reason"] = "; ".join(self.unavailable[t] for t in gone)
            else:
                line["value"] = math.fsum(self.by_term[t] for t in terms)
                if gone:
                    line["excludes"] = {t: self.unavailable[t] for t in gone}
            out.append(line)
        return out

    def by_technology(self) -> dict[str, dict[str, float]]:
        """Present value per technology and term (Expert)."""
        out: dict[str, dict[str, list[float]]] = {}
        for r in self.rows:
            out.setdefault(r.technology, {t: [] for t in TERMS})[r.term].append(
                r.present_value
            )
        return {
            tech: {t: math.fsum(v) for t, v in terms.items()}
            for tech, terms in out.items()
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "scope": self.scope,
            "presentation": self.presentation,
            "discount_rate": self.discount_rate,
            "rate_basis": self.rate_basis,
            "base_year": self.base_year,
            "currency_year": self.currency_year,
            "horizon_years": self.horizon_years,
            "total": self.total,
            "excludes": list(self.excludes),
            "by_term": {t: self.term_value(t) for t in TERMS},
            "unavailable": dict(self.unavailable),
            "unserved_energy_basis": self.unserved_energy_basis,
            "guided": self.guided(),
            "by_technology": self.by_technology(),
            "rows": [r.__dict__.copy() for r in self.rows],
            "energy_mwh_pv": self.energy_mwh_pv,
            "levelised_per_mwh": self.levelised_per_mwh,
            "flags": list(self.flags),
            "degradation": {
                "guided": self.degradation_guided(),
                "expert": [dict(d) for d in self.degradation],
                "disclosed_as_ignored": sorted(
                    {s for d in self.degradation for s in d.get("ignored", ())}
                ),
            },
        }


def discount_factor(rate: float, year: int, base_year: int) -> float:
    """``(1 + rate) ** -(year - base_year)``: end-of-year, base year undiscounted."""
    return (1.0 + rate) ** -(year - base_year)


def _period_factor(rate: float, year: int, base_year: int, years: float) -> float:
    """Σ of the discount factors of ``years`` consecutive years from ``year``:
    ``years`` at a rate of 0, else the geometric series (fractional years
    follow the same closed form)."""
    if rate == 0:
        return float(years)
    v = 1.0 / (1.0 + rate)
    return discount_factor(rate, year, base_year) * (1.0 - v**years) / (1.0 - v)


def _annualised(
    inv: Investment, r: float, base_year: int, end: int | None
) -> list[CostRow]:
    """The investment's annuity rows: one per year of service from
    ``first_year`` until its life ends (a last fractional year pays its
    share) or the horizon does. Years before ``base_year`` are not counted."""
    if end is None and not math.isfinite(inv.life):
        raise ValueError(f"{inv.technology}: an infinite life needs a horizon")
    per_year = inv.overnight * annuity(r, inv.life)
    rows = []
    k = 0
    while k < inv.life:
        y = inv.first_year + k
        if end is not None and y >= end:
            break
        share = min(1.0, inv.life - k)
        if y >= base_year:
            rows.append(
                CostRow(
                    inv.technology,
                    y,
                    inv.term,
                    per_year * share,
                    share,
                    per_year * share * discount_factor(r, y, base_year),
                )
            )
        k += 1
    return rows


def lifecycle_cost(
    items: Iterable[CostItem] = (),
    investments: Iterable[Investment] = (),
    *,
    discount_rate: float,
    base_year: int,
    currency_year: int | None,
    cash_basis: str = "real",
    rate_basis: str = "real",
    horizon_years: int | None = None,
    energy_mwh: Mapping[int, float] | None = None,
    scope: str = "whole system",
    excludes: Iterable[str] = (),
    unavailable: Mapping[str, str] | None = None,
    unserved_energy_basis: str | None = None,
    flags: Iterable[str] = (),
    degradation: Iterable[Mapping[str, Any]] = (),
) -> LifecycleCost:
    """The lifecycle cost of ``items`` and ``investments`` at ``discount_rate``
    from ``base_year``, in ``currency_year`` money.

    ``cash_basis`` is the money the amounts are in and ``rate_basis`` the
    rate's: a nominal rate on real cash, or the reverse, is refused (a rate
    of 0 is the same on both). ``horizon_years`` bounds the annualised
    investments (years ``base_year`` to ``base_year + horizon_years - 1``);
    None counts each investment's whole (finite) life. ``energy_mwh``
    (year → MWh served) gives the levelised cost. ``unavailable`` names the
    terms the caller cannot separate (term → reason); they must carry no rows.
    Cost items are taken as given: the caller states them inside its horizon."""
    if not (
        isinstance(discount_rate, (int, float))
        and math.isfinite(discount_rate)
        and discount_rate > -1.0
    ):
        raise ValueError(
            f"discount_rate must be a finite number above -100 %, not {discount_rate}"
        )
    if cash_basis not in BASES or rate_basis not in BASES:
        raise ValueError(
            f"cash and rate bases are one of {' or '.join(BASES)}, not {cash_basis} / {rate_basis}"
        )
    if cash_basis != rate_basis and discount_rate != 0:
        raise LifecycleCostRefused(
            f"a {rate_basis} discount rate on {cash_basis} cash is refused: "
            "discount nominal cash at a nominal rate and real cash at a real one"
        )
    if horizon_years is not None and horizon_years <= 0:
        raise ValueError(f"horizon_years must be > 0, not {horizon_years}")
    unavailable = dict(unavailable or {})
    if set(unavailable) - set(TERMS):
        raise ValueError(
            f"unknown unavailable term(s) {sorted(set(unavailable) - set(TERMS))}"
        )
    r = float(discount_rate)
    rows: list[CostRow] = []
    for it in items:
        rows.append(
            CostRow(
                it.technology,
                it.year,
                it.term,
                it.amount * it.years,
                it.years,
                it.amount * _period_factor(r, it.year, base_year, it.years),
            )
        )
    end = base_year + horizon_years if horizon_years is not None else None
    for inv in investments:
        rows += _annualised(inv, r, base_year, end)
    clash = sorted({row.term for row in rows if row.term in unavailable})
    if clash:
        raise ValueError(f"term(s) {clash} are both unavailable and carry rows")
    by_term = {
        t: math.fsum(row.present_value for row in rows if row.term == t) for t in TERMS
    }
    total = math.fsum(by_term.values())
    e_pv = None
    if energy_mwh is not None:
        e_pv = math.fsum(
            float(e) * discount_factor(r, int(y), base_year)
            for y, e in energy_mwh.items()
        )
    rows.sort(key=lambda row: (row.technology, row.year, TERMS.index(row.term)))
    return LifecycleCost(
        discount_rate=r,
        rate_basis=rate_basis,
        base_year=base_year,
        currency_year=currency_year,
        horizon_years=horizon_years,
        rows=tuple(rows),
        by_term=by_term,
        total=total,
        scope=scope,
        excludes=tuple(excludes),
        unavailable=unavailable,
        unserved_energy_basis=unserved_energy_basis,
        energy_mwh_pv=e_pv,
        flags=tuple(flags),
        degradation=tuple(dict(d) for d in degradation),
    )


# ── adapters ────────────────────────────────────────────────────────────────

#: What the network path leaves out of its total.
NETWORK_EXCLUDES = (
    "income and profit tax",
    "financing (debt, equity return)",
    "revenue",
    "remaining value past the horizon",
)


def from_network(
    n, cfg, *, discount_rate: float = 0.0, currency_year: int | None = None
) -> LifecycleCost | None:
    """A solved network's lifecycle cost (the whole system's): the cells of
    `cost_totals.horizon_cost_cells`, each period's cell paid in each of its
    years (PyPSA's capital expenditure is already annualised by the LP, so it
    enters as ``capex`` items, not as investments). At the default rate of 0
    its total is `cost_totals.horizon_system_cost` to rounding (that function
    folds the same cells in the order `/results/cost_breakdown` uses); a
    study passes its own real rate (the cost data are constant money).
    PyPSA's marginal cost holds fuel and variable O&M as one number, so
    ``fuel`` is unavailable (in ``variable_opex``); the LP's annuity runs in
    every period, so re-buys are inside ``capex`` and ``replacement`` is
    unavailable too. None when the network has no usable statistics."""
    from services.cost_totals import _base_year, horizon_cost_cells

    cells = horizon_cost_cells(n, cfg)
    if cells is None:
        return None
    items = [
        CostItem(c.technology, c.year, term, value, c.years)
        for c in cells
        for term, value in c.parts
        if value != 0.0 and c.years > 0  # a zero-year period adds nothing to the total
    ]
    flags = sorted({f for c in cells for f in c.flags})
    unavailable = {
        FUEL: "included in operation (PyPSA's marginal cost holds fuel and "
        "variable O&M as one number)",
        REPLACEMENT: "included in capital (the LP's annuity is paid in every period)",
    }
    mixed = [f for f in flags if f.startswith(UNSERVED_NOT_SEPARATED)]
    if mixed:
        unavailable[UNSERVED_ENERGY] = "; ".join(mixed)
    return lifecycle_cost(
        items,
        discount_rate=discount_rate,
        base_year=_base_year(n),
        currency_year=currency_year,
        cash_basis="real",
        rate_basis="real",
        scope="whole system",
        excludes=NETWORK_EXCLUDES,
        unavailable=unavailable,
        unserved_energy_basis="VOLL × unserved MWh (involuntary load shedding)",
        flags=flags,
    )


#: The finance ledger's streams (`cashflow.STREAM_CLASS`) by lifecycle-cost
#: term, for their cost side. Purchased energy and its network charges are
#: variable OPEX when billed per MWh and fixed OPEX when billed per kW or per
#: account; fuel and feedstock are fuel; lost production is the site's cost
#: of unserved energy. A cost on any stream not listed (the revenue-only
#: streams included) is refused, never put in a default term.
STREAM_TERM: dict[str, str] = {
    **{
        s: FIXED_OPEX
        for s in (
            "fom",
            "other",
            "lease",
            "eaas_fee",
            "dr_availability",
            "network_capacity",
            "demand_charge",
            "retail_fixed",
            "tax",
        )
    },
    **{
        s: VARIABLE_OPEX
        for s in (
            "vom",
            "energy_import",
            "network_energy",
            "energy_wholesale",
            "certificates",
            "energy_export",
            "ancillary",
            "ppa_settlement",
            "cfd_settlement",
            "dr_activation",
        )
    },
    "fuel": FUEL,
    "bc_feedstock": FUEL,
    "lost_production": UNSERVED_ENERGY,
    **{
        f"bc_{c}": FIXED_OPEX
        for c in (
            "staff",
            "maintenance",
            "insurance",
            "property_tax",
            "consumables",
            "network",
            "land",
            "sga",
            "other",
        )
    },
}

#: What the finance path leaves out of its total.
FINANCE_EXCLUDES = (
    "income and profit tax (levies on the bill, stream `tax`, are fixed OPEX)",
    "debt service and fees",
    "incentives and grants",
    "revenue",
    "terminal and remaining-life value",
    "working capital",
)


def _finance_rate(fin) -> tuple[float, str]:
    """The rate the engine discounts this case's cash at, on that cash's
    basis: ``wacc_nominal`` either way. A real-basis case states its real
    rate there (the guided compile, C4, sets ``inflation`` to None); its cash
    is constant money, so it is never deflated a second time."""
    r = fin.wacc_nominal
    if r is None:
        raise LifecycleCostRefused("wacc_nominal_missing")
    return float(r), ("real" if fin.price_basis == "real" else "nominal")


def _counterfactual_costs(case, tl, degradation_source: str) -> dict:
    """The counterfactual's cost part per line key, built as the engine builds
    it (`build_operating` on the counterfactual templates, the same years);
    empty without a counterfactual. Refuses when that cash is not established:
    a missing line is never read as 0."""
    import dataclasses

    import numpy as np

    from services.finance.cashflow import build_operating

    if not case.counterfactual:
        return {}
    cf_case = dataclasses.replace(
        case, templates=case.counterfactual, counterfactual=()
    )
    cf = build_operating(cf_case, tl)
    if cf.reasons.get("operating"):
        raise LifecycleCostRefused(
            "counterfactual_not_established: " + ", ".join(cf.reasons["operating"])
        )
    out = {}
    for key, arr in cf.lines.items():
        meta = cf.line_meta.get(key)
        if meta is not None and meta.source == degradation_source:
            continue
        if arr is None:
            raise LifecycleCostRefused(f"counterfactual_line_not_established: {key}")
        out[key] = np.clip(-np.asarray(arr, dtype=float), 0.0, None)
    return out


def from_finance_result(result) -> LifecycleCost:
    """A finance case's lifecycle cost (the owner's investment, not the whole
    system) at the case's WACC on its cash's basis, from the first cash year
    (`Timeline.y0`, undiscounted, as the engine's NPV), over the cash horizon.

    The cost side only, before tax, debt and incentives (those are the
    financing metrics': NPV, IRR, LCOE, unchanged). Each operating line's cost
    part (its negative years) goes to its
    stream's term (`STREAM_TERM`); the degradation pair and the settlement of a
    sale are skipped, as the LCOE skips them. A line the counterfactual also books (the site's
    bill, a new asset's FOM) books only the cost the investment adds over the
    counterfactual's, year by year: the investment's own incremental costs,
    with savings excluded rather than netted. A line only the counterfactual
    books is never booked. Each owner asset's parts
    (`case.effective_parts`) are investments at overnight cost × (1 +
    contingency), annualised over the part's life from the asset's COD; each
    booked replacement (`Operating.replacement_items`, escalated as the cash
    has it) is a ``replacement`` investment over the replaced part's life,
    serving from the year after it is paid (the year the replaced purchase's
    annuity ends). A battery's degradation (`case.degradation`, DC chain 45)
    set its fading part's life, so its re-buys are the cycling's; the record
    is in `LifecycleCost.degradation`.

    Refused (`LifecycleCostRefused`, naming it) when a rate, a line, a stream's
    term, an overnight cost or a life is not established, or a replacement has
    no part life to annualise over."""
    import numpy as np

    from services.finance.added_energy import product_reason
    from services.finance.case import DEGRADATION_SOURCE, cod_year_of, effective_parts
    from services.finance.money_year import first_investment_factor
    from services.finance.replacements import PART_LIFETIMES

    case, op, tl = result.case, result.op, result.tl
    fin = case.inputs
    r, basis = _finance_rate(fin)
    for section in ("capex", "operating"):
        if op.reasons.get(section):
            # The cash itself is not established: never price around it.
            raise LifecycleCostRefused(
                f"{section}_not_established: " + ", ".join(op.reasons[section])
            )
    if "campus_study_purchases_not_calculated" in case.flags:
        raise LifecycleCostRefused(
            "campus_assets_not_calculated: the campus has switches"
        )
    if case.extra_assets:
        raise LifecycleCostRefused(
            "campus_assets_not_supported: "
            + ", ".join(sorted(e.name for e in case.extra_assets))
        )
    years = [int(y) for y in tl.years]
    items: list[CostItem] = []
    cf_cost = _counterfactual_costs(case, tl, DEGRADATION_SOURCE)
    for key, arr in sorted(op.lines.items()):
        if arr is None:
            raise LifecycleCostRefused(f"line_not_established: {key}")
        meta = op.line_meta.get(key)
        if meta is not None and meta.value_not_cost:
            # The C5 bill-effect pair is avoided-bill value and a sale's
            # settlement is revenue, also in a losing year (E5-01): neither is a
            # cost of the investment, as in `added_energy.added_costs`.
            continue
        stream = meta.stream if meta is not None else None
        cost = np.clip(-np.asarray(arr, dtype=float), 0.0, None)
        if key in cf_cost:
            # A line the counterfactual also books: the engine's cash is its
            # difference (inc_net), so only the cost the investment adds is
            # booked; a year it saves is excluded, not netted.
            cost = np.clip(cost - cf_cost[key], 0.0, None)
        if not cost.any():
            continue
        term = STREAM_TERM.get(stream or "")
        if term is None:
            raise LifecycleCostRefused(
                f"stream_has_no_term: {stream or key} (line {key})"
            )
        items += [
            CostItem(key, y, term, float(c)) for y, c in zip(years, cost) if c != 0.0
        ]
    lives: dict[tuple[str, str], float | None] = {}
    invs: list[Investment] = []
    cont = fin.contingency_share
    if cont is None:  # the cash refused above already; kept for a hand-built op
        raise LifecycleCostRefused("contingency_share_missing")
    # A later stage's capex is escalated by `capex` to the year it is paid, as
    # the cash books it (`Operating.stage_items`); stage 1 to its instalments' years.
    paid = first_investment_factor(fin, tl)
    stage_factor = {
        name: v / (a.overnight_cost * (1.0 + cont))
        for name, _cod, _year, v in op.stage_items
        for a in case.assets
        if a.name == name and a.overnight_cost
    }
    for a in case.assets:
        cod = cod_year_of(case, a.name, tl.cod_year)
        esc = stage_factor.get(a.name, paid)
        for p in effective_parts(a):
            lives[(a.name, p.name)] = p.lifetime_years
            if p.overnight_cost is None:
                raise LifecycleCostRefused(f"overnight_cost_missing: {a.name}/{p.name}")
            if p.lifetime_years is None:
                raise LifecycleCostRefused(f"part_lifetime_missing: {a.name}/{p.name}")
            if p.overnight_cost:
                invs.append(
                    Investment(
                        a.name,
                        cod,
                        p.overnight_cost * (1.0 + cont) * esc,
                        p.lifetime_years,
                    )
                )
    for x, v in op.replacement_items:
        if not v:
            continue
        life = lives.get((x.asset, x.part)) if x.part is not None else None
        if x.source != PART_LIFETIMES or life is None or not math.isfinite(life):
            # A stated (`fixed`) or campus renewal has no part life to spread it
            # over, or no service start the schedule states: never guess one.
            raise LifecycleCostRefused(
                f"replacement_life_unknown: {x.asset}/{x.part} ({x.source}, {x.year})"
            )
        if life != math.floor(life):
            # S5 rounds a fractional life to its re-buy year (half up) while the
            # annuity pays a fractional last year: the two would overlap.
            raise LifecycleCostRefused(
                f"fractional_part_life_with_rebuy: {x.asset}/{x.part} ({life} years)"
            )
        # Under `part_lifetimes` a re-buy is paid in the LAST service year of the
        # purchase it replaces (`replacements` S5) and serves from the next one,
        # where that purchase's annuity has ended: one capital row a year.
        invs.append(
            Investment(x.asset, int(x.year) + 1, float(v), life, term=REPLACEMENT)
        )
    # Per MWh only without a comparison site: with one, this total leaves savings out,
    # so no energy covers the same units (E5-02). The LCOE nets both. Nor when part of
    # the investment makes another product, as for the LCOE.
    e_by_year, no_unit_cost = None, bool(case.counterfactual or product_reason(case))
    electricity = list(op.electricity().values())
    if not no_unit_cost and electricity and all(e is not None for e in electricity):
        tot = np.sum(electricity, axis=0)
        e_by_year = {y: float(e) for y, e in zip(years, tot)}
    return lifecycle_cost(
        items,
        invs,
        discount_rate=r,
        base_year=tl.y0,
        currency_year=case.base_year,
        cash_basis=basis,
        rate_basis=basis,
        horizon_years=tl.n,
        energy_mwh=e_by_year,
        scope="owner investment (finance case)"
        + (": added costs, savings not deducted" if case.counterfactual else ""),
        excludes=FINANCE_EXCLUDES,
        unserved_energy_basis="lost production value (the finance case's lost_production lines)",
        flags=(
            f"price_basis:{fin.price_basis}",
            *(
                ("levelised_per_mwh_not_established:savings_left_out",)
                if case.counterfactual
                else ("levelised_per_mwh_not_established:makes_another_product",)
                if no_unit_cost
                else ()
            ),
        ),
        # DC chain 45: the cycling life is already the fading part's life in
        # `case.assets`, so the re-buys above are the degradation's; this is
        # the ledger's record of why (parameters, source, fade by year).
        degradation=[d.to_dict() for d in case.degradation],
    )
