"""
Edge Investment Case — commercial contracts (Phase 0, WP0.1).

Design: docs/superpowers/specs/2026-09-26-edge-investment-case-design.md §4.1
Plan:   docs/superpowers/plans/2026-09-26-edge-investment-case-p0-p1.md WP0.1

Skeleton shapes only — no billing, LP-binding or library behaviour. Later
phases FILL fields; they do not renegotiate names or enums pinned here.
Nothing here imports ``services``.
"""
from __future__ import annotations

import math

from datetime import date
from typing import Annotated, Any, Callable, Literal, Union

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_serializer, model_validator

# ------------------------------------------------------------------ enums

ParticipantRole = Literal[
    "site_owner", "developer", "investor", "lender", "tax_equity", "dso",
    "tso", "retailer", "tenant", "landlord", "hub_member", "offtaker", "other",
]

ValueStreamKind = Literal[
    "energy_import", "energy_export", "network_capacity", "network_energy",
    "demand_charge", "retail_fixed", "ancillary", "dr_availability",
    "dr_activation", "ppa_settlement", "cfd_settlement", "certificates",
    "lease", "eaas_fee", "fuel", "fom", "vom", "capex", "incentive", "tax",
    "debt_service", "energy_wholesale", "lost_production", "other",
]

TariffItemKind = Literal["energy", "demand", "capacity", "fixed", "certificate", "tax_levy"]
TariffUnit = Literal["per_kwh", "per_kw_month", "per_kw_year", "per_month", "per_kva_year",
                     "per_day"]
Settlement = Literal["15min", "30min", "h"]
MeasuredOn = Literal["import", "export", "net", "peak_import"]
Direction = Literal["cost", "revenue"]
ConnectionKind = Literal["firm", "non_firm_static", "non_firm_dynamic", "fca"]
PpaKind = Literal["pay_as_produced", "baseload", "as_consumed_btm", "sleeved"]
# The ENTSO-E bidding zones a market pack is for: exactly the keys of
# `services.market_prices.BIDDING_ZONES` (S1), pinned by test_market_packs (a
# literal here: the models layer stays free of the service layer).
BiddingZone = Literal[
    "AT", "BE", "BG", "CH", "CZ", "DE-LU", "DK-1", "DK-2", "EE", "ES", "FI", "FR",
    "GR", "HR", "HU", "IE-SEM", "IT-CALA", "IT-CNOR", "IT-CSUD", "IT-NORD",
    "IT-SARD", "IT-SICI", "IT-SUD", "LT", "LV", "NL", "NO-1", "NO-2", "NO-3",
    "NO-4", "NO-5", "PL", "PT", "RO", "RS", "SE-1", "SE-2", "SE-3", "SE-4", "SI",
    "SK"
]


# ------------------------------------------------------------------ participants


class Participant(BaseModel):
    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    role: ParticipantRole
    currency: str = Field(default="EUR", min_length=3, max_length=3)


class ValueStream(BaseModel):
    id: str = Field(min_length=1)
    kind: ValueStreamKind
    label: str | None = None


class AllocationKey(BaseModel):
    """How a shared stream is split across participants (energy-hub templates)."""

    basis: Literal["contracted_capacity", "peak_contribution", "energy", "fixed_shares"]
    shares: dict[str, float] | None = None  # participant id -> share, for fixed_shares

    @model_validator(mode="after")
    def _fixed_shares_sum_to_one(self) -> "AllocationKey":
        if self.basis == "fixed_shares":
            if not self.shares:
                raise ValueError("fixed_shares needs a non-empty shares map")
            total = sum(self.shares.values())
            if abs(total - 1.0) > 1e-9:
                raise ValueError(f"fixed shares must sum to 1, got {total}")
        return self


# ------------------------------------------------------------------ value flows (P3 WP3.0)

# The default external counterparties of a value-flow ledger (plan P3 WP3.0).
# Tariff items default to `retailer` (energy, fixed, certificate), `dso`
# (demand, capacity) and `tax_authority` (tax_levy); asset costs go to the
# supplier externals; the export price and grid-side commodity to `market`.
DEFAULT_EXTERNALS = ("retailer", "dso", "tso", "market", "tax_authority",
                     "capex_supplier", "om_contractor")


class TariffPayeeRule(BaseModel):
    """Who is paid a tariff item: by item id (wins) or by item kind."""

    kind: TariffItemKind | None = None
    item_id: str | None = None
    payee: str = Field(min_length=1)

    @model_validator(mode="after")
    def _names_a_target(self) -> "TariffPayeeRule":
        if self.kind is None and self.item_id is None:
            raise ValueError("a tariff payee rule names a kind or an item_id")
        return self


class AssetOwnership(BaseModel):
    asset_id: str = Field(min_length=1)
    component: Literal["Generator", "StorageUnit", "Store", "Link", "Line", "Transformer"]
    owner: str = Field(min_length=1)


class HubMember(BaseModel):
    link: str = Field(min_length=1)
    participant: str = Field(min_length=1)
    contracted_mw: float | None = Field(default=None, gt=0)


#: The shared ledger sources a party-board split can name (site-commercial-ux
#: 04, K4): the whole bill, one bill item, the connection fees, the export price.
SPLIT_STREAMS = ("bill", "connection", "export_price")


class StreamSplit(BaseModel):
    """One stream's split across participants (the party board, K4): the site
    party pays (or is paid) the shared source, and each other party in
    `shares` pays the site its share of it. `stream` is `bill` (every bill
    item), `bill:<item_id>` (one item; wins over `bill`), `connection` or
    `export_price`."""

    stream: str = Field(min_length=1)
    shares: dict[str, float]

    @model_validator(mode="after")
    def _valid(self) -> "StreamSplit":
        head, sep, item = self.stream.partition(":")
        if head not in SPLIT_STREAMS or (sep and (head != "bill" or not item.strip())):
            raise ValueError(f"unknown split stream {self.stream}: "
                             "bill, bill:<item_id>, connection or export_price")
        if not self.shares:
            raise ValueError("a split needs a non-empty shares map")
        if any(not (v == v) or v < 0 or v > 1 for v in self.shares.values()):
            raise ValueError("each share is between 0 and 1")
        total = sum(self.shares.values())
        if abs(total - 1.0) > 1e-9:
            raise ValueError(f"split shares must sum to 1, got {total}")
        return self


