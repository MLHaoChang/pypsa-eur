"""
The finance engine's input contract: a plain `FinanceCase` (IC P4 plan C1).

The engine never reads a solved network. The results-layer adapter
(`services/results/finance_case.py`, WP4.6a) — or a parity test's SAM mapping
— builds a `FinanceCase` from the ledger, the seam and the stored
`FinanceInputs`, and hands plain numbers over. Everything here is frozen;
money is in the case currency, energy in MWh.

Operating-year template (plan C3): one year of operating cash in the
template's MONEY YEAR (`Template.money_year`, default the case's base year —
a multi-period network's templates are each in their own period year, as P2
indexes contract prices to it), each line signed from the owner's side (+ =
cash in). A line may state its own money year (`TemplateLine.money_year`: the
adapter puts every non-contract line in the base year, since P2 escalates only
contracts between periods — WP4.6a review B4). Escalation runs from the
line's money year, so no line is escalated twice (WP4.1 review #4). Several templates apply to a multi-period
network, each from its first operating year on; an asset absent from a later
template's `energy_mwh` does not generate in those years (retired or not built
in that period).
"""
from __future__ import annotations

import dataclasses
import math
import numbers
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date

import numpy as np

from models.finance import FinanceInputs
from services.finance.money_year import MoneyConversion

# Escalation classes of a template line (plan C4): the six nominal classes, or
# the line's own contract indexation.
CONTRACT_CLASS = "contract"
# The source of the adapter's C5 first-order bill-effect pair (+S·g degrading
# with the asset, −S·g not): part of the avoided-bill VALUE, never a cost of
# the investment itself — the LCOE's asset costs skip it (WP4.6a review B1).
DEGRADATION_SOURCE = "degradation"
# The source of the line that takes the market revenue of a physical contract's energy off, while
# the contract runs (E5-09): that energy earns the contract's price, not the market's as well.
CONTRACT_MARKET_SOURCE = "contract_market"
# The adapter's flag for an asset whose only cost is a `capital_cost`
# back-calculation (IC S0b plan S1): its capex is not established, and the
# engine gives this as the reason beside `overnight_cost_missing:<asset>`.
UPFRONT_FROM_CAPITAL_COST = "upfront_only_from_capital_cost"


class FinanceRefused(ValueError):
    """The case cannot be valued as stated. `code` is stable (plan C2, C3 …)."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class BatteryPart:
    """The part of a line that is there because of the storage `asset` (E5-23): the line with it less
    the line without it, in the line's own terms. It follows the capacity the storage has left."""

    asset: str
    amount: float
    price_qty_mwh: float | None = None
    amount_by_year: tuple[tuple[int, float], ...] = ()

    def scaled(self, f: float) -> BatteryPart:
        return BatteryPart(self.asset, self.amount * f,
                           None if self.price_qty_mwh is None else self.price_qty_mwh * f,
                           tuple((y, v * f) for y, v in self.amount_by_year))


