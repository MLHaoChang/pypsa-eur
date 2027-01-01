from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, WrapValidator, ConfigDict, Field, StrictBool, StrictInt, field_validator, model_validator

from models.commercial import CommercialConfig
from models.design_intent import BACKUP_AUTONOMY_DEFAULT_H, BACKUP_AUTONOMY_MAX_H
from models.envelope_floors import EnvelopeFloors
from models.process_unit import RELIEF_COLUMNS
from services.adequacy import assumed_ranges as _ranges
from services.adequacy.mc import MAX_DRAWS as _MC_MAX_DRAWS
from services.adequacy.occurrence import VALID_BASES
from services.asset_schema.new_unit_defaults import class_default as _new
from services.asset_schema.new_unit_defaults import storage_unit_defaults as _new_storage_unit
from services.project_settings import POC_XR_MAX

# Frontend Edit-card UX sends `null` for blanked optional bounds (so the
# spread-then-override idiom can actually un-set a previously-typed value).
# PyPSA's native sentinel for "no bound" on `_max` / `lifetime` is +inf,
# and -inf for `_min` floor fields. Coerce `None` → the right sentinel at
# the schema boundary so the rest of the backend sees a plain `float`.
# Without this, every "Apply" with one of those fields blanked 422s the
# whole PUT — surfaced by QA G1.
# Phase 12g: a float field that maps onto a PyPSA attribute whose class
# default is FINITE. pydantic's plain `float` accepts the JSON `NaN`/`Infinity`
# literals and the strings "nan"/"inf", and a non-finite value in such an
# attribute is never PyPSA's "unset" (its unset IS the finite default) — it
# drops a term or a constraint row at solve time. Refused at the boundary, 422.
# The `int` fields of the same set (`build_year`, `min_up_time`, `tap_side`…)
# already refuse non-finite values as `int` and stay `int`.
Finite = Annotated[float, Field(allow_inf_nan=False)]
# A finite number that refuses a tick (float(True) is 1.0) and a numeric string; JSON ints still pass (GK B X2).
StrictFinite = Annotated[float, Field(strict=True, allow_inf_nan=False)]
# Hours, at most a year (`services.solver.minimum_times.MOST`).
MinimumTime = Annotated[int, Field(le=8760)]
# An outage rate is a probability-like unavailability: finite and in [0, 1).
# Whole-branch review, finding S1: the five create/update models accepted any
# float here, the occurrence validator only WARNED, and `/copt` runs on demand
# with no gate — so a typed 1.5 (or −0.1) convolved into the table and turned
# the whole fleet's LOLE negative, silently, while the MC asserted and the
# margin credited 0. Refused at the boundary like every other finite-default
# input (12g); `null` is still "unset → carrier default".
OutageRate = Annotated[float, Field(ge=0.0, lt=1.0, allow_inf_nan=False)]

# The mean time to repair is a duration in hours: finite and >= 0 (0 is a valid
# instant repair). Same boundary rule as OutageRate; `null` stays "unset".
MTTR_TEXT = "Repair time (MTTR) must be a whole or decimal number of hours, 0 or more."
#: The firm-power rule's N-k cap: the setting's bound, and the most a RAM record's k may raise it to
#: (`coupling.with_ram_k` refuses above it).
FIRM_POWER_K_MAX = 20


def _mttr_sentence(v, handler):
    """One plain sentence for every refusal (the form, chat and import show it), not Pydantic's wording."""
    from pydantic import ValidationError
    from pydantic_core import PydanticCustomError

    try:
        return handler(v)
    except ValidationError:
        raise PydanticCustomError("mttr_hours", MTTR_TEXT) from None


MttrHours = Annotated[float, Field(ge=0.0, allow_inf_nan=False), WrapValidator(_mttr_sentence)]


def _known_range(v):
    if v is None or isinstance(v, str) and (v.strip() in ("", _ranges.OWN) or v.strip() in _ranges.CLASSES):
        return v and v.strip()
    raise ValueError(f"“{v}” is not a machine class the app knows.")


_PerYear = Annotated[float, Field(ge=0.0, allow_inf_nan=False)]


class _AssumedRange(BaseModel):
    """What stands in for a missing outage rate (``services/adequacy/assumed_ranges.py``): a machine class, or the
    user's own good and bad case. Custom columns, like the outage rate itself."""

    outage_range: Annotated[str | None, BeforeValidator(_known_range)] = None
    failures_per_year_good: _PerYear | None = None
    repair_hours_good: MttrHours | None = None
    failures_per_year_bad: _PerYear | None = None
    repair_hours_bad: MttrHours | None = None
    replacement_hours: MttrHours | None = None

    @model_validator(mode="after")
    def _bad_at_least_as_bad(self):
        cases = [(self.failures_per_year_good, self.repair_hours_good),
                 (self.failures_per_year_bad, self.repair_hours_bad)]
        ends = [_ranges.End(*c) for c in cases if None not in c]
        if len(ends) == 2:
            _ranges.Range(*ends)
        return self


def _blank_basis_is_none(v):
    # An unset basis reloads from netCDF as "" in a mixed column (the
    # helpers coerce NaN to "" on import), so a row read from GET and echoed
    # into PUT carried "" where it had carried null — and was refused
    # (whole-branch review, M13). Blank means unset.
    from services.adequacy.occurrence import BLANK_SPELLINGS
    if isinstance(v, str) and v.strip() in BLANK_SPELLINGS:
        return None
    return v


# LG-13b (GK A (62) B1): the one list, owned by `occurrence.py`, that every
# adequacy consumer also refuses through `occurrence.basis_refusal`.
OutageBasis = Annotated[Literal[VALID_BASES] | None,
                        BeforeValidator(_blank_basis_is_none)]
_NoneToPosInf = Annotated[float, BeforeValidator(
    lambda v: float("inf") if v is None else v
)]
_NoneToNegInf = Annotated[float, BeforeValidator(
    lambda v: float("-inf") if v is None else v
)]
# For multi-port Link efficiencies (efficiency2 / efficiency3). PyPSA's
# default for an UNSET secondary efficiency is 1.0 (the bus_i is treated as
# pass-through). The frontend's `{...cached}` PUT spread carries `null` for
# every secondary efficiency the user hasn't set — without coercion, the
# float validator rejects null and 422s the whole Apply.
# `Field(allow_inf_nan=False)` as well as the coercion: PyPSA's metadata lists
# `efficiency2`/`efficiency3` as finite-default INPUTS on the version this
# project pins (1.1.2 — the base Link table carries them, where on 1.3.0 they
# appear only once a multi-port link exists), so a NaN there is refused exactly
# like the primary `efficiency`. Caught by CI's J4a coverage check, which
# compares the annotations against the INSTALLED metadata and so only fires on
# the version that has the attribute.
_NoneToOne = Annotated[float, BeforeValidator(
    lambda v: 1.0 if v is None else v
), Field(allow_inf_nan=False)]


class BusCreate(BaseModel):
    # extra='allow' lets an attribute the model does not declare survive
    # model_dump(exclude_unset=True). It is whitelisted against PyPSA's catalog
    # at _create_component / _update_component (spec D21) — the two ship
    # together, because allow without the whitelist lets any key reach n.add().
    model_config = ConfigDict(populate_by_name=True, extra='allow')
    name: str
    v_nom: float = 1.0
    carrier: str = "AC"
    x: float = 0.0
    y: float = 0.0
    country: str = ""
    unit: str = _new("Bus", "unit")
    control: str = "PQ"
    sub_network: str = ""
    # Load-flow voltage set point and band, per unit; written only when sent (expert-catalogue 10).
    v_mag_pu_set: float | None = None
    v_mag_pu_min: float | None = None
    v_mag_pu_max: float | None = None
    # Tonne factor of an energy product bus counted in MWh (CONTEXT.md, Product); written only when sent.
    mwh_per_t: float | None = None
    # Value of one unit of the product, EUR per bus unit (ticket 04); written only when sent.
    product_value: float | None = None
    # Price of one undelivered unit of the product, EUR per bus unit (ticket 08); written only when sent.
    lost_production_value: float | None = None
    # Heat level: the supply temperature a heat bus delivers at, °C (issue 15); written only when sent.
    temperature_c: float | None = None
    # Steam level: the header pressure of a steam bus, barg (issue 15); written only when sent.
    pressure_bar: float | None = None


class CarrierCreate(BaseModel):
    # extra='allow' lets an attribute the model does not declare survive
    # model_dump(exclude_unset=True). It is whitelisted against PyPSA's catalog
    # at _create_component / _update_component (spec D21) — the two ship
    # together, because allow without the whitelist lets any key reach n.add().
    model_config = ConfigDict(extra='allow')
    # `name` is required on POST (the URL has no name) but OPTIONAL on PUT
    # (the URL carries the name, body is the partial update). Pydantic
    # marks `name` Optional with a None default so PUT /carriers/{name}
    # bodies like `{"co2_emissions": 0.2}` validate cleanly. POST is gated
    # by the FastAPI route handler which requires name explicitly.
    name: str | None = None
    co2_emissions: float = 0.0
    color: str = ""
    nice_name: str = ""
    unit: str = ""


class LineCreate(BaseModel):
    # extra='allow' lets an attribute the model does not declare survive
    # model_dump(exclude_unset=True). It is whitelisted against PyPSA's catalog
    # at _create_component / _update_component (spec D21) — the two ship
    # together, because allow without the whitelist lets any key reach n.add().
    model_config = ConfigDict(extra='allow')
    name: str
    # ── Adequacy occurrence attributes (design spec §5.4) ──────────────────
    # Custom GUI columns, same pattern as curtailment_cost: stored on the
    # component DataFrame, no PyPSA meaning, netCDF round-trip for free.
    # None/NaN = unset → solve-time fallback to the per-carrier default
    # library (services/adequacy/occurrence.py). The basis is a LABEL:
    # FOR (service-hours, what NERC GADS class averages publish) and EFORd
    # (demand-based, what adequacy math wants) differ materially for units
    # with reserve-shutdown hours and are never silently converted.
    outage_rate_value: OutageRate | None = None
    outage_rate_basis: OutageBasis = None
    mttr_hours: MttrHours | None = None
    bus0: str
    bus1: str
    length: Finite = _new("Line", "length")
    type: str = ""
    r: Finite = 0.0
    x: Finite = _new("Line", "x")
    b: Finite = 0.0
    g: Finite = 0.0
    s_max_pu: Finite = 1.0
    num_parallel: Finite = 1.0
    s_nom: Finite = 0.0
    s_nom_extendable: bool = False
    s_nom_min: Finite = 0.0
    s_nom_max: _NoneToPosInf = Field(default=float("inf"))
    capital_cost: Finite = 0.0
    fom_cost: Finite = 0.0   # fixed O&M, €/MVA/yr (PyPSA-native)
    # Lump-sum construction cost (€/MVA). NaN means "unset" — PyPSA's
    # native annuity (overnight × annuity(rate, life)) takes over when
    # this is set; otherwise capital_cost is used directly.
    overnight_cost: float | None = None
    # Per-asset discount rate; NaN ⇒ fall back to solver config's global
    # discount_rate at solve time. PyPSA's consistency check requires this
    # to be set per-asset whenever overnight_cost is.
    discount_rate: float | None = None
    terrain_factor: Finite = 1.0
    carrier: str = _new("Line", "carrier")
    # S1c-2: the investment typed per MVA and km (GUI columns, services/asset_schema). When priced, the
    # cost columns are derived from it times `length` over the line's `lifetime`, and re-derived whenever
    # the length changes.
    inv_per_km_overnight: float | None = None
    inv_per_km_fom_share: float | None = None
    # PyPSA vintage attributes — same defaults as Generators / Storage /
    # Links / Stores so multi-period validators don't single lines out.
    # `lifetime=inf` keeps a line buildable across every investment
    # period until the user explicitly retires it.
    build_year: int = 0
    lifetime: _NoneToPosInf = Field(default=float("inf"))


class ImpedanceRescaleEntry(BaseModel):
    name: str
    r: float
    x: float
    b: float


class ImpedanceRescaleRequest(BaseModel):
    lines: list[ImpedanceRescaleEntry]


class LengthsFromGeometryRequest(BaseModel):
    """
    Body for POST /api/network/lengths/from_geometry (plan M2). `keys` are the
    map's branch ids, `line:<name>` / `link:<name>`; None means every Line and
    Link. A key of another kind, or an unknown name, is reported as skipped.
    """

    keys: list[str] | None = None


# Columns a Create model declares but a create writes only when the caller sent them.
LINK_LAZY_COLUMNS = frozenset({"eh_process", "criticality_tier", "throughput_unit", "specific_energy_kwh_per_t",
                               "rated_mva", "harmonic_source", "harmonic_spectrum", "spectrum_post_filter",
                               "flicker_step_mva", "flicker_changes_per_min",
                               "single_phase_share", "motor_kw", "start_method", "i_start_pu",
                               "ride_through_curve", "restart_time_h", "max_supply_temp_c", "max_pressure_bar",
                               "physical_connection"})