class ValueFlowConfig(BaseModel):
    """Participants and the assignment of every money flow (spec §7; P3 WP3.0).

    Structural checks only: parties are checked against the contracts and the
    network at the value-flows route (`services.commercial.participants`), so a
    stale party is a ledger flag, never an invalid commercial config. Stored RAW
    on `CommercialConfig.value_flows` and validated lazily (plan C8)."""

    template: Literal["single_owner", "btm_ppa", "landlord_tenant", "dso_developer",
                      "energy_hub", "data_centre", "c_and_i", "ipp", "e_mobility",
                      "custom"] = "custom"
    template_version: str | None = None
    built_digest: str | None = None
    # What the template builder read (WP3.2): the site-side assets, the
    # contracts' parties and assets, the PoC — `template_stale` when they differ.
    built_inputs_digest: str | None = None
    participants: list[Participant] = Field(default_factory=list)
    externals: list[str] = Field(default_factory=lambda: list(DEFAULT_EXTERNALS))
    tariff_payees: list[TariffPayeeRule] = Field(default_factory=list)
    asset_owners: list[AssetOwnership] = Field(default_factory=list)
    hub_members: list[HubMember] = Field(default_factory=list)
    allocation: AllocationKey | None = None
    export_revenue_to: Literal["site_party", "asset_owner"] = "site_party"
    # Who is paid the connection agreement's fees; None = `dso` (WP3.1 review #4).
    connection_fee_payee: str | None = None
    # The party board's per-stream splits (site-commercial-ux 04, K4).
    splits: list[StreamSplit] = Field(default_factory=list)

    @model_serializer(mode="wrap")
    def _omit_empty_splits(self, handler):
        # K4: a config without splits serialises as before them, so stored
        # configs, template sidecars and input fingerprints keep their bytes.
        out = handler(self)
        if isinstance(out, dict) and not self.splits:
            out.pop("splits", None)
        return out


# ------------------------------------------------------------------ series refs


class SeriesSemanticsRef(BaseModel):
    """A pinned semantic manifest version of a series (LG-03): `hash` is the
    sha256 of the manifest's canonical JSON."""

    model_config = {"extra": "forbid"}
    version: int = Field(ge=1)
    hash: str = Field(pattern=r"^[0-9a-f]{64}$")


class PriceSeriesRef(BaseModel):
    """Reference into the Library series store (spec decision 17)."""

    id: str = Field(min_length=1)
    version: int = Field(ge=1)
    hash: str = Field(min_length=8)
    source: str
    vintage_year: int | None = None
    provider: str | None = None
    # LG-03: the semantic manifest bound to exactly this numeric ref
    # (`services/library/series_semantics`). Left out of every dump while None,
    # so a legacy ref, config, sidecar and fingerprint keeps its bytes.
    semantics: SeriesSemanticsRef | None = None

    @model_serializer(mode="wrap")
    def _omit_unbound_semantics(self, handler):
        out = handler(self)
        if isinstance(out, dict) and self.semantics is None:
            out.pop("semantics", None)
        return out


TimeSeriesRef = PriceSeriesRef  # one ref type; the kind lives in the Library item


# ------------------------------------------------------------------ tariffs


LibraryItemKind = Literal["tariff", "contract", "connection_agreement"]


class LibraryItemRef(BaseModel):
    """A pinned Library item version (P2 WP2.4a): `hash` is the sha256 of the
    item's canonical JSON — `hashing.library_item_digest(model)` for a tariff
    or a connection agreement; for a contract, the canonical JSON with its
    `type` added (`services/library/items._canonical_bytes`)."""

    kind: LibraryItemKind
    id: str = Field(min_length=1)
    version: int = Field(ge=1)
    hash: str = Field(min_length=64, max_length=64)


class TariffPeriod(BaseModel):
    """Season × weekday × time-window applicability with one rate.

    Empty ``months``/``weekdays`` mean "all". ``start_hour``/``end_hour`` are
    [start, end) on the local clock; both None means the whole day. Periods
    are evaluated in list order; the first match wins, so a catch-all goes last.
    """

    name: str = Field(min_length=1)
    rate: float = Field(allow_inf_nan=False)  # a NaN rate would price nothing silently
    months: list[int] = Field(default_factory=list)
    weekdays: list[int] = Field(default_factory=list)  # 0 = Monday
    start_hour: int | None = Field(default=None, ge=0, le=23)
    end_hour: int | None = Field(default=None, ge=1, le=24)
    # Tier rates of THIS period (URDB `energyratestructure[period][tier]`), aligned
    # with the item's `tiers` thresholds (IC P2 WP2.1a-ii). Set on every period of a
    # windowed tiered item, whose `Tier.rate` are then 0; absent otherwise.
    tier_rates: list[float] | None = None

    @model_validator(mode="after")
    def _window(self) -> "TariffPeriod":
        if self.tier_rates is not None and not all(math.isfinite(r) for r in self.tier_rates):
            raise ValueError("tier_rates must be finite")
        if (self.start_hour is None) != (self.end_hour is None):
            raise ValueError("start_hour and end_hour must be set together")
        if self.start_hour is not None and self.end_hour <= self.start_hour:
            raise ValueError("end_hour must be after start_hour")
        if any(m < 1 or m > 12 for m in self.months):
            raise ValueError("months are 1..12")
        if any(d < 0 or d > 6 for d in self.weekdays):
            raise ValueError("weekdays are 0..6")
        return self


class Tier(BaseModel):
    """Cumulative-volume tier: applies to volume above ``threshold`` up to the next one."""

    threshold: float = Field(ge=0, allow_inf_nan=False)
    rate: float = Field(allow_inf_nan=False)


class Ratchet(BaseModel):
    """A demand ratchet: billed demand ≥ `share` × the maximum ACTUAL peak of the
    lookback months (IC P2 WP2.1a-iii adds two URDB modes):

    * range mode (`lookback_months = N`, URDB `lookbackRange`): the N months
      before; with `cyclic_year` the lookback wraps within the rate year
      (January reads December of the SAME year — REopt's steady-state year);
    * months mode (`months = [...]`, URDB `lookbackMonths`): year-wide — every
      month of the rate year is billed at least `share` × the maximum actual
      peak over the designated months of that year.

    Exactly one of `lookback_months` / `months` is set.
    """

    lookback_months: int | None = Field(default=None, ge=1, le=36)
    share: float = Field(gt=0, le=1)
    months: list[int] | None = None
    cyclic_year: bool = False

    @model_validator(mode="after")
    def _one_mode(self) -> "Ratchet":
        if (self.lookback_months is None) == (self.months is None):
            raise ValueError("a ratchet sets exactly one of lookback_months (range mode) and "
                             "months (designated months)")
        if self.months is not None:
            if not self.months or any(m < 1 or m > 12 for m in self.months) \
                    or len(set(self.months)) != len(self.months):
                raise ValueError("ratchet months are unique values in 1..12")
            if self.cyclic_year:
                raise ValueError("cyclic_year applies to range mode only (months mode is "
                                 "year-wide by definition)")
        if self.cyclic_year and self.lookback_months is not None and self.lookback_months > 11:
            raise ValueError("cyclic_year wraps within one rate year: lookback_months ≤ 11")
        return self