@dataclass(frozen=True)
class TemplateLine:
    """One operating-year cash line, in its template's money year, signed from
    the owner (+ = inflow). `amount` None = not established (plan C12).
    `indexation` is a contract's own rate as a FRACTION per year (the adapter
    converts P2's percent; P2 prices are already indexed to the money year, so
    the rate continues from there — plan C4)."""

    key: str
    stream: str
    amount: float | None
    esc_class: str                              # an escalation class or CONTRACT_CLASS
    indexation: float | None = None             # a contract's own rate per year (plan C4)
    tenor_years: int | None = None              # operating years from `start_year` (plan C14)
    #: The first year `tenor_years` counts (E5-20); None: the case's first operating year.
    start_year: int | None = None
    contract_id: str | None = None
    degrades_with: str | None = None            # the asset whose degradation scales it (plan C5)
    #: What each of the case's own batteries adds to `amount` (E5-23), included in it; `build_operating`
    #: takes off what a worn battery no longer brings.
    battery: tuple[BatteryPart, ...] = ()
    tariff_item: str | None = None
    counterparty: str = "external"
    source: str = "template"
    source_id: str | None = None
    period: str | None = None
    # Solve-for-PPA (plan C9): the contract price (currency/MWh, the line's
    # money year) the amount is linear in, and whether the contract changes the
    # dispatch (then a finance-only solve is refused).
    price: float | None = None
    changes_dispatch: bool = False
    # A difference line ((price − ref) × q: a financial PPA, a CfD; IPP ticket 01): the
    # owner-signed volume the price multiplies (the settlement's paid MWh). Its price leg
    # `price × price_qty_mwh` escalates at the contract's indexation and the rest (the
    # reference leg) at REFERENCE_CLASS; `solve_ppa` scales the price leg only. None = a
    # line whose whole amount escalates in one class.
    price_qty_mwh: float | None = None
    # The settlement of output the OWNER SELLS (a PPA it is the seller of, a CfD it is the
    # generator of), set by the adapter from the contract's parties: revenue in every year, also
    # one it loses, so never an asset cost in the LCOE (E5-01). A bought PPA has the same stream.
    sale: bool = False
    # A product the site buys (an ammonia buy-in, the comparison site's hydrogen): a saving of it
    # is value, while a saving of the units' own fuel lowers the cost of the electricity (E5-02).
    product: bool = False
    # The O&M or fuel of an owner's unit that makes no electricity (a boiler, an electrolyser):
    # its saving is value and no lower cost of the electricity (E5-02).
    other_output: bool = False
    # The line's own money year (None = its template's): P2 indexes contract
    # prices to the period year but not tariffs, connection fees, export
    # prices or costs, so a multi-period adapter states those in the base year
    # (WP4.6a review B4). Escalation runs from it.
    money_year: int | None = None

    @property
    def value_not_cost(self) -> bool:
        """Its negative years lower the investment's value and are no cost of it: the C5 bill-effect
        pair and the settlement of a sale. The LCOE and the lifecycle cost both skip it."""
        return self.source == DEGRADATION_SOURCE or self.sale

    # The line's amount in each operating year, `(year, amount)`, already grown and before
    # degradation (E5-08): a market-plus-premium contract, whose floor and cap bind hour by
    # hour, so no growth rate turns one year's sum into another's. Empty = `amount` grows.
    amount_by_year: tuple[tuple[int, float], ...] = ()
    # The share of the line that counts in each operating year, `(year, share)` (E5-21: a
    # change from ageing is read between the loss points year by year). Empty = all of it.
    year_weight: tuple[tuple[int, float], ...] = ()

    def scaled(self, f: float | None) -> TemplateLine:
        """The line × `f` in all its parts; None = not established."""
        if f is None or self.amount is None:
            return dataclasses.replace(self, amount=None, amount_by_year=(), price_qty_mwh=None, battery=())
        return dataclasses.replace(
            self, amount=self.amount * f,
            price_qty_mwh=None if self.price_qty_mwh is None else self.price_qty_mwh * f,
            amount_by_year=tuple((y, v * f) for y, v in self.amount_by_year),
            battery=tuple(b.scaled(f) for b in self.battery))

    @property
    def inert(self) -> bool:
        """A line of zero in all its parts."""
        return self.amount == 0.0 and not self.price_leg and not self.amount_by_year and not self.battery

    @property
    def price_leg(self) -> float | None:
        """A difference line's price leg, price × price_qty_mwh; None for any other line."""
        if self.price is None or self.price_qty_mwh is None:
            return None
        return self.price * self.price_qty_mwh


def base_line(ln: TemplateLine) -> TemplateLine:
    """`ln`, or for a change from ageing (`ageing:<loss point>:<key>`, `ageing_base:…`) the
    line it is a change of, so a rule that reads key or source treats both alike."""
    if ln.source != DEGRADATION_SOURCE:
        return ln
    _head, sep, key = ln.key.partition(f":{ln.source_id}:")
    if not sep:
        return ln
    source, _, source_id = key.partition(":")
    return dataclasses.replace(ln, key=key, source=source, source_id=source_id)


@dataclass(frozen=True)
class StorageYear:
    """A storage asset's throughput in one operating year of its template —
    the storage LCOS reads it (owner decision 6; IC U1 follow-up). Energy at
    the asset's bus (MWh, objective-weighted), before degradation; money in
    the line's money year (`money_year`, else its template's, else the base
    year), signed as a cost (> 0 = the site paid).

    * `charge_import_cost` — what the site actually paid for the charged
      energy it imported in the dispatch (the committed per-interval import
      price × the grid share of each interval's charge); escalates with
      `tariff`.
    * `charge_surplus_cost` — the charged energy that came from on-site
      surplus (PV): the export revenue the site forwent (0 with no export
      route); escalates with `export`.
    * `om_keys` — the template lines that are this asset's own O&M (fom, vom).

    None = not established (plan C12): the LCOS is then None with the reason.
    """

    discharge_mwh: float
    charge_mwh: float
    charge_import_cost: float | None
    charge_surplus_cost: float | None
    om_keys: tuple[str, ...] = ()
    money_year: int | None = None
    #: The year's cycling from the dispatch (DC chain 45): equivalent full
    #: cycles (store-side energy discharged / energy capacity) and the
    #: throughput-weighted mean cycle depth, both display figures, and the
    #: rainflow cycles as (depth as a fraction of capacity, cycles in the
    #: year), which the fade is summed over. `cycles` None = not established:
    #: `degradation.apply` leaves the asset at its stated life.
    cycles: float | None = None
    depth_of_discharge: float | None = None
    cycle_counts: tuple[tuple[float, float], ...] = ()


