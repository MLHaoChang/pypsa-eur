"""
Business case on every template: the line-item model and its validation (BC-ALL slice 02).

Spec: .scratch/business-case/spec.md §3 (G1, G5–G9, G-C1, G-C2) and §4 (owner decisions
BC-ALL-1, BCA-SCOPE-1); GK B plan GO for slice 02 (P1–P5, 2026-11-10).

A case is a table of `LineItem`s (revenue, opex, capex) beside `FinanceInputs`. No
arithmetic on cash here: the engine is slice 05, linked outputs and unit conversions are
slice 04, presets as data are slice 07.

Units (G5): `unit` is the quantity's unit; `price` is currency per `unit`, in the line's
`money_year` money (None = the case's base year). No conversion happens here.

Rules:
- Parse time (pydantic): types, closed enums, `Finite` on every float, `extra=forbid`, and
  the shape faults (a column the line's kind, source or escalation does not take).
- Run time: `refusals()` returns every typed refusal (G9), `BusinessCaseRefused` with
  `.field = "lines[<i>].<column>"`, in line order and, within a line, a fixed column order
  with "not established" last. `require_runnable()` raises the first. A case with a
  refusal still saves; the route slice owns the save policy (GK B Q1).
- A revenue price has no default: `None` is `price_not_established`, never 0. A cost
  price still `None` after `with_cost_defaults` is `cost_not_established` (GK B P1).

Nothing here imports ``services``: the pack is passed in.
"""

from __future__ import annotations

import re
from typing import Annotated, Any, Literal, NamedTuple, Protocol, get_args

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationInfo,
    field_validator,
    model_validator,
)

from models.schemas import Finite

# ------------------------------------------------------------------ closed lists

Kind = Literal["revenue", "opex", "capex"]
RevenueCategory = Literal[
    "product_sale",
    "by_product",
    "service_fee",
    "lease",
    "capacity_payment",
    "tariff",
    "cost_recovery",
    "incentive",
    "other",
]
OpexCategory = Literal[
    "staff",
    "maintenance",
    "insurance",
    "property_tax",
    "feedstock",
    "consumables",
    "network",
    "land",
    "sga",
    "other",
]
# No `land`: it does not depreciate (spec §11).
CapexCategory = Literal["facility", "equipment", "it_hardware", "other"]
Category = Literal[RevenueCategory, OpexCategory, CapexCategory]

CATEGORIES: dict[str, tuple[str, ...]] = {
    "revenue": get_args(RevenueCategory),
    "opex": get_args(OpexCategory),
    "capex": get_args(CapexCategory),
}

Unit = Literal[
    "MWh",
    "MWh_H2",
    "kg",
    "t",
    "GPU_h",
    "kW_month",
    "kW_year",
    "MW",  # capex only, typed or linked: a capacity priced per MW (GK B BC 07 Q2, P5; 19b)
    "MW_year",
    "unit",
    "unit_month",
    "lump",
    "share",
]


def allowed_units(kind: str, source: str, output_units=()) -> tuple[str, ...]:
    """The units a line of `kind` may take from its quantity `source` (spec §4 "Units by
    source"): a share takes `share`; a linked line the units its output offers; a typed
    line any but `share`, with `lump` capex only and `MW` capex only (typed, or linked to
    an output in MW, 19b). The options
    route and `_line_refusals`' `unit_not_allowed` both read this (GK B O1)."""
    if source == "share_of":
        return ("share",)
    pool = output_units if source == "linked" else get_args(Unit)
    return tuple(
        u
        for u in pool
        if u != "share"
        and (u != "lump" or kind == "capex")
        and (u != "MW" or (kind == "capex" and source in ("typed", "linked")))
    )


#: `models.finance.ESCALATION_CLASSES` plus `contract` (a test pins the two equal).
Escalation = Literal["opex", "fuel", "tariff", "ppa", "export", "capex", "contract"]
Depreciation = Literal["straight_line", "declining_balance"]
#: The columns a pack default may fill (`default_keys`, `assumed`).
DefaultColumn = Literal["price", "quantity", "life_years", "rate"]
#: A typed operating line's volume class under a lease-up (BC 18): `fixed` never
#: scales, `volume` scales by the year's volume factor; unset refuses (ruling 6).
VolumeClass = Literal["fixed", "volume"]