BUS_LAZY_COLUMNS = frozenset({"mwh_per_t", "product_value", "lost_production_value", "temperature_c",
                              "pressure_bar"})
# The fuel curve (homer-parity 02a, `services.fuel_curve`) is written only when sent: a generator without one
# keeps no column for it and its own marginal_cost.
GENERATOR_LAZY_COLUMNS = frozenset({"process_role", "dc_ac_ratio", "fuel_curve_slope", "fuel_curve_no_load",
                                    "fuel_price", "om_cost_per_mwh", "om_cost_per_run_hour", "lifetime_run_hours",
                                    # DGS-EXTRAS-1: the harmonic screen's inputs and the slack's grid strength.
                                    "rated_mva", "harmonic_source", "harmonic_spectrum",
                                    "sk_max_mva", "sk_min_mva", "rx_max", "rx_min",
                                    "q_max_mvar", "q_min_mvar"})
LOAD_LAZY_COLUMNS = frozenset({"load_pf", "rated_mva", "harmonic_source", "harmonic_spectrum"})
STORAGE_LAZY_COLUMNS = frozenset(RELIEF_COLUMNS)
STORAGE_UNIT_LAZY_COLUMNS = (LOAD_LAZY_COLUMNS - {"load_pf"}) | STORAGE_LAZY_COLUMNS


class LinkCreate(_AssumedRange):
    # extra='allow' lets an attribute the model does not declare survive
    # model_dump(exclude_unset=True). It is whitelisted against PyPSA's catalog
    # at _create_component / _update_component (spec D21) — the two ship
    # together, because allow without the whitelist lets any key reach n.add().
    model_config = ConfigDict(extra='allow')
    name: str
    # ── Adequacy occurrence attributes (design spec §5.4) ──────────────────
    # Custom GUI columns, same pattern as curtailment_cost: stored on the
    # component DataFrame, no PyPSA meaning, netCDF round-trip for free.
    # None/NaN = unset → solve-time fallback to the per-carrier default
    # library (services/adequacy/occurrence.py). The basis is a LABEL:
    # FOR (service-hours, what NERC GADS class averages publish) and EFORd
    # (demand-based, what adequacy math wants) differ materially for units
    # with reserve-shutdown hours and are never silently converted.
    outage_rate_value: OutageRate | None = None
    outage_rate_basis: OutageBasis = None
    mttr_hours: MttrHours | None = None
    bus0: str
    bus1: str
    bus2: str = ""
    bus3: str = ""
    bus4: str = ""
    carrier: str = ""
    efficiency: Finite = 1.0
    # Secondary efficiencies for multi-output Links (CHP plants etc).
    # Only enter the energy balance when the corresponding bus2/bus3/bus4 is
    # set. `_NoneToOne` coerces null → 1.0 so the frontend's full-object
    # cached-PUT spread doesn't 422 on `efficiency3: null` when only bus2 is
    # configured (heat-pump case).
    efficiency2: _NoneToOne = 1.0
    efficiency3: _NoneToOne = 1.0
    efficiency4: _NoneToOne = 1.0
    p_nom: Finite = 0.0
    p_nom_extendable: bool = False
    p_nom_min: Finite = 0.0
    p_nom_max: _NoneToPosInf = Field(default=float("inf"))
    marginal_cost: Finite = 0.0
    capital_cost: Finite = 0.0
    fom_cost: Finite = 0.0   # fixed O&M, €/MW/yr (PyPSA-native)
    # Unit commitment, as on the Generator (grid-to-process ticket 02). PyPSA's own Link defaults, so a Link that
    # sets none of them is unchanged. The solve path does not read them for Links yet (ticket 03).
    committable: bool = False
    ramp_limit_up: float | None = None
    ramp_limit_down: float | None = None
    stand_by_cost: Finite = 0.0
    start_up_cost: Finite = 0.0
    min_up_time: MinimumTime = 0
    min_down_time: MinimumTime = 0
    overnight_cost: float | None = None  # €/MW; NaN = unset
    # Per-asset discount rate used by PyPSA's native annuity when
    # overnight_cost is set. NaN ⇒ fall back to solver config's global
    # discount_rate at solve time (transient fill).
    discount_rate: float | None = None
    # Phase 12f: `allow_inf_nan=False` because pydantic's `float` accepts the
    # JSON `NaN`/`Infinity` literals and the strings "nan"/"inf", and a
    # non-finite value in a finite-default LP bound MASKS its constraint
    # row rather than defaulting — the asset is left unbounded. Refused at
    # the boundary (422) as `PUT /timeseries` and `PATCH /_bulk` refuse it.
    p_min_pu: Finite = Field(default=0.0, allow_inf_nan=False)
    p_max_pu: Finite = Field(default=1.0, allow_inf_nan=False)
    build_year: int = 0
    lifetime: _NoneToPosInf = Field(default=float("inf"))
    # Process-unit columns (grid-to-process ticket 02; models/energy_hub.py EH_CUSTOM_COLUMNS). Declared so the
    # chat tools and the API accept them, but only written when sent: `create_link` leaves an unset one out, so a
    # Link that never sets them never gets the column (`LINK_LAZY_COLUMNS`).
    eh_process: bool | None = None
    criticality_tier: str | None = None
    throughput_unit: str | None = None
    specific_energy_kwh_per_t: float | None = None
    # The harmonic screen's inputs (grid-to-process issue 17; models/process_unit.py), lazy the same way.
    rated_mva: float | None = None
    harmonic_source: str | None = None
    harmonic_spectrum: str | None = None
    spectrum_post_filter: bool | None = None
    # The flicker screen's inputs, lazy the same way.
    flicker_step_mva: float | None = None
    flicker_changes_per_min: float | None = None
    # The unbalance screen's input, lazy the same way.
    single_phase_share: float | None = None
    # The motor-start screen's inputs (grid-to-process issue 18), lazy the same way.
    motor_kw: float | None = None
    start_method: str | None = None
    i_start_pu: float | None = None
    # The ride-through and restart screen's inputs (grid-to-process issue 12b), lazy the same way.
    ride_through_curve: str | None = None
    restart_time_h: float | None = None
    # A heat or steam device's reach (issue 15), lazy the same way: °C and barg.
    max_supply_temp_c: float | None = None
    max_pressure_bar: float | None = None
    # Links with the same text are one cable or transformer (integrated design issue 24), lazy the same way.
    physical_connection: str | None = None

    @model_validator(mode="after")
    def _process_unit_ports_state_their_efficiency(self):
        """A process unit's extra port needs its efficiency stated (grid-to-process ticket 02).

        `efficiency2..` default to 1.0, so a `bus2` sent alone would silently become a +1.0 OUTPUT, while a
        process unit's feed is a negative efficiency. On an `eh_process` Link, a set port must therefore carry
        its efficiency explicitly; the Asset write spreads the full row, so an edit always does.
        """
        if not self.eh_process:
            return self
        for i in (2, 3, 4):
            if getattr(self, f"bus{i}") and f"efficiency{i}" not in self.model_fields_set:
                raise ValueError(
                    f"efficiency{i} is required on a process unit with bus{i} set: give the flow per unit of "
                    f"bus0 (negative for a feed the unit draws, positive for an output)")
        return self


class GeneratorCreate(_AssumedRange):
    # extra='allow' lets an attribute the model does not declare survive
    # model_dump(exclude_unset=True). It is whitelisted against PyPSA's catalog
    # at _create_component / _update_component (spec D21) — the two ship
    # together, because allow without the whitelist lets any key reach n.add().
    model_config = ConfigDict(extra='allow')
    name: str
    # ── Adequacy occurrence attributes (design spec §5.4) ──────────────────
    # Custom GUI columns, same pattern as curtailment_cost: stored on the
    # component DataFrame, no PyPSA meaning, netCDF round-trip for free.
    # None/NaN = unset → solve-time fallback to the per-carrier default
    # library (services/adequacy/occurrence.py). The basis is a LABEL:
    # FOR (service-hours, what NERC GADS class averages publish) and EFORd
    # (demand-based, what adequacy math wants) differ materially for units
    # with reserve-shutdown hours and are never silently converted.
    outage_rate_value: OutageRate | None = None
    outage_rate_basis: OutageBasis = None
    mttr_hours: MttrHours | None = None
    # Phase 12h. "The availability I gave this asset ALREADY includes forced
    # outages" — PyPSA-Eur's nuclear capacity-factor table is the case. Set,
    # the adequacy engines and the reserve margin alike credit the unit at
    # its availability and apply NO outage rate on top; clear, both are
    # applied. Generator only: the finding is about generators, and the
    # other occurrence-bearing classes carry no availability read this way.
    # Typed `bool | None` so an explicit `null` from a scripted PUT or the
    # chat tools is 200 and means the default rather than a 422.
    p_max_pu_includes_outages: bool | None = None
    # `buy_in` | `shortfall` on a product bus's Generator (ticket 08); written only when sent.
    process_role: str | None = None
    # DGS-EXTRAS-1: the harmonic screen's inputs, and on the slack the external grid's strength; written only
    # when sent (`GENERATOR_LAZY_COLUMNS`), checked by `models/process_unit.py` PROCESS_CUSTOM_COLUMNS.
    rated_mva: StrictFinite | None = None
    harmonic_source: str | None = None
    harmonic_spectrum: str | None = None
    sk_max_mva: StrictFinite | None = None
    sk_min_mva: StrictFinite | None = None
    rx_max: StrictFinite | None = None
    rx_min: StrictFinite | None = None
    q_max_mvar: StrictFinite | None = None
    q_min_mvar: StrictFinite | None = None
    # A PV generator's DC module rating / p_nom (p_nom is the AC rating); written only when sent, checked by
    # `eh_columns.dc_ac_ratio` (TC-02). None or blank = not declared.
    dc_ac_ratio: float | None = None
    bus: str
    carrier: str = ""
    # PyPSA control mode for power flow / unit commitment. PQ = fixed P & Q,
    # PV = fixed P with voltage controlled, Slack = absorbs imbalance. Default
    # PQ for safety — irrelevant for LOPF but consumed by Stage 2 (AC PF) and
    # the auto-slack picker in solver_service. Validation in Phase 7 will
    # ensure at least one Slack exists when run_ac_pf_after_lopf is on.
    control: str = "PQ"
    p_nom: Finite = 0.0
    p_nom_extendable: bool = False
    p_nom_min: Finite = 0.0
    p_nom_max: _NoneToPosInf = Field(default=float("inf"))
    p_min_pu: Finite = Field(default=0.0, allow_inf_nan=False)
    p_max_pu: Finite = Field(default=1.0, allow_inf_nan=False)
    marginal_cost: Finite = 0.0
    capital_cost: Finite = 0.0
    fom_cost: Finite = 0.0           # fixed O&M, €/MW/yr (PyPSA-native)
    overnight_cost: float | None = None  # €/MW; NaN = unset
    # Per-asset discount rate used by PyPSA's native annuity when
    # overnight_cost is set. NaN ⇒ fall back to solver config's global
    # discount_rate at solve time (transient fill).
    discount_rate: float | None = None
    # PyPSA has no built-in curtailment cost for renewables. We store this as
    # a custom column on n.generators; solver_service injects an
    # extra_functionality callback at solve time that adds the LP term
    #   Σ curtailment_cost × (p_max_pu × p_nom_opt − p)
    # to the objective. Only honoured for generators where the value is > 0.
    curtailment_cost: float = 0.0   # €/MWh of curtailed renewable energy
    efficiency: Finite = 1.0
    committable: bool = False
    ramp_limit_up: float | None = None
    ramp_limit_down: float | None = None
    start_up_cost: Finite = 0.0
    shut_down_cost: Finite = 0.0
    # PyPSA-native: EUR per hour while committed, at any output. A fuel curve's no-load term writes it.
    stand_by_cost: Finite = 0.0
    min_up_time: MinimumTime = 0
    min_down_time: MinimumTime = 0
    # Fuel curve (homer-parity 02a): fuel = no_load × p_nom × on + slope × p. `services.fuel_curve` derives
    # marginal_cost (slope × price, plus the O&M per MWh) and stand_by_cost (no_load × p_nom × price) from them and
    # refuses a curve it cannot price. None = not set; all three None = no curve.
    fuel_curve_slope: Finite | None = None    # MWh fuel per MWh generated
    fuel_curve_no_load: Finite | None = None  # MWh fuel per h per MW rated
    fuel_price: Finite | None = None          # EUR per MWh fuel
    om_cost_per_mwh: Finite | None = None     # EUR per MWh generated, beside a curve only
    # Run hours (homer-parity 02b): O&M per running hour adds to stand_by_cost; the lifetime in running hours
    # wears the finance case's parts at the solved rate. None = not set.
    om_cost_per_run_hour: Finite | None = None  # EUR per hour while committed
    lifetime_run_hours: Finite | None = None    # running hours
    # Per-generator annual energy floor / ceiling (MWh). PyPSA enforces
    # `e_sum_min ≤ Σ_t (p_t × weight_t) ≤ e_sum_max` on the dispatch.
    # Default to PyPSA's own sentinels (-inf / +inf) meaning "no bound".
    # Use cases: hydro reservoir annual energy from inflow, fuel-budget caps,
    # take-or-pay PPAs, water-rights envelopes.
    e_sum_min: _NoneToNegInf = Field(default=float("-inf"))
    e_sum_max: _NoneToPosInf = Field(default=float("inf"))
    build_year: int = 0
    lifetime: _NoneToPosInf = Field(default=float("inf"))
    unit: str = "MW"

    @field_validator("p_max_pu_includes_outages", mode="before")
    @classmethod
    def _flag_none_is_false(cls, v):
        """An explicit ``null`` means the column's default, not a missing
        value: the flag is a bool column and a None in it would make the
        column ``object``, which netCDF refuses on the next project save."""
        return False if v is None else v


