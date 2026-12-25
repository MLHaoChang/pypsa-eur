"""
Catalogue entries for what a user sets outside an asset's own columns (spec expert-catalogue §3.1, §3.5,
issue 01a-2).

Two kinds of row:
- project-level settings, each under a settings `scope` naming its owner object (`connection`,
  `reliability`, `levers`, `load_growth`, `load_profile`, `grid_study`, `grid_code`, `demand_response`,
  `site`) and listing the write routes and body fields it covers (`writes`);
- the Energy Hub tag columns on buses and links (scope `Bus` / `Link`), whose `eh_kind` is the one source
  of `models.energy_hub.EH_CUSTOM_COLUMNS`.

Entries describe; they do not enforce. Range checks on writes arrive with 01a-3; until then each route
keeps its own checks unchanged (GK B2 (7) E1).

This module imports only `fields` and `functions`, so `models.energy_hub` can read it without a cycle.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from services.asset_schema.fields import FieldSpec
from services.asset_schema.functions import Function as F

SOLVER_CONFIG = "PUT /api/simulation/solver_config"
PROJECT_SETTINGS = "PATCH /api/projects/{name}/settings"
SITE_ANCHOR = "PUT /api/projects/{name}/site-anchor"
EH_STUDY = "POST /api/results/eh_study"
LOAD_GENERATE = "POST /api/projects/{name}/profiles/loads/generate"
ISLAND_PUT = "PUT /api/campus-electrical/{name}/island"
ISLAND_PATCH = "PATCH /api/campus-electrical/{name}/island"
ISLAND_STUDY = "POST /api/campus-electrical/{name}/island/study"
CAMPUS_RUN = "POST /api/campus-electrical/{name}/run"
GRID_CODE_PUT = "PUT /api/campus-electrical/{name}/grid-code-setting"

#: Write routes the settings coverage test walks (method + path prefix over the app's route table).
SETTINGS_ROUTE_PREFIXES: tuple[tuple[str, str], ...] = (
    ("PUT", "/api/simulation/solver_config"),
    ("PATCH", "/api/projects/{name}/settings"),
    ("PUT", "/api/projects/{name}/site-anchor"),
    ("POST", "/api/results/eh_study"),
    ("PUT", "/api/results/business_case/inputs"),
    ("POST", "/api/projects/{name}/profiles/loads/generate"),
    ("PUT", "/api/campus-electrical/{name}/island"),
    ("PATCH", "/api/campus-electrical/{name}/island"),
    ("POST", "/api/campus-electrical/{name}/island"),
    ("POST", "/api/campus-electrical/{name}/run"),
    ("PUT", "/api/campus-electrical/{name}/grid-code-setting"),
    ("PUT", "/api/simulation/finance"),
    ("PUT", "/api/simulation/commercial/value_flows"),
    ("PUT", "/api/gridspine/{name}/config"),
    ("PATCH", "/api/projects/{name}/scenario"),
)

#: Link roles in the order of `models.energy_hub.EH_LINK_ROLES`, with their plain names (a test keeps
#: the two in step; this module cannot import `models.energy_hub`, which reads it).
EH_ROLE_OPTIONS: tuple[tuple[str, str], ...] = (
    ("", "None"),
    ("grid_import", "Grid import"),
    ("eh_import", "Import"),
    ("import", "Import (other)"),
    ("eh_conversion", "Conversion"),
    ("conversion", "Conversion (other)"),
    ("electrolyser", "Electrolyser"),
    ("fuel_cell", "Fuel cell"),
    ("eh_n1_conversion", "Redundancy study copy"),
)

#: Battery roles in the order of `models.energy_hub.EH_BESS_ROLES`, with their plain names (a test keeps the
#: two in step).
EH_BESS_ROLE_OPTIONS: tuple[tuple[str, str], ...] = (
    ("", "Not set"),
    ("load_side", "Load side (smoothing, ride-through)"),
    ("generation_side", "Generation side (shifting, reserve)"),
    ("both", "Both sides"),
)

#: Island control modes and the words the frontend shows today (`frontend/src/plainNames.ts`).
CONTROL_MODES: tuple[tuple[str, str], ...] = (
    ("gfl_pq", "Grid-following, fixed power (P/Q)"),
    ("gfl_qu", "Grid-following, voltage-dependent reactive power (Q/U)"),
    ("gfl_pf", "Grid-following, fixed power factor"),
    ("gfl_fw", "Grid-following, frequency response"),
    ("gfm_droop", "Grid-forming, droop"),
    ("gfm_vsm", "Grid-forming, virtual synchronous machine"),
)

ISLAND_SCENARIOS: tuple[tuple[str, str], ...] = (
    ("ups_bridged", "UPS-bridged"),
    ("seamless", "Seamless"),
    ("planned", "Planned"),
)


@dataclass(frozen=True)
class Setting:
    scope: str
    spec: FieldSpec
    group: str  # one of the nine plain groups (entries.GROUP_IDS)
    functions: dict[str, str] = field(default_factory=dict, hash=False)
    writes: tuple[
        str, ...
    ] = ()  # "<METHOD> <path> <body field>"; "*" for an undeclared body
    default: Any = None  # the engine's own default, shown never written; None: none
    eh_kind: str = (
        ""  # bool | float_nonneg | role | bess_role: an EH_CUSTOM_COLUMNS column
    )


def _s(
    key,
    plain_name,
    short_help,
    *,
    unit="",
    share=False,
    kind="number",
    options=(),
    options_plain=(),
    depth="basic",
    required=False,
    aliases=(),
    entry_id="",
) -> FieldSpec:
    # `group` and `label` are the legacy asset-form fields; settings rows never reach that form.
    return FieldSpec(
        key,
        "identity",
        plain_name,
        short_help,
        unit_display="%" if share else unit,
        unit_storage="" if share else unit,
        scale=100.0 if share else 1.0,
        kind=kind,
        options=tuple(options),
        options_plain=tuple(options_plain),
        depth=depth,
        required=required,
        plain_name=plain_name,
        short_help=short_help,
        aliases=tuple(aliases),
        id=entry_id,
    )


def _opts(pairs):
    return {
        "options": tuple(k for k, _ in pairs),
        "options_plain": tuple(v for _, v in pairs),
    }


_ELEC = {F.LOAD_FLOW: "uses", F.SHORT_CIRCUIT: "uses", F.GRID_COMPLIANCE: "uses"}
_DISPATCH = {
    F.DISPATCH: "uses",
    F.EXPANSION: "uses",
    F.ADEQUACY: "uses",
    F.FINANCE: "uses",
}

SETTINGS: tuple[Setting, ...] = (
    # Energy Hub tags on buses and links (EH_CUSTOM_COLUMNS, in its order).
    Setting(
        "Bus",
        _s(
            "eh_poc",
            "Grid point of connection",
            "This bus is where the site connects to the public grid.",
            kind="bool",
            aliases=("PoC", "PCC"),
        ),
        "general",
        {F.ADEQUACY: "uses", F.GRID_COMPLIANCE: "uses"},
        default=False,
        eh_kind="bool",
    ),
    Setting(
        "Bus",
        _s(
            "eh_critical",
            "Critical bus",
            "Supply on this bus must not be lost. The Energy Hub studies read it to find the site side.",
            kind="bool",
        ),
        "reliability",
        {F.ADEQUACY: "uses"},
        default=False,
        eh_kind="bool",
    ),
    Setting(
        "Bus",
        _s(
            "eh_sk_mva",
            "Fault level at the connection point",
            "The grid's fault level at this bus. A weak grid has a low value.",
            unit="MVA",
            aliases=("fault level", "Sk"),
            # The plain name moved to "fault level"; the id stays what catalogue.ids.txt pins.
            entry_id="bus.short_circuit_level_at_the_connection",
        ),
        "electrical",
        _ELEC,
        eh_kind="float_nonneg",
    ),
    Setting(
        "Bus",
        _s(
            "eh_ibr_mva",
            "Inverter-based capacity",
            "The inverter-connected capacity already behind this bus.",
            unit="MVA",
            aliases=("IBR",),
        ),
        "electrical",
        _ELEC,
        eh_kind="float_nonneg",
    ),
    Setting(
        "Link",
        _s(
            "eh_role",
            "Energy Hub role",
            "What this link does in the Energy Hub: a grid import, a conversion or neither.",
            kind="enum",
            **_opts(EH_ROLE_OPTIONS),
        ),
        "general",
        {F.ADEQUACY: "uses", F.DISPATCH: "uses"},
        default="",
        eh_kind="role",
    ),
    Setting(
        "StorageUnit",
        _s(
            "eh_bess_role",
            "Battery role",
            "What this battery is for: load side smooths the load and rides through outages, "
            "generation side shifts energy and holds reserve, or both.",
            kind="enum",
            **_opts(EH_BESS_ROLE_OPTIONS),
        ),
        "general",
        {F.ADEQUACY: "uses", F.DISPATCH: "uses"},
        default="",
        eh_kind="bess_role",
    ),
    # The grid connection.
    Setting(
        "connection",
        _s(
            "poc_xr",
            "Grid X/R ratio at the connection",
            "The grid's reactance over resistance at the connection. Left unset, the scorecard assumes 4.",
            aliases=("X/R",),
        ),
        "electrical",
        {F.SHORT_CIRCUIT: "uses", F.GRID_COMPLIANCE: "uses"},
        writes=(f"{PROJECT_SETTINGS} poc_xr",),
    ),
    Setting(
        "connection",
        _s(
            "backup_autonomy_h",
            "Backup autonomy",
            "How long the backup supply must carry the critical load alone.",
            unit="h",
        ),
        "reliability",
        {F.ADEQUACY: "uses"},
        writes=(f"{PROJECT_SETTINGS} backup_autonomy_h",),
        default=4.0,  # models/schemas.py BACKUP_AUTONOMY_DEFAULT_H
    ),
    Setting(
        "site",
        _s(
            "site_anchor",
            "Site coordinates",
            "Where the site is on the map. The weather and the map views read it.",
            kind="location",
        ),
        "general",
        {F.DISPATCH: "uses"},
        writes=(f"{SITE_ANCHOR} *",),
    ),
    Setting(
        "site",
        _s(
            "timezone",
            "Site time zone",
            "The site's local time zone. Tariff periods and billing months follow its clock.",
            kind="text",
            depth="advanced",
        ),
        "general",
        {F.FINANCE: "uses"},
        writes=(f"{SOLVER_CONFIG} commercial.timezone",),
    ),
    # Reliability goal.
    Setting(
        "reliability",
        _s(
            "target_lole_h",
            "Allowed shortfall",
            "Hours per year the site may be short of supply.",
            unit="h/yr",
            aliases=("LOLE",),
        ),
        "reliability",
        {F.ADEQUACY: "needs"},
        writes=(
            f"{SOLVER_CONFIG} target_lole_h",
            f"{EH_STUDY} pack_overrides.target_lole_h",
        ),
    ),
    # Carbon-free energy target (DC study chain 24, services/solver/cfe_constraint.py).
    Setting(
        "reliability",
        _s(
            "min_cfe_share",
            "Carbon-free energy target",
            "The share of the site's use that carbon-free supply must meet in the same hour.",
            share=True,
            aliases=("CFE", "24/7 carbon-free", "hourly matching"),
        ),
        "operation",
        _DISPATCH,
        writes=(f"{SOLVER_CONFIG} min_cfe_share",),
    ),
    # Generator-contingency SCUC (DC study chain 22, services/solver/scuc.py).
    Setting(
        "reliability",
        _s(
            "scuc",
            "Cover the loss of a unit",
            "Keep enough response online that losing the largest unit, battery or grid import is covered.",
            kind="bool",
            aliases=("SCUC", "N-1 generation", "security-constrained unit commitment"),
        ),
        "operation",
        _DISPATCH,
        writes=(f"{SOLVER_CONFIG} scuc",),
        default=False,
    ),
    Setting(
        "reliability",
        _s(
            "scuc_contingencies",
            "Losses to cover",
            "The units, batteries or grid links whose loss must be covered. Empty: the largest of each.",
            kind="list",
            depth="advanced",
        ),
        "operation",
        _DISPATCH,
        writes=(f"{SOLVER_CONFIG} scuc_contingencies",),
    ),
    Setting(
        "reliability",
        _s(
            "scuc_response_min",
            "Response time",
            "How soon the rest of the fleet must make up a lost unit's output.",
            unit="min",
            depth="advanced",
        ),
        "operation",
        _DISPATCH,
        writes=(f"{SOLVER_CONFIG} scuc_response_min",),
        default=10.0,
    ),
    # Normal and emergency co-optimisation (DC study chain 26, services/solver/contingency_dispatch.py).
    Setting(
        "reliability",
        _s(
            "contingency_scenarios",
            "Normal and emergency events",
            "Events the plan must also ride through, each with how often it happens and how long it lasts. "
            "Empty: normal operation only.",
            kind="list",
            depth="advanced",
            aliases=("contingency scenarios", "emergency mode", "co-optimisation"),
        ),
        "operation",
        _DISPATCH,
        writes=(f"{SOLVER_CONFIG} contingency_scenarios",),
    ),
    # Reserve products (DC study chain 23, services/solver/operating_reserve.py).
    Setting(
        "reliability",
        _s(
            "reserve_fast_share",
            "Fast reserve share",
            "The share of the operating reserve that must be delivered within seconds. Empty or 0: no fast reserve.",
            share=True,
            depth="advanced",
        ),
        "operation",
        _DISPATCH,
        writes=(f"{SOLVER_CONFIG} reserve_fast_share",),
    ),
    Setting(
        "reliability",
        _s(
            "reserve_fast_response_s",
            "Fast reserve response time",
            "How soon fast reserve must be delivered.",
            unit="s",
            depth="advanced",
        ),
        "operation",
        _DISPATCH,
        writes=(f"{SOLVER_CONFIG} reserve_fast_response_s",),
        default=10.0,
    ),
    Setting(
        "reliability",
        _s(
            "reserve_fast_duration_min",
            "Fast reserve duration",
            "How long a battery must sustain its fast reserve.",
            unit="min",
            depth="advanced",
        ),
        "operation",
        _DISPATCH,
        writes=(f"{SOLVER_CONFIG} reserve_fast_duration_min",),
        default=10.0,
    ),
    Setting(
        "reliability",
        _s(
            "reserve_spinning_response_min",
            "Spinning reserve response time",
            "How soon spinning reserve must be delivered. A unit holds no more than it can ramp in this time.",
            unit="min",
            depth="advanced",
        ),
        "operation",
        _DISPATCH,
        writes=(f"{SOLVER_CONFIG} reserve_spinning_response_min",),
        default=10.0,
    ),
    Setting(
        "reliability",
        _s(
            "reserve_spinning_duration_min",
            "Spinning reserve duration",
            "How long a battery must sustain its spinning reserve.",
            unit="min",
            depth="advanced",
        ),
        "operation",
        _DISPATCH,
        writes=(f"{SOLVER_CONFIG} reserve_spinning_duration_min",),
        default=60.0,
    ),
    # Demand response.
    Setting(
        "demand_response",
        _s(
            "dsr_share_of_load",
            "Demand-response volume",
            "The share of each bus's peak load that may be shed on request.",
            share=True,
            aliases=("DSR", "demand response"),
        ),
        "operation",
        _DISPATCH,
        writes=(f"{SOLVER_CONFIG} dsr_share_of_load",),
        default=0.0,
    ),
    Setting(
        "demand_response",
        _s(
            "dsr_price_eur_per_mwh",
            "Demand-response price",
            "What each unit of load shed on request costs.",
            unit="€/MWh",
        ),
        "running_cost",
        _DISPATCH,
        writes=(f"{SOLVER_CONFIG} dsr_price_eur_per_mwh",),
        default=0.0,
    ),
    # Optimisation levers (models/energy_hub.py OptimizationLevers): per-run overrides of the archetype pack.
    Setting(
        "levers",
        _s(
            "sizing",
            "Size the assets",
            "The study sizes the assets rather than keeping today's sizes.",
            kind="bool",
            depth="advanced",
        ),
        "investment",
        {F.EXPANSION: "uses"},
        default=True,  # not a per-run override: the archetype pack sets it
    ),
    Setting(
        "levers",
        _s(
            "redundancy",
            "Redundancy",
            "The study may add spare units so one failure loses no supply.",
            kind="bool",
            depth="advanced",
        ),
        "investment",
        {F.EXPANSION: "uses", F.ADEQUACY: "uses"},
        writes=(f"{EH_STUDY} pack_overrides.levers.redundancy",),
        default=False,
    ),
    Setting(
        "levers",
        _s(
            "import_cap",
            "Import capacity",
            "The study may change how much the site may draw from the grid.",
            kind="bool",
            depth="advanced",
        ),
        "investment",
        {F.EXPANSION: "uses"},
        writes=(f"{EH_STUDY} pack_overrides.levers.import_cap",),
        default=False,
    ),
    Setting(
        "levers",
        _s(
            "storage_duration",
            "Battery duration",
            "The study may change how many hours the battery holds.",
            kind="bool",
            depth="advanced",
        ),
        "investment",
        {F.EXPANSION: "uses"},
        writes=(f"{EH_STUDY} pack_overrides.levers.storage_duration",),
        default=False,
    ),
    Setting(
        "levers",
        _s(
            "import_energy",
            "Import energy",
            "The study may change how much energy the site buys in a year.",
            kind="bool",
            depth="advanced",
        ),
        "investment",
        {F.EXPANSION: "uses"},
        writes=(f"{EH_STUDY} pack_overrides.levers.import_energy",),
        default=False,
    ),
    # Load growth (homer-parity 04a; the words of #1604 and services/solver/load_growth.py).
    Setting(
        "load_growth",
        _s(
            "load_growth_pct_per_year",
            "Load growth",
            "How fast each energy type's demand grows per year. It must be more than minus 100 %.",
            unit="%/yr",
            aliases=("demand growth",),
        ),
        "operation",
        _DISPATCH,
        writes=(f"{SOLVER_CONFIG} load_growth_pct_per_year",),
    ),
    Setting(
        "load_growth",
        _s(
            "load_growth_base_year",
            "Growth from year",
            "The year growth counts from. Required with a growth rate, and not after the first period.",
            kind="int",
            required=True,
        ),
        "operation",
        _DISPATCH,
        writes=(f"{SOLVER_CONFIG} load_growth_base_year",),
    ),
    Setting(
        "load_growth",
        _s(
            "load_scalers",
            "Load multiplier",
            "Scales every load in a period. 1 leaves it unchanged.",
            unit="×",
        ),
        "operation",
        _DISPATCH,
        writes=(f"{SOLVER_CONFIG} load_scalers",),
    ),
    Setting(
        "load_growth",
        _s(
            "load_scalers_by_carrier",
            "Load multiplier per energy type",
            "Scales one energy type's load in a period. 1 leaves it unchanged.",
            unit="×",
            depth="advanced",
        ),
        "operation",
        _DISPATCH,
        writes=(f"{SOLVER_CONFIG} load_scalers_by_carrier",),
    ),
    # Load profile generator (services/profile_gen/load_archetypes.py); the frontend's words (plainNames.ts).
    Setting(
        "load_profile",
        _s(
            "holidays",
            "Holiday dates",
            "Days the site runs as on a Sunday.",
            kind="list",
        ),
        "operation",
        {F.DISPATCH: "uses"},
        writes=(f"{LOAD_GENERATE} params.holidays",),
    ),
    Setting(
        "load_profile",
        _s(
            "timezone",
            "Time zone",
            "The clock the profile's hours follow.",
            kind="text",
            depth="advanced",
        ),
        "operation",
        {F.DISPATCH: "uses"},
        writes=(f"{LOAD_GENERATE} params.timezone",),
    ),
    Setting(
        "load_profile",
        _s(
            "seasonal_amplitude",
            "Seasonal swing",
            "How far demand moves between summer and winter.",
            share=True,
        ),
        "operation",
        {F.DISPATCH: "uses"},
        writes=(f"{LOAD_GENERATE} params.seasonal_amplitude",),
        default=0.0,
    ),
    Setting(
        "load_profile",
        _s(
            "noise",
            "Random variation",
            "Hour-to-hour randomness added to the profile.",
            share=True,
            depth="advanced",
        ),
        "operation",
        {F.DISPATCH: "uses"},
        writes=(f"{LOAD_GENERATE} params.noise",),
        default=0.0,
    ),
    Setting(
        "load_profile",
        _s(
            "seed",
            "Random seed",
            "Fixes the random variation so a rerun gives the same profile.",
            kind="int",
            depth="detail",
        ),
        "operation",
        {F.DISPATCH: "uses"},
        writes=(f"{LOAD_GENERATE} params.seed",),
    ),
    Setting(
        "load_profile",
        _s(
            "shifts",
            "Shifts per day",
            "How many shifts an industrial site runs: one, two, three or around the clock.",
            kind="enum",
            options=("1", "2", "3", "continuous"),
            options_plain=("One", "Two", "Three", "Around the clock"),
        ),
        "operation",
        {F.DISPATCH: "uses"},
        writes=(f"{LOAD_GENERATE} params.shifts",),
        default=2,
    ),
    Setting(
        "load_profile",
        _s(
            "base_share",
            "Always-on share",
            "The share of peak demand that runs outside shifts.",
            share=True,
        ),
        "operation",
        {F.DISPATCH: "uses"},
        writes=(f"{LOAD_GENERATE} params.base_share",),
        default=0.25,
    ),
    Setting(
        "load_profile",
        _s(
            "saturday_operation",
            "Runs on Saturdays",
            "The site works Saturdays as a weekday.",
            kind="bool",
        ),
        "operation",
        {F.DISPATCH: "uses"},
        writes=(f"{LOAD_GENERATE} params.saturday_operation",),
        default=False,
    ),
    Setting(
        "load_profile",
        _s(
            "shutdown_weeks",
            "Shutdown weeks",
            "Calendar weeks the site stands still.",
            kind="list",
        ),
        "operation",
        {F.DISPATCH: "uses"},
        writes=(f"{LOAD_GENERATE} params.shutdown_weeks",),
    ),
    # Grid study (island operation and the grid-code check).
    Setting(
        "grid_study",
        _s(
            "scenarios",
            "Island scenarios",
            "Which ways of leaving the grid the island study tests.",
            kind="enum_list",
            **_opts(ISLAND_SCENARIOS),
        ),
        "reliability",
        {F.GRID_COMPLIANCE: "uses", F.ADEQUACY: "uses"},
        writes=(f"{ISLAND_STUDY} scenarios",),
    ),
    Setting(
        "grid_study",
        _s(
            "control",
            "Control mode",
            "How each unit's inverter behaves when the site runs as an island.",
            kind="enum",
            depth="advanced",
            **_opts(CONTROL_MODES),
        ),
        "electrical",
        {F.GRID_COMPLIANCE: "uses"},
        # Held per unit in the island sidecar (`units.<unit>.control`) inside the free-form `config` /
        # `patch` bodies, which stay gap lines until the sidecar is typed.
    ),
    Setting(
        "grid_study",
        _s(
            "cable_derating",
            "Usable cable current",
            "The share of a library cable's rated current the campus study may use, for how the cables are laid.",
            share=True,
            depth="advanced",
        ),
        "electrical",
        {F.LOAD_FLOW: "uses"},
        writes=(f"{CAMPUS_RUN} cable_derating",),
        default=0.8,
    ),
    Setting(
        "grid_study",
        _s(
            "cable_voltage_drop_pct",
            "Voltage drop allowed",
            "The voltage drop the campus study allows along one library cable, percent.",
            unit="%",
            depth="advanced",
        ),
        "electrical",
        {F.LOAD_FLOW: "uses"},
        writes=(f"{CAMPUS_RUN} cable_voltage_drop_pct",),
        default=3.0,
    ),
    Setting(
        "grid_study",
        _s(
            "cable_load_pf",
            "Load power factor for the voltage drop",
            "The power factor the campus study takes for a cable's load when it works out the voltage drop.",
            depth="advanced",
        ),
        "electrical",
        {F.LOAD_FLOW: "uses"},
        writes=(f"{CAMPUS_RUN} cable_load_pf",),
        default=0.95,
    ),
    Setting(
        "grid_study",
        _s(
            "fault_duration_s",
            "Fault duration",
            "How long a fault lasts until it is cleared: it sets the heat a cable and the switchgear must withstand.",
            unit="s",
            depth="advanced",
        ),
        "electrical",
        {F.LOAD_FLOW: "uses"},
        writes=(f"{CAMPUS_RUN} fault_duration_s",),
        default=1.0,
    ),
    Setting(
        "grid_study",
        _s(
            "switchgear_rated_duration_s",
            "Rated short-time duration",
            "The time the switchgear's short-time current rating holds for.",
            unit="s",
            depth="advanced",
        ),
        "electrical",
        {F.LOAD_FLOW: "uses"},
        writes=(f"{CAMPUS_RUN} switchgear_rated_duration_s",),
        default=1.0,
    ),
    Setting(
        "grid_study",
        _s(
            "breaking_current_factor",
            "Breaking-current factor",
            "The share of the initial fault current that is left when the breaker opens; 1 is the safe side.",
            depth="advanced",
        ),
        "electrical",
        {F.LOAD_FLOW: "uses"},
        writes=(f"{CAMPUS_RUN} breaking_current_factor",),
        default=1.0,
    ),
    Setting(
        "grid_study",
        _s(
            "fault_heat_factor",
            "Heat factor of the fault current",
            "The share of the initial fault current's heat that lasts over the whole fault, for cables and switchgear; 1 is the safe side.",
            depth="advanced",
        ),
        "electrical",
        {F.LOAD_FLOW: "uses"},
        writes=(f"{CAMPUS_RUN} fault_heat_factor",),
        default=1.0,
    ),
    Setting(
        "grid_code",
        _s(
            "grid_code_profile",
            "Grid code",
            "The connection rules the site is checked against.",
            kind="text",
        ),
        "electrical",
        {F.GRID_COMPLIANCE: "needs"},
        # GRID-04: the project's setting (its own route); the run's body may still name it, held to it.
        writes=(f"{GRID_CODE_PUT} profile", f"{CAMPUS_RUN} profile"),
        default="eu_rfg_dcc_ce",
    ),
    Setting(
        "grid_code",
        _s(
            "grid_code_document",
            "Grid-code document",
            "An uploaded grid-code text the check reads its limits from.",
            kind="file",
            depth="advanced",
        ),
        "source",
        {F.GRID_COMPLIANCE: "uses"},
    ),
    # DC 13 S2b: the data-centre cooling plant (`models.flex_archetypes.CoolingPlantSpec`, defaults
    # there). Written whole as `cooling` on PUT /api/campus-electrical/{name}/dc-load, whose body is
    # untyped, so no `writes` (the coverage test walks typed bodies only).
    Setting(
        "dc_cooling",
        _s(
            "type",
            "Cooling",
            "How the plant rejects heat: dry coolers, or evaporative with water use.",
            kind="enum",
            **_opts(
                (("dry", "Dry coolers"), ("evaporative", "Evaporative (uses water)"))
            ),
        ),
        "operation",
        {F.DISPATCH: "uses", F.FINANCE: "uses"},
        default="dry",
    ),
    Setting(
        "dc_cooling",
        _s(
            "chiller_mw_th",
            "Chiller capacity",
            "The chiller plant's cooling capacity; blank sizes it to the peak IT heat.",
            unit="MW (thermal)",
        ),
        "size_limits",
        {F.DISPATCH: "uses", F.FINANCE: "uses"},
    ),
    Setting(
        "dc_cooling",
        _s(
            "cop_design",
            "Chiller efficiency (COP)",
            "Heat removed per unit of electricity, at and below the design temperature.",
        ),
        "operation",
        {F.DISPATCH: "uses", F.FINANCE: "uses"},
        default=5.0,
    ),
    Setting(
        "dc_cooling",
        _s(
            "cop_design_temp_c",
            "COP holds up to",
            "The heat-rejection temperature up to which the COP holds.",
            unit="°C",
            depth="advanced",
        ),
        "operation",
        {F.DISPATCH: "uses", F.FINANCE: "uses"},
        default=25.0,
    ),
    Setting(
        "dc_cooling",
        _s(
            "cop_slope_per_k",
            "COP drop per degree above",
            "How much the COP falls per degree above that temperature.",
            unit="per °C",
            depth="advanced",
        ),
        "operation",
        {F.DISPATCH: "uses", F.FINANCE: "uses"},
        default=0.12,
    ),
    Setting(
        "dc_cooling",
        _s(
            "cop_min",
            "Lowest COP",
            "The COP never falls below this.",
            depth="advanced",
        ),
        "operation",
        {F.DISPATCH: "uses", F.FINANCE: "uses"},
        default=2.0,
    ),
    Setting(
        "dc_cooling",
        _s(
            "free_cooling_below_c",
            "Free cooling below",
            "At or below this temperature the fans cool without the chillers.",
            unit="°C",
        ),
        "operation",
        {F.DISPATCH: "uses", F.FINANCE: "uses"},
        default=12.0,
    ),
    Setting(
        "dc_cooling",
        _s(
            "free_cooling_fan_mw_e_per_mw_th",
            "Free-cooling fan power",
            "Fan electricity per unit of cooling in free-cooling hours.",
            unit="MW per MW of cooling",
            depth="advanced",
        ),
        "operation",
        {F.DISPATCH: "uses", F.FINANCE: "uses"},
        default=0.04,
    ),
    Setting(
        "dc_cooling",
        _s(
            "storage_mwh_th",
            "Storage size",
            "Chilled-water storage; 0 means none.",
            unit="MWh (thermal)",
        ),
        "size_limits",
        {F.DISPATCH: "uses", F.FINANCE: "uses"},
        default=0.0,
    ),
    Setting(
        "dc_cooling",
        _s(
            "storage_loss_per_h",
            "Storage loss",
            "Share of the stored cold lost each hour.",
            share=True,
            depth="advanced",
        ),
        "operation",
        {F.DISPATCH: "uses", F.FINANCE: "uses"},
        default=0.005,
    ),
    Setting(
        "dc_cooling",
        _s(
            "water_l_per_mwh_th",
            "Water per MWh of heat rejected",
            "Evaporative only: litres of water per MWh of heat rejected.",
            unit="L/MWh (thermal)",
            depth="advanced",
        ),
        "operation",
        {F.DISPATCH: "uses", F.FINANCE: "uses"},
        default=1800.0,
    ),
    Setting(
        "dc_cooling",
        _s(
            "wet_bulb_depression_k",
            "Wet bulb below air temperature by",
            "Evaporative only: how far the wet bulb sits below the air temperature.",
            unit="°C",
            depth="advanced",
        ),
        "operation",
        {F.DISPATCH: "uses", F.FINANCE: "uses"},
        default=8.0,
    ),
    Setting(
        "dc_cooling",
        _s(
            "water_price_eur_per_m3",
            "Water price",
            "Evaporative only: the price of water.",
            unit="€/m³",
        ),
        "running_cost",
        {F.DISPATCH: "uses", F.FINANCE: "uses"},
        default=2.0,
    ),
)

#: Body fields of the settings routes that are server-owned, each with its reason (spec §3.5).
NOT_OFFERED_SETTINGS: dict[str, str] = {
    f"{SOLVER_CONFIG} load_scalers_derived": "engine-internal: the server derives it from the growth rate; a sent value is dropped.",
    # REAL-RATE-1: "nominal" only marks a project from before it.
    f"{SOLVER_CONFIG} annuity_rate_basis": "not a free choice: a new project sizes at the real rate, and an older one gets a button on the rates card to change to it.",
    # DC chain 10 (DC-CHAIN-D5): the linked-day time base of the sizing loop's reduced rounds. Its Expert
    # control (method, linkage on or off) lands with the time-base fidelity view (DC chain 12).
    f"{SOLVER_CONFIG} lf_time_base": "not offered yet: the sizing loop's linked-day time base gets its Expert control with DC chain 12.",
    f"{SOLVER_CONFIG} lf_linkage": "not offered yet: the linked-day SOC linkage gets its Expert control with DC chain 12.",
    f"{SOLVER_CONFIG} lf_day_selection": "not offered yet: the linked-day selection (medoid or peak load) gets its Expert control with DC chain 12.",
    # DC chain 20: the firm-power rule's settings. The solver reads them; their control and results view
    # land with the follow-up that wires the firm-power facts and the cost split into the app.
    f"{SOLVER_CONFIG} firm_power_k": "not offered yet: the firm-power N-k gets its control with the DC chain 20 results follow-up.",
    f"{SOLVER_CONFIG} firm_power_availability_target": "not offered yet: the firm-power availability target gets its control with the DC chain 20 results follow-up.",
    f"{SOLVER_CONFIG} firm_power_bess_duration_h": "not offered yet: the battery duration firm power credits gets its control with the DC chain 20 results follow-up.",
    f"{SOLVER_CONFIG} firm_power_unit_mw": "not offered yet: the per-asset unit ratings for firm power get their control with the DC chain 20 results follow-up.",
    f"{SOLVER_CONFIG} design_goal": "not offered yet: the goal of the integrated design, a list of targets, gets its page with the integrated design.",
    # DC chain 31: matched by the `PATCH .../scenario` prefix, but not a project setting.
    "PATCH /api/projects/{name}/scenario-bundle/forks/{slot} *": "not a project setting: one scenario fork's overrides, edited in the scenario bundle manager (DC chain 31).",
    # DC chain 12 slice 12b: matched by the `POST .../island` prefix, but not a project setting.
    "POST /api/campus-electrical/{name}/island/control-strategy/apply digest": "not a project setting: the confirm card's staleness token, echoed back so a changed recommendation is refused (DC chain 12b).",
    # LG-03: a Library series ref's bound semantic record (version and hash) is a pin,
    # set when a record is bound to the series, never typed in. The writer lands in LG-03 PR2.
    f"{SOLVER_CONFIG} commercial.export_price_ref.semantics.version": "a Library pin, not a setting: the version of the semantic record bound to the series (LG-03).",
    f"{SOLVER_CONFIG} commercial.export_price_ref.semantics.hash": "a Library pin, not a setting: the hash of the semantic record bound to the series (LG-03).",
    f"{SOLVER_CONFIG} commercial.import_price_ref.semantics.version": "a Library pin, not a setting: the version of the semantic record bound to the series (LG-03).",
    f"{SOLVER_CONFIG} commercial.import_price_ref.semantics.hash": "a Library pin, not a setting: the hash of the semantic record bound to the series (LG-03).",
    f"{SOLVER_CONFIG} commercial.grid_cfe_share_ref.semantics.version": "a Library pin, not a setting: the version of the semantic record bound to the series (LG-03).",
    f"{SOLVER_CONFIG} commercial.grid_cfe_share_ref.semantics.hash": "a Library pin, not a setting: the hash of the semantic record bound to the series (LG-03).",
    f"{SOLVER_CONFIG} commercial.connection.envelope.semantics": "a Library pin, not a setting: the semantic record bound to the envelope series (LG-03).",
}

#: FLOW_TARGET_WORDS keys (frontend/src/catalogue/fieldWords.ts) that name no single entry, with the reason.
FIELD_LABEL_KEYS_NOT_ENTRIES: dict[str, str] = {
    "connection_limit": "the grid-import link's size: the link capacity entry, under the connection card's word.",
    "business_case": "a whole Results section (the business case inputs), not one parameter.",
    "variants": "the project variants list, not a parameter.",
}


def eh_custom_columns() -> dict[str, dict[str, str]]:
    """`models.energy_hub.EH_CUSTOM_COLUMNS`: class → {column: kind}, in the rows' order."""
    out: dict[str, dict[str, str]] = {}
    for s in SETTINGS:
        if s.eh_kind:
            out.setdefault(s.scope, {})[s.spec.key] = s.eh_kind
    return out