#: (kind, category) -> (ledger stream, stream class), spec §3 (G-C1, GK B (a)). A capex
#: line is an asset, not a stream. Slice 05 adds the `STREAM_CLASS` rows.
CATEGORY_STREAM: dict[tuple[str, str], tuple[str | None, str]] = {
    ("revenue", "product_sale"): ("product_revenue", "contract"),
    ("revenue", "by_product"): ("byproduct_revenue", "contract"),
    ("revenue", "service_fee"): ("service_revenue", "contract"),
    ("revenue", "lease"): ("lease_revenue", "contract"),
    ("revenue", "capacity_payment"): ("capacity_revenue", "contract"),
    ("revenue", "tariff"): ("tariff_revenue", "contract"),
    ("revenue", "cost_recovery"): ("power_passthrough", "contract"),
    ("revenue", "incentive"): ("premium_revenue", "contract"),
    ("revenue", "other"): ("other_revenue", "contract"),
    **{("opex", c): (f"bc_{c}", "opex") for c in get_args(OpexCategory)},
    **{("capex", c): (None, "capex") for c in get_args(CapexCategory)},
}

_ID = r"[A-Za-z0-9_.\-]+"
#: `typed`, `linked:<output id>@<catalogue version>` (syntax only; 04 resolves it), or
#: `share_of:<kind>[/<category>]`.
QUANTITY_SOURCE_PATTERN = (
    rf"^(typed|linked:{_ID}@{_ID}|share_of:(revenue|opex|capex)(/[a-z_]+)?)$"
)
PRESET_PATTERN = rf"^{_ID}@{_ID}$"
# A contract indexation is stored as a fraction per year (0.02 = 2 %/yr) and shown in %/yr.
# Outside the hard band the case refuses (typing 2 for 2 % stores 2.0 = 200 %/yr, GAP W2);
# beyond the soft band the UI and chat cards ask for a confirmation, the API does not.
INDEXATION_MIN, INDEXATION_MAX = -0.20, 0.30
INDEXATION_SOFT = 0.10


def indexation_unusual(v: Any) -> bool:
    """A stated indexation beyond the soft band (|rate| > 10 %/yr), inside or outside the hard one."""
    return isinstance(v, (int, float)) and not -INDEXATION_SOFT <= v <= INDEXATION_SOFT


MONEY_YEAR_MIN = 1990
MONEY_YEAR_AFTER_BASE = 5
#: The most years a volume factor may list (BC 15, GK B2 C3).
VOLUME_FACTOR_YEARS_MAX = 100
_YEAR_KEY = re.compile(r"[12][0-9]{3}")

# A typo is refused, never dropped; inf and NaN are refused in every float (#1320 F1).
_FORBID = ConfigDict(extra="forbid", allow_inf_nan=False)

# ------------------------------------------------------------------ models


class CostDefault(BaseModel):
    """Where a defaulted column came from: the pack row, its source and year. Always
    `assumed` (GK B BC9)."""

    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)

    key: str
    value: Finite
    unit: str
    source: str = Field(min_length=1)
    source_year: int
    currency: str | None = None
    money_year: int | None = None
    pack: str = Field(min_length=1)  # the pack's stamp: id, version and hash
    status: Literal["assumed"] = "assumed"
    # The pack row's range, shown beside the value; never in the digest (GK B BC 07 P1).
    range_low: Finite | None = None
    range_high: Finite | None = None


class Hint(BaseModel):
    """A public reference range for a revenue price, shown beside the empty cell and never
    a value (BCA-SCOPE-1 Q1). Display only: its currency is shown as it is, never
    converted, and it is in no digest (GK B BC 07 P1, P2)."""

    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)

    low: Finite
    high: Finite
    unit: str = Field(min_length=1)  # e.g. "USD/GPU_h"
    source: str = Field(min_length=1)
    year: int
    note: str = ""

    @model_validator(mode="after")
    def _ordered(self) -> Hint:
        if self.low > self.high:
            raise ValueError("hint low above high")
        return self


class CaseDefault(BaseModel):
    """A case-level run parameter a preset fills (coherence 19 AC3: kW per GPU), with its
    source, unit and range. Always `assumed`, like a line's pack default; the user's
    edit of the value drops it (it is then stated)."""

    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)

    value: Finite
    unit: str = Field(min_length=1)
    source: str = Field(min_length=1)
    source_year: int
    range_low: Finite
    range_high: Finite
    status: Literal["assumed"] = "assumed"

    @model_validator(mode="after")
    def _in_range(self) -> CaseDefault:
        if not self.range_low <= self.value <= self.range_high:
            raise ValueError("the default lies outside its own range")
        return self


