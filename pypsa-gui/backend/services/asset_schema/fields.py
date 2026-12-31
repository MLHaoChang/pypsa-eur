"""
Field descriptors: what every asset face (the Expert card, the creation form, the table columns, the guided
ledger, the chat tool's attribute docs) renders for one component class.

One `FieldSpec` per field, in the spec's fixed group order (uniform asset parameterisation §3.2). The vocabulary
is the decision study's `LedgerRow` (`label`, `technical_name`, `help`, `unit`), so the guided ledger (S2) is a
projection of these descriptors, not a translation of them.

Units: `unit_storage` is what the column holds; `unit_display` is what a person reads; `display = stored × scale`
(§3.4: money per kW, rates in %). `derived` fields are written by `derive` (or by PyPSA from the parts) and are
shown read-only, never typed: investment is typed only as overnight parts (plan §10).

S1a/S1b cover Generator and StorageUnit; S1c adds Store, Load and Link (single-part classes on PyPSA's own
columns), then Line (one part priced per MVA and km, scaled by its length) and Transformer.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any

from models.process_unit import HARMONIC_SOURCES, RELIEF_CONTROLS, START_METHODS
from services.adequacy import assumed_ranges as _ranges
from services.asset_schema.schema import CLASS_ATTR, part_columns

GROUPS = ("identity", "size", "investment", "fom", "variable", "performance", "replacement", "provenance")

GROUP_LABELS = {
    "identity": "Identity",
    "size": "Size",
    "investment": "Investment",
    "fom": "Fixed O&M",
    "variable": "Variable cost",
    "performance": "Technical performance",
    "replacement": "Replacement",
    "provenance": "Provenance",
}

_KW = 1e-3      # EUR/MW -> EUR/kW, EUR/MWh -> EUR/kWh
_PCT = 100.0    # fraction -> %


@dataclass(frozen=True)
class FieldSpec:
    key: str                      # the column it reads and writes (the catalogue's model name)
    group: str
    label: str
    help: str
    unit_display: str = ""
    unit_storage: str = ""
    scale: float = 1.0            # display = stored × scale
    kind: str = "number"          # number | int | bool | enum | text | bus | carrier
    options: tuple[str, ...] = ()
    required: bool = False
    derived: bool = False         # written by derive / the solver; read-only
    reveal_when: dict[str, Any] | None = field(default=None, hash=False)
    part: str | None = None       # the investment part it belongs to (composite classes)
    blank: str = "keep"           # what an emptied input saves: clear (null) | zero | empty ("") | keep (current)
    # Parameter catalogue (spec expert-catalogue §3.2). Empty means "the catalogue's
    # overlay or rule decides" (services/asset_schema/entries.py); a value set here wins.
    depth: str = ""               # essentials | basic | advanced | detail; essentials is the Guided set
    id: str = ""                  # explicit entry id; default <scope>.<slug(plain_name)>, pinned by catalogue.ids.txt
    plain_name: str = ""
    short_help: str = ""
    aliases: tuple[str, ...] = ()
    options_plain: tuple[str, ...] = ()   # display names, parallel to `options`; the stored value stays the raw option
    related: tuple[str, ...] = ()
    former_ids: tuple[str, ...] = ()

    @property
    def key_param(self) -> bool:
        """The guided face lists it (S1); kept until slice 03 moves every reader to `depth`."""
        return self.depth == "essentials"

    @property
    def technical_name(self) -> str:
        return self.key

    def as_dict(self) -> dict[str, Any]:
        """The `asset_schema/{component}` row, unchanged by the catalogue (pinned byte for byte)."""
        d: dict[str, Any] = {
            "key": self.key, "group": self.group, "label": self.label, "help": self.help,
            "unit_display": self.unit_display, "unit_storage": self.unit_storage, "scale": self.scale,
            "kind": self.kind, "options": list(self.options), "required": self.required,
            "key_param": self.key_param, "derived": self.derived, "reveal_when": None,
            "part": self.part, "blank": self.blank,
        }
        if self.reveal_when:
            # A rule naming several values is a tuple here and a list on the wire.
            d["reveal_when"] = {k: list(v) if isinstance(v, tuple) else v for k, v in self.reveal_when.items()}
        else:
            d["reveal_when"] = self.reveal_when      # None or {} exactly as stored (byte pin)
        d["technical_name"] = self.key
        return d


def _money_per_mw(key: str, group: str, label: str, help: str, **kw) -> FieldSpec:
    return FieldSpec(key, group, label, help, "EUR/kW", "EUR/MW", _KW, **kw)


def _money_per_mw_yr(key: str, group: str, label: str, help: str, **kw) -> FieldSpec:
    return FieldSpec(key, group, label, help, "EUR/kW/yr", "EUR/MW/yr", _KW, **kw)


def _share(key: str, group: str, label: str, help: str, **kw) -> FieldSpec:
    return FieldSpec(key, group, label, help, "%", "fraction", _PCT, **kw)


_EXT = {"p_nom_extendable": True}
_UC = {"committable": True}

# ── shared rows ───────────────────────────────────────────────────────────────

def _identity(what: str, bus_help: str, carrier_help: str) -> tuple[FieldSpec, ...]:
    return (
        FieldSpec("name", "identity", "Name", f"Unique {what} identifier. Time-series profiles are matched to "
                  "this exact name.", kind="text", required=True),
        FieldSpec("carrier", "identity", "Carrier", carrier_help, kind="carrier"),
        FieldSpec("bus", "identity", "Bus", bus_help, kind="bus", required=True),
    )


def _size_bounds() -> tuple[FieldSpec, ...]:
    return (
        FieldSpec("p_nom_extendable", "size", "Extendable", "When ticked, the optimiser chooses the capacity "
                  "between the minimum and maximum and pays the annualised cost for every MW it adds.",
                  kind="bool", depth="essentials"),
        FieldSpec("p_nom_min", "size", "Minimum capacity", "Lower bound on the optimised capacity. Set it to the "
                  "existing capacity to forbid retirement.", "MW", "MW", reveal_when=_EXT),
        FieldSpec("p_nom_max", "size", "Maximum capacity", "Upper bound on the optimised capacity. Leave empty "
                  "for no limit.", "MW", "MW", reveal_when=_EXT, depth="essentials"),
    )


def _investment_common() -> tuple[FieldSpec, ...]:
    return (
        FieldSpec("build_year", "investment", "Build year", "First year the asset operates. With its lifetime, it "
                  "decides in which investment periods the asset exists.", "year", "year", kind="int"),
        _share("discount_rate", "investment", "Discount rate", "The rate this asset's overnight cost is annualised "
               "at. Leave empty to use the project's rate from Solver Settings."),
    )


def _assumed_range() -> tuple[FieldSpec, ...]:
    """What stands in where no outage rate is typed (`services/adequacy/assumed_ranges.py`)."""
    own = {_ranges.CLASS_COL: _ranges.OWN}

    def case(cols, which: str, more: str) -> tuple[FieldSpec, ...]:
        return (
            FieldSpec(cols[0], "performance", f"{which} case: failures a year", f"How often it fails in a year "
                      f"in the {which.lower()} case.{more}", "per year", "per year", reveal_when=own),
            FieldSpec(cols[1], "performance", f"{which} case: hours to repair", "How long one failure lasts on "
                      f"average in the {which.lower()} case.", "h", "h", reveal_when=own),
        )

    return (
        FieldSpec(_ranges.CLASS_COL, "performance", "Without failure data, assume", "Used only while no forced-outage "
                  "rate is set. The reliability studies then run with the good and with the bad case, and a goal "
                  "counts as reached only when the bad case reaches it too. With nothing chosen, the carrier's "
                  "library value applies; without one, it is counted as never failing.", kind="enum",
                  options=(*_ranges.CLASSES, _ranges.OWN),
                  options_plain=(*(c.label for c in _ranges.CLASSES.values()), "My own good and bad case")),
        *case(_ranges.GOOD_COLS, "Good", ""),
        *case(_ranges.BAD_COLS, "Bad", " It has to be at least as bad as the good case. Empty: no bad case is known, "
              "and the goal stays undecided."),
    )


def _outages(with_cf_flag: bool, assumed: bool = True) -> tuple[FieldSpec, ...]:
    rows = (
        _share("outage_rate_value", "performance", "Forced-outage rate", "Share of time the asset is out on a "
               "forced outage, e.g. 5 %. Empty uses the carrier's library default. Read by the adequacy and FMEA "
               "analysis only; the dispatch is unaffected."),
        FieldSpec("outage_rate_basis", "performance", "Outage-rate basis", "What the rate is: FOR (service-hours "
                  "based, what NERC GADS class averages publish) or EFORd (demand based). They differ materially for "
                  "peakers with reserve-shutdown hours; the tool stores which one you entered and never converts "
                  "between them.", kind="enum", options=("FOR", "EFORd")),
        FieldSpec("mttr_hours", "performance", "Mean time to repair", "How long one forced outage lasts on "
                  "average. With the rate it implies an event frequency (8760 × rate / MTTR per year).", "h", "h"),
    )
    if assumed:
        rows += _assumed_range()
    if with_cf_flag:
        rows += (
            FieldSpec("p_max_pu_includes_outages", "performance", "Availability includes outages", "Tick when the "
                      "availability profile already accounts for forced outages (a historical capacity-factor "
                      "table). The adequacy engines then apply no outage rate on top.", kind="bool"),
        )
    return rows


# ── unit commitment (Generator and Link share these rows) ────────────────────

_RELIEF_ON = {"relief_control": "automatic"}


def _relief_rows() -> tuple[FieldSpec, ...]:
    """A battery's stated automatic control at the grid connection (BATTERY-RELIEF-2, models/process_unit.py)."""
    return (
        FieldSpec("relief_control", "performance", "Automatic overload control", "Choose “Starts automatically” only "
                  "if the site has, or will have, a control that starts the battery by itself within seconds when a "
                  "connection is overloaded. The design then relies on it. Read for batteries by the reliability "
                  "simulation only; the dispatch is unaffected.", kind="enum", options=RELIEF_CONTROLS),
        FieldSpec("relief_protects", "performance", "Connections it watches", "The grid connections whose overload "
                  "starts the battery. Needed before the battery counts at the grid connection.", kind="text",
                  reveal_when=_RELIEF_ON),
        FieldSpec("relief_response_s", "performance", "Starts within", "The time from the overload to full power. "
                  "Needed before the battery counts at the grid connection.", "s", "s", reveal_when=_RELIEF_ON),
        _share("relief_failure_on_demand", "performance", "Fails to start", "Share of the control's starts that "
               "fail. Needed before the battery counts at the grid connection.", reveal_when=_RELIEF_ON),
        FieldSpec("relief_source", "performance", "Source", "Where the control's data comes from: a datasheet, a "
                  "test or a contract. A result without it says so.", kind="text", reveal_when=_RELIEF_ON),
    )