class StorageUnitCreate(_AssumedRange):
    # extra='allow' lets an attribute the model does not declare survive
    # model_dump(exclude_unset=True). It is whitelisted against PyPSA's catalog
    # at _create_component / _update_component (spec D21) — the two ship
    # together, because allow without the whitelist lets any key reach n.add().
    model_config = ConfigDict(extra='allow')
    name: str
    # ── Adequacy occurrence attributes (design spec §5.4) ──────────────────
    # Custom GUI columns, same pattern as curtailment_cost: stored on the
    # component DataFrame, no PyPSA meaning, netCDF round-trip for free.
    # None/NaN = unset → solve-time fallback to the per-carrier default
    # library (services/adequacy/occurrence.py). The basis is a LABEL:
    # FOR (service-hours, what NERC GADS class averages publish) and EFORd
    # (demand-based, what adequacy math wants) differ materially for units
    # with reserve-shutdown hours and are never silently converted.
    outage_rate_value: OutageRate | None = None
    outage_rate_basis: OutageBasis = None
    mttr_hours: MttrHours | None = None
    bus: str
    carrier: str = ""
    p_nom: Finite = 0.0
    p_nom_extendable: bool = False
    p_nom_min: Finite = 0.0
    p_nom_max: _NoneToPosInf = Field(default=float("inf"))
    # What a new unit gets when nothing is entered is held in one place (`_new`); never a literal here.
    max_hours: Finite = _new("StorageUnit", "max_hours")
    efficiency_store: Finite = _new("StorageUnit", "efficiency_store")
    efficiency_dispatch: Finite = _new("StorageUnit", "efficiency_dispatch")
    standing_loss: Finite = 0.0
    cyclic_state_of_charge: bool = _new("StorageUnit", "cyclic_state_of_charge")
    state_of_charge_initial: Finite = _new("StorageUnit", "state_of_charge_initial")
    # Exogenous energy input to the storage SoC equation (MW). Constant value
    # set here; time-varying inflows go through `storage_units_t.inflow` via
    # the generic /timeseries upload endpoint. Required to model hydro
    # reservoirs — without it a "reservoir" is just a battery with no fuel.
    inflow: Finite = 0.0
    capital_cost: Finite = 0.0
    marginal_cost: Finite = 0.0
    fom_cost: Finite = 0.0   # fixed O&M, €/MW/yr (PyPSA-native)
    overnight_cost: float | None = None  # €/MW; NaN = unset
    # Per-asset discount rate used by PyPSA's native annuity when
    # overnight_cost is set. NaN ⇒ fall back to solver config's global
    # discount_rate at solve time (transient fill).
    discount_rate: float | None = None
    build_year: int = 0
    lifetime: _NoneToPosInf = Field(default=float("inf"))
    # ── Investment parts (asset parameter schema, services/asset_schema) ──
    # A battery's power part (inverter, EUR/MW) and energy part (storage
    # block, EUR/MWh) with their own lifetimes and FOM shares. When either is
    # priced, `capital_cost`, `fom_cost` and `lifetime` are DERIVED from them
    # and `overnight_cost` stays empty (PyPSA would otherwise ignore
    # `capital_cost`). Custom columns, netCDF round-trip for free.
    inv_power_overnight: float | None = None
    inv_power_lifetime: float | None = None
    inv_power_fom_share: float | None = None
    inv_energy_overnight: float | None = None
    inv_energy_lifetime: float | None = None
    inv_energy_fom_share: float | None = None
    # The harmonic screen's inputs (E6-03), written only when sent (`STORAGE_UNIT_LAZY_COLUMNS`).
    rated_mva: StrictFinite | None = None
    harmonic_source: str | None = None
    harmonic_spectrum: str | None = None
    # The stated automatic control at the grid connection (BATTERY-RELIEF-2), written only when sent
    # (`STORAGE_LAZY_COLUMNS`) and checked by `models/process_unit.py` RELIEF_COLUMNS.
    relief_control: str | None = None
    relief_protects: list[str] | str | None = None
    relief_response_s: float | None = None
    relief_failure_on_demand: float | None = None
    relief_source: str | None = None

    @model_validator(mode="after")
    def _a_new_battery_gets_the_battery_s_values(self):
        """A battery (by its carrier, `new_unit_defaults.is_battery`) gets 4 h and the library's efficiency for
        what the request left out, read now. The fields stay unset, so an edit (`exclude_unset`) never sends them."""
        for column, value in _new_storage_unit(self.carrier).items():
            if column not in self.model_fields_set:
                self.__dict__[column] = value
        return self


class StoreCreate(_AssumedRange):
    # extra='allow' lets an attribute the model does not declare survive
    # model_dump(exclude_unset=True). It is whitelisted against PyPSA's catalog
    # at _create_component / _update_component (spec D21) — the two ship
    # together, because allow without the whitelist lets any key reach n.add().
    model_config = ConfigDict(extra='allow')
    name: str
    # ── Adequacy occurrence attributes (design spec §5.4) ──────────────────
    # Custom GUI columns, same pattern as curtailment_cost: stored on the
    # component DataFrame, no PyPSA meaning, netCDF round-trip for free.
    # None/NaN = unset → solve-time fallback to the per-carrier default
    # library (services/adequacy/occurrence.py). The basis is a LABEL:
    # FOR (service-hours, what NERC GADS class averages publish) and EFORd
    # (demand-based, what adequacy math wants) differ materially for units
    # with reserve-shutdown hours and are never silently converted.
    outage_rate_value: OutageRate | None = None
    outage_rate_basis: OutageBasis = None
    mttr_hours: MttrHours | None = None
    bus: str
    carrier: str = ""
    e_nom: Finite = 0.0
    e_nom_extendable: bool = False
    e_nom_min: Finite = 0.0
    e_nom_max: _NoneToPosInf = Field(default=float("inf"))
    e_min_pu: Finite = Field(default=0.0, allow_inf_nan=False)
    e_max_pu: Finite = Field(default=1.0, allow_inf_nan=False)
    e_initial: Finite = 0.0
    e_cyclic: bool = False
    capital_cost: Finite = 0.0
    marginal_cost: Finite = 0.0
    fom_cost: Finite = 0.0   # fixed O&M, €/MWh/yr (PyPSA-native)
    overnight_cost: float | None = None  # €/MWh; NaN = unset
    # Per-asset discount rate; NaN ⇒ fall back to solver config's global
    # discount_rate at solve time (transient fill).
    discount_rate: float | None = None
    standing_loss: Finite = 0.0
    build_year: int = 0
    lifetime: _NoneToPosInf = Field(default=float("inf"))
    # The stated automatic control at the grid connection (BATTERY-RELIEF-2), written only when sent
    # (`STORAGE_LAZY_COLUMNS`) and checked by `models/process_unit.py` RELIEF_COLUMNS.
    relief_control: str | None = None
    relief_protects: list[str] | str | None = None
    relief_response_s: float | None = None
    relief_failure_on_demand: float | None = None
    relief_source: str | None = None


class LoadCreate(BaseModel):
    # extra='allow' lets an attribute the model does not declare survive
    # model_dump(exclude_unset=True). It is whitelisted against PyPSA's catalog
    # at _create_component / _update_component (spec D21) — the two ship
    # together, because allow without the whitelist lets any key reach n.add().
    model_config = ConfigDict(extra='allow')
    name: str
    bus: str
    carrier: str = ""
    p_set: Finite = 0.0
    q_set: Finite = 0.0
    sign: Finite = -1.0
    # DGS-EXTRAS-1: the harmonic screen's inputs, written only when sent (`LOAD_LAZY_COLUMNS`).
    load_pf: StrictFinite | None = None    # LOAD-PF-3: empty is empty, never the assumed value
    rated_mva: StrictFinite | None = None
    harmonic_source: str | None = None
    harmonic_spectrum: str | None = None


class TransformerCreate(BaseModel):
    # extra='allow' lets an attribute the model does not declare survive
    # model_dump(exclude_unset=True). It is whitelisted against PyPSA's catalog
    # at _create_component / _update_component (spec D21) — the two ship
    # together, because allow without the whitelist lets any key reach n.add().
    model_config = ConfigDict(extra='allow')
    name: str
    bus0: str
    bus1: str
    type: str = ""
    s_nom: Finite = 0.0
    r: Finite = 0.0
    x: Finite = _new("Transformer", "x")
    tap_ratio: Finite = 1.0
    tap_side: int = 0
    tap_position: int = 0
    b: Finite = 0.0
    g: Finite = 0.0
    s_max_pu: Finite = 1.0
    num_parallel: Finite = 1.0
    phase_shift: Finite = 0.0
    s_nom_extendable: bool = False
    s_nom_min: Finite = 0.0
    s_nom_max: _NoneToPosInf = Field(default=float("inf"))
    capital_cost: Finite = 0.0
    fom_cost: Finite = 0.0   # fixed O&M, €/MVA/yr (PyPSA-native)
    overnight_cost: float | None = None  # €/MVA; NaN = unset
    # Per-asset discount rate; NaN ⇒ fall back to solver config's global
    # discount_rate at solve time (transient fill).
    discount_rate: float | None = None
    # User-declared voltage step. PyPSA itself derives transformer voltages
    # from the connected buses, but capturing the user's intent here lets the
    # backend reject mismatched bus pairings before the network state is
    # touched. `None` (or omitted) ⇒ skip the voltage check (treat as
    # "any bus voltages OK"). Switched from `float = 0.0` to
    # `Optional[float] = None` so a partial-PUT body that simply omits
    # these fields gets a clean "skip validation" instead of accidentally
    # asserting v_nom_0 == v_nom_1 == 0 (which short-circuited via the
    # `<= 0` branch but is semantically wrong — 0 kV is not a valid step).
    v_nom_0: float | None = None
    v_nom_1: float | None = None
    # PyPSA vintage attributes — same defaults as Generators / Storage /
    # Links / Stores so multi-period validators don't single transformers
    # out. `lifetime=inf` keeps a transformer buildable across every
    # investment period until the user explicitly retires it.
    build_year: int = 0
    lifetime: _NoneToPosInf = Field(default=float("inf"))


class ShuntImpedanceCreate(BaseModel):
    # extra='allow' lets an attribute the model does not declare survive
    # model_dump(exclude_unset=True). It is whitelisted against PyPSA's catalog
    # at _create_component / _update_component (spec D21) — the two ship
    # together, because allow without the whitelist lets any key reach n.add().
    model_config = ConfigDict(extra='allow')
    name: str
    bus: str
    g: float = 0.0
    b: float = 0.0


class SnapshotConfig(BaseModel):
    start: str
    end: str
    freq: str = "h"
    weightings: float | None = None


class SampleWeeksConfig(BaseModel):
    # ISO calendar weeks to sample per calendar month (1–5). Each week is 168
    # hourly snapshots; snapshot_weightings scales the sample up to the full
    # month (days_in_month / (weeks_sampled × 7)).
    n_weeks: int = 1
    # RNG seed for reproducible sampling. None ⇒ non-deterministic.
    seed: int | None = None


class InvestmentPeriods(BaseModel):
    periods: list[int]
    objective_weightings: list[float] | None = None
    years_weightings: list[float] | None = None