class PresetRule(BaseModel):
    """What a preset's revenue row owns (G7, G-C3, G-C4). Written by the preset, read-only."""

    model_config = _FORBID

    requires: list[CapexCategory] = Field(default_factory=list)
    excludes: list[CapexCategory] = Field(default_factory=list)
    price_includes_energy: bool = False

    @model_validator(mode="after")
    def _requires_and_excludes_disjoint(self) -> PresetRule:
        both = sorted(set(self.requires) & set(self.excludes))
        if both:
            raise ValueError(f"{both} both required and excluded")
        return self


class Cell(NamedTuple):
    """One year's value of a line's column: the value (None = not established), the money
    year it is in (None = the case's base year), and whether the row's escalation applies."""

    value: float | None
    money_year: int | None
    escalates: bool


def takes_derating(category: Any, quantity_source: Any) -> bool:
    """A capacity payment linked to an asset's capacity in service: the one line a
    de-rating multiplies (spec §6.6)."""
    return category == "capacity_payment" and str(quantity_source).startswith(
        "linked:capacity."
    )


class LineItem(BaseModel):
    """One row of the business-case table (spec §4). No tax column (G-C2)."""

    model_config = _FORBID

    name: str = Field(min_length=1, max_length=80)
    kind: Kind
    category: Category
    unit: Unit
    quantity_source: str = Field(default="typed", pattern=QUANTITY_SOURCE_PATTERN)
    quantity: Finite | None = None
    quantity_by_year: dict[int, Finite] = Field(default_factory=dict)
    price: Finite | None = None
    price_by_year: dict[int, Finite] = Field(default_factory=dict)
    money_year: int | None = None
    escalation: Escalation
    indexation: Finite | None = None  # fraction per year, `contract` only
    start_year: int | None = None
    end_year: int | None = None
    depreciation: Depreciation | None = None  # capex: None reads straight_line
    life_years: Finite | None = Field(default=None, ge=1.0)
    rate: Finite | None = Field(default=None, gt=0.0, le=1.0)
    refresh_years: Finite | None = Field(default=None, ge=1.0)
    note: str = ""
    # Column -> the pack default it holds. Empty = every column is the user's (`stated`). A
    # column listed here must hold the default's value: an edit drops the entry.
    assumed: dict[DefaultColumn, CostDefault] = Field(default_factory=dict)
    # Column -> its defaults-pack key, written by the preset (07).
    default_keys: dict[DefaultColumn, str] = Field(default_factory=dict)
    # Column -> the pack row's unit the preset expects; same columns as `default_keys`. A
    # pack row in another unit is refused `default_unit_mismatch`, never filled (GK B BC 07 Q1).
    default_units: dict[DefaultColumn, str] = Field(default_factory=dict)
    preset_rule: PresetRule | None = None
    # A linked line's sold share of its series: a commercial share only, never a
    # volume factor such as lease-up (that scales costs too: ruling 6, GK B on #1430).
    # A year's cell wins over the scalar; None reads 1.0 (GK B BC 07 P3).
    linked_share: Finite | None = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description="sold share: the share of the linked series sold under this line",
    )
    linked_share_by_year: dict[int, Annotated[Finite, Field(ge=0.0, le=1.0)]] = Field(
        default_factory=dict,
        description="sold share by year; a year's cell wins over `linked_share`",
    )
    # A capacity payment on an asset's capacity in service is paid on a typed de-rated
    # share of it (spec §6.6; walk 04, GK B2 Q1/Q2): 0..1, never defaulted.
    derating: Finite | None = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description="de-rating: the share of the capacity in service the market pays for",
    )
    # BC 18: the user states whether a typed revenue or opex quantity follows served
    # volume. Unset stays unset: a lease-up year below 100 % in its span refuses.
    volume_class: VolumeClass | None = None
    hint: Hint | None = None

    # -- shape faults (GK B Q3): a column the line does not take is a parse error

    @field_validator("depreciation", "life_years", "rate", "refresh_years")
    @classmethod
    def _capex_only(cls, v: Any, info: ValidationInfo) -> Any:
        if v is None:
            return v
        if info.data.get("kind") != "capex":
            raise ValueError(f"{info.field_name} applies to capex lines only")
        if (
            info.field_name == "rate"
            and info.data.get("depreciation") != "declining_balance"
        ):
            raise ValueError("rate applies to declining_balance only")
        return v

    @field_validator("indexation")
    @classmethod
    def _contract_only(cls, v: Any, info: ValidationInfo) -> Any:
        if v is not None and info.data.get("escalation") != "contract":
            raise ValueError("indexation applies to escalation `contract` only")
        return v

    @field_validator("quantity", "quantity_by_year")
    @classmethod
    def _not_on_linked(cls, v: Any, info: ValidationInfo) -> Any:
        if v not in (None, {}) and str(info.data.get("quantity_source")).startswith(
            "linked:"
        ):
            raise ValueError(f"a linked line takes no {info.field_name}")
        return v

    @field_validator("price", "price_by_year")
    @classmethod
    def _not_on_share(cls, v: Any, info: ValidationInfo) -> Any:
        if v not in (None, {}) and str(info.data.get("quantity_source")).startswith(
            "share_of:"
        ):
            raise ValueError(f"a share_of line takes no {info.field_name}")
        return v

    @field_validator("assumed", "default_keys", "default_units")
    @classmethod
    def _costs_only(cls, v: Any, info: ValidationInfo) -> Any:
        if v and info.data.get("kind") == "revenue":
            raise ValueError(
                f"a revenue line takes no {info.field_name}: never a default"
            )
        source = str(info.data.get("quantity_source"))
        for col in v or ():
            if (
                (col in ("life_years", "rate") and info.data.get("kind") != "capex")
                or (
                    col == "rate"
                    and info.data.get("depreciation") != "declining_balance"
                )
                or (col == "quantity" and source.startswith("linked:"))
                or (col == "price" and source.startswith("share_of:"))
            ):
                raise ValueError(f"{info.field_name}[{col}]: the line takes no {col}")
        return v

    @field_validator("preset_rule", "hint")
    @classmethod
    def _revenue_only(cls, v: Any, info: ValidationInfo) -> Any:
        if v is not None and info.data.get("kind") != "revenue":
            raise ValueError(f"{info.field_name} applies to revenue lines only")
        return v

    @field_validator("derating")
    @classmethod
    def _capacity_payment_only(cls, v: Any, info: ValidationInfo) -> Any:
        if v is not None and not takes_derating(
            info.data.get("category"), info.data.get("quantity_source")
        ):
            raise ValueError(
                "derating applies to a capacity payment linked to capacity in service only"
            )
        return v

    @field_validator("linked_share", "linked_share_by_year")
    @classmethod
    def _linked_only(cls, v: Any, info: ValidationInfo) -> Any:
        if v not in (None, {}) and not str(info.data.get("quantity_source")).startswith(
            "linked:"
        ):
            raise ValueError(f"{info.field_name} applies to linked lines only")
        return v

    @field_validator("volume_class")
    @classmethod
    def _typed_operating_only(cls, v: Any, info: ValidationInfo) -> Any:
        # A stated assumption is never dropped silently (GK B2 BC 18 Q2): a linked or a
        # share line's volume class is set by its source, and capex has no volume.
        if v is not None and (
            info.data.get("quantity_source") != "typed"
            or info.data.get("kind") not in ("revenue", "opex")
        ):
            raise ValueError(
                "volume_class applies to typed revenue and opex lines only; "
                "clear volume_class to change the source or the kind"
            )
        return v

    @model_validator(mode="after")
    def _assumed_matches_and_method(self) -> LineItem:
        for col, d in self.assumed.items():
            if getattr(self, col) != d.value:
                raise ValueError(
                    f"assumed[{col}] holds {d.value} but the column is {getattr(self, col)}"
                )
        if set(self.default_units) != set(self.default_keys):
            raise ValueError("default_units must name exactly the default_keys columns")
        if self.kind == "capex" and self.depreciation is None:
            self.depreciation = "straight_line"
        return self

    # -- reads

    @property
    def provenance(self) -> Literal["stated", "assumed"]:
        return "assumed" if self.assumed else "stated"

    @property
    def source(self) -> Literal["typed", "linked", "share_of"]:
        return self.quantity_source.split(":", 1)[0]  # type: ignore[return-value]

    def cell(self, column: Literal["price", "quantity"], year: int) -> Cell:
        """`year`'s value of `column`. A grid cell is that year's value in the line's
        `money_year` money and the row's escalation does not apply to it (GK B 2026-11-10);
        any other year reads the column, escalated."""
        grid = self.price_by_year if column == "price" else self.quantity_by_year
        if year in grid:
            return Cell(grid[year], self.money_year, False)
        return Cell(getattr(self, column), self.money_year, True)

    def linked_share_at(self, year: int) -> float:
        """`year`'s share of the linked series: the grid cell, else the scalar, else 1.0."""
        if year in self.linked_share_by_year:
            return self.linked_share_by_year[year]
        return 1.0 if self.linked_share is None else self.linked_share