def _uc_cost_rows(*, shut_down: bool, stand_by: bool, start_up_readonly: bool = False) -> tuple[FieldSpec, ...]:
    """The "variable" rows of the unit-commitment block, shown behind the `committable` gate."""
    if start_up_readonly:
        start_up = FieldSpec(
            "start_up_cost", "variable", "Start-up cost", "Read-only. PyPSA does not weight a start-up cost by the "
            "snapshot or period weighting, so a process unit prices a restart as lost production instead (see "
            "grid-to-process ticket 03).", "EUR", "EUR", reveal_when=_UC, derived=True)
    else:
        start_up = FieldSpec("start_up_cost", "variable", "Start-up cost", "Cost of one start-up.", "EUR", "EUR",
                             reveal_when=_UC)
    rows = (start_up,)
    if shut_down:
        rows += (FieldSpec("shut_down_cost", "variable", "Shut-down cost", "Cost of one shut-down.", "EUR", "EUR",
                           reveal_when=_UC),)
    if stand_by:
        rows += (FieldSpec("stand_by_cost", "variable", "Stand-by cost", "Cost per hour while the unit is on, at "
                           "any output, including zero.", "EUR/h", "EUR/h", reveal_when=_UC),)
    return rows


def _uc_rows() -> tuple[FieldSpec, ...]:
    """The "performance" rows of the unit-commitment block: the `committable` switch and what it reveals."""
    return (
        FieldSpec("committable", "performance", "Unit commitment", "Model on/off decisions with start-ups and "
                  "minimum up and down times. Adds integer variables: slower, more realistic for thermal plants.",
                  kind="bool"),
        _share("ramp_limit_up", "performance", "Ramp-up limit", "Largest hour-on-hour increase, as a share of "
               "capacity per hour.", reveal_when=_UC),
        _share("ramp_limit_down", "performance", "Ramp-down limit", "Largest hour-on-hour decrease, as a share of "
               "capacity per hour.", reveal_when=_UC),
        FieldSpec("min_up_time", "performance", "Minimum up time", "Hours the unit stays on after a start-up.", "h",
                  "h", kind="int", reveal_when=_UC),
        FieldSpec("min_down_time", "performance", "Minimum down time", "Hours the unit stays off after a "
                  "shut-down.", "h", "h", kind="int", reveal_when=_UC),
    )


def _harmonic_rows(what: str) -> tuple[FieldSpec, ...]:
    """The harmonic screen's inputs on a Load or Generator (DGS-EXTRAS-1), as the DGS import writes them, and
    on a StorageUnit (E6-03)."""
    return (
        FieldSpec("rated_mva", "performance", "Rated apparent power", f"Rated apparent power of the {what}, for "
                  "the harmonic screen. Leave empty when unknown: the check then reads unknown. It is never taken "
                  "from the capacity.", "MVA", "MVA"),
        FieldSpec("harmonic_source", "performance", "Harmonic source", "The drive topology or converter that sets "
                  f"the {what}'s harmonic currents. linear declares no harmonic emission. Leave empty when unknown: "
                  "the check then reads unknown.", kind="enum", options=HARMONIC_SOURCES),
        FieldSpec("harmonic_spectrum", "performance", "Harmonic spectrum", "Harmonic current per order, as "
                  "order:% of rated current, e.g. 5:20, 7:14. Leave empty to use the default for the harmonic "
                  "source.", kind="text"),
    )


_SLACK = {"control": "Slack"}


# ── Generator (single part) ──────────────────────────────────────────────────