class MinimumDemand(BaseModel):
    """A minimum bill on the contracted demand (task 92): the billed demand of the item is at
    least `share` × `contracted_kw` in every charged month, whatever the site used. Grid and
    generation charges are separate items, each with its own share. The minimum is once a month,
    so the item has one window over all hours (it may name months); it is a cost on import, per kW
    and month. One contracted figure holds for every stage of the site."""

    model_config = ConfigDict(extra="forbid")

    share: float = Field(gt=0, le=1)
    contracted_kw: float = Field(gt=0, allow_inf_nan=False)

    @property
    def floor_kw(self) -> float:
        return self.share * self.contracted_kw


class TariffItem(BaseModel):
    id: str = Field(min_length=1)
    kind: TariffItemKind
    unit: TariffUnit
    periods: list[TariffPeriod] = Field(min_length=1)
    tiers: list[Tier] | None = None
    ratchet: Ratchet | None = None
    minimum_demand: MinimumDemand | None = None
    settlement: Settlement = "15min"
    measured_on: MeasuredOn = "import"
    direction: Direction = "cost"

    @model_serializer(mode="wrap")
    def _omit_no_minimum(self, handler):
        # An item without a minimum serialises as before the field, so stored configs,
        # template sidecars and input fingerprints keep their bytes (task 92).
        out = handler(self)
        if isinstance(out, dict) and self.minimum_demand is None:
            out.pop("minimum_demand", None)
        return out

    @model_validator(mode="before")
    @classmethod
    def _migrate_p1_windowed_tiers(cls, data):
        """The P1 shape — tiers with their rates on `Tier.rate` and periods that
        are not one catch-all — means "the same tier rates in every window".
        Migrate it losslessly to per-period `tier_rates` (and `Tier.rate` 0), so
        persisted P1 configs keep validating and a single windowed period bills
        only inside its window (IC P2 WP2.1a-ii review #1/#2)."""
        if not isinstance(data, dict):
            return data
        tiers, periods = data.get("tiers"), data.get("periods")
        if not isinstance(tiers, list) or not isinstance(periods, list) or not tiers or not periods:
            return data                     # malformed or absent: field validation reports it

        def get(o, k):
            return o.get(k) if isinstance(o, dict) else getattr(o, k, None)

        if any(get(per, "tier_rates") is not None for per in periods):
            return data
        catch_all = (len(periods) == 1 and not get(periods[0], "months")
                     and not get(periods[0], "weekdays") and get(periods[0], "start_hour") is None)
        if catch_all:
            return data                     # P1 single catch-all tiers: unchanged semantics
        raw = [get(t, "rate") for t in tiers]
        if not all(isinstance(r, (int, float)) and not isinstance(r, bool) for r in raw):
            return data                     # a bad rate: field validation reports it
        rates = [float(r) for r in raw]

        def with_rates(per):
            if isinstance(per, dict):
                return {**per, "tier_rates": list(rates)}
            return per.model_copy(update={"tier_rates": list(rates)})

        def zeroed(t):
            if isinstance(t, dict):
                return {**t, "rate": 0.0}
            return t.model_copy(update={"rate": 0.0})

        return {**data, "periods": [with_rates(per) for per in periods],
                "tiers": [zeroed(t) for t in tiers]}

    @model_validator(mode="after")
    def _tiers_monotone(self) -> "TariffItem":
        if self.tiers:
            th = [t.threshold for t in self.tiers]
            if any(b <= a for a, b in zip(th, th[1:])):
                raise ValueError("tier thresholds must be strictly increasing")
        if self.ratchet is not None and self.kind != "demand":
            raise ValueError("ratchet only applies to demand items")
        if self.minimum_demand is not None:
            if self.kind != "demand":
                raise ValueError("minimum_demand only applies to demand items")
            p0 = self.periods[0]
            if len(self.periods) != 1 or p0.weekdays or p0.start_hour is not None:
                # Once a month on the contracted demand: a second window would bill it twice.
                raise ValueError(f"item {self.id}: minimum_demand needs one window over all "
                                 "hours of the month (months may be named)")
            if self.direction != "cost" or self.measured_on == "export":
                raise ValueError(f"item {self.id}: minimum_demand applies to a cost on import, "
                                 "not to an item that pays the site or is measured on export")
            if self.unit != "per_kw_month":
                raise ValueError(f"item {self.id}: minimum_demand is in contracted kW and needs "
                                 "the unit per_kw_month")
        with_rates = [per for per in self.periods if per.tier_rates is not None]
        if with_rates and not self.tiers:
            raise ValueError(f"item {self.id!r}: tier_rates need the item's tiers (thresholds)")
        p0 = self.periods[0]
        windowed = len(self.periods) > 1 or bool(p0.months or p0.weekdays
                                                 or p0.start_hour is not None)
        if self.tiers and (with_rates or windowed):
            # A windowed tiered item (IC P2 WP2.1a-ii): one threshold list, each
            # period's own rates; `Tier.rate` must be 0 so rates have one source.
            for per in self.periods:
                if per.tier_rates is None or len(per.tier_rates) != len(self.tiers):
                    raise ValueError(
                        f"item {self.id!r}: every period of a windowed tiered item needs "
                        f"tier_rates with {len(self.tiers)} rates (period {per.name!r})")
            if any(t.rate != 0 for t in self.tiers):
                raise ValueError(f"item {self.id!r}: a windowed tiered item takes its rates from "
                                 "the periods' tier_rates; every Tier.rate must be 0")
        if self.kind == "demand" or self.measured_on == "peak_import":
            # Billed as demand (the engine's and LP's `_is_demand`). A demand
            # WINDOW is the set of periods sharing a name (a URDB period is
            # several [start, end) fragments; IC P2 WP2.1a-0), and it has ONE
            # rate in any month. Checked on the EFFECTIVE first match, exactly:
            # matching depends only on month, weekday and whole hour, so the
            # 12 × 7 × 24 grid covers every case — a shadowed same-name default
            # stays valid, weekday/weekend variants at two rates do not.
            if "|" in self.id or any("|" in per.name for per in self.periods):
                raise ValueError(f"demand item {self.id!r}: '|' is reserved (it joins the LP "
                                 "peak keys) and may not appear in the item id or period names")
            seen: dict[tuple[int, str], float] = {}
            for month in range(1, 13):
                for weekday in range(7):
                    for hour in range(24):
                        for per in self.periods:
                            if per.months and month not in per.months:
                                continue
                            if per.weekdays and weekday not in per.weekdays:
                                continue
                            if per.start_hour is not None and not (
                                    per.start_hour <= hour < per.end_hour):
                                continue
                            val = (per.rate, tuple(per.tier_rates or ()))
                            prev = seen.setdefault((month, per.name), val)
                            if prev != val:
                                raise ValueError(
                                    f"demand item {self.id!r}: the window {per.name!r} has two "
                                    f"rates ({prev} and {val}) in month {month}; one demand "
                                    "window has one rate per month")
                            break
        return self