class BusinessCaseInputs(BaseModel):
    """The business case's inputs (spec §4 case-level fields). Saved partial: a refusal is
    reported by `refusals()` and blocks the run, not the save."""

    model_config = _FORBID

    preset: str | None = Field(
        default=None, pattern=PRESET_PATTERN
    )  # preset_id@version
    # Days of revenue outstanding (cash bridge only, never EBITDA: GK B BC3). None = not stated.
    receivable_days: Finite | None = Field(default=None, ge=0.0, le=365.0)
    # Lease-up (BC 15, BC15-BUILD-1): the share of the solved volume served in a year, a
    # fraction 0..1 shown as a percent. A year not listed reads 1.0 (full volume from COD).
    # It is a volume factor, never the sold share (`linked_share`, #1430 F2): it scales
    # the dispatched-volume cost rows with the revenue (ruling 6).
    volume_factor_by_year: dict[int, Annotated[Finite, Field(ge=0.0, le=1.0)]] = Field(
        default_factory=dict,
        description="lease-up: the share of the solved volume served in a year",
    )
    lines: list[LineItem] = Field(default_factory=list)

    @field_validator("volume_factor_by_year", mode="before")
    @classmethod
    def _strict_volume_factor(cls, v: Any) -> Any:
        """GK B2 C3: a year is a four-digit int or its exact JSON string, never a bool,
        a float or padded text; a value is a number, never a bool or a string; at most
        `VOLUME_FACTOR_YEARS_MAX` years. Finiteness and 0..1 are the field's own."""
        if not isinstance(v, dict):
            return v
        if len(v) > VOLUME_FACTOR_YEARS_MAX:
            raise ValueError(f"at most {VOLUME_FACTOR_YEARS_MAX} years")
        for k, f in v.items():
            ok = (
                isinstance(k, int)
                and not isinstance(k, bool)
                and _YEAR_KEY.fullmatch(str(k))
            ) or (isinstance(k, str) and _YEAR_KEY.fullmatch(k))
            if not ok:
                raise ValueError(f"year {k} is not a four-digit year")
            if isinstance(f, bool) or not isinstance(f, (int, float)):
                raise ValueError(f"the factor of {k} is not a number")
        if len({int(k) for k in v}) != len(v):
            raise ValueError("a year is listed twice")
        return v

    def scaled_years(self, ln: LineItem, horizon: tuple[int, int]) -> list[int]:
        """The years of `ln`'s span inside `horizon` whose volume factor is below full
        volume (BC 15, 18): the one predicate the refusal, the engine, the digest and the
        report read (GK B2 BC 18 V1)."""
        first = max(ln.start_year or horizon[0], horizon[0])
        last = min(ln.end_year or horizon[1], horizon[1])
        return [y for y in range(first, last + 1) if self.volume_factor_at(y) != 1.0]

    def volume_factor_at(self, year: int) -> float:
        """`year`'s volume factor: its cell, else 1.0."""
        return self.volume_factor_by_year.get(year, 1.0)

    def refusals(
        self, *, horizon: tuple[int, int], base_year: int
    ) -> list[BusinessCaseRefused]:
        """Every refusal (G9), deterministic: line order, then the column order of
        `_line_refusals`, "not established" last on each line (GK B P4). `horizon` is the
        analysis's first and last year (a line's default span); `base_year` bounds money
        years."""
        excluded = {
            c for ln in self.lines if ln.preset_rule for c in ln.preset_rule.excludes
        }
        energy_in_price = any(
            ln.preset_rule and ln.preset_rule.price_includes_energy for ln in self.lines
        )
        capex = {ln.category for ln in self.lines if ln.kind == "capex"}
        out: list[BusinessCaseRefused] = []
        seen: set[str] = set()
        for i, ln in enumerate(self.lines):
            out += self._line_refusals(
                i, ln, seen, horizon, base_year, excluded, energy_in_price, capex
            )
            seen.add(ln.name)
        return out

    def require_runnable(self, *, horizon: tuple[int, int], base_year: int) -> None:
        """Refuse a case the engine cannot run, naming the line and column (G9, BC7)."""
        found = self.refusals(horizon=horizon, base_year=base_year)
        if found:
            raise found[0]

    def _line_refusals(
        self,
        i: int,
        ln: LineItem,
        seen: set[str],
        horizon: tuple[int, int],
        base_year: int,
        excluded: set[str],
        energy_in_price: bool,
        capex: set[str],
    ) -> list[BusinessCaseRefused]:
        at = f"lines[{i}]"
        out: list[BusinessCaseRefused] = []
        if ln.name in seen:
            out.append(NameDuplicate(f"{at}.name"))
        if ln.category not in CATEGORIES[ln.kind]:
            out.append(CategoryNotInKind(f"{at}.category"))
        if ln.kind == "capex" and ln.category in excluded:
            out.append(CapexNotOwned(f"{at}.category"))
        if energy_in_price and ln.kind == "revenue" and ln.category == "cost_recovery":
            out.append(PassThroughPriceIncludesEnergy(f"{at}.category"))
        share = ln.source == "share_of"
        # A linked line's own output units are checked when it is read (04); here only
        # the rule every source shares, from the one function the options route serves.
        if ln.unit not in allowed_units(
            ln.kind, ln.source, (ln.unit,) if ln.source == "linked" else ()
        ):
            out.append(UnitNotAllowed(f"{at}.unit"))
        if share:
            out += self._share_refusals(i, ln)
        first, last = ln.start_year or horizon[0], ln.end_year or horizon[1]
        years = range(first, last + 1)
        if (
            ln.source != "linked"
            and ln.quantity is None
            and not _covers(ln.quantity_by_year, years)
        ):
            out.append(QuantityMissing(f"{at}.quantity"))
        if share and ln.quantity is not None and not 0.0 <= ln.quantity <= 1.0:
            out.append(ShareOutOfRange(f"{at}.quantity"))
        for y, v in sorted(ln.quantity_by_year.items()):
            if y not in years:
                out.append(YearOutOfRange(f"{at}.quantity_by_year[{y}]"))
            elif share and not 0.0 <= v <= 1.0:
                out.append(ShareOutOfRange(f"{at}.quantity_by_year[{y}]"))
        for y in sorted(ln.price_by_year):
            if y not in years:
                out.append(YearOutOfRange(f"{at}.price_by_year[{y}]"))
        for y in sorted(ln.linked_share_by_year):
            if y not in years:
                out.append(YearOutOfRange(f"{at}.linked_share_by_year[{y}]"))
        if ln.money_year is not None and not (
            MONEY_YEAR_MIN <= ln.money_year <= base_year + MONEY_YEAR_AFTER_BASE
        ):
            out.append(YearOutOfRange(f"{at}.money_year"))
        if ln.escalation == "contract" and ln.indexation is None:
            out.append(IndexationMissing(f"{at}.indexation"))
        # `not in-band` also catches NaN, whose comparisons are all false.
        if ln.indexation is not None and not (
            INDEXATION_MIN <= ln.indexation <= INDEXATION_MAX
        ):
            out.append(IndexationOutOfRange(f"{at}.indexation"))
        if ln.derating is None and takes_derating(ln.category, ln.quantity_source):
            out.append(DeratingMissing(f"{at}.derating"))
        if ln.start_year is not None and not horizon[0] <= ln.start_year <= horizon[1]:
            out.append(OutsideHorizon(f"{at}.start_year"))
        if ln.end_year is not None and not horizon[0] <= ln.end_year <= horizon[1]:
            out.append(OutsideHorizon(f"{at}.end_year"))
        if last < first:
            out.append(EndBeforeStart(f"{at}.end_year"))
        if ln.kind == "capex" and ln.life_years is None:
            out.append(LifeMissing(f"{at}.life_years"))
        if ln.depreciation == "declining_balance" and ln.rate is None:
            out.append(RateMissing(f"{at}.rate"))
        if ln.preset_rule:
            for c in ln.preset_rule.requires:
                if c not in capex:
                    out.append(
                        _CAPEX_MISSING.get(c, CapexMissing)(
                            f"{at}.preset_rule.requires[{c}]"
                        )
                    )
        if (
            ln.source == "typed"
            and ln.kind != "capex"
            and ln.volume_class is None
            and self.scaled_years(ln, horizon)
        ):
            # Ruling 6 (GK B2 BC 15 Q1): a typed amount whose volume class the user has
            # not stated (BC 18) refuses under a lease-up below 100 % in its span.
            out.append(VolumeFactorTypedLine(f"{at}.volume_class"))
        if not share and ln.price is None and not _covers(ln.price_by_year, years):
            cls = PriceNotEstablished if ln.kind == "revenue" else CostNotEstablished
            out.append(cls(f"{at}.price"))
        return out

    def _share_refusals(self, i: int, ln: LineItem) -> list[BusinessCaseRefused]:
        """G6: a share reads only non-share lines, one level; an empty base is refused."""
        at = f"lines[{i}].quantity_source"
        base_kind, _, base_cat = ln.quantity_source.split(":", 1)[1].partition("/")
        if base_cat and base_cat not in CATEGORIES[base_kind]:
            return [CategoryNotInKind(at)]
        base = [
            b
            for b in self.lines
            if b.kind == base_kind and (not base_cat or b.category == base_cat)
        ]
        # The line is a share itself, so a base that holds it is caught here too.
        if any(b.source == "share_of" for b in base):
            return [ShareCycle(at)]
        if not base:
            return [ShareBaseEmpty(at)]
        return []

    def with_cost_defaults(self, pack: _Pack, *, currency: str) -> BusinessCaseInputs:
        """A copy with each unset column a cost line lists in `default_keys` filled from
        `pack` and recorded in `assumed`. A stated value is never overwritten; a revenue line
        has no defaults. A money row in another currency is skipped, never converted. A price
        default carries its row's money year into the line (G-C1); a line whose stated
        money year differs, or whose typed price cells are in base-year money (no stated
        money year), is skipped, never converted or relabelled (GK B Q4, F1). A skipped price stays None
        and the run refuses it `cost_not_established` (GK B P1). A pack row in the case's
        currency but another unit than the line's `default_units` names raises
        `default_unit_mismatch`, never fills (GK B BC 07 Q1, P6); the currency skip comes
        first, so a row skipped for its currency never raises."""
        lines = []
        for i, ln in enumerate(self.lines):
            data = ln.model_dump()
            assumed = dict(ln.assumed)
            for col, key in ln.default_keys.items():
                if data[col] is not None:
                    continue
                row = _pack_row(pack, key)
                if row is None or row.value is None:
                    continue
                if row.currency is not None and row.currency != currency:
                    continue
                if row.unit != ln.default_units[col]:
                    raise DefaultUnitMismatch(f"lines[{i}].default_keys[{col}]")
                if col == "price" and row.money_year is not None:
                    if data["money_year"] is None:
                        # Typed cells are in base-year money; the row's year would relabel
                        # them (GK B F1 on #1320 @15efa912): skip, never relabel.
                        if data["price_by_year"]:
                            continue
                        data["money_year"] = row.money_year
                    elif data["money_year"] != row.money_year:
                        continue
                data[col] = row.value
                assumed[col] = CostDefault(
                    key=key,
                    value=row.value,
                    unit=row.unit,
                    source=row.source,
                    source_year=row.source_year,
                    currency=row.currency,
                    money_year=row.money_year,
                    pack=pack.stamp,
                    range_low=row.range.low if row.range else None,
                    range_high=row.range.high if row.range else None,
                )
            lines.append({**data, "assumed": assumed})
        # Re-validate: a pack value outside a column's range is refused, never stored.
        return type(self).model_validate({**self.model_dump(), "lines": lines})


