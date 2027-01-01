"""
The finance adapter: a solved network and its P3 value-flow ledger → a plain
`FinanceCase` (Edge Investment Case P4, plan C1, WP4.6a).

`build_finance_case(n, cfg, fin, *, result_df, lost_load=None, owner=None)` is
the ONE place the finance engine's input is read from a network (plan C1: the
engine imports nothing from `services.results`; the router injects a
`build_case` callable). It refuses with `FinanceRefused(code)` — stable codes:

  value_flows_not_configured, value_flows_invalid, owner_has_no_assets,
  owner_ambiguous, staged_build_vintage_bounds_not_supported,
  staged_cod_not_active_period:<asset>, asset_retires_in_horizon:<asset>,
  template_not_annual:<hours>, cod_missing, cod_mismatch,
  counterfactual_not_established:lossy_poc, owner_asset_missing,
  stream_unmapped:<stream>.

What it builds:

* **The owner** — the given `owner`, else the single distinct owner of
  `vf.asset_owners`; the owner's assets are its `asset_owners` entries
  (`same_party`). A multi-period owner asset built after the first period is
  a staged build (P5c, below); one built after it with no built capacity
  (`p_nom_opt` / `e_nom_opt` / `s_nom_opt` when extendable, else the static
  capacity, ≤ 1e-6) is not an investment: no capex, no COD, flagged
  `not_built:<a>`; neither is one that is switched off, `switched_off:<a>`.
* **The annual check (C3)** — Σ objective weights per period within 0.5 % of
  8,760 (8,784 in a leap weight-majority year), else refused
  `template_not_annual:<hours>`; `fin.annualise` scales every template line
  (actual and counterfactual) and the energy by 8,760 / hours, flagged
  `template_annualised:<factor>` — except a monthly-billed item (a demand
  charge, a ratchet: billed once per month present), whose modelled months
  share twelve by how much of each is covered, as in the solve (`_month_shares`;
  `template_annualised_monthly:<item>:<factor, or month=factor,...>`), or None
  when its periods are restricted to some months
  (`annualise_monthly_item_not_established:<item>`). A template that
  represents a year (factor 1: a week weighted to 8,760 h) but bills fewer
  than 12 months makes every monthly item's line None on both sides
  (`monthly_item_months_missing:<item>:<months present>`; the operating cash
  is then not established), or with `annualise` shares twelve months as above
  (U1 follow-up g, owner rule). A year that holds every month and touches a
  thirteenth on the tariff's clock always pays twelve. A leap weight-majority
  year's 8,784-h template repeats every operating year (+0.27 % in common
  years; stated).
* **The templates (C3, P3 WP3.1 mapping)** — one per period (`first_year` =
  `money_year` = the period year; flat: the weight-majority year): the owner's
  `basis == "cash"` ledger lines (`annuity` / `model_only` are not converted),
  signed from the owner (+ when it is the payee), `None` kept; a line with an
  unknown party that could be the owner is a None line
  (`ledger_party_unknown:<key>`). Money years: contract lines in the period
  year (P2 indexes them to it), every other line in the BASE year
  (`TemplateLine.money_year`; P2 escalates nothing else between periods).
  P3's blocking input flags (`participants._blocking`: drift, a partial
  tariff, an unbilled period, an unsettled contract, an export split not
  established) put a None line `ledger_input_not_established:<flag>` in every
  period; the ledger's and the conservation check's flags join `case.flags`.
  Key
  `<source>:<source_id>`, except contract lines, whose ledger `source_id`
  carries a settlement row index that differs between periods: they are keyed
  `contract:<id>:<P2 stream>` (stable across periods). Lines of one key in a
  period are summed. Contract lines carry the contract's class, indexation
  (P2's percent as a fraction; a type without the field → None, the engine's
  `ppa`), tenor, price (the money-year indexed price, only where the amount is
  proportional to it) and `changes_dispatch`.
* **Degradation links (C5)** — the export split (`LedgerInputs.export_split`,
  `export_revenue_to="asset_owner"`) is decomposed per owner Generator
  (`<key>:<asset>`, `degrades_with` the asset; the rest stays on `<key>`);
  export with no split when the owner owns all site generation is split by
  generation share (`export_degrades_by_generation_share:<key>`, first order:
  stored-energy export degrades too); a pay-as-produced / sleeved /
  as-consumed PPA, a CfD or a per-MWh-only EaaS on exactly one owner
  generator, and an owner generator's own vom / fuel line degrade with it;
  any other generation-linked line is a None line flagged
  `degradation_link_unknown:<key>` (never an undegraded number), unless none
  of its owner generators degrades.
  `energy_mwh` = the owner's GENERATORS' output for one year of the period
  (objective weights, which never carry the period's years), never storage.
* **The counterfactual (C13)** — only when the owner is the site party (it
  pays the bill): per period the tariff bill rated by `billing.rate_meter` on
  the served load (site-side electric loads' demand − the actual DSR shed per
  bus − the VoLL shed per load + the actual electric draw of non-owner site
  conversion Links — a heat pump, an electrolyser —
  `counterfactual_includes_conversion_load:<mwh>`; export 0; shed disclosed
  `load_shed_excluded:<mwh>`), plus what the Links on the way from the meter
  lose (`_efficiency_from_meter`; `counterfactual_includes_losses:<year>:<mwh a
  year>`; line losses are not in it, `counterfactual_without_line_losses`), the
  commodity on the meter basis (cross-checked
  against the ledger's `commodity_from_grid_side_generator` line to
  max(a cent, 1e-9 relative)) KEYED LIKE the actual commodity line, the
  owner's connection-fee lines copied, the cost lines of assets outside the
  owner's copied (a boiler's gas; not a product's buy-in or shortfall on a bus
  whose load it buys: the purchase replaces them,
  `counterfactual_purchase_replaces:<gens>`), and the lines of contracts that name none
  of the owner's assets copied (they would exist without the investment;
  flagged `counterfactual_keeps_contract:<id>`). Contracts on the owner's
  assets are absent. An owner conversion Link beside a non-electric site
  load (the owner's heat pump) → `counterfactual_not_established:
  owner_conversion_load` — unless every such load has a
  `CommercialConfig.reference_purchases` entry (H2e): the counterfactual then
  buys it, `counterfactual:purchase:<load>` = −Σ w·L/lhv × price per kg
  (base-year money, stream `fuel`), flagged `counterfactual_buys:<loads>`. A
  product Load (its bus carries a shortfall slack) with no reference purchase
  has nothing to buy in: its counterfactual is the site-today re-solve, so
  here it blocks as `counterfactual_not_established:
  product_load_needs_baseline` (`counterfactual_product_loads:<loads>`;
  grid-to-process ticket 11), never `owner_conversion_load`. A
  `CommercialConfig.co2_price` (REAL prices by year) adds `co2:purchase:<load>`
  = −kg × co2_t_per_kg × price, and with a `grid_t_per_mwh` a
  `co2:grid_import` line on BOTH sides (the actual import and the served load
  × intensity × price) unless the period is blocked, so only the difference
  counts. `_price_co2` prices them per OPERATING year: each year takes the
  last listed year at or before it, a template is split at each listed year
  inside its span (`co2_price_period:<year>:<listed year>:<price>`), and the
  first operating year (the COD year) must be covered, else
  `co2_price_year_uncovered:<year>`. The purchase reads the load as the LP
  solved it (`lp_demand_frame`) less its shed. Only loads the owner's
  conversion feeds need a purchase; a non-owner converter's is in the served
  load already. CO2 lines escalate at the case's inflation
  in a nominal case and not at all in a real one; their cost is avoided cash
  (`source_id` `co2_avoided_cash:*`; the report's `avoided_co2_cost`).
  On the site-today basis (`baseline`, owner decision 2026-10-15 (a)) the
  baseline buys what it sheds of a non-electric site load over the actual
  solve, priced and CO2-costed the same way; without a reference purchase
  such a load blocks (`counterfactual_baseline_unserved:<loads>`).
  `counterfactual_hash` = sha256[:16] of the tariff, the served load, the
  connection and the commodity, and the purchases and CO2 price when set.
* **The first-order bill effect of degradation (C5)** — per owner generator
  with a degradation entry: S = (counterfactual − actual) items billed per
  kWh on the import volume (energy, levies, certificates — by volume basis,
  not stream) + commodity, g = its share of on-site generation;
  `bill_degradation:<a>` = +S·g degrading with it and
  `bill_degradation_base:<a>` = −S·g (`source="degradation"`: value, never
  an asset cost in the LCOE): in operating year k they net −S·g·(1 − f_k). A
  negative S is flagged `degradation_bill_value_negative:<period>`.
* **Assets (C6; IC S0b S1, S2)** — every owner asset's investment comes
  from `asset_schema.access.upfront_parts` (the one accessor): its parts
  (`AssetFinance.parts`: a two-part battery's power and energy, else one
  `investment` part), each part's cost = its upfront per unit × the optimised
  capacity, `overnight_cost` their sum. A typed `overnight_cost` of 0 is an
  established 0. A cost the accessor back-calculates from the annuitised
  `capital_cost` is NOT established (it can include fixed O&M; rule C12):
  None, flagged `upfront_only_from_capital_cost:<a>`; the config's
  `discount_rate` is passed so the back-calculation is detected. The
  owner's PoC meter Links (import members, export Link) with no typed
  `overnight_cost` are not investments — no capex, no COD, no LP rate in the
  gate — flagged
  `meter_link_not_investment:<name>` (GS Q5: `single_owner` assigns them to
  the site party); a typed meter Link stays an asset.
* **Storage (the LCOS, owner decision 6)** — per owner storage asset on a
  site electric bus, `Template.storage[a]` = a `StorageYear`: the year's
  discharge and charge and the charging cost at what the site actually paid
  in the dispatch (`_storage_years`: the grid share of each interval's charge
  at the committed import price + the supply's price; the on-site-surplus
  share at the export revenue forgone), scaled by the annualise factor.
* **Dates, LP basis, hash** — `base_year` the modelled / first period year;
  each invested asset's COD from `fin.cod_by_asset`, else 1 January of its
  `build_year` (`cod_from_build_year:<a>`; PyPSA's 0 is absent — IC S0b S3);
  two CODs in one year are `cod_mismatch`; `case.cod` the earliest;
  `LpBasis` from the config and the assets' own `discount_rate`;
  `finance_case_hash`.
* **Staged builds (P5c; E2E plan §7.1, §7.4)** — when the invested assets'
  CODs differ, `case.asset_cod` names every one (network and extra assets);
  otherwise it is empty, so an unstaged case keeps its hash. A later stage's
  COD year must be its FIRST ACTIVE investment period (PyPSA's
  `get_active_assets`; an extra: the first period at or after its
  `build_year`), else `staged_cod_not_active_period:<a>`; a network asset
  built after the first period is held to the same rule whatever its COD; a
  single-period network has no period for a stage. An invested asset active
  in a modelled period and inactive in a later one is
  `asset_retires_in_horizon:<a>` (only the modelled periods count). A staged
  case whose first COD is before the first period (an asset in service
  before it) stays `cod_mismatch`. Vintage-bound parents that build in a
  later period stay `staged_build_vintage_bounds_not_supported`.
* **Extra (campus) assets, IC G2** — `extra_assets` (`ExtraOwnerAsset`s, a
  campus study's chosen equipment): each is one `AssetFinance` after the
  network assets (`campus:<kind>`, no carrier, overnight = Σ upfront per unit ×
  quantity, in the case's money: the caller converts), with one
  `extra_asset_fom:<name>` template line per period (Σ fom_share × overnight,
  `opex`, after the annualise scaling; a later stage's only from its own
  period); never in the counterfactual; COD by year against the case COD
  (`cod_from_build_year:<name>`, `cod_mismatch`; a later year is a stage
  under the staged-build rules); refused
  `extra_asset_duplicates_network_asset:<name>`, `extra_asset_duplicate:<name>`,
  `extra_asset_derived_upfront:<name>`; flagged
  `extra_asset_same_as_network_asset:<name>:<element>` when the network element it was drawn from has a cost
  too (both are counted), else `extra_asset_may_double_count:<name>` beside an owned network Transformer or
  Line.

Refusal vs None: a lossy PoC chain REFUSES the case (a counterfactual that
cannot be stated makes every return meaningless, and an empty one would read
as "no counterfactual" — incremental = total). Any other counterfactual term
that cannot be established (the commodity, the shed, other parties' site
generation, a hub allocation, a period the tariff cannot rate) is a `None`
line with its flag: the engine then reports the incremental cash
`not_established` with the reason (plan C12).

Imports no router.
"""
from __future__ import annotations

import calendar
import copy
import dataclasses
import hashlib
import json
import logging
import math
import re
from collections.abc import Collection, Sequence
from datetime import date

import numpy as np
import pandas as pd

from models.process_unit import product_roles
from services import fuel_curve
from services.adequacy.slack import lost_slack_name
from services.asset_schema import schema as _schema
from services.asset_schema.access import upfront_parts
from services.asset_schema.derive import has_parts, number
from services.commercial import billing as _billing
from services.commercial import contracts as _K
from services.commercial import lp_bindings as _lp
from services.commercial import participants as P
from services.commercial.lp_bindings import same_party
from services.finance import baseline_text as _baseline_text
from services.finance.case import (
    CONTRACT_CLASS, CONTRACT_MARKET_SOURCE, DEGRADATION_SOURCE, UPFRONT_FROM_CAPITAL_COST, AssetFinance, AssetPart,
    CampusSummary, ExtraOwnerAsset, FinanceCase, FinanceRefused, LpBasis, ProductShortfall, StorageYear, Template,
    TemplateLine,
)
from services.finance.cashflow import REFERENCE_CLASS, esc_class_for
from services.finance.degradation import GENERIC_LFP, DegradationParams
from services.finance.degradation import apply as apply_degradation
from services.finance.degradation import mean_depth
from services.finance.without_owner import without_owner_flag
from services.period_utils import active_assets, in_the_run, reads_otherwise
from services.results import battery_fade as _fade
from services.results import starts_flags as _starts_flags
from services.solver import battery_wear
from services.solver import line_losses as _line_losses
from services.solver.bess_roles import cells_wear
from services.solver.periodized_costs import basis_in_force
from services.results.case_money import extras_to_case_money, to_case_money, worth_naming

ANNUAL_TOL = 0.005                      # plan C3: within 0.5 % of a year
COMMODITY_TOL = 0.01                    # plan C13: the ledger cross-check, a cent …
COMMODITY_REL_TOL = 1e-9                # … or relative, for a large ledger (review round 1)
_EPS_MW = 1e-6
#: Contract MWh a year that need not have left the site in the same interval: rounding (E5-09).
UNMATCHED_MWH = 1.0
BUILD_YEAR_MIN, BUILD_YEAR_MAX = 1900, 2200     # a COD from build_year (S3): `currency_year`'s bounds

_CAPACITY_COLS = {"Generator": "p_nom", "StorageUnit": "p_nom", "Store": "e_nom", "Link": "p_nom",
                  "Line": "s_nom", "Transformer": "s_nom"}


_log = logging.getLogger(__name__)


def _num(x: float) -> str:
    """A flag's number: two decimals, trailing zeros dropped (168.0 → "168")."""
    return f"{x:.2f}".rstrip("0").rstrip(".")