# Network-wide constraints in `n.global_constraints`. PyPSA recognises the
# following `type` values; the rest of the fields apply selectively:
#
#   primary_energy                  — caps Σ(carrier_attribute) over horizon
#                                     (CO2 cap, fuel-use cap, etc.)
#   transmission_volume_expansion_limit — caps total ΣMW·km of new lines/links
#   transmission_expansion_cost_limit   — caps total annualised CAPEX of new tx
#   tech_capacity_expansion_limit   — per-carrier cap on new generation/storage
#   operational_limit               — per-carrier cap on dispatch over horizon
#   growth_limit                    — bounds growth between investment periods
#
# All but `primary_energy` use `carrier`; `primary_energy` uses `carrier_attribute`.
# `sense` is one of "<=" / ">=" / "==". `investment_period` only applies in
# multi-period setups.
class GlobalConstraintCreate(BaseModel):
    # extra='allow' lets an attribute the model does not declare survive
    # model_dump(exclude_unset=True). It is whitelisted against PyPSA's catalog
    # at _create_component / _update_component (spec D21) — the two ship
    # together, because allow without the whitelist lets any key reach n.add().
    model_config = ConfigDict(extra='allow')
    name: str
    type: str = "primary_energy"
    sense: str = "<="
    # Phase 12g (shipped-code review, finding 3): a NaN `constant` DELETES the
    # cap — measured gas 100 → 300 MWh — and `n.add` would silently coerce it
    # to a 0 t cap. Refused at the boundary like every finite-default input.
    constant: Finite = 0.0
    carrier_attribute: str | None = None      # for primary_energy
    carrier: str | None = None                # for tech / operational / etc.
    investment_period: int | None = None      # multi-period only


class NetworkMeta(BaseModel):
    name: str = "Untitled Project"
    description: str = ""


class ContingencyScenarioSchema(BaseModel):
    """One normal-and-emergency co-optimisation scenario (DC study chain 26,
    `services/solver/contingency_dispatch.py`). `outaged` None: the kind's
    builder fills it from the network; a `common_cause` entry names its
    `group` and takes f and D from the group's rates unless it sets them."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["grid_loss", "unit_trip", "fuel_interruption", "common_cause"]
    # Strict: a bool is not a number here (GK A (63) D4).
    frequency_per_year: StrictFinite | None = Field(default=None, gt=0)
    duration_h: StrictFinite | None = Field(default=None, gt=0)
    name: str | None = Field(default=None, min_length=1, max_length=80)
    outaged: list[tuple[Literal["Generator", "StorageUnit", "Link"], str]] | None = Field(
        default=None, max_length=200)
    group: str | None = Field(default=None, min_length=1, max_length=80)


class SolverConfigSchema(BaseModel):
    solver_name: str = "highs"
    mode: str = "lopf"
    transmission_losses: bool = False
    multi_investment_periods: bool = False
    solver_options: dict[str, Any] = {}
    extra_functionality_code: str = ""
    # Modelling assumptions — applied transiently at solve time. All five are
    # safe defaults that exactly reproduce the pre-feature behaviour (zero
    # surcharges, no slack, single period).
    discount_rate: float = 0.07

    @field_validator("discount_rate", mode="before")
    @classmethod
    def _discount_rate_the_annuity_takes(cls, v):
        """The raw value, before pydantic coerces a bool or a string to a float: held to
        `periodized_costs.discount_rate_problem` (TCU 13). Raises the typed 422 itself (an HTTPException
        passes through pydantic), so the route and an in-process caller refuse alike, before anything is stored."""
        from fastapi import HTTPException

        from services.solver.periodized_costs import discount_rate_problem
        if problem := discount_rate_problem(v):
            raise HTTPException(422, {"code": "invalid_discount_rate", "error_kind": "invalid_discount_rate",
                                      "message": f"Discount rate {v} refused: {problem}. Nothing was changed."})
        return v
    # Expected inflation rate (decimal). Combined with `discount_rate` via the
    # Fisher relation `real = (1+nom)/(1+infl) − 1` to derive the real rate of
    # the annuity and of the cross-period PV factor. Default 0.0: real ≡ nominal.
    inflation_rate: float = 0.0
    # "nominal" is a project from before REAL-RATE-1 (`SolverConfig.annuity_rate_basis`).
    annuity_rate_basis: Literal["real", "nominal"] = "real"
    default_lifetime: float = 25.0
    co2_price: float = 0.0
    # Per-investment-period override of the scalar `co2_price`. Keyed by
    # period year (str). When non-empty AND the network is multi-period,
    # each snapshot's surcharge uses the period's entry; periods missing
    # from the dict fall back to the scalar `co2_price`. Applied via the
    # time-varying `generators_t.marginal_cost`. Ignored on single-period
    # networks (warning emitted to the solver log).
    co2_price_per_period: dict[str, float] = {}
    # Pay the CO2 price for removed CO2 too: a generator on a carrier with
    # negative co2_emissions, or with an hourly figure below 0, earns it. Off: its removal earns nothing.
    co2_price_pays_removal: bool = False
    voll: float = 0.0
    # Reliability target (adequacy spec §5.1): unserved electrical energy cap
    # in parts per ten thousand (‱) of period electrical demand; None = off.
    #
    # Bounded at the API boundary, not merely downstream. Both the solver
    # wrapper (`_wrap_with_ens_cap`) and the coherence validator treat a
    # non-positive cap as "no target", which is right for 0/None and WRONG
    # for a negative: a user who types -1 into the reliability target would
    # otherwise get a solve with no reliability constraint at all, no report
    # and no warning — indistinguishable from having set nothing. A nonsense
    # value must be rejected where it is entered, never silently coerced to
    # off (spec: nothing is silently converted).
    ens_cap_permyriad: float | None = Field(default=None, ge=0)
    # Per-zone ceiling as a multiple of the system target (zone = bus
    # `country`); None = no zone ceilings. Requires ens_cap_permyriad.
    # `gt=0`, not `ge=0`: a zero multiple is a zero-ENS ceiling per zone,
    # which is a different (and almost certainly unintended) request than
    # "no zone ceilings" — that is what None is for.
    ens_zone_cap_multiple: float | None = Field(default=None, gt=0)
    # The reliability goal (W3b-R, `services/reliability_goal.py`): the
    # allowed shortfall in h/yr (finite, ≥ 0), the MC draws (a strict int,
    # 1..mc.MAX_DRAWS) and the site type. None = not set.
    target_lole_h: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    mc_draws: StrictInt | None = Field(default=None, ge=1, le=_MC_MAX_DRAWS)
    site_archetype: Literal["strong_grid", "weak_flexible", "off_grid"] | None = None
    # ── Planning reserve margin (Phase 8 spec §1) ─────────────────────────
    # Firm-capacity standard as a FRACTION (0.15 == 15 %); None/0 = off.
    #
    # `ge=0` for the same reason the ENS target has it: the wrapper reads a
    # non-positive margin as "no margin", which is right for 0/None and WRONG
    # for a negative — a user who types -1 would otherwise get a solve with no
    # standard at all, no report and no warning, indistinguishable from having
    # set nothing. `le=5` catches the units mistake: 15 typed for 15 % is a
    # 1500 % margin, which is not a margin, and a plan sized against it is a
    # fiction the LP would spend an hour building.
    reserve_margin: float | None = Field(default=None, ge=0, le=5)
    # Minimum renewable fraction (homer-parity 01a, HOMER-GAPS-1): the share
    # of electricity served that must come from renewable sources, a FRACTION
    # (0.8 == 80 %); None/0 = off. One LP row per investment period
    # (`services/solver/renewable_fraction.py`). `allow_inf_nan=False`: a NaN
    # would read as "off" downstream, the same silent coercion as a negative.
    min_renewable_fraction: float | None = Field(default=None, ge=0, le=1, allow_inf_nan=False)
    # Minimum hourly-matched carbon-free energy share (DC study chain 24,
    # DC-CHAIN-D6): the share `cfe_score` reports, a FRACTION; None/0 = off.
    # One LP row per investment period (`services/solver/cfe_constraint.py`);
    # needs the commercial meter.
    min_cfe_share: float | None = Field(default=None, ge=0, le=1, allow_inf_nan=False)
    # Firm power (DC study chain 20, `services/solver/firm_power.py`): the
    # N-k rule, off while both firm_power_k and the availability target are
    # unset. The target is the agreed availability metric as a fraction; the
    # battery duration is required when a battery is credited.
    firm_power_k: int | None = Field(default=None, ge=0, le=FIRM_POWER_K_MAX)
    firm_power_availability_target: float | None = Field(default=None, gt=0, lt=1, allow_inf_nan=False)
    firm_power_bess_duration_h: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    firm_power_unit_mw: dict[str, Annotated[float, Field(gt=0, allow_inf_nan=False)]] = Field(
        default_factory=dict)
    # CO2 limit goal (DC template review 02): t CO2 per year, None = off, 0 =
    # no emissions (`services/solver/co2_cap.py`). Finite: pydantic's ge=0
    # alone accepts inf, which would read as a limit that is never there.
    co2_limit_t_per_yr: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    # Operating reserve (homer-parity 01b): dispatchable headroom held every
    # snapshot of at least these FRACTIONS of the load, the PV output and the
    # wind output; all None/0 = off (`services/solver/operating_reserve.py`).
    reserve_share_load: float | None = Field(default=None, ge=0, le=1, allow_inf_nan=False)
    reserve_share_pv: float | None = Field(default=None, ge=0, le=1, allow_inf_nan=False)
    reserve_share_wind: float | None = Field(default=None, ge=0, le=1, allow_inf_nan=False)
    # Reserve products (DC study chain 23): the fast product's share of the
    # requirement (None/0 = off) and each product's response time and sustain
    # duration (None = the assumed defaults in `operating_reserve.products_of`).
    reserve_fast_share: float | None = Field(default=None, ge=0, le=1, allow_inf_nan=False)
    reserve_fast_response_s: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    reserve_fast_duration_min: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    reserve_spinning_response_min: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    reserve_spinning_duration_min: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    # Generator-contingency SCUC (DC study chain 22): off by default; the
    # contingency list (empty = automatic) and the response time in minutes
    # (None = 10) (`services/solver/scuc.py`).
    scuc: bool = False
    scuc_contingencies: list[str] = Field(default_factory=list)
    scuc_response_min: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    # Normal and emergency co-optimisation (DC study chain 26): off while empty.
    contingency_scenarios: list[ContingencyScenarioSchema] = Field(default_factory=list, max_length=20)
    # Island ride-through rows (campus island I2a), opt-in per project (Q5).
    island_constraints: bool = False
    # Peak-coincidence window (snapshots) for must-take VRE credit; None ⇒ the
    # spec §2.3 scaling rule. `ge=1`: a window of zero snapshots has no mean.
    prm_peak_hours: int | None = Field(default=None, ge=1)
    # Reference duration (hours) for the storage capacity haircut. `gt=0`:
    # `min(1, max_hours / duration)` divides by it.
    prm_storage_duration_h: float = Field(default=4.0, gt=0)
    # Demand-response tier (spec §4.4): voluntary, volume-capped, opt-in per
    # bus; 0 = off. Never applied globally.
    # `ge=0`: a negative DSR price pays the model to curtail, so it would
    # dispatch the full voluntary volume every hour and report a plan built
    # on that revenue.
    dsr_price_eur_per_mwh: float = Field(default=0.0, ge=0)
    # A SHARE of load, so it cannot exceed 1: you cannot curtail more demand
    # than exists. Unbounded, a share of 5 silently invents a resource five
    # times the load and the plan is sized against a fiction.
    dsr_share_of_load: float = Field(default=0.0, ge=0, le=1)
    dsr_buses: list[str] = []
    investment_periods: list[int] = []
    # Per-investment-period load multiplier, keyed by period year (str). 1.0 =
    # unchanged. Applied transiently at solve time — see SolverConfig.load_scalers.
    # Legacy field: applied to ALL load carriers. Use load_scalers_by_carrier
    # for per-carrier growth profiles.
    load_scalers: dict[str, float] = {}
    # Per-carrier per-period load multiplier. Outer key = canonical carrier
    # ('electrical' / 'hydrogen' / 'heat' / passthrough), inner key = period
    # year (str), value = multiplier. The per-carrier entry wins over
    # `load_scalers` for the same period; carriers without an entry fall
    # back to `load_scalers[period]` or 1.0. See solver_service step 5.
    load_scalers_by_carrier: dict[str, dict[str, float]] = {}
    # Load growth as a rate per year (homer-parity 04a): canonical carrier →
    # % per year, compounded from `load_growth_base_year`. It derives the
    # entries of `load_scalers_by_carrier` it does not hold typed
    # (`services/solver/load_growth.py`); `load_scalers_derived` names the
    # derived ones. Each rate is taken as sent and judged by the route's own
    # check (`load_growth_problems`): a bool, a text, a non-finite rate or one
    # at or below -100 % is refused there as a typed, plain-words 422, never
    # coerced (`true` → 1.0, `"1.5"` → 1.5) or refused by the schema with a
    # message the settings page cannot show (GK #1617 K4).
    load_growth_pct_per_year: dict[str, Any] = {}
    # Any here: the route's own check (`services/solver/load_growth.py`)
    # refuses a bool, text or fractional year with a typed, plain-words 422,
    # never read as 1 / 0 or parsed.
    load_growth_base_year: Any = None
    load_scalers_derived: dict[str, list[str]] = {}
    # Per-period auto-discount via ipw.objective. When True, the LP applies a
    # uniform PV factor (1+discount_rate)^-(P-ref_year) to every period's
    # cost (capex AND opex) — encourages deferring investment until needed
    # instead of front-loading. Reference year = first period.
    auto_discount_periods: bool = False
    # Per-investment-period upper bound on overnight CAPEX (€). Keyed by
    # period year (str). Empty / missing entries are unconstrained. Adds an
    # LP constraint Σ overnight_cost × Δp_nom ≤ budget[P] for all
    # extendable assets with build_year=P; on a single-period project one
    # budget covers them all.
    capex_budget_per_period: dict[str, float] = {}
    # Security-Constrained LOPF (N-1). When `sclopf` is True and mode == "lopf",
    # solver_service routes the solve through PyPSA's
    # `n.optimize.optimize_security_constrained()` instead of plain `n.optimize`.
    # The branch_outages list passed to that call is built per-solve by union
    # of: (a) all lines if `sclopf_include_all_lines`, (b) all transformers if
    # `sclopf_include_all_transformers`, (c) every line/transformer whose
    # higher-voltage bus is ≥ `sclopf_voltage_threshold_kv` (when > 0), and
    # (d) any extra lines/transformers listed by name. Empty resolved set ⇒
    # validation_service blocks the run (it would just be a plain LOPF).
    sclopf: bool = False
    sclopf_include_all_lines: bool = False
    sclopf_include_all_transformers: bool = False
    sclopf_voltage_threshold_kv: float = 0.0
    sclopf_extra_lines: list[str] = []
    sclopf_extra_transformers: list[str] = []
    # SCLOPF contingency scope when running under myopic foresight.
    # • "horizon"        — N-1 enforced at every snapshot in each iteration
    # • "current_period" — N-1 only on current-period hourly snapshots;
    #                      future-period representatives solved as plain LOPF
    # Defaults to "horizon" (safer, matches TSO N-1-always convention).
    sclopf_scope: str = "horizon"
    # ── Stage 2 (post-solve AC Power Flow) ──────────────────────────────────
    # When True, run_simulation chains an AC PF run after the LOPF stage with
    # the dispatch fixed from the LP solution. Standalone trigger also exists:
    # POST /api/simulation/run_ac_pf. ac_pf_slack_bus="" ⇒ auto-pick.
    run_ac_pf_after_lopf: bool = False
    ac_pf_slack_bus: str = ""
    # PyPSA's n.pf() does NOT expose a max-iter cap; only x_tol gates convergence.
    ac_pf_x_tol: float = 1e-6
    # Solver presolve toggle. Default ON because presolve typically cuts solve
    # time 2-10× by eliminating redundant rows/cols. Disable only when
    # debugging an infeasibility — presolve often masks the original culprit
    # row by collapsing it before simplex even starts.
    presolve_enabled: bool = True
    # User-supplied numerical-conditioning multiplier on the LP objective.
    # The optimal solution is invariant to this scaling (LP-theory result);
    # it only shifts the solver's internal magnitude. Useful when costs
    # span many orders of magnitude. 1.0 = identity.
    user_objective_scale: float = 1.0
    # When True, the solver auto-picks the objective scale (a power of 10) from
    # the model's cost-coefficient spread, overriding user_objective_scale. Only
    # engages for ill-conditioned models; a no-op otherwise. Default OFF.
    auto_objective_scale: bool = False
    # Solve strategy. Three modes:
    #   "full"    — single-shot LP (default).
    #   "rolling" — PyPSA's optimize_with_rolling_horizon (operational
    #               rolling). Validation rejects this with multi-period
    #               capacity expansion since each window decouples
    #               investment decisions and later periods shed load.
    #   "myopic"  — Phase 1 of limited-foresight planning: solve each
    #               investment period sequentially at full hourly detail,
    #               freeze capacities, move forward. Requires
    #               multi_investment_periods=True.
    solve_strategy: str = "full"
    rolling_horizon: int = 168
    rolling_overlap: int = 24
    # Limited-foresight (Phase 2 of myopic). Off by default — pure myopic is
    # the safe baseline. When on, each iteration's LP also sees aggregated
    # representative periods for every future period, giving the solver
    # forward visibility without the full LP's cost. See the docstring on
    # services/time_aggregation_service for clustering details.
    lf_aggregate_future: bool = False
    lf_k_periods: int = 8
    lf_period_length_h: int = 168
    lf_cluster_method: str = "hierarchical"
    lf_include_extreme: bool = True
    # Time base of a reduced solve (DC-CHAIN-D5): "clustered" is the tsam path
    # above; "monthly_linked" takes one representative day per month (medoid, or
    # the peak-load day), weighted by the month's days, with the storage SOC
    # chained day to day (`lf_linkage`; off = each day cyclic on its own).
    # See services/solver/linked_periods.py.
    lf_time_base: Literal["clustered", "monthly_linked"] = "clustered"
    lf_linkage: bool = True
    lf_day_selection: Literal["medoid", "peak_load"] = "medoid"
    # MIP knobs. Only consumed when at least one generator has committable=True
    # (the LP becomes a MILP). mip_gap is a relative tolerance; 0 = exact;
    # 0.01 = stop within 1 % of optimal. mip_time_limit_s = 0 disables the cap.
    mip_gap: float = 0.01
    mip_gap_chosen: bool = False
    mip_time_limit_s: float = 0
    # Process-unit commitment (grid-to-process ticket 03): auto | relaxed | linearised | binary.
    process_uc: Literal["auto", "relaxed", "linearised", "binary"] = "auto"
    # Capacity › sizing off (F1): dispatch on the last capacity run's sizes or
    # on the nameplate; "off" sizes as usual.
    fixed_sizes: Literal["off", "capacity_run", "nameplate"] = "off"
    # Edge Investment Case commercial layer (P1 WP1.3): typed here, a plain
    # dict on the `SolverConfig` dataclass (`update_solver_config` dumps it).
    # Explicit null clears it.
    commercial: CommercialConfig | None = None
    # IC P4 WP4.6b: the finance inputs are owned by `PUT /api/simulation/finance`.
    # Here only so a client echoing the whole config is accepted: an unchanged
    # echo is ignored, a change is refused (422 `finance_via_dedicated_route`).
    # A plain dict, compared as stored (the dedicated route validates it).
    finance: dict[str, Any] | None = None
    # Business case 08: owned by `PUT /api/results/business_case/inputs`; an
    # unchanged echo is ignored, a change refused (422 `business_case_via_dedicated_route`).
    business_case: dict[str, Any] | None = None
    # The goal of the integrated design; `services/integrated_design/goal.py` has its form. Explicit null clears it.
    design_goal: dict[str, Any] | None = None

    @field_validator("design_goal")
    @classmethod
    def _design_goal(cls, v: dict | None) -> dict | None:
        from services.integrated_design import goal

        return None if v is None else goal.validate(v)

    # AS-03: the site-wide envelope floors and backup reserve (services/solver/envelope_floors.py).
    # None = no rows. Changes LP input, so it is in every solve fingerprint.
    envelope_floors: EnvelopeFloors | None = None


class ImportSummary(BaseModel):
    buses: int
    generators: int
    lines: int
    links: int
    storage_units: int
    stores: int
    loads: int
    transformers: int
    snapshots: int
    # 01a-3b: the import's range flags (ranges.import_flags), capped; the values
    # load unchanged (C9) and the flags are never persisted (R10). A total of
    # None means the sweep failed.
    range_flags: list[dict] = []
    range_flags_total: int | None = 0


class ExcelImportSummary(ImportSummary):
    """/api/io/import/excel: the summary, and what the reader could not read or assumed (an ImportReport)."""

    report: dict
    #: the storage units' empty cells that were filled, in sentences (also in the report's warnings)
    notes: list[str] = []


class CsvImportSummary(ImportSummary):
    """/api/io/import/csv: the summary, and the storage units' empty cells that were filled, in sentences."""

    notes: list[str] = []