def _covers(grid: dict[int, float], years: range) -> bool:
    """True when the per-year grid gives a value for every year of the line's span."""
    return len(years) > 0 and all(y in grid for y in years)


# ------------------------------------------------------------------ refusals


class BusinessCaseRefused(ValueError):
    """The business case cannot run; `field` names the line and column
    (`lines[<i>].<column>`) and `kind` the reason, as `business_case_refused:<kind>`."""

    kind = "refused"

    def __init__(self, field: str):
        self.field = field
        super().__init__(f"business_case_refused:{self.kind}: {field}")

    @property
    def code(self) -> str:
        return f"business_case_refused:{self.kind}"


class NameDuplicate(BusinessCaseRefused):
    kind = "name_duplicate"


class CategoryNotInKind(BusinessCaseRefused):
    kind = "category_not_in_kind"


class UnitNotAllowed(BusinessCaseRefused):
    kind = "unit_not_allowed"


class QuantityMissing(BusinessCaseRefused):
    kind = "quantity_missing"


class ShareOutOfRange(BusinessCaseRefused):
    kind = "share_out_of_range"


class ShareCycle(BusinessCaseRefused):
    kind = "share_cycle"


class ShareBaseEmpty(BusinessCaseRefused):
    kind = "share_base_empty"


class EndBeforeStart(BusinessCaseRefused):
    kind = "end_before_start"