@dataclass(frozen=True)
class Template:
    """The operating year from `first_year` on (calendar year)."""

    first_year: int
    lines: tuple[TemplateLine, ...]
    # Generation per asset in this operating year (MWh), before degradation:
    # PTC and LCOE read it.
    energy_mwh: dict[str, float] = field(default_factory=dict)
    # The owner's ELECTRICITY per unit in this year (MWh, before degradation), Links that make it
    # included; a unit's None = not known. The LCOE reads it (E5-02), the PTC `energy_mwh`.
    # None: a hand case, whose `energy_mwh` is electricity.
    electricity_mwh: dict[str, float | None] | None = field(default=None, kw_only=True)
    # The money year of the lines (None = the case's base year). Keyword-only,
    # so a positional `energy_mwh` never binds here (WP4.1 review round 2 #2).
    money_year: int | None = field(default=None, kw_only=True)
    # The owner's storage assets' throughput and charging cost this year (the
    # LCOS; additive — empty for a case without storage).
    storage: dict[str, StorageYear] = field(default_factory=dict, kw_only=True)


@dataclass(frozen=True)
class AssetPart:
    """One investment part of an owner asset (IC S0b plan S2): what it cost
    (`overnight_cost` = the part's upfront per unit × the asset's capacity,
    currency, before contingency; None = not established), its lifetime
    (years; `math.inf` = never replaced, None = not stated) and its fixed O&M
    share (a fraction of `overnight_cost` a year; None = not stated)."""

    name: str
    overnight_cost: float | None
    lifetime_years: float | None
    fom_share: float | None = None

    def __post_init__(self):
        # A NaN lifetime is not stated (None: `part_lifetime_missing`), never
        # read as infinite (review r1 note 2).
        if self.lifetime_years is not None and math.isnan(self.lifetime_years):
            object.__setattr__(self, "lifetime_years", None)


@dataclass(frozen=True)
class AssetFinance:
    """An owner asset's capital side (plan C6). `overnight_cost` is the total
    installed cost before contingency (currency); None = not established.

    `parts` (IC S0b plan S2; additive, after `carrier` so positional
    construction keeps working): the asset's investment parts as the adapter
    read them through `asset_schema.access.upfront_parts`; empty for a hand
    case, which then has one effective part (`effective_parts`). With parts,
    `overnight_cost` is their sum (None exactly when some part's cost is None)
    and `lifetime_years` the asset's own `lifetime` column (the longest part
    for a composite) — refused (`ValueError`) otherwise, so capex has one
    source of truth (`scale_capex` moves them together)."""

    name: str
    component: str
    overnight_cost: float | None
    lifetime_years: float | None = None
    carrier: str | None = None                  # incentive eligibility (WP4.4)
    parts: tuple[AssetPart, ...] = ()
    #: The life the remaining-life terminal rule values the asset over when it is not
    #: its replacement life (walk 03 case B): a business-case capex line's depreciation
    #: life, while `lifetime_years` stays infinite so only its refresh years replace it.
    #: None = the parts' own lifetimes. One effective part only (refused otherwise).
    terminal_lifetime_years: float | None = None

    def __post_init__(self):
        if self.terminal_lifetime_years is not None:
            if len(self.parts) > 1:
                raise ValueError(f"{self.name}: terminal_lifetime_years is for one part, "
                                 f"not {len(self.parts)}")
            # Only on an asset no part lifetime replaces: else `part_lifetimes` would
            # repurchase it at that lifetime while the term starts elsewhere.
            life = self.parts[0].lifetime_years if self.parts else self.lifetime_years
            if life is None or not math.isinf(life):
                raise ValueError(f"{self.name}: terminal_lifetime_years needs an infinite "
                                 f"lifetime, not {life}")
        if not self.parts:
            return
        costs = [p.overnight_cost for p in self.parts]
        if any(c is None for c in costs) != (self.overnight_cost is None):
            raise ValueError(f"{self.name}: overnight_cost {self.overnight_cost!r} disagrees with "
                             f"its parts {costs} (None exactly when a part's cost is None)")
        if self.overnight_cost is not None and not math.isclose(
                sum(costs), self.overnight_cost, rel_tol=1e-9, abs_tol=1e-6):
            raise ValueError(f"{self.name}: overnight_cost {self.overnight_cost!r} is not the sum "
                             f"of its parts {costs}")


def effective_parts(a: AssetFinance) -> tuple[AssetPart, ...]:
    """The parts every capex reader reads (IC S0b plan S2, review B4/B5): the
    asset's own, or — a hand case with none — one part `investment` of its
    `overnight_cost` over its `lifetime_years`."""
    if a.parts:
        return a.parts
    return (AssetPart("investment", a.overnight_cost, a.lifetime_years, None),)