class MatpowerImportSummary(ImportSummary):
    """/api/io/import/matpower: the summary, and what the reader assumed, in sentences for the user."""

    notes: list[str] = []
    #: Branches that the case gives no limit (rateA 0); the reader assumed a rating that never limits them.
    assumed_ratings: int = 0


class ImportFolderRequest(BaseModel):
    """
    A folder the desktop user points at, to import pre-desktop projects from.

    `apply` defaults to False: the destructive version of this is one click on
    a path somebody typed, and `legacy_import.import_all` already offers a
    faithful dry run. The UI previews first and asks.
    """

    path: str
    apply: bool = False


class ProjectSettings(BaseModel):
    """
    The per-project settings table of `metadata.json` (`settings`), read by
    `services/project_settings.py`. Every field has a default so a pre-M2
    metadata file (no `settings` key) is the default, not an error.
    """

    # Plan M2: when on, a bus drag, a route edit or an import rewrites the
    # length of the affected Lines and Links from the map geometry (the route
    # when one exists, else the chord) and offers the impedance rescale.
    derive_lengths_from_geometry: bool = False
    # AS-AUTONOMY-1 (owner decision AS10-AUTONOMY-2): the intent-A backup
    # autonomy, in hours, the intent comparison starts from. Same default and
    # bound as `DesignIntentSpec.backup_autonomy_h`.
    backup_autonomy_h: float = Field(default=BACKUP_AUTONOMY_DEFAULT_H, gt=0, le=BACKUP_AUTONOMY_MAX_H,
                                     allow_inf_nan=False)
    # AS-17 (owner decision FILL-10-2): the point-of-connection X/R the network
    # operator gives; None = not entered (the grid-readiness scorecard assumes one).
    poc_xr: float | None = Field(default=None, gt=0, le=POC_XR_MAX, allow_inf_nan=False)


class UpdateProjectSettingsRequest(BaseModel):
    """
    Body for PATCH /api/projects/{name}/settings. Partial, like the scenario
    PATCH: only the keys present are written, read via `exclude_unset`.
    """

    # Unknown keys are refused, so a misspelled setting is a 422 rather than a
    # 200 that changed nothing.
    model_config = ConfigDict(extra="forbid")

    derive_lengths_from_geometry: StrictBool | None = None
    # Finite, > 0 and bounded; a bool or a string is refused. null = default.
    backup_autonomy_h: Annotated[
        float, Field(strict=True, gt=0, le=BACKUP_AUTONOMY_MAX_H, allow_inf_nan=False)
    ] | None = None
    # Finite, > 0 and at most 100; a bool or a string is refused. null = none entered.
    poc_xr: Annotated[
        float, Field(strict=True, gt=0, le=POC_XR_MAX, allow_inf_nan=False)
    ] | None = None