#: The ISO 4217 currency a jurisdiction's tariffs are priced in, by the ISO 3166
#: alpha-2 code that starts the jurisdiction (`NL`, `US-CA`, `GB`); `EU` names the euro
#: area. A jurisdiction outside it (e.g. `generic`) implies no currency.
#: FROZEN (GK B C1, gridspine-library-eu 01): a stored tariff that states no currency
#: reads as the one this map implies, and an implied currency is left out of its hash, so
#: changing an entry changes what stored items mean. It is a hash-recipe change, never an
#: in-place edit; `tests/test_tariff_currency_gate.py` pins the map.
JURISDICTION_CURRENCY: dict[str, str] = {
    **{c: "EUR" for c in ("AT", "BE", "CY", "DE", "EE", "ES", "FI", "FR", "GR", "HR", "IE",
                          "IT", "LT", "LU", "LV", "MT", "NL", "PT", "SI", "SK", "EU")},
    "GB": "GBP", "UK": "GBP", "US": "USD", "CA": "CAD", "CH": "CHF", "AU": "AUD",
    "NZ": "NZD", "DK": "DKK", "SE": "SEK", "NO": "NOK", "PL": "PLN", "CZ": "CZK",
    "HU": "HUF", "RO": "RON", "JP": "JPY",
}
#: A jurisdiction that changed currency: (the date it changed, before, from then on).
#: Read on the tariff's `valid_from`. Bulgaria joined the euro on 2026-01-01.
JURISDICTION_CURRENCY_CHANGES: dict[str, tuple[date, str, str]] = {
    "BG": (date(2026, 1, 1), "BGN", "EUR"),
}


def jurisdiction_currency(jurisdiction: str | None, valid_from: date | str | None = None
                          ) -> str | None:
    """The currency `jurisdiction` implies (`NL` -> `EUR`, `US-CA` -> `USD`) for a tariff
    valid from `valid_from`, or None. A changeover jurisdiction without a date is None."""
    code = str(jurisdiction or "").strip().upper().replace("_", "-").split("-", 1)[0]
    if code in JURISDICTION_CURRENCY_CHANGES:
        on, before, after = JURISDICTION_CURRENCY_CHANGES[code]
        try:
            start = valid_from if isinstance(valid_from, date) else date.fromisoformat(
                str(valid_from))
        except ValueError:
            return None
        return after if start >= on else before
    return JURISDICTION_CURRENCY.get(code)


#: The serialization context that keeps an implied currency in a dump (an API read).
RESOLVED_CURRENCY_KEY = "resolved_currency"
RESOLVED_CURRENCY = {RESOLVED_CURRENCY_KEY: True}


#: The currency a defaults-pack stamp names for a tariff, `(pack_hash, tariff_id) ->
#: currency | None`, and the error class it raises for a pack it cannot read
#: (gridspine-library-eu 05). A model module holds no service imports, so
#: `services.commercial.stamp_currency` registers both; `_drop_stamp_echo` reads them.
_STAMP_CURRENCY: tuple[Callable[[str, str], str | None], type[Exception]] | None = None


def register_stamp_currency(lookup: Callable[[str, str], str | None],
                            unreadable: type[Exception]) -> None:
    global _STAMP_CURRENCY
    _STAMP_CURRENCY = (lookup, unreadable)


class TariffStampUnreadableError(ValueError):
    """A tariff read sent back with its stamp-read currency while its defaults pack
    cannot be read (gridspine-library-eu 05, GK A G5-1): it is refused, never stored
    with the currency. A plain `ValueError` subclass, so pydantic reports it as a
    value error carrying this instance in `ctx["error"]`."""

    code = "tariff_stamp_unreadable"


def _stamp_unreadable(data: dict, why: str) -> TariffStampUnreadableError:
    return TariffStampUnreadableError(
        f"Tariff \u201c{data.get('id')}\u201d was read with the currency of its "
        f"defaults pack {data['pack_hash']}, which cannot be read now ({why}), so it "
        "is not saved. Reload the tariff, or state its currency."
    )


def _drop_stamp_echo(data: dict) -> dict:
    """A tariff payload sent back as it was read (`binding.tariff_payload_read`), minus
    what the read added (gridspine-library-eu 05, GK A G5-1): the read-only
    `currency_source` key always, and a currency the read took from the `pack_hash`
    stamp when it still equals the stamp's. A currency that differs is stated content.
    So a read then written back unchanged stores the same bytes and hashes. A pack that
    cannot be read, or no registered lookup, refuses the write
    (`tariff_stamp_unreadable`): never stored with the currency."""
    source = data.get("currency_source")
    data = {k: v for k, v in data.items() if k != "currency_source"}
    if source != "stamp" or not data.get("currency") or not data.get("pack_hash"):
        return data
    if _STAMP_CURRENCY is None:
        raise _stamp_unreadable(data, "no defaults-pack lookup is registered")
    lookup, unreadable = _STAMP_CURRENCY
    try:
        stamped = (lookup(data["pack_hash"], data.get("id")) or "").strip().upper()
    except unreadable as exc:
        raise _stamp_unreadable(data, str(exc)) from exc
    if stamped and data["currency"] == stamped:
        data = {k: v for k, v in data.items() if k != "currency"}
    return data


class Tariff(BaseModel):
    id: str = Field(min_length=1)
    name: str
    jurisdiction: str = Field(min_length=2)
    dso_or_retailer: str | None = None
    valid_from: date
    valid_to: date | None = None
    items: list[TariffItem] = Field(min_length=1)
    pack_hash: str | None = None
    # URDB fields a partial import could not map (P2 WP2.4b-i): the engine
    # bills the rest and flags `tariff_incomplete` with `total = None`.
    unsupported_fields: list[str] = Field(default_factory=list)
    # The ISO 4217 currency every rate is in (gridspine-library-eu 01, owner Q-GS-1).
    # Unstated, it is the jurisdiction's (`jurisdiction_currency`); None only when the
    # jurisdiction implies none (`generic`), and then nothing guesses it. A Library
    # write refuses a tariff whose currency stays None (`items.validate_payload`).
    # Outside the hash (GK B C2/C3): every dump leaves out a currency the jurisdiction
    # implies, so each stored, hashed or fingerprinted form (the Library canonical bytes,
    # hash recipes 1 and 2, the stored commercial config) is byte-identical to before;
    # one that differs from it is content. An API read states it: dump with
    # `context=RESOLVED_CURRENCY`, or `tariff_payload_resolved`.
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")

    @model_validator(mode="before")
    @classmethod
    def _currency_from_jurisdiction(cls, data: Any) -> Any:
        if isinstance(data, dict) and "currency_source" in data:
            data = _drop_stamp_echo(data)
        if isinstance(data, dict) and data.get("currency") is None:
            implied = jurisdiction_currency(data.get("jurisdiction"), data.get("valid_from"))
            if implied is not None:
                data = {**data, "currency": implied}
        return data

    @model_serializer(mode="wrap")
    def _omit_implied_currency(self, handler, info):
        out = handler(self)
        if isinstance(out, dict) and "currency" in out \
                and not (info.context or {}).get(RESOLVED_CURRENCY_KEY) \
                and self.currency == jurisdiction_currency(self.jurisdiction, self.valid_from):
            out.pop("currency")
        return out

    @model_validator(mode="after")
    def _unique_item_ids(self) -> "Tariff":
        ids = [i.id for i in self.items]
        if len(ids) != len(set(ids)):
            raise ValueError("tariff item ids must be unique")
        if self.valid_to is not None and self.valid_to < self.valid_from:
            raise ValueError("valid_to must not precede valid_from")
        return self