def scale_capex(case: FinanceCase, f: float, *, asset: str | None = None,
                part: str | None = None) -> FinanceCase:
    """The case with purchase costs × `f`; the case is not mutated and costs
    not established stay None.

    * No `asset` (IC S0b plan S2): every purchase — each asset's parts and
      `overnight_cost` together, and the amounts of the `fixed`
      `replacement_capex` entries, and a campus lineage's renewals (campus-IC 04;
      a part bound moves its part's); one CAPEX bound moves every purchase (a
      `part_lifetimes` replacement is its part's cost, so it moves with it).
    * `asset` alone: the same, for that asset only (its parts, its
      `overnight_cost`, its own `replacement_capex` entries).
    * `asset` and `part` (IC engine ask 2, 2026-10-13): that one part of
      `effective_parts` (an asset without parts is one `investment` part),
      and the asset's `overnight_cost` as the new sum of its parts, so the
      parts check holds; None when any part's cost is not established. A
      `fixed` `replacement_capex` amount for the asset is per asset, not per
      part, so a part bound refuses it (`scale_capex_part_fixed_replacement`).

    Refusals (`FinanceRefused`): `scale_capex_part_without_asset`,
    `scale_capex_unknown_asset`, `scale_capex_unknown_part`. FOM lines are not
    touched in any form (they are the dispatch's, `case.templates`)."""
    def x(v):
        return None if v is None else v * f

    if asset is None:
        if part is not None:
            raise FinanceRefused("scale_capex_part_without_asset",
                                 f"part {part!r} named without its asset")
    elif asset not in {a.name for a in case.assets}:
        raise FinanceRefused("scale_capex_unknown_asset", f"no asset {asset!r} in the case")

    def whole(a: AssetFinance) -> AssetFinance:
        return dataclasses.replace(
            a, overnight_cost=x(a.overnight_cost),
            parts=tuple(dataclasses.replace(p, overnight_cost=x(p.overnight_cost))
                        for p in a.parts))

    def one_part(a: AssetFinance) -> AssetFinance:
        if not a.parts:
            if part != "investment":
                raise FinanceRefused("scale_capex_unknown_part",
                                     f"{a.name} has no part {part!r} (only 'investment')")
            return dataclasses.replace(a, overnight_cost=x(a.overnight_cost))
        if part not in {p.name for p in a.parts}:
            raise FinanceRefused("scale_capex_unknown_part", f"{a.name} has no part {part!r}")
        parts = tuple(dataclasses.replace(p, overnight_cost=x(p.overnight_cost))
                      if p.name == part else p for p in a.parts)
        costs = [p.overnight_cost for p in parts]
        total = None if any(c is None for c in costs) else float(sum(costs))
        return dataclasses.replace(a, overnight_cost=total, parts=parts)

    if part is not None and any(name == asset for _y, name, _amt in case.inputs.replacement_capex):
        raise FinanceRefused("scale_capex_part_fixed_replacement",
                             f"a fixed replacement_capex amount for {asset} is per asset; "
                             "a part bound cannot say how much of it moves")
    scale = whole if part is None else one_part
    assets = tuple(scale(a) if asset in (None, a.name) else a for a in case.assets)
    # A campus lineage's renewals (campus-IC 04) are its parts bought again: they
    # move with the asset, or with the part a part bound names.
    extras = tuple(dataclasses.replace(e, renewals=tuple(
        dataclasses.replace(r, amount=r.amount * f) if part in (None, r.part) else r
        for r in e.renewals)) if e.renewals and asset in (None, e.name) else e
        for e in case.extra_assets)
    if part is not None:
        return dataclasses.replace(case, assets=assets, extra_assets=extras)
    inputs = case.inputs.model_copy(update={"replacement_capex": [
        (year, name, amount * f if asset in (None, name) else amount)
        for year, name, amount in case.inputs.replacement_capex]})
    return dataclasses.replace(case, inputs=inputs, assets=assets, extra_assets=extras)


@dataclass(frozen=True)
class LpBasis:
    """What the dispatch LP's annuities used (plan C10): the config's discount
    rate, its inflation and whether `auto_discount_periods` was on, and each
    owner asset's own `discount_rate` (None = none set). `annuity_rate_basis` is
    `SolverConfig`'s: "nominal" is an annuity that left the inflation out."""

    discount_rate: float | None
    inflation_rate: float | None = None
    auto_discount_periods: bool = False
    asset_discount_rates: dict[str, float | None] = field(default_factory=dict)
    annuity_rate_basis: str = "real"


# Campus equipment an owner buys outside the network (IC G2 plan G-4): its kinds and
# the bases of its upfront cost (the defaults pack's campus rows, G1).
EXTRA_ASSET_KINDS = ("transformer", "cable", "capacitor_bank", "shunt_reactor", "statcom",
                     "switchgear")
EXTRA_ASSET_BASES = ("lump", "per_km", "per_bay")
_UPFRONT_PART_ATTRS = ("name", "upfront_per_unit", "lifetime", "fom_share",
                       "derived_from_capital_cost")
_UPFRONT_PART_KEYS = _UPFRONT_PART_ATTRS[:4]            # a mapping part: the flag is optional
_SOURCE_HASH_RE = re.compile(r"[0-9a-fA-F]{16}")


def _real(v) -> float | None:
    """A finite real number, or None (a bool is not a number here)."""
    if isinstance(v, bool) or not isinstance(v, numbers.Real):
        return None
    f = float(v)
    return f if math.isfinite(f) else None