class ProjectInfo(BaseModel):
    name: str
    # Stable project identifier. Populated with the DB-registry UUID (as a
    # string) when multi-user auth is enabled; None in legacy single-user
    # mode, where projects are identified by their (unique) on-disk name.
    id: str | None = None
    created_at: str
    has_solver_config: bool
    bus_count: int
    snapshot_count: int
    objective: float | None = None
    #: A finished Guided (Energy Hub) study was saved with the project
    #: (``metadata.json`` ``eh_study_done``; issue 23). False for a project
    #: saved before it was recorded, until its next save.
    study_finished: bool = False
    # True when the project dir contains an orphaned `*.tmp` sibling — left
    # behind by `_atomic_write_with` if the process was killed mid-save.
    # The main `network.nc` is still the previous good version (atomic rename
    # only happens at the end), but the user should investigate the orphan to
    # decide whether to commit or discard the partial write. Surfaced in the
    # crash-recovery banner on the next app open.
    has_orphan_tmp: bool = False
    # The registry row exists but its files do not. Specific to the LOCAL app:
    # D13 puts projects in `~/Documents/PyPSA GUI/Projects/<name>/` so a human
    # can navigate them, which means deleting one in Finder is the designed
    # workflow meeting its obvious consequence — not misuse, and impossible in
    # the web deployment where nobody has the disk.
    #
    # Without this the stub branch reports `bus_count: 0`, which is exactly
    # what a real empty project reports, so the list shows an ordinary entry
    # that 404s when opened. Reported rather than hidden (the user still needs
    # a handle to delete the row) or purged (a project on an unmounted share
    # would be destroyed).
    missing: bool = False
    # The project's own files gave no usable details (counts, date, settings): the row
    # stands with what the registry holds, and the list says so.
    details_unreadable: bool = False
    # The caller's access: "edit" or "view" (project-viewer-role 01), from
    # `project_acl.project_role`. None where the route does not report it.
    my_access: str | None = None
    # Whether the caller may change membership, and who owns the project: the
    # Share button and the viewer's "ask <owner>" line (project-viewer-role 05).
    can_manage_members: bool | None = None
    owner_email: str | None = None
    # Name of the parent project (None = root scenario, not a child).
    # A non-null value means this project is a scenario branched off another.
    # The frontend reconstructs the scenario tree by walking these pointers.
    # NB: a project rename would break the link — the rename path (when
    # introduced) must cascade-update children's `parent_project` to keep
    # the tree consistent.
    parent_project: str | None = None
    # Free-form one-line label describing the scenario's purpose. Only
    # populated for scenarios (set at creation); root projects leave it None.
    scenario_description: str | None = None
    # Scenario category: 'baseline' | 'scenario' | 'stress' | 'sensitivity', or None when the
    # project has never been categorised. Was a `[type]` prefix on the
    # description until migration 0004; see `Project.scenario_type`.
    scenario_type: str | None = None
    # What KIND of study this project is — 'capacity_expansion' (the existing
    # flow), 'planning_dynamics' (gridspine), 'connection' (later). NULL means
    # capacity_expansion, exactly as `Project.project_kind` stores it (migration
    # 0006): the DTO carries the raw column and the client resolves the default,
    # so an old row and a row that chose the default look the same, as they are.
    project_kind: str | None = None
    # A decision study's option or tornado fork (plan F1-F, F3; review v2
    # [S11]): its metadata names the study and the base, AND its database
    # parent is that base — the rule of `services/study/forks.py::
    # is_study_owned`, so a copy of the keys elsewhere is not marked.
    # `owner_study_name` is None when the study record is gone (the startup
    # sweep removes such a fork). Set on every registry row (`_project_info_db`).
    study_owned: bool = False
    owner_study_id: str | None = None
    owner_study_name: str | None = None
    # A scenario-bundle fork (DC chain 31): listed as a child scenario of its
    # base, marked with its bundle, by `forks.is_bundle_owned`'s rule.
    bundle_owned: bool = False
    owner_bundle_id: str | None = None
    # Per-project settings from `metadata.json` (plan M2). Defaults when the
    # project has never been saved or its metadata predates the table.
    settings: ProjectSettings = Field(default_factory=ProjectSettings)

    @field_validator("parent_project", "scenario_description", "scenario_type", "project_kind", mode="before")
    @classmethod
    def _empty_str_is_none(cls, v):
        # Coerce empty / whitespace-only strings to None so downstream
        # `if proj.parent_project:` vs `if proj.parent_project is not None:`
        # converge — a scenario is identified by a non-None parent, never
        # by an empty string. Defends against future endpoints that POST
        # an empty body field instead of omitting it.
        if isinstance(v, str) and not v.strip():
            return None
        return v


class CreateScenarioRequest(BaseModel):
    """
    Body for POST /api/projects/{base}/scenarios.

    `name` is the new scenario's project name (a sibling on disk to the
    base; not a sub-folder). `description` is optional, capped at 500 chars
    to keep metadata.json small.

    `scenario_type` is the category. It used to arrive INSIDE `description`
    as a `[type]` prefix; that encoding is retired, and a description still
    carrying one is rejected rather than silently stored (see
    `_reject_legacy_tag`) — accepting both would let the two channels
    disagree about the same project.
    """

    name: str = Field(..., min_length=1, max_length=64)
    description: str | None = Field(None, max_length=500)
    scenario_type: str | None = Field(None, max_length=32)


class UpdateScenarioRequest(BaseModel):
    """
    Body for PATCH /api/projects/{name}/scenario.

    Both fields are optional and only APPLIED when present, so a caller
    changing the category cannot blank the description as a side effect — the
    partial-PUT trap this codebase has hit repeatedly. `null` is a real value
    here (it clears the field); omitting the key leaves it alone. That
    distinction needs `model_fields_set`, which is why the route reads
    `model_dump(exclude_unset=True)` rather than the attributes.
    """

    description: str | None = Field(None, max_length=500)
    scenario_type: str | None = Field(None, max_length=32)


class RenameProjectRequest(BaseModel):
    """
    Body for POST /api/projects/{name}/rename. ``new_name`` is validated
    against the same character / length rules as project creation — the
    server's ``_safe_project_dir`` rejects path-traversal characters and
    enforces the [letters, digits, _, -, ., space] charset.
    """

    new_name: str = Field(..., min_length=1, max_length=64)


class CompareStudy(BaseModel):
    """The headline of a project's saved, finished Guided (Energy Hub) study,
    as Compare shows it side by side (issue 23). Read from the study's report
    (``ReferenceDesignReport``)."""

    #: ``current`` when the study ran on the network as saved; ``out_of_date``
    #: when the network was edited after it ran, or that cannot be told.
    state: Literal["current", "out_of_date"]
    #: EUR, excluding the cost of shed load; ``period_basis`` says per year
    #: (``single_period``) or a multi-period NPV.
    cost_at_target_eur: float | None = None
    #: Why the study has no cost, in words; None when it has one.
    cost_reason: str | None = None
    #: The cost is withheld: an older rule worked it out.
    cost_out_of_date: bool = False
    period_basis: str | None = None
    #: Unserved energy reached and allowed, ‱ of demand.
    achieved_ens_permyriad: float | None = None
    ens_cap_permyriad: float | None = None
    #: Expected loss of load, h per year (Monte Carlo).
    mc_lole_h: float | None = None
    #: How that figure counts the batteries after a failure (BATTERY-RELIEF-2); empty without a battery.
    battery_notes: list[str] = Field(default_factory=list)
    #: True on a pass verdict, False on any other, None when no goal was set.
    certified: bool | None = None
    #: Why a pass is not shown (``certified`` False, not a fail): the project's
    #: critical bus carries less than its IT load (E6-04).
    critical_load_note: str | None = None
    #: ``pass``, ``fail`` or ``inconclusive`` (not decided), None when no goal was set.
    verdict: str | None = None
    #: E4-11: the period of a staged plan the verdict comes from; ``mc_lole_h``
    #: is then that period's, not the average.
    worst_period: str | None = None
    #: A period of the stored study cannot be read: no hours and no verdict.
    periods_unreadable: bool = False


class CompareState(BaseModel):
    """
    Compact snapshot of a non-active project's state, suitable for
    side-by-side scenario comparison. Built by GET /api/projects/{name}/compare-state
    by loading the project's network.nc into a transient pypsa.Network,
    computing aggregates, then discarding it. The active singleton is NOT
    touched — the user can compare scenarios without losing in-memory state.
    """

    name: str
    bus_count: int
    generator_count: int
    line_count: int
    load_count: int
    link_count: int
    storage_unit_count: int
    store_count: int
    snapshot_count: int
    # ISO timestamps of the first and last snapshot, if any. MultiIndex
    # (multi-investment-period) networks expose the level-1 (timestep)
    # datetime here; investment periods themselves are out of scope for this
    # quick-compare view.
    snapshot_start: str | None = None
    snapshot_end: str | None = None
    # Generator capacity (MW) summed per carrier — pre-optimisation `p_nom`,
    # the installed value the user typed in. ALWAYS populated.
    installed_capacity_by_carrier: dict[str, float] = Field(default_factory=dict)
    # Optimised `p_nom_opt` per carrier (MW). Only populated when the project
    # has a fresh solve on disk; None for unsolved / stale networks. Frontend
    # should render this when present and fall back to `installed_*` otherwise.
    optimised_capacity_by_carrier: dict[str, float] | None = None
    # Storage-unit capacity (MW), keyed by carrier.
    storage_capacity_by_carrier: dict[str, float] = Field(default_factory=dict)
    # Store ENERGY capacity (MWh), keyed by carrier. Different units from
    # storage (which is power) — naming is intentional.
    store_capacity_by_carrier: dict[str, float] = Field(default_factory=dict)
    # Peak instantaneous demand across all loads, MW. Computed from
    # `loads_t.p_set` when present (typical post-import) and falls back to
    # static `loads.p_set` otherwise.
    peak_demand_mw: float = 0.0
    # Annual delivered energy across all loads, MWh. Time-weighted by
    # `snapshot_weightings.objective` so multi-year or representative-week
    # networks return a meaningful total. Fallback for static-only loads:
    # `Σ|p_set| × snapshot_count`.
    total_energy_mwh: float = 0.0
    # Solver lifecycle. Objective + solve_time come from metadata (last save);
    # dispatch_status is computed fresh against the loaded network using the
    # same classifier the active /results gate uses, so a "fresh"/"stale"/"none"
    # reading is consistent across both views.
    objective: float | None = None
    solve_time: float | None = None
    dispatch_status: str = "none"
    # Why a saved project reads as not solved although it has results on disk.
    unsolved_reason: str | None = None
    # Scenario-tree fields piped through unmodified for the compare view.
    parent_project: str | None = None
    scenario_description: str | None = None
    scenario_type: str | None = None
    created_at: str | None = None
    last_saved: str | None = None
    # The saved Guided (Energy Hub) study's headline, or None when the
    # project has no finished study (issue 23).
    eh_study: CompareStudy | None = None


# ── Results-Summary types (Compare Scenarios v2) ─────────────────────────────
# Per-tab payload built by GET /api/projects/{name}/results-summary. The same
# transient-network pattern as /compare-state — netcdf is loaded, aggregates
# computed, network discarded. The active singleton is never touched.

class CarrierPeriodValue(BaseModel):
    """
    A scalar metric with both an aggregated value and a per-period
    breakdown. For flat (single-period) networks, ``by_period`` is empty and
    only ``total`` carries the metric. For multi-period networks ``total`` is
    the weighted sum across periods and ``by_period`` keys are period years as
    strings (e.g. ``{"2026": ..., "2027": ...}``).
    """

    total: float = 0.0
    by_period: dict[str, float] = Field(default_factory=dict)


class CapacityComparison(BaseModel):
    """
    Capacity-expansion view: installed + built capacity per carrier, plus
    the annuitised CAPEX of new builds, both broken down per investment period
    so the user can see the chronological investment plan side-by-side.
    """

    # False means this block resolved nothing and every figure below is a
    # default zero, not a measurement — see ADR-0001. True guarantees the
    # figures were computed from a solved network.
    available: bool = False
    # Optimised p_nom_opt by carrier (MW). `by_period[P]` is the capacity IN
    # SERVICE during period P, not a per-period increment: pre-existing
    # (brownfield) capacity is replicated into EVERY period's bucket by
    # `_bucket_replicate_per_period` (routers/compare.py) — without that
    # replication, switching the Compare View's period selector from "All"
    # to a single period would make in-service brownfield capacity vanish
    # from the bar — plus, for that period only, any new capacity/vintage
    # whose build_year equals P (each build-year increment lands in its own
    # period's bucket, not carried forward into later periods). Because
    # `total` counts brownfield once but every period's bucket counts it
    # again, `sum(by_period.values())` is NOT equal to `total` and must
    # never be treated as a per-period breakdown that sums to it — see
    # `compare_support.py`'s KIND registry, which classifies this field STOCK
    # for exactly that reason.
    capacity_mw_by_carrier: dict[str, CarrierPeriodValue] = Field(default_factory=dict)
    # TOTAL annuitised CAPEX in M€ (existing fleet + new build), per carrier.
    # Computed as ``Σ p_nom_opt × annuitised_capital_cost × ipw.years[P]`` per
    # period — matches the live ``/results/cost_breakdown`` per-carrier numbers
    # so users can reconcile the compare view with what they see in the
    # Results panel. When an asset has only ``overnight_cost`` set, the
    # annuitised value is recovered via
    # ``overnight_cost × annuity(discount_rate, lifetime)`` — same fallback
    # path the LP uses internally.
    capex_meur_by_carrier: dict[str, CarrierPeriodValue] = Field(default_factory=dict)
    # New (incremental-only) CAPEX in M€ — only the ``max(0, p_nom_opt − p_nom)``
    # delta. Useful for "what additional investment did this scenario commit?"
    # but can be misleadingly small when an expensive existing fleet wasn't
    # extended. The TOTAL field above is the headline; this one is the
    # secondary view.
    new_capex_meur_by_carrier: dict[str, CarrierPeriodValue] = Field(default_factory=dict)
    # New (incremental-only) CAPACITY in MW — ``max(0, p_nom_opt − p_nom)`` per
    # asset, summed per carrier. Mirrors `new_capex_meur_by_carrier` but for
    # capacity rather than cost. Without this, the Compare View's
    # `capacity_mw_by_carrier` row for a fixed-capacity asset (heat-dump 500 MW
    # in both scenarios) reads as "both scenarios BUILT 500 MW of heat-dump"
    # when it's actually brownfield never expanded. Surfaces the "built" delta
    # separately so users can distinguish inherited fleet from new investment.
    # GENERATORS ONLY — storage / link builds live in their own maps below.
    # Mixing them here was a bug: the Compare View pairs this map (built) with
    # `optimised_capacity_by_carrier` (generators-only total), so a storage or
    # link carrier showed total=0 but built>0 (e.g. battery 0 MW total / 427 MW
    # built). Keeping each component class in its own map makes every table
    # internally consistent (total ≥ built per carrier).
    new_capacity_mw_by_carrier: dict[str, CarrierPeriodValue] = Field(default_factory=dict)
    # Storage power capacity (MW) per carrier — separate accounting from
    # generators because the unit semantics differ (storage_units has p_nom
    # AND max_hours, generators only p_nom).
    storage_mw_by_carrier: dict[str, CarrierPeriodValue] = Field(default_factory=dict)
    # Storage energy capacity (MWh): p_nom_opt × max_hours summed per carrier.
    storage_mwh_by_carrier: dict[str, CarrierPeriodValue] = Field(default_factory=dict)
    # New (built) storage capacity — MW and MWh increments, storage_units +
    # stores. Lets the Storage table show "built" columns consistent with the
    # generator table, instead of folding storage builds into the generator
    # map.
    new_storage_mw_by_carrier: dict[str, CarrierPeriodValue] = Field(default_factory=dict)
    new_storage_mwh_by_carrier: dict[str, CarrierPeriodValue] = Field(default_factory=dict)
    # Link power capacity (MW) per carrier — heat-pumps, electrolyzers,
    # datacenters, P2X converters. Total (brownfield + built) and built-only,
    # so the Compare View can render a dedicated Links table without polluting
    # the generator capacity table.
    link_capacity_mw_by_carrier: dict[str, CarrierPeriodValue] = Field(default_factory=dict)
    new_link_capacity_mw_by_carrier: dict[str, CarrierPeriodValue] = Field(default_factory=dict)