class OutsideHorizon(BusinessCaseRefused):
    kind = "outside_horizon"


class YearOutOfRange(BusinessCaseRefused):
    kind = "year_out_of_range"


class IndexationMissing(BusinessCaseRefused):
    kind = "indexation_missing"


class IndexationOutOfRange(BusinessCaseRefused):
    kind = "indexation_out_of_range"


class DeratingMissing(BusinessCaseRefused):
    kind = "derating_missing"


class LifeMissing(BusinessCaseRefused):
    kind = "life_missing"


class RateMissing(BusinessCaseRefused):
    kind = "rate_missing"


class PriceNotEstablished(BusinessCaseRefused):
    kind = "price_not_established"


class CostNotEstablished(BusinessCaseRefused):
    kind = "cost_not_established"


class CapexMissing(BusinessCaseRefused):
    kind = "capex_missing"


class ItCapexMissing(BusinessCaseRefused):
    kind = "it_capex_missing"


class FacilityCapexMissing(BusinessCaseRefused):
    kind = "facility_capex_missing"


class CapexNotOwned(BusinessCaseRefused):
    kind = "capex_not_owned"


class PassThroughPriceIncludesEnergy(BusinessCaseRefused):
    kind = "pass_through_price_includes_energy"


class DefaultUnitMismatch(BusinessCaseRefused):
    kind = "default_unit_mismatch"