GENERATOR: tuple[FieldSpec, ...] = (
    *_identity(
        "generator",
        "Bus the generator injects into.",
        "Technology carrier (solar, onwind, OCGT, …). Drives CO₂ accounting, grouping and canvas colours.",
    ),
    FieldSpec("process_role", "identity", "Process role", "Marks a generator on a product bus: buy_in is bought "
              "product, shortfall is the priced lost-production slack. Empty for an ordinary generator.",
              kind="enum", options=("buy_in", "shortfall")),
    FieldSpec("p_nom", "size", "Capacity", "Installed active-power capacity: the AC rating, what the generator can "
              "inject at its bus. With extendable ticked, the existing capacity the optimiser starts from.", "MW", "MW",
              depth="essentials"),
    FieldSpec("dc_ac_ratio", "size", "DC/AC ratio", "PV only: the DC module rating as a multiple of the AC capacity "
              "(1.25 for 125 MWp on 100 MW). A cost priced per MW of DC is scaled by it; empty means not declared, "
              "and such a cost is refused rather than assumed 1."),
    *_size_bounds(),
    _money_per_mw("overnight_cost", "investment", "Overnight cost", "Upfront cost per unit of capacity, as if built "
                  "at once without financing. Annualised over the lifetime at the discount rate.", depth="essentials"),
    FieldSpec("lifetime", "investment", "Lifetime", "Technical and economic lifetime. The asset retires after its "
              "build year plus lifetime.", "years", "years", depth="essentials"),
    FieldSpec("lifetime_run_hours", "investment", "Lifetime in running hours", "Engine-driven generators only. "
              "Running hours before the unit is replaced (HOMER's generator lifetime). The investment case replaces "
              "it at this many hours at the solved hours per year, or at Lifetime if sooner. The capital cost keeps "
              "Lifetime.", "h", "h"),
    *_investment_common(),
    _money_per_mw_yr("capital_cost", "investment", "Capital cost (annualised)", "Derived: overnight cost × annuity("
                     "discount rate, lifetime); fixed O&M is charged on top. The optimiser pays it on every MW it adds, "
                     "for the share of a year your snapshots represent.", derived=True),
    _money_per_mw_yr("fom_cost", "fom", "Fixed O&M", "Fixed operation and maintenance per installed unit per year, "
                     "paid on the whole capacity whatever the dispatch."),
    FieldSpec("marginal_cost", "variable", "Marginal cost", "Variable cost per MWh dispatched: fuel plus variable "
              "O&M. With a fuel curve it is derived: fuel curve slope × fuel price + O&M per MWh.", "EUR/MWh", "EUR/MWh"),
    FieldSpec("fuel_price", "variable", "Fuel price", "Fuel-burning generators only. Price per MWh of fuel "
              "burnt; sets marginal cost = slope × price (plus O&M per MWh) and stand-by cost = no-load fuel × capacity × "
              "price.", "EUR/MWh fuel", "EUR/MWh"),
    FieldSpec("om_cost_per_mwh", "variable", "O&M per MWh", "Generators with a fuel curve only. Variable operation "
              "and maintenance per MWh generated; adds to the marginal cost, which the curve sets. Without a fuel "
              "curve, include it in the marginal cost.", "EUR/MWh", "EUR/MWh"),
    FieldSpec("om_cost_per_run_hour", "variable", "O&M per running hour", "Engine-driven generators only. "
              "Operation and maintenance per hour the unit is on, at any output (HOMER's O&M per operating hour). "
              "Adds to the stand-by cost. Needs Unit commitment.", "EUR/h", "EUR/h"),
    FieldSpec("curtailment_cost", "variable", "Curtailment cost", "Penalty per MWh of available but unused energy. "
              "Set above zero to discourage spilling wind or solar.", "EUR/MWh", "EUR/MWh"),
    *_uc_cost_rows(shut_down=True, stand_by=False),
    FieldSpec("stand_by_cost", "variable", "Stand-by cost", "Derived: cost per hour while the unit is on, at any "
              "output: the fuel curve's no-load fuel × capacity × fuel price, plus the O&M per running hour.", "EUR/h",
              "EUR/h",
              reveal_when=_UC, derived=True),
    _share("efficiency", "performance", "Efficiency", "Conversion efficiency from primary energy to electricity. "
           "Used for CO₂ accounting (carrier emissions ÷ efficiency)."),
    FieldSpec("fuel_curve_slope", "performance", "Fuel curve slope", "Fuel-burning generators only. Fuel burnt per MWh "
              "generated, on top of the no-load fuel (HOMER's fuel curve slope). Needs a fuel price.",
              "MWh fuel/MWh", "MWh/MWh"),
    FieldSpec("fuel_curve_no_load", "performance", "No-load fuel", "Fuel-burning generators only. Fuel burnt per hour per "
              "MW of capacity while the unit is on, at any output (HOMER's fuel curve intercept). Needs Unit "
              "commitment and a fixed capacity.", "MWh fuel/h per MW", "MWh/h/MW"),
    _share("p_min_pu", "performance", "Minimum output", "Minimum dispatch as a share of capacity: a must-run floor. "
           "With Unit commitment, the minimum load ratio while the unit is on."),
    _share("p_max_pu", "performance", "Availability", "Maximum dispatch as a share of capacity. For wind and solar, "
           "the time-varying capacity factor uploaded as a profile."),
    *_uc_rows(),
    FieldSpec("e_sum_min", "performance", "Minimum energy", "Least energy the generator must produce over the "
              "modelled horizon (Σ dispatch × weight). Empty for no lower bound.", "MWh", "MWh"),
    FieldSpec("e_sum_max", "performance", "Maximum energy", "Most energy the generator may produce over the "
              "modelled horizon, e.g. a fuel or water budget. Empty for no upper bound.", "MWh", "MWh"),
    FieldSpec("control", "performance", "AC control", "Control type in the AC power flow only: PQ fixes P and Q, "
              "PV holds the voltage, Slack absorbs the imbalance. Slack also shows the external grid's short-circuit "
              "power and resistance-to-reactance ratio.", kind="enum", options=("PQ", "PV", "Slack")),
    FieldSpec("q_max_mvar", "performance", "Maximum reactive power", "Most reactive power the generator can give to "
              "hold the voltage. At this limit the AC power flow lets the voltage fall. Leave empty when unknown.",
              "Mvar", "Mvar"),
    FieldSpec("q_min_mvar", "performance", "Minimum reactive power", "Least reactive power the generator can give, "
              "negative for what it can take in. At this limit the AC power flow lets the voltage rise. Leave empty "
              "when unknown.", "Mvar", "Mvar"),
    FieldSpec("sk_max_mva", "performance", "Maximum short-circuit power", "Short-circuit power of the external "
              "grid at its strongest, for fault and harmonic studies. Leave empty when unknown.", "MVA", "MVA",
              reveal_when=_SLACK),
    FieldSpec("sk_min_mva", "performance", "Minimum short-circuit power", "Short-circuit power of the external "
              "grid at its weakest, for fault and harmonic studies. Leave empty when unknown.", "MVA", "MVA",
              reveal_when=_SLACK),
    FieldSpec("rx_max", "performance", "R/X ratio at maximum short circuit", "Resistance-to-reactance ratio (R/X) "
              "of the external grid at its strongest, e.g. 0.1. Leave empty when unknown.", "", "", reveal_when=_SLACK),
    FieldSpec("rx_min", "performance", "R/X ratio at minimum short circuit", "Resistance-to-reactance ratio (R/X) "
              "of the external grid at its weakest, e.g. 0.15. Leave empty when unknown.", "", "", reveal_when=_SLACK),
    *_harmonic_rows("generator"),
    *_outages(with_cf_flag=True),
)

# ── StorageUnit (composite: power part + energy part) ────────────────────────

_SOC_FREE = {"cyclic_state_of_charge": False}

STORAGE_UNIT: tuple[FieldSpec, ...] = (
    *_identity(
        "storage unit",
        "Bus the storage charges from and discharges to.",
        "Storage technology (battery, PHS, …). Used for grouping; does not change the energy balance.",
    ),
    FieldSpec("p_nom", "size", "Power", "Charge and discharge rating on the AC side.", "MW", "MW", depth="essentials"),
    FieldSpec("max_hours", "size", "Duration", "Stored energy before discharge losses, as hours at rated power: energy = power × duration. For a "
              "datasheet that gives the energy delivered, divide it by the discharge efficiency.", "h",
              "h", depth="essentials"),
    *_size_bounds(),
    FieldSpec("inv_power_overnight", "investment", "Power part: overnight cost", "Upfront cost of the power "
              "conversion (inverter, grid connection) per kW of power.", "EUR/kW", "EUR/MW", _KW, depth="essentials",
              part="power"),
    FieldSpec("inv_power_lifetime", "investment", "Power part: lifetime", "Lifetime of the power part. When "
              "shorter than the energy part's, finance books a replacement.", "years", "years", part="power"),
    FieldSpec("inv_energy_overnight", "investment", "Energy part: overnight cost", "Upfront cost of the storage "
              "block per kWh of energy.", "EUR/kWh", "EUR/MWh", _KW, depth="essentials", part="energy"),
    FieldSpec("inv_energy_lifetime", "investment", "Energy part: lifetime", "Lifetime of the storage block.",
              "years", "years", part="energy"),
    *_investment_common(),
    FieldSpec("lifetime", "investment", "Lifetime", "Derived: the longest part lifetime, the one the asset retires "
              "with.", "years", "years", derived=True),
    _money_per_mw_yr("capital_cost", "investment", "Capital cost (annualised)", "Derived from both parts: each "
                     "part's overnight cost annualised over its own lifetime, the energy part scaled by the "
                     "duration; fixed O&M is charged on top. Per kW of power.", derived=True),
    _share("inv_power_fom_share", "fom", "Power part: fixed O&M", "Fixed O&M of the power part, as a share of its "
           "overnight cost per year.", part="power"),
    _share("inv_energy_fom_share", "fom", "Energy part: fixed O&M", "Fixed O&M of the storage block, as a share "
           "of its overnight cost per year.", part="energy"),
    _money_per_mw_yr("fom_cost", "fom", "Fixed O&M (total)", "Derived: both parts' fixed O&M per kW of power per "
                     "year.", derived=True),
    FieldSpec("marginal_cost", "variable", "Marginal cost", "Cost per MWh dispatched, e.g. to model wear.",
              "EUR/MWh", "EUR/MWh"),
    _share("efficiency_store", "performance", "Charging efficiency", "Share of the electricity drawn that reaches "
           "the store."),
    _share("efficiency_dispatch", "performance", "Discharging efficiency", "Share of the stored energy delivered "
           "as electricity."),
    _share("standing_loss", "performance", "Standing loss", "Share of the state of charge lost each hour "
           "(self-discharge)."),
    FieldSpec("cyclic_state_of_charge", "performance", "Cyclic state of charge", "The state of charge at the end "
              "must equal the start, so the model cannot start with free energy.", kind="bool"),
    FieldSpec("state_of_charge_initial", "performance", "Initial state of charge", "Energy in the store at the "
              "first snapshot. Ignored when the state of charge is cyclic.", "MWh", "MWh", reveal_when=_SOC_FREE),
    FieldSpec("inflow", "performance", "Inflow", "Energy flowing into the store from outside, e.g. river inflow "
              "for hydro. Upload a profile on the Time Series page for hourly values.", "MW", "MW"),
    *_harmonic_rows("storage unit"),
    *_outages(with_cf_flag=False),
    *_relief_rows(),
)