def tariff_payload_resolved(payload: Any) -> Any:
    """A stored tariff payload with the currency it reads as (an API read, GK B C2);
    anything that is not a valid tariff is returned unchanged."""
    if not isinstance(payload, dict):
        return payload
    try:
        cur = Tariff.model_validate(payload).currency
    except ValueError:
        return payload
    return {**payload, "currency": cur} if cur is not None and "currency" not in payload \
        else payload


# ------------------------------------------------------------------ connection


class ConnectionAgreement(BaseModel):
    kind: ConnectionKind
    import_cap_mw: float = Field(ge=0)
    export_cap_mw: float | None = Field(default=None, ge=0)
    envelope: TimeSeriesRef | None = None
    curtailment_hours_per_year: float | None = Field(default=None, ge=0)
    curtailment_compensation_eur_per_mwh: float | None = Field(default=None, ge=0)
    capacity_fee: TariffItem | None = None
    available_from: date
    group: str | None = None
    # The Library template this agreement was copied from (P2 WP2.4a):
    # provenance only — nothing resolves it at solve time.
    library_ref: LibraryItemRef | None = None

    @model_validator(mode="after")
    def _kind_requirements(self) -> "ConnectionAgreement":
        if self.kind == "non_firm_dynamic" and self.envelope is None:
            raise ValueError("non_firm_dynamic needs an envelope series")
        if self.kind == "fca" and self.envelope is None \
                and self.curtailment_hours_per_year is None:
            raise ValueError("fca needs an envelope or curtailment_hours_per_year")
        if self.capacity_fee is not None and self.capacity_fee.kind != "capacity":
            raise ValueError("capacity_fee must be a capacity tariff item")
        return self


# ------------------------------------------------------------------ contracts


def _unique_ids(v: list[str]) -> list[str]:
    """A contract names each asset or load once: a repeated id would settle
    its output twice (WP2.2d review #2)."""
    dup = sorted({x for x in v if v.count(x) > 1})
    if dup:
        raise ValueError(f"ids listed more than once: {dup}")
    return v


UniqueIds = Annotated[list[str], AfterValidator(_unique_ids)]


class PpaContract(BaseModel):
    # The discriminator of `CommercialConfig.contracts` (P2 WP2.2-0), with a
    # per-class default so `PpaContract(...)` without it still constructs.
    type: Literal["ppa"] = "ppa"
    id: str = Field(min_length=1)
    kind: PpaKind
    price: float = Field(ge=0)
    indexation_pct_per_year: float = 0.0
    volume_cap_mwh_per_year: float | None = Field(default=None, ge=0)
    floor: float | None = None
    cap: float | None = None
    tenor_years: int = Field(ge=1)
    # E5-20: the contract's first year; None = the first year of its plant (else of the case).
    start_year: int | None = Field(default=None, ge=1900, le=2200)
    seller: str
    buyer: str
    asset_ids: UniqueIds = Field(min_length=1)
    reference_price: TimeSeriesRef | None = None
    changes_dispatch: bool = False
    # P2 WP2.2a (every field optional or defaulted: P0 JSON stays valid).
    base_year: int | None = None
    library_ref: LibraryItemRef | None = None
    pricing: Literal["fixed", "market_plus_premium"] = "fixed"
    premium_eur_per_mwh: float | None = None          # any sign; indexed like `price`
    baseload_mw: float | None = Field(default=None, ge=0)
    sleeving_fee_eur_per_mwh: float | None = Field(default=None, ge=0)
    sleeving_party: str | None = None
    # IPP ticket 01 (`.scratch/ipp-renewables-bess/spec.md` §10 G1, G2). The share of the
    # contracted assets' output the contract covers, applied before the volume cap.
    share: float = Field(default=1.0, gt=0, le=1)
    # `financial`: a fixed-price pay-as-produced PPA settled as (price − ref) × share × gen
    # through the CfD's difference code — for a site that sells it while its export earns
    # the reference price on every MWh (no double count).
    settlement: Literal["physical", "financial"] = "physical"
    # The financial form's negative-price clause (as `CfdContract`): None = the form's
    # default, True (no settlement where ref < 0, where the LP curtails).
    suspend_on_negative_price: bool | None = None

    @model_validator(mode="after")
    def _settlement_rules(self) -> "PpaContract":
        """The share and the financial settlement (IPP ticket 01); a financial PPA's
        negative-price clause is set to its form's default (True) when unstated."""
        if self.kind == "baseload" and self.share != 1.0:
            raise ValueError("a baseload PPA's volume is baseload_mw; its share must be 1")
        if self.settlement == "financial":
            if self.kind != "pay_as_produced" or self.pricing != "fixed":
                raise ValueError("financial settlement is for a fixed-price pay_as_produced PPA")
            if self.reference_price is None:
                raise ValueError("a financial PPA settles against a reference_price")
            if self.floor is not None or self.cap is not None:
                raise ValueError("floor and cap apply to market_plus_premium; a financial PPA "
                                 "settles its fixed price against the reference")
            if self.changes_dispatch:
                raise ValueError("a financial PPA settles after the solve; changes_dispatch "
                                 "is refused")
            if self.suspend_on_negative_price is None:
                self.suspend_on_negative_price = True
        elif self.suspend_on_negative_price is not None:
            raise ValueError("suspend_on_negative_price is the financial settlement's clause")
        return self

    @model_validator(mode="after")
    def _floor_below_cap(self) -> "PpaContract":
        if self.floor is not None and self.cap is not None and self.floor > self.cap:
            raise ValueError("PPA floor must not exceed cap")
        if self.pricing == "market_plus_premium":
            # Allowed with pay_as_produced / as_consumed_btm / sleeved; a
            # baseload PPA settles `price` against the reference (financial).
            if self.kind == "baseload":
                raise ValueError("a baseload PPA settles price against the reference; "
                                 "market_plus_premium is refused")
            if self.premium_eur_per_mwh is None:
                raise ValueError("market_plus_premium needs premium_eur_per_mwh")
            if self.reference_price is None:
                raise ValueError("market_plus_premium needs a reference_price")
        return self