@dataclass(frozen=True)
class ExtraAssetPart:
    """One investment part of an `ExtraOwnerAsset`, finance-side (gate r1 note 2): the
    fields of `asset_schema.access.UpfrontPart`, which the finance package cannot
    import (it loads the solve stack). `ExtraOwnerAsset` normalises its parts to it, so
    the case hash reads these fields, never a repr."""

    name: str
    upfront_per_unit: float
    lifetime: float
    fom_share: float
    derived_from_capital_cost: bool = False


def _float_if_real(v):
    """`v` as a float when `_real` takes it, else as passed, so the validation
    after it still sees (and refuses) a bool, a string or a NaN (IC G3 F-1)."""
    return v if _real(v) is None else float(v)


def _strict_bool(v):
    """A real `bool` or `numpy.bool_` as a Python `bool`; anything else as passed,
    for the validation to refuse (IC G3 F-1: a stored `numpy.bool_` would hash as
    the string "True")."""
    return bool(v) if isinstance(v, (bool, np.bool_)) else v


def _extra_part(p) -> ExtraAssetPart | None:
    """A part as passed (a dataclass with the `UpfrontPart` attributes, e.g. an
    `asset_schema.access.UpfrontPart`, or a mapping with the keys `name`,
    `upfront_per_unit`, `lifetime`, `fom_share` and an optional
    `derived_from_capital_cost` — the campus producer's shape) as an
    `ExtraAssetPart`; None for anything else. A number `_real` takes is stored
    as a float and the flag as a bool (IC G3 F-1: an int and a float of the same
    value hash alike); anything else is kept for `ExtraOwnerAsset` to refuse."""
    if isinstance(p, Mapping):
        if not all(k in p for k in _UPFRONT_PART_KEYS):
            return None
        get = p.__getitem__
        derived = p.get("derived_from_capital_cost", False)
    elif dataclasses.is_dataclass(p) and not isinstance(p, type) and \
            all(hasattr(p, a) for a in _UPFRONT_PART_ATTRS):
        def get(a):
            return getattr(p, a)
        derived = p.derived_from_capital_cost
    else:
        return None
    return ExtraAssetPart(get("name"), _float_if_real(get("upfront_per_unit")),
                          _float_if_real(get("lifetime")), _float_if_real(get("fom_share")),
                          _strict_bool(derived))


@dataclass(frozen=True)
class CampusRenewal:
    """One later purchase of one part of a campus lineage (campus-IC 04; campus
    plan C14, like for like), folded into the lineage's first purchase
    (`ExtraOwnerAsset.renewals`) so it is never an asset of its own (no second
    fixed O&M, no stage). `build_year` is the new unit's first service year;
    `amount` the part's whole purchase, upfront_per_unit × quantity, unescalated,
    in the case's money (the basis of `asset_finance`'s overnight cost); `name`
    the producer's entry name (`campus:<library_id>#<k>`); `service_to` the year
    its successor starts, or the study horizon's end, kept for the record and the
    hash: the schedule never reads it (`replacements`). The replacement schedule
    pays it in `build_year − stage_capex_lead_years`."""

    part: str
    build_year: int
    amount: float
    name: str
    service_to: float | None = None