# ── Store (single part, sized in energy) ────────────────────────────────────

_E_EXT = {"e_nom_extendable": True}
_E_FREE = {"e_cyclic": False}

STORE: tuple[FieldSpec, ...] = (
    *_identity(
        "store",
        "Bus the store exchanges energy with. It has no power limit of its own: the Links and other components "
        "on that bus set the charge and discharge rate.",
        "Energy carrier held (H2, heat, battery, …). Used for grouping; does not change the energy balance.",
    ),
    FieldSpec("e_nom", "size", "Energy capacity", "Energy the store can hold. With extendable ticked, the existing "
              "capacity the optimiser starts from.", "MWh", "MWh", depth="essentials"),
    FieldSpec("e_nom_extendable", "size", "Extendable", "When ticked, the optimiser chooses the energy capacity "
              "between the minimum and maximum and pays the annualised cost for every MWh it adds.",
              kind="bool", depth="essentials"),
    FieldSpec("e_nom_min", "size", "Minimum capacity", "Lower bound on the optimised energy capacity.", "MWh", "MWh",
              reveal_when=_E_EXT),
    FieldSpec("e_nom_max", "size", "Maximum capacity", "Upper bound on the optimised energy capacity. Leave empty "
              "for no limit.", "MWh", "MWh", reveal_when=_E_EXT, depth="essentials"),
    FieldSpec("overnight_cost", "investment", "Overnight cost", "Upfront cost per kWh of storage capacity, as if "
              "built at once without financing. Annualised over the lifetime at the discount rate.", "EUR/kWh",
              "EUR/MWh", _KW, depth="essentials"),
    FieldSpec("lifetime", "investment", "Lifetime", "Technical and economic lifetime. The store retires after its "
              "build year plus lifetime.", "years", "years", depth="essentials"),
    *_investment_common(),
    FieldSpec("capital_cost", "investment", "Capital cost (annualised)", "Derived: overnight cost × annuity("
              "discount rate, lifetime); fixed O&M is charged on top. Per kWh of capacity.", "EUR/kWh/yr",
              "EUR/MWh/yr", _KW, derived=True),
    FieldSpec("fom_cost", "fom", "Fixed O&M", "Fixed operation and maintenance per kWh of capacity per year.",
              "EUR/kWh/yr", "EUR/MWh/yr", _KW),
    FieldSpec("marginal_cost", "variable", "Marginal cost", "Cost per MWh discharged.", "EUR/MWh", "EUR/MWh"),
    _share("e_min_pu", "performance", "Minimum state of energy", "Lowest allowed fill level, as a share of the "
           "energy capacity."),
    _share("e_max_pu", "performance", "Maximum state of energy", "Highest allowed fill level, as a share of the "
           "energy capacity."),
    FieldSpec("e_cyclic", "performance", "Cyclic state of energy", "The fill level at the end must equal the start, "
              "so the model cannot start with free energy.", kind="bool"),
    FieldSpec("e_initial", "performance", "Initial energy", "Energy in the store at the first snapshot. Ignored "
              "when the state of energy is cyclic.", "MWh", "MWh", reveal_when=_E_FREE),
    _share("standing_loss", "performance", "Standing loss", "Share of the stored energy lost each hour "
           "(self-discharge, boil-off)."),
    *_outages(with_cf_flag=False),
    *_relief_rows(),
)

# ── Load (no investment) ─────────────────────────────────────────────────────

LOAD: tuple[FieldSpec, ...] = (
    *_identity(
        "load",
        "Bus the demand is drawn from.",
        "Energy carrier of the demand (AC, heat, H2, …). Used for grouping.",
    ),
    FieldSpec("p_set", "size", "Demand", "Active-power demand. A profile uploaded on the Time Series page replaces "
              "this static value hour by hour.", "MW", "MW", depth="essentials"),
    FieldSpec("q_set", "size", "Reactive demand", "Reactive-power demand. Used by the AC power flow, to size "
              "converters, and by the campus study, which takes its value in the load's peak hour.", "MVAr", "MVAr"),
    FieldSpec("load_pf", "size", "Power factor of this load", "Used instead of the assumed value. The load "
              "then draws reactive power: 10 MW at 0.9 draws 4.8 MVAr. For a load that supplies reactive power, enter a "
              "negative reactive demand instead.", depth="basic"),
    FieldSpec("sign", "performance", "Sign", "Power sign convention: −1 for a consumer (the default), +1 to make the "
              "load inject power.", "", ""),
    *_harmonic_rows("load"),
)

# ── Link (single part, priced per MW of its input, bus0) ─────────────────────