class CfdContract(BaseModel):
    # The discriminator of `CommercialConfig.contracts` (P2 WP2.2-0), with a
    # per-class default so `CfdContract(...)` without it still constructs.
    type: Literal["cfd"] = "cfd"
    id: str = Field(min_length=1)
    strike: float = Field(ge=0)
    reference_price: TimeSeriesRef | None = None
    tenor_years: int = Field(ge=1)
    start_year: int | None = Field(default=None, ge=1900, le=2200)
    asset_ids: UniqueIds = Field(min_length=1)
    # P2 WP2.2a (optional or defaulted).
    base_year: int | None = None
    library_ref: LibraryItemRef | None = None
    generator_owner: str | None = None
    counterparty: str | None = None
    indexation_pct_per_year: float = 0.0
    reference: Literal["interval", "monthly_capture"] = "interval"
    suspend_on_negative_price: bool = False
    # The share of the assets' output the CfD covers (IPP ticket 01, G1).
    share: float = Field(default=1.0, gt=0, le=1)


class DrContract(BaseModel):
    # The discriminator of `CommercialConfig.contracts` (P2 WP2.2-0), with a
    # per-class default so `DrContract(...)` without it still constructs.
    type: Literal["dr"] = "dr"
    id: str = Field(min_length=1)
    availability_eur_per_mw_year: float = Field(ge=0)
    activation_eur_per_mwh: float = Field(ge=0)
    max_events: int | None = Field(default=None, ge=0)
    max_duration_h: float | None = Field(default=None, gt=0)
    notice_h: float | None = Field(default=None, ge=0)
    asset_ids: UniqueIds = Field(default_factory=list)
    load_ids: UniqueIds = Field(default_factory=list)
    # P2 WP2.2b (optional): the payer of availability and activation, and the
    # contracted MW availability is paid on (absent ⇒ not established).
    counterparty: str | None = None
    contracted_mw: float | None = Field(default=None, ge=0)
    base_year: int | None = None
    library_ref: LibraryItemRef | None = None

    @model_validator(mode="after")
    def _some_target(self) -> "DrContract":
        if not self.asset_ids and not self.load_ids:
            raise ValueError("DR contract needs asset_ids or load_ids")
        return self


class LeaseContract(BaseModel):
    # The discriminator of `CommercialConfig.contracts` (P2 WP2.2-0), with a
    # per-class default so `LeaseContract(...)` without it still constructs.
    type: Literal["lease"] = "lease"
    id: str = Field(min_length=1)
    lessor: str
    lessee: str
    annual_payment: float = Field(ge=0)
    tenor_years: int = Field(ge=1)
    start_year: int | None = Field(default=None, ge=1900, le=2200)
    asset_ids: UniqueIds = Field(min_length=1)
    base_year: int | None = None                  # P2: all contracts (P4 escalates)
    library_ref: LibraryItemRef | None = None


class EaasContract(BaseModel):
    # The discriminator of `CommercialConfig.contracts` (P2 WP2.2-0), with a
    # per-class default so `EaasContract(...)` without it still constructs.
    type: Literal["eaas"] = "eaas"
    id: str = Field(min_length=1)
    provider: str
    customer: str
    fee_eur_per_mwh: float | None = Field(default=None, ge=0)
    fee_eur_per_year: float | None = Field(default=None, ge=0)
    tenor_years: int = Field(ge=1)
    start_year: int | None = Field(default=None, ge=1900, le=2200)
    asset_ids: UniqueIds = Field(min_length=1)
    base_year: int | None = None
    library_ref: LibraryItemRef | None = None

    @model_validator(mode="after")
    def _some_fee(self) -> "EaasContract":
        if self.fee_eur_per_mwh is None and self.fee_eur_per_year is None:
            # A fee-less EaaS would settle a confident 0 (review 2.2b #3).
            raise ValueError("an EaaS contract needs fee_eur_per_mwh or fee_eur_per_year")
        return self


class RetailContract(BaseModel):
    # The discriminator of `CommercialConfig.contracts` (P2 WP2.2-0), with a
    # per-class default so `RetailContract(...)` without it still constructs.
    type: Literal["retail"] = "retail"
    id: str = Field(min_length=1)
    retailer: str
    customer: str
    tariff_id: str
    tenor_years: int = Field(ge=1)
    base_year: int | None = None
    library_ref: LibraryItemRef | None = None


Contract = Annotated[Union[PpaContract, CfdContract, DrContract, LeaseContract, EaasContract,
                           RetailContract], Field(discriminator="type")]


def contract_type(c: dict) -> str:
    """The `type` of a stored contract payload, an untagged P0-era one included."""
    return c["type"] if "type" in c else _contract_type_from_shape(c)


def _contract_type_from_shape(c: dict) -> str:
    """The `type` of an untagged P0-era contract payload, from its fields."""
    if "strike" in c:
        return "cfd"
    if "availability_eur_per_mw_year" in c:
        return "dr"
    if "annual_payment" in c:
        return "lease"
    if "fee_eur_per_mwh" in c or "fee_eur_per_year" in c:
        return "eaas"
    if "tariff_id" in c:
        return "retail"
    return "ppa"


# ------------------------------------------------------------------ counterfactual purchases (H2e)


class ReferencePurchase(BaseModel):
    """What the site would buy, without the investment, for one non-electric
    site Load the owner's conversion serves (generic-site E2E H2e; owner Q3):
    grey H2 for an H2 offtake, say. The investment case's counterfactual buys
    the load's energy at this price instead of leaving it without a source.
    Every number is an input with its `source`; none is an engine constant."""

    load: str = Field(min_length=1)
    #: The purchase price per kg, in the case's base-year money (as tariffs are).
    price_eur_per_kg: float = Field(ge=0)
    #: Energy per kg (kWh/kg) converting the load's MWh to kg. 33.33 kWh/kg is
    #: hydrogen's lower heating value (US DOE Hydrogen Program, H2 properties).
    lhv_kwh_per_kg: float = Field(default=33.33, gt=0)
    #: The purchase's CO2 intensity (t CO2 per kg); no default (grey H2 by SMR
    #: is ~0.009-0.012 t/kg, but the case states its own).
    co2_t_per_kg: float = Field(ge=0)
    source: str = Field(min_length=1)


class Co2Price(BaseModel):
    """A CO2 certificate price by year (an ETS-like trajectory; owner Q3).
    Each period of the case takes the price of the last listed year at or
    before the period's year; a period before the first listed year is
    refused (`co2_price_year_uncovered:<year>`), never extrapolated back.
    Prices are REAL in `money_year` money: a nominal case escalates them at
    the case's inflation, a real case keeps them. The cost it puts on a
    purchase, or on grid imports, is cash the site would otherwise pay."""

    eur_per_t_by_year: dict[int, float]
    money_year: int
    source: str = Field(min_length=1)
    #: The grid import's CO2 intensity (t/MWh). Opt-in: with none there is no
    #: grid CO2 line. It is ADDITIONAL to any carbon cost already in the
    #: tariff or the wholesale price; 0 if they include it.
    grid_t_per_mwh: float | None = Field(default=None, ge=0)
    grid_source: str | None = None

    @model_validator(mode="after")
    def _check(self) -> "Co2Price":
        if not self.eur_per_t_by_year:
            raise ValueError("eur_per_t_by_year needs at least one year")
        if any(not (v >= 0) for v in self.eur_per_t_by_year.values()):
            raise ValueError("eur_per_t_by_year: prices must be non-negative numbers")
        if self.grid_t_per_mwh is not None and not self.grid_source:
            raise ValueError("grid_t_per_mwh needs grid_source")
        return self