@dataclass(frozen=True)
class ExtraOwnerAsset:
    """Equipment the owner buys that is not a network component (IC G2 plan G-4,
    U1 landing §8): a campus study's chosen transformer, cable, capacitor bank,
    shunt reactor, STATCOM or switchgear. `parts` (a list or a tuple) are
    `asset_schema.access.UpfrontPart`s (read by attribute; any dataclass with `name`,
    `upfront_per_unit`, `lifetime`, `fom_share`, `derived_from_capital_cost`) or
    mappings with those keys (the flag optional: the campus producer's
    `extra_owner_assets` shape), normalised to a tuple of `ExtraAssetPart`;
    `upfront_per_unit` per basis unit in the
    case's `currency` and, with no `money_year`, its `currency_year`; `money_year` is the
    year the prices and the renewals are stated in, which the case builder converts from
    (`services.results.case_money`) and then clears; `quantity` is units
    (`lump`), km (`per_km`: units × length) or bays (`per_bay`); `build_year` the year
    it is built; `source_hash` sha256[:16] of the solved campus study that chose it.
    The name may contain ':' (§8's `campus:<library_id>#<k>`): reason codes that end in
    `:<name>` or `:<name>:<part>` are matched whole, never split on ':'.

    Refused at construction, `ValueError("extra_asset_invalid:<name>:<field>")`: an
    empty name, an unknown kind or basis, a quantity that is not finite and > 0 (or
    not whole for `lump` / `per_bay`), no part or a part that is neither such a dataclass
    nor such a mapping (`parts`), a build year outside 1900..2200, a `source_hash` that is not 16 hex
    characters, a part lifetime that is None, NaN, infinite or below a year
    (`lifetime`: every part needs a finite typed lifetime, C12), an upfront cost that
    is not finite or below 0 (`upfront_per_unit`), a `fom_share` outside [0, 1]
    (`fom_share`), a part name that is not a non-empty string (`parts`), a
    `derived_from_capital_cost` that is not a bool or `numpy.bool_`
    (`derived_from_capital_cost`). Each number is checked as passed (a bool or a
    string is refused), then stored as a float (IC G3 F-1).

    A campus lineage (campus-IC 04) also states `service_to` (the first
    purchase's: the year its successor starts, or the study horizon's end; None
    for an asset without a lineage, which the case treats as before 04),
    `renewals` (a tuple of `CampusRenewal`: per part, each naming one of `parts`,
    a build year in 1900..2200 after `build_year`, strictly increasing per part,
    an amount finite and >= 0) and `existing_renewal` (True when this first entry
    is an existing asset's first renewal: a P5 stage at COD = `build_year` that
    P5-a's `staged_cod_not_active_period` exempts, since the kept asset serves
    until then). Refused as `extra_asset_invalid:<name>:renewals`,
    `:service_to` (not a finite number after `build_year`, or None beside
    renewals: a lineage without it would be no lineage and lose them) or
    `:existing_renewal` (not a bool). `voltage_kv` is None or a number above 0
    (`:voltage_kv`)."""

    name: str
    kind: str
    basis: str
    quantity: float
    parts: tuple[ExtraAssetPart, ...]
    build_year: int
    source: str
    source_hash: str
    renewals: tuple[CampusRenewal, ...] = ()
    service_to: float | None = None
    existing_renewal: bool = False
    voltage_kv: float | None = None         # a cable's rated voltage (its German useful life), else None
    only_plant: bool = False                # it serves only a plant, so it takes no default useful life
    #: The network's elements it was drawn from (E6-13): one with a cost of its own is the same equipment twice.
    stands_for: tuple[str, ...] = ()
    money_year: int | None = None

    def __post_init__(self):
        def bad(field_: str, detail: str):
            raise ValueError(f"extra_asset_invalid:{self.name}:{field_}: {detail}")

        if self.voltage_kv is not None and not (_real(self.voltage_kv) or 0.0) > 0.0:
            bad("voltage_kv", f"“{self.voltage_kv}” is not a voltage above 0")

        if not isinstance(self.name, str) or not self.name.strip():
            bad("name", "an extra asset needs a name")
        if self.kind not in EXTRA_ASSET_KINDS:
            bad("kind", f"{self.kind!r} is not one of {list(EXTRA_ASSET_KINDS)}")
        if self.basis not in EXTRA_ASSET_BASES:
            bad("basis", f"{self.basis!r} is not one of {list(EXTRA_ASSET_BASES)}")
        q = _real(self.quantity)
        if q is None or q <= 0:
            bad("quantity", f"{self.quantity!r} is not a finite number > 0")
        if self.basis in ("lump", "per_bay") and not float(q).is_integer():
            bad("quantity", f"{self.quantity!r} {self.basis} is not a whole number of units")
        object.__setattr__(self, "quantity", q)             # validated, then a float (G3 F-1)
        if not isinstance(self.parts, (tuple, list)) or not self.parts:
            bad("parts", "an extra asset needs at least one investment part")
        parts = []
        for p in self.parts:
            got = _extra_part(p)
            if got is None:
                bad("parts", f"{p!r} is neither a dataclass with {list(_UPFRONT_PART_ATTRS)} "
                             f"nor a mapping with {list(_UPFRONT_PART_KEYS)}")
            parts.append(got)
        object.__setattr__(self, "parts", tuple(parts))          # frozen: normalised once
        if isinstance(self.build_year, bool) or not isinstance(self.build_year, numbers.Integral) \
                or not 1900 <= self.build_year <= 2200:
            bad("build_year", f"{self.build_year!r} is not a year in 1900..2200")
        if not isinstance(self.source_hash, str) or not _SOURCE_HASH_RE.fullmatch(self.source_hash):
            bad("source_hash", f"{self.source_hash!r} is not 16 hex characters (sha256[:16])")
        for p in self.parts:
            if not isinstance(p.name, str) or not p.name.strip():
                bad("parts", f"part {p.name!r}: a part needs a non-empty name")
            if not isinstance(p.derived_from_capital_cost, bool):
                bad("derived_from_capital_cost", f"part {p.name!r}: "
                    f"{p.derived_from_capital_cost!r} is not a bool")
            life = _real(p.lifetime)
            if life is None or life < 1.0:
                bad("lifetime", f"part {p.name!r}: lifetime {p.lifetime!r} is not a finite "
                                "typed lifetime of a year or more")
            cost = _real(p.upfront_per_unit)
            if cost is None or cost < 0:
                bad("upfront_per_unit", f"part {p.name!r}: {p.upfront_per_unit!r} is not a "
                                        "finite cost >= 0")
            fom = _real(p.fom_share)
            if fom is None or not 0.0 <= fom <= 1.0:
                bad("fom_share", f"part {p.name!r}: {p.fom_share!r} is not a share in [0, 1]")
        if self.money_year is not None and (
                isinstance(self.money_year, bool) or not isinstance(self.money_year, numbers.Integral)
                or not 1900 <= self.money_year <= 2200):
            bad("money_year", f"{self.money_year} is not a year in 1900..2200")
        if not isinstance(self.existing_renewal, bool):
            bad("existing_renewal", f"{self.existing_renewal!r} is not a bool")
        if not isinstance(self.stands_for, tuple) or not all(isinstance(x, str) and x for x in self.stands_for):
            bad("stands_for", "must be a tuple of network element names")
        if self.service_to is not None:
            to = _real(self.service_to)
            if to is None or to <= self.build_year:
                bad("service_to", f"{self.service_to!r} is not a year after {self.build_year}")
            object.__setattr__(self, "service_to", to)
        if not isinstance(self.renewals, tuple):
            bad("renewals", "the renewals are a tuple of CampusRenewal")
        if self.renewals and self.service_to is None:
            bad("service_to", "renewals need the lineage's service_to (the first purchase's)")
        names = {p.name for p in self.parts}
        renewals, last = [], {}
        for r in self.renewals:
            if not isinstance(r, CampusRenewal):
                bad("renewals", f"{r!r} is not a CampusRenewal")
            if not isinstance(r.name, str) or not r.name.strip():
                bad("renewals", f"a renewal needs a name, not {r.name!r}")
            if r.part not in names:
                bad("renewals", f"a renewal names part {r.part!r}, which is not one of {sorted(names)}")
            y = r.build_year
            if isinstance(y, bool) or not isinstance(y, numbers.Integral) or not 1900 <= y <= 2200:
                bad("renewals", f"part {r.part!r}: build year {y!r} is not a year in 1900..2200")
            if y <= last.get(r.part, self.build_year):
                bad("renewals", f"part {r.part!r}: build year {y} is not after the purchase "
                                f"before it ({last.get(r.part, self.build_year)})")
            last[r.part] = y
            amount = _real(r.amount)
            if amount is None or amount < 0:
                bad("renewals", f"part {r.part!r} in {y}: amount {r.amount!r} is not a finite "
                                "cost >= 0")
            to = None if r.service_to is None else _real(r.service_to)
            if r.service_to is not None and (to is None or to <= y):
                bad("renewals", f"part {r.part!r} in {y}: service_to {r.service_to!r} is not a "
                                "year after its build year")
            renewals.append(dataclasses.replace(r, build_year=int(y), amount=amount, service_to=to))
        object.__setattr__(self, "renewals", tuple(renewals))

    def asset_finance(self) -> AssetFinance:
        """The one `AssetFinance` it becomes (G-5): `campus:<kind>`, no carrier, one
        `AssetPart` per part with overnight = upfront per unit × quantity, the longest
        part lifetime; the S0b parts check holds by construction."""
        parts = tuple(AssetPart(p.name, float(p.upfront_per_unit) * float(self.quantity),
                                float(p.lifetime), float(p.fom_share)) for p in self.parts)
        return AssetFinance(name=self.name, component=f"campus:{self.kind}",
                            overnight_cost=float(sum(p.overnight_cost for p in parts)),
                            lifetime_years=max(p.lifetime_years for p in parts), carrier=None,
                            parts=parts)