class DispatchComparison(BaseModel):
    """
    Dispatch view: energy by carrier (GWh) and operational expenditure
    (M€). Operational expenditure includes the variable OPEX (marginal_cost ×
    dispatch) — matches what /results/cost_breakdown reports as OPEX(mc).
    """

    # False means this block resolved nothing and every figure below is a
    # default zero, not a measurement — see ADR-0001. True guarantees the
    # figures were computed from a solved network.
    available: bool = False
    # GWh dispatched per carrier (Σ p × snapshot_weight × period_weight, /1000).
    dispatch_gwh_by_carrier: dict[str, CarrierPeriodValue] = Field(default_factory=dict)
    # OPEX in M€ — Σ marginal_cost × p × snapshot_weight × period_weight, /1e6.
    opex_meur: CarrierPeriodValue = Field(default_factory=CarrierPeriodValue)
    # Total system load (GWh) — useful as a denominator for energy-mix shares
    # and as a sanity check that two scenarios serve the same demand.
    total_load_gwh: CarrierPeriodValue = Field(default_factory=CarrierPeriodValue)
    # Equivalent full-cycles per storage carrier (fleet-level): a "cycle"
    # is one full charge + discharge of total energy capacity. Computed as
    # ``Σ |p| × weight / (2 × Σ p_nom_opt × max_hours)`` across all units
    # in the carrier — the standard metric for "how hard is the battery
    # fleet working?" Per-period values divide by years × ipw to give
    # cycles-per-year so two scenarios with different horizon lengths
    # are still directly comparable.
    storage_cycles_by_carrier: dict[str, CarrierPeriodValue] = Field(default_factory=dict)


class LineLoadingEntry(BaseModel):
    """
    Per-line / per-transformer / per-link loading row for the Comparison view.

    For passive branches (lines, transformers) loading = ``|p0| / s_nom_opt``;
    for Links it's ``|p0| / p_nom_opt`` — both expressed as a fraction
    (0.0 = idle, 1.0 = at capacity). The three time-aggregated metrics
    each carry a per-period breakdown — same shape as everywhere else in
    the comparison schema.

    Sector-coupling networks (heat pumps, electrolysers, H2 pipelines, P2X)
    rely on Links to move energy across carriers — without them this tab
    showed only the electrical-corridor view. ``is_link=True`` + ``carrier``
    lets the frontend distinguish them visually and group by carrier.
    """

    name: str
    s_nom_opt: float = 0.0                                  # MW, post-solve
    is_transformer: bool = False
    is_link: bool = False
    carrier: str | None = None                              # populated for Links; None for passive branches
    peak_loading: CarrierPeriodValue = Field(default_factory=CarrierPeriodValue)  # max over snapshots
    mean_loading: CarrierPeriodValue = Field(default_factory=CarrierPeriodValue)  # snapshot-weighted mean
    # Hours where loading ≥ 0.99 — proxy for "binding N-0 thermal limit".
    # Already snapshot-weight × period-year multiplied so a representative-
    # week network reports the equivalent annual hour count.
    # None: not evaluated because the importer assumed this rating (below). A 0 would
    # read as "never binding", a pass on a rating the file never stated.
    binding_hours: CarrierPeriodValue | None = Field(default_factory=CarrierPeriodValue)
    # The importer assumed this rating (s_nom_source/p_nom_source == "assumed"):
    # loading stays, binding hours are not evaluated against it (psse-import 06).
    rating_assumed: bool = False


class LoadingComparison(BaseModel):
    """
    Line and transformer loading view. Both branch types are bundled into
    one list because the user typically wants to see all corridor elements
    ranked together — `is_transformer` lets the frontend differentiate
    visually (e.g. a small icon next to the name).
    """

    # False means this block resolved nothing and every figure below is a
    # default zero, not a measurement — see ADR-0001. True guarantees the
    # figures were computed from a solved network.
    available: bool = False
    # Ordered by peak loading (descending) on the SCENARIO-WIDE aggregate so
    # the worst-loaded branches surface first. Frontend renders top-N.
    lines: list[LineLoadingEntry] = Field(default_factory=list)
    # Branches whose rating is assumed; left out of the binding-hours figures.
    assumed_rating_count: int = 0


class CarrierPriceStats(BaseModel):
    """
    Per-bus-carrier weighted price statistics. Sector-coupled networks
    have very different price regimes by carrier (electrical, H2, heat,
    gas); this lets the Compare View surface "are H2 buses cheaper in
    scenario A vs B" alongside the system-wide duration curve.
    """

    bus_count: int = 0
    mean_price: CarrierPeriodValue = Field(default_factory=CarrierPeriodValue)
    median_price: CarrierPeriodValue = Field(default_factory=CarrierPeriodValue)
    p90_price: CarrierPeriodValue = Field(default_factory=CarrierPeriodValue)


class PricesComparison(BaseModel):
    """
    Marginal-price view: a duration curve (sorted-desc prices) for plot
    overlay, plus per-period mean / median / p90 statistics for the table.

    Duration-curve sampling: we extract `n.buses_t.marginal_price`, flatten
    across (bus, snapshot), sort descending, and sample at 101 percentile
    points (0, 1, …, 100 %). That gives a smooth comparable curve at
    constant payload size regardless of network/snapshot count.

    For multi-period horizons the curve is weighted by snapshot_weightings ×
    investment_period_weightings.years so periods with longer durations
    correctly contribute more density to the curve.
    """

    # False means this block resolved nothing and every figure below is a
    # default zero, not a measurement — see ADR-0001. True guarantees the
    # figures were computed from a solved network.
    available: bool = False
    # Why `available` is False when a reason is known: "mip_duals_not_marginal"
    # on an integer (MIP) solve, whose 0.0 bus prices are not prices
    # (assistant-assurance 17).
    unavailable_reason: str | None = None
    # Sampled duration curve. Index 0 = highest price (0th percentile), index
    # 100 = lowest. Empty for unsolved networks.
    duration_curve: list[float] = Field(default_factory=list)
    # Per-period aggregate statistics (€/MWh).
    mean_price: CarrierPeriodValue = Field(default_factory=CarrierPeriodValue)
    median_price: CarrierPeriodValue = Field(default_factory=CarrierPeriodValue)
    p90_price: CarrierPeriodValue = Field(default_factory=CarrierPeriodValue)
    # Extreme tail markers — useful when the duration curve's first point is
    # a single-bus-snapshot scarcity spike (LP dual at a binding constraint
    # like a small fully-utilised line). Without these the user sees the
    # spike on the chart with no context; the Compare View can now show
    # "max: €X / min: €Y" tooltips alongside the curve and clip the y-axis
    # to avoid log-like distortion when one outlier dominates the scale.
    max_price: float = 0.0
    min_price: float = 0.0
    # Convenience scalar for the chart axis label / sanity check.
    bus_count: int = 0
    # Per-bus-carrier weighted stats — buses grouped by their `carrier`
    # attribute. Lets the Compare View show that electrical buses have
    # high marginal prices while a downstream H2 bus is cheaper, etc.
    by_carrier_stats: dict[str, CarrierPriceStats] = Field(default_factory=dict)


class EmissionsComparison(BaseModel):
    """
    CO2 emissions view: total kilotons + per-emitter-carrier breakdown +
    intensity (kg/MWh of dispatched energy) per period.

    ``intensity_kg_per_mwh`` divides total CO2 emissions by total system
    dispatch (all carriers, including zero-CO2 renewables) so it reflects
    the carbon-content-per-delivered-MWh of the whole portfolio — a single
    headline number to compare scenarios beyond raw kt.
    """

    # False means this block resolved nothing and every figure below is a
    # default zero, not a measurement — see ADR-0001. True guarantees the
    # figures were computed from a solved network.
    available: bool = False
    total_kt: CarrierPeriodValue = Field(default_factory=CarrierPeriodValue)
    by_carrier_kt: dict[str, CarrierPeriodValue] = Field(default_factory=dict)
    intensity_kg_per_mwh: CarrierPeriodValue = Field(default_factory=CarrierPeriodValue)
    #: Set while a fuel unit states no efficiency, so the figures are too low (E5-34).
    efficiency_note: str | None = None


class CarrierEconomics(BaseModel):
    """
    Per-carrier economic roll-up. Revenue + total OPEX + per-cost-type
    breakdown + annuitised CAPEX + LCOE, each broken down per period.

    LCOE is recomputed from the underlying components rather than carried
    as raw input, so the frontend doesn't have to do its own algebra and
    the per-period value uses that period's costs and dispatch.

    `opex_meur` is the headline TOTAL — sum of gen_cost + charge_cost +
    curtailment_cost + lost_load_cost. The individual breakdown fields
    let the user see WHAT they paid for, per carrier (e.g. heat carrier:
    €X gen_cost + €Y curtailment_cost + €Z lost_load_cost). All values
    are in M€.
    """

    revenue_meur: CarrierPeriodValue | None = Field(default_factory=CarrierPeriodValue)
    # Headline total OPEX = gen + charge + curtailment + lost_load.
    opex_meur: CarrierPeriodValue | None = Field(default_factory=CarrierPeriodValue)
    # Marginal-cost OPEX from generators on this carrier (Σ p × mc × w).
    # NOT storage charge cost (that's split out into storage_charge_cost_meur).
    gen_cost_meur: CarrierPeriodValue = Field(default_factory=CarrierPeriodValue)
    # Net cost the storage units paid for charging — Σ |charge| × bus_price × w.
    # Can be NEGATIVE when bus prices are negative during charging hours
    # (e.g. solar-curtailment-driven negative AC prices).
    storage_charge_cost_meur: CarrierPeriodValue | None = Field(default_factory=CarrierPeriodValue)
    # Renewable curtailment penalty Σ over carrier's generators of
    # (max_p_max_pu × p_nom_opt − dispatch) × curtailment_cost × weights.
    curtailment_cost_meur: CarrierPeriodValue = Field(default_factory=CarrierPeriodValue)
    # Lost-load cost = Σ over carrier's load-bearing buses of VOLL slack
    # dispatch × VOLL × weights.
    lost_load_cost_meur: CarrierPeriodValue = Field(default_factory=CarrierPeriodValue)
    capex_meur: CarrierPeriodValue = Field(default_factory=CarrierPeriodValue)
    # Battery cells' wear the sizing charged by use: in the LCOE, in neither opex nor capex (not a payment).
    wear_cost_meur: CarrierPeriodValue = Field(default_factory=CarrierPeriodValue)
    dispatch_gwh: CarrierPeriodValue = Field(default_factory=CarrierPeriodValue)
    lcoe_eur_per_mwh: CarrierPeriodValue | None = Field(default_factory=CarrierPeriodValue)
    # Grid-to-process shortfall (ticket 04): Σ shortfall-generator dispatch × its lost-production value × w. Lost
    # revenue, NOT part of opex_meur, booked under the product bus's carrier. None where the carrier has no
    # shortfall generator, or (with lost_production_flag "lost_production_value_missing") where one has no value
    # (ADR-0001). The flag reads "role_from_name" when a slack was recognised by its `__lost_` name only.
    lost_production_meur: CarrierPeriodValue | None = None
    lost_production_flag: str | None = None