LINK: tuple[FieldSpec, ...] = (
    FieldSpec("name", "identity", "Name", "Unique link identifier. Time-series profiles are matched to this exact "
              "name.", kind="text", required=True),
    FieldSpec("carrier", "identity", "Carrier", "Technology carrier (electrolysis, fuel cell, DC, heat pump, …). "
              "Drives grouping and canvas colours.", kind="carrier"),
    FieldSpec("bus0", "identity", "From bus", "Input side: the bus the link draws from. Its capacity and cost are "
              "per MW of this input.", kind="bus", required=True),
    FieldSpec("bus1", "identity", "To bus", "Output side: the bus that receives the input × efficiency.",
              kind="bus", required=True),
    *(FieldSpec(f"bus{i}", "identity", f"Port {i} bus", f"Optional extra port {i}: with a positive efficiency{i} "
                f"the bus receives energy (CHP heat); with a negative one the link draws from it (a process "
                f"feed). Leave empty for no port {i}.", kind="bus") for i in (2, 3, 4)),
    FieldSpec("eh_process", "identity", "Process unit", "Tick when this link is a production step: bus0 is the "
              "main input, bus1 the product, the other ports further inputs. A process unit is a fixed client "
              "input, not a decision of the plan.", kind="bool"),
    FieldSpec("criticality_tier", "identity", "Criticality tier", "How this unit's electrical supply is ranked when "
              "it must be cut: safety (priced at VoLL), process_critical (a stop costs a restart), "
              "process_flexible (it can stop and catch up from inventory) or deferrable (it shifts within the "
              "day).", kind="enum", options=("safety", "process_critical", "process_flexible", "deferrable"),
              reveal_when={"eh_process": True}),
    FieldSpec("physical_connection", "identity", "Physical connection", "The cable or transformer that this link is "
              "part of. Links with the same text are one connection, for example the import and the export link of one "
              "grid connection. The campus is drafted with one cable for them, and an outage takes them all. Give links "
              "that are separate connections a different text each. This does not change the solve.",
              kind="text"),
    FieldSpec("p_nom", "size", "Capacity", "Rating on the input side (bus0). With extendable ticked, the existing "
              "capacity the optimiser starts from.", "MW", "MW", depth="essentials"),
    *_size_bounds(),
    _money_per_mw("overnight_cost", "investment", "Overnight cost", "Upfront cost per kW of input capacity, as if "
                  "built at once without financing. Annualised over the lifetime at the discount rate.",
                  depth="essentials"),
    FieldSpec("lifetime", "investment", "Lifetime", "Technical and economic lifetime. The link retires after its "
              "build year plus lifetime.", "years", "years", depth="essentials"),
    *_investment_common(),
    _money_per_mw_yr("capital_cost", "investment", "Capital cost (annualised)", "Derived: overnight cost × annuity("
                     "discount rate, lifetime); fixed O&M is charged on top. Per kW of input.", derived=True),
    _money_per_mw_yr("fom_cost", "fom", "Fixed O&M", "Fixed operation and maintenance per kW of input per year."),
    FieldSpec("marginal_cost", "variable", "Marginal cost", "Cost per MWh drawn from the input bus.", "EUR/MWh",
              "EUR/MWh"),
    *_uc_cost_rows(shut_down=False, stand_by=True, start_up_readonly=True),
    _share("efficiency", "performance", "Efficiency", "Output per unit of input: MWh delivered to bus1 per MWh drawn "
           "from bus0 (the COP for a heat pump, above 100 %)."),
    *(FieldSpec(f"efficiency{i}", "performance", f"Port {i} efficiency", f"Flow on port {i} per unit drawn from "
                f"bus0. Positive: the port bus receives it (CHP heat, 0.4 = 0.4 MWh per MWh of fuel). Negative: "
                f"the link draws it from the port bus (a feed, −4.6 = 4.6 per unit of bus0). Read only when bus{i} "
                f"is set.", "", "") for i in (2, 3, 4)),
    _share("p_min_pu", "performance", "Minimum flow", "Lowest flow as a share of capacity. Negative lets the link "
           "run backwards (−100 % for a bidirectional DC line)."),
    _share("p_max_pu", "performance", "Maximum flow", "Highest flow as a share of capacity. A profile uploaded on "
           "the Time Series page replaces this value hour by hour."),
    *_uc_rows(),
    FieldSpec("throughput_unit", "performance", "Throughput unit", "Display only: the unit of the product the unit "
              "makes per hour, for example t/h. The solve reads the efficiency, not this.", kind="text",
              derived=True, reveal_when={"eh_process": True}),
    FieldSpec("specific_energy_kwh_per_t", "performance", "Specific energy", "Display only, derived: electricity "
              "per tonne of product, from the efficiency. The solve reads the efficiency, not this.",
              "kWh/t", "kWh/t", derived=True, reveal_when={"eh_process": True}),
    FieldSpec("rated_mva", "performance", "Rated apparent power", "Rated apparent power of the drive or heater, for "
              "the harmonic screen. Leave empty when unknown: the check then reads unknown. It is never taken from "
              "the capacity.", "MVA", "MVA", reveal_when={"eh_process": True}),
    FieldSpec("harmonic_source", "performance", "Harmonic source", "The drive topology or heater control that sets "
              "the unit's harmonic currents. linear declares no harmonic emission. Leave empty when unknown: the "
              "check then reads unknown.", kind="enum", options=HARMONIC_SOURCES, reveal_when={"eh_process": True}),
    FieldSpec("harmonic_spectrum", "performance", "Harmonic spectrum", "Harmonic current per order, as order:% of "
              "rated current, e.g. 5:20, 7:14. Leave empty to use the demo default for the harmonic source.",
              kind="text", reveal_when={"eh_process": True}),
    FieldSpec("spectrum_post_filter", "performance", "Spectrum includes the unit's filter", "Tick when the "
              "harmonic spectrum is measured or quoted after the unit's own harmonic filter.", kind="bool",
              reveal_when={"eh_process": True}),
    FieldSpec("flicker_step_mva", "performance", "Largest power step", "The largest single change in the unit's "
              "apparent power, for the flicker screen. 0 declares a steady load. Leave empty when unknown: the "
              "check then reads unknown.", "MVA", "MVA", reveal_when={"eh_process": True}),
    FieldSpec("flicker_changes_per_min", "performance", "Changes per minute", "How often the power step happens, "
              "for the flicker screen: switching on and switching off each count, so one on/off cycle a minute is "
              "2. 0 declares a steady load. Leave empty when unknown: the check then reads unknown.", "1/min",
              "1/min", reveal_when={"eh_process": True}),
    _share("single_phase_share", "performance", "Single-phase share", "The share of the unit's rated apparent "
           "power drawn between two phases or phase to neutral, for the unbalance screen. 0 declares a balanced "
           "three-phase load. Leave empty when unknown: the check then reads unknown.",
           reveal_when={"eh_process": True}),
    FieldSpec("motor_kw", "performance", "Motor rating", "Rated shaft power of the unit's largest motor, for the "
              "motor-start screen. Leave empty when the unit has no large motor or it is unknown: the check then "
              "reads unknown.", "kW", "kW", reveal_when={"eh_process": True}),
    FieldSpec("start_method", "performance", "Start method", "How the motor is started: dol (direct on line, about "
              "6 × rated current), soft (soft starter, about 3 ×) or vfd (variable-speed drive, about 1 ×). Leave "
              "empty when unknown: the check then reads unknown.", kind="enum", options=START_METHODS,
              reveal_when={"eh_process": True}),
    FieldSpec("i_start_pu", "performance", "Start current multiple", "The starting current as a "
              "multiple of rated current, when the maker states it. Leave empty to use the start method's default "
              "(6, 3 or 1).", "× rated", "pu", reveal_when={"eh_process": True}),
    FieldSpec("ride_through_curve", "performance", "Ride-through curve", "The voltage dips the unit rides through, "
              "as pairs of dip depth in % and duration in s, written depth:duration, such as 20:0.5, 40:0.15, 100:0.02: "
              "it rides a dip when some pair is at least "
              "as deep and as long. Leave empty when unknown: the dip screen then reads unknown, never rides "
              "through.", kind="text", reveal_when={"eh_process": True}),
    FieldSpec("restart_time_h", "performance", "Restart time", "Hours from a trip until the unit is back at full "
              "rate, for the dip and restart screens' lost tonnes. Display and screens only: the solve reads Min "
              "down time, not this. Leave empty when unknown: the lost tonnes then read unknown.", "h", "h",
              reveal_when={"eh_process": True}),
    FieldSpec("max_supply_temp_c", "performance", "Max supply temperature", "The highest temperature this heat "
              "device can deliver (a heat pump's reach). It may not feed a heat bus whose supply temperature is "
              "above it. Empty: no limit.", "°C", "°C"),
    FieldSpec("max_pressure_bar", "performance", "Max steam pressure", "The highest header pressure this steam "
              "device is rated for, gauge. It may not feed a steam bus whose header pressure is above it. Empty: "
              "no limit.", "barg", "barg"),
    *_outages(with_cf_flag=False),
)

# ── Line (one part priced per MVA and km, S1c-2) ─────────────────────────────

_S_EXT = {"s_nom_extendable": True}


def _branch_identity(what: str, carrier_help: str | None, from_label: str, to_label: str) -> tuple[FieldSpec, ...]:
    """`carrier_help` None: the class has no carrier column (PyPSA's Transformer)."""
    carrier = (FieldSpec("carrier", "identity", "Carrier", carrier_help, kind="carrier"),) if carrier_help else ()
    return (
        FieldSpec("name", "identity", "Name", f"Unique {what} identifier.", kind="text", required=True),
        *carrier,
        FieldSpec("bus0", "identity", from_label, "The bus at one end. A positive flow in the results runs from "
                  "this bus to the other.", kind="bus", required=True),
        FieldSpec("bus1", "identity", to_label, "The bus at the other end.", kind="bus", required=True),
    )


def _s_nom_bounds(what: str) -> tuple[FieldSpec, ...]:
    return (
        FieldSpec("s_nom", "size", "Capacity", f"Apparent-power rating of the {what}. With extendable ticked, the "
                  "existing capacity the optimiser starts from.", "MVA", "MVA", depth="essentials"),
        FieldSpec("s_nom_extendable", "size", "Extendable", "When ticked, the optimiser chooses the capacity "
                  "between the minimum and maximum and pays the annualised cost for every MVA it adds.",
                  kind="bool", depth="essentials"),
        FieldSpec("s_nom_min", "size", "Minimum capacity", "Lower bound on the optimised capacity.", "MVA", "MVA",
                  reveal_when=_S_EXT),
        FieldSpec("s_nom_max", "size", "Maximum capacity", "Upper bound on the optimised capacity. Leave empty "
                  "for no limit.", "MVA", "MVA", reveal_when=_S_EXT, depth="essentials"),
    )


def _lifetime(what: str) -> FieldSpec:
    return FieldSpec("lifetime", "investment", "Lifetime", f"Technical and economic lifetime. The {what} retires "
                     "after its build year plus lifetime; leave empty for never.", "years", "years", depth="essentials")