@dataclass(frozen=True)
class CampusSummary:
    """What the campus study says about the extra assets it gave the case, beside
    the money (campus-IC issues 02 and 05): which campus result fed the case
    (`study_method`: "milp" or "least_cost"), each asset's cost provenance as
    `(name, provenance, illustrative)` (the campus library's tag; `illustrative`
    is true for an `assumed` cost), and the needs the same run could not meet as
    `(need, reason)` (flagged `campus_needs_unresolved`; the case is still built).
    Plain, already-cut strings from the route; never interpreted here."""

    study_method: str | None = None
    assets: tuple[tuple[str, str | None, bool | None], ...] = ()
    unresolved: tuple[tuple[str, str], ...] = ()
    #: No joint optimisation confirms the equipment's cost (MILP-FRESH-2); None when the study does not say,
    #: which a reader shows as preliminary, never as final.
    preliminary: bool | None = None
    #: The entries of `unresolved`, as `(need, reason)`, that by the study's own mark only the reactive limit of
    #: demand sites asks for, on a site that is a generating plant. Empty when the study marks none, or does not
    #: decide it (an older one).
    demand_only: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class ProductShortfall:
    """One shortfall slack's lost product in one period, on the project solve
    and on the site-today baseline (grid-to-process ticket 11). Per YEAR of
    the period: Σ p · snapshot_weights("generators") over the period's
    snapshots ÷ its `years` (the period total is that × `years`). The money
    is the slack's `lost_production` line (the bus's ledgered value, never
    VoLL); this is its quantity for the report, never a cash line. None =
    not captured on that side."""

    period: str                                 # the template's period key
    generator: str
    bus: str
    unit: str                                   # the product bus's unit ("t")
    years: float                                # the period's investment years
    project_per_year: float | None
    counterfactual_per_year: float | None