class AssetLCOHEntry(BaseModel):
    """
    Per-Link levelised-cost view for the Economics comparison tab.

    For each extendable Link with non-zero dispatch (electrolysers,
    heat pumps, P2X, H2 pipelines), computes the levelised cost of its
    primary output. Output = ``|p0| × efficiency`` in MWh of the
    bus1-side carrier (H2 for electrolysers, heat for heat pumps, etc.).
    Cost = annuitised CAPEX (horizon) + OPEX + input cost at each input
    port's marginal price (bus0, and any port above bus1 that withdraws,
    e.g. a process unit's feed). LCOH unit = €/MWh of the Link's bus1
    output regardless of carrier label; `output_value_meur` values every
    output port at its product value and never enters the LCOH.

    Per-period breakdowns scale by ``investment_period_weightings.years``
    so multi-period horizons stay year-consistent — matches the rest of
    the Compare View.
    """

    name: str
    carrier: str | None = None
    p_nom_opt: float = 0.0
    capex_meur: CarrierPeriodValue = Field(default_factory=CarrierPeriodValue)
    opex_meur: CarrierPeriodValue = Field(default_factory=CarrierPeriodValue)
    input_cost_meur: CarrierPeriodValue = Field(default_factory=CarrierPeriodValue)
    output_gwh: CarrierPeriodValue = Field(default_factory=CarrierPeriodValue)
    lcoh_eur_per_mwh: CarrierPeriodValue = Field(default_factory=CarrierPeriodValue)
    # Ticket 04: every output port's product (bus1 and any port above it that injects) at its bus's
    # `product_value`, on the cost weighting. Never part of the LCOH. None with output_value_flag
    # "product_value_missing" when any output carrying flow has no value (ADR-0001).
    output_value_meur: CarrierPeriodValue | None = None
    output_value_flag: str | None = None


class EconomicsComparison(BaseModel):
    """Per-asset-group economic summary used by the Economics comparison tab."""

    # False means this block resolved nothing and every figure below is a
    # default zero, not a measurement — see ADR-0001. True guarantees the
    # figures were computed from a solved network.
    available: bool = False
    by_carrier: dict[str, CarrierEconomics] = Field(default_factory=dict)
    # Per-Link levelised-cost rows (one per extendable Link with non-trivial
    # dispatch). Lets users compare H2 plant economics across scenarios.
    # Carrier aggregation in `by_carrier` answers "what does the H2 fleet
    # cost on average?"; this list answers "which individual electrolyser
    # is most/least competitive in scenario A vs B?".
    per_asset_lcoh: list[AssetLCOHEntry] = Field(default_factory=list)
    # "mip_duals_not_marginal" on an integer (MIP) solve: every figure priced at the bus duals is None
    # (revenue, storage charge cost, the opex and LCOE that hold a charge cost) and per_asset_lcoh is
    # empty (assistant-assurance 17). Left out of the JSON when None, so an LP serialises as before.
    unavailable_reason: str | None = Field(default=None, exclude_if=lambda v: v is None)


class CurtailmentComparison(BaseModel):
    """
    Per-carrier renewable curtailment view.

    Curtailment is the energy that COULD have been dispatched (``p_max_pu ×
    p_nom_opt``) but wasn't (clipped to ≥ 0 to ignore negative-headroom artefacts
    from solver tolerances). Reported in GWh and as a percentage of the
    max-available envelope so the user can see both absolute waste AND relative
    inefficiency. Only generators with a time-varying ``p_max_pu`` profile
    contribute — thermal units with a flat ``p_max_pu=1`` would otherwise
    inflate the result with "unused dispatchable capacity," which is a
    different concept.
    """

    # True means this block's figures are REAL, including when the real
    # figure is a structural zero: a solved network with no Generator at all,
    # or with generators but none carrying a time-varying `p_max_pu` (e.g.
    # all-thermal), has genuinely zero curtailment — that is the answer, not
    # an absence, so those early returns set `available=True` too. False
    # means nothing was resolved (no solve, or the dispatch/p_max_pu tables
    # are missing) and every figure below is a default zero, not a
    # measurement — see ADR-0001.
    available: bool = False
    # True means SOME generator's figure could not be computed while others
    # succeeded, so every number below is a real measurement that UNDERSTATES
    # the true total. `available` cannot carry this: a real measurement IS
    # present, so `available` is correctly True and a consumer checking only
    # that flag sees a complete answer. Total failure is still signalled by
    # `available=False` alone, where `partial` stays False because there is no
    # partial figure left to qualify. See ADR-0001.
    partial: bool = False
    total_gwh: CarrierPeriodValue = Field(default_factory=CarrierPeriodValue)
    by_carrier_gwh: dict[str, CarrierPeriodValue] = Field(default_factory=dict)
    # Curtailment rate per carrier (%). Equals ``curtailed / (curtailed +
    # dispatched)`` averaged over the period. Comparable across scenarios
    # regardless of fleet size — useful headline for "how badly is this
    # renewable squeezed in scenario A vs B?"
    rate_pct_by_carrier: dict[str, CarrierPeriodValue] = Field(default_factory=dict)
    # System-wide curtailment rate (%) = ``Σ curtailed / Σ (curtailed +
    # dispatched)`` across all renewable carriers. One scalar to compare
    # scenarios at a glance.
    system_rate_pct: CarrierPeriodValue = Field(default_factory=CarrierPeriodValue)


class LostLoadBus(BaseModel):
    """
    Per-bus lost-load aggregate: energy unserved and the associated
    VOLL cost. ``by_period`` keys mirror the project's investment periods.
    """

    bus: str
    energy_mwh: CarrierPeriodValue = Field(default_factory=CarrierPeriodValue)
    cost_meur: CarrierPeriodValue = Field(default_factory=CarrierPeriodValue)


class LostLoadByCarrier(BaseModel):
    """
    Per-bus-carrier lost-load roll-up. Sums per-bus shedding across
    buses sharing a carrier. Useful for "is the load-shedding concentrated
    on the electrical side or on heat/H2?" — the per-bus list answers the
    where, this answers the which-energy-type.
    """

    carrier: str
    bus_count: int = 0
    energy_mwh: CarrierPeriodValue = Field(default_factory=CarrierPeriodValue)
    cost_meur: CarrierPeriodValue = Field(default_factory=CarrierPeriodValue)


class LostLoadComparison(BaseModel):
    """
    Voluntary-load-loss / VOLL slack dispatch view.

    Populated only when the project's ``results_state.pkl`` carries a
    lost-load capture — i.e. the solver ran with ``voll > 0`` AND the LP
    shed at least one MW. ``available=False`` no longer implies a happy
    path on its own: within the ``has_solve=True`` path, most
    ``available=False`` returns mean the capture was never READ (missing
    pickle, an unpickle error, a malformed/empty capture) and the project's
    actual shedding is unknown; only one — a real zero after
    reindex/weighting — is a confirmed "no shedding" result. ``captured``
    (below) is what tells them apart. When ``available=True``,
    ``total_mwh.total`` is guaranteed > 0.
    """

    available: bool = False
    # Whether the lost-load capture was READ AT ALL, independent of what it
    # said. `available=False, captured=True` is a real measured zero — the
    # solver ran with voll > 0 and the LP shed nothing. `captured=False` means
    # we could not read the capture (no results_state.pkl, an unpickle error,
    # a mid-solve state) and therefore know nothing; the frontend must render
    # "unavailable" there, never 0.0. See ADR-0001.
    captured: bool = False
    # VOLL price the solver used (€/MWh). Recovered from
    # ``lost_load_cost_eur / lost_load_total_mwh`` so the frontend doesn't
    # divide-by-zero on the edge case.
    voll_eur_per_mwh: float = 0.0
    total_mwh: CarrierPeriodValue = Field(default_factory=CarrierPeriodValue)
    total_cost_meur: CarrierPeriodValue = Field(default_factory=CarrierPeriodValue)
    # Per-bus breakdown, sorted by horizon-wide energy (descending). Capped
    # to keep the payload bounded on networks with thousands of buses; the
    # frontend renders the top entries in a table.
    by_bus: list[LostLoadBus] = Field(default_factory=list)
    # Per-bus-carrier roll-up — sums shedding across buses sharing a carrier
    # (electrical / H2 / heat / gas etc.). Lets the Compare View answer
    # "is shedding concentrated on one carrier?" without scanning every bus.
    by_carrier: list[LostLoadByCarrier] = Field(default_factory=list)
    # Weighted loss-of-load hours over ELECTRICAL buses only (spec §5.1's
    # reported reliability number — see services/adequacy/metrics.shed_hours
    # for the definition and the threshold). Additive: older consumers
    # ignore it; None distinguishes "not computed" from a genuine 0.0.
    shed_hours: CarrierPeriodValue | None = None


class StorageUnitCycles(BaseModel):
    """
    Per-storage-unit cycling detail. ``cycles`` is throughput / (2 ×
    energy_capacity), the standard equivalent-full-cycle metric — the same
    convention used in DispatchComparison's fleet-level rollup.
    """

    name: str
    carrier: str
    p_nom_mw: float = 0.0          # post-solve p_nom_opt
    energy_mwh: float = 0.0        # p_nom_opt × max_hours
    throughput_mwh: CarrierPeriodValue = Field(default_factory=CarrierPeriodValue)
    cycles: CarrierPeriodValue = Field(default_factory=CarrierPeriodValue)


class StorageCyclingComparison(BaseModel):
    """
    Detailed storage-cycling view: per-asset breakdown plus the
    carrier-level rollup that previously lived in DispatchComparison.
    A standalone tab makes it easier to compare A/B for the storage
    fleet specifically, with one row per unit.
    """

    # True means this block's figures are REAL, including when the real
    # figure is a structural zero: a solved network with no StorageUnit at
    # all has genuinely zero cycling — that is the answer, not an absence, so
    # that early return sets `available=True` too. False means nothing was
    # resolved (no solve, or the storage dispatch table is missing) and
    # every figure below is a default zero, not a measurement — see
    # ADR-0001.
    available: bool = False
    cycles_by_carrier: dict[str, CarrierPeriodValue] = Field(default_factory=dict)
    by_unit: list[StorageUnitCycles] = Field(default_factory=list)


class ResultsSummary(BaseModel):
    """
    Full per-tab comparison payload for a non-active project. Each tab's
    data lives in its own optional field — frontend slices per tab. Built by
    GET /api/projects/{name}/results-summary. Future phases (curtailment,
    lost-load, storage-cycling) will fill in additional optional fields
    without breaking existing consumers.
    """

    project: str
    is_multi_period: bool = False
    # Sorted unique investment-period years. Empty for flat networks. Used by
    # the frontend to populate the period selector and to derive labels for
    # by_period keys (which are stringified ints).
    periods: list[int] = Field(default_factory=list)
    # True iff the loaded network has a fresh solve (dispatch_status == fresh).
    # The capacity/dispatch fields are always PRESENT (non-None) regardless,
    # but if has_solve is False both are EMPTY, not a fallback to installed
    # p_nom: `p_nom_opt` is a PyPSA output column that defaults to 0. before
    # a solve, so every asset is skipped by the p_nom_opt walk that populates
    # CapacityComparison, and its `available` flag mirrors has_solve for
    # exactly this reason — see CapacityComparison's field-level docstring.
    # The frontend uses this top-level flag to render a "scenario not
    # solved" badge instead of charts.
    has_solve: bool = False
    # Why a saved project reads as not solved although it has results on disk.
    unsolved_reason: str | None = None
    # True when the app now solves this project by a corrected rule that its
    # stored solve did not have (`services/solver/solve_rules.py`). Compare
    # says so above both sides: a plan from before a rule beside one from
    # after it would show the correction as a difference between the projects.
    solve_outdated: bool = False
    # What the stored solve says about the frequency cuts it rests on
    # (`services/solver/cut_origin.py`); None when they are this site's.
    frequency_cuts_note: str | None = None
    # Phase 1.
    capacity: CapacityComparison | None = None
    dispatch: DispatchComparison | None = None
    # Phase 2.
    loading: LoadingComparison | None = None
    prices: PricesComparison | None = None
    # Phase 3.
    emissions: EmissionsComparison | None = None
    economics: EconomicsComparison | None = None
    # Phase 4.
    curtailment: CurtailmentComparison | None = None
    lost_load: LostLoadComparison | None = None
    storage_cycling: StorageCyclingComparison | None = None