def _branch_rating_use(what: str) -> tuple[FieldSpec, ...]:
    return (
        FieldSpec("s_max_pu", "performance", "Usable share of rating", f"The share of the {what}'s rating the "
                  "solve may load (a thermal margin; 0.7 keeps 30 % spare). 1 uses the full rating.", "fraction", "per unit"),
        FieldSpec("num_parallel", "performance", "Parallel circuits", f"How many identical circuits of the {what}'s type "
                  "run in parallel. The load flow divides the type's impedances by it; it is read only when a type "
                  "is set. 1 is a single circuit.", kind="number"),
    )


LINE: tuple[FieldSpec, ...] = (
    *_branch_identity("line", "AC for an AC line. Used for grouping and canvas colours. A line joins buses of "
                      "one carrier; join buses of different carriers with a Link.", "From bus", "To bus"),
    *_s_nom_bounds("line"),
    FieldSpec("length", "size", "Length", "Route length. The impedances and the investment are entered per km "
              "and scale with it.", "km", "km", depth="essentials"),
    FieldSpec("inv_per_km_overnight", "investment", "Overnight cost per km", "Upfront cost per MVA of capacity "
              "and km of route, as catalogues publish it (e.g. HVAC overhead). Times the length, annualised over "
              "the lifetime at the discount rate.", "EUR/MVA/km", "EUR/MVA/km", depth="essentials"),
    _lifetime("line"),
    *_investment_common(),
    FieldSpec("capital_cost", "investment", "Capital cost (annualised)", "Derived: overnight cost per km × length "
              "× annuity(discount rate, lifetime); fixed O&M is charged on top. Per MVA of capacity.",
              "EUR/MVA/yr", "EUR/MVA/yr", derived=True),
    _share("inv_per_km_fom_share", "fom", "Fixed O&M", "Fixed operation and maintenance per year, as a share of "
           "the overnight cost."),
    FieldSpec("fom_cost", "fom", "Fixed O&M (total)", "Derived: the overnight cost per km × length × the fixed "
              "O&M share, per MVA of capacity per year.", "EUR/MVA/yr", "EUR/MVA/yr", derived=True),
    FieldSpec("r", "performance", "Resistance", "Series resistance of the whole line, in ohm, for the load flow.",
              "Ohm", "Ohm"),
    FieldSpec("x", "performance", "Reactance", "Series reactance of the whole line, in ohm, for the load flow.",
              "Ohm", "Ohm"),
    FieldSpec("b", "performance", "Shunt susceptance", "Shunt susceptance of the whole line, in siemens, for the "
              "load flow.", "Siemens", "Siemens"),
    FieldSpec("g", "performance", "Shunt conductance", "Shunt conductance of the whole line, in siemens, for the "
              "load flow.", "Siemens", "Siemens"),
    FieldSpec("type", "performance", "Line type", "A standard PyPSA line type (such as Al/St 240/40 4-bundle 380.0) "
              "whose per-km impedances replace the entered ones in the load flow. Empty: the entered values.",
              kind="text"),
    *_branch_rating_use("line"),
    *_outages(with_cf_flag=False, assumed=False),
)

# ── Transformer (single part, on PyPSA's own columns) ────────────────────────

TRANSFORMER: tuple[FieldSpec, ...] = (
    *_branch_identity("transformer", None, "HV bus", "LV bus"),
    *_s_nom_bounds("transformer"),
    FieldSpec("overnight_cost", "investment", "Overnight cost", "Upfront cost per MVA of rating, as if built at "
              "once without financing. Annualised over the lifetime at the discount rate.", "EUR/MVA", "EUR/MVA",
              depth="essentials"),
    _lifetime("transformer"),
    *_investment_common(),
    FieldSpec("capital_cost", "investment", "Capital cost (annualised)", "Derived: overnight cost × annuity("
              "discount rate, lifetime); fixed O&M is charged on top. Per MVA of rating.", "EUR/MVA/yr",
              "EUR/MVA/yr", derived=True),
    FieldSpec("fom_cost", "fom", "Fixed O&M", "Fixed operation and maintenance per MVA of rating per year.",
              "EUR/MVA/yr", "EUR/MVA/yr"),
    FieldSpec("v_nom_0", "performance", "Declared HV voltage", "Nominal voltage of the HV winding. Checked against "
              "the HV bus.", "kV", "kV"),
    FieldSpec("v_nom_1", "performance", "Declared LV voltage", "Nominal voltage of the LV winding. Checked against "
              "the LV bus.", "kV", "kV"),
    FieldSpec("r", "performance", "Resistance", "Series resistance in per unit of the rating.", "pu", "pu"),
    FieldSpec("x", "performance", "Reactance", "Series reactance in per unit of the rating.", "pu", "pu"),
    FieldSpec("tap_ratio", "performance", "Tap ratio", "Off-nominal turns ratio (1 = nominal)."),
    FieldSpec("phase_shift", "performance", "Phase shift", "Phase shift between the windings.", "°", "°"),
    FieldSpec("b", "performance", "Magnetising susceptance", "Magnetising susceptance in per unit of the rating, "
              "for the load flow.", "p.u.", "per unit"),
    FieldSpec("g", "performance", "Magnetising conductance", "Magnetising conductance in per unit of the rating, "
              "for the load flow.", "p.u.", "per unit"),
    FieldSpec("type", "performance", "Transformer type", "A standard PyPSA transformer type. Its impedances, rating, "
              "tap ratio, tap side and phase shift replace the entered ones in the load flow. Empty: the entered values.", kind="text"),
    FieldSpec("tap_position", "performance", "Tap position", "The tap step in use, for a transformer with a type. "
              "0 is the neutral step.", kind="int", depth="detail"),
    FieldSpec("tap_side", "performance", "Tap side", "Which winding carries the tap: 0 the HV winding, 1 the LV winding.",
              kind="int", depth="detail"),
    *_branch_rating_use("transformer"),
)

# ── Bus, Carrier, GlobalConstraint, ShuntImpedance (M5: the non-asset components) ──
# No investment: identity and technical fields only. Their help folds in the Bus card's old propertyDocs tips
# (plan 2026-10-14-m5-non-asset-forms.md).

BUS: tuple[FieldSpec, ...] = (
    FieldSpec("name", "identity", "Name", "Unique bus identifier. Every component attached to the bus names it, so a "
              "rename re-points them all.", kind="text", required=True),
    FieldSpec("carrier", "identity", "Carrier", "Energy carrier modelled at this bus (AC, DC, H2, heat, gas, …). It "
              "decides which assets can attach and which energy balance the bus enters.", kind="carrier"),
    FieldSpec("control", "identity", "Control", "Power-flow control for the non-linear AC power flow: PQ (a load), PV "
              "(regulated voltage) or Slack (the reference). For the linear optimisation only the slack matters.",
              kind="enum", options=("PQ", "PV", "Slack")),
    FieldSpec("country", "identity", "Country", "ISO country code, for grouping, country-level statistics and "
              "policy constraints.", kind="text"),
    FieldSpec("unit", "identity", "Unit", "What the bus carries, for a product bus: MWh for an energy product (H2, "
              "NH3) or t for a material (ore, concentrate). Empty for an electrical bus, which reads as MW.",
              kind="text"),
    FieldSpec("mwh_per_t", "identity", "Energy per tonne", "For an energy product in MWh: its lower heating value, "
              "which results use to show tonnes (NH3: 5.166 MWh/t). Empty: tonnes are Unavailable.", "MWh/t",
              "MWh/t", reveal_when={"unit": "MWh"}),
    FieldSpec("product_value", "identity", "Product value", "What one unit of this product is worth to the client, "
              "per the bus's unit (EUR/MWh or EUR/t), with its source in the ledger. Results value a process unit's "
              "output at it. Empty: that value is Unavailable, never 0.", "EUR/unit",
              reveal_when={"unit": ("MWh", "t")}),
    FieldSpec("lost_production_value", "identity", "Lost-production value", "What one unit of this product not "
              "delivered costs, per the bus's unit (EUR/MWh or EUR/t). Prices the shortfall slack; it must exceed "
              "the buy-in price. Empty: no shortfall slack is added.", "EUR/unit", "EUR/unit",
              reveal_when={"unit": ("MWh", "t")}),
    FieldSpec("temperature_c", "identity", "Supply temperature", "For a heat bus: the temperature it delivers heat "
              "at. A device feeding it must reach it (its max supply temperature). Empty: no level, the bus is not "
              "checked.", "°C", "°C"),
    FieldSpec("pressure_bar", "identity", "Header pressure", "For a steam bus: the header pressure it delivers "
              "steam at, gauge. A device feeding it must reach it (its max steam pressure). Empty: no level, the "
              "bus is not checked.", "barg", "barg"),
    FieldSpec("sub_network", "identity", "Sub-network", "Manual region label for the 'region' clustering mode: buses "
              "sharing it collapse to one node. Empty: determined from the electrical topology.", kind="text"),
    FieldSpec("x", "identity", "Longitude", "Geographic longitude, east positive. Places the bus on the map and "
              "sets the length of a line recalculated from coordinates; the optimisation does not read it.",
              "°E", "°E"),
    FieldSpec("y", "identity", "Latitude", "Geographic latitude, north positive. Places the bus on the map and sets "
              "the length of a line recalculated from coordinates; the optimisation does not read it.", "°N", "°N"),
    FieldSpec("v_nom", "performance", "Nominal voltage", "The bus's nominal voltage. Lines are coloured by voltage "
              "class; a transformer's declared voltages are checked against it.", "kV", "kV", depth="essentials"),
    FieldSpec("v_mag_pu_set", "performance", "Voltage set point", "Voltage magnitude the load flow holds at this bus "
              "when it is a PV or Slack bus, in per unit of the nominal voltage.", "p.u.", "per unit"),
    FieldSpec("v_mag_pu_min", "performance", "Minimum voltage", "Lowest voltage magnitude allowed at this bus, in "
              "per unit of the nominal voltage. Recorded with the network; PyPSA's own solves do not read it.", "p.u.", "per unit"),
    FieldSpec("v_mag_pu_max", "performance", "Maximum voltage", "Highest voltage magnitude allowed at this bus, in "
              "per unit of the nominal voltage. Recorded with the network; PyPSA's own solves do not read it.", "p.u.", "per unit"),
)