class LinkedOutputMissing(BusinessCaseRefused):
    """A `linked:<id>@<version>` this project's catalogue does not offer
    (`services.business_case.linked_outputs`); `field` is the output id."""

    kind = "linked_output_missing"


class DoubleCount(BusinessCaseRefused):
    """A linked quantity on a stream the IC ledger already prices (spec G2);
    `field` is the ledger stream."""

    kind = "double_count"


class VolumeFactorTypedLine(BusinessCaseRefused):
    """A typed revenue or opex line in a year whose volume factor is below 100 %: its
    volume class is not stated, so ruling 6 refuses (GK B2 BC 15 Q1, BC 18). `field` is
    the line's `volume_class`."""

    kind = "volume_factor_typed_line"
    #: The one sentence the edit card shows (UX 30 BC 18); the frontend's table pins it.
    words = (
        "Volume class: choose Fixed or Follows volume, "
        "or set the volume factor to 100 % in every year of this line."
    )


class VolumeFactorUnclassified(BusinessCaseRefused):
    """A volume factor below full volume in a year an IC row whose volume class is not
    determined (a generation-side stream) is non-zero: ruling 6 refuses rather than
    guess (BC 15). `field` is the ledger stream."""

    kind = "volume_factor_unclassified"


# The DC spec names these two; every other required category is `capex_missing` (GK B Q2).
_CAPEX_MISSING: dict[str, type[BusinessCaseRefused]] = {
    "it_hardware": ItCapexMissing,
    "facility": FacilityCapexMissing,
}