@dataclass(frozen=True)
class FinanceCase:
    inputs: FinanceInputs
    owner: str
    # The costs, in the case's own money (`money_conversions`), are read as real prices in
    # base-year money, whatever `inputs.currency_year` states (convention:
    # models/finance.py); escalation runs from here.
    base_year: int
    cod: date
    templates: tuple[Template, ...]
    assets: tuple[AssetFinance, ...]
    flags: tuple[str, ...] = ()
    # The counterfactual supply cost (plan C13): the same site's bill,
    # commodity and connection lines WITHOUT the owner's investable assets, as
    # templates in the same shape (signed from the owner: costs < 0). Returns
    # are on the owner's cash minus these; the lifecycle NPV on the total.
    counterfactual: tuple[Template, ...] = ()
    lp_basis: LpBasis | None = None
    # sha256[:16] of what the counterfactual was built from — the tariff, the
    # served load, the connection and the commodity (plan C13; the report's
    # provenance). None when there is no counterfactual.
    counterfactual_hash: str | None = None
    # The P3 ledger's conservation check (True / False / None = not
    # established) for the report's `gates.conservation_ok`; None without a
    # ledger (a hand or SAM case) — P4 gate assessor condition 3c.
    conservation_ok: bool | None = None
    # Campus equipment bought as owner capex (IC G2 plan G-5): each one is also in
    # `assets` (after the network assets); this keeps the record (source, hash,
    # quantity) for the report and the case hash. Never in the counterfactual.
    extra_assets: tuple[ExtraOwnerAsset, ...] = ()
    # The campus study's summary for the report (campus-IC 02/05); None without
    # a campus study, and then left out of the case hash.
    campus: CampusSummary | None = None
    # Each owner asset's COD (P5, staged builds): the adapter resolves it from
    # `cod_by_asset`, else the asset's first active period. Empty = every
    # asset at `cod` (the case before P5). The earliest is `cod`; an asset
    # whose COD year is later is a STAGE: its capex is paid on its own
    # (`Operating.stage_capex`) and its clocks run from its COD.
    asset_cod: dict[str, date] = field(default_factory=dict)
    # The lost product behind the `lost_production` lines, project and
    # site-today baseline (grid-to-process ticket 11); empty without a
    # baseline or a shortfall slack, and then left out of the case hash.
    product_shortfall: tuple[ProductShortfall, ...] = ()
    # Each cycling storage asset's degradation (DC chain 45,
    # `degradation.apply`): its fade by year and the life it set on the fading
    # part (already in `assets`). Empty without cycling, and then left out of
    # the case hash.
    degradation: tuple = ()  # of `degradation.BessDegradation` (which imports this module)
    # K4 (party board): each participant other than the owner, with None when
    # all its ledger lines run with the owner (its value is the owner case's
    # cash with it, negated) or the reason it cannot be read from this case.
    # Empty for a single party, and then left out of the case hash; read by
    # the report.
    party_scope: tuple[tuple[str, str | None], ...] = ()
    # The costs recorded in another money year than the case's (MONEY-YEAR-2,
    # `services.results.case_money`): `assets`, the upkeep lines and `extra_assets` hold
    # the converted ones already; this is the record the report shows. Only the
    # converted ones enter the case hash.
    money_conversions: tuple[MoneyConversion, ...] = ()
    # The owner's equipment that makes another product (an electrolyser, a tank), bought in this
    # case or using more energy than on the comparison site, if there is one: no LCOE then
    # (E5-02, BC-LCOE-2). Not equipment that only stores electricity.
    product_equipment: tuple[str, ...] = field(default=(), kw_only=True)
    # Why the electricity of a unit is None in the templates (`added_energy.OUTPUT_KIND_UNKNOWN` or
    # `FUEL_MIXED`); a unit not named has no solved output.
    unknown_output: dict[str, str] = field(default_factory=dict, kw_only=True)
    # The share of each generating unit's capacity the comparison site lacks (E5-02: 1 a new
    # unit, 0 one it has). A unit not named is new: the analytic comparison site has none.
    new_capacity_share: dict[str, float] = field(default_factory=dict, kw_only=True)


def cod_year_of(case: FinanceCase, name: str, cod_year: int) -> int:
    """The COD year of owner asset `name`: its `asset_cod`, else `cod_year`
    (the case's)."""
    d = case.asset_cod.get(name)
    return cod_year if d is None else d.year


def staged_assets(case: FinanceCase, cod_year: int) -> tuple[str, ...]:
    """The owner assets whose COD year is after `cod_year` (the case's), in
    `case.assets` order: the later stages (P5)."""
    return tuple(a.name for a in case.assets if cod_year_of(case, a.name, cod_year) > cod_year)