CARRIER: tuple[FieldSpec, ...] = (
    FieldSpec("name", "identity", "Name", "Unique carrier name. Buses and assets name it; a rename re-points them.",
              kind="text", required=True),
    FieldSpec("nice_name", "identity", "Display name", "How the carrier is shown in charts and tables. Empty: its "
              "name.", kind="text"),
    FieldSpec("color", "identity", "Colour", "Its colour on the map and in charts, as a CSS colour (e.g. #1f77b4).",
              kind="text"),
    FieldSpec("unit", "identity", "Unit", "Unit of the energy it carries, for display. Empty: MWh.", kind="text"),
    FieldSpec("co2_emissions", "performance", "CO₂ emissions", "Emissions per MWh of primary energy burnt. A "
              "generator's emissions are this divided by its efficiency; a CO₂ cap sums them.", "t/MWh", "t/MWh",
              depth="essentials"),
)

GLOBAL_CONSTRAINT_TYPES = ("primary_energy", "tech_capacity_expansion_limit", "operational_limit",
                           "transmission_volume_expansion_limit", "transmission_expansion_cost_limit")

GLOBAL_CONSTRAINT: tuple[FieldSpec, ...] = (
    FieldSpec("name", "identity", "Name", "Unique constraint name.", kind="text", required=True),
    FieldSpec("type", "identity", "Type", "What the constraint caps: primary energy (a CO₂ cap), new capacity of a "
              "carrier, a carrier's dispatch, or the volume or cost of new transmission.", kind="enum",
              options=GLOBAL_CONSTRAINT_TYPES, depth="essentials"),
    FieldSpec("sense", "identity", "Sense", "How the sum compares with the constant.", kind="enum",
              options=("<=", "==", ">="), depth="essentials"),
    FieldSpec("constant", "identity", "Constant", "The bound, in the type's unit: t for a CO₂ cap, MW for capacity, "
              "MWh for dispatch, MW·km or € for transmission.", required=True, depth="essentials"),
    FieldSpec("carrier_attribute", "identity", "Carrier attribute", "For primary energy: the carrier column summed, "
              "e.g. co2_emissions.", kind="text", reveal_when={"type": "primary_energy"}),
    FieldSpec("carrier", "identity", "Carrier", "For a capacity or operational limit: the carrier it applies to.",
              kind="carrier", reveal_when={"type": ("tech_capacity_expansion_limit", "operational_limit")}),
    FieldSpec("investment_period", "identity", "Investment period", "The period it binds in. Empty: the whole "
              "horizon.", "", "", kind="int"),
)

SHUNT_IMPEDANCE: tuple[FieldSpec, ...] = (
    FieldSpec("name", "identity", "Name", "Unique shunt identifier.", kind="text", required=True),
    FieldSpec("bus", "identity", "Bus", "Bus the shunt connects to ground.", kind="bus", required=True),
    FieldSpec("g", "performance", "Conductance", "Shunt conductance; absorbs active power in the AC power flow.",
              "S", "S"),
    FieldSpec("b", "performance", "Susceptance", "Shunt susceptance; positive injects reactive power (a capacitor), "
              "negative absorbs it (a reactor).", "S", "S"),
)

# What an emptied input saves (S1b). `clear` sends null: an Optional column, or a bound the write model turns
# into +inf ("no limit", "never retires"). Costs save 0, a deliberate "free". Everything else keeps its value:
# a blank capacity or efficiency is a slip, not a decision.
_ZERO = {"marginal_cost", "fom_cost", "curtailment_cost", "start_up_cost", "shut_down_cost", "stand_by_cost"}
_CLEAR = {"p_nom_max", "e_nom_max", "s_nom_max", "v_nom_0", "v_nom_1", "lifetime", "overnight_cost", "discount_rate", "ramp_limit_up",
          "ramp_limit_down", "e_sum_min", "e_sum_max",
          "outage_rate_value", "outage_rate_basis", "mttr_hours", "p_max_pu_includes_outages",
          "relief_response_s", "relief_failure_on_demand",
          _ranges.CLASS_COL, *_ranges.GOOD_COLS, *_ranges.BAD_COLS}


# M5: per class. `empty` sends "" (a text column the write model types `str = ""`: an emptied country or display
# name is a decision, and null would be refused); GlobalConstraint's optional columns clear to null.
_EMPTY_BY_CLASS = {"Bus": {"country", "sub_network", "unit"}, "Carrier": {"nice_name", "color", "unit"},
                   "Generator": {"process_role", "harmonic_source", "harmonic_spectrum"},
                   "Load": {"harmonic_source", "harmonic_spectrum"},
                   "StorageUnit": {"harmonic_source", "harmonic_spectrum"},
                   "Link": {"bus2", "bus3", "bus4", "criticality_tier", "harmonic_source", "harmonic_spectrum",
                            "start_method", "ride_through_curve", "physical_connection"},
                   **{c: {"relief_control", "relief_protects", "relief_source"} for c in ("StorageUnit", "Store")}}
_CLEAR_BY_CLASS = {"GlobalConstraint": {"carrier_attribute", "carrier", "investment_period"},
                   "Generator": {"dc_ac_ratio", "fuel_curve_slope", "fuel_curve_no_load", "fuel_price",
                                 "om_cost_per_mwh", "om_cost_per_run_hour", "lifetime_run_hours", "rated_mva",
                                 "sk_max_mva",
                                 "sk_min_mva", "rx_max", "rx_min", "q_max_mvar", "q_min_mvar"},
                   "Load": {"load_pf", "rated_mva"},
                   "StorageUnit": {"rated_mva"},
                   "Bus": {"mwh_per_t", "product_value", "lost_production_value", "temperature_c", "pressure_bar"},
                   "Link": {"rated_mva", "flicker_step_mva", "flicker_changes_per_min",
                            "single_phase_share", "motor_kw", "i_start_pu", "restart_time_h", "max_supply_temp_c", "max_pressure_bar"}}


def _with_blank(component: str, specs: tuple[FieldSpec, ...]) -> tuple[FieldSpec, ...]:
    clear = _CLEAR | set(part_columns(component)) | _CLEAR_BY_CLASS.get(component, set())
    empty = _EMPTY_BY_CLASS.get(component, set())

    def policy(key: str) -> str:
        return "empty" if key in empty else "zero" if key in _ZERO else "clear" if key in clear else "keep"

    return tuple(f if f.derived else replace(f, blank=policy(f.key)) for f in specs)