#: Every refusal kind this module raises (GK B P3: a test pins it to the subclasses).
REFUSAL_KINDS: tuple[str, ...] = (
    "name_duplicate",
    "category_not_in_kind",
    "unit_not_allowed",
    "quantity_missing",
    "share_out_of_range",
    "share_cycle",
    "share_base_empty",
    "end_before_start",
    "outside_horizon",
    "year_out_of_range",
    "indexation_missing",
    "indexation_out_of_range",
    "derating_missing",
    "life_missing",
    "rate_missing",
    "price_not_established",
    "cost_not_established",
    "capex_missing",
    "it_capex_missing",
    "facility_capex_missing",
    "capex_not_owned",
    "pass_through_price_includes_energy",
    "linked_output_missing",
    "double_count",
    "default_unit_mismatch",
    "volume_factor_unclassified",
    "volume_factor_typed_line",
)

# ------------------------------------------------------------------ helpers


class _PackRow(Protocol):
    value: float | None
    unit: str
    source: str
    source_year: int
    currency: str | None
    money_year: int | None
    range: Any  # `.low`, `.high`, or None


class _Pack(Protocol):
    @property
    def stamp(self) -> str: ...

    def value(self, key: str) -> Any: ...


def _pack_row(pack: _Pack, key: str) -> _PackRow | None:
    """The pack's row `key`, or None in a pack version without it."""
    try:
        return pack.value(key)
    except LookupError:  # UnknownPackValue; a regional pack without the row
        return None