# ------------------------------------------------------------------ solver-config boundary


# Reserve products (DC grid readiness 06): generic FCR / aFRR / mFRR-style shapes the
# eligible backup storage may commit headroom to; prices are user Library series.
# `models.reserve_products` re-exports these.
ReserveKind = Literal["fast_symmetric", "secondary", "tertiary"]
ReserveDirection = Literal["symmetric", "up", "down"]


class ReserveProduct(BaseModel):
    """One reserve product the eligible backup storage may commit to.

    ``sustain_h`` is how long each committed MW must be deliverable (the
    energy it reserves is MW × ``sustain_h``); there is no default, the user
    states it. ``storages`` empty means every eligible storage.
    ``capacity_price`` None (a market-pack template's empty ref, SCU06 K8a) is
    no price: the solve refuses the product and its settlement is None, never 0."""

    id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.-]+$")
    kind: ReserveKind
    direction: ReserveDirection
    sustain_h: float = Field(gt=0, le=24, allow_inf_nan=False)
    capacity_price: PriceSeriesRef | None
    max_commit_mw: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    storages: list[str] = Field(default_factory=list)
    counterparty: str = Field(default="tso", min_length=1)

    @model_validator(mode="after")
    def _direction_fits_kind(self) -> "ReserveProduct":
        if self.kind == "fast_symmetric" and self.direction != "symmetric":
            raise ValueError("reserve product: a fast_symmetric product is symmetric")
        if self.kind != "fast_symmetric" and self.direction == "symmetric":
            raise ValueError(f"reserve product: a {self.kind} product is up or down, not symmetric")
        if len(set(self.storages)) != len(self.storages):
            raise ValueError("reserve product: a storage is named twice")
        return self

    @property
    def up(self) -> bool:
        return self.direction in ("symmetric", "up")

    @property
    def down(self) -> bool:
        return self.direction in ("symmetric", "down")


# Market packs (SCU06 K8a): one bundle per bidding zone, applied onto a project's
# commercial config as an ordinary edit (`services.commercial.market_packs`).
#: Set on a pack that held pre-K8a `AncillaryProduct` entries or `price_series`
#: (SCU06-K8-2: deleted); they are stripped at load, never a 500.
LEGACY_PACK_FIELDS_STRIPPED = "legacy_pack_fields_stripped"


class MarketPack(BaseModel):
    """A market bundle for one bidding zone: its day-ahead price series and the
    reserve products (DC-06's one model) the zone offers. Templates ship with
    empty refs (no data is shipped; reserve prices are user uploads only,
    SCU06-K8-3). ``pack_hash`` pins the content (``market_packs.pack_hash``);
    ``flags`` are set at load and are not content."""

    id: str = Field(min_length=1)
    label: str = ""
    region: BiddingZone
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    valid_year: int
    day_ahead: PriceSeriesRef | None = None
    products: list[ReserveProduct] = Field(default_factory=list)
    pack_hash: str = Field(min_length=8)
    flags: list[str] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _strip_legacy(cls, data):
        # Pre-K8a packs held `AncillaryProduct` rows ({name, capacity_price,
        # activation_price, min_bid_mw}) and a `price_series` dict: stripped with
        # a named flag (K8a condition 2), so an old pack loads.
        if not isinstance(data, dict):
            return data
        products = data.get("products")
        legacy = [x for x in products if isinstance(x, dict) and "kind" not in x] \
            if isinstance(products, list) else []
        if not legacy and "price_series" not in data:
            return data
        out = {k: v for k, v in data.items() if k != "price_series"}
        out["products"] = [x for x in products if x not in legacy] \
            if isinstance(products, list) else products
        out["flags"] = sorted({*(data.get("flags") or []), LEGACY_PACK_FIELDS_STRIPPED})
        return out

    @model_validator(mode="after")
    def _unique_products(self) -> "MarketPack":
        ids = [p.id for p in self.products]
        if len(ids) != len(set(ids)):
            raise ValueError("market pack: a product id appears more than once")
        return self