_BY_CLASS: dict[str, tuple[FieldSpec, ...]] = {
    "Generator": _with_blank("Generator", GENERATOR),
    "StorageUnit": _with_blank("StorageUnit", STORAGE_UNIT),
    "Store": _with_blank("Store", STORE),
    "Load": _with_blank("Load", LOAD),
    "Link": _with_blank("Link", LINK),
    "Line": _with_blank("Line", LINE),
    "Transformer": _with_blank("Transformer", TRANSFORMER),
    "Bus": _with_blank("Bus", BUS),
    "Carrier": _with_blank("Carrier", CARRIER),
    "GlobalConstraint": _with_blank("GlobalConstraint", GLOBAL_CONSTRAINT),
    "ShuntImpedance": _with_blank("ShuntImpedance", SHUNT_IMPEDANCE),
}


def known_components() -> list[str]:
    return sorted(_BY_CLASS)


def fields_for(component: str) -> tuple[FieldSpec, ...]:
    """The descriptors of one class, in group order. KeyError for a class S1 does not describe yet."""
    return _BY_CLASS[component]


def pack_only_part_columns(component: str) -> list[str]:
    """The part columns of a class's parts that the form does not offer: a part with no field for its overnight
    cost is priced from the defaults pack only (a fuel cell's stack and balance of plant, DC study chain 03).
    The assistant's attribute doc and the blank workbook template leave them out; a project holding them still
    reads and writes them."""
    from services.asset_schema.schema import composite_parts

    keys = {f.key for f in _BY_CLASS.get(component, ())}
    return [p.column(f) for p in composite_parts(component) if p.column("overnight") not in keys for f in p.fields]


def schema_payload(component: str) -> dict[str, Any]:
    """The route's body: the class's fields grouped, groups in the fixed order, empty groups left out."""
    specs = fields_for(component)
    groups = []
    for gid in GROUPS:
        rows = [f.as_dict() for f in specs if f.group == gid]
        if rows:
            groups.append({"id": gid, "label": GROUP_LABELS[gid], "fields": rows})
    return {"component": component, "groups": groups}


#: The bus each class's size is counted on (a Link's size is its input side, bus0).
_SIZE_BUS = {"Generator": "bus", "StorageUnit": "bus", "Store": "bus", "Load": "bus", "Link": "bus0"}


def _size_bus_of(n, component: str, name: str | None, bus: str | None):
    """The bus a size is measured on: ``bus`` for an asset not yet created, else the asset's own (`_SIZE_BUS`).
    None for a class with no bus size or an unknown asset."""
    col = _SIZE_BUS.get(component)
    if col is None:
        return None
    if bus is not None:
        return bus
    table = getattr(n, CLASS_ATTR.get(component, ""), None)
    if table is None or name not in table.index:
        return None
    return table.at[name, col]


def size_units(n, component: str, name: str | None, bus: str | None = None) -> dict[str, str]:
    """Per-asset display units for the quantity fields (size, initial energy, bounds) that differ from the class-level MW / MWh: t/h (t for a
    stock) on a tonne bus, as `flow_service._size_unit` reads the bus. Empty on an energy bus, an unreadable
    bus or a class with no bus size."""
    from services.flow_service import _size_unit

    size_bus = _size_bus_of(n, component, name, bus)
    if size_bus is None:
        return {}
    out: dict[str, str] = {}
    for f in fields_for(component):
        if f.unit_display not in ("MW", "MWh"):
            continue
        unit = _size_unit(n, size_bus, stock=f.unit_display == "MWh")
        if unit in ("t", "t/h"):
            out[f.key] = unit
    return out


# Tonne-bus cost units (05d). Stored values are per t/h of capacity or per t of stock, so no kW or kWh
# scale applies: display = stored × 1. Only the per-energy cost rows change; EUR/MWh fuel, EUR/h and EUR stay.
_TONNE_COST_UNIT = {
    "EUR/kW": "EUR/(t/h)", "EUR/kW/yr": "EUR/(t/h)/yr",
    "EUR/kWh": "EUR/t", "EUR/kWh/yr": "EUR/t/yr", "EUR/MWh": "EUR/t",
}


def cost_units(n, component: str, name: str | None, bus: str | None = None) -> dict[str, dict]:
    """Per-asset display unit and scale for the cost fields (overnight cost, fixed O&M, capital cost, marginal
    and curtailment cost) of an asset on a tonne bus: EUR/(t/h), EUR/(t/h)/yr, EUR/t, EUR/t/yr, scale 1.0.
    Empty on an energy bus, an unreadable bus or a class with no bus size, so the class-level EUR/kW etc. stay.
    ``bus`` stands for the size bus of an asset that does not exist yet (the creation form)."""
    from services.flow_service import _size_unit

    size_bus = _size_bus_of(n, component, name, bus)
    if size_bus is None or _size_unit(n, size_bus, stock=False) not in ("t", "t/h"):
        return {}
    return {f.key: {"unit": _TONNE_COST_UNIT[f.unit_display], "scale": 1.0}
            for f in fields_for(component) if f.unit_display in _TONNE_COST_UNIT}


def charge_units(n, component: str, name: str | None) -> dict[str, dict]:
    """A storage unit's initial charge reads in % of its capacity (power × duration) when the size is fixed and the
    capacity is above zero; the column still holds the energy, so `scale` is 100 / capacity. Empty for a unit the
    optimiser sizes (its capacity is not known before the run), for a unit of no capacity and for a unit that does
    not exist yet: the field then keeps the class-level energy unit."""
    if component != "StorageUnit" or name is None or name not in n.storage_units.index:
        return {}
    row = n.storage_units.loc[name]
    if bool(row.get("p_nom_extendable", False)):
        return {}
    capacity = float(row.get("p_nom", 0.0) or 0.0) * float(row.get("max_hours", 0.0) or 0.0)
    if not capacity > 0 or capacity == float("inf"):
        return {}
    stored = size_units(n, component, name).get("state_of_charge_initial", "MWh")
    return {"state_of_charge_initial": {
        "unit": "% of capacity", "scale": 100.0 / capacity,
        "note": f"The initial state of charge is stored in {stored}; 100 % is {capacity:g} {stored}, this unit's "
                "power times its duration. It is not rescaled when the power or the duration changes."}}


def on_tonne_bus(n, component: str, name: str) -> bool:
    """True when the asset's size is measured in t/h or t (the Economics rows show it per tonne)."""
    from services.flow_service import _size_unit

    size_bus = _size_bus_of(n, component, name, None)
    return size_bus is not None and _size_unit(n, size_bus, stock=False) in ("t", "t/h")


def table_cost_units(n, component: str, *, keep=None) -> dict:
    """What a table of one class needs to read each row's costs: ``rows`` maps every asset on a tonne bus to its
    `cost_units` (unit and scale, as the card and the drawer show them); ``unreadable`` lists the assets whose
    size bus is missing or has no known unit, which are neither tonne nor energy and so make no per-unit claim.
    An asset on an energy bus is in neither. ``cost_fields`` are the class's cost columns that follow the bus. ``keep(component, names)`` drops transient names."""
    from services.flow_service import _size_unit

    col = _SIZE_BUS.get(component)
    table = getattr(n, CLASS_ATTR.get(component, ""), None)
    if col is None or table is None or col not in table.columns:
        return {"rows": {}, "unreadable": [], "cost_fields": []}
    names = list(table.index) if keep is None else keep(component, list(table.index))
    seen: dict = {}
    rows: dict[str, dict] = {}
    unreadable: list[str] = []
    for name in names:
        bus = table.at[name, col]
        if bus not in seen:
            unit = _size_unit(n, bus, stock=False) if bus in n.buses.index else None
            seen[bus] = "tonne" if unit in ("t", "t/h") else ("energy" if unit else None)
        if seen[bus] == "tonne":
            rows[str(name)] = cost_units(n, component, str(name))
        elif seen[bus] is None:
            unreadable.append(str(name))
    return {"rows": rows, "unreadable": unreadable,
            "cost_fields": [f.key for f in fields_for(component) if f.unit_display in _TONNE_COST_UNIT]}


def cost_basis_of_row(n, component: str, row) -> str | None:
    """What the costs of a row (as it will be stored) are measured per: ``tonne`` or ``energy``, from the bus its
    size is measured on; None where the class has no bus size or the bus is unreadable. The server's check of the
    basis a client assumed when it scaled a typed cost (05d)."""
    from services.flow_service import _size_unit

    col = _SIZE_BUS.get(component)
    if col is None:
        return None
    unit = _size_unit(n, row.get(col), stock=False)
    if unit is None:
        return None
    return "tonne" if unit in ("t", "t/h") else "energy"