def _fin(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _periods(n) -> list:
    if isinstance(n.snapshots, pd.MultiIndex):
        return [int(p) for p in n.snapshots.get_level_values(0).unique()]
    return [None]


def _key(p) -> str:
    return "_" if p is None else str(int(p))


def _mask(n, p) -> np.ndarray:
    if p is None:
        return np.ones(len(n.snapshots), dtype=bool)
    return np.asarray(n.snapshots.get_level_values(0)) == p


def _times(n, mask) -> pd.DatetimeIndex:
    s = n.snapshots[mask]
    return pd.DatetimeIndex(s.get_level_values(-1) if isinstance(s, pd.MultiIndex) else s)


def _series(n, frame_t: str, attr: str, name: str, static, mask=None) -> np.ndarray:
    """A component attribute per snapshot: the time-varying column where
    present, else the static value."""
    store = getattr(getattr(n, frame_t), attr, None)
    if store is not None and name in getattr(store, "columns", []):
        out = store[name].reindex(n.snapshots).to_numpy(dtype=float)
    else:
        out = np.full(len(n.snapshots), float(static))
    return out if mask is None else out[mask]


def _frame_of(component: str):
    return P._COMPONENT_FRAMES.get(component)


# ── owner ────────────────────────────────────────────────────────────────────

def _several_parties(vf) -> bool:
    """The site's cost is not one party's alone: a board split, or assets of more than one owner (a stated owner's
    case then counts only its own assets, while a solve's gap bounds the cost of the whole site)."""
    owners = {o.owner.strip().casefold() for o in vf.asset_owners if o.owner is not None}
    return bool(vf.splits) or len(owners) > 1


def _resolve_owner(vf, owner: str | None) -> tuple[str, list[tuple[str, str]]]:
    distinct: list[str] = []
    for o in vf.asset_owners:
        if not any(same_party(o.owner, d) for d in distinct):
            distinct.append(o.owner)
    if owner is None:
        if not distinct:
            raise FinanceRefused("owner_has_no_assets", "value_flows.asset_owners is empty")
        if len(distinct) > 1:
            raise FinanceRefused("owner_ambiguous",
                                 f"asset_owners name several owners {sorted(distinct)}: "
                                 "state the owner")
        owner = distinct[0]
    assets = [(o.component, o.asset_id) for o in vf.asset_owners if same_party(o.owner, owner)]
    if not assets:
        raise FinanceRefused("owner_has_no_assets", f"{owner!r} owns no asset in asset_owners")
    return P.canonical_party(owner, vf), assets


def _party_scope(ledger, vf, owner: str) -> tuple[tuple[str, str | None], ...]:
    """K4, with board splits only: for each participant other than `owner`,
    None when every ledger
    line of it runs with the owner and is established (so the owner case's
    cash with it, negated, is its whole cash), else the reason:
    `party_has_no_lines`, `party_lines_outside_owner_case` (a line with any
    other party, or with an unnamed one), `party_amount_unknown`."""
    if not vf.splits:
        return ()                               # a single-owner view, as before K4
    out: list[tuple[str, str | None]] = []
    every = [ln for lines in ledger.periods.values() for ln in lines]
    for part in vf.participants:
        if same_party(part.id, owner):
            continue
        mine = [ln for ln in every if same_party(ln.payer, part.id) or same_party(ln.payee, part.id)]
        if not mine:
            reason = "party_has_no_lines"
        elif any(not same_party(ln.payee if same_party(ln.payer, part.id) else ln.payer, owner)
                 for ln in mine):
            reason = "party_lines_outside_owner_case"
        elif any(ln.amount is None for ln in mine):
            reason = "party_amount_unknown"
        else:
            reason = None
        out.append((part.id, reason))
    return tuple(out)


# ── C3: the annual check ─────────────────────────────────────────────────────

def _period_year_and_hours(n, p) -> tuple[int, float, int]:
    """(the period's year, Σ objective weights, the weight-majority calendar
    year of its snapshots)."""
    m = _mask(n, p)
    w = n.snapshot_weightings.objective.to_numpy(dtype=float)[m]
    ts = _times(n, m)
    years = pd.Series(w).groupby(np.asarray(ts.year)).sum()
    majority = int(years.idxmax())
    return (majority if p is None else int(p)), float(w.sum()), majority


# ── the ledger → template lines ──────────────────────────────────────────────

def _contract_stream(inputs: P.LedgerInputs, source_id: str) -> str:
    cid, _, tail = source_id.rpartition(":")
    if tail == "unsettled":
        return "unsettled"
    try:
        return str(inputs.settlement[int(tail)].get("value_stream"))
    except (ValueError, IndexError):
        return tail


def _line_key(ln: P.ValueFlowLine, inputs: P.LedgerInputs) -> str:
    if ln.source == "contract":
        return f"contract:{ln.contract_id}:{_contract_stream(inputs, ln.source_id)}"
    return f"{ln.source}:{ln.source_id}"


def _owner_sign(ln: P.ValueFlowLine, owner: str) -> float | None:
    if same_party(ln.payee, owner):
        return 1.0
    if same_party(ln.payer, owner):
        return -1.0
    return None


def _esc(stream: str) -> str:
    try:
        return esc_class_for(stream)
    except ValueError:
        raise FinanceRefused(f"stream_unmapped:{stream}",
                             "a ledger stream with no escalation class") from None


def _indexed_price(c, year: int) -> float | None:
    """The money-year price the amount is proportional to: a fixed-price PPA
    settled on volume (pay-as-produced, as-consumed, sleeved energy)."""
    if getattr(c, "type", None) != "ppa" or c.kind == "baseload" or \
            getattr(c, "pricing", "fixed") != "fixed":
        return None
    return _K.indexed(c.price, c.indexation_pct_per_year, c.base_year, year)


def _settles_against_market(c) -> bool:
    """A financial or baseload PPA: its energy line is (price − ref) × q."""
    return getattr(c, "type", None) == "ppa" and (_K.is_financial_ppa(c) or c.kind == "baseload")


def _is_market_plus_premium(c) -> bool:
    return getattr(c, "type", None) == "ppa" and getattr(c, "pricing", "fixed") == "market_plus_premium"


def _is_difference_contract(c) -> bool:
    """A contract whose lines hold the market price: it grows with the market, the rest of the
    line with the contract (IPP ticket 01; baseload and market plus premium, E5-08)."""
    return c is not None and (getattr(c, "type", None) == "cfd" or _settles_against_market(c)
                              or _is_market_plus_premium(c))


def _difference_price(c, stream_p2: str, year: int) -> float | None:
    """The strike or price of a DIFFERENCE line ((price − ref) × q; IPP ticket 01): a
    financial or baseload PPA's energy line or a CfD's difference, indexed to the money
    year. None for any other line."""
    t = getattr(c, "type", None)
    if stream_p2 == "ppa_energy" and _settles_against_market(c):
        return _K.indexed(c.price, c.indexation_pct_per_year, c.base_year, year)
    if t == "cfd" and stream_p2 == "cfd_difference":
        return _K.indexed(c.strike, c.indexation_pct_per_year, c.base_year, year)
    return None


def _is_sale(c, stream_p2: str, owner: str) -> bool:
    """The line settles output the owner sells: a PPA's energy with the owner as its seller, or
    a CfD's difference with the owner as its generator (E5-01). A sleeving fee is a service
    somebody pays for, not a sale."""
    t = getattr(c, "type", None)
    if t == "ppa" and stream_p2 == "ppa_energy":
        return same_party(c.seller, owner)
    return t == "cfd" and stream_p2 == "cfd_difference" and same_party(c.generator_owner, owner)


def _contract_link(c, owner_gens: set[str]) -> tuple[bool, str | None, list[str]]:
    """(generation-linked, the degrading owner generator or None, the owner
    generators it names). A single-asset pay-as-produced, sleeved or
    as-consumed PPA, a single-asset CfD and a per-MWh-only EaaS on one asset
    degrade with that asset (as-consumed: first order — the consumed volume
    falls with the generation; WP4.6a review B8)."""
    if c is None:
        return False, None, []
    t = getattr(c, "type", None)
    assets = list(getattr(c, "asset_ids", []) or [])
    on_owner = [a for a in assets if a in owner_gens]
    if not on_owner:
        return False, None, []
    single = assets[0] if len(assets) == 1 else None
    if t == "ppa":
        if c.kind == "baseload":
            return False, None, on_owner            # financial: a fixed MW, not the output
        if c.kind in ("pay_as_produced", "sleeved", "as_consumed_btm"):
            return True, single, on_owner           # volume = the asset's (consumed) output
        return True, None, on_owner
    if t == "cfd":
        return True, single, on_owner               # difference × generation
    if t == "eaas" and getattr(c, "fee_eur_per_mwh", None) is not None:
        # Per MWh delivered: degrades with one asset when there is no fixed fee
        # beside it on the same line.
        fixed = getattr(c, "fee_eur_per_year", None) is not None
        return True, (None if fixed else single), on_owner
    return False, None, on_owner


def _degrades(fin, assets) -> bool:
    """Whether any of `assets` degrades (a missing entry counts: unknown)."""
    for a in assets:
        spec = fin.degradation_by_asset.get(a)
        if spec is None:
            return True
        vals = spec if isinstance(spec, list) else [spec]
        if any(float(v) != 0.0 for v in vals):
            return True
    return False


@dataclasses.dataclass
class _Acc:
    """Lines of one key in one period, summed."""

    stream: str
    esc_class: str
    amount: float | None
    source: str
    source_id: str
    tariff_item: str | None = None
    contract_id: str | None = None
    counterparty: str = "external"
    asset: str | None = None
    flags: list[str] = dataclasses.field(default_factory=list)
    # A contract line's owner-signed settled volume (MWh); None = unknown.
    qty: float | None = None

    def add(self, v: float | None, q: float | None = None) -> None:
        self.amount = None if (self.amount is None or v is None) else self.amount + v
        self.qty = None if (self.qty is None or q is None) else self.qty + q


def _could_involve(ln, owner: str, contracts: dict, owned_names: set[str]) -> bool:
    """A line with an unknown party: could the unknown party be the owner?
    A contract line — unless the contract is known, names none of the owner's
    assets and does not name the owner as a party; an asset line — when the
    asset is the owner's (or unnamed); any other line — yes (WP4.6a review B6)."""
    if ln.source == "contract":
        c = contracts.get(ln.contract_id)
        if c is None:
            return True
        if any(a in owned_names for a in (getattr(c, "asset_ids", None) or [])):
            return True
        try:
            parties = P._contract_parties(c)
        except AttributeError:
            return True
        return any(p is not None and same_party(p, owner) for _r, p in parties)
    if ln.source == "asset":
        return ln.asset is None or ln.asset in owned_names
    return True


def _owner_lines(ledger, inputs, owner: str, k: str, flags: list[str], *,
                 contracts: dict | None = None,
                 owned_names: set[str] | None = None) -> dict[str, _Acc]:
    """The owner's cash lines of period `k`, summed per key and signed from the
    owner. A line with an unknown party that could be the owner is a None
    line flagged `ledger_party_unknown:<key>` — never dropped (review B6)."""
    contracts = contracts or {}
    owned_names = owned_names or set()
    out: dict[str, _Acc] = {}
    for ln in ledger.periods.get(k, []):
        if ln.basis != "cash":
            continue                           # annuity / model_only: not converted (P3 pin)
        sign = _owner_sign(ln, owner)
        key = _line_key(ln, inputs)
        if sign is None:
            if (ln.payer is not None and ln.payee is not None) or \
                    not _could_involve(ln, owner, contracts, owned_names):
                continue                       # between other parties
            flags.append(f"ledger_party_unknown:{key}")
            v, other = None, (ln.payer or ln.payee or "unknown")
        else:
            v = None if ln.amount is None else sign * ln.amount
            other = ln.payer if sign > 0 else ln.payee
        q = _settled_qty(inputs, ln.source_id, owner) if ln.source == "contract" else None
        if key in out:
            out[key].add(v, q)
            out[key].flags += [f for f in ln.flags if f not in out[key].flags]
        else:
            esc = CONTRACT_CLASS if ln.source == "contract" else _esc(ln.value_stream)
            out[key] = _Acc(stream=ln.value_stream, esc_class=esc, amount=v, source=ln.source,
                            source_id=ln.source_id, tariff_item=ln.tariff_item,
                            contract_id=ln.contract_id, counterparty=other or "external",
                            asset=ln.asset, flags=list(ln.flags), qty=q)
    return out


def _settled_qty(inputs, source_id: str, owner: str) -> float | None:
    """The owner-signed MWh of the settlement line a contract ledger line came from: + when
    the owner is the contract's payee (the seller of a financial PPA, a CfD's generator owner).
    The sign follows the CONTRACT's direction, not the ledger leg's (a negative difference is
    booked with its payer and payee swapped)."""
    _cid, _, tail = source_id.rpartition(":")
    try:
        s = inputs.settlement[int(tail)]
    except (ValueError, IndexError):
        return None
    q = s.get("quantity_mwh")
    if q is None or not np.isfinite(q):
        return None
    if same_party(s.get("payee"), owner):
        return float(q)
    if same_party(s.get("payer"), owner):
        return -float(q)
    return None


def _contract_first_years(n, parsed, dates: dict[str, date], case_start: int
                          ) -> tuple[dict[str, int], list[str]]:
    """({contract: the first year its length counts}, flags) (E5-20): the year typed on it, else
    the first year of its plant, else the case's: a contract without plant, or on plant that
    already stands. Plant starts in its own COD year (`dates`: what the owner invests in), else in
    its build year (leased, or a third party's); a stage that builds nothing, or is switched off, does not count."""
    frames = {str(a): comp for comp in ("Generator", "Link", *_STORAGE_FRAMES)
              for a in getattr(n, _frame_of(comp)).index}
    years: dict[str, int] = {}
    flags: list[str] = []
    for c in parsed.contracts:
        if getattr(c, "tenor_years", None) is None:
            continue
        built = []
        for a in getattr(c, "asset_ids", None) or ():
            size = _built_capacity(n, frames[a], a) if a in frames else None
            if a in frames and not _switched_off(n, frames[a], a) and (size is None or size > _EPS_MW):
                own = dates[a].year if a in dates else _build_year(n, frames[a], a)
                built.append(own or 0)  # 0: it already stands
        plant = max(min(built, default=0), case_start)
        years[c.id] = plant if c.start_year is None else c.start_year
        # Years used up before the plant is there; plant that stood by then was used in them.
        if years[c.id] < min(built, default=0):
            flags.append(f"contract_years_before_plant:{c.id}:{min(built) - years[c.id]}")
    return years, flags


def _indexed_from_first_year(parsed, first_years: dict[str, int]):
    """`parsed` with each indexed contract that names no base year indexed from its first year
    (E5-20): there it pays the price typed on it. Without one `contracts.indexed` starts the price
    again in every period, and one modelled year grows it before the contract starts."""
    out = []
    for c in parsed.contracts:
        if c.id in first_years and getattr(c, "indexation_pct_per_year", 0.0) and c.base_year is None:
            if getattr(c, "changes_dispatch", False):
                raise FinanceRefused(f"contract_base_year_missing:{c.id}",
                                     f"Contract “{c.id}” is indexed and sets the dispatch, and its first "
                                     "year is not the only year modelled. Enter its base year (indexation).")
            c = c.model_copy(update={"base_year": first_years[c.id]})
        out.append(c)
    return parsed.model_copy(update={"contracts": out})


def _exported_under_contract(n, cfg, parsed, vf, fin, first_years: dict[str, int], *, result_df, years, base_year: int,
                             factors: dict[str, float], refuse: bool = True) -> dict:
    """{(contract, period): {year: market revenue}} of the physical PPAs whose seller also receives
    the export revenue of the same MWh (E5-09; `billing.exported_under_contract`), grown with the
    export price. Refused when they sell a buyer outside the site energy that did not leave it in
    the same interval (into a battery, or used on site): the case cannot say what it earned. With
    plant of several owners, the export of an interval is each one's by the ledger's own split. A year is None without
    a growth rate, a price per interval or a known flow, never a silent double payment. Left out: a baseload PPA
    (settled against the market), `as_consumed_btm` (paid only for what is not exported). `refuse` off:
    the flows are not the solve's (`battery_fade`), so energy that did not leave is no fault of the case."""
    from services.results.billing import exported_under_contract
    from services.results.value_flows import export_share

    items = parsed.import_tariff.items if parsed.import_tariff is not None else []
    if parsed.export_link not in n.links.index or not (
            parsed.export_price_ref is not None
            or any(i.measured_on in ("export", "net") for i in items)):
        return {}
    site = {*_lp.site_generators(n, parsed), *_lp.site_generating_links(n, parsed)}
    owners = {o.asset_id: o.owner for o in vf.asset_owners}
    receiver = {a: owners.get(a, parsed.site_party) if vf.export_revenue_to == "asset_owner"
                else parsed.site_party for a in site}
    twice = [c for c in parsed.contracts
             if c.type == "ppa" and c.kind in ("pay_as_produced", "sleeved")
             and not _K.is_financial_ppa(c)
             and any(a in site and same_party(c.seller, receiver[a]) for a in c.asset_ids)]
    if not twice:
        return {}
    price = _committed_price(n, parsed.export_link, _lp.links_record(n) or {})
    away = {c.id for c in twice if not same_party(c.buyer, parsed.site_party)}
    parties = {c.id: c.seller.strip().casefold() for c in twice}
    share = {who: np.ones(len(n.snapshots)) if vf.export_revenue_to != "asset_owner" else
             export_share(n, parsed, {a for a in site if same_party(receiver[a], who)},
                          rest=same_party(who, parsed.site_party)) for who in set(parties.values())}
    amounts, unmatched = exported_under_contract(
        n, cfg, contracts=twice, result_df=result_df, years=years,
        price=np.zeros(len(n.snapshots)) if price is None else -price,
        in_force=lambda c, y: 0 <= y - first_years[c.id] < c.tenor_years, outside=away,
        sellers={i: (who, share[who]) for i, who in parties.items()})
    gaps = {(i, p): v * factors["_" if p is None else str(p)] for (i, p), v in unmatched.items()
            if i in away}
    for p in {p for _i, p in gaps} if refuse else ():
        if sum(v for (_i, q), v in gaps.items() if q == p) > UNMATCHED_MWH:
            named = {i: v for (i, q), v in gaps.items() if q == p and v > 0}
            listed = [f"Contract “{i}” sells {v:,.0f} MWh a year" for i, v in sorted(named.items())[:5]]
            if len(named) > 5:
                listed.append("1 more contract sells energy" if len(named) == 6
                              else f"{len(named) - 5} more contracts sell energy")
            raise FinanceRefused(
                f"ppa_not_matched:{','.join(sorted(named))}",
                " and ".join(listed)
                + " that did not leave the site in the same hour, or that counts as another owner's "
                  "export, so the case cannot say what that energy earned. Settle the contract as financial, or lower the share of the "
                  "output it covers")
    growth = fin.escalation.get(REFERENCE_CLASS)
    return {key: {y: None if growth is None or price is None or not math.isfinite(v) else v * (1.0 + growth) ** (y - base_year)
                  for y, v in by_year.items()} for key, by_year in amounts.items()}


def _is_commodity(acc: _Acc) -> bool:
    return acc.source == "asset" and "commodity_from_grid_side_generator" in acc.flags


def _template_lines(accs: dict[str, _Acc], *, k: str, year: int, base_year: int, inputs, vf,
                    owner: str, owned: set[tuple[str, str]], owner_gens: set[str],
                    contracts: dict, fin, gen: dict[str, float | None],
                    site_gens: list[str], gen_links: list[str], flags: list[str],
                    other_output: Collection[tuple[str, str]] = (),
                    products: Collection[str] = (),
                    premium_years: dict | None = None,
                    exported: dict | None = None,
                    starts: dict[str, int] | None = None) -> list[TemplateLine]:
    """The owner's template lines of one period. `premium_years` is
    `billing.market_premium_years`' result, None without a market growth rate; `exported` is
    `_exported_under_contract`'s; `starts` names the contracts that do not start with the case.
    Money years (review B4):
    contract lines stay in the template's (the period year — P2 indexes their
    prices to it); every other line is in the BASE year (P2 does not escalate
    tariffs, connection fees, export prices or costs between periods)."""
    split = (inputs.export_split or {}).get(k) or {}
    owners = {(o.component, o.asset_id): o.owner for o in vf.asset_owners}
    lines: list[TemplateLine] = []
    for key, a in accs.items():
        base = dict(stream=a.stream, esc_class=a.esc_class, tariff_item=a.tariff_item,
                    counterparty=a.counterparty, source=a.source, source_id=a.source_id,
                    period=k)
        c = contracts.get(a.contract_id) if a.contract_id is not None else None
        if _is_difference_contract(c) and (a.source != "contract" or a.qty is None):
            # Its volume did not reach the line (an allocation split, an unknown leg): the
            # whole difference escalates in one class (gatekeeper, #461; disclosed).
            flags.append(f"difference_line_single_class:{key}")
        if a.source == "contract":
            linked, asset, on_owner = _contract_link(c, owner_gens)
            amount = a.amount
            if linked and asset is None:
                # Several assets, or a mixed fee: which generation scales it is
                # not known — a None line, never an undegraded number (C12,
                # review B8), unless none of its generators degrades.
                flags.append(f"degradation_link_unknown:{key}")
                if _degrades(fin, on_owner):
                    amount = None
            pct = getattr(c, "indexation_pct_per_year", None) if c is not None else None
            stream_p2 = key.rsplit(":", 1)[-1]
            price = _indexed_price(c, year) if stream_p2 == "ppa_energy" else None
            qty = None
            diff = _difference_price(c, stream_p2, year)
            if diff is not None:
                # Its legs escalate apart and solve_ppa scales the price leg only: both
                # need the volume; without it the line keeps no price (never a wrong
                # scaling).
                price, qty = (diff, a.qty) if a.qty is not None else (None, None)
            by_year: tuple[tuple[int, float], ...] = ()
            if stream_p2 == "ppa_energy" and _is_market_plus_premium(c) and amount is not None and a.qty:
                if premium_years is None:
                    flags.append(f"contract_market_growth_missing:{c.id}")
                    amount = None
                else:
                    # Owner-signed as the settled volume is.
                    by_year = tuple((y, math.copysign(1.0, a.qty) * v) for y, v in
                                    sorted(premium_years.get((c.id, None if k == "_" else int(k)), {}).items()))
                    if c.floor is not None or c.cap is not None:
                        flags.append(f"ppa_bounds_not_indexed:{c.id}")
                    if not by_year:
                        amount = None
            lines.append(TemplateLine(
                key=key, amount=amount, amount_by_year=by_year,
                contract_id=a.contract_id, degrades_with=asset,
                indexation=None if pct is None else float(pct) / 100.0,
                tenor_years=getattr(c, "tenor_years", None) if c is not None else None,
                start_year=(starts or {}).get(a.contract_id),
                price=price, price_qty_mwh=qty, sale=_is_sale(c, stream_p2, owner),
                changes_dispatch=bool(getattr(c, "changes_dispatch", False)), **base))
            if stream_p2 == "ppa_energy" and not linked and c is not None and c.kind != "baseload" \
                    and same_party(c.buyer, owner):
                # Someone else's plant: the payment, what the energy earns and the bill it saves all
                # stay at the modelled year's energy.
                flags.append(f"bought_energy_not_aged:{c.id}")
            earned = (exported or {}).get((a.contract_id, None if k == "_" else int(k))) \
                if stream_p2 == "ppa_energy" else None
            # Off for the seller, who receives the export revenue; the site that buys the energy
            # owns it, so what it earns is the site's. A buyer outside sells it outside the case.
            sign = 0.0 if earned is None else -1.0 if same_party(c.seller, owner) \
                else 1.0 if same_party(c.buyer, owner) and same_party(owner, inputs.site_party) else 0.0
            if sign < 0:
                flags.append(f"market_sales_less_contract:{c.id}")
            if sign:
                # E5-09: the same MWh earn the export price in the case. One price counts, the
                # contract's: the market's comes off here, as long as the contract runs, from
                # the market sales (`revenue_streams`: the market price × the rest).
                known = amount is not None and None not in earned.values()
                lines.append(TemplateLine(**{
                    **base, "key": f"{key}:market", "stream": "energy_export", "esc_class": REFERENCE_CLASS,
                    "source": CONTRACT_MARKET_SOURCE, "money_year": base_year,
                    "amount": sign * earned[min(earned)] if known else None,
                    "amount_by_year": tuple((y, sign * v) for y, v in sorted(earned.items())) if known else (),
                    "contract_id": a.contract_id, "degrades_with": asset, "sale": True,
                    "tenor_years": getattr(c, "tenor_years", None),
                    "start_year": (starts or {}).get(a.contract_id)}))
            continue
        base["money_year"] = base_year
        sid = "export_price" if a.source == "export_price" else a.source_id
        # The split was established for this source (possibly with no part
        # of the owner's generation in it).
        parts = split.get(sid) if a.source in ("export_price", "bill") else None
        has_split = parts is not None
        if has_split and a.amount is not None:
            # The export split per owner generator (C5): each part degrades
            # with its asset; the rest (storage export, no site generation,
            # other owners' assets) stays on the key.
            sign = 1.0 if a.source == "export_price" else -1.0
            rest = a.amount
            for akey, v in sorted(parts.items(), key=lambda kv: str(kv[0])):
                if akey is None or tuple(akey) not in owned or \
                        not same_party(owners.get(tuple(akey)), owner):
                    continue
                comp, name = tuple(akey)
                amt = sign * float(v)
                rest -= amt
                lines.append(TemplateLine(key=f"{key}:{name}", amount=amt,
                                          degrades_with=name if comp == "Generator" else None,
                                          **base))
            if abs(rest) > 1e-9:
                lines.append(TemplateLine(key=key, amount=rest, **base))
            continue
        if a.stream == "energy_export" and owner_gens and a.amount is not None:
            lines += _export_by_generation(key, a, base, fin=fin, gen=gen, site_gens=site_gens,
                                           gen_links=gen_links, owner_gens=owner_gens,
                                           flags=flags)
            continue
        degrades = None
        comp = a.source_id.split(":")[1] if a.source == "asset" and a.source_id.count(":") >= 2 else None
        if a.source == "asset" and not _is_commodity(a) and a.stream in ("vom", "fuel"):
            if comp == "Generator" and a.asset in owner_gens:
                degrades = a.asset                  # Σ w·p·mc of the asset itself
        lines.append(TemplateLine(key=key, amount=a.amount, degrades_with=degrades,
                                  product=a.asset in products,
                                  other_output=(comp, a.asset) in other_output, **base))
    return lines


def _export_by_generation(key: str, a: _Acc, base: dict, *, fin, gen, site_gens, gen_links,
                          owner_gens, flags) -> list[TemplateLine]:
    """An export line with no per-asset split (C5, review B8). No site
    generation in the period: storage export, nothing degrades. The owner owns
    ALL site generation (Generators only): the line is split by each
    generator's share of the period's generation, each part degrading with it
    — first order, stated (`export_degrades_by_generation_share:<key>`; export
    of stored energy is degraded with it). Otherwise (other parties'
    generation, a converting Link) a None line `degradation_link_unknown`,
    unless none of the owner's generators degrades."""
    site_owner = [g for g in site_gens if g in owner_gens]
    vals = [gen.get(g) for g in site_owner]
    if any(v is None for v in vals):
        flags.append(f"degradation_link_unknown:{key}")
        return [TemplateLine(key=key, amount=None, **base)]
    total = float(sum(vals))
    all_owned = set(site_gens) <= owner_gens and not gen_links
    if total <= 0.0 and all_owned:
        return [TemplateLine(key=key, amount=a.amount, **base)]
    if all_owned:
        flags.append(f"export_degrades_by_generation_share:{key}")
        return [TemplateLine(key=f"{key}:{g}", amount=a.amount * float(gen[g]) / total,
                             degrades_with=g, **base)
                for g in sorted(site_owner) if float(gen[g]) > 0.0]
    flags.append(f"degradation_link_unknown:{key}")
    amount = a.amount if not _degrades(fin, sorted(owner_gens)) else None
    return [TemplateLine(key=key, amount=amount, **base)]


# ── generation ───────────────────────────────────────────────────────────────

def _gen_frame(n, result_df) -> pd.DataFrame | None:
    p = result_df(n, "generators_t", "p") if result_df is not None else None
    if p is None:
        p = getattr(n.generators_t, "p", None)
    return p


def _template_factor(hours: float, majority: int, annualise: bool) -> float | None:
    """What a period's lines are multiplied by to be a year (C3): 1 where its hours are the year's, the scale to one
    with `annualise`, None where it is not a year and may not be scaled."""
    target = 8784.0 if calendar.isleap(majority) else 8760.0
    if abs(hours - target) <= ANNUAL_TOL * target:
        return 1.0
    return 8760.0 / hours if annualise and hours > 0 else None


def _annualised(mwh: dict[str, float | None], f: float) -> dict[str, float | None]:
    return {u: None if e is None else e * f for u, e in mwh.items()}


def _generation(n, result_df, names, mask) -> dict[str, float | None]:
    """Σ w·max(p, 0) per generator over the period (MWh); None when the
    generator has no solved column or a NaN in it — never a silent 0."""
    p = _gen_frame(n, result_df)
    w = n.snapshot_weightings.objective.to_numpy(dtype=float)[mask]
    out: dict[str, float | None] = {}
    for g in names:
        if p is None or g not in p.columns:
            out[g] = None
            continue
        v = p[g].reindex(n.snapshots).to_numpy(dtype=float)[mask]
        out[g] = None if np.isnan(v).any() else float((w * np.clip(v, 0.0, None)).sum())
    return out


#: Words in a carrier's name that say it is not electricity, beside `site_peak.NON_ELECTRIC_CARRIERS`.
_NOT_ELECTRICITY = frozenset({
    "steam", "hydrogen", "ammonia", "methane", "biomethane", "lng", "lpg", "fuel", "cooling", "cold", "ore"})
#: Bus units that count a quantity, not energy.
_MASS_OR_VOLUME = frozenset({"t", "t/h", "kt", "kg", "kg/h", "m3", "m3/h", "nm3", "nm3/h", "l", "l/h"})


def _makes_electricity(n, parsed, bus: str) -> bool | None:
    """Whether what a unit feeds into `bus` is electricity; None when the app does not know the
    bus's carrier or unit. A product bus or a carrier that names another energy is not
    (`site_peak.electric_bus`); a known electric carrier or the site bus's own is."""
    from services.adequacy.site_peak import NON_ELECTRIC_CARRIERS, bus_carrier, electric_bus
    from services.results.energy_flows import _is_energy_unit

    words = set(re.split(r"[^a-z0-9]+", bus_carrier(n, bus).casefold()))
    if not electric_bus(n, bus) or words & (_NOT_ELECTRICITY | {c.casefold() for c in NON_ELECTRIC_CARRIERS}):
        return False
    unit = n.buses.at[bus, "unit"] if "unit" in n.buses.columns else ""
    unit = "" if pd.isna(unit) else str(unit).strip()
    if unit.casefold() in _MASS_OR_VOLUME or unit.casefold().endswith("th"):    # MW_th: heat
        return False
    return True if _is_energy_unit(unit) and _lp._electric_bus_test(n, parsed)(bus) else None


def _output_buses(n, link: str) -> list[str]:
    """The buses a Link delivers to: a port with a negative efficiency in any hour draws."""
    row = n.links.loc[link]
    return [str(row[f"bus{k}"]) for k in range(1, 5)
            if str(row.get(f"bus{k}", "") or "") in n.buses.index
            and not _lp.link_negative(n, "efficiency" if k == 1 else f"efficiency{k}", link)]


def _other_output(n, parsed, owned) -> set[tuple[str, str]]:
    """The owned units that make something else than electricity (a boiler, an electrolyser, a
    hydrogen store), except what is part of making electricity (`TemplateLine.other_output`): the
    supply of a fuel an owned Link turns into it, and equipment whose product all returns as it (`_all_returns`)."""
    fuel = {str(n.links.at[k, "bus0"]) for k in _lp.site_generating_links(n, parsed) if ("Link", k) in owned}
    out = set()
    for comp, name in owned:
        df = n.static(comp)
        if name not in df.index:
            continue
        buses = _output_buses(n, name) if comp == "Link" else [str(df.at[name, "bus"])] if "bus" in df else []
        if buses and all(_makes_electricity(n, parsed, b) is False for b in buses) and \
                not (comp == "Generator" and buses[0] in fuel) and \
                (comp == "Generator" or not _all_returns(n, parsed, buses)):
            out.add((comp, name))
    return out


def _all_returns(n, parsed, buses: list[str]) -> bool:
    """Whether all that these buses take in returns as electricity (an electrolyser, a tank and a fuel
    cell without a hydrogen customer): followed from bus to bus through the Links, it reaches an electric
    bus, and on the way no demand, no sale and no store that ends fuller than it began."""
    ports = {}
    for name in in_the_run(n.links).index:
        into = {str(n.links.at[name, "bus0"])}
        out = set(_output_buses(n, name))
        into |= {str(n.links.at[name, f"bus{k}"]) for k in range(1, 5)
                 if str(n.links.at[name, f"bus{k}"] if f"bus{k}" in n.links else "") in n.buses.index} - out
        both = _lp.link_negative(n, "p_min_pu", name)
        ports[name] = (into | out, into | out) if both else (into, out)
    todo, seen, returns = list(buses), set(buses), False
    while todo:
        bus = todo.pop()
        for into, out in ports.values():
            for b in out if bus in into else ():
                if _makes_electricity(n, parsed, b):
                    returns = True
                elif b not in seen:
                    seen.add(b)
                    todo.append(b)
    return returns and not any(_leaves(n, b) for b in seen)


def _leaves(n, bus: str) -> bool:
    """Whether something is taken from the plant at this bus: a demand, a sale (a Generator that can
    run negative), or a Store left fuller than it began."""
    loads = in_the_run(n.loads[n.loads.bus == bus]).index
    if (n.get_switchable_as_dense("Load", "p_set")[loads].fillna(0.0) != 0.0).any(axis=None):
        return True
    for g in in_the_run(n.generators[n.generators.bus == bus]).index:
        low = n.generators_t.p_min_pu[g] if g in n.generators_t.p_min_pu else n.generators.at[g, "p_min_pu"]
        if n.generators.at[g, "sign"] < 0 or np.any(np.asarray(low, dtype=float) < 0):
            return True
    for s in in_the_run(n.stores[n.stores.bus == bus]).index:
        cyclic = n.stores.at[s, "e_cyclic"] or (n.has_periods and n.stores.at[s, "e_cyclic_per_period"])
        if not cyclic and s in n.stores_t.e and \
                n.stores_t.e[s].iloc[-1] > n.stores.at[s, "e_initial"] + _EPS_MW:
            return True
    return False


#: Product equipment uses more energy than on the comparison site above this factor (solver noise).
_MORE_ENERGY = 1.01
#: The share of the purchases below which product equipment does not take the LCOE away.
_SMALL_PURCHASE = 0.01
#: A size (MW, or MWh of a store) at or below this is a solver's residue, not a built unit.
_RESIDUE_MW = 1e-3


def _product_equipment(n, baseline, other_output, assets) -> tuple[str, ...]:
    """The owned units of `_other_output` this case pays for, or that use more energy than on the
    comparison site (`FinanceCase.product_equipment`); the analytic site and a case without one
    (`baseline` None) have none. A unit of almost no size is not built."""
    other_output = {(comp, k) for comp, k in other_output
                    if (built := _built_capacity(n, comp, k)) is None or built > _RESIDUE_MW}
    def used(net) -> dict[str, float]:
        w = net.snapshot_weightings.objective.to_numpy(dtype=float)
        p0 = net.links_t.p0
        return {k: float((w * np.clip(p0[k].to_numpy(dtype=float), 0.0, None)).sum())
                for comp, k in other_output if comp == "Link" and k in p0}

    bought = {a.name for a in assets if (a.component, a.name) in other_output and a.overnight_cost != 0.0}
    # So little that it is bought or not by the solver's precision alone: it stays in the cost, and the LCOE with it.
    costs = {(a.component, a.name): a.overnight_cost for a in assets}
    theirs = [costs[u] for u in costs if u in other_output and u[1] in bought]
    if None not in theirs and sum(theirs) < _SMALL_PURCHASE * sum(c or 0.0 for c in costs.values()):
        bought = set()
    here, site = used(n), used(baseline.network) if baseline is not None else {}
    # In total: a new unit that takes over an old one's work uses no more.
    more = sum(here.values()) > _MORE_ENERGY * sum(site.values()) + _EPS_MW
    return tuple(sorted(bought | ({k for k, e in here.items() if e > _MORE_ENERGY * site.get(k, 0.0) + _EPS_MW}
                                  if more else set())))


def _electricity(n, parsed, owned, generation: dict[str, float | None], mask) -> dict[str, float | None]:
    """The owner's electricity per unit over the period (MWh; None = not known), which the LCOE
    divides by (E5-02): its Generators on an electric bus and its Links that turn fuel into
    electricity (`lp_bindings.site_link_generation`). Left out: heat, hydrogen, ammonia and any other
    product or fuel, product buy-ins and shortfalls, and load shedding."""
    from services.adequacy.slack import slack_generator_mask
    from services.process_products import generator_role

    shed = set(n.generators.index[slack_generator_mask(n.generators)])
    out: dict[str, float | None] = {}
    for g, mwh in generation.items():
        if g not in n.generators.index or g in shed or generator_role(n, g)[0]:
            continue
        electric = _makes_electricity(n, parsed, str(n.generators.at[g, "bus"]))
        if electric is not False:
            out[g] = mwh if electric else None
    ports = _lp.site_generating_ports(n, parsed)
    links = _lp.site_link_generation(n, parsed, lambda k: getattr(n.links_t, f"p{k}", None))
    w = n.snapshot_weightings.objective.to_numpy(dtype=float)[mask]
    for name in links.columns:
        # Its ports are chosen by the carrier alone, so their buses' units are read here.
        kinds = {_makes_electricity(n, parsed, str(n.links.at[name, f"bus{k}"])) for k in ports[name]}
        if ("Link", name) not in owned or kinds == {False}:
            continue
        if kinds != {True}:
            out[name] = None
        else:
            v = links[name].to_numpy(dtype=float)[mask]
            out[name] = None if np.isnan(v).any() else float((w * np.clip(v, 0.0, None)).sum())
    return out


def _unknown_output(n, parsed, electricity) -> dict[str, str]:
    """Why each unit of `electricity` (dicts of `_electricity`, read on the same network `n`) reads None
    (`FinanceCase.unknown_output`)."""
    from services.finance.added_energy import FUEL_MIXED, OUTPUT_KIND_UNKNOWN

    links = _lp._converting_links(n, parsed)
    out = {}
    for u in {u for e in electricity for u, mwh in e.items() if mwh is None}:
        ports, mixed = links.get(u, ([], False))
        buses = [str(n.links.at[u, f"bus{k}"]) for k in ports]
        if u in n.generators.index:
            buses.append(str(n.generators.at[u, "bus"]))
        if any(_makes_electricity(n, parsed, b) is not True for b in buses):
            out[u] = OUTPUT_KIND_UNKNOWN
        elif mixed:
            out[u] = FUEL_MIXED
    return out


def _new_capacity_share(n, baseline) -> dict[str, float]:
    """The share of each owned unit's capacity the re-solved comparison site lacks: 1 for a new
    unit, 0 for one the site has, idle there or not. Empty on the analytic basis, whose site has
    none of them (`FinanceCase.new_capacity_share`)."""
    if baseline is None:
        return {}
    out = {name: 0.0 for _comp, name in baseline.plan.kept}
    out |= {name: 0.0 for _comp, name, _size in baseline.plan.fixed}
    for comp, name, keep in baseline.plan.removed:
        built = _built_capacity(n, comp, name)
        # Almost no size: not built, so nothing of it is new.
        out[name] = 1.0 if built is None else 1.0 - keep / built if built > _RESIDUE_MW else 0.0
    return out


def _site_generation(n, parsed, result_df, mask) -> float | None:
    """On-site electric generation of the period (MWh): the site's Generators
    and converting Links, the export split's definition; None when unknown."""
    gens = _lp.site_generators(n, parsed)
    vals = list(_generation(n, result_df, gens, mask).values())
    if any(v is None for v in vals):
        return None
    total = float(sum(vals))
    links = _lp.site_link_generation(n, parsed, lambda k: getattr(n.links_t, f"p{k}", None))
    if links is not None and not links.empty:
        w = n.snapshot_weightings.objective.to_numpy(dtype=float)[mask]
        arr = links.to_numpy(dtype=float)[mask]
        if np.isnan(arr).any():
            return None
        total += float((w[:, None] * np.clip(arr, 0.0, None)).sum())
    return total


# ── C13: the counterfactual ──────────────────────────────────────────────────

_SITE_TODAY_WAY_OUT = (". To get a case, enter the equipment the site already has, with an overnight cost of 0 and the "
                       "same owner. The app then compares with the site as it stands today.")
_NOT_BY_HOUR = "and the app does not calculate the site without the investment hour by hour"
#: Buses with a second way of other losses that are searched one by one; with more, each counts as unknown. The search
#: runs under the network lock.
_MAX_WAY_SEARCHES = 200


def _lossy_poc(why: str) -> FinanceRefused:
    return FinanceRefused("counterfactual_not_established:lossy_poc", why + _SITE_TODAY_WAY_OUT)


def _efficiency_from_meter(n, parsed, owned, load: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
    """What arrives at each bus of `load` (MW per snapshot there) per MW the meter bills, per snapshot; only the
    buses where that is not 1 (owner decision DC-LOSSES-1). The meter reads the import Link's withdrawal, so its own
    efficiency counts. Each period has the parts in service then."""
    out = {b: np.ones(len(n.snapshots)) for b in sorted(load)}
    for p in _periods(n):
        at = _mask(n, p)
        for b, eff in _efficiency_in_period(n, parsed, owned, load, p, at).items():
            out[b][at] = eff
    return {b: eff for b, eff in out.items() if not np.allclose(eff, 1.0, rtol=0.0, atol=1e-12)}


def _efficiency_in_period(n, parsed, owned, load, period, at) -> dict[str, np.ndarray]:
    """`_efficiency_from_meter` for the snapshots `at` of one period.

    The ways are those of the site without the owner's assets: lines, transformers and the Links between electric
    buses that the owner does not own and that have a size. An owner's part without losses changes no figure, so it
    counts where nothing else leads. A loss-free way wins if it can carry the load. Refused, since only a solve of
    that site would tell: ways with different losses, a lossy Link that can run backwards, a further output of a
    Link, and a load that only an owner's lossy Link or a conversion reaches. A bus no way reaches counts as
    loss-free."""
    one = np.ones(int(at.sum()))

    def in_service(comp, frame):
        df = getattr(n, frame)
        return in_the_run(df) if period is None else df[active_assets(n, comp, int(period)).reindex(df.index)]

    links = in_service("Link", "links")

    def series(attr, link):
        return _series(n, "links_t", attr, link, n.links.at[link, attr])[at]

    def size(comp, name):
        return _built_capacity(n, comp, name) or 0.0

    def same(a, b):
        return a is not None and bool(np.allclose(a, b, rtol=0.0, atol=1e-12))

    def a_share(eff):
        return bool(np.all((eff > 0.0) & np.isfinite(eff)))

    members = [m for m in _lp.import_links(parsed) if m in links.index and size("Link", m) > _EPS_MW]
    # An import Link the owner builds is not there without the investment; an uncosted one is the connection.
    built = {m for m in members if ("Link", m) in owned} - set(_uncosted_meter_links(n, parsed, owned))
    there = [m for m in members if m not in built] or members
    imports = [series("efficiency", m) for m in there] or [one]
    if built == set(members) and not all(same(e, one) for e in imports):
        raise _lossy_poc("only an import link the owner builds, one that loses energy, leads to the "
                         "site: without the owner's assets it has no supply")
    if not all(same(e, imports[0]) for e in imports) or not a_share(imports[0]):
        raise _lossy_poc("the import links lose different shares of what they carry: how the "
                         f"import splits between them is not known, {_NOT_BY_HOUR}")

    electric = _lp._electric_bus_test(n, parsed)
    meter = set(_lp.import_links(parsed)) | ({parsed.export_link} if parsed.export_link else set())
    # (from, to, efficiency or None where it is no fixed share, the owner's, between electric buses, MW it carries)
    edges: list[tuple[str, str, np.ndarray | None, bool, bool, np.ndarray]] = []
    for comp, frame in (("Line", "lines"), ("Transformer", "transformers")):
        df = in_service(comp, frame)
        for name in df.index:
            a, b = str(df.at[name, "bus0"]), str(df.at[name, "bus1"])
            mw = size(comp, name) * _series(n, f"{frame}_t", "s_max_pu", name, df.at[name, "s_max_pu"])[at]
            edges += [(x, y, one, (comp, str(name)) in owned, True, mw) for x, y in ((a, b), (b, a))]
    for name in links.index:
        if name in meter:
            continue
        a, b = str(links.at[name, "bus0"]), str(links.at[name, "bus1"])
        eff: np.ndarray | None = series("efficiency", name)
        back = -series("p_min_pu", name)
        both = bool(np.any(back > 0.0))
        if not same(eff, one) and (both or not a_share(eff)):
            eff = None
        mw, mine = size("Link", name), ("Link", str(name)) in owned
        kind = (eff, mine, electric(a) and electric(b))
        edges += [(a, b, *kind, mw * series("p_max_pu", name))] + ([(b, a, *kind, mw * back)] if both else [])
        edges += [(a, c, None, mine, electric(a), mw * series("p_max_pu", name)) for c in _further_outputs(n, name)
                  if electric(c)]
    edges = [e for e in edges if np.any(e[5] > _EPS_MW)]

    def leaving(among) -> dict[str, list]:
        out: dict[str, list] = {}
        for e in among:
            out.setdefault(e[0], []).append(e)
        return out

    def reach(among: dict[str, list], starts, closed=frozenset()) -> set[str]:
        seen, todo = set(), [b for b in starts if b not in closed]
        while todo:
            bus = todo.pop()
            if bus not in seen:
                seen.add(bus)
                todo += [e[1] for e in among.get(bus, ()) if e[1] not in closed]
        return seen

    starts = [str(n.links.at[m, "bus1"]) for m in there]

    def ways(among) -> tuple[dict[str, np.ndarray | None], set[str]]:
        """The share that arrives at each bus `among` reaches, and the buses where it depends on the flow."""
        free = [e for e in among if same(e[2], one)]
        clean, by_bus = reach(leaving(free), starts), leaving(among)
        share: dict[str, np.ndarray | None] = dict.fromkeys(clean, one)
        todo = list(clean)
        while todo:
            bus = todo.pop()
            for a, b, eff, *_ in by_bus.get(bus, ()):
                if b not in share:
                    share[b] = None if eff is None or share[a] is None else share[a] * eff
                    todo.append(b)
        # The loss-free ways that carry the whole load, metered: behind a narrower one a lossy way may run beside it.
        need = sum((mw[at] / (1.0 if share.get(b) is None else share[b]) for b, mw in load.items()), 0.0 * one)
        width: dict[tuple[str, str], np.ndarray] = {}
        for a, b, _eff, _mine, _el, mw in free:
            width[a, b] = width.get((a, b), 0.0) + mw
        wide = reach(leaving(e for e in free if np.all(width[e[0], e[1]] >= need - _EPS_MW)), starts)
        # A bus with a second way (one that does not pass the bus itself) of other losses, and all behind it.
        second: dict[str, set[str]] = {}
        for a, b, eff, *_ in among:
            if a in share and b not in wide and (eff is None or share[a] is None or not same(share[b], share[a] * eff)):
                second.setdefault(b, set()).add(a)
        unsure = {b for b, froms in second.items()
                  if len(second) > _MAX_WAY_SEARCHES or froms & reach(by_bus, starts, {b})}
        return share, reach(by_bus, unsure, wide)

    share, unsure = ways([e for e in edges if not e[3] and e[4]])
    unowned = reach(leaving(e for e in edges if not e[3]), starts)
    anyway = reach(leaving(edges), starts)
    with_free, unsure_free = ways([e for e in edges if same(e[2], one) or (not e[3] and e[4])])
    out: dict[str, np.ndarray] = {}
    for b in sorted(load):
        if b not in share and b in with_free:
            way, depends = with_free[b], b in unsure_free
        else:
            way, depends = share.get(b, one), b in unsure or (b not in share and b in unowned)
        if depends or way is None:
            raise _lossy_poc(f"what is lost between the meter and “{b}” depends on the way the "
                             f"power takes, {_NOT_BY_HOUR}")
        if b not in share and b not in with_free and b in anyway:
            raise _lossy_poc(f"only a link of the owner that loses energy leads to “{b}”: the site "
                             "without the owner's assets has no way to supply it")
        out[b] = imports[0] * way
    return out


def _further_outputs(n, link) -> list[str]:
    """The buses beyond ``bus1`` that a Link delivers to (an input has a negative efficiency)."""
    row = n.links.loc[link]
    ports = [c[3:] for c in n.links.columns if re.fullmatch("bus[0-9]+", c) and int(c[3:]) > 1]
    return [str(row[f"bus{k}"]) for k in ports
            if str(row[f"bus{k}"]).strip() not in ("", "nan")
            and np.any(_series(n, "links_t", f"efficiency{k}", link, row.get(f"efficiency{k}", 0.0)) > 0.0)]


def _loses_on_the_way(n, commercial) -> bool:
    """Whether a Link between two electric buses loses energy, so the site without the investment may now buy that
    loss (or have a figure at all: it was refused): for the case's staleness key."""
    if not isinstance(commercial, dict) or not commercial.get("value_flows"):
        return False
    electric = _lp._electric_bus_test(n, _lp._parse(commercial))
    links = in_the_run(n.links)
    return any(np.any(_series(n, "links_t", "efficiency", w, links.at[w, "efficiency"]) != 1.0) if electric(b) else
               any(map(electric, _further_outputs(n, w)))
               for w, a, b in zip(links.index, links["bus0"].astype(str), links["bus1"].astype(str)) if electric(a))


def _shed_most_lossy_first(load: np.ndarray, efficiency: np.ndarray, excess: np.ndarray) -> np.ndarray:
    """The load shed (MW per snapshot, at the load) to take `excess` off the meter. `load` and `efficiency` are one
    row per bus. At one VoLL the load behind the largest losses goes first, as a solve would choose: it frees most
    import per MWh shed."""
    order = np.argsort(efficiency, axis=0, kind="stable")
    eff = np.take_along_axis(efficiency, order, axis=0)
    metered = np.take_along_axis(load, order, axis=0) / eff
    before = np.cumsum(metered, axis=0) - metered
    return (np.clip(excess - before, 0.0, metered) * eff).sum(axis=0)


def _site_loads(n, parsed, sides) -> list[str]:
    electric = _lp._electric_bus_test(n, parsed)
    return [str(ld) for ld in in_the_run(n.loads).index
            if str(n.loads.at[ld, "bus"]) in sides.site and electric(str(n.loads.at[ld, "bus"]))]


#: The flags `_no_load_flag` adds; `_canon` leaves them out of the case hash.
_NO_LOAD_FLAGS = frozenset(_baseline_text.NO_LOAD_BASIS)
#: The supply rows a site-today baseline can keep (template-e2e 64).
_SUPPLY_COMPONENTS = ("Generator", "StorageUnit", "Store")


def _no_load_flag(n, plan=None) -> str | None:
    """A plant with no Load has no energy bill to compare with (owner decision
    TRIAGE-1201, template-e2e 64); the same rule as the registry's `no_load`
    (`flow_scope.no_load_plant`: the network has no Load). It is compared with
    no plant: on the analytic basis, and on the site-today basis when the
    baseline keeps no supply asset. A baseline that keeps one (an owned
    existing row, or an extendable row at a size above zero) is compared with
    the existing equipment only. None for a network with a Load."""
    if not in_the_run(n.loads).empty:
        return None
    # `plan.fixed` holds every owned extendable row at its kept size, so a removed
    # build with a size kept above zero is counted here too.
    if plan is not None and (any(c in _SUPPLY_COMPONENTS for c, _ in plan.kept)
                             or any(c in _SUPPLY_COMPONENTS and k > 0.0 for c, _, k in plan.fixed)):
        return "counterfactual_existing_only"
    return "counterfactual_no_plant"


def _later_build_year(n, comp: str, name: str, first) -> tuple[int, float] | None:
    """(build year, capacity) of the first capacity `name` builds in a build
    year after the `first` period through vintage bounds, or None. The bounds
    clone the parent once per build year for the solve and fold the clones
    back into the parent row afterwards, so the parent's own `build_year`
    does not show a later build; the per-build-year breakdown in
    `n.meta["vintage_results"]` does (`vintage_service`, P5a H1). A single
    build that stays active across several periods is one build year, not a
    staged build."""
    meta = getattr(n, "meta", None)
    root = meta.get("vintage_results") if isinstance(meta, dict) else None
    by_class = root.get(comp) if isinstance(root, dict) else None
    entry = by_class.get(str(name)) if isinstance(by_class, dict) else None
    builds = entry.get("periods") if isinstance(entry, dict) else None   # one per build year
    for build in sorted((b for b in builds or () if isinstance(b, dict)),
                        key=lambda b: _fin(b.get("build_year")) or 0.0):
        year, built = _fin(build.get("build_year")), _fin(build.get("p_nom_opt"))
        if year is not None and built is not None and year > first and built > 1e-6:
            return int(year), built
    return None


def _served_load(n, cfg, loads: list[str], lost_load) -> tuple[np.ndarray, np.ndarray,
                                                                  list[str]]:
    """(served load MW, shed MW, reasons it is not established) per snapshot."""
    from services.commercial import settlement_inputs as _SI

    from services.adequacy.demand import lp_demand_frame

    # The demand as the LP saw it: `load_scalers` scale it for the solve
    # only, and `p_set` is restored afterwards (P5a, H2).
    frame = lp_demand_frame(n, cfg)
    demand = np.zeros(len(n.snapshots))
    for ld in loads:
        if frame is not None and ld in frame.columns:
            demand += frame[ld].reindex(n.snapshots).to_numpy(dtype=float)
        else:
            demand += float(n.loads.at[ld, "p_set"])
    shed = np.zeros(len(n.snapshots))
    reasons: list[str] = []
    buses = {str(n.loads.at[ld, "bus"]) for ld in loads}
    dsr_frame = n.buses_t.get(_SI.DSR_ATTR) if hasattr(n.buses_t, "get") else None
    if dsr_frame is not None and not dsr_frame.empty:
        dsr, _f = _SI.dsr_activation(n)
        if dsr is None:
            reasons.append("dsr_shed_unknown")
        else:
            for b in dsr.columns:
                if str(b) in buses:
                    shed += np.clip(dsr[b].to_numpy(dtype=float), 0.0, None)
    elif float(getattr(cfg, "dsr_price_eur_per_mwh", 0.0) or 0.0) > 0 and \
            float(getattr(cfg, "dsr_share_of_load", 0.0) or 0.0) > 0 and \
            buses & {str(b) for b in (getattr(cfg, "dsr_buses", None) or [])}:
        reasons.append("dsr_shed_unknown")          # DSR configured, no committed record
    ll = (lost_load or {}).get("lost_load_t") if isinstance(lost_load, dict) else None
    if ll is not None and not getattr(ll, "empty", True):
        for ld in loads:
            if ld in ll.columns:
                shed += np.clip(ll[ld].reindex(n.snapshots).fillna(0.0).to_numpy(dtype=float),
                                0.0, None)
    elif float(getattr(cfg, "voll", 0.0) or 0.0) > 0 and lost_load is None:
        reasons.append("voll_shed_unknown")         # VoLL slacks, no capture handed in
    return np.clip(demand - shed, 0.0, None), shed, reasons


def _is_sink(n, g: str) -> bool:
    """An uncosted export sink: it never supplies (p_max_pu 0), absorbs
    (p_min_pu < 0) and costs nothing (WP4.0 review B1)."""
    row = n.generators.loc[g]
    pmax = _series(n, "generators_t", "p_max_pu", g, row["p_max_pu"])
    pmin = _series(n, "generators_t", "p_min_pu", g, row["p_min_pu"])
    mc = _series(n, "generators_t", "marginal_cost", g, row["marginal_cost"])
    return bool(np.all(pmax <= 0.0) and np.any(pmin < 0.0) and np.all(mc == 0.0))


def _supply(n, parsed, sides) -> tuple[list[str], str | None]:
    """(the priced grid-side supply generators, why the commodity price is not
    established or None)."""
    gens = [str(g) for g in in_the_run(n.generators).index
            if str(n.generators.at[g, "bus"]) in sides.grid and not _is_sink(n, str(g))]
    if not gens:
        return [], None
    quad = "marginal_cost_quadratic"
    for g in gens:
        q = _series(n, "generators_t", quad, g, n.generators.at[g, quad]) \
            if quad in n.generators.columns else np.zeros(1)
        if np.any(q != 0.0):
            return gens, "quadratic_cost"
    mcs = [_series(n, "generators_t", "marginal_cost", g, n.generators.at[g, "marginal_cost"])
           for g in gens]
    if any(not np.allclose(m, mcs[0]) for m in mcs[1:]):
        return gens, "several_priced_generators"
    return gens, None


def _supply_capacity(n, gens: list[str]) -> np.ndarray:
    cap = np.zeros(len(n.snapshots))
    for g in gens:
        if _switched_off(n, "Generator", g):
            continue
        pn = _fin(n.generators.at[g, "p_nom_opt"]) if "p_nom_opt" in n.generators.columns \
            else None
        pn = pn if pn is not None else float(n.generators.at[g, "p_nom"])
        cap += pn * _series(n, "generators_t", "p_max_pu", g, n.generators.at[g, "p_max_pu"])
    return cap


def _non_owner_site_assets(n, parsed, sides, owned: set[tuple[str, str]]) -> list[str]:
    """Site-side generation and storage the owner does not own: the served-load
    meter removes it too, so the counterfactual would not be 'the site
    without the owner's assets'."""
    out = [f"Generator:{g}" for g in _lp.site_generators(n, parsed)
           if ("Generator", g) not in owned and not _switched_off(n, "Generator", g)]
    for comp, frame in (("StorageUnit", "storage_units"), ("Store", "stores")):
        df = in_the_run(getattr(n, frame))
        for name in df.index:
            if str(df.at[name, "bus"]) in sides.site and (comp, str(name)) not in owned:
                out.append(f"{comp}:{name}")
    for link in _lp.site_generating_links(n, parsed):
        if ("Link", str(link)) not in owned and not _switched_off(n, "Link", str(link)):
            out.append(f"Link:{link}")
    return sorted(out)


def _conversion_draw(n, parsed, sides, owned
                     ) -> tuple[np.ndarray, dict[str, np.ndarray], list[str], list[str], bool]:
    """Site conversion load (review B2): the electric draw of site Links that
    take site electricity into a non-electric bus (a heat pump, an
    electrolyser) — Σ over their ports on site-side electric buses of p_k
    (PyPSA: + = withdrawn from the bus). Returns (the non-owner Links' draw MW
    per snapshot, the same per bus, those Links, the OWNER's such Links, whether a draw is
    unknown). Meter Links and converting (generating) Links are not load."""
    electric = _lp._electric_bus_test(n, parsed)
    meter = set(_lp.import_links(parsed)) | ({parsed.export_link} if parsed.export_link else set())
    generating = set(_lp.site_generating_links(n, parsed))
    draw = np.zeros(len(n.snapshots))
    by_bus: dict[str, np.ndarray] = {}
    names: list[str] = []
    owner: list[str] = []
    unknown = False
    for link in in_the_run(n.links).index:
        name = str(link)
        if name in meter or name in generating:
            continue
        ports = []
        for k in range(5):
            col = f"bus{k}"
            if col in n.links.columns:
                b = str(n.links.at[name, col]).strip()
                if b and b != "nan":
                    ports.append((k, b))
        e_ports = [k for k, b in ports if b in sides.site and electric(b)]
        if not e_ports or all(electric(b) for _k, b in ports):
            continue                              # no site electric port, or a plain branch
        if ("Link", name) in owned:
            owner.append(name)
            continue
        tot = np.zeros(len(n.snapshots))
        at_bus: list[tuple[str, np.ndarray]] = []
        for k in e_ports:
            df = getattr(n.links_t, f"p{k}", None)
            if df is None or name not in getattr(df, "columns", []):
                unknown = True
                break
            at_bus.append((dict(ports)[k], df[name].reindex(n.snapshots).to_numpy(dtype=float)))
            tot += at_bus[-1][1]
        else:
            if np.isnan(tot).any():
                unknown = True
                continue
            draw += tot
            for b, mw in at_bus:
                by_bus[b] = by_bus.get(b, 0.0) + mw
            names.append(name)
    return draw, by_bus, sorted(names), sorted(owner), unknown


def _s_items(tariff) -> set[str]:
    """The C5 S items (review B7): billed per kWh on the IMPORT volume (an
    import or net meter, a cost) — energy, levies, certificates alike; demand,
    capacity and fixed charges are shaved by storage / the peak, not in
    proportion to the generation, so they do not degrade with it."""
    if tariff is None:
        return set()
    return {it.id for it in tariff.items
            if it.unit == "per_kwh" and it.measured_on in ("import", "net")
            and it.direction == "cost"}


def _monthly_items(tariff) -> dict[str, bool]:
    """Items billed per month on a peak (demand charges, ratchets; P3's
    `demand_charge` stream) → whether their periods are restricted to some
    months (then an annualised partial year cannot say what the other months
    bill)."""
    if tariff is None:
        return {}
    return {it.id: _lp.month_restricted(it)
            for it in tariff.items
            if it.kind == "demand" or (it.measured_on == "peak_import" and it.kind != "capacity")}


def _month_shares(n, parsed, fin) -> dict:
    """{period: {billing month: months it stands for}} by which the case counts
    a monthly-billed item: the solve's own rule (`lp_bindings.month_shares`).
    A period that leaves out calendar months is in it only with `annualise`;
    one that holds them all and touches a thirteenth month (a year read on
    another clock) always: a year has twelve demand charges."""
    months = _lp.local_months(n, parsed)
    w = n.snapshot_weightings.objective.to_numpy(dtype=float)
    out = {}
    for p in _periods(n):
        m = _mask(n, p)
        shares = _lp.month_shares(months[m], w[m])
        if shares and (fin.annualise or _lp.all_months(shares)):
            out[p] = shares
    return out


def _months_of(n, parsed, fin) -> tuple[dict, dict]:
    """What every `value_flow_ledger` of a case counts its monthly items by (its `month_shares`)."""
    return _month_shares(n, parsed, fin), _monthly_items(parsed.import_tariff)


def _demand_months_recounted(n, commercial, finance) -> bool:
    """Whether the case's demand charge differs from what it was before it
    shared the twelve months as the solve does (12 / the modelled months each,
    thirteen for a year that touches a thirteenth, and without `annualise` a
    figure from twelve labels of which one is a month twice; an item that lists
    all twelve months had none for a partial year): for its staleness key."""
    from models.finance import FinanceInputs

    if finance is None or not _lp.has_import_tariff(commercial):
        return False
    parsed = _lp._parse(commercial)
    monthly = _monthly_items(parsed.import_tariff)
    for it in parsed.import_tariff.items if monthly else ():
        if not any(r for per in it.periods for r in (per.rate, *(per.tier_rates or ()))) and not any(
                t.rate for t in it.tiers or ()):
            monthly.pop(it.id, None)  # charges nothing, then as now
    if not monthly:
        return False
    lists_all = any(monthly.get(it.id) is False and any(per.months for per in it.periods)
                    for it in parsed.import_tariff.items)
    if not FinanceInputs.model_validate(finance).annualise:
        months = _lp.local_months(n, parsed)
        for p in _periods(n):
            labels = set(months[_mask(n, p)])
            if len(labels) >= 12 and not _lp.all_months(labels):
                return True
    shares = _month_shares(n, parsed, FinanceInputs.model_validate(finance))
    for by_month in shares.values():
        full = _lp.all_months(by_month)
        if lists_all and not full:
            return True
        before = 1.0 if full else 12.0 / len(by_month)
        if (full or not all(monthly.values())) and any(
                abs(f - before) > 1e-9 for f in by_month.values()):
            return True
    return False


def _shares_text(shares: dict[str, float]) -> str:
    """The factors for a flag: one number when every month counts alike."""
    alike = {_num(f) for f in shares.values()} or {"1"}
    return alike.pop() if len(alike) == 1 else ",".join(f"{m}={_num(f)}" for m, f in shares.items())


def _c5_pair(g: str, s: float | None, share: float | None, k: str, base_year: int,
             flags: list[str]) -> tuple[TemplateLine, TemplateLine]:
    """The first-order bill effect of `g`'s degradation (C5): +S·g degrading
    with it and −S·g not; in operating year k they net −S·g·(1 − f_k). Marked
    `DEGRADATION_SOURCE` (value, never the investment's own cost — review
    B1). A negative S (the generation RAISES the volume bill) is flagged."""
    v = None if (s is None or share is None) else s * share
    if s is not None and s < 0:
        flags.append(f"degradation_bill_value_negative:{k}")
    common = dict(stream="energy_import", esc_class="tariff", source=DEGRADATION_SOURCE,
                  source_id=g, period=k, money_year=base_year)
    return (TemplateLine(key=f"bill_degradation:{g}", amount=v, degrades_with=g, **common),
            TemplateLine(key=f"bill_degradation_base:{g}", amount=None if v is None else -v,
                         **common))


def _split_c5_pairs(g: str, share: float | None, actual: list[TemplateLine],
                    cf: list[TemplateLine], vf, site: str, s_items: set[str], k: str,
                    base_year: int) -> list[TemplateLine]:
    """K4: the split parties' part of `g`'s C5 bill effect. As `g` degrades,
    the bill the owner (the site) pays rises, and so does each party's
    recharge of it: per party q, S_q = Σ over the S items split to q of q's
    share × (counterfactual − actual) item cost; a pair −S_q·g degrading and
    +S_q·g not (counterparty q), netting +S_q·g·(1 − f_k) to the owner. An
    item with no actual line costs 0 (the ledger drops zero legs, keeps
    None)."""
    act = {ln.key: ln.amount for ln in actual}
    cfv = {ln.key: ln.amount for ln in cf}
    s_q: dict[str, float | None] = {}
    for item in sorted(s_items):
        for q, q_share in _split_recharges(vf, item, site):
            a, c = act.get(f"bill:{item}", 0.0), cfv.get(f"bill:{item}")
            prev = s_q.get(q, 0.0)
            # Owner-signed lines: (actual − counterfactual) = cf cost − actual cost.
            s_q[q] = None if None in (prev, a, c) else prev + q_share * (a - c)
    out: list[TemplateLine] = []
    for q, sv in sorted(s_q.items()):
        v = None if (sv is None or share is None) else sv * share
        common = dict(stream="energy_import", esc_class="tariff", source=DEGRADATION_SOURCE,
                      source_id=g, period=k, money_year=base_year, counterparty=q)
        out += [TemplateLine(key=f"split_degradation:{g}:{q}", amount=None if v is None else -v,
                             degrades_with=g, **common),
                TemplateLine(key=f"split_degradation_base:{g}:{q}", amount=v, **common)]
    return out


def _cf_none(key: str, flag: str, k: str, base_year: int) -> TemplateLine:
    return TemplateLine(key=key, stream="other", amount=None, esc_class="tariff",
                        source="counterfactual", source_id=flag, period=k, money_year=base_year)


def _asset_of(a: _Acc) -> tuple[str, str] | None:
    """(component, name) of an `asset:<stream>:<Component>:<name>` line."""
    parts = a.source_id.split(":", 2)
    return (parts[1], parts[2]) if len(parts) == 3 else None


def _import_capacity(n, parsed) -> np.ndarray:
    """What the connection carries per snapshot (MW): each import Link's size
    (`p_nom_opt`, else `p_nom`) × its `p_max_pu`, capped hour by hour by the
    energization schedule (`energization.capped_mw`, the solve's own rule) and,
    on the PoC, by the connection agreement's cap (`agreement_import_cap_mw`:
    a non-firm cap, a closed connection before `available_from`; both are
    undone after the solve, so the network alone does not show them)."""
    from services.adequacy import energization as _E
    from services.commercial import connection as _C

    cap = np.zeros(len(n.snapshots))
    for m in _lp.import_links(parsed):
        if m not in n.links.index or _switched_off(n, "Link", m):
            continue
        pn = _fin(n.links.at[m, "p_nom_opt"]) if "p_nom_opt" in n.links.columns else None
        pn = pn if pn is not None else float(n.links.at[m, "p_nom"])
        carried = _E.capped_mw(n, m, pn * _series(n, "links_t", "p_max_pu", m,
                                                   n.links.at[m, "p_max_pu"]))
        if m == parsed.poc_link and parsed.connection is not None:
            carried = np.minimum(carried, _C.agreement_import_cap_mw(
                n, parsed.connection, poc_link=m, timezone=parsed.timezone))
        cap += carried
    return cap


def _excess_above(served: np.ndarray, capacity: np.ndarray) -> np.ndarray:
    """The load above what the connection carries (MW), per snapshot; an
    overshoot within `_EPS_MW` is floating-point noise, not a shed (#294
    review), so it never adds a shed line or changes the hash."""
    excess = np.clip(served - capacity, 0.0, None)
    return np.where(excess > _EPS_MW, excess, 0.0)


def _co2_line(key: str, tonnes: float, co2, fin, k: str, source: str, source_id: str
              ) -> TemplateLine:
    """A CO2 cost line (H2e), its amount −tonnes for now: `_price_co2` prices
    it per operating year once the COD is known. REAL prices in the CO2
    price's money year: a nominal case escalates them at its inflation, a
    real case keeps them (the contract-indexation path carries the rate; no
    escalation class is the CO2 price's own). Without an inflation a nominal
    case cannot convert them: the line is not established."""
    real = getattr(fin, "price_basis", "nominal") == "real"
    rate = 0.0 if real else getattr(fin, "inflation", None)
    return TemplateLine(key=key, stream="other", amount=None if rate is None else -tonnes,
                        esc_class=CONTRACT_CLASS, indexation=rate, source=source,
                        source_id=source_id, period=k, money_year=int(co2.money_year))


def _co2_basis_flags(co2, fin, flags: list[str]) -> None:
    """The CO2 price against the case's money basis (H2e): a real case whose
    currency year differs is flagged; a nominal case without an inflation
    cannot convert it (its lines read not established, `_co2_line`)."""
    if getattr(fin, "price_basis", "nominal") == "real":
        cy = getattr(fin, "currency_year", None)
        if cy is not None and int(co2.money_year) != int(cy):
            flags.append(f"co2_price_money_year_differs:{int(co2.money_year)}:{int(cy)}")
    elif getattr(fin, "inflation", None) is None:
        flags.append("co2_price_not_established:no_inflation")


def _shed_t(n, lost_load, ld: str, voll: float) -> np.ndarray | None:
    """The VoLL shed of load `ld` per snapshot (MW): 0 without VoLL slacks,
    None when VoLL is on but no capture was handed in (`_served_load`)."""
    ll = (lost_load or {}).get("lost_load_t") if isinstance(lost_load, dict) else None
    if ll is None:
        return np.zeros(len(n.snapshots)) if voll <= 0.0 else None
    if getattr(ll, "empty", True) or ld not in ll.columns:
        return np.zeros(len(n.snapshots))
    return np.clip(ll[ld].reindex(n.snapshots).fillna(0.0).to_numpy(dtype=float), 0.0, None)


def _is_co2(ln: TemplateLine) -> bool:
    return ln.key.startswith("co2:")


def _price_co2(templates: list, counterfactual: list, co2, cod_year: int, flags: list[str]
               ) -> tuple[list, list]:
    """Price the `co2:*` lines (−tonnes × the annualise factor so far) per
    operating year (H2e; gatekeeper review of #305): each year takes the price
    of the last listed year at or before it, so a template whose span crosses
    a listed year is split there into a sub-template (a copy, the same money
    year, its CO2 lines re-priced). The first operating year (the COD year,
    or the first template's year if later) must be covered: a CO2 price that
    starts after it is refused, never extrapolated backwards."""
    if co2 is None or not any(_is_co2(ln) for t in [*templates, *counterfactual]
                              for ln in t.lines):
        return templates, counterfactual
    listed = sorted(int(y) for y in co2.eur_per_t_by_year)
    starts = [t.first_year for t in [*templates, *counterfactual]]
    first_op = max(min(starts), int(cod_year))
    if first_op < listed[0]:
        raise FinanceRefused(f"co2_price_year_uncovered:{first_op}",
                             f"the CO2 price starts in {listed[0]}; the case operates from "
                             f"{first_op}")

    def price(y: int) -> tuple[float, int]:
        at = [x for x in listed if x <= y][-1]
        return float(co2.eur_per_t_by_year[at]), at

    def split(ts: list) -> list:
        if not any(_is_co2(ln) for t in ts for ln in t.lines):
            return ts
        ts = sorted(ts, key=lambda t: t.first_year)
        out = []
        for i, t in enumerate(ts):
            end = ts[i + 1].first_year if i + 1 < len(ts) else math.inf
            if end <= first_op:
                # In force only before the first operating year: it never
                # operates, so it is neither priced nor flagged (#305 review).
                out.append(t)
                continue
            start = max(t.first_year, first_op)
            for j, y in enumerate([start] + [x for x in listed if start < x < end]):
                pr, at = price(y)
                flags.append(f"co2_price_period:{y}:{at}:{_num(pr)}")
                lines = tuple(ln.scaled(pr)
                              if _is_co2(ln) and ln.amount is not None else ln for ln in t.lines)
                out.append(dataclasses.replace(t, lines=lines) if j == 0
                           else dataclasses.replace(t, first_year=y, lines=lines))
        return out

    return split(list(templates)), split(list(counterfactual))


def _split_recharges(vf, item_id: str, site: str) -> list[tuple[str, float]]:
    """(party, share) of each non-site party the split of bill item
    `item_id` names (`bill:<item>` over `bill`, as the ledger reads it)."""
    sp = P._split_for(vf, P._Source("bill", item_id, "", []))
    if sp is None:
        return []
    return [(P.canonical_party(q, vf), v)
            for q, v in sorted(sp.shares.items(), key=lambda x: x[0].strip().casefold())
            if not same_party(q, site) and v != 0]


def _split_counterfactual(vf, site: str, item_id: str, stream: str, v: float | None,
                          k: str, base_year: int) -> list[TemplateLine]:
    """K4: the counterfactual recharges of bill item `item_id`
    (counterfactual cost `v`, + the site pays): each split party's share of
    `v`, paid to the site (the owner here), keyed as the ledger keys its
    actual recharge so the engine nets the two. Built from the split itself,
    so an item the actual bill takes to 0 (no actual line) still has its
    counterfactual recharge; None when `v` is."""
    return [TemplateLine(key=f"split:bill:{item_id}:{q}", stream=stream,
                         amount=None if v is None else share * v, esc_class=_esc(stream),
                         tariff_item=item_id, counterparty=q, source="split",
                         source_id=f"bill:{item_id}:{q}", period=k, money_year=base_year)
            for q, share in _split_recharges(vf, item_id, site)]


def _counterfactual(n, cfg, parsed, sides, inputs, vf, ledger_accs: dict[str, dict[str, _Acc]],
                    templates_actual: dict[str, list[TemplateLine]], owned, contracts,
                    lost_load, base_year: int, flags: list[str], *, fin=None
                    ) -> tuple[dict[str, list[TemplateLine]], dict[str, float | None], str]:
    """Per period the counterfactual lines and S (avoided import value:
    counterfactual − actual per-kWh import items + commodity), for C5; and the
    counterfactual's hash (C13)."""
    from services.commercial import hashing as _H

    loads = _site_loads(n, parsed, sides)
    served, shed, shed_reasons = _served_load(n, cfg, loads, lost_load)
    w_all = n.snapshot_weightings.objective.to_numpy(dtype=float)
    shed_mwh = float((w_all * shed).sum())
    if shed_mwh > 0.0:
        flags.append(f"load_shed_excluded:{_num(shed_mwh)}")
    # Site conversion load (review B2): it exists without the investment; P4
    # does not re-dispatch, so its actual draw is the counterfactual's.
    draw, draw_at, converters, owner_conv, draw_unknown = _conversion_draw(n, parsed, sides, owned)
    if converters:
        served = np.clip(served + draw, 0.0, None)
        flags.append(f"counterfactual_includes_conversion_load:{_num(float((w_all * draw).sum()))}")
        flags.append("counterfactual_conversion_load_links:" + ",".join(converters))
    # The site buys what is lost on the way from the meter too (owner decision DC-LOSSES-1): the bill, the
    # commodity, the grid CO2 and the connection are on `metered`, the shed on the load itself.
    load_at: dict[str, list[str]] = {}
    for ld in loads:
        load_at.setdefault(str(n.loads.at[ld, "bus"]), []).append(ld)
    at_bus = {b: _served_load(n, cfg, load_at.get(b, []), lost_load)[0] + np.clip(draw_at.get(b, 0.0), 0.0, None)
              for b in set(load_at) | set(draw_at)}
    ways = _efficiency_from_meter(n, parsed, owned, at_bus)
    lossy = np.array([at_bus[b] for b in ways]).reshape(len(ways), len(served))
    metered = served + sum(mw * (1.0 / eff - 1.0) for mw, eff in zip(lossy, ways.values())) if ways else served
    if _line_losses.touches(n, cfg) and not getattr(cfg, "sclopf", False):
        flags.append("counterfactual_without_line_losses")
    others = _non_owner_site_assets(n, parsed, sides, owned)
    blockers = [f"counterfactual_not_established:{r}" for r in shed_reasons]
    if others:
        blockers.append("counterfactual_not_established:non_owner_site_assets")
        flags.append("counterfactual_removes_non_owner_assets:" + ",".join(others))
    if draw_unknown:
        blockers.append("counterfactual_not_established:conversion_load_unknown")
    electric = _lp._electric_bus_test(n, parsed)
    non_electric = [str(ld) for ld in in_the_run(n.loads).index if str(n.loads.at[ld, "bus"]) in sides.site
                    and not electric(str(n.loads.at[ld, "bus"]))]
    # The non-electric buses the owner's conversion feeds: a load there has no
    # source without the investment. A load a non-owner converter feeds is in
    # the served load already (its draw), never bought as well.
    owner_out = {str(n.links.at[lk, c]).strip() for lk in owner_conv for c in n.links.columns
                 if c.startswith("bus") and c[3:].isdigit()
                 and str(n.links.at[lk, c]).strip() not in ("", "nan")
                 and not electric(str(n.links.at[lk, c]).strip())}
    purchases = {r.load: r for r in getattr(parsed, "reference_purchases", None) or []}
    bought: list[str] = []
    fed = [ld for ld in non_electric if str(n.loads.at[ld, "bus"]) in owner_out]
    if owner_conv and non_electric and not fed:
        fed = non_electric          # the owner's conversion feeds them indirectly (storage)
    if owner_conv and fed:
        missing = [ld for ld in fed if ld not in purchases]
        # A product Load (its bus carries a booked shortfall) has nothing to buy
        # in: its counterfactual is the site-today baseline re-solve, which
        # this analytic basis does not have (grid-to-process ticket 11).
        product_buses = set(_lost_production_slacks(n, inputs, ledger_accs).values())
        products = [ld for ld in missing if str(n.loads.at[ld, "bus"]) in product_buses]
        missing = [ld for ld in missing if ld not in products]
        if products:
            blockers.append("counterfactual_not_established:product_load_needs_baseline")
            flags.append("counterfactual_product_loads:" + ",".join(products))
        if missing:
            # The owner's heat pump (say) serves a non-electric load: the site
            # without it has no stated source for that load.
            blockers.append("counterfactual_not_established:owner_conversion_load")
            flags.append("counterfactual_owner_conversion_links:" + ",".join(owner_conv))
            if purchases:
                flags.append("counterfactual_reference_purchase_missing:" + ",".join(missing))
        elif not products:
            # H2e: the site without the investment buys each such load's
            # energy at its stated reference price (grey H2, say).
            bought = fed
            flags.append("counterfactual_buys:" + ",".join(bought))
    unused = sorted(set(purchases) - set(bought))
    if unused:
        flags.append("counterfactual_reference_purchase_unused:" + ",".join(unused))
    # A product's buy-in and shortfall (ticket 06) on a bus whose load the
    # counterfactual buys: the purchase replaces them, never stands beside them.
    bought_buses = {str(n.loads.at[ld, "bus"]) for ld in bought}
    captured = {_asset_of(a) for acc in ledger_accs.values() for a in acc.values() if a.source == "asset"}
    replaced = {("Generator", g) for g in product_roles(n) if str(n.generators.at[g, "bus"]) in bought_buses} \
        | ({("Generator", lost_slack_name(b)) for b in bought_buses} & captured)  # a captured slack (ticket 08)
    if replaced:
        flags.append("counterfactual_purchase_replaces:" + ",".join(sorted(g for _c, g in replaced)))
    co2 = getattr(parsed, "co2_price", None)
    grid_co2 = co2 is not None and co2.grid_t_per_mwh is not None
    if co2 is not None and blockers:
        # A CO2 price the blocked counterfactual cannot apply: its avoided
        # cost is not established, not absent (#305 review).
        flags.append("co2_price_not_applied:counterfactual_not_established")
    if co2 is not None and (bought or grid_co2):
        _co2_basis_flags(co2, fin, flags)
    # The bought load as the LP saw it (`load_scalers`), less its shed.
    bought_mw: dict[str, np.ndarray | None] = {}
    for ld in bought:
        mw, _shed, why_not = _served_load(n, cfg, [ld], lost_load)
        bought_mw[ld] = None if why_not else mw
        if why_not:
            flags += [f"counterfactual_purchase_not_established:{ld}:{r}" for r in why_not]
    flags += blockers

    # The site without the owner's assets imports at most what its connection
    # carries (owner decision 2026-10-15): the load above it is shed, priced
    # at the case's VoLL, and the bill and the commodity are rated on the
    # rest. Without a VoLL the excess cannot be priced: the whole load stays
    # billed, flagged — a comparison against a site that could not run.
    excess = over = _excess_above(metered, _import_capacity(n, parsed))
    if ways and excess.any():
        excess = _shed_most_lossy_first(np.vstack([lossy, np.clip(served - lossy.sum(axis=0), 0.0, None)]),
                                        np.vstack([*ways.values(), np.ones(len(served))]), over)
    excess_mwh = float((w_all * excess).sum())
    voll = float(getattr(cfg, "voll", 0.0) or 0.0)
    shed_priced = excess_mwh > 0.0 and voll > 0.0
    if shed_priced:
        served, metered = served - excess, metered - over
        flags.append(f"counterfactual_shed_at_voll:{_num(excess_mwh)}")
    elif excess_mwh > 0.0:
        flags += ["counterfactual_exceeds_connection", "counterfactual_shed_unpriced:no_voll"]

    if ways:
        for p in _periods(n):
            year, hours, majority = _period_year_and_hours(n, p)
            m = _mask(n, p)
            per_year = _template_factor(hours, majority, getattr(fin, "annualise", False)) or 1.0
            lost = float((w_all[m] * (metered - served)[m]).sum()) * per_year
            if float(_num(lost)):   # nothing is lost where the whole load is shed
                flags.append(f"counterfactual_includes_losses:{year}:{_num(lost)}")

    # The tariff bill on the served-load meter (C13; `rate_meter` = bill_site's rating).
    items = inputs.bill_items
    payees = P.resolve_tariff_payees(items, vf, inputs.retailer)
    s_items = _s_items(parsed.import_tariff)
    bill = None
    if parsed.import_tariff is not None:
        bill = _billing.count_months(
            _billing.rate_meter(n, parsed, metered, np.zeros(len(n.snapshots))),
            _month_shares(n, parsed, fin), _monthly_items(parsed.import_tariff))
        flags += [f"counterfactual_bill:{f}" for f in bill.flags]

    # The commodity on the meter basis, cross-checked against the ledger.
    supply, why = _supply(n, parsed, sides)
    scratch: list[str] = []
    p0 = n.links_t.p0
    imp_actual = np.sum([_billing._flow(p0, m, scratch) for m in _lp.import_links(parsed)],
                        axis=0)
    mc = None
    if supply and why is None:
        g0 = supply[0]
        mc = _series(n, "generators_t", "marginal_cost", g0, n.generators.at[g0, "marginal_cost"])
        if np.any(metered > _supply_capacity(n, supply) + _EPS_MW):
            flags.append("counterfactual_exceeds_supply")

    out: dict[str, list[TemplateLine]] = {}
    avoided: dict[str, float | None] = {}
    hash_commodity: dict[str, float | None] = {}
    hash_connection: dict[str, list] = {}
    for p in _periods(n):
        k = _key(p)
        m = _mask(n, p)
        lines: list[TemplateLine] = []
        for b in blockers:
            lines.append(_cf_none(f"counterfactual:{b.split(':', 1)[1]}", b, k, base_year))
        blocked = bool(blockers)
        if any(a.source == "allocation" for a in ledger_accs[k].values()):
            blocked = True
            flags.append("counterfactual_not_established:hub_allocation")
            lines.append(_cf_none("counterfactual:hub_allocation",
                                  "counterfactual_not_established:hub_allocation", k, base_year))
        # The load the connection cannot carry, shed at the case's VoLL (a cost
        # to the site without the investment). It escalates as opex: VoLL is a
        # real-terms reliability value, not a tariff (#294 review). A period
        # that sheds nothing has no line.
        shed_k = float((w_all[m] * excess[m]).sum())
        if shed_priced and shed_k > 0.0:
            lines.append(TemplateLine(
                key="counterfactual:shed_at_voll", stream="other",
                amount=-voll * shed_k, esc_class="opex",
                source="counterfactual", source_id="shed_at_voll", period=k,
                money_year=base_year))
        # H2e: the reference purchases and the CO2 price. The purchase is in
        # base-year money like the tariff; the CO2 lines are real prices
        # (`_co2_line`). The CO2 cost is avoided cash the site would otherwise
        # pay; its keys start `co2:` so the report shows it apart.
        for ld in bought:
            r = purchases[ld]
            mw = bought_mw[ld]
            kg = None if mw is None else \
                float((w_all[m] * mw[m]).sum()) * 1000.0 / r.lhv_kwh_per_kg
            lines.append(TemplateLine(
                key=f"counterfactual:purchase:{ld}", stream="fuel",
                amount=None if kg is None else -kg * r.price_eur_per_kg,
                esc_class="fuel", source="counterfactual", source_id=f"purchase:{ld}", period=k,
                money_year=base_year, product=True))
            if co2 is not None:
                line = _co2_line(f"co2:purchase:{ld}", 0.0 if kg is None else kg * r.co2_t_per_kg,
                                 co2, fin, k, "counterfactual", f"co2_avoided_cash:{ld}")
                lines.append(line if kg is not None else dataclasses.replace(line, amount=None))
        if grid_co2 and not blocked:
            # Both sides, so only the difference counts (gatekeeper Q2); a
            # blocked counterfactual adds neither (no cost without its counterpart).
            act_t = float((w_all[m] * imp_actual[m]).sum()) * co2.grid_t_per_mwh
            cf_t = float((w_all[m] * metered[m]).sum()) * co2.grid_t_per_mwh
            templates_actual[k].append(_co2_line("co2:grid_import", act_t, co2, fin, k, "co2",
                                                 "grid_import"))
            lines.append(_co2_line("co2:grid_import", cf_t, co2, fin, k, "counterfactual",
                                   "co2_avoided_cash:grid_import"))
        # bill
        cf_import_bill: float | None = 0.0
        act_import_bill: float | None = 0.0
        if bill is not None:
            res = bill.per_period.get(p)
            if res is None:
                flags.append(f"counterfactual_bill_not_established:{k}")
            for item_id, it in items.items():
                v = None if res is None else _fin(res.per_item_sampled.get(item_id))
                stream = P._item_stream(it, payees[item_id])
                lines.append(TemplateLine(
                    key=f"bill:{item_id}", stream=stream, amount=None if v is None else -v,
                    esc_class=_esc(stream), tariff_item=item_id, counterparty=payees[item_id],
                    source="bill", source_id=item_id, period=k, money_year=base_year))
                # K4: each party's share of the item the site would still pay
                # (the owner is the site party here), keyed like its actual
                # recharge so the engine nets the two.
                lines += _split_counterfactual(vf, inputs.site_party, item_id, stream, v,
                                               k, base_year)
                # S counts the items billed per kWh on the import volume (plan
                # C5; review B7: levies and certificates too, by volume basis).
                if item_id in s_items:
                    a = (inputs.bill.get(k) or {}).get(item_id)
                    cf_import_bill = None if (cf_import_bill is None or v is None) \
                        else cf_import_bill + v
                    act_import_bill = None if (act_import_bill is None or a is None) \
                        else act_import_bill + a
        # commodity — keyed like the actual commodity line(s) (review B1), so
        # the engine nets it as a saving, never an asset cost.
        commodity = [(key, a) for key, a in ledger_accs[k].items() if _is_commodity(a)]
        cf_comm: float | None = 0.0
        act_comm: float | None = 0.0
        if commodity:
            ledger_comm = None if any(a.amount is None for _k, a in commodity) \
                else -sum(a.amount for _k, a in commodity)           # the site pays: > 0
            reason = why
            if reason is None and mc is None:
                reason = "no_priced_supply_generator"
            if reason is None:
                actual = float((w_all[m] * imp_actual[m] * mc[m]).sum())
                tol = max(COMMODITY_TOL, COMMODITY_REL_TOL * abs(ledger_comm or 0.0))
                if ledger_comm is None or abs(actual - ledger_comm) > tol:
                    reason = "ledger_cross_check"
            if reason is None:
                cf_comm = float((w_all[m] * metered[m] * mc[m]).sum())
                act_comm = ledger_comm
            else:
                cf_comm = act_comm = None
                flags += ["counterfactual_commodity_not_established",
                          f"counterfactual_commodity_not_established:{reason}"]
            amounts = [a.amount for _k, a in commodity]
            tot = sum(amounts) if all(x is not None for x in amounts) else None
            for key, a in commodity:
                share = (a.amount / tot) if (tot not in (None, 0.0)) else 1.0 / len(commodity)
                lines.append(TemplateLine(
                    key=key, stream=a.stream, amount=None if cf_comm is None
                    else -cf_comm * share, esc_class=a.esc_class, counterparty=a.counterparty,
                    source="counterfactual", source_id="commodity", period=k,
                    money_year=base_year))
        elif supply and why is None and mc is not None and \
                float((w_all[m] * metered[m] * np.abs(mc[m])).sum()) > 0.0:
            # The supply is priced but the actual side imports nothing: no
            # ledger commodity line to key or cross-check the counterfactual's.
            flags.append("counterfactual_commodity_omitted:no_actual_import")
        hash_commodity[k] = cf_comm
        # connection fees, the contracts that exist without the assets, and the
        # costs of assets outside the owner's (they exist without it too —
        # review B2); the commodity is the meter's, above.
        not_owned = {key for key, a in ledger_accs[k].items()
                     if a.source == "asset" and not _is_commodity(a)
                     and _asset_of(a) not in owned and _asset_of(a) not in replaced}
        for ln in templates_actual[k]:
            if ln.source == "connection" or (ln.source == "split"
                                             and str(ln.source_id).startswith("connection:")):
                lines.append(ln)
                hash_connection.setdefault(k, []).append([ln.key, ln.amount])
            elif ln.source == "asset" and ln.key in not_owned:
                lines.append(ln)
            elif ln.source in ("contract", CONTRACT_MARKET_SOURCE):
                c = contracts.get(ln.contract_id)
                on_owner = c is not None and any(
                    (comp, a) in owned for a in (getattr(c, "asset_ids", None) or [])
                    for comp in ("Generator", "StorageUnit", "Store", "Link"))
                if c is not None and not on_owner:
                    lines.append(ln)
                    flags.append(f"counterfactual_keeps_contract:{ln.contract_id}")
        out[k] = lines
        # A blocked counterfactual leaves S unknown too: its bill-item sum alone
        # would carry a number (even a negative one) into the C5 pair (C12;
        # WP4.6a review round 2).
        avoided[k] = None if blocked or None in (cf_import_bill, act_import_bill, cf_comm,
                                                 act_comm) else \
            (cf_import_bill + cf_comm) - (act_import_bill + act_comm)
    # C13: what the counterfactual was built from.
    blob = {
        "tariff": None if parsed.import_tariff is None else _H.digest(parsed.import_tariff),
        "served_load": hashlib.sha256(np.ascontiguousarray(np.round(metered, 9)).tobytes())
        .hexdigest(),
        "connection": {"agreement": None if parsed.connection is None
                       else _H.digest(parsed.connection), "lines": hash_connection},
        # The load shed above the connection and its price (owner decision
        # 2026-10-15); absent when nothing is shed, so earlier hashes hold.
        **({"shed": {"voll": voll, "excess": hashlib.sha256(
            np.ascontiguousarray(np.round(excess, 9)).tobytes()).hexdigest()}}
           if shed_priced else {}),
        # H2e: present only when set, so earlier hashes hold.
        **({"purchases": {ld: purchases[ld].model_dump(mode="json") for ld in bought}}
           if bought else {}),
        **({"co2": co2.model_dump(mode="json")} if co2 is not None and (bought or grid_co2)
           else {}),
        "commodity": {"supply": supply, "why": why,
                      "mc": None if mc is None else hashlib.sha256(
                          np.ascontiguousarray(np.round(mc, 9)).tobytes()).hexdigest(),
                      "amount": hash_commodity},
    }
    cf_hash = hashlib.sha256(json.dumps(blob, sort_keys=True, default=str).encode()) \
        .hexdigest()[:16]
    return out, avoided, cf_hash


# ── grid-to-process 11: the lost product and the connection envelope ────────

def _per_year(n, p_t, p) -> float | None:
    """Σ p · snapshot_weights("generators") of a dispatch series over period
    `p`, ÷ the period's years: its quantity per year (None when not read)."""
    from services.period_utils import period_years_map, snapshot_weights, years_for_period

    if p_t is None:
        return None
    m = _mask(n, p)
    w = snapshot_weights(n, "generators").to_numpy(dtype=float)[m]
    x = p_t.reindex(n.snapshots).fillna(0.0).to_numpy(dtype=float)[m]
    return float((x * w).sum()) / years_for_period(period_years_map(n), p)


def _lost_production_slacks(n, inputs, accs: dict[str, dict[str, _Acc]]) -> dict[str, str]:
    """{slack: product bus} of every shortfall in the ledger (ticket 06): the
    ledger's shortfall assets (`P.PRODUCT_SLACK_FLAGS`, booked or at no cost)
    and the `lost_production` lines, never the network's roles (the case
    reads the shortfall from the ledger alone). A captured slack (ticket 08)
    is named after its bus."""
    slack_bus = {lost_slack_name(b): str(b) for b in n.buses.index}
    flag = P.PRODUCT_SLACK_FLAGS["shortfall"]
    out: dict[str, str] = {}
    for a in getattr(inputs, "assets", None) or ():
        if a.component == "Generator" and flag in a.flags and a.name in n.generators.index:
            out[a.name] = str(n.generators.at[a.name, "bus"])
    for acc in accs.values():
        for a in acc.values():
            what = _asset_of(a) if a.source == "asset" and a.stream == "lost_production" else None
            if what is None or what[0] != "Generator":
                continue
            g = what[1]
            bus = str(n.generators.at[g, "bus"]) if g in n.generators.index else slack_bus.get(g)
            if bus is not None:
                out[g] = bus
    return out


def _product_shortfall(n, inputs, accs, baseline) -> tuple[ProductShortfall, ...]:
    """Each booked shortfall's lost product per period, on the project solve
    and on the baseline (None: no site-today comparison, so nothing to
    report), from its Generator's dispatch; a captured slack (no Generator)
    reads None, not read, never 0."""
    from services.period_utils import period_years_map, years_for_period

    if baseline is None:
        return ()
    years = period_years_map(n)
    units = n.buses["unit"] if "unit" in n.buses.columns else None
    gp, bp = n.generators_t.p, baseline.network.generators_t.p
    out = []
    for g, bus in sorted(_lost_production_slacks(n, inputs, accs).items()):
        u = units.get(bus) if units is not None else None
        unit = "" if u is None or pd.isna(u) else str(u).strip()
        for p in _periods(n):
            out.append(ProductShortfall(
                period=_key(p), generator=g, bus=bus, unit=unit, years=years_for_period(years, p),
                project_per_year=_per_year(n, gp[g] if g in gp.columns else None, p),
                counterfactual_per_year=_per_year(baseline.network, bp[g] if g in bp.columns else None, p)))
    return tuple(out)


def _envelope_flags(n, parsed) -> list[str]:
    """`connection_envelope_network_only:<periods>`: the PoC's `p_max_pu`
    varies within a period (a curtailment envelope, not a constant staged
    cap) while the commercial connection is firm or not stated. The case
    values that period under the network's envelope; the connection lines
    price a firm one (ticket 10's comment, GK A on ticket 11). NPV is
    unchanged: both sides share the envelope and the lines."""
    conn = getattr(parsed, "connection", None)
    if conn is not None and conn.kind != "firm":
        return []
    poc = getattr(parsed, "poc_link", None)
    if poc is None or poc not in n.links_t.p_max_pu.columns:
        return []
    pu = n.links_t.p_max_pu[poc].reindex(n.snapshots).to_numpy(dtype=float)
    hit = []
    for p in _periods(n):
        x = pu[_mask(n, p)]
        x = x[np.isfinite(x)]
        if x.size and float(x.max() - x.min()) > 1e-9:
            hit.append(_key(p))
    return ["connection_envelope_network_only:" + ",".join(hit)] if hit else []


# ── the baseline counterfactual (owner decision 2026-10-15) ──────────────────

def baseline_plan(n, cfg, owner: str | None = None):
    """The case's `BaselinePlan` (`services.results.baseline`): the owner's
    assets from the value flows, the owner's uncosted PoC meter Links kept as
    the connection. None when the case has no value flows to name an owner (it
    is refused later, as before)."""
    from services.results import baseline as _B

    if not getattr(cfg, "commercial", None):
        return None
    try:
        parsed = _lp._parse(cfg.commercial)
        vf = P.parse_value_flows(parsed.value_flows)
        if vf is None:
            return None
        _owner, owned = _resolve_owner(vf, owner)
    except (P.ValueFlowsInvalid, FinanceRefused, ValueError, TypeError):
        return None
    return _B.plan_baseline(n, owned, meter_links=tuple(_uncosted_meter_links(n, parsed, owned)))


@dataclasses.dataclass(frozen=True)
class _Side:
    """A network's actual side, per period key: the ledger inputs, the
    owner's accumulated lines and the template lines built from them."""

    inputs: object
    accs: dict
    actual: dict
    electricity: dict = dataclasses.field(default_factory=dict)     # `_electricity` per period key


def _island_critical_load(n) -> list[str]:
    """`island_critical_load_mw:<mw>`: the mean critical load (`critical_load`)
    the island capability carries, for the break-even per MWh (the
    outage hours are the user's, `FinanceInputs.island_outage`). Nothing when
    the network marks no critical load that is in the run."""
    from services.adequacy import critical_load

    loads = critical_load.critical_loads(n) & set(in_the_run(n.loads).index.astype(str))
    if not loads:
        return []
    return [f"island_critical_load_mw:{critical_load.load_mw(n, loads).mean():g}"]


def _shed_mwh(n, lost_load, loads: list[str], mask) -> float:
    """The VoLL shed of `loads` in a period (MWh, objective-weighted)."""
    ll = (lost_load or {}).get("lost_load_t") if isinstance(lost_load, dict) else None
    if ll is None or getattr(ll, "empty", True):
        return 0.0
    w = n.snapshot_weightings.objective.to_numpy(dtype=float)
    total = 0.0
    for ld in loads:
        if ld in ll.columns:
            s = np.clip(ll[ld].reindex(n.snapshots).fillna(0.0).to_numpy(dtype=float), 0.0, None)
            total += float((w[mask] * s[mask]).sum())
    return total


def _import_value(side: _Side, k: str, s_items: set) -> float | None:
    """The per-kWh import bill items plus the commodity the site pays in
    period `k` (C5's S terms), None when either is not established."""
    bill = side.inputs.bill.get(k) or {}
    total = 0.0
    for item in s_items:
        v = bill.get(item)
        if v is None:
            return None
        total += v
    commodity = [a for a in side.accs[k].values() if _is_commodity(a)]
    if any(a.amount is None for a in commodity):
        return None
    return total - sum(a.amount for a in commodity)


def _has_fixed_fee(c) -> bool:
    """Whether a contract pays an amount that its plant's output does not set."""
    return c.type == "lease" or c.type == "eaas" and c.fee_eur_per_year is not None \
        or c.type == "ppa" and c.kind == "baseload"


def _baseline_counterfactual(baseline, n, cfg, fin, parsed, sides, inputs, accs, owner,
                             lost_load, base_year: int, flags: list[str],
                             actual: dict[str, list[TemplateLine]] | None = None,
                             contract_years=None,
                             ) -> tuple[dict[str, list[TemplateLine]], dict[str, float | None],
                                        str]:
    """The counterfactual as the site stands today: the solved baseline's own
    actual side (its bill, commodity, contracts, connection and the existing
    assets' costs; the same adapter builds both sides, so a case with no new
    builds nets to 0 line by line), plus the shed it adds over the actual
    solve, priced at the case's VoLL (`counterfactual:shed_at_voll`, escalating
    as opex: VoLL is a real-terms reliability value). S for C5 is the
    baseline's import value minus the actual's.

    H2e on this basis (owner decision 2026-10-15, (a)): a site non-electric
    load the baseline cannot serve (an H2 offtake without the new
    electrolyser) is bought at its `reference_purchases` price, the
    baseline's shed of it over the actual's, flagged `counterfactual_buys`;
    a `co2_price` prices that purchase and, with a grid intensity, both
    sides' imports. Without a reference purchase such a load leaves the
    counterfactual not established (`owner_conversion_load`), as on the
    analytic basis: the site today could not serve it and nothing prices it."""
    from services.adequacy.eh_report import _live_result_df

    from services.results.baseline import SUPPLY_PREFIX, without_contracts

    side = _build_finance_case(baseline.network, without_contracts(cfg, baseline.plan), fin, result_df=_live_result_df,
                               lost_load=baseline.lost_load, owner=owner, side_only=True,
                               contract_years=contract_years)
    # The reference supplies only steer the baseline's dispatch (#312, option
    # 1): their LP cost is not cash. The purchase is priced below, per
    # operating year, from what they dispatch; never also as an asset line.
    side = _Side(inputs=side.inputs,
                 accs={k: {key: a for key, a in v.items() if SUPPLY_PREFIX not in key}
                       for k, v in side.accs.items()},
                 actual={k: [ln for ln in v if SUPPLY_PREFIX not in ln.key
                             and SUPPLY_PREFIX not in str(ln.source_id)]
                         for k, v in side.actual.items()},
                 electricity=side.electricity)
    flags += ["counterfactual_basis:site_today", *baseline.plan.flags]
    # E5-26: whether a contract on standing plant was signed for the project is not known.
    paid = {ln.contract_id for v in side.actual.values() for ln in v if ln.contract_id and ln.amount != 0.0}
    flags += [f"counterfactual_keeps_contract_fee:{c.id}" for c in parsed.contracts
              if c.id in paid and _has_fixed_fee(c)]
    if "baseline_island_rows_relaxed" in baseline.plan.flags:
        # The critical load the island capability carries (owner decision
        # 2026-10-15): with the user's outage hours, the break-even per MWh.
        flags += _island_critical_load(n)
    removed = sorted(name for _c, name, _k in baseline.plan.removed)
    if removed:
        flags.append("baseline_removed:" + ",".join(removed))
    voll = float(getattr(cfg, "voll", 0.0) or 0.0)
    loads = _site_loads(n, parsed, sides)
    s_items = _s_items(parsed.import_tariff)
    out: dict[str, list[TemplateLine]] = {}
    avoided: dict[str, float | None] = {}
    shed_by: dict[str, float] = {}
    bought_by: dict[str, float] = {}
    # H2e: the site's non-electric loads the baseline sheds over the actual
    # solve, per snapshot (MW); None when either side's shed is not captured.
    electric = _lp._electric_bus_test(n, parsed)
    purchases = {r.load: r for r in getattr(parsed, "reference_purchases", None) or []}
    co2 = getattr(parsed, "co2_price", None)
    # Per snapshot, the baseline's shed over the actual's (a snapshot-level
    # netting: the electric shed nets per period, `_shed_mwh`), with a noise
    # floor per snapshot as `_excess_above` (solver noise summed over a long
    # horizon must not read as unmet load; gatekeeper review of #312).
    from services.results.baseline import SUPPLY_PREFIX

    unserved: dict[str, np.ndarray] = {}
    unknown: list[str] = []
    # Owner decision on #312 (option 1): a reference-purchased load is bought
    # by the baseline's own supply Generator whenever that is cheaper than
    # running the site's conversion; the purchase is its dispatch (MW of the
    # load's energy), plus any shed the baseline still leaves (none while the
    # supply is sized above the load's peak).
    bp = baseline.network.generators_t.p
    supplied: dict[str, np.ndarray] = {}
    for ld in purchases:
        g = SUPPLY_PREFIX + ld
        if g in bp.columns:
            supplied[ld] = np.clip(bp[g].reindex(baseline.network.snapshots).fillna(0.0)
                                   .to_numpy(dtype=float), 0.0, None)
    for ld in in_the_run(n.loads).index:
        bus = str(n.loads.at[ld, "bus"])
        if bus not in sides.site or electric(bus) or ld not in baseline.network.loads.index:
            continue
        b_t, a_t = _shed_t(baseline.network, baseline.lost_load, str(ld), voll), \
            _shed_t(n, lost_load, str(ld), voll)
        if b_t is None or a_t is None:
            unknown.append(str(ld))             # VoLL on, no shed capture handed in
            continue
        if str(ld) in purchases:
            # The avoided purchase is what the baseline buys or sheds of the
            # load less what the ACTUAL solve sheds of it (gatekeeper review
            # of #312): H2 the plan does not deliver is never avoided cost.
            # Per snapshot: supply + baseline shed − actual shed, floored.
            raw = supplied.get(str(ld), 0.0) + b_t - a_t
        else:
            raw = b_t - a_t
        diff = np.where(raw > _EPS_MW, raw, 0.0)
        if float(diff.sum()) > 0.0:
            unserved[str(ld)] = diff
    bought = sorted(ld for ld in unserved if ld in purchases)
    missing = sorted(ld for ld in unserved if ld not in purchases)
    blockers = []
    if missing:
        blockers.append("counterfactual_not_established:owner_conversion_load")
        flags.append("counterfactual_baseline_unserved:" + ",".join(missing))
        if purchases:
            flags.append("counterfactual_reference_purchase_missing:" + ",".join(missing))
    if unknown:
        # Whether the site today serves these loads is not known (no shed
        # capture): neither "cannot serve" nor zero.
        blockers.append("counterfactual_not_established:baseline_shed_unknown")
        flags.append("counterfactual_baseline_shed_unknown:" + ",".join(sorted(unknown)))
    if bought:
        flags.append("counterfactual_buys:" + ",".join(bought))
    unused = sorted(set(purchases) - set(bought))
    if unused:
        flags.append("counterfactual_reference_purchase_unused:" + ",".join(unused))
    grid_co2 = co2 is not None and co2.grid_t_per_mwh is not None
    if co2 is not None and blockers:
        flags.append("co2_price_not_applied:counterfactual_not_established")
    if co2 is not None and (bought or grid_co2):
        _co2_basis_flags(co2, fin, flags)
    flags += blockers
    imp: dict[str, np.ndarray] = {}
    if grid_co2:
        scratch: list[str] = []
        imports = {"actual": (n, n.links_t.p0), "baseline": (baseline.network,
                                                             baseline.network.links_t.p0)}
        imp = {side_: np.sum([_billing._flow(p0, m, scratch) for m in _lp.import_links(parsed)],
                             axis=0) * np.ones(len(net.snapshots))
               for side_, (net, p0) in imports.items()}
    for p in _periods(n):
        k = _key(p)
        lines = list(side.actual.get(k, []))
        for b in blockers:
            lines.append(_cf_none(f"counterfactual:{b.split(':', 1)[1]}", b, k, base_year))
        mb, ma = _mask(baseline.network, p), _mask(n, p)
        wb = baseline.network.snapshot_weightings.objective.to_numpy(dtype=float)
        wa = n.snapshot_weightings.objective.to_numpy(dtype=float)
        for ld in bought:
            r, diff = purchases[ld], unserved[ld]
            mwh = float((wb[mb] * diff[mb]).sum())
            kg = mwh * 1000.0 / r.lhv_kwh_per_kg
            bought_by[f"{k}:{ld}"] = mwh
            lines.append(TemplateLine(
                key=f"counterfactual:purchase:{ld}", stream="fuel",
                amount=-kg * r.price_eur_per_kg, esc_class="fuel", source="counterfactual",
                source_id=f"purchase:{ld}", period=k, money_year=base_year, product=True))
            if co2 is not None:
                lines.append(_co2_line(f"co2:purchase:{ld}", kg * r.co2_t_per_kg, co2, fin, k,
                                       "counterfactual", f"co2_avoided_cash:{ld}"))
        if grid_co2 and not blockers and actual is not None:
            # Both sides' metered imports, so only the difference counts.
            act_t = float((wa[ma] * imp["actual"][ma]).sum()) * co2.grid_t_per_mwh
            cf_t = float((wb[mb] * imp["baseline"][mb]).sum()) * co2.grid_t_per_mwh
            actual[k].append(_co2_line("co2:grid_import", act_t, co2, fin, k, "co2",
                                       "grid_import"))
            lines.append(_co2_line("co2:grid_import", cf_t, co2, fin, k, "counterfactual",
                                   "co2_avoided_cash:grid_import"))
        extra = _shed_mwh(baseline.network, baseline.lost_load, loads,
                          _mask(baseline.network, p)) - _shed_mwh(n, lost_load, loads,
                                                                  _mask(n, p))
        if abs(extra) > _EPS_MW and voll > 0.0:
            shed_by[k] = extra
            lines.append(TemplateLine(
                key="counterfactual:shed_at_voll", stream="other", amount=-voll * extra,
                esc_class="opex", source="counterfactual", source_id="shed_at_voll",
                period=k, money_year=base_year))
        elif abs(extra) > _EPS_MW:
            flags.append(f"counterfactual_shed_unpriced:no_voll:{k}")
        out[k] = lines
        cf_v, act_v = _import_value(side, k, s_items), _import_value(
            _Side(inputs=inputs, accs=accs, actual={}), k, s_items)
        avoided[k] = None if cf_v is None or act_v is None else cf_v - act_v
    if shed_by:
        flags.append("counterfactual_shed_at_voll:" + _num(sum(shed_by.values())))
    blob = {"basis": "site_today", "baseline": baseline.digest, "voll": voll,
            "shed": {k: round(v, 6) for k, v in sorted(shed_by.items())}}
    if bought_by or blockers:
        # H2e: what the baseline buys (a case without purchases keeps its hash).
        blob["bought"] = {k: round(v, 6) for k, v in sorted(bought_by.items())}
        blob["blockers"] = blockers
    # As the analytic basis (C13): the purchases' terms and the CO2 price,
    # present only when they act, so earlier hashes hold.
    if bought:
        blob["purchases"] = {ld: purchases[ld].model_dump(mode="json") for ld in bought}
    if co2 is not None and (bought or grid_co2):
        blob["co2"] = co2.model_dump(mode="json")
    cf_hash = hashlib.sha256(json.dumps(blob, sort_keys=True).encode()).hexdigest()[:16]
    return out, avoided, cf_hash, side.electricity


# ── assets, dates ────────────────────────────────────────────────────────────

def _switched_off(n, comp: str, name: str) -> bool:
    df = getattr(n, _frame_of(comp) or "", None)
    return df is not None and name in df.index and in_the_run(df.loc[[name]]).empty


def _capacity(df, name: str, col: str) -> float | None:
    opt = _fin(df.at[name, f"{col}_opt"]) if f"{col}_opt" in df.columns else None
    return opt if opt is not None else _fin(df.at[name, col]) if col in df.columns else None


def _parts(n, comp: str, name: str, df, cap: float | None, *, discount_rate: float | None
           ) -> tuple[tuple[AssetPart, ...], list[str]]:
    """The asset's investment parts (IC S0b plan S1, S2), each part's cost = its
    upfront per unit × the capacity (None without one), and the flags. Capex
    comes only from `asset_schema.access.upfront_parts`, except a typed
    `overnight_cost` of exactly 0 on a single-part asset, read first: an
    established part of 0 (the accessor would fall through to `capital_cost`).
    A part back-calculated from `capital_cost` is NOT established — it can
    include fixed O&M (IC rule C12, owner decision 2026-10-06): no parts,
    flagged `upfront_only_from_capital_cost:<a>`. A non-finite upfront cost is
    not established (the `_fin` rule); an infinite lifetime stays `math.inf`."""
    if comp not in _schema.CLASS_ATTR:
        return (), []
    row = df.loc[name]
    life = number(row.get("lifetime"))
    if _fin(row.get("overnight_cost")) == 0.0 and not has_parts(comp, row):
        return (AssetPart("investment", 0.0, life, None),), []
    got = upfront_parts(n, comp, name, discount_rate=discount_rate)
    if got is None:
        return (), []
    if any(p.derived_from_capital_cost for p in got):
        return (), [f"{UPFRONT_FROM_CAPITAL_COST}:{name}"]
    return tuple(AssetPart(p.name, None if (cap is None or not math.isfinite(p.upfront_per_unit))
                           else p.upfront_per_unit * cap, p.lifetime, p.fom_share)
                 for p in got), []


def _run_hour_life(n, name: str, parts: tuple[AssetPart, ...], life: float | None
                   ) -> tuple[tuple[AssetPart, ...], float | None, list[str]]:
    """Generator `name`'s parts and lifetime worn by its lifetime in running hours (homer-parity 02b,
    `fuel_curve.run_hour_lifetime`): each part's lifetime and the asset's become the shorter of their own and the
    run-hour one, flagged `run_hour_lifetime:<name>` when it is shorter (an unknown or infinite calendar lifetime
    counts as longer). Unchanged with no run-hour lifetime; `run_hour_lifetime_unknown:<name>` when not solved; a
    generator of several parts keeps its calendar lives, flagged `run_hour_lifetime_multi_part:<name>`."""
    years, flags = fuel_curve.run_hour_lifetime(n, name)
    if years is None:
        return parts, life, flags
    if len(parts) > 1:
        # GK B H4: a part that does not run (civil works, a tank) keeps its calendar life, and parts cannot be
        # told apart here, so a multi-part generator keeps every calendar life.
        return parts, life, [f"run_hour_lifetime_multi_part:{name}"]

    def shorter(v: float | None) -> float:
        return years if v is None or v > years else v

    if life is not None and life <= years and all(
            p.lifetime_years is not None and p.lifetime_years <= years for p in parts):
        return parts, life, []
    return (tuple(dataclasses.replace(p, lifetime_years=shorter(p.lifetime_years)) for p in parts), shorter(life),
            [f"run_hour_lifetime:{name}", *flags])


def _assets(n, owned_list, *, discount_rate: float | None = None
            ) -> tuple[tuple[AssetFinance, ...], dict[str, float | None], list[str]]:
    """The owner's `AssetFinance`s with their parts (S1, S2), their own
    discount rates, and the flags (`upfront_only_from_capital_cost:<a>`).
    `discount_rate` is the config's: passed so a back-calculation from
    `capital_cost` is detected and flagged rather than read as None."""
    assets, rates, flags = [], {}, []
    for comp, name in owned_list:
        df = getattr(n, _frame_of(comp) or "", None)
        if df is None or name not in df.index:
            raise FinanceRefused("owner_asset_missing", f"{comp} {name!r} is not in the network")
        cap = _capacity(df, name, _CAPACITY_COLS[comp])
        parts, f = _parts(n, comp, name, df, cap, discount_rate=discount_rate)
        flags += f
        costs = [p.overnight_cost for p in parts]
        overnight = None if (not parts or any(c is None for c in costs)) else float(sum(costs))
        life = _fin(df.at[name, "lifetime"]) if "lifetime" in df.columns else None
        if comp == "Generator":
            parts, life, run_flags = _run_hour_life(n, name, parts, life)
            flags += run_flags
        carrier = str(df.at[name, "carrier"]) if "carrier" in df.columns else None
        assets.append(AssetFinance(name=name, component=comp, overnight_cost=overnight,
                                   lifetime_years=life, carrier=carrier or None, parts=parts))
        rates[name] = _fin(df.at[name, "discount_rate"]) if "discount_rate" in df.columns \
            else None
    return tuple(assets), rates, flags


# The columns an owner asset's investment is read from (IC G3 F-2; `_parts`,
# `_assets`, `_cod`, the incentives' `carrier`): besides these, the composite
# part columns (`inv_*_{overnight,lifetime,fom_share}`) and the static capacity
# column. `max_hours` scales the energy part. The `_opt` capacities are the
# dispatch part's (`dispatch_digest`), except a Transformer's, which it does not
# cover.
_INVESTMENT_COLS = ("overnight_cost", "lifetime", "capital_cost", "discount_rate", "build_year",
                    "max_hours", "carrier")


def _raw_value(v):
    """A frame cell as plain JSON data: a numpy scalar as its Python value."""
    return v.item() if isinstance(v, np.generic) else v


def investment_year_moved(n, commercial, fin) -> bool:
    """Whether a case stored before E5-12 had its first investment on the point of its first income:
    the close in the year operation starts. The start years are the typed ones, else the network's,
    of every owner's plant: each owner's case starts with its own, and one that starts before the close is refused.
    `fin` is the stored form or the parsed one. False where no case can be built; the caller holds the lock."""
    from models.finance import FinanceInputs

    if isinstance(fin, dict):
        try:
            fin = FinanceInputs.model_validate(fin) if fin else None
        except ValueError:              # no case can be built from it either
            fin = None
    vf = commercial.get("value_flows") if isinstance(commercial, dict) else None
    entries = vf.get("asset_owners") if isinstance(vf, dict) else None
    if fin is None or not isinstance(entries, list):
        return False
    years = {d.year for d in fin.cod_by_asset.values()}
    for o in entries:
        comp, name = (o.get("component"), o.get("asset_id")) if isinstance(o, dict) else (None, None)
        if isinstance(comp, str) and isinstance(name, str) and name not in fin.cod_by_asset:
            years.add(_build_year(n, comp, name))
    years.discard(None)
    return fin.financial_close.year in years


def owner_assets_digest(n, commercial) -> str:
    """A digest of the raw investment columns of EVERY `value_flows.asset_owners`
    entry of the raw commercial config (IC G3 F-2; S0b findings limits 4 and 6):
    `GET /results/investment_case` does not know the run's `owner`, so all of
    them, read without model parsing. Raw columns, not computed parts: the
    parts read the config `discount_rate`, which `solver_config` already names.
    An asset absent from the network is digested as `missing`, a malformed
    entry as `invalid`; never raises. The caller holds the network lock.
    A built asset without an owner (`_built_without_owner`), which the case
    names with its cost, is digested too; a network without one keeps its digest."""
    from services.finance.investment_case_runner import json_digest

    try:
        vf = commercial.get("value_flows") if isinstance(commercial, dict) else None
        entries = vf.get("asset_owners") if isinstance(vf, dict) else None
        out = []
        entries = entries if isinstance(entries, list) else []
        for o in (*entries, *_unowned_entries(n, commercial)):
            comp = o.get("component") if isinstance(o, dict) else None
            name = o.get("asset_id") if isinstance(o, dict) else None
            frame = _frame_of(comp) if isinstance(comp, str) else None
            if frame is None or not isinstance(name, str):
                out.append([str(comp), str(name), "invalid"])
                continue
            df = getattr(n, frame, None)
            if df is None or name not in df.index:
                out.append([comp, name, "missing"])
                continue
            cols = [*_INVESTMENT_COLS, *_schema.part_columns(comp), _CAPACITY_COLS[comp]]
            if comp == "Generator":
                cols.append(fuel_curve.LIFE_HOURS)      # homer-parity 02b: it wears the parts (present only if set)
            if comp == "Transformer":
                cols.append("s_nom_opt")
            row = {c: _raw_value(df.at[name, c]) for c in cols if c in df.columns}
            if _switched_off(n, comp, name):             # present only then, so every other stored digest holds
                row["active"] = False
            out.append([comp, name, row])
        return json_digest(sorted(out, key=lambda e: (e[0], e[1])))
    except Exception as exc:                        # noqa: BLE001 — a digest never raises
        return json_digest({"error": type(exc).__name__})


#: The parts whose switch the case follows beside the owner's plants (`_supply`, `_efficiency_from_meter`, `_converting_links` …).
_BESIDE = {"Load": "loads", "Generator": "generators", "Link": "links", "Line": "lines",
           "Transformer": "transformers", "Store": "stores", "StorageUnit": "storage_units"}


def network_rules(n, commercial=None, finance=None) -> dict[str, int]:
    """The staleness key's `case_rules` that the network brings in: {rule: version}, a rule only for a network
    whose figures it can move. Raise the version when the rule changes.

    `switched_off_beside` 1: a switched-off part that is not the owner's no longer changes the case; the owner's own
    are in `owner_assets_digest`. `years_in_service` 1: an asset is in service in the periods the solve has it in,
    also without a build year or a lifetime (E1-47, E1-49). `running_costs` 1: the case counts start-up costs weighted
    like the objective (E5-06) and the opex sensitivity moves a generator's or a link's stand-by and fuel-curve costs
    (E5-05). `investment_year` 1 (E5-12): the first investment is paid at least a year before the first year of
    operation (`investment_year_moved`). `demand_months` 1 (E1-07): a monthly demand charge shares the year's twelve
    months as the solve does; for a case whose months were counted otherwise. `losses_on_the_way` 1 (DC-LOSSES-1):
    the site without the investment buys what its Links lose between the meter and the load. Never raises (what one rule cannot read is
    that rule's version 0); the caller holds the network lock."""
    from services.fuel_curve import running_costs
    from services.solver.process_uc import counts_starts

    def off() -> bool:
        vf = commercial.get("value_flows") if isinstance(commercial, dict) else None
        entries = vf.get("asset_owners") if isinstance(vf, dict) else None
        owned = {(o.get("component"), o.get("asset_id")) for o in entries or () if isinstance(o, dict)}
        return any((comp, str(name)) not in owned
                   for comp, frame in _BESIDE.items() for df in [getattr(n, frame)]
                   for name in df.index.difference(in_the_run(df).index))

    out: dict[str, int] = {}
    for rule, touches in (("switched_off_beside", off), ("years_in_service", lambda: reads_otherwise(n)),
                          ("running_costs", lambda: counts_starts(n) or running_costs(n)),
                          ("investment_year", lambda: investment_year_moved(n, commercial, finance)),
                          ("demand_months", lambda: _demand_months_recounted(n, commercial, finance)),
                          ("losses_on_the_way", lambda: _loses_on_the_way(n, commercial))):
        try:
            if touches():
                out[rule] = 1
        except Exception:                           # noqa: BLE001 — a key part never raises
            out[rule] = 0
    return out


def _build_year(n, comp: str, name: str) -> int | None:
    """An asset's `build_year` as a year, or None when absent (S3, review B2):
    PyPSA's default 0, NaN, a non-integer value or one outside 1900..2200 (the
    bounds of `currency_year`; review r1 note 1 — `date()` refuses above 9999)
    is absent."""
    df = getattr(n, _frame_of(comp) or "", None)
    if df is None or name not in df.index or "build_year" not in df.columns:
        return None
    by = _fin(df.at[name, "build_year"])
    if by is None or not float(by).is_integer() or not BUILD_YEAR_MIN <= by <= BUILD_YEAR_MAX:
        return None
    return int(by)


def _cod(n, fin, owned_list) -> tuple[date, list[str]]:
    """The case's COD and its flags (S3): the earliest of the owner assets'
    CODs (`_asset_cods`)."""
    dates, flags = _asset_cods(n, fin, owned_list)
    return min(dates.values()), flags


def _asset_cods(n, fin, owned_list) -> tuple[dict[str, date], list[str]]:
    """Each owner asset's COD and the flags (S3, P5c): its `cod_by_asset`
    entry, else 1 January of its `build_year` (flagged
    `cod_from_build_year:<a>`), else `cod_missing`. Different COD years are
    stages (`build_finance_case` applies the stage rules); two different CODs
    in ONE year are `cod_mismatch` (the engine's axis is annual)."""
    dates: dict[str, date] = {}
    flags: list[str] = []
    missing = []
    for comp, name in owned_list:
        if name in fin.cod_by_asset:
            dates[name] = fin.cod_by_asset[name]
            continue
        by = _build_year(n, comp, name)
        if by is None:
            missing.append(name)
            continue
        dates[name] = date(by, 1, 1)
        flags.append(f"cod_from_build_year:{name}")
    if missing:
        raise FinanceRefused("cod_missing", f"cod_by_asset names no date for {missing} and they "
                             "have no build_year")
    if not dates:
        raise FinanceRefused("owner_has_no_assets", "the owner has no invested asset")
    by_year: dict[int, set[date]] = {}
    for d in dates.values():
        by_year.setdefault(d.year, set()).add(d)
    for year, same in sorted(by_year.items()):
        if len(same) > 1:
            raise FinanceRefused("cod_mismatch", f"the owner's assets have different CODs "
                                 f"{sorted(same)} in one year {year} (the axis is annual)")
    return dates, flags


def _scale(lines, f: float, monthly: dict[str, float | None] | None = None
           ) -> tuple[TemplateLine, ...]:
    """Annualise (C3): every line × f, except a monthly-billed item's lines
    (`monthly`: item → 1, because its bill counts the months already, or None
    when that cannot be stated) — review B5. Also on a template that represents a year (f == 1)
    with fewer than 12 billing months (U1 follow-up g)."""
    if f == 1.0 and not monthly:
        return tuple(lines)
    monthly = monthly or {}
    out = []
    for ln in lines:
        fx = monthly[ln.tariff_item] if ln.tariff_item in monthly else f
        out.append(ln.scaled(fx))
    return tuple(out)


# ── meter Links (GS Q5) ──────────────────────────────────────────────────────

def _uncosted_meter_links(n, parsed, owned_list) -> list[str]:
    """The owner's PoC meter Links (the import members and the export Link)
    with no typed `overnight_cost` and no LP-sized cost: under `single_owner`
    they are the owner's (who carries the connection is a commercial fact),
    but they are not part of the investment — their money is the connection
    lines. A meter Link with a typed cost (a new connection built in the
    case), or an extendable one with a `capital_cost` (a connection the LP
    sized — review B2), stays an asset: the latter reads
    `overnight_cost_missing` (C12), never a silently dropped capex."""
    meter = set(_lp.import_links(parsed)) | ({parsed.export_link} if parsed.export_link
                                             else set())
    out = []
    for comp, name in owned_list:
        if comp != "Link" or name not in meter or name not in n.links.index:
            continue
        typed = _fin(n.links.at[name, "overnight_cost"]) if "overnight_cost" in n.links.columns \
            else None
        ext = bool(n.links.at[name, "p_nom_extendable"]) \
            if "p_nom_extendable" in n.links.columns else False
        cc = _fin(n.links.at[name, "capital_cost"]) if "capital_cost" in n.links.columns else None
        if typed is None and (not ext or not cc):
            out.append(name)
    return sorted(out)


# ── storage throughput and charging cost (the LCOS; owner decision 6) ──────────

_STORAGE_FRAMES = {"StorageUnit": ("storage_units", "storage_units_t"),
                   "Store": ("stores", "stores_t")}


def _frame_col(n, result_df, frame_t: str, attr: str, name: str) -> np.ndarray | None:
    df = result_df(n, frame_t, attr) if result_df is not None else None
    if df is None:
        df = getattr(getattr(n, frame_t), attr, None)
    if df is None or name not in getattr(df, "columns", []):
        return None
    out = df[name].reindex(n.snapshots).to_numpy(dtype=float)
    return None if np.isnan(out).any() else out


def _charge_discharge(n, result_df, comp: str, name: str
                      ) -> tuple[np.ndarray | None, np.ndarray | None]:
    """(charge MW ≥ 0, discharge MW ≥ 0) at the asset's bus per snapshot: a
    StorageUnit's `p_store` / `p_dispatch` (else its net `p` split by sign),
    a Store's `p` split by sign; None when not solved."""
    _frame, frame_t = _STORAGE_FRAMES[comp]
    if comp == "StorageUnit":
        ch = _frame_col(n, result_df, frame_t, "p_store", name)
        di = _frame_col(n, result_df, frame_t, "p_dispatch", name)
        if ch is not None and di is not None:
            return np.clip(ch, 0.0, None), np.clip(di, 0.0, None)
    p = _frame_col(n, result_df, frame_t, "p", name)
    if p is None:
        return None, None
    return np.clip(-p, 0.0, None), np.clip(p, 0.0, None)


def _committed_price(n, link: str | None, solved: dict) -> np.ndarray | None:
    """The per-interval €/MWh the solve committed on a meter Link
    (`links_t["ic_energy_price"]`): 0 for a Link the solve deliberately left
    unpriced; None for a priced Link whose record is gone (as
    `energy_cost_rows`)."""
    prices = _lp._frame(n, _lp.ENERGY_PRICE_ATTR)
    if link in prices.columns:
        out = prices[link].reindex(n.snapshots).to_numpy(dtype=float)
        return None if np.isnan(out).any() else out
    if link in n.links.index and link not in (solved.get("priced") or []):
        return np.zeros(len(n.snapshots))
    return None


def _import_price(n, parsed, sides) -> tuple[np.ndarray, np.ndarray, str | None]:
    """(the site's import MW, what a MWh of it costs, why that is not one price per interval or None):
    the flow-weighted committed tariff on the import members plus the grid supply's price."""
    solved = _lp.links_record(n) or {}
    p0 = n.links_t.p0
    members = [m for m in _lp.import_links(parsed) if m in n.links.index]
    imp = np.zeros(len(n.snapshots))
    weighted = np.zeros(len(n.snapshots))
    imp_reason = None
    if not solved:
        imp_reason = "import_not_committed"
    elif n.meta.get(_lp.META_TIERS) or n.meta.get(_lp.META_GROUP_NET):
        imp_reason = "import_not_per_interval"
    for mlink in members:
        if mlink not in p0.columns:
            imp_reason = imp_reason or "import_not_solved"
            continue
        f_l = np.clip(p0[mlink].reindex(n.snapshots).to_numpy(dtype=float), 0.0, None)
        price = _committed_price(n, mlink, solved)
        if price is None:
            imp_reason = imp_reason or "import_not_committed"
            price = np.zeros(len(n.snapshots))
        imp += f_l
        weighted += f_l * price
    import_price = np.divide(weighted, imp, out=np.zeros_like(imp), where=imp > 0)
    supply, why = _supply(n, parsed, sides)
    if supply and why is None:
        g0 = supply[0]
        import_price = import_price + _series(n, "generators_t", "marginal_cost", g0,
                                              n.generators.at[g0, "marginal_cost"])
    elif supply:
        imp_reason = imp_reason or f"supply_price:{why}"
    return imp, import_price, imp_reason


def _storage_years(n, parsed, sides, owned_list, result_df, accs: dict[str, dict[str, _Acc]],
                   flags: list[str], factors: dict[str, float] | None = None
                   ) -> dict[str, dict[str, StorageYear]]:
    """Per period and owner storage asset on a site-side electric bus: the
    year's discharge and charge and what the charged energy cost the site in
    the dispatch (`StorageYear`).

    Per interval the site's import I (Σ max(p0, 0) over the import members)
    covers the charge of all site-side storage C first: the grid share
    g = min(1, I / C). The grid part is priced at the interval's import price —
    the flow-weighted committed tariff price on the members plus the grid
    supply's price (the commodity the site pays; 0 with no priced supply) —
    escalating as `tariff`. The rest of the charge came from on-site surplus
    (PV): priced at the export revenue it would otherwise have earned (−the
    committed net price on the export Link: export price − export tariff
    items, floored at 0 per interval — at a negative net price the site would
    curtail, forgoing nothing: `lcos_surplus_price_floored:<asset>`, review
    B1), escalating as `export`; with no export Link the surplus would have
    been curtailed: 0, flagged. The surplus MWh in the flags is annualised
    (× the template factor). A price that is not per interval (convex
    energy tiers, a group net-import term), not committed, or a supply price
    that is not one series makes that part None, flagged
    `lcos_charge_price_not_established:<part>:<asset>` (plan C12)."""
    factors = factors or {}
    electric = _lp._electric_bus_test(n, parsed)
    storage = []          # every site-side electric storage (owner or not)
    for comp, (frame, _t) in _STORAGE_FRAMES.items():
        df = getattr(n, frame)
        for name in df.index:
            bus = str(df.at[name, "bus"])
            if bus in sides.site and electric(bus):
                storage.append((comp, str(name)))
    owner_storage = [(c, a) for c, a in owned_list if c in _STORAGE_FRAMES]
    out: dict[str, dict[str, StorageYear]] = {_key(p): {} for p in _periods(n)}
    if not owner_storage:
        return out
    for c, a in owner_storage:
        if (c, a) not in storage:
            flags.append(f"lcos_not_applicable:{a}")            # not on a site electric bus
    flows = {sa: _charge_discharge(n, result_df, *sa) for sa in storage}
    total_charge = np.zeros(len(n.snapshots))
    charge_known = True
    for (ch, _di) in flows.values():
        if ch is None:
            charge_known = False
        else:
            total_charge += ch
    solved = _lp.links_record(n) or {}
    imp, import_price, imp_reason = _import_price(n, parsed, sides)
    surplus_price: np.ndarray | None
    if parsed.export_link is None or parsed.export_link not in n.links.index:
        surplus_price = np.zeros(len(n.snapshots))
        no_export = True
    else:
        no_export = False
        net = _committed_price(n, parsed.export_link, solved) if solved else None
        surplus_price = None if net is None else -net
    # A negative net export price (a negative market price, or export tariff
    # items with no price): the site would curtail rather than export, so the
    # surplus forgoes no revenue — floored at 0, never a negative charging
    # cost (review B1). A negative IMPORT price is real money and stays.
    floored = np.zeros(len(n.snapshots), dtype=bool) if surplus_price is None \
        else surplus_price < 0.0
    if floored.any():
        surplus_price = np.clip(surplus_price, 0.0, None)
    share = np.divide(np.minimum(imp, total_charge), total_charge,
                      out=np.zeros_like(total_charge), where=total_charge > 1e-12)
    w_all = n.snapshot_weightings.objective.to_numpy(dtype=float)
    for comp, name in owner_storage:
        if (comp, name) not in storage:
            continue
        ch, di = flows[(comp, name)]
        for p in _periods(n):
            k = _key(p)
            m = _mask(n, p)
            om = tuple(sorted(key for key, acc in accs.get(k, {}).items()
                              if acc.source == "asset" and acc.stream in ("fom", "vom")
                              and _asset_of(acc) == (comp, name)))
            if ch is None or di is None or not charge_known:
                flags.append(f"lcos_dispatch_not_established:{name}")
                out[k][name] = StorageYear(0.0, 0.0, None, None, om_keys=om)
                continue
            w = w_all[m]
            grid = w * ch[m] * share[m]
            sur = w * ch[m] * (1.0 - share[m])
            imp_cost: float | None = float((grid * import_price[m]).sum())
            if imp_reason is not None and grid.sum() > 1e-9:
                imp_cost = None
                flags.append(f"lcos_charge_price_not_established:import:{name}")
                flags.append(f"lcos_charge_price_not_established:{imp_reason}")
            sur_mwh = float(sur.sum())
            if surplus_price is None:
                sur_cost = None if sur_mwh > 1e-9 else 0.0
                if sur_cost is None:
                    flags.append(f"lcos_charge_price_not_established:surplus:{name}")
            else:
                sur_cost = float((sur * surplus_price[m]).sum())
                if float(sur[floored[m]].sum()) > 1e-9:
                    flags.append(f"lcos_surplus_price_floored:{name}")
            if sur_mwh > 1e-9:
                flags.append(("lcos_charge_from_surplus_unpriced:" if no_export else
                              "lcos_charge_from_surplus_at_export_price:")
                             + f"{name}:{_num(sur_mwh * factors.get(k, 1.0))}")
            dis_mwh = float((w * di[m]).sum())
            cyc, counts = _cycling(n, comp, name, m, dis_mwh, flags)
            out[k][name] = StorageYear(
                discharge_mwh=dis_mwh, charge_mwh=float((w * ch[m]).sum()),
                charge_import_cost=imp_cost, charge_surplus_cost=sur_cost, om_keys=om,
                cycles=cyc, depth_of_discharge=mean_depth(counts), cycle_counts=counts)
    return out


def _cycling(n, comp: str, name: str, m, dis_mwh: float, flags: list[str]
             ) -> tuple[float | None, tuple[tuple[float, float], ...]]:
    """(EFC, rainflow cycles) of a storage in one period (DC chain 45): the
    weighted bus-side discharge taken back to the store side over the solved
    energy capacity E, and the period's state of charge rainflow-counted
    (`degradation.cycle_counts`), each count × Σ objective weight / Σ stores
    weight (the hours the period represents over the hours its series spans:
    a representative day, sub-hourly steps). (None, ()), flagged
    `degradation_dispatch_not_established:<asset>`, without a solved state of
    charge, with E ≤ 0, or with weightings that give no scale. A storage
    without cells that wear has no count, and nothing to flag."""
    from services.finance.degradation import cycle_counts
    from services.solver.storage_inventory import state_of_charge

    if not _has_cells(n, comp, name):
        return None, ()
    st = state_of_charge(n, comp, name) if can_degrade(n, comp, name) else None
    sw = n.snapshot_weightings
    obj = float(sw["objective"].to_numpy(dtype=float)[m].sum())
    spans = float(sw["stores"].to_numpy(dtype=float)[m].sum()) if "stores" in sw else obj
    if st is not None and obj > 0 and spans > 0 and math.isfinite(obj / spans):
        counts = cycle_counts(st.soc_mwh.to_numpy(dtype=float)[m], st.e_nom_mwh, obj / spans)
        return dis_mwh / st.eff_dispatch / st.e_nom_mwh, counts
    flags.append(f"degradation_dispatch_not_established:{name}")
    return None, ()


def can_degrade(n, comp: str, name: str) -> bool:
    """Whether the degradation curve can reach storage asset `name` of class
    `comp` (DC chain 45, GK A): a StorageUnit or Store whose solve wrote a
    state of charge over a positive energy capacity (`state_of_charge`), and
    whose cells wear (`bess_roles.cells_wear`: not a tank or a stockpile). The
    one predicate `_cycling` gates its count on (so `degradation.apply` sees
    cycles only where it holds) and `degradation_digest` keys the report on."""
    from services.solver.storage_inventory import state_of_charge

    return _has_cells(n, comp, name) and state_of_charge(n, comp, name) is not None


def _has_cells(n, comp: str, name: str) -> bool:
    return comp in _STORAGE_FRAMES and cells_wear(comp, getattr(n, _STORAGE_FRAMES[comp][0]).at[name, "carrier"])


def short_lived_cells(n, cfg) -> list[dict]:
    """The owner's batteries whose size the solve chose with a longer cell life than the finance step gives them:
    `{"asset", "part", "sizing_years", "finance_years"}` each, read from the solved network, so a stored case says
    it too. The sizing annuitises the cells over their stated life (the config's default when blank); the finance
    step (`degradation.apply`, the rule used here) replaces them when the solved cycling has worn them out. A solve
    that charged the wear (`solver.battery_wear`) sized them with the life it charged; a difference of up to a year
    is the finance step's whole years. `sizing_can_count`: a new solve would count this battery's wear. Empty
    under `replacement_rule` `fixed` and for cells the owner does not buy again. The caller holds the network lock."""
    from models.finance import FinanceInputs

    fin = FinanceInputs.model_validate(cfg.finance)
    vf = P.parse_value_flows(_lp._parse(cfg.commercial).value_flows)
    owner, owned = _resolve_owner(vf, None)
    owned = [(c, a) for c, a in owned if c in _STORAGE_FRAMES and can_degrade(n, c, a)
             and _is_extendable(n, c, a) and not _switched_off(n, c, a)]
    if not owned:
        return []
    templates = []
    for p in _periods(n):
        year, hours, _majority = _period_year_and_hours(n, p)
        per_year = 8760.0 / hours if hours > 0 else 1.0
        storage = {}
        for c, a in owned:
            cycles, counts = _cycling(n, c, a, _mask(n, p), 0.0, [])
            storage[a] = StorageYear(0.0, 0.0, None, None, cycles=cycles, cycle_counts=counts)
        templates.append(Template(first_year=year, lines=(), storage=_scale_storage(storage, per_year, year)))
    assets, _rates, _flags = _assets(n, owned, discount_rate=cfg.discount_rate)
    cods, _flags = _asset_cods(n, fin, owned)
    case = FinanceCase(inputs=fin, owner=owner, base_year=templates[0].first_year, cod=min(cods.values()),
                       templates=tuple(templates), assets=assets, asset_cod=cods)
    charged: dict[str, float] = {}
    for w in battery_wear.charged(n):
        if w["life_years"] is not None:
            charged[w["asset"]] = min(w["life_years"], charged.get(w["asset"], math.inf))
    uncounted = set(battery_wear.not_charged(n, cfg))
    out = []
    for d in apply_degradation(case)[0].degradation:
        stated = d.stated_life_years
        sizing = stated if stated is not None and math.isfinite(stated) else float(cfg.default_lifetime)
        worn = d.cycling_life_years
        if d.asset in charged:
            sizing = charged[d.asset]
            if worn is not None and sizing <= worn + 1:
                continue
        if d.scheduled and worn is not None and worn < sizing:
            out.append({"asset": d.asset, "part": d.part, "sizing_years": sizing, "finance_years": float(worn),
                        "sizing_can_count": d.asset not in uncounted})
    return out


def _is_extendable(n, comp: str, name: str) -> bool:
    df = getattr(n, _STORAGE_FRAMES[comp][0])
    column = "p_nom_extendable" if comp == "StorageUnit" else "e_nom_extendable"
    return column in df.columns and bool(df.at[name, column])


def degradation_digest(n, commercial) -> str | None:
    """The investment-case key's `degradation` part (DC chain 45, GK A C6):
    the curve's digest (`degradation.GENERIC_LFP` and its source) when some
    `value_flows.asset_owners` entry of the raw commercial config `can_degrade`;
    None otherwise, so a case the curve cannot reach (a hand or SAM case, no
    owned storage, storage without a solved state of charge) keeps its key.
    Never raises (an error digests as such); the caller holds the network lock."""
    from services.finance import degradation as dg
    from services.finance.investment_case_runner import json_digest

    try:
        vf = commercial.get("value_flows") if isinstance(commercial, dict) else None
        entries = vf.get("asset_owners") if isinstance(vf, dict) else None
        for o in entries if isinstance(entries, list) else ():
            comp = o.get("component") if isinstance(o, dict) else None
            name = o.get("asset_id") if isinstance(o, dict) else None
            if comp not in _STORAGE_FRAMES or not isinstance(name, str):
                continue
            if name in getattr(n, _STORAGE_FRAMES[comp][0]).index and can_degrade(n, comp, name):
                return json_digest(dg.GENERIC_LFP.to_dict())
        return None
    except Exception as exc:                        # noqa: BLE001 — a digest never raises
        return json_digest({"error": type(exc).__name__})


def _battery_lines(n, cfg, fin, parsed, vf, owner: str, owned_list, storage_years, factors: dict[str, float],
                   kept: set[str] | None, result_df, lost_load, owner_side, actual: dict[str, list[TemplateLine]],
                   flags: list[str]):
    """A function (period key, its lines) → the lines with what the case's own batteries add to each
    (E5-23, `battery_fade`), and the notes on what does not fade. A storage the site has today (`kept`)
    keeps its flows on both sides of the comparison, so it stays out."""
    kept = kept or set()
    ran = {a for y in storage_years.values() for a, sy in y.items() if sy.discharge_mwh > 1e-6} - kept
    own = [(c, a) for c, a in owned_list if c in _STORAGE_FRAMES and a in ran]
    fees = {a for c in parsed.contracts if c.type in ("lease", "eaas") for a in getattr(c, "asset_ids", None) or ()}
    sides = P.classify_buses(n, parsed)
    for o in vf.asset_owners:
        if o.component in _STORAGE_FRAMES and not same_party(o.owner, owner) and o.asset_id not in kept \
                and can_degrade(n, o.component, o.asset_id) and not _switched_off(n, o.component, o.asset_id):
            flags.append(f"battery_fade_other_owner:{o.asset_id}")
    if not own:
        return lambda _k, lines: lines

    def unknown(why: str):
        flags.extend(f"battery_fade_not_established:{a}:{why}" for _c, a in own)
        return lambda _k, lines: lines

    alone = _fade.without(n, parsed, sides, own, result_df)
    if isinstance(alone, str):
        return unknown(alone)
    with _fade.in_force(n, alone.frames):
        from services.results.value_flows import value_flow_ledger

        inputs, _vf, ledger, _ok = value_flow_ledger(
            n, cfg, result_df=_fade.live, lost_load=lost_load,
            month_shares=lambda parsed: _months_of(n, parsed, fin))
        _accs, then = owner_side(ledger, inputs, _fade.live, [], refuse=False)
    for _c, a in own:
        if stays := max(v.get(a, 0.0) * factors[k] for k, v in alone.stays.items()):
            flags.append(f"battery_fade_site_needs_it:{a}:{_num(stays)}")
        if a in fees or any(ln.stream == "ancillary" for lines in actual.values() for ln in lines):
            flags.append(f"battery_fade_fee_not_faded:{a}")
    flags.extend(f"battery_fade_straight_line:{i}" for i in _fade.falling_tiers(parsed.import_tariff))
    if alone.resale:
        flags.append("battery_fade_straight_line:resale")
    co2 = getattr(parsed, "co2_price", None)

    def lines_of(k: str, lines: list[TemplateLine]) -> list[TemplateLine]:
        was = list(then[k])
        for ln in lines:
            if ln.key == "co2:grid_import" and ln.amount is not None:   # tonnes until `_price_co2`
                was.append(dataclasses.replace(
                    ln, amount=ln.amount + alone.import_mwh[k] * co2.grid_t_per_mwh))
            elif ln.key not in {x.key for x in actual[k]}:
                was.append(ln)              # not the ledger's (a bill effect of the panels, a missing input)
        got = _fade.parts(lines, was, alone.share[k])
        if isinstance(got, str):
            unknown(got)
            return lines
        return got

    return lines_of


def _scale_storage(years: dict[str, StorageYear], f: float, base_year: int
                   ) -> dict[str, StorageYear]:
    def x(v):
        return None if v is None else v * f
    return {a: dataclasses.replace(sy, discharge_mwh=sy.discharge_mwh * f,
                                   charge_mwh=sy.charge_mwh * f,
                                   charge_import_cost=x(sy.charge_import_cost),
                                   charge_surplus_cost=x(sy.charge_surplus_cost),
                                   cycles=x(sy.cycles),
                                   cycle_counts=tuple((d, c * f) for d, c in sy.cycle_counts),
                                   money_year=base_year)
            for a, sy in years.items()}


# ── extra (campus) assets, IC G2 ─────────────────────────────────────────────

def _extra_assets(extras: tuple[ExtraOwnerAsset, ...], owned_list, invest_list
                  ) -> tuple[tuple[AssetFinance, ...], list[str]]:
    """Each extra asset's `AssetFinance` (plan G-5: `ExtraOwnerAsset.asset_finance`)
    and the flags; refused (G-9) when a name is an owner-owned network component
    (`extra_asset_duplicates_network_asset:<name>`), repeats among the extras
    (`extra_asset_duplicate:<name>`), or a part's upfront cost was back-calculated
    from a `capital_cost` (`extra_asset_derived_upfront:<name>`: not established by
    S1, a caller error here). A transformer or cable beside an owned network
    Transformer or Line is flagged `extra_asset_may_double_count:<name>` (the names
    differ; the overlap is a judgement)."""
    owned_names = {name for _c, name in owned_list}
    seen: set[str] = set()
    out, flags = [], []
    network_lines = any(c in ("Transformer", "Line") for c, _a in invest_list)
    for e in extras:
        if e.name in owned_names:
            raise FinanceRefused(f"extra_asset_duplicates_network_asset:{e.name}",
                                 f"{e.name!r} is also an owner-owned network component")
        if e.name in seen:
            raise FinanceRefused(f"extra_asset_duplicate:{e.name}",
                                 f"{e.name!r} is passed twice as an extra asset")
        seen.add(e.name)
        if any(p.derived_from_capital_cost for p in e.parts):
            raise FinanceRefused(f"extra_asset_derived_upfront:{e.name}",
                                 "an upfront cost back-calculated from capital_cost is not "
                                 "established (it can include fixed O&M); pass the typed cost")
        if e.kind in ("transformer", "cable") and network_lines:
            flags.append(f"extra_asset_may_double_count:{e.name}")
        out.append(e.asset_finance())
    return tuple(out), flags


def _built_without_owner(n, parsed, vf) -> list[tuple[str, str]]:
    """The built assets with a purchase cost that no `asset_owners` entry names, on the site's side of the meter:
    the case reads an owner's investments from those entries, so it leaves these out while the ledger books their
    running costs on the site party. Not named: a grid-side asset, which cannot be owned; the plant of a PPA whose
    seller is outside the site, which is the seller's; a meter Link without a cost of its own, which is no investment
    (`_uncosted_meter_links`); an asset in service in no period."""
    owned = {(o.component, o.asset_id) for o in vf.asset_owners}
    owned |= {("Generator", a) for c in parsed.contracts if c.type == "ppa"
              and any(same_party(c.seller, e) for e in vf.externals) for a in c.asset_ids}
    owned |= {("Link", m) for m in _uncosted_meter_links(n, parsed, [("Link", str(m)) for m in n.links.index])}
    sides = None
    out = []
    for comp, col in _CAPACITY_COLS.items():
        df = getattr(n, _frame_of(comp))
        cost = [c for c in ("overnight_cost", "capital_cost", *_schema.part_columns(comp))
                if c in df.columns and not c.endswith(("_lifetime", "_fom_share"))]
        priced = df.index[(df[cost].apply(pd.to_numeric, errors="coerce") > 0.0).any(axis=1)] if cost else ()
        for name in priced:
            if (comp, str(name)) in owned or not (_built_capacity(n, comp, name) or 0.0) > _RESIDUE_MW \
                    or not _in_service(n, comp, name):
                continue
            sides = sides or P.classify_buses(n, parsed)
            if P.asset_side(n, comp, str(name), sides)[0] != "grid":
                out.append((comp, str(name)))
    return out


def _in_service(n, comp: str, name: str) -> bool:
    """Whether the solve could run the asset in at least one period."""
    periods = _periods(n)
    if periods[0] is not None:
        return any(_active_periods(n, comp, name, periods))
    df = getattr(n, _frame_of(comp))
    return bool(df.at[name, "active"]) if "active" in df.columns else True


def _without_owner_flags(n, parsed, vf, fin, extras: tuple[ExtraOwnerAsset, ...],
                         discount_rate: float | None, *, compared: bool) -> list[str]:
    """A `without_owner_flag` per asset of `_built_without_owner`. An element a study's extra asset stands for is in
    the case under that asset."""
    counted = {el for e in extras for name in e.stands_for for el in _drawn_from(n, e.kind, name)}
    left_out = [key for key in _built_without_owner(n, parsed, vf) if key not in counted]
    assets, _rates, _flags = _assets(n, left_out, discount_rate=discount_rate)
    return [without_owner_flag(a.name, fin.currency, a.overnight_cost, compared=compared)
            for a in assets if a.overnight_cost != 0.0]


def _unowned_entries(n, commercial) -> list[dict]:
    """`_built_without_owner` of the raw commercial config, each as an entry; none when it does not parse or has no
    value flows (the case is refused then, so it names no asset)."""
    try:
        parsed = _lp._parse(commercial)
        vf = P.parse_value_flows(parsed.value_flows)
        found = _built_without_owner(n, parsed, vf) if vf is not None else []
    except Exception:                               # noqa: BLE001 — a digest never raises
        return []
    return [{"component": comp, "asset_id": name} for comp, name in found]


def _drawn_from(n, kind: str, name: str) -> list[tuple[str, str]]:
    """The network components a study asset of ``kind`` can be drawn from under ``name`` (components may share
    one): the campus draft makes its transformers from Links alone, its cables from Lines and from Links."""
    comps = {"transformer": ("Link", "Transformer"), "cable": ("Line", "Link")}.get(kind, ())
    found = [(c, name) for c in comps if name in getattr(n, _frame_of(c)).index]
    return found[:1] if kind == "transformer" else found


def _drawn_twice(n, extras: tuple[ExtraOwnerAsset, ...], assets) -> dict[str, list[str]]:
    """E6-13: the network elements with a cost that an extra asset stands for, by the extra asset's name."""
    costed = {(a.component, a.name) for a in assets if a.overnight_cost}
    out = {}
    for e in extras:
        for name in e.stands_for:
            if costed.intersection(_drawn_from(n, e.kind, name)):
                out.setdefault(e.name, []).append(name)
    return out


def _extra_cods(fin, extras: tuple[ExtraOwnerAsset, ...], cod: date
                ) -> tuple[dict[str, date], list[str]]:
    """G-7, P5c: each extra asset's COD and the flags, against the case COD (from
    the network owner assets, `_asset_cods`). A typed `cod_by_asset` entry equal to
    the case COD is taken; one in a later year is a stage at that date; any other
    is `cod_mismatch`. Without one its `build_year` is compared BY YEAR: the COD's
    year is taken at the case COD (`cod_from_build_year:<name>`), an earlier year
    is `cod_mismatch`, a later one a stage at 1 January of it (also
    `cod_from_build_year:<name>`; the stage rules are `_stage_rules`)."""
    dates: dict[str, date] = {}
    flags = []
    for e in extras:
        if e.name in fin.cod_by_asset:
            typed = fin.cod_by_asset[e.name]
            if typed != cod and typed.year <= cod.year:
                raise FinanceRefused("cod_mismatch", f"cod_by_asset[{e.name!r}] "
                                     f"{typed} differs from the case COD {cod}")
            dates[e.name] = typed
            continue
        if e.build_year < cod.year:
            raise FinanceRefused("cod_mismatch", f"{e.name!r} is built in {e.build_year}, "
                                 f"before the case COD {cod}")
        dates[e.name] = cod if e.build_year == cod.year else date(e.build_year, 1, 1)
        flags.append(f"cod_from_build_year:{e.name}")
    return dates, flags


def _built_capacity(n, comp: str, name: str) -> float | None:
    """The capacity an asset has after the solve: the optimised one when it is
    extendable (`p_nom_opt`, `e_nom_opt` for a Store, `s_nom_opt` for a branch),
    else the static one; None when not stated."""
    df = getattr(n, _frame_of(comp) or "", None)
    col = _CAPACITY_COLS.get(comp)
    if df is None or col is None or name not in df.index:
        return None
    ext = bool(df.at[name, f"{col}_extendable"]) if f"{col}_extendable" in df.columns else False
    if ext and f"{col}_opt" in df.columns:
        return _fin(df.at[name, f"{col}_opt"])
    return _fin(df.at[name, col]) if col in df.columns else None


def _active_periods(n, comp: str, name: str, periods: list) -> list[bool]:
    """Whether the asset is active in each investment period
    (`period_utils.active_assets`: build_year ≤ period < build_year + lifetime, and the
    static `active` flag) — the same mask the LP used."""
    out = []
    for p in periods:
        act = active_assets(n, comp, int(p))
        out.append(bool(act.get(name, False)))
    return out


def _stage_rules(n, periods: list, period_year: int, invest_list, dates: dict[str, date],
                 extras: tuple[ExtraOwnerAsset, ...], extra_dates: dict[str, date],
                 cod: date) -> None:
    """The staged-build rules (P5c; plan §7.1 items 2, 3, 7 with §7.4):

    - `asset_retires_in_horizon:<a>` — an invested network asset active in a
      modelled period and inactive in a LATER one (a replacement would
      contradict the dispatch; only the modelled periods count);
    - rule P5-a, `staged_cod_not_active_period:<a>` — a later stage (a COD year
      after the case's, or a network asset built after the first period) must
      have its COD in its FIRST ACTIVE investment period (for an extra: the
      first period at or after its `build_year`), where its dispatch starts;
      a single-period network has no later period for a stage;
    - `cod_mismatch` — a staged case whose first COD is before the first
      period (an asset in service before it, combined with a later stage:
      refused as before P5)."""
    staged = len({d.year for d in [*dates.values(), *extra_dates.values()]}) > 1
    if periods[0] is None:
        for name, d in [*dates.items(), *extra_dates.items()]:
            if d.year > cod.year:
                raise FinanceRefused(f"staged_cod_not_active_period:{name}",
                                     f"{name!r} has its COD in {d.year}, but the network has one "
                                     f"period ({period_year}): a later stage needs an investment "
                                     "period of its own")
        return
    first = periods[0]
    for comp, name in invest_list:
        active = _active_periods(n, comp, name, periods)
        for i, on in enumerate(active):
            if on and not all(active[i:]):
                gone = periods[i + active[i:].index(False)]
                raise FinanceRefused(f"asset_retires_in_horizon:{name}",
                                     f"{comp} {name!r} is active in {periods[i]} and retired by "
                                     f"{gone}: a retirement inside the modelled periods is not "
                                     "supported")
        by = _build_year(n, comp, name)
        if dates[name].year > cod.year or (by is not None and by > first):
            first_active = periods[active.index(True)] if any(active) else None
            if first_active != dates[name].year:
                raise FinanceRefused(f"staged_cod_not_active_period:{name}",
                                     f"{comp} {name!r} has its COD in {dates[name].year}, but its "
                                     f"first active investment period is "
                                     f"{first_active if first_active is not None else 'none'}")
    for e in extras:
        d = extra_dates[e.name]
        if d.year > cod.year and not e.existing_renewal:
            # An existing asset's first renewal (campus-IC 04, GK point 2) is
            # exempt: the kept asset serves until its build year, which the
            # campus study places in the period that holds it.
            first_active = next((p for p in periods if p >= e.build_year), None)
            if first_active != d.year:
                raise FinanceRefused(f"staged_cod_not_active_period:{e.name}",
                                     f"{e.name!r} has its COD in {d.year}, but its first active "
                                     f"investment period is "
                                     f"{first_active if first_active is not None else 'none'}")
    if staged and cod.year < first:
        raise FinanceRefused("cod_mismatch",
                             f"the case COD {cod} is before the first period {first}: an asset "
                             "in service before the first period cannot open a staged case")


def _drop_fom_before_stages(templates: tuple[Template, ...], late: dict[str, int]
                            ) -> tuple[Template, ...]:
    """A later extra's fixed O&M line left out of each period that ends by its
    COD year `late[name]` (P5c); kept in the period holding it, where the cash
    flow starts it in that year (campus-IC 04, GK point 2: an existing asset's
    renewal in 2043 pays no FOM before 2043, and from 2043 on). A COD on a
    period keeps exactly the periods it had (and so the case hash)."""
    nxt = {t.first_year: u.first_year for t, u in zip(templates, templates[1:])}
    return tuple(dataclasses.replace(t, lines=tuple(
        ln for ln in t.lines
        if not (ln.source == "extra_asset_fom" and ln.source_id in late
                and t.first_year < late[ln.source_id]
                and nxt.get(t.first_year, math.inf) <= late[ln.source_id])))
        for t in templates)


def _extra_fom_lines(extra_finance: tuple[AssetFinance, ...], k: str, base_year: int
                     ) -> tuple[TemplateLine, ...]:
    """G-6: an extra asset has no LP cost row, so its fixed O&M (Σ fom_share ×
    overnight a year, base-year money, escalated by `opex`) is one template line
    per asset and period — `stream="fom"`, the closed `CashflowLine` stream set."""
    return tuple(TemplateLine(key=f"extra_asset_fom:{a.name}", stream="fom",
                              amount=-sum(p.fom_share * p.overnight_cost for p in a.parts),
                              esc_class="opex", source="extra_asset_fom", source_id=a.name,
                              period=k, money_year=base_year)
                 for a in extra_finance)


# ── the entry point ──────────────────────────────────────────────────────────

def connection_need(cfg) -> str | None:
    """The connection code a run would refuse with that the start can tell
    without the dispatch (template-e2e issue 40): `value_flows_not_configured`
    with no commercial config or no `value_flows` in it, `value_flows_invalid`
    for one that does not parse; None otherwise, the run states the rest. Only
    the start's `detail.needs` reads it; the start never refuses with it."""
    commercial = getattr(cfg, "commercial", None)
    if not commercial:
        return "value_flows_not_configured"
    try:
        vf = P.parse_value_flows(_lp._parse(commercial).value_flows)
    except P.ValueFlowsInvalid:
        return "value_flows_invalid"
    except Exception as exc:                            # noqa: BLE001
        _log.debug("connection_need: not established: %r", exc)
        return None                                     # the run says what it is
    return "value_flows_not_configured" if vf is None else None


def build_finance_case(n, cfg, fin, *, result_df, lost_load=None,
                       owner: str | None = None,
                       extra_assets: Sequence[ExtraOwnerAsset] = (),
                       baseline=None,
                       degradation: DegradationParams | None = GENERIC_LFP) -> FinanceCase:
    """The owner's `FinanceCase`: see `_build_finance_case`."""
    return _build_finance_case(n, cfg, fin, result_df=result_df, lost_load=lost_load,
                               owner=owner, extra_assets=extra_assets, baseline=baseline,
                               degradation=degradation)


def _build_finance_case(n, cfg, fin, *, result_df, lost_load=None,
                        owner: str | None = None,
                        extra_assets: Sequence[ExtraOwnerAsset] = (),
                        baseline=None, side_only: bool = False, contract_years=None,
                        degradation: DegradationParams | None = GENERIC_LFP
                        ) -> FinanceCase | _Side:
    """The owner's `FinanceCase` from the solved network `n`, its solver
    config `cfg` and the stored `FinanceInputs` `fin` (see the module
    docstring); `FinanceRefused(code)` when it cannot be stated.
    `extra_assets` (IC G2): equipment the owner buys outside the network
    (a campus study's choice), added as owner capex — see `_extra_assets`.
    `baseline` (`services.results.baseline.Baseline`, owner decision
    2026-10-15): the counterfactual is that solved baseline's own actual side
    (the site as it stands today), see `_baseline_counterfactual`; None keeps
    the analytic counterfactual. `side_only` returns the actual side only
    (`_Side`), for the baseline itself, with the case's own `contract_years` (each contract's
    first year, and those that do not start with the case). `degradation` (DC chain 45) is the
    battery cycle-life curve `degradation.apply` sets each cycling battery's
    life from; None leaves every stated life as it is, with no degradation
    report and no cycling flag (a degradation-free basis)."""
    from services.results.billing import market_premium_years
    from services.results.value_flows import value_flow_ledger

    try:
        got = value_flow_ledger(
            n, cfg, result_df=result_df, lost_load=lost_load,
            month_shares=lambda parsed: _months_of(n, parsed, fin))
    except P.ValueFlowsInvalid as exc:
        raise FinanceRefused("value_flows_invalid", str(exc)[:300]) from exc
    if got is None:
        raise FinanceRefused("value_flows_not_configured",
                             "no commercial config, no value_flows, or no solve")
    inputs, vf, ledger, conservation = got
    parsed = _lp._parse(cfg.commercial)
    if _lp.ppa_priced_without_share(parsed, _lp.links_record(n)):
        # The whole site ran on a wrong price, so no owner's figures stand on it (E5-10).
        partly = ", ".join(f"“{c.id}”" for c in _lp.dispatch_ppas(parsed) if c.share != 1.0)
        raise FinanceRefused("ppa_recipe_changed",
                             f"A new solve. The last one charged contract {partly} on the plant's "
                             "whole output, though it covers only a part")
    owner, owned_list = _resolve_owner(vf, owner)
    owned = set(owned_list)
    owner_gens = {name for comp, name in owned_list if comp == "Generator"}
    periods = _periods(n)
    flags: list[str] = []
    # GS Q5: the owner's uncosted meter Links are not investments (no capex,
    # no COD), disclosed — never an `overnight_cost_missing` on the case.
    meter_skip = _uncosted_meter_links(n, parsed, owned_list)
    flags += [f"meter_link_not_investment:{m}" for m in meter_skip]
    invest_list = [(c, a) for c, a in owned_list if not (c == "Link" and a in meter_skip)]

    # A switched-off part is in no run, so the owner buys and keeps nothing of it (`switched_off:<a>`).
    off = [(c, a) for c, a in invest_list if _switched_off(n, c, a)]
    dropped = {a for _c, a in off}
    flags += [f"switched_off:{a}" for _c, a in off]
    invest_list = [x for x in invest_list if x not in off]

    # Staged builds (P5c): an owned asset built after the first period with no
    # built capacity is not an investment (`not_built:<a>`); a built one is a
    # stage (its COD and the stage rules below). Vintage-bound parents that
    # build in a later period are still refused until they are split.
    if periods[0] is not None:
        first = periods[0]
        kept = []
        for comp, name in invest_list:
            df = getattr(n, _frame_of(comp) or "", None)
            by = _fin(df.at[name, "build_year"]) if df is not None and name in df.index \
                and "build_year" in df.columns else None
            built = _built_capacity(n, comp, name)
            if by is not None and by > first and built is not None and built <= _EPS_MW:
                flags.append(f"not_built:{name}")
                dropped.add(name)
                continue
            later = _later_build_year(n, comp, name, first)
            if later is not None:
                raise FinanceRefused("staged_build_vintage_bounds_not_supported",
                                     f"{comp} {name!r} builds {later[1]:g} in {later[0]}, after "
                                     f"the first period {first}, through vintage bounds (P5)")
            kept.append((comp, name))
        invest_list = kept
    if dropped & set(fin.cod_by_asset):
        # A typed COD on a candidate that built nothing names no asset of
        # the case: passed on, the engine would check it against the
        # resolved COD (`cod_mismatch`), a refusal `not_built` must not cause.
        fin = fin.model_copy(update={"cod_by_asset": {
            k: v for k, v in fin.cod_by_asset.items() if k not in dropped}})

    # C3: the template must be a year.
    info: dict[str, tuple[int, float]] = {}
    factors: dict[str, float] = {}
    for p in periods:
        year, hours, majority = _period_year_and_hours(n, p)
        k = _key(p)
        info[k] = (year, hours)
        factor = _template_factor(hours, majority, fin.annualise)
        if factor is not None:
            factors[k] = factor
            if factor != 1.0:
                flags.append(f"template_annualised:{_num(factor)}")
        else:
            raise FinanceRefused(f"template_not_annual:{_num(hours)}",
                                 f"period {k} represents {hours:g} h, not a year: set "
                                 "annualise to scale it (stated as an approximation)")

    contracts = {c.id: c for c in parsed.contracts}
    owned_names = {name for _c, name in owned_list}
    base_year = info[_key(periods[0])][0]
    extras, conversions = extras_to_case_money(tuple(extra_assets), fin, base_year)
    extra_finance, extra_flags = _extra_assets(extras, owned_list, invest_list)
    site_gens = [g for g in _lp.site_generators(n, parsed) if not _switched_off(n, "Generator", g)]
    gen_links = _lp.site_generating_links(n, parsed)
    gens: dict[str, dict[str, float | None]] = {}
    site_total: dict[str, float | None] = {}
    electricity: dict[str, dict[str, float | None]] = {}
    for p in periods:
        m = _mask(n, p)
        gens[_key(p)] = _generation(n, result_df, sorted(owner_gens), m)
        site_total[_key(p)] = _site_generation(n, parsed, result_df, m)
        on = {g: e for g, e in gens[_key(p)].items() if ("Generator", g) not in off}
        electricity[_key(p)] = _electricity(n, parsed, owned - set(off), on, m)
    # E5-20: each contract's length counts from its own first year.
    if contract_years is None:
        contract_years = {}, {}
        if any(getattr(c, "tenor_years", None) for c in parsed.contracts):
            dates, _ = _asset_cods(n, fin, invest_list)
            case_start = min(dates.values(), default=date(base_year, 1, 1)).year
            first_years, year_flags = _contract_first_years(n, parsed, dates, case_start)
            flags += year_flags
            contract_years = first_years, {i: y for i, y in first_years.items() if y != case_start}
    first_years, starts = contract_years
    # One modelled year: a contract that starts with the case is priced from it, as every price is.
    if undated := first_years if len(periods) > 1 else starts:
        dated = _indexed_from_first_year(parsed, undated)
        if dated != parsed:
            parsed, cfg = dated, copy.copy(cfg)
            cfg.commercial = parsed.model_dump(mode="json", exclude_unset=True)
            inputs, vf, ledger, conservation = value_flow_ledger(
                n, cfg, result_df=result_df, lost_load=lost_load,
                month_shares=lambda parsed: _months_of(n, parsed, fin))
            contracts = {c.id: c for c in parsed.contracts}
    other_output = _other_output(n, parsed, owned - set(off))
    products = {x.name for x in inputs.assets if P._product_role(x) is not None}
    growth = fin.escalation.get(REFERENCE_CLASS)
    last = fin.financial_close.year + len(fin.capex_phasing) + (fin.analysis_years or 0)

    def owner_side(led, inp, read, said: list[str], refuse: bool = True):
        """(each period's accounts, its template lines) of the owner on the flows now in `n`."""
        premium_years = None if growth is None else market_premium_years(
            n, cfg, result_df=read, years=range(min(base_year, fin.financial_close.year), last),
            base_year=base_year, market_growth=growth)
        exported = _exported_under_contract(
            n, cfg, parsed, vf, fin, first_years, result_df=read, base_year=base_year, factors=factors,
            years=range(min(base_year, fin.financial_close.year), last), refuse=refuse)
        acc, lines = {}, {}
        for p in periods:
            k = _key(p)
            acc[k] = _owner_lines(led, inp, owner, k, said, contracts=contracts, owned_names=owned_names)
            lines[k] = _template_lines(acc[k], k=k, year=info[k][0], base_year=base_year,
                                       inputs=inp, vf=vf, owner=owner, owned=owned,
                                       owner_gens=owner_gens, contracts=contracts, fin=fin,
                                       gen=gens[k], site_gens=site_gens, gen_links=gen_links,
                                       other_output=other_output, products=products, flags=said,
                                       premium_years=premium_years, exported=exported, starts=starts)
        return acc, lines

    accs, actual = owner_side(ledger, inputs, result_df, flags)
    if side_only:
        return _Side(inputs=inputs, accs=accs, actual=actual, electricity=electricity)

    # C13: the counterfactual, when the owner is the site party that pays the bill.
    cf_lines: dict[str, list[TemplateLine]] = {}
    avoided: dict[str, float | None] = {}
    cf_hash = None
    # The owner's electricity on the comparison site (E5-02): none on the analytic basis.
    cf_electricity: dict[str, dict[str, float | None]] = {}
    if same_party(owner, inputs.site_party):
        sides = P.classify_buses(n, parsed)
        if baseline is not None:
            cf_lines, avoided, cf_hash, cf_electricity = _baseline_counterfactual(
                baseline, n, cfg, fin, parsed, sides, inputs, accs, owner, lost_load,
                base_year, flags, actual=actual, contract_years=contract_years)
        else:
            cf_lines, avoided, cf_hash = _counterfactual(n, cfg, parsed, sides, inputs, vf,
                                                         accs, actual, owned, contracts,
                                                         lost_load, base_year, flags, fin=fin)
        no_load = _no_load_flag(n, baseline.plan if baseline is not None else None)
        if no_load:
            flags.append(no_load)

    # Grid-to-process 11: the lost product behind the `lost_production` lines,
    # on both sides of a site-today comparison.
    shortfall = _product_shortfall(n, inputs, accs, baseline if cf_lines else None)
    flags += _envelope_flags(n, parsed)
    flags += _starts_flags.flags(n, baseline if cf_lines else None, fin.analysis_years, shared=_several_parties(vf))

    # The storage LCOS's throughput and charging cost (owner decision 6).
    in_run = [x for x in owned_list if x not in off]
    storage_years = _storage_years(n, parsed, P.classify_buses(n, parsed), in_run,
                                   result_df, accs, flags, factors) \
        if any(c in _STORAGE_FRAMES for c, _a in in_run) else {}

    battery_lines = _battery_lines(n, cfg, fin, parsed, vf, owner, in_run, storage_years, factors,
                                   None if baseline is None else {a for _c, a in baseline.plan.kept},
                                   result_df, lost_load, owner_side, actual, flags)

    # P3's blocking input flags make the money of every period unknown (P3:
    # "the blocking ones make every period None"; review B3).
    blocking = P._blocking(inputs.input_flags)
    monthly_items = _monthly_items(parsed.import_tariff)
    month_shares = _month_shares(n, parsed, fin)

    # C5: degradation's first-order bill effect, per owner generator.
    templates, counterfactual = [], []
    for p in periods:
        k = _key(p)
        year, _hours = info[k]
        gen = gens[k]
        lines = list(actual[k])
        for b in blocking:
            lines.append(TemplateLine(key=f"ledger_input_not_established:{b}", stream="other",
                                      amount=None, esc_class="opex", source="ledger_input",
                                      source_id=b, period=k, money_year=base_year))
        for g in sorted(owner_gens):
            if gen[g] is None:
                flags.append(f"generation_not_established:{g}")
                lines.append(TemplateLine(key=f"generation_not_established:{g}", stream="other",
                                          amount=None, esc_class="opex", source="generation",
                                          source_id=g, period=k, money_year=base_year))
        if k in avoided:
            st = site_total[k]
            for g in sorted(owner_gens):
                if g not in fin.degradation_by_asset or gen[g] is None or gen[g] <= 0 or \
                        (st is not None and st <= 0):
                    continue
                share = None if st is None else gen[g] / st
                lines += _c5_pair(g, avoided[k], share, k, base_year, flags)
                lines += _split_c5_pairs(g, share, actual[k], cf_lines.get(k, []), vf,
                                         inputs.site_party, _s_items(parsed.import_tariff),
                                         k, base_year)
                flags += ["degradation_bill_first_order", "degradation_bill_volume_items_only"]
        lines = battery_lines(k, lines)
        f = factors[k]
        monthly: dict[str, float | None] = {}
        labels = set(_lp.local_months(n, parsed)[_mask(n, p)])
        if monthly_items and (f != 1.0 or not _lp.all_months(labels)):
            # A monthly item is billed for the months present only. A template
            # that represents a year (f == 1, a week weighted to 8,760 h) with
            # fewer than 12 billing months would book that month's charge as
            # the year's: None unless `annualise` (U1 follow-up g, owner rule).
            for item, restricted in monthly_items.items():
                if f == 1.0 and not fin.annualise and not restricted:
                    monthly[item] = None
                    flags.append(f"monthly_item_months_missing:{item}:{len(labels)}")
                elif restricted or not labels:
                    monthly[item] = None
                    flags.append(f"annualise_monthly_item_not_established:{item}")
                else:
                    monthly[item] = 1.0  # its bill counts the months already (`_month_shares`)
                    flags.append(f"template_annualised_monthly:{item}:"
                                 f"{_shares_text(month_shares.get(p, {}))}")
        # G-6: the extra assets' fixed O&M, after `_scale` (never annualised).
        templates.append(Template(first_year=year,
                                  lines=_scale(lines, f, monthly) + _extra_fom_lines(
                                      extra_finance, k, base_year),
                                  energy_mwh={g: e * f for g, e in gen.items()
                                              if e is not None and ("Generator", g) not in off},
                                  electricity_mwh=_annualised(electricity[k], f),
                                  money_year=year,
                                  storage=_scale_storage(storage_years.get(k, {}), f, base_year)))
        if k in cf_lines:
            counterfactual.append(Template(first_year=year,
                                           lines=_scale(cf_lines[k], f, monthly),
                                           electricity_mwh=_annualised(cf_electricity.get(k, {}), f),
                                           money_year=year))

    if conservation.ok is False:
        flags.append("ledger_conservation_failed")
    elif conservation.ok is None:
        flags.append("ledger_conservation_not_established")
    # Battery wear is disclosed beside the value flows and is no cash flow: not a case flag, so no case hash moves.
    flags += [f for f in ledger.flags if not f.startswith("battery_wear_")] + list(conservation.flags)

    lp_rate = _fin(getattr(cfg, "discount_rate", None))
    assets, rates, asset_flags = _assets(n, invest_list, discount_rate=lp_rate)
    twice = _drawn_twice(n, extras, assets)
    extra_flags = [f for f in extra_flags if f.removeprefix("extra_asset_may_double_count:") not in twice]
    extra_flags += [f"extra_asset_same_as_network_asset:{e}:{name}" for e, names in twice.items() for name in names]
    dates, cod_flags = _asset_cods(n, fin, invest_list)
    cod = min(dates.values())
    extra_dates, extra_cod_flags = _extra_cods(fin, extras, cod)
    # One COD per year across network assets AND extras (the axis is annual).
    by_year: dict[int, set[date]] = {}
    for d in [*dates.values(), *extra_dates.values()]:
        by_year.setdefault(d.year, set()).add(d)
    for year, same in sorted(by_year.items()):
        if len(same) > 1:
            raise FinanceRefused("cod_mismatch", f"the owner's assets and extras have different "
                                 f"CODs {sorted(same)} in one year {year} (the axis is annual)")
    _stage_rules(n, periods, info[_key(periods[0])][0], invest_list, dates, extras,
                 extra_dates, cod)
    flags += asset_flags + cod_flags + extra_flags + extra_cod_flags
    flags += _without_owner_flags(n, parsed, vf, fin, extras, lp_rate,
                                  compared=same_party(owner, inputs.site_party))
    # P5c: `asset_cod` names every invested asset only when they differ, so an
    # unstaged case keeps its hash. A later extra's fixed O&M starts in its period.
    asset_cod = {**dates, **extra_dates} if len({*dates.values(), *extra_dates.values()}) > 1 \
        else {}
    late = {name: d.year for name, d in extra_dates.items() if d.year > cod.year}
    if late:
        templates = list(_drop_fom_before_stages(tuple(templates), late))
    if extras and fin.currency_year is None:
        # The extras' costs are in the caller's money; with no case currency year
        # nothing says whether it matches (IC G2 gate r1 note 5).
        flags.append("extra_asset_money_year_unstated")
    # H2e: the CO2 lines priced per operating year, now that the COD is known.
    templates, counterfactual = _price_co2(templates, counterfactual,
                                           getattr(parsed, "co2_price", None), cod.year, flags)
    # MONEY-YEAR-2, -3: the costs the network records in another money year, in the case's.
    money = to_case_money(n, owned_list, assets, templates, counterfactual, fin, base_year)
    conversions = worth_naming(money.conversions + conversions)
    lp = LpBasis(discount_rate=lp_rate,
                 inflation_rate=_fin(getattr(cfg, "inflation_rate", None)),
                 auto_discount_periods=bool(getattr(cfg, "auto_discount_periods", False)),
                 asset_discount_rates=rates,
                 annuity_rate_basis=basis_in_force(cfg))
    case = FinanceCase(inputs=fin, owner=owner, base_year=base_year, cod=cod,
                       templates=money.templates, assets=money.assets + extra_finance,
                       flags=tuple(dict.fromkeys(flags)),
                       counterfactual=money.counterfactual, lp_basis=lp,
                       counterfactual_hash=cf_hash, conservation_ok=conservation.ok,
                       extra_assets=extras, asset_cod=asset_cod,
                       product_shortfall=shortfall, money_conversions=conversions,
                       unknown_output=(_unknown_output(baseline.network, parsed, cf_electricity.values())
                                       if cf_electricity else {})
                       | _unknown_output(n, parsed, electricity.values()),
                       new_capacity_share=_new_capacity_share(n, baseline if cf_lines else None),
                       product_equipment=_product_equipment(n, baseline if cf_lines else None, other_output, assets),
                       party_scope=_party_scope(ledger, vf, owner))
    # DC chain 45: each cycling battery's fading part takes the life its
    # dispatch's cycling gives it, before any reader schedules a re-buy.
    if degradation is None:
        # A degradation-free basis: the cycling it was not established for
        # is not a caveat of this case.
        return dataclasses.replace(case, flags=tuple(
            f for f in case.flags if not f.startswith("degradation_dispatch_not_established:")))
    case, deg_flags = apply_degradation(case, degradation)   # GENERIC_LFP: the curve `assumptions_digest` keys
    if deg_flags:
        case = dataclasses.replace(case, flags=tuple(dict.fromkeys(case.flags + tuple(deg_flags))))
    return case


# ── the hash ─────────────────────────────────────────────────────────────────

def _canon(o):
    if dataclasses.is_dataclass(o) and not isinstance(o, type):
        out = {f.name: _canon(getattr(o, f.name)) for f in dataclasses.fields(o)}
        # IC G2 plan G-5: exactly `FinanceCase.extra_assets == ()` is omitted, so
        # a case without extras keeps its S0b hash (no generic empty-tuple rule).
        if isinstance(o, FinanceCase) and o.extra_assets == ():
            del out["extra_assets"]
        # campus-IC 02/05: no campus summary keeps the hash.
        if isinstance(o, FinanceCase) and o.campus is None:
            del out["campus"]
        # E6-09: a campus study that does not say how many items it left out of its costs keeps the hash.
        if isinstance(o, CampusSummary) and o.not_costed is None:
            del out["not_costed"]
        # A line with no part of a battery keeps its hash (E5-23).
        if isinstance(o, TemplateLine) and o.battery == ():
            del out["battery"]
        # campus-IC 04 (GK point 5): an extra without a lineage keeps its hash.
        # DC chain 45: a storage year without cycling keeps its hash.
        if isinstance(o, StorageYear):
            for k in ("cycles", "depth_of_discharge"):
                if getattr(o, k) is None:
                    del out[k]
            if o.cycle_counts == ():
                del out["cycle_counts"]
        if isinstance(o, ExtraOwnerAsset):
            if o.renewals == ():
                del out["renewals"]
            if o.service_to is None:
                del out["service_to"]
            if o.existing_renewal is False:
                del out["existing_renewal"]
            # CAMPUS-DEPR-1: read from the study's library and campus file, which `source_hash` covers.
            del out["voltage_kv"], out["only_plant"]
            if o.stands_for == ():
                del out["stands_for"]
            if o.money_year is None:            # MONEY-YEAR-2: in the case's money
                del out["money_year"]
        # P5 (staged builds) likewise: a case without stages, at the default
        # lead, keeps its pre-P5 hash.
        if isinstance(o, FinanceCase):
            if not o.asset_cod:
                del out["asset_cod"]
            # Grid-to-process 11: a case without a product shortfall keeps its hash.
            if not o.product_shortfall:
                del out["product_shortfall"]
            # DC chain 45: a case without degradation keeps its hash.
            if not o.degradation:
                del out["degradation"]
            # END-VALUE-1: a stored case valued by the older rule reads out of date.
            if o.inputs.terminal_value.method == "remaining_life_annuity":
                out["end_value"] = "real rate, last year's prices"
            # K4 (party board): a case without other parties keeps its hash; with
            # them it enters the hash, since the report reads it.
            if not o.party_scope:
                del out["party_scope"]
            # MONEY-YEAR-2: only a converted cost changes a figure, so only it enters
            # the hash; a case that converts nothing keeps its hash.
            out["money_conversions"] = [_canon(c) for c in o.money_conversions
                                        if c.converted is not None]
            if not out["money_conversions"]:
                del out["money_conversions"]
            if o.inputs.stage_capex_lead_years == 1 and isinstance(out.get("inputs"), dict):
                out["inputs"].pop("stage_capex_lead_years", None)
            # The island-capability break-even's outage hours (2026-10-15): not stated, the
            # case keeps its hash; stated, the report re-runs to state its figures.
            if o.inputs.island_outage is None and isinstance(out.get("inputs"), dict):
                out["inputs"].pop("island_outage", None)
            # template-e2e 64: the no-load flags only choose the report's words, so a
            # no-load plant's case keeps its hash and its stored reports stay current.
            if isinstance(out.get("flags"), list):
                out["flags"] = [f for f in out["flags"] if f not in _NO_LOAD_FLAGS]
        # Walk 03 case B: an asset without a terminal-only life keeps its hash.
        if isinstance(o, AssetFinance) and o.terminal_lifetime_years is None:
            del out["terminal_lifetime_years"]
        # REAL-RATE-1: the annuity's basis is an input only where it moves the rate (`goal_free_config`).
        if isinstance(o, LpBasis) and (o.annuity_rate_basis != "real" or not o.inflation_rate):
            del out["annuity_rate_basis"]
        # A line that is not a difference line (IPP ticket 01) keeps its hash.
        if isinstance(o, TemplateLine) and o.price_qty_mwh is None:
            del out["price_qty_mwh"]
        # A line that is no sale under a contract (E5-01) keeps its hash.
        if isinstance(o, TemplateLine) and not o.sale:
            del out["sale"]
        # A line whose contract starts with the case (E5-20) keeps its hash.
        if isinstance(o, TemplateLine) and o.start_year is None:
            del out["start_year"]
        # A line that grows at a rate (E5-08) keeps its hash.
        if isinstance(o, TemplateLine) and o.amount_by_year == ():
            del out["amount_by_year"]
        # E5-02 likewise: a line that buys no product, a hand case's templates, an analytic basis.
        if isinstance(o, TemplateLine) and not o.product:
            del out["product"]
        if isinstance(o, TemplateLine) and not o.other_output:
            del out["other_output"]
        if isinstance(o, Template) and o.electricity_mwh is None:
            del out["electricity_mwh"]
        if isinstance(o, FinanceCase) and not o.new_capacity_share:
            del out["new_capacity_share"]
        if isinstance(o, FinanceCase) and not o.unknown_output:
            del out["unknown_output"]
        if isinstance(o, FinanceCase) and not o.product_equipment:
            del out["product_equipment"]
        return out
    if hasattr(o, "model_dump"):
        return _canon(o.model_dump(mode="json"))
    if isinstance(o, dict):
        return {str(k): _canon(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_canon(v) for v in o]
    if isinstance(o, float):
        return o if math.isfinite(o) else None
    if isinstance(o, date):
        return o.isoformat()
    return o


def finance_case_hash(case: FinanceCase) -> str:
    """sha256[:16] of the case's canonical JSON (the report's staleness)."""
    blob = json.dumps(_canon(case), sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(blob.encode()).hexdigest()[:16]