class CommercialConfig(BaseModel):
    """Typed boundary carried on ``SolverConfigSchema.commercial`` (plan WP1.3).

    Dumped to a plain dict on the ``SolverConfig`` dataclass so ``asdict``
    persistence and ``assumptions_hash`` keep working.
    """

    poc_link: str = Field(min_length=1)
    import_tariff_id: str | None = None
    # P1 carries the tariff inline: Library CRUD for tariffs is P2 WP2.4, from
    # which point `import_tariff_id` names a Library tariff (plan WP1.3 note).
    import_tariff: Tariff | None = None
    # A Library tariff (P2 WP2.4a). `PUT /solver_config` resolves it into the
    # inline `import_tariff`, which the solve uses; the ref is provenance and
    # drift (preflight checks the inline copy hashes to it).
    import_tariff_ref: LibraryItemRef | None = None
    export_price_ref: TimeSeriesRef | None = None
    # A wholesale import price (IPP ticket 07, G7): a Library series added to the import
    # side of the LP on the import Link(s) (`links_t["ic_import_price"]`), booked as
    # `energy_wholesale` apart from the tariff. An `lp_input`.
    import_price_ref: TimeSeriesRef | None = None
    # The `poc→grid` Link that carries export (spec §5: export price = −price
    # on a second PoC Link). Required by an export price or an export item.
    export_link: str | None = None
    # The site's IANA zone. Set → naive snapshots are UTC and tariff windows
    # are read on this clock; None → snapshots already are the site clock.
    timezone: str | None = None
    connection: ConnectionAgreement | None = None
    # Contracts settled on the solved dispatch (P2 WP2.2), discriminated by
    # `type`; untagged P0-era payloads are tagged from their shape.
    contracts: list[Contract] = Field(default_factory=list)
    # The grid's carbon-free share per snapshot, a Library series (P2 WP2.2-0,
    # for WP2.5's CFE score).
    grid_cfe_share_ref: TimeSeriesRef | None = None
    # Who the site is in contract parties (P2 WP2.2c): a PPA the site SELLS
    # while its output also earns the export price is a double count.
    site_party: str = Field(default="site", min_length=1)
    group_contract: str | None = None
    # Energy-hub group contract (WP1.6): the member PoC Links whose combined
    # import is capped at `group_cap_mw` in every snapshot.
    group_members: list[str] = Field(default_factory=list)
    group_cap_mw: float | None = Field(default=None, ge=0)
    # Reserved: a selection is refused at binding in P1 (every demand item is charged).
    demand_items: list[str] = Field(default_factory=list)
    # Metered monthly import peaks before the horizon, {"YYYY-MM": kW} on the
    # site clock: the seed a ratchet's lookback needs (WP1.5b).
    meter_history_peaks_kw: dict[str, float] = Field(default_factory=dict)
    # Metered import ENERGY per month, {"YYYY-MM": kWh} (P2 WP2.1c-ii): a
    # non-convex tier is priced in the LP at the tier the same month a year
    # earlier landed in (spec §5.3); absent ⇒ its first tier.
    meter_history_energy_kwh: dict[str, float] = Field(default_factory=dict)
    # P6 hook (windowed dispatch): a floor on a month's modelled peak, {"YYYY-MM": MW}.
    initial_peak_lower_bound: dict[str, float] = Field(default_factory=dict)
    # The site's power factor for tariff items billed per kVA (P2 WP2.1a-i);
    # absent ⇒ a `per_kva_year` item is not established (ADR-0001).
    power_factor: float | None = Field(default=None, gt=0, le=1)
    # Participants and value-flow assignment (P3 WP3.0), stored RAW: validated
    # into `ValueFlowConfig` lazily by `services.commercial.participants`, so a
    # stored value that later fails a rule never fails a solve or invalidates
    # the commercial rows. Written only through its own route; never read by
    # the LP or any committed hash (decision 9).
    # `Any`, not `dict`: a hand-edited file holding a string or a list must not
    # make `_lp._parse` fail the solve either (WP3.0 review #3).
    value_flows: Any = None
    # The investment case's counterfactual (generic-site E2E H2e): what the
    # site buys without the investment for a non-electric load, and a CO2
    # price on that purchase and (opt-in) on grid imports. Read only by the
    # finance adapter, never by the LP.
    reference_purchases: list[ReferencePurchase] = Field(default_factory=list)
    # Where a tariff or PPA value came from, when it was read from a document (data-to-model
    # slice 2): `"<tariff|ppa>:<entity>/<path>"` → `{source, value, unit, currency,
    # currency_year, approved_by, approved_at}`, written by `services.
    # document_values_commercial`. Metadata: outside the library item hashes and the
    # investment case's assumptions digest, never read by the LP; an entry speaks for the
    # stored value only while that value still equals its `value`.
    provenance: dict[str, dict[str, Any]] = Field(default_factory=dict)
    co2_price: Co2Price | None = None
    # Reserve products the backup storage may commit headroom to (DC grid readiness 06);
    # bound like the contract reference prices (`ic_reserve_price`), read by the LP.
    reserve_products: list[ReserveProduct] = Field(default_factory=list)
    # Storages the user attests carry no backup obligation (SCU06-K8-1): each may
    # commit reserves on a backup floor of 0, the floor's only 0 source (GK A B1).
    # A product naming no storage widens to them. Refused at save on a DC-03 string
    # or spare and on ride-through storage (B2); ignored where the backup roles
    # cannot be read. Read by the LP through the floors.
    reserve_no_backup_storages: list[str] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _tag_untagged_contracts(cls, data):
        # A discriminated union refuses a dict without its tag even when the
        # field has a default (`union_tag_not_found`): tag P0-era payloads
        # from their shape before the union validates (WP2.2a).
        if isinstance(data, dict) and isinstance(data.get("contracts"), list):
            data = {**data, "contracts": [
                {**c, "type": _contract_type_from_shape(c)}
                if isinstance(c, dict) and "type" not in c else c
                for c in data["contracts"]]}
        return data

    @model_serializer(mode="wrap")
    def _omit_no_reserve_products(self, handler, info):
        # No products dumps as before the field existed (GK A R4), so every stored
        # config, fingerprint and digest without reserve products equals master.
        out = handler(self)
        if isinstance(out, dict) and not self.reserve_products:
            out.pop("reserve_products", None)
        if isinstance(out, dict) and not self.reserve_no_backup_storages:
            out.pop("reserve_no_backup_storages", None)
        return out

    @model_validator(mode="after")
    def _unique_contract_ids(self) -> "CommercialConfig":
        loads = [r.load for r in self.reference_purchases]
        if len(loads) != len(set(loads)):
            raise ValueError("reference_purchases: one purchase per load")
        ids = [c.id for c in self.contracts]
        if len(ids) != len(set(ids)):
            # One `ic:contract:<id>` column per contract (WP2.2-0 review 0b #3).
            raise ValueError("contract ids must be unique")
        rp = [p.id for p in self.reserve_products]
        if len(rp) != len(set(rp)):
            # One `ic:reserve:<id>` price column per product.
            raise ValueError(f"reserve products: id(s) {sorted({i for i in rp if rp.count(i) > 1})} "
                             "appear more than once")
        att = self.reserve_no_backup_storages
        if len(att) != len(set(att)) or not all(s.strip() for s in att):
            raise ValueError("reserve_no_backup_storages: each storage is named once, never blank")
        return self

    @model_validator(mode="after")
    def _tariff_and_links(self) -> "CommercialConfig":
        import re as _re

        if bool(self.group_members) != (self.group_cap_mw is not None):
            raise ValueError("a group contract needs both group_members and group_cap_mw")
        if bool(self.group_members) != (self.group_contract is not None):
            # A named group that binds nothing, or members with no contract
            # name, would say nothing about what the solve did (ADR-0001).
            raise ValueError("group_contract and group_members are set together")
        if len(set(self.group_members)) != len(self.group_members):
            raise ValueError("group_members must be unique")

        for name in ("meter_history_peaks_kw", "initial_peak_lower_bound",
                     "meter_history_energy_kwh"):
            for k, v in getattr(self, name).items():
                if not _re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", k):
                    raise ValueError(f"{name}: month keys are YYYY-MM, got {k!r}")
                if not (v >= 0):
                    raise ValueError(f"{name}: {k} must be a non-negative number")
        # An id with no inline tariff is valid data (a Library tariff, P2
        # WP2.4); the P1 binding refuses it (`lp_bindings.validate_for_network`).
        if (self.import_tariff_id is not None and self.import_tariff is not None
                and self.import_tariff_id != self.import_tariff.id):
            raise ValueError("import_tariff_id must equal import_tariff.id")
        if self.export_price_ref is not None and self.export_link is None:
            raise ValueError("export_price_ref needs export_link")
        if self.export_link is not None and self.export_link == self.poc_link:
            raise ValueError("export_link must be a different Link from poc_link")
        if self.timezone is not None:
            from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
            try:
                ZoneInfo(self.timezone)
            except (ZoneInfoNotFoundError, ValueError) as exc:
                raise ValueError(f"unknown timezone {self.timezone!r}") from exc
        return self
