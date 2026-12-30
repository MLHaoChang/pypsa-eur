"""The campus study as the backend sees it (plan C2).

A campus study is separate from the case39 year study. It runs no unit
commitment, no N-2 and no PSS/E handoff. It takes two inputs:

* a **solved capacity-expansion project** (``network.nc``), the assets and
  their hourly dispatch per investment period;
* a **campus description** (``gridspine.ingest.campus``), the electrical
  plant between those assets and the grid.

From these it prepares a run directory that the ranking (C3) and the sizing
(C4) read:

``campus.yaml``
    The campus exactly as used.
``campus_hourly.csv``, ``campus_pcc.csv``
    The hourly tables (``gridspine.schema.campus``).
``campus_manifest.json``
    Both inputs by sha256, the periods and the unit count. A later stage can
    then recognise a run whose project or campus has changed since. Also the
    study horizon (plan C14): ``period_weightings``, the project's
    investment-period weightings in years (null where it gives none),
    ``period_years``, the span of each period they give
    (``campus_invest.period_spans``: a missing one is the gap between
    periods; a single period spans one year), and ``period_years_source``.

``rank_campus`` then ranks the prepared hours (``gridspine.ranking.campus``).
It writes ``campus_metrics.csv`` and ``campus_selected.csv``, one row per
selected (period, hour), with its reasons joined by ``;``.

``island_frequency_campus`` runs the island frequency check (plan I6,
``gridspine.static.frequency``) on a ranked run with island data: E1–E6 at
every hour of the plan (``campus_freq_events.csv``,
``campus_freq_losses.csv``, ``campus_freq_bridge.csv``,
``campus_freq_planned.csv``, ``campus_freq_ups.csv``), with a summary
(``campus_freq_summary.json``) that names the failing hours and those that
could not be judged. At an hour whose
solved PCC tie is open (``campus_pcc.csv`` ``tie_open``) there is no
islanding step: E1 reads "not applicable: tie open" with an empty ``ok``
and the GFM bridge is not judged; the summary names those hours
(``tie_open_hours``), and when they are every hour, says E1 and the
bridge were not evaluated (``e1_bridge_note``). At such an hour, and at the
moment the grid opens (E1), only the genset units that run count
(``frequency.RUNNING_RULE``); the later events of an hour with the tie closed
count every built unit. E3 trips the source that loses the most power, of a
genset of known unit size one unit; the loss of a whole genset at once is a
table of its own (``campus_freq_whole_genset.csv``) that decides nothing.
``psse_campus``
writes the PSS/E handoff (plan I8, ``gridspine.handoff.campus_bundle``), one
bundle per island critical hour, under ``psse/``. ``cuts_campus`` then
derives I7's frequency cuts for the hub (``campus_freq_cuts.csv``,
``gridspine.static.frequency.propose_cuts``): the inertia, headroom and droop
gain each failing hour needs, for the user to apply (plan Q6).

``island_static_campus`` runs the island steady state and short circuit at
the same hours (plan I4, I5, I5b, ``gridspine.static.island_hours``): the
island flow after the gensets join (``campus_island_flow*.csv``), and the
fault levels, relays, unbalanced faults, earth reference and earth-fault
relays as the island forms and once it is steady (``campus_island_sc.csv``,
``campus_island_relays*.csv``, ``campus_island_sc_unbalanced.csv``,
``campus_island_earth*.csv``), with a summary
(``campus_island_summary.json``) of what fails.

``size_campus`` solves every hour of the run, not the ranked ones alone (E9-01), intact and transformer N-1
(``gridspine.static.campus_flow``). It writes the per-hour results
(``campus_lf_trafo.csv``, ``campus_lf_bus.csv`` and ``campus_lf_pcc.csv``,
with a ``case`` column; ``campus_lf_series_cap.csv`` too when the campus
has a series capacitor, GC-01f) and the transformer sizing
(``campus_sizing_trafo.csv``). It also corrects every hour into
the PCC reactive band (``gridspine.static.campus_reactive``), writing
``campus_reactive.csv``, the compensation sizing
(``campus_sizing_compensation.csv``), and the requirement it applied
(``campus_requirement.json``).
- The band comes from the grid-code profile, or from the study's
  connection-agreement power factor.
- Its P_ref is the campus file's ``p_connection_mw``, or else the year's
  peak import. The requirement records which one was used.
Every size, verdict and count is read from every hour; the transformer and
bus tables then keep the hours that matter, and
``campus_hours.json`` says how many rows are left out
(``gridspine.static.campus_hours``). ``campus_study_hours.csv`` holds the
ranked hours and the worst ones of the sizing, for the investment below.
Finally it runs IEC 60909 at every bus for each period, with the units
installed in that period energised, against any switchgear ratings
(``campus_short_circuit.csv``, ``gridspine.static.campus_sc``), and
assembles the PCC compliance report (``campus_compliance.csv``,
``gridspine.static.campus_compliance``) against the chosen profile.

``invest_campus`` then buys the electrical assets (plan C8,
``gridspine.static.campus_invest``): least cost from the asset library (the
shipped one, or a project's copy), every choice re-checked by AC load flow at
every hour of the solved network and every case (E9-01). A run whose tables
lack an hour is refused. It recomputes part one's sizing from the
prepared and ranked run, with the same profile and power factor as
``size_campus``; without the sizing's table it takes the ranked hours of
``campus_selected.csv`` alone. It writes:

``campus_investment.csv``
    One row per need and purchase: library id, kind, units, length, the
    period it is invested in, capex, opex and annualised cost, existing,
    status (``chosen``, ``kept``, ``not_needed``, ``unresolved``), the reason
    and the ``action`` (``buy``, ``add``, ``keep``, ``replace``; plan C13;
    ``renew``, plan C14). Units added next to an existing transformer group
    give two rows: the kept units (``keep``) and the new ones (``add``),
    whose reason names the units they join and any assumption (an unknown
    vector group). Plan C14: an asset whose life ends inside the horizon is
    bought again like for like (``renew`` rows), an existing one from its
    ``commissioning_year`` (or mid-life at the first period, assumed);
    ``purchase`` (0 for a kept existing asset), ``build_year``,
    ``service_to``, ``replaces`` and ``lineage`` tie the purchases of one
    asset together, and ``commissioned`` / ``commissioned_source`` say when
    an existing one went into service and how that is known.
``campus_cost.csv``
    The capex invested and the annualised electrical cost, per period; the
    capex is every purchase made in the period's span, and
    ``capex_replacement_eur`` the part of it that buys again (plan C14).
``campus_invested.yaml``
    The campus file with the chosen assets, valid for ``load_campus``.
``campus_compliance_invested.csv``
    The compliance as is and with the assets, the latter a re-solved AC
    result, plus the cable loading.
``campus_invest_history.csv``
    Every escalation: iteration, need, from, to, the failing check.
``campus_invest_dispatch.csv``
    The reactive dispatch per hour: inverters, STATCOMs, steps.
``campus_invest_scope.json``
    Who buys the PCC switchgear (``pcc_switchgear``), the rules a unit
    added next to existing transformers had to meet (``parallel``,
    ``ParallelRules.scope``: tolerances tagged assumed), who moves the
    PCC transformer's taps (``pcc_tap_control``, plan C15), and the study
    horizon (``horizon``, plan C14: the span of each period, where it came
    from, the horizon's end and the notes: assumed spans and commissioning
    years, overdue and unpriced replacements, and that replacements are
    reported, not ranked). ``hours_total`` and
    ``hours_judged`` are the hours due and judged and ``hours_rule`` the mark of a result judged at every hour; one without
    it is from before and reads as out of date.
``campus_invest_taps.csv``
    The tap of every transformer with tap data, per hour and case
    of the re-check (plan C15, ``gridspine.static.campus_taps``): ``period,
    hour, case, transformer, group, tap_pos, ratio_pct, moved_by``. The
    study moves the on-load taps where a campus voltage is out of its band,
    per hour and per case (an N-1 case after the tap changers have acted,
    the Q dispatch held); ``moved_by`` is the change from the file's
    position, ``ratio_pct`` the ratio against the rated one. Header only
    when no transformer has tap data.

``invest_campus(..., method="milp")`` chooses the assets jointly instead
(plan C11, ``gridspine.static.campus_milp``), warm-started from the
least-cost pick, and writes the same files, plus those below. It optimises
over some of the hours and checks its choice at every one; the worst failing
hours join and it chooses again (``gridspine.static.campus_joint``). Where no
round holds at every hour, the least-cost choice is kept.

``campus_milp_history.csv``
    One row per iteration of the loop: cost, AC feasibility, worst
    violation and linearisation error, Delta, beta, rho, accepted, slack.
``campus_milp_comparison.csv``
    Per need, C8's choice and cost against the MILP's.

``ASSET_LIBRARY_PATH`` (the shipped library) and ``load_asset_library`` are
re-exported, so that a backend keeping a project's own copy needs nothing
but this module.

``draft_from_project`` is the "generate" step. ``check_campus``,
``grid_code_profiles`` and ``SizingCriteria`` complete the seam the backend
uses, since pypsa-gui reaches gridspine through ``drivers`` and ``schema``
only. It drafts a campus from the
saved project, for the user to edit before ``prepare_campus``.

A study may be held to a project's own grid-code profile (plan C10): one
YAML file per profile in a directory, passed as ``extra_dirs`` to
``grid_code_profiles`` and as ``profile_dirs`` to ``size_campus``. The
grid-code functions the backend needs for its drafts (``validate_profile``,
``confirm_limit``, ``unconfirmed``, ``uncovered_kv_ranges``, ``load_grid_code``,
``PROFILE_ID``) are
re-exported here for the same reason.

Everything is validated before anything is written: the campus is built,
the tables are made and checked, and only then do the files land. Each file
is replaced atomically, so a refused campus leaves the run as it was.
"""

import dataclasses
import hashlib
import json
import logging
import math
import os
import shutil
import tempfile
import uuid
from concurrent.futures.process import BrokenProcessPool
from pathlib import Path
from typing import NamedTuple

import pandas as pd
import yaml

from gridspine.ingest.campus import Campus, build_campus
from gridspine.ingest.harmonic_sources import (
    HARMONIC_RULE,
    harmonic_units,
    synchronous_generation,
)  # noqa: F401  (the GUI reads it here)
from gridspine.ingest.load_pf import (
    pf_on_loads,
    refuse_unusable_demand,
    stated_demands,
    with_project_pf,
)
from gridspine.netcdf_lock import netcdf_lock
from gridspine.producers.campus import (  # noqa: F401  (the GUI reads not_built and the *_by_pypsa_name maps through here)
    CampusDraft,
    campus_hourly,
    check_connections,
    draft_campus,
    is_solved,
    not_built,
    period_weightings,
    rated_mva,
    unit_id_by_pypsa_name,
    units_by_pypsa_name,
    unstated_connections,
    unstated_reason,
)
from gridspine.producers.pypsa_nodal import load_solved_network
from gridspine.ranking.campus import campus_metrics, island_metrics, select_campus_hours
from gridspine.drivers.freshness import JUDGING_RULES
from gridspine.schema.campus import (
    HOURLY_CSV,
    P_TOL_MW,
    PCC_CSV,
    TIE_OPEN_TOL_MW,
    validate_hourly,
    validate_pcc,
)
from gridspine.schema.contracts import ContractError
from gridspine.schema.refusal import load_yaml
from gridspine.schema.sources import is_assumed
from gridspine.schema.switches import (
    refuse_beside_island,
    refuse_built,
    refuse_switches,
)
from gridspine.static.cable_r import BASIS_NOTE, with_basis
from gridspine.static.campus_flow import (
    SERIES_CAP_COLUMNS,
    PreparedFlows,
    SizingCriteria,
    held_transformers,
    size_transformers,
    solve_cases,
    trafo_groups,
)
from gridspine.static.campus_reactive import (
    ibr_q_capability,
    ibr_q_curve,
    reactive_need,
    requirement_from,
    size_compensation,
    supplier_rating,
)
from gridspine.static.campus_compliance import (
    OPEN_TIE_CLAUSE,
    Supply,
    campus_compliance,
    require_solved,
)
from gridspine.static.campus_invest import (
    HourRun,
    ParallelRules,
    period_spans,
    select_assets,
    unsolved_hours,
)
from gridspine.static.campus_joint import JointLimit, select_joint
from gridspine.static.campus_load_pf import COLUMNS as LOAD_PF_COLUMNS
from gridspine.static.campus_load_pf import (
    demand_table,
    leading_left_out,
    load_pf_cases,
    withhold_leading,
)
from gridspine.static import every_hour
from gridspine.static.campus_ratings import (
    CableAssumptions,
    SwitchgearAssumptions,
    assumptions_table,
    choose_cable,
    choose_switchgear,
    join_flags,
    bus_thermal_currents,
    cable_ith_ka,
)
from gridspine.static.campus_sc import (
    NO_SUPPLY_ANYWHERE,
    campus_fault_levels,
    position_fault_levels,
)
from gridspine.static.every_hour import HOURS_RULE, alike_hours, judge_hours
from gridspine.static.parallel import used
from gridspine.static.planning_hours import (
    FAIL,
    INTACT_UNSOLVED,
    LOAD_LOST_TOL_MW,
    PASS,
    not_judged_table,
    outage_table,
    period_hours,
)
from gridspine.static.switches import SWITCH_COLUMNS, at_connection_point, switched_over
from gridspine.static.campus_taps import PCC_TAP_CONTROL  # noqa: F401  (re-exported: the backend's seam)
from gridspine.templates.campus_assets import DEFAULT_PATH as ASSET_LIBRARY_PATH  # noqa: F401  (the backend's seam)
from gridspine.templates.campus_assets import load_asset_library
from gridspine.templates.grid_codes import (  # noqa: F401  (re-exported: the backend's seam)
    PROFILE_ID,
    SOURCES as GRID_CODE_SOURCES,
    confirm_limit,
    list_grid_codes,
    load_grid_code,
    reported_requirements,
    uncovered_kv_ranges,
    unconfirmed,
    validate_profile,
)

logger = logging.getLogger(__name__)

CAMPUS_YAML = "campus.yaml"
CAMPUS_MANIFEST = "campus_manifest.json"
#: Its key for ``unstated_connections``, written only when there are any.
UNSTATED = "unstated_connections"
#: The compliance checks whose result rests on how the flow splits over the two links of such a pair.
SPLIT_CHECKS = (
    "transformer_loading",
    "campus_voltage",
    "pcc_reactive",
    "pcc_q_band",
    "pcc_power_factor",
    "switch_loading",
    "cable_loading",
    "q_v_droop",
    "poc_pq_band",
)
#: The checks of a fault level, which two links in parallel make higher, never lower.
SPLIT_FAULT_CHECKS = ("switchgear", "switch_fault_level")
#: What a result says before the reason (``unstated_reason``): a pass that does not count, and a fail that stays.
UNJUDGED_NOTE = "Not judged: "
SPLIT_FAIL_NOTE = "The split of the flow over two links may be the only cause: "
#: The same on compensation that is bought: as one connection the site can need more or less of it.
SPLIT_SIZE_NOTE = "Sized for the flow over the links as drawn; the size can go up or down once this is stated: "
#: The same on a row of a screen that reads impedances and fault levels: a clear that does not count, and the rest.
SPLIT_BAYS_NOTE = (
    "Bays are counted for the links as drawn; there can be fewer once this is stated: "
)
SCREEN_UNJUDGED_NOTE = "Not judged: links that may be one connection count as two"
SCREEN_SPLIT_NOTE = (
    "Links that may be one connection count as two here, which may be the only cause"
)
SPLIT_FAULT_NOTE = "Links that may be one connection count as two here, which gives the higher fault level."
#: Between the reason and a row's own figures.
AS_DRAWN = " As drawn: "
METRICS_CSV = "campus_metrics.csv"
SELECTED_CSV = "campus_selected.csv"
#: The hours the steps after the sizing solve: the ranked ones and the worst of the sizing (``campus_hours``).
STUDY_HOURS_CSV = "campus_study_hours.csv"
#: How many hours the sizing judged per period, by which rule (``every_hour.HOURS_RULE``), and what its per-hour
#: tables leave out. A run without it is from before the sizing judged every hour (E9-01).
HOURS_JSON = "campus_hours.json"
DEFAULT_K = 3
LF_TRAFO_CSV = "campus_lf_trafo.csv"
LF_BUS_CSV = "campus_lf_bus.csv"
LF_PCC_CSV = "campus_lf_pcc.csv"
LF_LINE_CSV = "campus_lf_line.csv"
#: Each series capacitor's current per hour and case (GC-01f); written only for a campus with one.
LF_SERIES_CAP_CSV = "campus_lf_series_cap.csv"
#: Only for a campus with switches: each contact's current per hour and case, the fault levels of every switch
#: position, and each switch in the position where it is closest to its rated short-time current.
LF_SWITCH_CSV = "campus_lf_switch.csv"
SC_POSITIONS_CSV = "campus_sc_positions.csv"
SC_SWITCH_CSV = "campus_sc_switch.csv"
CABLE_SWITCH_BASIS = "The switches in their normal position; the load after switching over is not in the design current."
SWITCHGEAR_RATING_CSV = "campus_switchgear_rating.csv"
CABLE_RATING_CSV = "campus_cable_rating.csv"
RATING_ASSUMPTIONS_JSON = "campus_rating_assumptions.json"
#: The cases a cable's design current is the maximum over (``rate_campus``).
CABLE_DESIGN_BASIS = (
    "Every hour of the study, intact and every N-1 transformer outage. "
    "The study has no cable-outage case."
)
SIZING_TRAFO_CSV = "campus_sizing_trafo.csv"
REACTIVE_CSV = "campus_reactive.csv"
#: Each selected hour's reactive dispatch (steps and Mvar), which the hand-off files of the hour are written with.
REACTIVE_DISPATCH_JSON = "campus_reactive_dispatch.json"
SIZING_COMP_CSV = "campus_sizing_compensation.csv"
REQUIREMENT_JSON = "campus_requirement.json"
SHORT_CIRCUIT_CSV = "campus_short_circuit.csv"
COMPLIANCE_CSV = "campus_compliance.csv"
#: The reactive demands the project states on the campus loads, beside the file's power factors.
LOAD_DEMANDS_CSV = "campus_load_demands.csv"
#: In the manifest of a run whose ``prepare_campus`` wrote that table.
LOAD_DEMANDS_KEY = "load_demands"
#: IEEE 2800's IBR reactive capability, when the profile states it.
IBR_CAPABILITY_CSV = "campus_ibr_capability.csv"
IBR_Q_CURVE_CSV = "campus_ibr_q_curve.csv"
#: What the profile requires that a steady-state study cannot show.
REPORTED_REQUIREMENTS_JSON = "campus_reported_requirements.json"
#: The voltage-control step (plan GC-02): the PoC P-Q chart across voltage, the Q(V) droop in the load flow
#: and their scorecard rows.
POC_PQ_CSV = "campus_poc_pq.csv"
VOLTAGE_CONTROL_LF_CSV = "campus_voltage_control_lf.csv"
VOLTAGE_CONTROL_CSV = "campus_voltage_control.csv"
#: How the voltage-control step pairs IEC 60909's c with S_k'' (GK A2, GC-02 V1), stated in its droop row.
C_BRACKET_NOTE = "c_max on S_k''min / c_min on S_k''max (conservative bracket, not the IEC 60909 pairing)"
INVESTMENT_CSV = "campus_investment.csv"
COST_CSV = "campus_cost.csv"
INVESTED_YAML = "campus_invested.yaml"
COMPLIANCE_INVESTED_CSV = "campus_compliance_invested.csv"
INVEST_HISTORY_CSV = "campus_invest_history.csv"
INVEST_DISPATCH_CSV = "campus_invest_dispatch.csv"
INVEST_SCOPE_JSON = "campus_invest_scope.json"
INVEST_TAPS_CSV = "campus_invest_taps.csv"
FREQ_EVENTS_CSV = "campus_freq_events.csv"
FREQ_LOSSES_CSV = "campus_freq_losses.csv"
FREQ_BRIDGE_CSV = "campus_freq_bridge.csv"
FREQ_PLANNED_CSV = "campus_freq_planned.csv"
FREQ_UPS_CSV = "campus_freq_ups.csv"
#: E3 with every unit of a genset lost at once: shown, never a failing hour (owner, UNIT-TRIP-1).
FREQ_WHOLE_GENSET_CSV = "campus_freq_whole_genset.csv"
FREQ_SUMMARY_JSON = "campus_freq_summary.json"
FREQ_CUTS_CSV = "campus_freq_cuts.csv"
ISLAND_OUTAGE_CSV = "campus_island_outage.csv"  # does the site last the time asked (``static.outage_check``)
ISLAND_FUEL_JSON = "campus_island_fuel.json"  # what the plan says of the fuel; written beside the island tables
GFM_SETTINGS_JSON = "campus_gfm_settings.json"
#: How many processes the island checks ran on, by stage (``_record_workers``).
#: Kept out of ``CAMPUS_MANIFEST``, which is hashed as an input elsewhere:
#: the results do not depend on it.
WORKERS_JSON = "campus_workers.json"
PSSE_DIR = "psse"
#: ``island_static_campus``'s files, by ``IslandStatic`` table.
ISLAND_STATIC_CSV = {
    "flow": "campus_island_flow.csv",
    "flow_units": "campus_island_flow_units.csv",
    "flow_bus": "campus_island_flow_bus.csv",
    "flow_branch": "campus_island_flow_branch.csv",
    "sc": "campus_island_sc.csv",
    "relays": "campus_island_relays.csv",
    "relays_imax": "campus_island_relays_imax.csv",
    "unbalanced": "campus_island_sc_unbalanced.csv",
    "earth": "campus_island_earth.csv",
    "earth_relays": "campus_island_earth_relays.csv",
}
ISLAND_STATIC_SUMMARY_JSON = "campus_island_summary.json"
#: The keys of ``campus_freq_summary.json``, in order (plan I6c).
FREQ_SUMMARY_KEYS = (
    "label",
    "ledger",
    "scenarios",
    "island_hours",
    "hours_rule",
    "hours_total",
    "hours_judged",
    "not_judged_hours",
    "failing_hours",
    "bridge_failing_hours",
    "planned_infeasible_hours",
    "outage_failing_hours",
    "outage",
    "fuel",
    "outage_rule",
    "tie_open_hours",
    "e1_bridge_note",
    "governor_notes",
    "running_rule",
    "event_rule",
    "energy_assumed",
    "plan_reserve",
    "reserve_short",
    "after_the_battery",
    "not_viable_hours",
    "keep_running",
)
#: One more, only in a run where a requirement has two values (``island_frequency_campus``' ``differences``).
FREQ_TWO_VALUES_KEYS = ("not_judged",)
MILP_HISTORY_CSV = "campus_milp_history.csv"
MILP_COMPARISON_CSV = "campus_milp_comparison.csv"
METHODS = ("least_cost", "milp")
DEFAULT_PROFILE = "eu_rfg_dcc_ce"


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _write_text_atomic(path: Path, text: str) -> None:
    fd, tmp = tempfile.mkstemp(
        dir=path.parent, prefix=f".{path.stem}-", suffix=path.suffix
    )
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def draft_from_project(
    network_path, island=None, f_hz=None, layout=None
) -> CampusDraft:
    """A campus draft from the saved, solved project at ``network_path``.
    An unsolved project is refused here. The draft itself needs no dispatch,
    but the study does, and the user should hear it now rather than at run
    time. ``island``, the project's validated island sidecar, is passed to
    ``draft_campus`` (campus island plan I1, I9b): the campus then carries
    its island data. Without it the draft is unchanged. ``f_hz`` and
    ``layout`` (DC 14 deployment units) are ``draft_campus``'s own
    parameters, passed through."""
    n = load_solved_network(network_path)
    if not is_solved(n):
        raise ContractError(
            "the project is not solved; solve it and save, then draft the campus"
        )
    return draft_campus(n, island=island, f_hz=f_hz, layout=layout)


def check_campus(spec: dict) -> None:
    """Refuse a campus description that does not build, or that no run can study (ContractError)."""
    refuse_beside_island(build_campus(spec, _reader(check_campus)))


def grid_code_profiles(extra_dirs=()) -> dict:
    """``{profile: title}`` a campus study can be held to: the shipped
    profiles, then the project's own in ``extra_dirs``."""
    return list_grid_codes(extra_dirs=extra_dirs)


def prepare_campus(run_dir, campus: dict, network_path) -> dict:
    """Validate ``campus`` against the project at ``network_path``, then write
    the run (see the module docstring). Returns a summary: ``periods``,
    ``units``, ``hours_per_period``."""
    network_path = Path(network_path)
    refuse_beside_island(
        build_campus(campus, _reader(prepare_campus))
    )  # refuse before writing
    given = yaml.safe_dump(
        campus, sort_keys=False
    )  # what the run is held to: the file as it is stored
    n = load_solved_network(network_path)
    refuse_unusable_demand(n)
    campus = with_project_pf(campus, pf_on_loads(n))
    check_connections(n, campus)
    unstated = unstated_connections(n, campus)
    hourly, pcc = campus_hourly(n, campus)
    periods = sorted(int(p) for p in pcc["period"].unique())
    weightings = period_weightings(n)
    spans, span_source = period_spans(periods, weightings)
    campus_text = yaml.safe_dump(campus, sort_keys=False)
    manifest = {
        "campus_sha256": hashlib.sha256(given.encode()).hexdigest(),
        "network_path": str(network_path),
        "network_sha256": _sha256_file(network_path),
        "periods": periods,
        "units": int(hourly["unit_id"].nunique()),
        "hours_per_period": int(pcc.groupby("period").size().max()),
        "period_weightings": {str(p): weightings.get(p) for p in periods},
        "period_years": {str(p): w for p, w in spans.items()},
        "period_years_source": {str(p): src for p, src in span_source.items()},
        **({UNSTATED: unstated} if unstated else {}),
        LOAD_DEMANDS_KEY: True,
    }
    run_dir = Path(run_dir)
    run_dir.mkdir(parents=True, exist_ok=True)
    _write_text_atomic(run_dir / CAMPUS_YAML, campus_text)
    _write_text_atomic(run_dir / HOURLY_CSV, hourly.to_csv(index=False))
    _write_text_atomic(run_dir / PCC_CSV, pcc.to_csv(index=False))
    _write_text_atomic(run_dir / CAMPUS_MANIFEST, json.dumps(manifest, indent=2))
    # always written, only the header when no load states a demand: a table that is missing is then a mistake
    _write_text_atomic(
        run_dir / LOAD_DEMANDS_CSV,
        demand_table(campus, stated_demands(n)).to_csv(index=False),
    )
    # The island tables (plan I3a) belong to the solve the run was prepared
    # from; whoever writes them does so after this, so an earlier run's go.
    from gridspine.schema.island import (
        ISLAND_HOURLY_CSV,
        ISLAND_RESERVE_JSON,
        ISLAND_UNIT_HOURLY_CSV,
    )

    for name in (ISLAND_UNIT_HOURLY_CSV, ISLAND_HOURLY_CSV, ISLAND_RESERVE_JSON):
        (run_dir / name).unlink(missing_ok=True)
    return {
        "periods": periods,
        "units": manifest["units"],
        "hours_per_period": manifest["hours_per_period"],
    }


def counted_unbuilt(run_dir) -> list:
    """The units that the run counts as in service and that its project's solve did not build: a run from before
    ``P_TOL_MW`` was the limit gave them a fault current, a reactive power and a bay. Reads the project only
    when a unit in service never has any power, as an unbuilt one."""
    run_dir = Path(run_dir)
    hourly = pd.read_csv(run_dir / HOURLY_CSV, dtype={"unit_id": str})
    if not {"unit_id", "p_mw", "status"} <= set(
        hourly
    ):  # not this table: no stage reads the run either
        return []
    peak = (
        hourly[hourly["status"] == 1]
        .groupby("unit_id")["p_mw"]
        .agg(lambda p: p.abs().max())
    )
    idle = set(peak.index[peak <= P_TOL_MW])
    if not idle:
        return []
    try:
        n = _unchanged_project(run_dir)
    except ContractError:  # changed since: the run is out of date for that
        return []
    names = {
        str(k): u.get("pypsa_name")
        for k, u in _run_campus_spec(run_dir, counted_unbuilt)["campus"][
            "units"
        ].items()
    }
    return sorted(k for k in idle if names.get(k) and not_built(n, names[k]))


def run_unstated(run_dir) -> dict:
    """The run's ``unstated_connections``, the one answer every stage uses:
    what the run recorded, else (a run prepared before it was recorded) what
    the project it was prepared from says. {} when there is none."""
    run_dir = Path(run_dir)
    recorded = json.loads(_require(run_dir, CAMPUS_MANIFEST).read_text()).get(UNSTATED)
    if recorded:
        return recorded
    try:
        n = _unchanged_project(run_dir)
    except (
        ContractError
    ):  # changed since: the run is out of date, and the stages that need it refuse
        return {}
    return unstated_connections(n, _run_campus_spec(run_dir, run_unstated))


def _sizing_not_judged(campus, sizing: pd.DataFrame, unstated: dict) -> pd.DataFrame:
    """The sizing table with no group called adequate that has a transformer
    of ``unstated`` (``run_unstated``): ``adequate`` is empty and the added
    ``note`` says why. A group that is too small stays so, with the note; one
    that is only short of a result (an hour without a solution or without
    supply) is not. No unit size is recommended for either."""
    if not unstated or sizing.empty:
        return sizing
    out = sizing.assign(adequate=sizing["adequate"].astype(object), note="")
    for i, group in out["group"].items():
        pair = {m: unstated[m] for m in trafo_groups(campus)[group] if m in unstated}
        if pair:
            fits = not sizing.at[i, "utilisation"] > 1.0 + 1e-9
            out.at[i, "note"] = (
                f"{UNJUDGED_NOTE if fits else SPLIT_FAIL_NOTE}{unstated_reason(pair)}"
            )
            out.at[i, "recommended_unit_mva"] = math.nan
            if fits:
                out.at[i, "adequate"] = None
    return out


def _unstated_summary(unstated: dict) -> dict:
    """What a stage's summary says of ``run_unstated``: the reason and the first pair's links; {} without a pair."""
    return (
        {
            UNSTATED: {
                "reason": unstated_reason(unstated),
                "links": list(next(iter(unstated.values()))),
            }
        }
        if unstated
        else {}
    )


def _unjudged_note(unstated: dict) -> str:
    """The reason among a screen's notes, which are joined into sentences: without its full stop."""
    return f"{UNJUDGED_NOTE}{unstated_reason(unstated)}".rstrip(".")


def _screen_not_judged(rows: pd.DataFrame) -> pd.DataFrame:
    """A screen's rows on a run with ``run_unstated``: a "clear" reads "not evaluated", any other verdict
    stays, each with its note. The figures stay, calculated with the links as drawn."""
    out, clear = rows.copy(), rows["verdict"] == "clear"
    said = clear | rows["verdict"].isin(("flag", "check"))
    out["note"] = out["note"].astype(object)
    out.loc[said, "note"] = [
        _join_note(SCREEN_UNJUDGED_NOTE if v != "flag" else SCREEN_SPLIT_NOTE, n)
        for v, n in zip(out.loc[said, "verdict"], out.loc[said, "note"])
    ]
    out.loc[clear, "verdict"] = "not evaluated"
    return out


def _compliance_not_judged(run_dir, compliance: pd.DataFrame) -> pd.DataFrame:
    """The compliance table with no pass that rests on how the flow splits
    over two links that may be one connection (``run_unstated``): such a pass
    reads "unknown" with the reason, a fail stays with the reason added.
    ``transformer_loading`` rests on it when a transformer may be a half,
    ``cable_loading`` when a cable may be one;
    ``pcc_voltage`` does not (the grid source holds that bus), nor does
    ``switchgear`` (two in parallel give the higher fault level)."""
    unstated = run_unstated(run_dir)
    if not unstated:
        return compliance
    campus = _run_campus_spec(run_dir, run_unstated)["campus"]
    loadings = {
        check: set(unstated) & set(map(str, campus.get(block) or {}))
        for check, block in (
            ("transformer_loading", "transformers"),
            ("cable_loading", "cables"),
        )
    }
    out, why = compliance.copy(), unstated_reason(unstated)
    judged = out["check"].isin(c for c in SPLIT_CHECKS if loadings.get(c, True))
    both = ["status_as_is", "status_with_measures"]
    # The table as is has one detail for both statuses; the invested one has a detail for each.
    details = (
        {"detail": both[:1], "detail_with_measures": both[1:]}
        if "detail_with_measures" in out
        else {"detail": both}
    )
    for detail, statuses in details.items():
        out[detail] = out[detail].fillna("").astype(object)
        for i in out.index[judged | out["check"].isin(SPLIT_FAULT_CHECKS)]:
            was = set(compliance.loc[i, statuses])
            # no size is recommended for a group that may be a half ("<group>: 2 x 40 MVA recommended ..."), and an
            # unjudged row says no "passes within the solver tolerance ..."
            said = "; ".join(
                x
                for x in out.at[i, detail].split("; ")
                if not (
                    " MVA recommended" in x
                    and set(x.split(": ")[0].split("+")) & set(unstated)
                )
                and not (judged[i] and x.startswith("passes "))
            )
            if not judged[i]:
                out.at[i, detail] = (
                    f"{said}. {SPLIT_FAULT_NOTE}" if said else SPLIT_FAULT_NOTE
                )
            elif was & {"pass", "fail"}:
                out.at[i, detail] = (
                    f"{SPLIT_FAIL_NOTE if 'fail' in was else UNJUDGED_NOTE}{why}"
                    + (f"{AS_DRAWN}{said}" if said else "")
                )
    out.loc[judged, both] = out.loc[judged, both].replace("pass", "unknown")
    return out


def _reactive_not_judged(run_dir, out: dict) -> None:
    """The investment's reactive need under the same rule (``out`` is
    changed): "not needed" is a pass and becomes an open need with the
    reason; what is bought stays, with the reason added. What stays
    unresolved, and a load flow that does not solve, says that the split may
    be the cause."""
    unstated = run_unstated(run_dir)
    if not unstated:
        return
    table, why = out["investment"], unstated_reason(unstated)
    of = table["need"] == "reactive"
    idle, bought = (
        of & (table["status"] == "not_needed"),
        of & (table["status"] == "chosen"),
    )
    if idle.any():
        table.loc[idle, ["status", "reason"]] = ["unresolved", f"{UNJUDGED_NOTE}{why}"]
        out["unresolved"] = [
            *out["unresolved"],
            {"need": "reactive", "reason": f"{UNJUDGED_NOTE}{why}"},
        ]
    table.loc[bought, "reason"] = [
        _join_note(f"{SPLIT_SIZE_NOTE}{why}", r) for r in table.loc[bought, "reason"]
    ]
    open_ = table["need"].isin(_SPLIT_NEEDS) & (table["status"] == "unresolved") & ~idle
    table.loc[open_, "reason"] = [
        _split_cause(r, why) for r in table.loc[open_, "reason"]
    ]
    out["unresolved"] = [
        {**u, "reason": _split_cause(u["reason"], why)}
        if u["need"] in _SPLIT_NEEDS
        else u
        for u in out["unresolved"]
    ]


#: The needs that rest on the voltages and the reactive power of the whole campus.
_SPLIT_NEEDS = ("reactive", "load flow")


def _split_cause(reason, why: str) -> str:
    """An unresolved ``reason`` with the open question before the parts it can cause: the PCC voltage is the grid's
    own, and a reason that already carries the question is left as it is."""
    parts = reason.split(" | ")
    grid = [p for p in parts if p.startswith("pcc_voltage:")]
    rest = " | ".join(p for p in parts if p not in grid)
    if not rest or why in rest:
        return reason
    return " | ".join([*grid, _join_note(f"{SPLIT_FAIL_NOTE}{why}", rest)])


def split_buses(spec: dict, unstated: dict) -> set:
    """The buses at the ends of the elements of ``unstated`` (``run_unstated``) in a campus file's ``campus``:
    each has a switchgear bay for every link as drawn."""
    ends = ("hv_bus", "lv_bus", "from_bus", "to_bus")
    return {
        str(e[k])
        for section in ("transformers", "cables")
        for eid, e in (spec.get(section) or {}).items()
        if str(eid) in unstated
        for k in ends
        if k in e
    }


def _bays_as_drawn(run_dir, table: pd.DataFrame) -> None:
    """The switchgear bought at the ends of a connection that is not stated says that its bays count both links
    (``table`` is changed). The rating stays: it is chosen for the fault level, which is the higher side as drawn."""
    unstated = run_unstated(run_dir)
    if unstated:
        at = {
            f"switchgear {b}"
            for b in split_buses(_run_campus_spec(run_dir)["campus"], unstated)
        }
        bought = table["need"].isin(at) & (table["status"] == "chosen")
        table.loc[bought, "reason"] = [
            _join_note(f"{SPLIT_BAYS_NOTE}{unstated_reason(unstated)}", r)
            for r in table.loc[bought, "reason"]
        ]


def _require(run_dir: Path, name: str) -> Path:
    path = run_dir / name
    if not path.is_file():
        raise ContractError(f"{path} is missing; prepare the campus study first")
    return path


def campus_tables(run_dir):
    """``(hourly, pcc)`` of a prepared run, validated."""
    run_dir = Path(run_dir)
    hourly = validate_hourly(
        pd.read_csv(_require(run_dir, HOURLY_CSV), dtype={"unit_id": str})
    )
    pcc = validate_pcc(pd.read_csv(_require(run_dir, PCC_CSV)))
    return hourly, pcc


def _reader(study) -> str:
    """The name of ``study``, a function of this module, in ``SWITCH_READERS``."""
    return f"{__name__}.{study.__name__}"


def _run_campus_spec(run_dir, study=None):
    """The campus description a prepared run stores (``campus.yaml``), as read;
    refused when it has switches (``schema/switches.refuse_switches``) unless
    ``study``, the function that reads it, is known to handle them."""
    spec = load_yaml(_require(Path(run_dir), CAMPUS_YAML).read_bytes())
    refuse_switches(spec, _reader(study) if study else __name__)
    return spec


def load_run_campus(run_dir, study=None) -> Campus:
    """The campus of a prepared run, built from its stored ``campus.yaml``, for ``study`` (:func:`_run_campus_spec`)."""
    return _built(_run_campus_spec(run_dir, study), study)


def _built(spec, study=None) -> Campus:
    """The campus of ``spec``, for ``study`` (:func:`_run_campus_spec`)."""
    return build_campus(spec, _reader(study) if study else None)


def _plan_reserve(run_dir: Path, periods) -> dict | None:
    """The run's ``ISLAND_RESERVE_JSON``, checked, else None. A file that
    cannot be read is refused: "nothing held" would hide what is short. It
    comes with the network, which can be an imported one: only the losses of
    the run's own ``periods`` are read ("None" for a plan without any), and a
    text of ``RESERVE_FOR_CHARS`` that every answer can carry."""
    from gridspine.schema.island import ISLAND_RESERVE_JSON

    path = run_dir / ISLAND_RESERVE_JSON
    if not path.is_file():
        return None
    try:
        held = json.loads(path.read_text())
        losses = {
            p: float(held["loss_mw"][p])
            for p in ("None", *(str(int(p)) for p in periods))
            if p in held["loss_mw"]
        }
        # no time at all: a plan without a grid-forming battery
        times = (
            []
            if held["seconds"] is None is held["needed_s"]
            else [float(held["seconds"]), float(held["needed_s"])]
        )
        seconds, needed_s = times or (None, None)
        if not all(math.isfinite(x) and x >= 0.0 for x in (*times, *losses.values())):
            raise ValueError("a number below 0 or without a limit")
        return {
            "seconds": seconds,
            "needed_s": needed_s,
            "loss_mw": losses,
            "loss_assumed": held["loss_assumed"] is True,
            "for": str(held["for"])[:RESERVE_FOR_CHARS]
            .encode("utf-8", "replace")
            .decode("utf-8"),
        }
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError) as exc:
        raise ContractError(
            f"{ISLAND_RESERVE_JSON} of the run cannot be read; solve the plan again, then prepare "
            "the run again"
        ) from exc


#: The longest reason for the reserve's time that a run keeps ("genset <name>").
RESERVE_FOR_CHARS = 200


def _island_tables(run_dir: Path):
    """``(island_unit_hourly, island_hourly)`` of the run when the project's
    solve wrote them (plan I3a; written by pypsa-gui beside
    ``campus_hourly.csv``), else None. One without the other is refused."""
    from gridspine.schema.island import (
        ISLAND_HOURLY_CSV,
        ISLAND_UNIT_HOURLY_CSV,
        validate_island_hourly,
        validate_island_unit_hourly,
    )

    paths = (run_dir / ISLAND_UNIT_HOURLY_CSV, run_dir / ISLAND_HOURLY_CSV)
    have = [p.is_file() for p in paths]
    if not any(have):
        return None
    if not all(have):
        missing = [p.name for p, h in zip(paths, have) if not h]
        raise ContractError(
            f"the run has one island table without the other ({missing} missing)"
        )
    return (
        validate_island_unit_hourly(pd.read_csv(paths[0], dtype={"unit_id": str})),
        validate_island_hourly(pd.read_csv(paths[1])),
    )


def rank_campus(run_dir, k: int = DEFAULT_K) -> pd.DataFrame:
    """Rank the prepared run's hours and select the critical ones (k per
    criterion, per period), with the island criteria when the run has the
    island tables (plan I3b). Writes ``campus_metrics.csv`` and
    ``campus_selected.csv``; returns the selection."""
    run_dir = Path(run_dir)
    hourly, pcc = campus_tables(run_dir)
    spec = _run_campus_spec(run_dir, rank_campus)
    metrics = campus_metrics(hourly, pcc, spec)
    island = _island_tables(run_dir)
    if island is not None:
        # Plan I3b: the island criteria join the base ones in one top-k union.
        metrics = metrics.join(
            island_metrics(hourly, *island, spec), how="left"
        ).fillna(0.0)
    selection = select_campus_hours(metrics, k=k)
    _write_text_atomic(run_dir / METRICS_CSV, metrics.reset_index().to_csv(index=False))
    _write_text_atomic(
        run_dir / SELECTED_CSV,
        selection.assign(reasons=selection["reasons"].map(";".join)).to_csv(
            index=False
        ),
    )
    (run_dir / STUDY_HOURS_CSV).unlink(
        missing_ok=True
    )  # of an earlier ranking; the sizing writes it again
    return selection


def selected_hours(run_dir) -> pd.DataFrame:
    """The stored selection: ``period``, ``hour``, ``reasons`` (a list)."""
    df = pd.read_csv(_require(Path(run_dir), SELECTED_CSV))
    return df.assign(reasons=df["reasons"].str.split(";"))


def study_hours(run_dir) -> pd.DataFrame:
    """The hours the steps after the sizing solve, as ``selected_hours`` gives them: the sizing's own table
    (``STUDY_HOURS_CSV``), or the ranked hours of a run that is not sized."""
    path = Path(run_dir) / STUDY_HOURS_CSV
    if not path.is_file():
        return selected_hours(run_dir)
    df = pd.read_csv(path)
    return df.assign(reasons=df["reasons"].str.split(";"))


def island_hours(run_dir) -> list:
    """``[(period, hour)]`` of the stored selection that an island criterion
    picked (plan I3b's ``ISLAND_CRITERIA``): the island critical hours."""
    from gridspine.ranking.campus import ISLAND_CRITERIA

    island = {reason for reason, _ in ISLAND_CRITERIA}
    sel = selected_hours(run_dir)
    return [
        (int(r["period"]), int(r["hour"]))
        for _, r in sel.iterrows()
        if island & set(r["reasons"])
    ]


def _tie_open_hours(pcc) -> set:
    """The ``(period, hour)`` pairs whose solved tie is open (a run file
    without the column reads closed)."""
    return {
        (int(p), int(h))
        for p, h, o in zip(pcc["period"], pcc["hour"], pcc["tie_open"])
        if o
    }


def _check_rules(run_dir):
    """Refuse to build on a frequency check made under another rule
    (``frequency.out_of_date``): its events are not the ones a
    rebuild would run."""
    from gridspine.static import frequency as F

    path = run_dir / FREQ_SUMMARY_JSON
    if not path.is_file() or F.out_of_date(json.loads(path.read_text())):
        raise ContractError(
            "the run's frequency check was made under an earlier rule; "
            "run island_frequency_campus again"
        )


def responding_mw(run_dir, hours) -> dict:
    """``{(period, hour): {unit: (MW that responds, rating in MW)}}`` of the
    run's gensets and batteries at those ``hours`` whose tie is open: a genset
    by its running units, as the frequency check counts it there
    (``frequency.RUNNING_RULE``; 0 when stopped), a battery at its rating."""
    from gridspine.static import frequency as F

    run_dir = Path(run_dir)
    campus = load_run_campus(run_dir)
    hourly, pcc = campus_tables(run_dir)
    tables = _island_tables(run_dir)
    iu = tables[0] if tables is not None else None
    kinds, rating = campus.units["kind"], campus.units["p_mw"].astype(float)
    out = {}
    for period, hour in _tie_open_hours(pcc) & {(int(p), int(h)) for p, h in hours}:
        rows, urows, *_ = F._hour_units(campus, hourly, iu, period, hour)
        running = F._running_shares(campus, rows, F.cold_gensets(campus, rows, urows))
        there = F.built(rows)
        out[(period, hour)] = {
            u: (
                float(
                    (running.get(u, 0.0) if kinds[u] == "genset" else 1.0) * rating[u]
                ),
                float(rating[u]),
            )
            for u in there
            if kinds[u] == "bess"
            or (kinds[u] == "genset" and u in campus.island["units"])
        }
    return out


def _record_workers(run_dir, stage, n, fresh=False):
    """Note in ``WORKERS_JSON`` how many processes ``stage`` ran on
    (``parallel.used``); ``fresh`` starts the file over (the frequency
    check, which the cuts follow)."""
    path = run_dir / WORKERS_JSON
    record = {} if fresh or not path.is_file() else json.loads(path.read_text())
    record[stage] = n
    _write_text_atomic(path, json.dumps(record, indent=2))


NO_CAMPUS_ROW = "the hour has no row in the campus's hourly table"
NO_ISLAND_ROW = "the hour has no row in the solve's island table"


def _hours_to_judge(plan, hourly, island_unit_hourly) -> tuple:
    """``(hours, {hour: why})``: the hours of the ``plan`` the island checks
    can run, in order, and those that a table they read leaves out."""
    has = [
        {(int(p), int(h)) for p, h in zip(t["period"], t["hour"])}
        for t in (hourly, island_unit_hourly)
    ]
    no_row = {
        h: NO_CAMPUS_ROW if h not in has[0] else NO_ISLAND_ROW
        for h in plan
        if h not in has[0] & has[1]
    }
    return sorted(plan - set(no_row)), no_row


def _outage_summary(outage, sustained_h) -> dict:
    """What the frequency summary says of the outage check: the time asked and how many hours it
    could only be tried for a shorter one (the plan's window stops at the period's end)."""
    from gridspine.static.outage_check import FAIL, PASS, by_hour

    short = {
        (int(p), int(h))
        for p, h, v, w in zip(
            outage["period"], outage["hour"], outage["verdict"], outage["window_h"]
        )
        if v == PASS and w < sustained_h - 1e-9
    }
    worst = by_hour(outage)
    failing = [worst[k] for k in sorted(worst) if worst[k]["verdict"] == FAIL]
    return {
        "sustained_h": sustained_h,
        "scenarios": sorted(set(outage["scenario"])),
        "shorter_hours": len(short),
        "failing": [
            [
                int(r["period"]),
                int(r["hour"]),
                r["scenario"],
                float(r["mw_short"]),
                float(r["mwh_short"]),
                str(r["cause"] or ""),
            ]
            for r in failing
        ],
    }


def _fuel_said(run_dir, asked_h) -> dict:
    """The fuel verdict written beside the island tables; without one, where hours of fuel are asked,
    it is not judged."""
    if asked_h is None:
        return {"verdict": "not asked", "why": None}
    try:
        said = json.loads((run_dir / ISLAND_FUEL_JSON).read_text())
    except (OSError, ValueError):
        said = None
    if not isinstance(said, dict) or said.get("verdict") not in (
        "pass",
        "fail",
        "not judged",
        "does not apply",
    ):
        said = {
            "verdict": "not judged",
            "why": "the run holds no fuel check; run the campus study again",
        }
    out = {"verdict": said["verdict"], "why": said.get("why"), "hours": float(asked_h)}
    return (
        {**out, "assumed": True} if said.get("assumed") else out
    )  # its why is a whole sentence of its own


def island_frequency_campus(
    run_dir, workers=1, should_stop=None, progress=None, differences=None
) -> dict:
    """The island frequency check of a ranked run (plan I6, see the module
    docstring). Needs the campus island requirements and the island tables
    (plan I3a). Every hour of the plan is judged (``_hours_to_judge``); the
    reruns at other current limits, which decide nothing, run at the ranking's
    island hours and where an event comes nearest to a limit. The hours run
    over ``workers`` processes (default 1, this one; the count used is noted
    in ``WORKERS_JSON``); ``should_stop()`` is asked between
    them (``parallel.Stopped``, nothing written) and ``progress(done, total)``
    told as they finish. ``differences``: the requirements whose value in the
    project's island settings is another than the campus file's, ``{path:
    (settings, campus)}``; the checks held to one are not judged, and the
    summary names them (``not_judged``, only then; the hours it leaves open
    are in ``not_judged_hours``). Returns the summary it writes."""
    from gridspine.static import frequency as F
    from gridspine.static import parallel
    from gridspine.static.governor import frequency_notes
    from gridspine.static.outage_check import outage_check
    from gridspine.static.outage_check import RULE as OUTAGE_RULE

    run_dir = Path(run_dir)
    campus = load_run_campus(run_dir)
    if campus.island["requirements"] is None:
        raise ContractError(
            "the campus has no island requirements (campus.island); the frequency check needs them"
        )
    tables = _island_tables(run_dir)
    if tables is None:
        raise ContractError(
            "the run has no island tables (island_unit_hourly.csv, island_hourly.csv); "
            "run the project's campus solve with its island sidecar first"
        )
    unit, hourly_island = tables
    hourly, pcc = campus_tables(run_dir)
    critical = island_hours(run_dir)
    plan = {(int(p), int(h)) for p, h in zip(pcc["period"], pcc["hour"])}
    hours, no_row = _hours_to_judge(plan, hourly, unit)
    tie_open = _tie_open_hours(pcc)
    scenarios = campus.island["requirements"]["scenarios"]
    f0 = float(campus.net.f_hz)
    unclear = F.two_values(differences or {})

    def check(hours, reruns, progress=None):
        return F.campus_frequency_study(
            campus,
            hourly,
            hours,
            island_unit_hourly=unit,
            f0=f0,
            workers=workers,
            should_stop=should_stop,
            tie_open=tie_open,
            rerun_hours=reruns,
            progress=progress,
            unclear=unclear,
            island_hourly=hourly_island,
        )

    counted = [0, 0]

    def count(i, n):
        counted[:] = i, n
        progress(i, n)

    study = check(hours, critical, progress and count)
    worst = F.worst_events(study.events)
    worst = worst[worst["event"].isin(["E1", "E2"])]  # the events that are rerun
    more = sorted(
        {(int(p), int(h)) for p, h in zip(worst["period"], worst["hour"])}
        - set(critical)
    )
    if more:
        # counted on past the first pass, whose total is what it reported last
        again = check(
            more,
            more,
            progress and (lambda i, n: progress(counted[1] + i, counted[1] + n)),
        ).events
        study.events = pd.concat(
            [study.events, again[again["i_max_pu"].notna()]], ignore_index=True
        )
    _record_workers(
        run_dir, "island_frequency", parallel.used(workers, len(hours)), fresh=True
    )
    for name, df in (
        (FREQ_EVENTS_CSV, study.events),
        (FREQ_LOSSES_CSV, with_basis(study.losses, campus.net)),
        (FREQ_BRIDGE_CSV, study.bridge),
        (FREQ_PLANNED_CSV, study.planned),
        (FREQ_UPS_CSV, study.ups),
        (FREQ_WHOLE_GENSET_CSV, study.whole_genset),
    ):
        _write_text_atomic(run_dir / name, df.to_csv(index=False))

    reserve = _plan_reserve(run_dir, sorted({p for p, _ in plan}))
    requirements = campus.island["requirements"]["values"]
    outage = outage_check(
        hourly_island,
        unit,
        sustained_h=float(requirements["sustained_h"]),
        tie_open=tie_open,
    )
    outage = outage.loc[
        pd.Series(
            [
                (int(p), int(h)) in plan
                for p, h in zip(outage["period"], outage["hour"])
            ],
            index=outage.index,
            dtype=bool,
        )
    ]
    _write_text_atomic(run_dir / ISLAND_OUTAGE_CSV, outage.to_csv(index=False))
    fails, not_judged = F.hour_verdicts(study, plan, scenarios, tie_open, outage=outage)
    not_judged = {**not_judged, **no_row}
    open_hours = [h for h in hours if h in tie_open]
    failing = set().union(
        *fails.values()
    )  # an hour that fails is judged, also where some events have no result
    found = every_hour.summarise(
        {h: True if h in failing else None if h in not_judged else False for h in plan},
        due=sorted(plan),
        value=float,
        failed=bool,
    )
    summary = {
        "label": F.LABEL,
        "ledger": list(F.LEDGER),
        "scenarios": scenarios,
        "island_hours": [list(h) for h in critical],
        # every hour of the plan is judged, whatever the ranking picked (E3-09)
        **every_hour.mark(found),
        "not_judged_hours": [[p, h, not_judged[(p, h)]] for p, h in found.not_judged],
        "failing_hours": [list(h) for h in sorted(fails["events"])],
        "bridge_failing_hours": [list(h) for h in sorted(fails["energy"])],
        "planned_infeasible_hours": [list(h) for h in sorted(fails["planned"])],
        # the hours that cannot be carried for the time asked: no event, so no cut answers them
        "outage_failing_hours": [list(h) for h in sorted(fails["outage"])],
        "outage": _outage_summary(outage, float(requirements["sustained_h"])),
        "fuel": _fuel_said(run_dir, requirements.get("fuel_autonomy_h")),
        "outage_rule": OUTAGE_RULE,
        # E1 and the GFM bridge are not judged at these hours (the tie open)
        "tie_open_hours": [list(h) for h in sorted(open_hours)],
        "e1_bridge_note": F.TIE_OPEN_NOT_EVALUATED
        if hours and len(open_hours) == len(hours)
        else None,
        "governor_notes": frequency_notes(
            campus,
            None
            if "frequency_limits.transition.f_min_hz" in unclear
            else F._limits(campus)[0]["transition"]["f_min_hz"],
        ),
        "running_rule": F.RUNNING_RULE,
        "event_rule": F.EVENT_RULE,
        # batteries whose efficiency and floor the solve did not record
        "energy_assumed": F.energy_assumed(campus, unit),
        # what the plan held for the losses and in each battery (null: nothing), and what the check needs beyond it
        # (a site without "seamless" needs none, which it says)
        "plan_reserve": reserve if "seamless" in scenarios else {"needed": False},
        "reserve_short": F.reserve_short(reserve, study),
        "after_the_battery": F.after_the_battery(campus, hourly, reserve),
        # open-tie hours whose running units cannot form the island: failing, with the reason
        "not_viable_hours": [
            [int(p), int(h), str(why)]
            for p, h, ok, why in zip(
                study.losses["period"],
                study.losses["hour"],
                study.losses["i4_viable"],
                study.losses["i4_reason"],
            )
            if not ok and (p, h) in tie_open and "seamless" in scenarios
        ],
        "keep_running": [
            [
                int(k["period"]),
                int(k["hour"]),
                k["unit"],
                None if pd.isna(k["units"]) else int(k["units"]),
                None if pd.isna(k["p_mw"]) else float(k["p_mw"]),
                k["note"],
            ]
            for k in study.keep_running.astype(object).to_dict("records")
        ],
    }
    one_sided = F.scenarios_on_one_side(differences or {})
    if unclear or one_sided:
        summary["not_judged"] = [*(str(t) for t in unclear.values()), *one_sided]
    _write_text_atomic(run_dir / FREQ_SUMMARY_JSON, json.dumps(summary, indent=2))
    return summary


def island_static_campus(run_dir, differences=None) -> dict:
    """The island steady state and short circuit of a ranked run at its
    island critical hours (plan I4, I5, I5b; see the module docstring).
    Needs the campus island data; reads I3a's per-unit table when the run
    has the island tables, for which gensets run at each hour.
    ``differences``: as ``island_frequency_campus``'s; a relay whose verdict
    rests on one is not judged. Returns the summary it writes."""
    from gridspine.static import frequency as F
    from gridspine.static import island_hours as IH

    run_dir = Path(run_dir)
    campus = load_run_campus(run_dir)
    if not campus.island["units"]:
        raise ContractError(
            "the campus has no island data (no unit has an island block); "
            "the island steady state and short circuit need it"
        )
    tables = _island_tables(run_dir)
    hourly, _ = campus_tables(run_dir)
    hours = island_hours(run_dir)
    unclear = F.two_values(differences or {}, F.RELAY_REQUIREMENT_WORDS)
    study = IH.island_static_study(
        campus, hourly, hours, tables[0] if tables is not None else None, unclear
    )
    for name, fname in ISLAND_STATIC_CSV.items():
        table = getattr(study, name)
        if name.startswith(
            "flow"
        ):  # LG-05 (GK A R3): the island load flow names its cable R basis
            table = with_basis(table, campus.net)
        _write_text_atomic(run_dir / fname, table.to_csv(index=False))
    summary = IH.summary(study, hours)
    summary["hours_note"] = (
        _chosen_hours_only(run_dir, pd.DataFrame(hours, columns=["period", "hour"]))
        or None
    )
    if unclear:
        summary["not_judged"] = [str(t) for t in unclear.values()]
        summary["not_judged_relay_hours"] = IH.not_judged_relay_hours(study)
    summary["models"] = {
        ISLAND_STATIC_CSV[name]: text for name, text in summary["models"].items()
    }
    _write_text_atomic(
        run_dir / ISLAND_STATIC_SUMMARY_JSON, json.dumps(summary, indent=2)
    )
    return summary


def cuts_campus(run_dir, workers=1, should_stop=None, progress=None) -> pd.DataFrame:
    """I7's frequency cuts for a run whose frequency check has run
    (``island_frequency_campus``): the failing E1, E2, E3 and E5 events of
    every hour, each re-run and inverted
    (``frequency.propose_cuts``), ``current`` from the run's I3a tables.
    The events run over ``workers`` processes and ``should_stop`` is asked
    between them, as in ``island_frequency_campus``, and ``progress`` told. Writes
    ``campus_freq_cuts.csv`` (``frequency.CUT_COLUMNS``); returns it."""
    from gridspine.static import frequency as F
    from gridspine.static import parallel

    run_dir = Path(run_dir)
    events_path = run_dir / FREQ_EVENTS_CSV
    if not events_path.is_file():
        raise ContractError(
            "the run has no frequency check (campus_freq_events.csv); run island_frequency_campus first"
        )
    _check_rules(run_dir)
    campus = load_run_campus(run_dir)
    tables = _island_tables(run_dir)
    hourly, pcc = campus_tables(run_dir)
    events = pd.read_csv(events_path)
    cuts = F.propose_cuts(
        campus,
        hourly,
        events,
        island_hourly=tables[1] if tables is not None else None,
        island_unit_hourly=tables[0] if tables is not None else None,
        f0=float(campus.net.f_hz),
        workers=workers,
        should_stop=should_stop,
        tie_open=_tie_open_hours(pcc),
        progress=progress,
    )
    _record_workers(run_dir, "cuts", parallel.used(workers, len(F.cut_events(events))))
    _write_text_atomic(run_dir / FREQ_CUTS_CSV, cuts.to_csv(index=False))
    return cuts


def _settings_context(campus, hourly, iu, tie_open, f0, limits, eq, window, bounds):
    """What every event of the settings' check on all hours shares; built once
    per worker (``parallel.ordered_map``)."""
    return {
        "campus": campus,
        "hourly": hourly,
        "iu": iu,
        "tie_open": tie_open,
        "f0": f0,
        "limits": limits,
        "eq": eq,
        "window": window,
        "bounds": bounds,
        "ctx": {},
    }


def _settings_hold(c, item):
    """Whether the event row holds with the common settings ``chosen`` (None:
    each unit's own), as ``(ok, its relative exceedance)``; the row and the
    settings are ``item``. True where its island does not form, which no setting changes."""
    from gridspine.static import frequency as F
    from gridspine.static import gfm_tuning as T

    row, chosen = item
    built_ = F._event_run(
        c["campus"],
        c["hourly"],
        c["iu"],
        row,
        c["ctx"],
        (1e-3, 20.0),
        (5e-3, 10.0),
        f0=c["f0"],
        tie_open=c["tie_open"],
    )
    if built_ is None:
        return True, 0.0
    units, run, (_, t_end) = built_
    if chosen is not None:
        units = T.apply(
            units, chosen["d"], chosen["h"], c["bounds"], chosen["i_max_pu"]
        )
    trace = run(units, t_end)
    ok, _, worst = F._judged(
        trace, F.metrics(trace, c["window"]), c["limits"], c["f0"], c["eq"]
    )
    return ok is True, worst  # an event not judged to its end holds with no setting


#: How many events the settings' check on every hour may run in all, apart
#: from the search's own cap: four times the events of a year of 8,760 hours.
MAX_SETTINGS_CHECKS = 150_000


def _failing_left_out(stored, bridge, summary, not_viable, plan) -> list:
    """The failing events that no grid-forming setting is searched for, as
    ``[{event, hours, of, first, why, judged}]``: E4 and E6, the energy a
    battery or UPS lacks (``bridge_failing_hours``) and the hours without an
    island (``not_viable``). How many hours, of how many that were checked, the
    first one and what it breaks there. ``judged`` False: an E4 or E6 that is
    neither a pass nor a failure. A search without them is no pass of the island;
    the rules are those of ``frequency.hour_verdicts``."""
    from gridspine.static import frequency as F

    def at(r):
        return int(r["period"]), int(r["hour"])

    planned = {
        (int(p), int(h)): "it cannot be done"
        for p, h in summary.get("planned_infeasible_hours") or ()
    }
    found = {
        "island": dict.fromkeys(not_viable, "the running units cannot form the island"),
        "E4": {},
        "bridge": {},
        "E6": dict(planned),
    }
    ran = {"island": set(plan), "E4": set(), "bridge": set(plan), "E6": set(planned)}
    outside, open_ = (
        stored[stored["event"].isin(["E4", "E6"])].to_dict("records"),
        {"E4": {}, "E6": {}},
    )
    for r in outside:
        ran[r["event"]].add(at(r))
        why = r["binding"] if isinstance(r["binding"], str) and r["binding"] else ""
        if F.failed(r["ok"]):
            found[r["event"]].setdefault(at(r), why or "it fails")
        elif not F.passed(r["ok"]) and why != F.TIE_OPEN_NA:
            open_[r["event"]].setdefault(at(r), why or "it has no result")
    for r in outside:  # a pickup that never settles fails its hour, and ends there
        if F.failed(r.get("pickup_complete")):
            found["E4"].setdefault(
                at(r), "it does not settle after the last block it picked up"
            )
    # what a battery or UPS lacks at the opening of a seamless island is a case of the search where its event fails
    in_search = {
        at(r)
        for r in stored[stored["event"].isin(["E1", "E2", "E3", "E5"])].to_dict(
            "records"
        )
        if F.failed(r["ok"])
    }
    short = {}
    for r in bridge.to_dict("records"):
        if F.failed(r["ok"]) and not F.failed(r["pickup_complete"]):
            ups = r["scenario"] == "ups_bridged"
            if ups:
                in_search.discard(at(r))
            short.setdefault(
                at(r),
                f"{r['unit']} lasts {r['autonomy_s']:.3g} s, {r['needed_s']:.3g} s are needed"
                if ups
                else f"{r['unit']} runs empty",
            )
    for hour in sorted(
        (int(p), int(h)) for p, h in summary.get("bridge_failing_hours") or ()
    ):
        if hour not in in_search:
            found["bridge"][hour] = short.get(hour, "it runs empty")

    def said(hours_of, judged):
        return [
            {
                "event": event,
                "hours": len(hours),
                "of": len(ran[event]),
                "first": list(min(hours)),
                "why": hours[min(hours)],
                "judged": judged,
            }
            for event, hours in hours_of.items()
            if hours
        ]

    return said(found, True) + said(
        {
            e: {h: w for h, w in hours.items() if h not in found[e]}
            for e, hours in open_.items()
        },
        False,
    )


def gfm_settings_campus(
    run_dir,
    *,
    allow_i_max: bool = False,
    max_sims: int = 400,
    margin=None,
    should_stop=None,
    workers=1,
    max_checks: int = MAX_SETTINGS_CHECKS,
    progress=None,
) -> dict:
    """Recommended grid-forming settings for a run whose frequency check has
    run (``island_frequency_campus``): one droop and one equivalent inertia
    for every GFM converter that make the events of every hour pass with margin
    (``gfm_tuning.recommend_gfm_settings``), or, when none within the bounds
    does, the capacity I7 would buy. The search's cases are the E1, E2, E3 and
    E5 rows that come nearest to each limit, passing or failing
    (``frequency.worst_events``), each rebuilt as the study ran it; E4 has no
    GFM in it and E6 is not rebuilt, so neither is a case; where one fails,
    ``failing_left_out`` names it. Without any case the status is
    ``nothing_checked``, never a pass (E8-20). What the search
    finds is then run on every event of every hour, over ``workers``
    processes: where one fails, the worst of them join the cases and the
    search goes on. Events with the same inputs are run once. ``max_sims``
    caps the searches together and ``max_checks`` the runs on every hour; at
    either cap the result is ``incomplete``, never an answer. ``margin`` defaults to the requirements'
    ``gfm_tuning_margin`` (0.1 when absent; never ``gfm_margin``, which is
    I2b's capacity margin). The search ranges are ledgered as assumed
    (``ledger``). ``hours_checked`` of ``hours_total`` hours are covered: a passing
    status says nothing about the others. ``should_stop`` is the search's cooperative stop
    (``gfm_tuning.SearchStopped``, nothing written); ``progress(done, total)``
    counts the check on every hour. Writes
    ``campus_gfm_settings.json`` and returns it."""
    from gridspine.static import frequency as F
    from gridspine.static import gfm_tuning as T
    from gridspine.static import parallel

    run_dir = Path(run_dir)
    events_path = run_dir / FREQ_EVENTS_CSV
    if not events_path.is_file():
        raise ContractError(
            "the run has no frequency check (campus_freq_events.csv); run island_frequency_campus first"
        )
    _check_rules(run_dir)
    not_judged = (
        json.loads((run_dir / FREQ_SUMMARY_JSON).read_text()).get("not_judged")
        if (run_dir / FREQ_SUMMARY_JSON).is_file()
        else None
    )
    if not_judged:
        raise ContractError(
            "settings cannot be recommended while the island settings and the campus file differ: "
            + "; ".join(not_judged)
        )
    campus = load_run_campus(run_dir)
    tables = _island_tables(run_dir)
    hourly, pcc = campus_tables(run_dir)
    tie_open = _tie_open_hours(pcc)
    iu = tables[0] if tables is not None else None
    limits, req = F._limits(campus)
    values = req["values"]
    f0 = float(campus.net.f_hz)
    window, eq = values["rocof_window_ms"], F.equipment(campus, f0)
    if margin is None:
        margin = float(values.get("gfm_tuning_margin", 0.1))
    stored = pd.read_csv(events_path)
    events = stored[stored["event"].isin(["E1", "E2", "E3", "E5"])]
    events = events[
        events["binding"] != F.TIE_OPEN_NA
    ]  # not run (the tie open): no case
    if "i_max_pu" in events:
        events = events[
            events["i_max_pu"].isna()
        ]  # Q8's reruns are sensitivities, not cases
    formed = ~events["binding"].astype(str).str.startswith(F.NOT_VIABLE)
    not_viable = sorted(
        {
            (int(p), int(h))
            for p, h in events.loc[~formed, ["period", "hour"]].itertuples(index=False)
        }
    )
    events = events[formed]
    with_event = {
        (int(p), int(h)) for p, h in events[["period", "hour"]].itertuples(index=False)
    }
    # one row per event with the same inputs
    keys = F.event_keys(
        [r for _, r in events.iterrows()],
        [hourly] if iu is None else [hourly, iu],
        tie_open,
    )
    events = events[~pd.Series(keys, index=events.index, dtype=object).duplicated()]
    ctx, cases = {}, {}

    def case(i):
        r = events.loc[i]
        key = f"{int(r['period'])} h{int(r['hour'])} {r['scenario']} {r['event']}"

        def built_(dt, t_end):
            return F._event_run(
                campus,
                hourly,
                iu,
                r,
                ctx,
                (dt, t_end),
                (dt, t_end),
                f0=f0,
                tie_open=tie_open,
            )

        return T.Case(
            key,
            built_(1e-3, 20.0)[0],
            lambda us, dt, t_end: built_(dt, t_end)[1](us, t_end),
        )

    for i in F.worst_events(events).index:
        cases[i] = case(i)
    sims = checked = 0
    while True:
        rec = T.recommend_gfm_settings(
            list(cases.values()),
            limits,
            f0=f0,
            equipment_=eq,
            window_ms=window,
            margin=margin,
            allow_i_max=allow_i_max,
            max_sims=max_sims - sims,
            should_stop=should_stop,
        )
        sims += rec.simulations
        rest = [i for i in events.index if i not in cases]
        if (
            not rec.achievable or not rest
        ):  # what the worst events rule out, all of them rule out
            break
        if checked + len(rest) > max_checks:
            rec.notes.append(
                f"the check on every hour is incomplete (cap {max_checks} reached)"
            )
            rec.achievable, rec.status = None, "incomplete"
            break
        try:
            held = parallel.ordered_map(
                _settings_hold,
                [(events.loc[i], rec.chosen) for i in rest],
                _settings_context,
                (
                    campus,
                    hourly,
                    iu,
                    tie_open,
                    f0,
                    T.shrunk(limits, margin, f0),
                    eq,
                    window,
                    rec.bounds,
                ),
                n_workers=workers,
                should_stop=should_stop,
                progress=progress,
            )
        except parallel.Stopped as exc:
            raise T.SearchStopped(
                "the GFM settings check on every hour was stopped"
            ) from exc
        checked += len(rest)
        failing = pd.DataFrame(
            [
                {
                    "at": i,
                    "kind": (events.at[i, "period"], events.at[i, "event"]),
                    "worst": worst,
                }
                for i, (ok, worst) in zip(rest, held)
                if not ok
            ],
            columns=["at", "kind", "worst"],
        )
        if failing.empty:
            break
        for i in failing.sort_values(
            "worst", ascending=False, kind="stable"
        ).drop_duplicates("kind")["at"]:
            cases[i] = case(i)
        if max_sims - sims < 2 * len(
            cases
        ):  # a search and its after-check need at least that
            rec.notes.append(
                f"search incomplete (cap {max_sims} reached): these settings fail at {len(failing)} "
                "events outside the search"
            )
            rec.achievable, rec.status = None, "incomplete"
            break
    summary = run_dir / FREQ_SUMMARY_JSON
    said = [f"{p} h{h}" for p, h in not_viable]
    # the hours without a load step, unit trip and PV loss have no row to check
    ran = {
        (int(p), int(h))
        for p, h, e in stored[["period", "hour", "event"]].itertuples(index=False)
        if e == "E2"
    }
    plan = {(int(p), int(h)) for p, h in zip(pcc["period"], pcc["hour"])}
    unseen = plan - ran if "seamless" in req["scenarios"] else set()
    # an hour counts when it has an event here and none of them lacks an island
    seen = (with_event & plan) - unseen - set(not_viable)
    out = {
        "label": rec.label,
        "ledger": T.ledger(rec.bounds),
        "status": rec.status,
        "achievable": rec.achievable,
        "changed": rec.changed,
        "settings": rec.settings,
        "cases": rec.cases,
        "capacity": rec.capacity,
        "comparison": rec.comparison,
        "simulations": sims,
        "max_simulations": max_sims,
        "events": len(events),
        "events_checked": checked,
        "hours_total": len(plan),
        "hours_checked": len(seen),
        "failing_left_out": _failing_left_out(
            stored,
            pd.read_csv(run_dir / FREQ_BRIDGE_CSV),
            json.loads(summary.read_text()) if summary.is_file() else {},
            not_viable,
            plan,
        ),
        "margin": margin,
        "bounds": dataclasses.asdict(rec.bounds),
        "allow_i_max": allow_i_max,
        "notes": rec.notes,
        "excluded": [
            "E4 (no grid-forming converter in a UPS-bridged genset start)",
            "E6 (planned islanding is not rebuilt)",
            *(
                [
                    f"{', '.join(said[:20])}{f' and {len(said) - 20} more' if len(said) > 20 else ''}: the running units cannot form the island, "
                    "which no setting changes"
                ]
                if not_viable
                else []
            ),
            *(
                [
                    f"{len(unseen)} of {len(pcc)} hours: not checked, the campus run has no load step, unit trip or PV loss there"
                ]
                if unseen
                else []
            ),
        ],
    }
    out = _json_ready(out)
    _write_text_atomic(
        run_dir / GFM_SETTINGS_JSON, json.dumps(out, indent=2, allow_nan=False)
    )
    return out


def _json_ready(x):
    """``x`` with each non-finite float as None and each numpy scalar as its
    Python value: strict JSON (a collapse's ``inf`` RoCoF, nadir or capacity
    delta would otherwise be written as ``Infinity``, which a JSON response
    refuses). ``json.dumps``' ``default`` never sees a float, so this walks
    the value first."""
    if isinstance(x, dict):
        return {k: _json_ready(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_json_ready(v) for v in x]
    if hasattr(x, "item") and not isinstance(x, (bool, int, float, str)):
        x = x.item()
    if isinstance(x, float) and not math.isfinite(x):
        return None
    return x


def _cited_spec(run_dir, model_set, variant):
    """The run's campus description, checked to be the ``variant`` of ``model_set`` (GC-04d P3, GK A2 Q2): a
    pack never cites a model set that is not the network it ships."""
    from gridspine.schema.model_set import model_hash

    model_set.spec(variant)  # refuses a variant that is unknown or was not frozen
    who = f"psse: model set {model_set.model_set_id} {variant}"
    try:
        spec = _run_campus_spec(run_dir)
        found = model_hash(spec)
    except (
        ContractError,
        OSError,
        UnicodeDecodeError,
        yaml.YAMLError,
        TypeError,
        ValueError,
    ) as exc:
        raise ContractError(f"{who}: cannot read this run's campus ({exc})") from exc
    if found != model_set.model_hashes[variant]:
        raise ContractError(
            f"{who} does not describe this run's campus (model hash {found[:12]}, "
            f"the model set's {model_set.model_hashes[variant][:12]})"
        )
    return spec


def _rows_key(rows) -> str:
    """A hash of one hour's dispatch: the reactive correction holds for this dispatch alone."""
    table = rows[["unit_id", "p_mw", "status"]].sort_values("unit_id")
    return hashlib.sha256(
        table.to_csv(index=False, float_format="%.9g").encode()
    ).hexdigest()


def hour_reactive(run_dir, period, hour, rows):
    """The stored reactive dispatch of one hour (``HourReactive``), or why the hour is handed over without one."""
    from gridspine.handoff.hour_reactive import HourReactive

    path = Path(run_dir) / REACTIVE_DISPATCH_JSON
    if not path.is_file():
        return HourReactive(
            why="This study was stored before the app kept the corrected hour. Run the study again."
        )
    campus_sha256 = json.loads(_require(run_dir, CAMPUS_MANIFEST).read_text()).get(
        "campus_sha256"
    )
    found = [
        d
        for d in json.loads(path.read_text())
        if (d["period"], d["hour"]) == (period, hour)
    ]
    if (
        not found
        or campus_sha256
        is None  # a manifest that does not name its campus file proves nothing
        or (found[0]["campus_sha256"], found[0]["rows"])
        != (campus_sha256, _rows_key(rows))
    ):
        return HourReactive(
            why="The study's reactive check does not cover this hour. Run the study again."
        )
    if not found[0]["converged"]:
        return HourReactive(
            why="The study's reactive check found no solution for this hour."
        )
    return HourReactive(found[0]["setpoints"], float(found[0]["not_installed_mvar"]))


def psse_campus(
    run_dir,
    hours=None,
    *,
    plant=None,
    model_set=None,
    variant=None,
    filter_branches=(),
    chain_fingerprint=None,
    chain_stage=None,
    playback=None,
    load_kinds=None,
) -> list:
    """The PSS/E handoff of a ranked run (plan I8): one bundle per island
    critical hour (``island_hours``), or per ``hours`` given, under
    ``psse/``, each named ``p<period>_h<hour>``. Returns the bundles.

    ``plant`` (a ``psse_pack.Plant``) and ``model_set``/``variant`` (the
    GC-01 model set the run's campus is a variant of) go to every bundle's
    PSS/E pack (GC-04d). A campus that declares its plant (``pcc.plant``)
    gives every bundle's PSS/E and EMT pack that plant's ratings, bound to
    this run's campus (``test_battery.plant_ratings``, GC-28); one that
    declares none writes unrated packs, as before. The bundles are written aside and replace ``psse/``
    only once all are written, so a refusal keeps the previous tree and
    leaves no partial one, and a new call never mixes with an older one.
    No hours: no ``psse/`` is written and an earlier one is left as it is.
    ``filter_branches`` (the chosen harmonic filter set,
    ``harmonic_filter_export.chosen_branches``) go to every bundle's RAW.
    ``chain_fingerprint`` with ``chain_stage`` (the study-chain record the
    run is tied to) and ``playback`` (``emt_playback.Playback``) go to every
    bundle's packs (DC 50).
    ``load_kinds`` (``{load unit: kind}``) states the kind of a load whose
    campus does not (``campus_bundle.kinds_of_loads``)."""
    from gridspine.handoff.campus_bundle import export_campus_bundle
    from gridspine.static.frequency import LEDGER

    run_dir = Path(run_dir)
    if model_set is not None and variant is not None:
        campus = build_campus(_cited_spec(run_dir, model_set, variant))
    else:  # one without the other: the pack refuses it, before psse/ is touched
        campus = load_run_campus(run_dir)
    hourly, _ = campus_tables(run_dir)
    ratings = None
    if campus.plant is not None:
        from gridspine.drivers.readback import run_data_hash
        from gridspine.handoff.test_battery import plant_ratings

        ratings = plant_ratings(campus, run_data_hash(run_dir))
    out = run_dir / PSSE_DIR
    stage = _aside(
        run_dir, "partial"
    )  # this call's own: a concurrent call never touches it (GK A2 K1)
    stage.mkdir()
    bundles = []
    try:
        for period, hour in island_hours(run_dir) if hours is None else hours:
            rows = hourly[(hourly["period"] == period) & (hourly["hour"] == hour)][
                ["unit_id", "p_mw", "status"]
            ]
            if rows.empty:
                raise ContractError(f"the run has no hour {hour} in period {period}")
            bundles.append(
                export_campus_bundle(
                    stage,
                    campus,
                    rows.reset_index(drop=True),
                    f"p{period}_h{hour}",
                    ledger=LEDGER,
                    plant=plant,
                    model_set=model_set,
                    variant=variant,
                    ratings=ratings,
                    filter_branches=filter_branches,
                    chain_fingerprint=chain_fingerprint,
                    chain_stage=chain_stage,
                    playback=playback,
                    load_kinds=load_kinds,
                    reactive=hour_reactive(run_dir, period, hour, rows),
                )
            )
        if bundles:
            _swap_in(stage, out)
    finally:
        shutil.rmtree(
            stage, ignore_errors=True
        )  # gone on a refusal; already renamed on success
    return [dataclasses.replace(b, path=out / b.path.name) for b in bundles]


def _aside(run_dir: Path, what: str) -> Path:
    """A fresh hidden sibling of ``psse/`` (``.psse.<what>-<hex>``), unique to the caller."""
    return run_dir / f".{PSSE_DIR}.{what}-{uuid.uuid4().hex}"


def _discard(old) -> None:
    """Delete an aside tree; a failure leaves it hidden beside ``psse/``, which nothing reads."""
    if old is not None:
        try:
            shutil.rmtree(old)
        except OSError:
            pass


#: How often ``_swap_in`` retries when another call swapped its tree in between.
SWAP_TRIES = 8


def _swap_in(stage: Path, out: Path) -> None:
    """Make ``stage`` the ``out`` tree (GK A2 K2): the old tree is renamed aside, the stage renamed in, then the
    aside copy deleted, so ``out`` is always a whole tree, old or new. When a concurrent call's tree lands
    between the two renames, this call's tree replaces it (last writer wins). A failed delete of the aside copy
    leaves a hidden ``.psse.old-*`` beside the new tree, never a half-deleted ``psse/``."""
    for _ in range(SWAP_TRIES):
        old = _aside(out.parent, "old")
        try:
            out.rename(old)
        except FileNotFoundError:
            old = None
        try:
            stage.rename(out)
        except OSError:
            if (
                not out.exists()
            ):  # not a concurrent call: put the old tree back and say why
                if old is not None:
                    old.rename(out)
                raise
            _discard(old)
            continue  # another call's tree landed in between: put it aside too
        _discard(old)
        return
    raise ContractError(
        f"psse: {out} kept changing under concurrent calls; tried {SWAP_TRIES} times"
    )


#: P_ref of a normally open tie (``pcc.tie_normally_open``): its rating
#: stands for the connection the grid-connected checks are made at.
#: (``TIE_OPEN_TOL_MW``, the PCC exchange a normally open tie may show in
#: any hour, lives in ``schema.campus``, shared with the producer's per-hour
#: tie state.)
OPEN_TIE_P_REF = "normally open tie: its rating, the campus file p_connection_mw (grid-connected checks)"


def _requirement(code, campus, pcc, pf):
    """``(requirement, p_ref, p_ref_from)`` at the PCC. For a normally open
    tie the clause says it applies with the tie closed."""
    p_ref, p_ref_from = _p_ref(campus, pcc)
    req = requirement_from(code, p_ref, pf=pf)
    if campus.tie_normally_open:
        req = dataclasses.replace(req, clause=req.clause + OPEN_TIE_CLAUSE)
    return req, p_ref, p_ref_from


def _p_ref(campus, pcc: pd.DataFrame):
    p = campus.params
    hit = p[(p["param"] == "p_connection_mw")]
    peak = float(pcc["import_mw"].abs().max())
    if campus.tie_normally_open and peak > TIE_OPEN_TOL_MW:
        i = pcc["import_mw"].abs().idxmax()
        raise ContractError(
            f"pcc.tie_normally_open is set, but the PCC imports or exports {peak:.3g} MW (period "
            f"{int(pcc.at[i, 'period'])}, hour {int(pcc.at[i, 'hour'])}): the tie conducts, so its transformers "
            "must be sized; remove the flag"
        )
    if len(hit):
        return float(
            hit["value"].iloc[0]
        ), OPEN_TIE_P_REF if campus.tie_normally_open else "campus file p_connection_mw"
    if not peak > 0:
        raise ContractError(
            "the PCC has no import or export in any hour of the prepared periods, so the peak import gives no "
            "connection capacity; set the campus file's pcc p_connection_mw (and, for a normally open tie, "
            "tie_normally_open: true)"
        )
    return peak, "peak |import| over every hour of the prepared periods"


def _size_context(spec, req, hourly, hours):
    """What every hour of ``size_campus`` shares; built once per worker (``every_hour.judge_hours``)."""
    by_hour = {
        (int(p), int(h)): rows for (p, h), rows in hourly.groupby(["period", "hour"])
    }
    return (
        _built(spec, size_campus),
        PreparedFlows(),
        req,
        {h: by_hour.get(h, hourly.iloc[:0]) for h in hours},
    )


def _size_hour(context, at) -> dict:
    """One hour of ``size_campus``: its rows of the per-hour tables without the hour (hours that are alike share
    them), its flows and its reactive correction."""
    campus, flows, req, by_hour = context
    rows = by_hour[at]
    try:
        cases = solve_cases(campus, rows, flows=flows)
        r = reactive_need(campus, rows, req, flows=flows)
    except Exception as exc:
        raise ContractError(
            f"The load flow of period {at[0]} hour {at[1]} failed: {exc}"
        ) from exc
    out = {
        "trafo": [],
        "bus": [],
        "pcc": [],
        "q": [],
        "line": [],
        "cap": [],
        "reactive": r,
        # the sizing reads the transformers alone; the other tables of an hour are not kept twice
        "flows": {
            c: dataclasses.replace(f, bus=None, line=None, series_cap=None)
            for c, f in cases.items()
        },
    }
    for case, f in cases.items():
        key = {"case": case}
        out["pcc"].append(
            {
                **key,
                "converged": f.converged,
                "p_mw": f.pcc_p_mw,
                "q_mvar": f.pcc_q_mvar,
                "losses_mw": f.losses_mw,
                **({"no_supply": f.no_supply} if campus.switches else {}),
            }
        )
        out["trafo"] += [{**key, **r} for r in f.trafo.to_dict("records")]
        out["bus"] += [{**key, **r} for r in f.bus.to_dict("records")]
        out["line"] += [
            {**key, "cable": r["cable"], "i_ka": r["i_ka"]}
            for r in f.line.to_dict("records")
        ]
        out["cap"] += [{**key, **r} for r in f.series_cap.to_dict("records")]
    out["q"].append(
        {
            "converged": r.converged,
            "q0_mvar": r.q0_mvar,
            "q_final_mvar": r.q_final_mvar,
            "q_inverters_mvar": r.q_inverters_mvar,
            "q_comp_mvar": r.q_comp_mvar,
            "compliant_without": r.compliant_without,
        }
    )
    return out


def size_campus(
    run_dir,
    criteria: SizingCriteria = SizingCriteria(),
    profile: str = DEFAULT_PROFILE,
    pf: float | None = None,
    profile_dirs=(),
    workers=1,
    should_stop=None,
    progress=None,
) -> dict:
    """Solve every hour of the run (not only the ranked ones, which are picked
    by their MW: E9-01), size the transformers, and correct each hour into the
    PCC reactive band. The hours run over ``workers`` processes, and
    ``should_stop()`` is asked between them (``parallel.Stopped``, nothing
    written); ``progress(done, total)`` counts them. Every size, verdict and
    count is read from every hour; the bus and transformer tables
    then keep the hours ``campus_hours.kept_hours`` names (the
    connection point's bus every one), and ``HOURS_JSON`` says how many rows
    they leave out. Writes the per-hour tables, ``STUDY_HOURS_CSV``, the two sizing
    tables and the requirement; with switches also ``LF_SWITCH_CSV``,
    ``SC_POSITIONS_CSV`` and ``SC_SWITCH_CSV``. Returns ``{"transformers", "compensation",
    "requirement"}``. ``profile`` may name a project profile in
    ``profile_dirs``; its unconfirmed limits reach the report as
    ``extracted``."""
    from gridspine.static import campus_hours, parallel
    from gridspine.static.every_hour import alike_hours, judge_hours, mark, summarise

    run_dir = Path(run_dir)
    code = load_grid_code(profile, extra_dirs=profile_dirs)
    hourly, pcc = campus_tables(run_dir)
    campus = load_run_campus(run_dir, size_campus)
    req, p_ref, p_ref_from = _requirement(code, campus, pcc, pf)
    hours = sorted({(int(p), int(h)) for p, h in zip(pcc["period"], pcc["hour"])})
    alike = alike_hours(hours, [hourly])
    ran = [0, len(set(alike.values()))]

    def count(done, total):
        ran[:] = done, total
        if progress is not None:
            progress(done, total)

    try:
        parts = judge_hours(
            hours,
            _size_hour,
            _size_context,
            (_run_campus_spec(run_dir, size_campus), req, hourly, hours),
            alike=alike,
            n_workers=workers,
            should_stop=should_stop,
            progress=count,
        )
    except BrokenProcessPool as exc:  # its hour is lost with the process
        logger.error(
            "a process of the load flow ended after %d of %d hours: %s. %s=1 solves the hours one after "
            "another in one process and names an hour that fails",
            *ran,
            exc,
            parallel.WORKERS_ENV,
        )
        raise ContractError(
            f"The load flow stopped after {ran[0]} of {ran[1]} hours, probably because the machine ran out of memory. "
            "Any earlier results are kept. Close other programs and run the study again."
        ) from exc
    flows = {at: part["flows"] for at, part in parts.items()}
    reactive = {at: part["reactive"] for at, part in parts.items()}
    trafo_rows, bus_rows, pcc_rows, q_rows, line_rows, cap_rows = (
        [
            {"period": p, "hour": h, **r}
            for (p, h), part in parts.items()
            for r in part[k]
        ]
        for k in ("trafo", "bus", "pcc", "q", "line", "cap")
    )
    cases = [
        (p, h, case, f)
        for (p, h), of_hour in flows.items()
        for case, f in of_hour.items()
    ]
    require_solved(
        pd.DataFrame(pcc_rows), {c[:3] for c in Supply(cases).cut()}
    )  # before anything is written
    _record_workers(run_dir, "size", parallel.used(workers, ran[1]))
    sizing = size_transformers(flows, campus, criteria)
    comp = size_compensation(reactive, criteria)
    sc_frames, by_position, switch_faults = [], [], []
    for period, block in hourly.groupby("period"):
        installed = set(block.loc[block["status"] == 1, "unit_id"])
        if campus.switches:
            found = position_fault_levels(campus, installed)
            by_position.append(found.positions.assign(period=int(period)))
            switch_faults.append(found.switches.assign(period=int(period)))
            # the sequence networks behind it know no switches: the column says "not calculated"
            levels = found.buses.assign(ikss_min_end_ka=math.nan)
        else:
            levels = campus_fault_levels(campus, installed, end_of_fault=True)
        sc_frames.append(levels.assign(period=int(period)))
    short_circuit = pd.concat(sc_frames, ignore_index=True)
    with_switches = {}
    if campus.switches:
        with_switches = {
            "switch_faults": pd.concat(switch_faults, ignore_index=True),
            "supply": Supply(
                cases, at_connection_point(campus), tuple(switched_over(campus))
            ),
        }
    requirement = {
        "q_limit_mvar": req.q_limit_mvar,
        "clause": req.clause,
        "source": req.source,
        "profile": profile,
        "pf": pf,
        "p_ref_mw": p_ref,
        "p_ref_from": p_ref_from,
    }
    if campus.tie_normally_open:
        requirement["tie_open"] = True
    net = campus.net
    pcc_bus = str(net.bus.at[int(net.ext_grid["bus"].iloc[0]), "name"])
    # named columns: a study without one solved case has no rows, and its tables are read all the same
    bus = pd.DataFrame(bus_rows, columns=["period", "hour", "case", "bus", "vm_pu"])
    trafo = pd.DataFrame(
        trafo_rows, columns=["period", "hour", "case", "trafo", "s_mva", "loading_pct"]
    )
    q = pd.DataFrame(q_rows)
    line = pd.DataFrame(line_rows, columns=["period", "hour", "case", "cable", "i_ka"])
    cap = pd.DataFrame(
        cap_rows, columns=["period", "hour", "case", *SERIES_CAP_COLUMNS]
    )
    switch = pd.DataFrame(
        [
            {"period": p, "hour": h, "case": case, **r}
            for p, h, case, f in cases
            for r in f.switch.to_dict("records")
        ],
        columns=["period", "hour", "case", *SWITCH_COLUMNS],
    )
    compliance = campus_compliance(
        bus=bus,
        trafo=trafo,
        reactive=q,
        sizing=sizing,
        compensation=comp,
        short_circuit=short_circuit,
        requirement=requirement,
        profile=code,
        pcc_bus=pcc_bus,
        bus_kv=dict(zip(net.bus["name"].astype(str), net.bus["vn_kv"].astype(float))),
        held=held_transformers(campus),
        pcc=pd.DataFrame(pcc_rows),
        hours=hours,
        rating=supplier_rating(campus),
        **with_switches,
    )
    compliance = withhold_leading(compliance, _load_demands(run_dir))
    study = campus_hours.study_hours(
        selected_hours(run_dir),
        campus_hours.worst_hours(
            bus,
            trafo,
            line,
            cap,
            q,
            pd.DataFrame(pcc_rows),
            campus_hours.named_hours(compliance, sizing, comp),
            switch,
        ),
    )
    keep, left_out = campus_hours.kept_hours(study, compliance.attrs["failing"])
    tables = {
        LF_TRAFO_CSV: (trafo, campus_hours.trimmed(trafo, keep)),
        LF_BUS_CSV: (
            bus,
            campus_hours.trimmed(bus, keep, bus["bus"].astype(str) == pcc_bus),
        ),
        LF_SWITCH_CSV: (switch, campus_hours.trimmed(switch, keep)),
    }
    per_period = pd.Series([p for p, _ in hours]).value_counts().sort_index()
    solved = pd.DataFrame(pcc_rows).groupby(["period", "hour"])["converged"].all()
    # an hour without a load flow solution has no verdict here; each check counts its own hours in the compliance table
    found = summarise(
        solved.to_dict(),
        hours,
        value=lambda ok: 0.0,
        failed=lambda ok: False if ok else None,
    )
    record = {
        **mark(found),
        "hours_per_period": {str(p): int(n) for p, n in per_period.items()},
        "ranked": int(study["ranked"].sum()),
        "studied_further": len(study),
        "rows_kept_of_hours": len(keep),
        "failing_hours_left_out": left_out,
        "rows": {
            name: {"written": len(kept), "left_out": len(full) - len(kept)}
            for name, (full, kept) in tables.items()
            if len(full)
        },
    }
    _write_text_atomic(
        run_dir / STUDY_HOURS_CSV,
        study.assign(reasons=study["reasons"].map(";".join)).to_csv(index=False),
    )
    _write_text_atomic(run_dir / HOURS_JSON, json.dumps(record, indent=2))
    _write_text_atomic(
        run_dir / LF_TRAFO_CSV, tables[LF_TRAFO_CSV][1].to_csv(index=False)
    )
    _write_text_atomic(run_dir / LF_BUS_CSV, tables[LF_BUS_CSV][1].to_csv(index=False))
    pcc_frame = with_basis(pd.DataFrame(pcc_rows), campus.net)  # LG-05 (GK A R3)
    _write_text_atomic(run_dir / LF_PCC_CSV, pcc_frame.to_csv(index=False))
    _write_text_atomic(run_dir / LF_LINE_CSV, line.to_csv(index=False))
    if (
        campus.series_capacitors.empty
    ):  # GC-01f: no file for a campus without one, and none left from before
        (run_dir / LF_SERIES_CAP_CSV).unlink(missing_ok=True)
    else:
        _write_text_atomic(run_dir / LF_SERIES_CAP_CSV, cap.to_csv(index=False))
    # written for every campus with switches, with or without rows; none for another, and none left from before
    for name, table in {
        LF_SWITCH_CSV: lambda: tables[LF_SWITCH_CSV][1],
        SC_POSITIONS_CSV: lambda: pd.concat(by_position, ignore_index=True),
        SC_SWITCH_CSV: lambda: with_switches["switch_faults"],
    }.items():
        if campus.switches:
            _write_text_atomic(run_dir / name, table().to_csv(index=False))
        else:
            (run_dir / name).unlink(missing_ok=True)
    _write_text_atomic(run_dir / REACTIVE_CSV, q.to_csv(index=False))
    by_hour = {
        (int(p), int(h)): rows for (p, h), rows in hourly.groupby(["period", "hour"])
    }
    campus_sha256 = json.loads(_require(run_dir, CAMPUS_MANIFEST).read_text()).get(
        "campus_sha256"
    )
    dispatch = [
        {
            "period": p,
            "hour": h,
            "campus_sha256": campus_sha256,
            "rows": _rows_key(by_hour[p, h]),
            "converged": reactive[p, h].converged,
            "setpoints": reactive[p, h].setpoints,
            "not_installed_mvar": reactive[p, h].q_comp_mvar,
        }
        for p, h in study[["period", "hour"]].itertuples(index=False)
        if (p, h) in by_hour
    ]
    _write_text_atomic(run_dir / REACTIVE_DISPATCH_JSON, json.dumps(dispatch, indent=2))
    _write_text_atomic(run_dir / SIZING_COMP_CSV, comp.to_csv(index=False))
    _write_text_atomic(run_dir / REQUIREMENT_JSON, json.dumps(requirement, indent=2))
    _write_text_atomic(run_dir / SHORT_CIRCUIT_CSV, short_circuit.to_csv(index=False))
    if run_unstated(run_dir):
        compliance = _compliance_not_judged(run_dir, compliance)
        sizing = _sizing_not_judged(campus, sizing, run_unstated(run_dir))
    _write_text_atomic(run_dir / SIZING_TRAFO_CSV, sizing.to_csv(index=False))
    _write_text_atomic(run_dir / COMPLIANCE_CSV, compliance.to_csv(index=False))
    # Beside the compliance table, never in it (the measure loop reads that):
    # the IBR capability, and the requirements no steady-state check can show.
    ibr = ibr_q_capability(campus, code)
    if ibr is not None:
        _write_text_atomic(run_dir / IBR_CAPABILITY_CSV, ibr.to_csv(index=False))
    else:
        (run_dir / IBR_CAPABILITY_CSV).unlink(
            missing_ok=True
        )  # an earlier profile's table
    curve = ibr_q_curve(campus, code)
    if curve is not None:
        _write_text_atomic(run_dir / IBR_Q_CURVE_CSV, curve.to_csv(index=False))
    else:
        (run_dir / IBR_Q_CURVE_CSV).unlink(
            missing_ok=True
        )  # an earlier profile's table
    reported = reported_requirements(code)
    _write_text_atomic(
        run_dir / REPORTED_REQUIREMENTS_JSON, json.dumps(reported, indent=2)
    )
    return {
        "transformers": sizing,
        "compensation": comp,
        "requirement": requirement,
        "short_circuit": short_circuit,
        "compliance": compliance,
        "ibr_capability": ibr,
        "ibr_q_curve": curve,
        "reported_requirements": reported,
    }


def rate_campus(
    run_dir,
    library=None,
    criteria: SizingCriteria = SizingCriteria(),
    switchgear: SwitchgearAssumptions = SwitchgearAssumptions(),
    cables: CableAssumptions = CableAssumptions(),
) -> dict:
    """Choose a switchgear rating per bus and a cable per run from a sized
    run (DC review 09, ``static/campus_ratings``): reads the short-circuit
    table and the per-case cable currents ``size_campus`` wrote, writes
    ``campus_switchgear_rating.csv``, ``campus_cable_rating.csv`` and the
    assumptions, and returns ``{"switchgear", "cables", "assumptions"}``.
    The campus file is not changed: a declared rating stays, flagged when
    below the chosen one. ``library`` is a path, or None for the shipped
    library; ``criteria.margin`` is the same margin the transformers get."""
    run_dir = Path(run_dir)
    lib = load_asset_library(library)
    campus = load_run_campus(run_dir, rate_campus)
    net = campus.net
    f_hz = int(round(float(net.f_hz)))
    short_circuit = pd.read_csv(
        _require(run_dir, SHORT_CIRCUIT_CSV), dtype={"bus": str}
    )  # a name may be digits only
    sg = choose_switchgear(short_circuit, lib, f_hz, criteria.margin, switchgear)
    lines = pd.read_csv(_require(run_dir, LF_LINE_CSV))
    ith = bus_thermal_currents(short_circuit, f_hz, cables.t_clear_s, switchgear.n)
    names = net.bus["name"].astype(str)
    # with switches: fault levels of some positions only, and hours that a cut-off board leaves without a current
    some_positions = some_hours = None
    if campus.switches:
        if not short_circuit["positions"].eq(short_circuit["positions_total"]).all():
            some_positions = "positions_not_calculated"
        if pd.read_csv(_require(run_dir, LF_PCC_CSV))["no_supply"].notna().any():
            some_hours = "hours_without_supply"
    rows = []
    for i, ln in net.line.iterrows():
        name = str(ln["name"])
        fb, tb = names.at[int(ln.from_bus)], names.at[int(ln.to_bus)]
        mine = lines[lines["cable"].astype(str) == name]
        row = {
            "cable": name,
            "from_bus": fb,
            "to_bus": tb,
            "vn_kv": float(net.bus.at[int(ln.from_bus), "vn_kv"]),
            "length_km": float(ln.length_km),
            "declared_runs": int(ln.parallel),
            "declared_i_ka": float(ln.max_i_ka) * int(ln.parallel),
            "design_basis": CABLE_DESIGN_BASIS,
        }
        if mine.empty or mine["i_ka"].isna().all():
            rows.append(
                {
                    **row,
                    "design_i_ka": math.nan,
                    "design_case": None,
                    "ith_ka": math.nan,
                    "chosen_id": None,
                    "governing": (
                        "no load flow result in any studied hour"
                        if campus.switches
                        else "no load flow reached this cable"
                    ),
                    "flag": "not_rated",
                }
            )
            continue
        top = mine.loc[mine["i_ka"].idxmax()]
        ith_ka = cable_ith_ka(ith, fb, tb)
        c = choose_cable(
            lib,
            vn_kv=row["vn_kv"],
            length_km=row["length_km"],
            i_ka=float(top.i_ka),
            ith_ka=ith_ka,
            margin=criteria.margin,
            a=cables,
            f_hz=f_hz,
        )
        flag = (
            "no_library_cable"
            if c["chosen_id"] is None
            else join_flags(
                "declared_below_chosen"
                if row["declared_i_ka"] < c["chosen_i_ka"] - 1e-12
                else None,
                None if c["withstand_evaluated"] else "withstand_not_evaluated",
                some_hours,
                some_positions,
            )
        )
        rows.append(
            {
                **row,
                "design_i_ka": float(top.i_ka),
                "design_case": f"{top.case}, period {int(top.period)} hour {int(top.hour)}",
                "ith_ka": ith_ka,
                **c,
                "flag": flag,
            }
        )
    cb = (
        pd.DataFrame(rows)
        if rows
        else pd.DataFrame(columns=["cable", "from_bus", "to_bus", "vn_kv", "chosen_id"])
    )
    assumptions = assumptions_table(switchgear, cables) + [
        {
            "applies_to": "cables",
            "name": "design_cases",
            "value": CABLE_DESIGN_BASIS,
            "unit": "",
            "source": "computed",
        },
        {
            "applies_to": "both",
            "name": "margin",
            "value": criteria.margin,
            "unit": "",
            "source": "declared",
        },
    ]
    if campus.switches:
        assumptions.append(
            {
                "applies_to": "cables",
                "name": "switch_position",
                "value": CABLE_SWITCH_BASIS,
                "unit": "",
                "source": "computed",
            }
        )
        # a bus without supply in every position has no fault level, and says why
        dead = short_circuit.groupby("bus")["ikss_max_ka"].apply(
            lambda x: x.isna().all()
        )
        sg.loc[sg["bus"].map(dead).astype(bool), "governing"] = (
            f"no fault level: {NO_SUPPLY_ANYWHERE.removeprefix('Not judged: ')}"
        )
        if some_positions:
            sg["flag"] = [join_flags(flag, some_positions) for flag in sg["flag"]]
    if (
        "vd_r_basis" in cb
    ):  # LG-05 (GK A R3): only a chosen cable with r_basis shows it, so a library without keeps its bytes
        if (cb["vd_r_basis"] == BASIS_NOTE.format(f_hz=f_hz)).any():
            assumptions.append(
                {
                    "applies_to": "cables",
                    "name": "cable_r_basis",
                    "value": BASIS_NOTE.format(f_hz=f_hz),
                    "unit": "",
                    "source": "assumed",
                }
            )
        else:
            cb = cb.drop(columns="vd_r_basis")
    _write_text_atomic(run_dir / SWITCHGEAR_RATING_CSV, sg.to_csv(index=False))
    _write_text_atomic(run_dir / CABLE_RATING_CSV, cb.to_csv(index=False))
    _write_text_atomic(
        run_dir / RATING_ASSUMPTIONS_JSON, json.dumps(assumptions, indent=2)
    )
    return {"switchgear": sg, "cables": cb, "assumptions": assumptions}


def invest_campus(
    run_dir,
    library=None,
    criteria: SizingCriteria = SizingCriteria(),
    profile: str = DEFAULT_PROFILE,
    pf: float | None = None,
    profile_dirs=(),
    pcc_switchgear: bool = True,
    method: str = "least_cost",
    progress=None,
    should_stop=None,
    parallel: ParallelRules = ParallelRules(),
    pcc_tap_control: str = "campus",
    workers=1,
    limit: JointLimit = JointLimit(),
    on_hours=None,
    due=None,
    cables: CableAssumptions = CableAssumptions(),
) -> dict:
    """Least-cost electrical assets for a ranked run, AC-checked at every hour
    of the solved project (module docstring). ``library`` is a path, or None for the shipped library;
    ``profile`` may be a project profile in ``profile_dirs``, as for
    ``size_campus``. ``pcc_switchgear`` False leaves the PCC's switchgear to
    the grid operator (``select_assets``); the choice is written with the
    results. ``cables`` are the assumptions of ``rate_campus``: a bought cable
    passes the same checks.
    Writes the investment files and returns ``{"investment", "cost",
    "compliance", "history", "dispatch", "spec", "unresolved", "scope"}``.

    ``method="milp"`` chooses jointly (plan C11, ``campus_joint``) over a set
    of hours, starting from the selected ones, until the purchase holds at
    every hour or ``limit`` is reached; then the least-cost choice stands. It
    also writes ``campus_milp_history.csv`` and ``campus_milp_comparison.csv``;
    its result adds ``milp_history``, ``comparison``, ``summary`` and
    ``fallback``. ``progress`` is told once per iteration of its loop.

    The hours are those of the solved project, read from it unless ``due``
    (``due_hours`` of this run) gives them: a caller that must not read the
    project then. They run over ``workers`` processes; ``on_hours(done, total)`` is
    told as they finish and ``should_stop()`` is asked between them. A stop
    raises ``parallel.Stopped`` and writes nothing, but for the joint choice
    once the least-cost one is made: that one is then written, with
    ``summary["stop"] == "cancelled"``.

    ``parallel`` are the rules for adding units next to existing
    transformers (plan C13, ``campus_invest.ParallelRules``); the defaults
    are the owner's, all assumed, and are written to
    ``campus_invest_scope.json`` with the PCC switchgear setting.

    ``pcc_tap_control`` says who moves the taps of the transformers at the
    PCC (plan C15): ``campus`` (default; the study may move them) or
    ``grid_operator`` (they stay at the file's taps). It is written to the
    scope file too, and the taps of the re-check to
    ``campus_invest_taps.csv``."""
    if method not in METHODS:
        raise ContractError(
            f"unknown investment method {method!r}; allowed {list(METHODS)}"
        )
    if method != "milp" and progress is not None:
        raise ContractError(
            "progress belongs to method='milp'; the least-cost pick has no iterations to tell"
        )
    run_dir = Path(run_dir)
    hourly, pcc = campus_tables(run_dir)
    selection = study_hours(run_dir)
    spec = _run_campus_spec(run_dir)
    lib = load_asset_library(library)
    grid_code = load_grid_code(profile, extra_dirs=profile_dirs)
    req, _, _ = _requirement(grid_code, build_campus(spec), pcc, pf)
    # YAML reads the name ``1:`` as a number; every table of the study has names as text
    spec["campus"].update(
        {
            k: {str(name): e for name, e in spec["campus"][k].items()}
            for k in ("buses", "transformers", "cables", "units")
            if spec["campus"].get(k)
        }
    )
    hours, missing = _every_hour(run_dir, hourly, due)
    if missing:
        raise ContractError(
            f"the run's tables lack {len(missing)} of the {len(hours) + len(missing)} hours of the solved "
            f"project (first: period {missing[0][0]}, hour {missing[0][1]}), so a purchase cannot be "
            "judged at every hour; prepare the run again"
        )
    how = HourRun(workers, alike_hours(hours, [hourly]), should_stop, on_hours)
    kw = {
        "pcc_switchgear": pcc_switchgear,
        "pcc_tap_control": pcc_tap_control,
        "run": how,
        "cables": cables,
        "not_judged": {
            eid: f"{UNJUDGED_NOTE}{unstated_reason({eid: pair})}"
            for eid, pair in run_unstated(run_dir).items()
        },
        "period_years": json.loads(_require(run_dir, CAMPUS_MANIFEST).read_text()).get(
            "period_weightings"
        ),
    }
    if method == "milp":
        start = [
            (int(p), int(h))
            for p, h in selection[["period", "hour"]].itertuples(index=False)
        ]
        out = select_joint(
            spec,
            hourly,
            hours,
            start,
            lib,
            req,
            grid_code,
            criteria,
            parallel_rules=parallel,
            limit=limit,
            progress=progress,
            **kw,
        )
    else:
        out = select_assets(
            spec,
            hourly,
            pd.DataFrame(hours, columns=["period", "hour"]),
            lib,
            req,
            grid_code,
            criteria,
            parallel=parallel,
            **kw,
        )
    _record_workers(run_dir, "invest", used(workers, len(hours)))
    out["scope"] = {
        **out["scope"],
        "hours_rule": HOURS_RULE,
        "hours_total": len(hours),
        "hours_judged": out["summary"]["hours_judged"]
        if method == "milp"
        else len(hours) - len(unsolved_hours(out["state"].study)),
    }
    build_campus(out["spec"])  # the invested file must build before it is written
    out["compliance"] = _compliance_not_judged(run_dir, out["compliance"])
    _reactive_not_judged(run_dir, out)
    _bays_as_drawn(run_dir, out["investment"])
    _write_text_atomic(run_dir / INVESTMENT_CSV, out["investment"].to_csv(index=False))
    _write_text_atomic(run_dir / COST_CSV, out["cost"].to_csv(index=False))
    _write_text_atomic(
        run_dir / INVESTED_YAML, yaml.safe_dump(out["spec"], sort_keys=False)
    )
    demands = _load_demands(run_dir)
    out["compliance"] = withhold_leading(out["compliance"], demands)
    if left := leading_left_out(demands):
        # Beside ``band_distance``: it was measured without these loads' reactive power.
        out["scope"]["leading_left_out"] = left
    _write_text_atomic(
        run_dir / COMPLIANCE_INVESTED_CSV, out["compliance"].to_csv(index=False)
    )
    _write_text_atomic(run_dir / INVEST_HISTORY_CSV, out["history"].to_csv(index=False))
    _write_text_atomic(
        run_dir / INVEST_DISPATCH_CSV, out["dispatch"].to_csv(index=False)
    )
    _write_text_atomic(run_dir / INVEST_SCOPE_JSON, json.dumps(out["scope"], indent=2))
    _write_text_atomic(run_dir / INVEST_TAPS_CSV, out["taps"].to_csv(index=False))
    if method == "milp":
        _write_text_atomic(
            run_dir / MILP_HISTORY_CSV, out["milp_history"].to_csv(index=False)
        )
        _write_text_atomic(
            run_dir / MILP_COMPARISON_CSV, out["comparison"].to_csv(index=False)
        )
    return out


# --- the verdicts at another load power factor (LOAD-PF-1) --------------------

LOAD_PF_CSV = "campus_load_pf.csv"
LOAD_PF_LOADS_CSV = "campus_load_pf_loads.csv"


def _load_demands(run_dir):
    """The run's ``LOAD_DEMANDS_CSV``, or None for a run prepared before there was one. A table that should be there
    and is not is refused: without it a leading demand would pass unseen."""
    path = Path(run_dir) / LOAD_DEMANDS_CSV
    if not path.is_file():
        if json.loads(_require(Path(run_dir), CAMPUS_MANIFEST).read_text()).get(
            LOAD_DEMANDS_KEY
        ):
            raise ContractError(
                f"{path.name} is missing, so a reactive demand the project states could go unseen; run the study again"
            )
        return None
    return pd.read_csv(path, dtype={"unit": str, "load": str})


def load_pf_campus(
    run_dir,
    criteria: SizingCriteria = SizingCriteria(),
    profile: str = DEFAULT_PROFILE,
    pf: float | None = None,
    profile_dirs=(),
    k: int = DEFAULT_K,
    pcc_tap_control: str = "campus",
    load_kinds: dict | None = None,
) -> dict:
    """The checks a load's assumed power factor can turn, at a lower value and at 1.0 (``static/campus_load_pf``), on
    the campus with its bought equipment, or as described when the run bought none. Takes the settings of the run.
    ``load_kinds`` (``{unit: kind}``) is what the project says now: where it contradicts a template's kind in the file
    (``kinds_of_loads``), the file's number stays and the lower value goes by the project's kind.
    Writes ``campus_load_pf.csv`` (one row per case and check) and ``campus_load_pf_loads.csv`` (the loads that moved);
    both are empty when every load's power factor was given. Returns ``{"checks", "loads"}``."""
    from gridspine.handoff.campus_bundle import kinds_of_loads

    run_dir = Path(run_dir)
    hourly, pcc = campus_tables(run_dir)
    code = load_grid_code(profile, extra_dirs=profile_dirs)
    campus = load_run_campus(run_dir)
    req, _, _ = _requirement(code, campus, pcc, pf)
    now = {
        u: k.contradicts[1]
        for u, k in kinds_of_loads(campus, load_kinds).items()
        if k.contradicts
    }
    invested = run_dir / INVESTED_YAML
    spec = (
        load_yaml(invested.read_bytes())
        if invested.is_file()
        else _run_campus_spec(run_dir)
    )
    links = _unchanged_project(run_dir).links
    fronts = (
        links.index[links["harmonic_source"] == "active-front-end"]
        if "harmonic_source" in links
        else ()
    )
    out = load_pf_cases(
        spec,
        hourly,
        pd.read_csv(_require(run_dir, METRICS_CSV)),
        study_hours(run_dir),
        req,
        code,
        criteria,
        k=k,
        pcc_tap_control=pcc_tap_control,
        active_front_ends=frozenset(map(str, fronts)),
        project_kinds=now,
        demands=_load_demands(run_dir),
    )
    # no pass here either that rests on two links which may be one connection
    checks = out["checks"]
    judged = _compliance_not_judged(
        run_dir,
        checks.assign(
            status_as_is=checks["status"], status_with_measures=checks["status"]
        ),
    )
    out["checks"] = judged.assign(status=judged["status_as_is"])[list(LOAD_PF_COLUMNS)]
    _write_text_atomic(run_dir / LOAD_PF_CSV, out["checks"].to_csv(index=False))
    _write_text_atomic(run_dir / LOAD_PF_LOADS_CSV, out["loads"].to_csv(index=False))
    return out


# --- the harmonic screen (grid-to-process issue 17) --------------------------

HARMONICS_CSV = "campus_harmonics.csv"

SK_FROM_NETWORK = "the project's PoC fault level (eh_sk_mva)"
SK_TYPICAL = "typical for the PoC voltage (the draft's fallback; the project gives no fault level)"
SK_CAMPUS = "the campus description (uploaded or edited)"


def _pcc_sk_min(pcc: dict) -> float:
    v = pcc["sk_min_mva"]
    return float(v["value"] if isinstance(v, dict) else v)


def _stated_sk_max(pcc: dict) -> float | None:
    """The PCC's highest fault level when someone stated it, the project included. A value the draft had to assume
    is no maximum, whatever its number: it is a copy of the other end, or typical for the voltage."""
    return (
        float(pcc["sk_max_mva"]["value"]) if _is_stated(pcc.get("sk_max_mva")) else None
    )


def _is_stated(value) -> bool:
    """Whether someone stated this campus value, rather than the draft assuming it (``schema.sources``)."""
    return isinstance(value, dict) and not is_assumed(value.get("source"))


def _sk_source(campus: dict, n) -> tuple[str, bool]:
    """Where the campus PCC's minimum fault level came from, and whether it is
    the producer's typical fallback."""
    from gridspine.producers.campus import _typical_sk

    pcc = campus["campus"]["pcc"]
    sk = _pcc_sk_min(pcc)
    bus = pcc.get("pypsa_name")
    given = math.nan
    if bus in n.buses.index and "eh_sk_mva" in n.buses.columns:
        try:
            given = float(n.buses.at[bus, "eh_sk_mva"])
        except (TypeError, ValueError):
            given = math.nan
    if math.isfinite(given) and given > 0:
        if math.isclose(sk, given, rel_tol=1e-9):
            return SK_FROM_NETWORK, False
    elif not _is_stated(pcc["sk_min_mva"]) and math.isclose(
        sk, _typical_sk(float(pcc["vn_kv"]))[0], rel_tol=1e-9
    ):
        return SK_TYPICAL, True
    return SK_CAMPUS, False


def _unchanged_project(run_dir: Path):
    """The project network a run was prepared from, refused when it changed
    since (its sha256 is in the manifest)."""
    manifest = json.loads(_require(run_dir, CAMPUS_MANIFEST).read_text())
    network_path = Path(manifest["network_path"])
    with netcdf_lock():  # one block: no save lands between the check and the read
        if (
            not network_path.is_file()
            or _sha256_file(network_path) != manifest["network_sha256"]
        ):
            raise ContractError(
                "the project changed since this campus run was prepared; prepare the run again"
            )
        return load_solved_network(network_path)


def _ups_names(spec: dict) -> set:
    """The project elements that the campus description drafts as UPSs."""
    return {
        u.get("pypsa_name")
        for u in (spec["campus"].get("units") or {}).values()
        if u.get("kind") == "ups"
    }


def _screen_inputs(run_dir, profile, profile_dirs):
    """A prepared run's campus description, its project network (refused when
    it changed since the run was prepared) and the grid-code profile."""
    n = _unchanged_project(run_dir)
    campus = _run_campus_spec(run_dir)
    return campus, n, load_grid_code(profile, extra_dirs=profile_dirs)


def _screen_frame(
    pocs,
    units,
    unit_assumed,
    sk_source,
    typical,
    profile,
    limit_assumed,
    poc_columns,
    unit_columns,
) -> pd.DataFrame:
    """One ``level`` ``poc`` row per PoC and one ``unit`` row per unit, with
    the S_k source, the profile and the ``assumed`` flag."""
    frames = []
    for level, df, extra in (
        ("poc", pocs, bool(unit_assumed.any())),
        ("unit", units, unit_assumed),
    ):
        df = df.copy()
        df.insert(0, "level", level)
        df["sk_mva_source"] = sk_source
        df["profile"] = profile
        df["assumed"] = limit_assumed | typical | extra
        if typical:
            df["note"] = df["note"].map(
                lambda s: (
                    f"S_k is {SK_TYPICAL}, so no verdict here is a pass to rely on; {s}"
                )
            )
        frames.append(df)
    columns = [
        "level",
        *dict.fromkeys((*unit_columns[:2], *poc_columns, *unit_columns)),
        "sk_mva_source",
        "profile",
        "assumed",
    ]
    return pd.concat(frames, ignore_index=True).reindex(columns=columns)


def harmonics_campus(
    run_dir, profile: str = DEFAULT_PROFILE, profile_dirs=(), law: str = "iec"
) -> pd.DataFrame:
    """The harmonic screen of a prepared run (``static/harmonics.py``),
    written to ``campus_harmonics.csv``: one ``level`` ``poc`` row and one
    ``unit`` row per harmonic source.

    S_k is the campus PCC's minimum case; ``sk_mva_source`` says whether it is
    the project's own fault level, the draft's typical fallback (the row is
    then ``assumed`` and says so) or the campus description's. The unit inputs
    are read from the project network the run was prepared from, which must
    be unchanged since (its sha256 is in the manifest). When the run holds a
    field background (``import_background_campus``), a second ``poc`` row
    labelled "with background" sums it with the plant's U_h (IEC 61000-3-6)."""
    from gridspine.static import harmonics as hm

    run_dir = Path(run_dir)
    campus, n, code = _screen_inputs(run_dir, profile, profile_dirs)
    limits, cited = hm.limits_from_profile(code)

    pcc = campus["campus"]["pcc"]
    poc = str(pcc["bus"])
    sk = _pcc_sk_min(pcc)
    sk_source, typical = _sk_source(campus, n)
    study = hm.harmonic_table(
        harmonic_units(n, poc, ups=_ups_names(campus)), {poc: sk}, limits, law=law
    )
    pocs = _with_background(run_dir, study.pocs, limits, law)

    limit_assumed = not cited or any(c["source"] != "code" for c in cited)
    unit_demo = study.units["spectrum_source"].astype(str).str.startswith("demo")
    out = _screen_frame(
        pocs,
        study.units,
        unit_demo,
        sk_source,
        typical,
        profile,
        limit_assumed,
        hm.POC_COLUMNS,
        hm.UNIT_COLUMNS,
    )
    _write_text_atomic(run_dir / HARMONICS_CSV, out.to_csv(index=False))
    return out


# --- the flicker screen (grid-to-process issue 17) ---------------------------

FLICKER_CSV = "campus_flicker.csv"


def flicker_units(n, poc: str) -> pd.DataFrame:
    """The fluctuating loads of a project network, all lumped at ``poc``:
    every Link that is a process unit (``eh_process``) or names a flicker
    step. A unit with an input missing is kept (the screen says "no input")."""
    links = n.links

    def col(name, default):
        return (
            links[name]
            if name in links.columns
            else pd.Series(default, index=links.index, dtype=object)
        )

    process = col("eh_process", False).map(
        lambda v: str(v).strip().lower() in ("true", "1", "1.0")
    )
    chosen = links.index[process | col("flicker_step_mva", None).notna()]
    return pd.DataFrame(
        {
            "unit": list(chosen),
            "poc": poc,
            "step_mva": list(col("flicker_step_mva", None).reindex(chosen)),
            "changes_per_min": list(
                col("flicker_changes_per_min", None).reindex(chosen)
            ),
        },
        columns=["unit", "poc", "step_mva", "changes_per_min"],
    )


def flicker_campus(
    run_dir, profile: str = DEFAULT_PROFILE, profile_dirs=()
) -> pd.DataFrame:
    """The flicker screen of a prepared run (``static/flicker.py``), written
    to ``campus_flicker.csv``: one ``level`` ``poc`` row and one ``unit`` row
    per process unit, with S_k and its source as in ``harmonics_campus``."""
    from gridspine.static import flicker as fl

    run_dir = Path(run_dir)
    campus, n, code = _screen_inputs(run_dir, profile, profile_dirs)
    limits, cited = fl.limits_from_profile(code)

    pcc = campus["campus"]["pcc"]
    poc = str(pcc["bus"])
    sk_source, typical = _sk_source(campus, n)
    study = fl.flicker_table(flicker_units(n, poc), {poc: _pcc_sk_min(pcc)}, limits)

    limit_assumed = not cited or any(c["source"] != "code" for c in cited)
    out = _screen_frame(
        study.pocs,
        study.units,
        pd.Series(False, index=study.units.index),
        sk_source,
        typical,
        profile,
        limit_assumed,
        fl.POC_COLUMNS,
        fl.UNIT_COLUMNS,
    )
    _write_text_atomic(run_dir / FLICKER_CSV, out.to_csv(index=False))
    return out


# --- dips to trips and the restart sequence (grid-to-process issue 12b) -----

DIP_TRIPS_CSV = "campus_dip_trips.csv"
RESTART_CSV = "campus_restart.csv"
#: The driver's own assumptions, beside ``ride_through.LEDGER`` and ``restart_sequence.LEDGER``.
RESTART_LEDGER = (
    "after a grid dip, the units that restart are those any dip class trips (with the EN 50160 classes, the "
    "worst class's set); a unit with no ride-through curve is assumed to trip (conservative)",
    "an island transition trips every process unit (assumed: no ride-through bridge; conservative)",
    "the island's pickup blocks order the restart after an island transition; after a grid dip the grid is back "
    "and the units are picked up one per step",
    "the island's minimum short-circuit power is its gensets' sum of s_mva / xd_pp (subtransient) less the "
    "genset_redundancy_n largest (N+k, as the firm genset MW), divided by c_min at the gensets' bus voltage; a "
    "genset missing s_mva or xd_pp makes it unknown; grid-forming storage support is not counted (conservative)",
    "rate and mass pull come from the project network (rate_basis, mass_pull_basis); stores and loads on the "
    "product path are not branches (assumed)",
)


def _island_source(campus: Campus):
    """``(island Source or None, note, pickup blocks or None)`` of a built campus.

    The island's minimum case is its genset fleet less the ``genset_redundancy_n`` units with the largest
    S_k'' (the N+k rule of ``site_peak.firm_genset_mw``), each s_mva / xd_pp, given as ``sk_min_mva`` so
    ``motor_start.short_circuit_power`` divides by c_min at the gensets' bus voltage. A genset missing s_mva or
    xd_pp makes the source unknown: a partial sum is never used."""
    from gridspine.static import motor_start as ms

    req = (campus.island or {}).get("requirements") or {}
    values = req.get("values") or {}
    blocks = values.get("pickup_blocks") or None
    gensets = list(campus.units.index[campus.units["kind"] == "genset"])
    if not gensets:
        return (
            None,
            "no genset on the island: its short-circuit power is unknown",
            blocks,
        )
    p = campus.params
    sks, kvs = [], []
    for uid in gensets:
        xd = p.loc[(p["element"] == uid) & (p["param"] == "xd_pp"), "value"]
        s_mva = _num_or_none(campus.units.at[uid, "s_mva"])
        x = _num_or_none(xd.iloc[0]) if len(xd) else None
        if s_mva is None or s_mva <= 0 or x is None or x <= 0:
            return (
                None,
                f"genset {uid} has no s_mva or xd_pp: the island's short-circuit power is unknown",
                blocks,
            )
        sks.append(s_mva / x)
        bus = campus.units.at[uid, "bus"]
        kv = campus.net.bus.loc[campus.net.bus["name"] == bus, "vn_kv"]
        if len(kv):
            kvs.append(float(kv.iloc[0]))
    k = int(_num_or_none(values.get("genset_redundancy_n")) or 0)
    kept = sorted(sks, reverse=True)[k:]
    if not kept:
        return (
            None,
            f"genset N+{k} leaves no genset: the island's short-circuit power is unknown",
            blocks,
        )
    # Several bus voltages: the highest, whose c_min (1.0 above 1 kV) gives the smaller S_sc.
    vn = max(kvs) if kvs else None
    note = (
        f"island: {len(kept)} of {len(sks)} gensets (N+{k}), S_k'' {sum(kept):g} MVA"
        + ("" if vn is not None else "; no bus voltage, so c is 1.0")
    )
    return ms.Source(sk_min_mva=sum(kept), vn_kv=vn), note, blocks


def _num_or_none(v) -> float | None:
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _stamp(df: pd.DataFrame, level: str, **cols) -> pd.DataFrame:
    df = df.copy()
    df.insert(0, "level", level)
    for k, v in cols.items():
        df[k] = v
    return df


def restart_campus(
    run_dir, profile: str = DEFAULT_PROFILE, profile_dirs=()
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """The dip and restart screens of a prepared run (``static/ride_through.py``,
    ``static/restart_sequence.py``), written to ``campus_dip_trips.csv`` and ``campus_restart.csv``.

    ``campus_dip_trips.csv``: one ``class`` row per process unit and dip class (trips, rides or unknown), one
    ``unit`` row per unit with its expected lost tonnes a year, and one ``total`` row. The dip statistics are the
    demo's, and every row says so (``dip_stats_source``).

    ``campus_restart.csv``: per ``transition`` (``trip``, ``island``), one ``unit`` row per restarted unit, one
    ``event`` row per timeline event and one ``total`` row. A grid trip screens each motor start on the PCC's
    minimum case, an island transition on the island's gensets (``RESTART_LEDGER``). The unit inputs are read
    from the project network the run was prepared from, which must be unchanged since."""
    from gridspine.drivers import process_chain as pc
    from gridspine.drivers.process_chain import restart_units
    from gridspine.static import motor_start as ms
    from gridspine.static import restart_sequence as rs
    from gridspine.static import ride_through as rt

    run_dir = Path(run_dir)
    campus, n, code = _screen_inputs(run_dir, profile, profile_dirs)
    limit, clause = ms.limit_from_profile(code)
    lim = (code or {}).get("rvc_limit_pct")
    limit_assumed = (
        limit is None or not isinstance(lim, dict) or lim.get("source") != "code"
    )
    pcc = campus["campus"]["pcc"]
    sk_source, typical = _sk_source(campus, n)
    poc_source = ms.Source(sk_min_mva=_pcc_sk_min(pcc), vn_kv=float(pcc["vn_kv"]))
    island_source, island_note, blocks = _island_source(build_campus(campus))

    units = restart_units(n)
    bases = units.set_index("unit")[["rate_basis", "mass_pull_basis"]]
    bases["product"] = [
        pc.shortfall_product(n, u) for u in bases.index
    ]  # what each unit's tonnes are of
    trips = rt.trip_table(units)
    lost = rt.lost_tonnes_table(units).join(bases, on="unit")
    total = rt.lost_tonnes_total(lost)
    dip = pd.concat(
        [
            _stamp(trips, "class"),
            _stamp(lost, "unit"),
            _stamp(pd.DataFrame([total]), "total"),
        ],
        ignore_index=True,
    )
    dip["profile"] = profile
    dip["product"] = dip.pop("product")  # last: a reader by position sees no shift
    _write_text_atomic(run_dir / DIP_TRIPS_CSV, dip.to_csv(index=False))

    tripped = set(trips.loc[trips["verdict"].isin(("trips", "unknown")), "unit"])
    frames = []
    for transition, chosen, kw in (
        ("trip", units[units["unit"].isin(tripped)], {"poc_source": poc_source}),
        ("island", units, {"island_source": island_source, "pickup_blocks": blocks}),
    ):
        table, timeline, tot = rs.restart_sequence(
            chosen, transition, limit_pct=limit, **kw
        )
        table = table.join(bases, on="unit")
        if transition == "trip":
            no_curve = set(units.loc[units["ride_through_curve"].isna(), "unit"])
            table["note"] = [
                f"no ride-through curve: assumed to trip; {s}" if u in no_curve else s
                for u, s in zip(table["unit"], table["note"])
            ]
            timeline["note"] = [
                f"{s} (assumed: no ride-through curve)"
                if u in no_curve and ev == "trip"
                else s
                for u, ev, s in zip(
                    timeline["unit"], timeline["event"], timeline["note"]
                )
            ]
        else:
            table["note"] = [f"{island_note}; {s}" for s in table["note"]]
        src = (
            sk_source
            if transition == "trip"
            else ("island gensets" if island_source else "none")
        )
        assumed = limit_assumed or (typical if transition == "trip" else True)
        frames += [
            _stamp(
                table, "unit", transition=transition, sk_mva_source=src, assumed=assumed
            ),
            _stamp(timeline, "event", transition=transition),
            _stamp(
                pd.DataFrame([tot]),
                "total",
                sk_mva_source=src,
                assumed=assumed,
                limit_pct=limit,
                limit_clause=clause,
            ),
        ]
    restart = pd.concat(frames, ignore_index=True)
    restart["profile"] = profile
    restart["product"] = restart.pop(
        "product"
    )  # last: a reader by position sees no shift
    _write_text_atomic(run_dir / RESTART_CSV, restart.to_csv(index=False))
    return dip, restart


# --- the current-distortion screen (datacenter readiness 12, part 1) --------

TDD_CSV = "campus_tdd.csv"


def _rated_load_mva(campus) -> float | None:
    """I_L as MVA: the rated campus load, sum p_mw / pf over the ``load``
    units (all behind the one PCC). None when the campus has none."""
    loads = campus.units[campus.units["kind"] == "load"]
    if loads.empty:
        return None
    return float((loads["p_mw"] / loads["pf"]).sum())


def tdd_campus(
    run_dir, profile: str = DEFAULT_PROFILE, profile_dirs=(), law: str = "iec"
) -> pd.DataFrame:
    """The current-distortion screen of a prepared run
    (``static/current_tdd.py``), written to ``campus_tdd.csv``: one ``level``
    ``poc`` row for the PCC.

    The harmonic sources and their spectra are the harmonic screen's
    (``harmonic_units``), S_sc is the PCC's minimum case with its source as in
    ``harmonics_campus``, and I_L is the rated campus load (``assumed``). The
    profile's ``current_tdd_standard`` names the limits; without it the row
    is ``unknown``. A unit that feeds the AC side (``generation``) puts the
    PCC on the table's strictest row."""
    from gridspine.static import current_tdd as td

    run_dir = Path(run_dir)
    campus, n, code = _screen_inputs(run_dir, profile, profile_dirs)
    standard, _ = td.standard_from_profile(code)

    pcc = campus["campus"]["pcc"]
    poc = str(pcc["bus"])
    sk_source, typical = _sk_source(campus, n)
    pocs = td.tdd_table(
        harmonic_units(n, poc, ups=_ups_names(campus)),
        {poc: _pcc_sk_min(pcc)},
        {poc: _rated_load_mva(build_campus(campus))},
        {poc: float(pcc["vn_kv"])},
        standard,
        law=law,
        basis=(td.STRICTER, td.I_L_NOTE),
        generation_by_poc={poc: synchronous_generation(n)},
    )
    # Every row is assumed: I_L is the rated campus load, and the table values are not verified. The screen
    # has PoC rows only, so the unit level is empty.
    out = _screen_frame(
        pocs,
        pocs.iloc[0:0],
        pd.Series(dtype=bool),
        sk_source,
        typical,
        profile,
        True,
        td.POC_COLUMNS,
        td.POC_COLUMNS,
    )
    _write_text_atomic(run_dir / TDD_CSV, out.to_csv(index=False))
    return out


# --- the harmonic impedance scan (datacenter grid readiness issue 12) -------

HARMONIC_SCAN_CSV = "campus_harmonic_scan.csv"
HARMONIC_ENVELOPE_CSV = "campus_harmonic_envelope.csv"
HARMONIC_RESONANCE_CSV = "campus_harmonic_resonance.csv"


def harmonic_scan_campus(run_dir, profile: str = DEFAULT_PROFILE, profile_dirs=()):
    """The harmonic impedance scan of a prepared run from its PCC
    (``static/harmonic_scan.py``), written to ``campus_harmonic_scan.csv``
    (R(h), X(h) per short-circuit case and capacitor state),
    ``campus_harmonic_envelope.csv`` and ``campus_harmonic_resonance.csv``.

    The orders that count are 6k +- 1 and every order a harmonic source's
    spectrum injects (vendor or demo default, as the harmonic screen takes
    them), read from the project network, which must be unchanged since the
    run was prepared. While two links may be one connection (``run_unstated``)
    no resonance reads "clear" (``_screen_not_judged``) and the notes say why.
    Returns the ``ScanStudy``."""
    from gridspine.static import harmonic_scan as hs
    from gridspine.static import harmonics as hm

    run_dir = Path(run_dir)
    n = _unchanged_project(run_dir)
    campus = load_run_campus(run_dir)
    bus, cases, notes = hs.campus_cases(campus)
    spectrum_orders, demo, unseen = set(), False, []
    for u in harmonic_units(n, str(campus.net.bus.at[bus, "name"])).to_dict("records"):
        spectrum, source = hm.unit_spectrum(
            u["harmonic_source"], u["harmonic_spectrum"]
        )
        if spectrum is None:
            unseen.append(hm.unit_label(u))
        spectrum_orders.update(h for h, pct in (spectrum or {}).items() if pct > 0)
        demo |= bool(spectrum) and source.startswith("demo")
    limit, cited = hs.clearance_from_profile(
        load_grid_code(profile, extra_dirs=profile_dirs)
    )
    not_code = bool(cited) and cited[0]["source"] != "code"
    if not_code:
        notes.append(
            f"the resonance clearance is {cited[0]['source']}, not the grid code's"
        )
    if unseen:
        notes.append(
            f"no harmonic spectrum for {hm.name_list(unseen)}: a resonance is judged on the characteristic "
            "orders and the known spectra only"
        )
    study = hs.impedance_scan(
        campus.net,
        bus,
        cases,
        spectrum_orders=sorted(spectrum_orders),
        spectrum_demo=demo,
        limit_h=limit,
        limit_assumed=not_code,
        notes=notes,
    )
    unstated = run_unstated(run_dir)
    if unstated:
        study = dataclasses.replace(
            study,
            resonance=_screen_not_judged(study.resonance),
            notes=[_unjudged_note(unstated), *study.notes],
        )
    for name, df in (
        (HARMONIC_SCAN_CSV, study.scan),
        (HARMONIC_ENVELOPE_CSV, study.envelope),
        (HARMONIC_RESONANCE_CSV, study.resonance),
    ):
        _write_text_atomic(run_dir / name, df.to_csv(index=False))
    return study


# --- the harmonic filter design (DC template review 08) ---------------------

HARMONIC_FILTER_CSV = "campus_harmonic_filter.csv"
HARMONIC_FILTER_BRANCHES_CSV = "campus_harmonic_filter_branches.csv"
HARMONIC_FILTER_SCAN_CSV = "campus_harmonic_filter_scan.csv"
HARMONIC_FILTER_ENVELOPE_CSV = "campus_harmonic_filter_envelope.csv"
#: The reactive balance columns added to every design row; filled on the chosen row only.
BALANCE_COLUMNS = (
    "q_cap_without_mvar",
    "q_cap_with_mvar",
    "q_ind_without_mvar",
    "q_ind_with_mvar",
    "balance_note",
)
BALANCE_NOT_SIZED = (
    "reactive balance not evaluated: the run has no sized hours; size the campus first"
)


def _trafo_z(net, hv: int, lv: int):
    """``(r, x)`` ohm at f0, at the ``lv`` bus's voltage, of the in-service transformers from ``hv`` to
    ``lv`` in parallel; None when there are none."""
    ys = []
    for _, t in net.trafo[
        (net.trafo["hv_bus"] == hv)
        & (net.trafo["lv_bus"] == lv)
        & net.trafo["in_service"].astype(bool)
    ].iterrows():
        base = float(t["vn_lv_kv"]) ** 2 / float(t["sn_mva"])
        z, r = (
            float(t["vk_percent"]) / 100.0 * base,
            float(t["vkr_percent"]) / 100.0 * base,
        )
        ys.append(1.0 / complex(r, math.sqrt(max(z * z - r * r, 0.0))))
    if not ys:
        return None
    z = 1.0 / sum(ys)
    return z.real, z.imag


def _filter_balance(run_dir, code, campus, bus: str, q_mvar: float) -> dict:
    """The residual compensation of the sized hours without and with ``q_mvar`` always in at ``bus``:
    the largest capacitive (+) and inductive (-) need over the hours (``reactive_need``)."""
    try:
        selection = study_hours(run_dir)
        hourly, pcc = campus_tables(run_dir)
    except ContractError:
        return {"balance_note": BALANCE_NOT_SIZED}
    req, _, _ = _requirement(code, campus, pcc, None)
    need, failed = {False: [], True: []}, 0
    for period, hour in selection[["period", "hour"]].itertuples(index=False):
        rows = hourly[(hourly["period"] == int(period)) & (hourly["hour"] == int(hour))]
        pair = [
            reactive_need(campus, rows, req, fixed_shunts=((bus, q_mvar),) if w else ())
            for w in need
        ]
        if not all(r.converged for r in pair):
            failed += 1  # both sides cover the same hours
            continue
        for w, r in zip(need, pair):
            need[w].append(r.q_comp_mvar)
    left_out = (
        {"hours_left_out": failed, "hours_sized": len(selection)} if failed else {}
    )  # for the page
    if not need[False]:
        return {
            **left_out,
            "balance_note": f"reactive balance not evaluated: no load flow converged in the "
            f"{len(selection)} sized hours",
        }
    out = dict(left_out)
    for with_filter, key in ((False, "without"), (True, "with")):
        q = need[with_filter]
        out[f"q_cap_{key}_mvar"] = max([0.0, *q])
        out[f"q_ind_{key}_mvar"] = min([0.0, *q])
    out["balance_note"] = (
        f"residual compensation over {len(need[False])} sized hours with the filter's "
        f"{q_mvar:.3g} Mvar always in at {bus}; the PCC band from the profile"
        + (
            f"; {failed} hour(s) left out: the load flow did not converge"
            if failed
            else ""
        )
    )
    return out


def _filter_site(run_dir, profile, profile_dirs):
    """``(Site, code, campus, spec)``: what ``harmonic_filter_campus`` designs from (its docstring)."""
    from gridspine.ingest.background_harmonics import load_background
    from gridspine.static import current_tdd as td
    from gridspine.static import harmonic_filter as hf
    from gridspine.static import harmonic_scan as hs
    from gridspine.static import harmonics as hm
    from gridspine.static.campus_reactive import compensation_bus

    run_dir = Path(run_dir)
    spec, n, code = _screen_inputs(run_dir, profile, profile_dirs)
    campus = load_run_campus(run_dir)
    net = campus.net
    bus, cases, notes = hs.campus_cases(campus)
    poc = str(net.bus.at[bus, "name"])
    pcc = spec["campus"]["pcc"]
    standard, _ = td.standard_from_profile(code)
    limit, cited = hs.clearance_from_profile(code)
    not_code = bool(cited) and cited[0]["source"] != "code"
    if not_code:
        notes.append(
            f"the resonance clearance is {cited[0]['source']}, not the grid code's"
        )
    buses = [(poc, bus, float(net.bus.at[bus, "vn_kv"]), None)]
    mv = compensation_bus(campus)
    if mv != poc:
        hit = net.bus.index[net.bus["name"].astype(str) == mv]
        if not len(hit):
            raise ContractError(
                f"harmonic filter: the compensation bus {mv!r} is not in the campus network"
            )
        z_tr = _trafo_z(net, bus, int(hit[0]))
        if z_tr is None:
            notes.append(
                f"no transformer from {poc} to {mv} is in service, so no filter is tried at {mv}"
            )
        else:
            buses.append(
                (mv, int(hit[0]), float(net.bus.at[int(hit[0]), "vn_kv"]), z_tr)
            )
    background, unstated = load_background(run_dir), run_unstated(run_dir)
    site = hf.Site(
        units=harmonic_units(n, poc, ups=_ups_names(spec)),
        poc=poc,
        sk_mva=_pcc_sk_min(pcc),
        i_l_mva=_rated_load_mva(campus),
        vn_kv=float(pcc["vn_kv"]),
        standard=standard,
        net=net,
        poc_bus=bus,
        cases=cases,
        buses=buses,
        basis=(hf.EACH_LEVEL, td.I_L_NOTE),
        limit_h=limit,
        limit_assumed=not_code,
        scan_notes=tuple(notes),
        background_pct=dict(background["orders_pct"]) if background else {},
        not_judged=_unjudged_note(unstated) if unstated else "",
        generation=synchronous_generation(n),
        sk_max_mva=_stated_sk_max(pcc),
        sk_min_stated=_is_stated(pcc["sk_min_mva"]),
        limits=hm.limits_from_profile(code)[0],
    )
    return site, code, campus, spec


def _filter_settings() -> dict:
    """The candidate settings ``harmonic_filter.design`` reads (detuning, Q, Mvar steps, corners, limits)."""
    from gridspine.static import harmonic_filter as hf

    return {
        "kinds": list(hf.KINDS),
        "detune": hf.DETUNE,
        "q_single": hf.Q_SINGLE,
        "q_ctype": hf.Q_CTYPE,
        "c_type_max_order": hf.C_TYPE_MAX_ORDER,
        "mvar_steps": list(hf.MVAR_STEPS),
        "max_branches": hf.MAX_BRANCHES,
        "u_max_pu": hf.U_MAX_PU,
        "duty_limits": dict(hf.DUTY_LIMITS),
        "corners": [list(c) for c in hf.CORNERS],
        "notch_h": hf.NOTCH_H,
    }


def _screen_settings() -> dict:
    """The constants of the screens the design re-runs: the scan's grid and peak rules, the IEEE 519
    tables and bands, and the demo unit spectra."""
    from gridspine.static import current_tdd as td
    from gridspine.static import harmonic_scan as hs
    from gridspine.static import harmonics as hm

    return {
        "scan": [
            hs.DH,
            list(hs.CASES),
            hs.MAX_CAP_STATES,
            hs.PEAK_RATIO,
            hs.PI_FRACTION,
            hs.DEFAULT_CLEARANCE_H,
        ],
        "tdd": [td.GROUPS, td.EVEN_SHARE, td.ISC_IL_BOUNDS, td.TABLES],
        "spectra": hm.DEFAULT_SPECTRA,
    }


def _plain_json(value):
    """``value`` as canonical JSON types: numpy scalars as Python ones; NaN and the infinities as their
    names, so a NaN, an infinity and a missing value stay three different values."""
    return json.loads(
        json.dumps(value, default=lambda o: o.item() if hasattr(o, "item") else str(o)),
        parse_constant=str,
    )


def _filter_q_band(run_dir, code, campus):
    """The PCC reactive band the filter's reactive balance reads (``_filter_balance``), or None when the
    run has no sized hours (the balance is then not evaluated)."""
    try:
        _, pcc = campus_tables(run_dir)
    except ContractError:
        return None
    req = _requirement(code, campus, pcc, None)[0]
    return dataclasses.asdict(req) if dataclasses.is_dataclass(req) else req


def _filter_basis(site, spec, q_band) -> dict:
    """The effective inputs the design reads, keyed: the TDD's (PoC, S_k, I_L, U_n, standard, law, unit
    spectra, background), the scan's (the digest of the run's campus spec the network is built from, cases,
    f_hz, clearance limit_h), the reactive balance's PCC band, the candidate settings and the screens'
    constants. Two bases are compared key by key; any difference reads the stored design stale."""
    units = site.units.astype(object).where(site.units.notna(), None)
    campus_spec = hashlib.sha256(
        json.dumps(_plain_json(spec), sort_keys=True).encode()
    ).hexdigest()
    return _plain_json(
        {
            "poc": site.poc,
            "sk_mva": site.sk_mva,
            "sk_max_mva": site.sk_max_mva,
            "sk_min_stated": site.sk_min_stated,
            "limits": None
            if site.limits is None
            else [
                site.limits.thd_pct,
                {str(h): v for h, v in sorted((site.limits.orders_pct or {}).items())},
            ],
            "i_l_mva": site.i_l_mva,
            "vn_kv": site.vn_kv,
            "standard": site.standard,
            "law": site.law,
            "units": units.to_dict("records"),
            "generation": list(site.generation),
            "background_pct": {
                str(h): v for h, v in sorted(site.background_pct.items())
            },
            "campus_spec": campus_spec,
            "cases": {k: list(v) for k, v in site.cases.items()},
            "f_hz": float(site.net.f_hz),
            "limit_h": site.limit_h,
            "limit_assumed": site.limit_assumed,
            "buses": [
                [name, vn, None if z is None else list(z)]
                for name, _, vn, z in site.buses
            ],
            "q_band": q_band,
            "settings": _filter_settings(),
            "screens": _screen_settings(),
        }
    )


def harmonic_filter_basis(
    run_dir, profile: str = DEFAULT_PROFILE, profile_dirs=()
) -> dict:
    """The effective inputs a design of this run would read now (``_filter_basis``): a reader compares it
    with the basis recorded beside the design. Raises as ``harmonic_filter_campus`` does."""
    site, code, campus, spec = _filter_site(run_dir, profile, profile_dirs)
    return _filter_basis(site, spec, _filter_q_band(run_dir, code, campus))


def harmonic_filter_campus(run_dir, profile: str = DEFAULT_PROFILE, profile_dirs=()):
    """The harmonic filter design of a prepared run (``static/harmonic_filter.py``), written to
    ``campus_harmonic_filter.csv`` (one row per candidate set, or one status row),
    ``campus_harmonic_filter_branches.csv``, ``campus_harmonic_filter_scan.csv`` (the re-scan's
    resonance rows) and ``campus_harmonic_filter_envelope.csv`` (the chosen set's envelope).

    The inputs are the current-distortion screen's (``tdd_campus``) and the scan's
    (``harmonic_scan_campus``); a stored background record adds its orders. The candidate buses are
    the PCC and the compensation bus (``campus_reactive.compensation_bus``). The chosen set's
    fundamental Mvar is counted in the reactive balance of the sized hours (``BALANCE_COLUMNS``),
    reported and not judged. Returns the ``Design``."""
    return harmonic_filter_with_basis(run_dir, profile, profile_dirs)[0]


def harmonic_filter_with_basis(
    run_dir, profile: str = DEFAULT_PROFILE, profile_dirs=(), out_dir=None
):
    """``(Design, basis)``: ``harmonic_filter_campus``, its four CSVs written to ``out_dir`` (default the
    run), and the effective inputs it read (``_filter_basis``)."""
    from gridspine.static import harmonic_filter as hf

    run_dir = Path(run_dir)
    site, code, campus, spec = _filter_site(run_dir, profile, profile_dirs)
    design = hf.design(site)
    rows = design.rows.reindex(columns=[*hf.COLUMNS, *BALANCE_COLUMNS])
    rows[list(BALANCE_COLUMNS)] = rows[list(BALANCE_COLUMNS)].astype(object)
    if design.chosen is not None:
        i = rows.index[rows["verdict"] == "chosen"][0]
        balance = _filter_balance(
            run_dir,
            code,
            campus,
            design.chosen[0].bus,
            sum(b.q_mvar for b in design.chosen),
        )
        for key, value in balance.items():
            rows.at[i, key] = value
    design = dataclasses.replace(design, rows=rows)
    for name, df in (
        (HARMONIC_FILTER_CSV, design.rows),
        (HARMONIC_FILTER_BRANCHES_CSV, design.branches),
        (HARMONIC_FILTER_SCAN_CSV, design.scan),
        (HARMONIC_FILTER_ENVELOPE_CSV, design.envelope),
    ):
        _write_text_atomic(Path(out_dir or run_dir) / name, df.to_csv(index=False))
    return design, _filter_basis(site, spec, _filter_q_band(run_dir, code, campus))


# --- the SSTI and sub-synchronous screens (grid-compliance GC-08, TRGC 19, 20) ---

SSTI_UIF_CSV = "campus_ssti_uif.csv"
SUBSYNC_SCAN_CSV = "campus_subsync_scan.csv"
SUBSYNC_RESONANCE_CSV = "campus_subsync_resonance.csv"
#: The worst verdict first: a flag outranks a missing input, which outranks a clear.
SUBSYNC_VERDICT_ORDER = ("flag", "check", "not evaluated", "clear")


#: A clear series row while some genset gives no torsional modes (GC-01c, GK A2 C1).
NO_MODES_FOR = "no torsional modes given for genset(s) {}; the screen does not pass on the others alone"
#: A clear series row resting on assumed torsional modes (GC-01c, GK A2 C2).
ASSUMED_MODES = "clear rests on assumed torsional mode(s): {}"


def _mode_coverage(campus, resonance):
    """The series rows of ``resonance`` with the campus's torsional-mode
    coverage applied (see ``ssti_screens_campus``): ``mode_source`` on each
    judged row, ``assumed`` set by an assumed mode, and a ``clear`` judged row
    turned ``check`` while a genset lacks modes, or noted when assumed modes
    carry it."""
    from gridspine.static import subsync_scan as ss

    modes, sources = campus.torsional_modes, campus.torsional_mode_sources
    out = resonance.copy()
    out["mode_source"] = None
    out["assumed_modes"] = (
        None  # the clause ASSUMED_MODES names, on a clear row resting on assumed modes
    )
    gensets = campus.units.index[campus.units["kind"] == "genset"]
    missing = sorted(g for g in gensets if g not in modes)
    assumed = {
        g: [f for f, src in zip(modes[g], sources[g]) if is_assumed(src)] for g in modes
    }
    assumed = {g: fl for g, fl in assumed.items() if fl}
    judged = (out["kind"] == ss.SERIES) & out["machine"].notna()

    def source(row):
        # an equal frequency given twice under different sources counts as assumed if either is
        given = [
            src
            for f, src in zip(modes[row.machine], sources[row.machine])
            if f == row.mode_hz
        ]
        return next((src for src in given if is_assumed(src)), given[0])

    out.loc[judged, "mode_source"] = [source(r) for r in out[judged].itertuples()]
    out.loc[judged & out["mode_source"].map(is_assumed), "assumed"] = True
    clear = judged & (out["verdict"] == "clear")
    # a judged row the scan already holds at check (a mode outside its band, GC-08d) still names the
    # gensets without modes: reasons are joined, never one hiding another (GK A2 M1)
    held = judged & (out["verdict"] == "check")
    if missing:
        named = clear | held
        out.loc[named, "note"] = [
            _join_note(NO_MODES_FOR.format(", ".join(missing)), n)
            for n in out.loc[named, "note"]
        ]
        out.loc[clear, "verdict"] = "check"
        # not judged, so no margin shown for it (GK A2 ruling (b): a pack never shows a value the scorecard refused)
        out.loc[clear, "margin_hz"] = math.nan
    elif assumed:
        said = "; ".join(
            f"{g} {', '.join(f'{f:g}' for f in fl)} Hz"
            for g, fl in sorted(assumed.items())
        )
        out.loc[clear, "note"] = [
            _join_note(ASSUMED_MODES.format(said), n) for n in out.loc[clear, "note"]
        ]
        out.loc[clear, "assumed_modes"] = said
        out.loc[clear, "assumed"] = True
    return out


def _join_note(first, rest):
    return "; ".join(filter(None, [first, rest if isinstance(rest, str) else ""]))


@dataclasses.dataclass
class SstiScreens:
    uif: object  # ssti_uif.UifStudy
    subsync: object  # subsync_scan.SubsyncStudy
    subsync_verdict: (
        str  # the worst of the series-resonance rows (``SUBSYNC_VERDICT_ORDER``)
    )
    threshold: (
        float  # the UIF threshold judged on (the profile's, or the assumed default)
    )
    uif_threshold: (
        list  # the profile's citation of ``ssti_uif_threshold`` ([] without one)
    )
    clearance_hz: float  # the torsional clearance judged on (the profile's, or the assumed default)
    subsync_clearance: list  # the same for ``subsync_torsional_clearance_hz``
    #: DC study-chain 08: one band per torsional mode with its power-oscillation limit (``ssti_uif.band_limits``);
    #: empty when the campus gives no torsional modes.
    bands: list = dataclasses.field(default_factory=list)
    #: ``_unstated_summary``: why no row reads clear; {} when every connection is stated.
    unstated: dict = dataclasses.field(default_factory=dict)


def ssti_screens_campus(
    run_dir, profile: str = DEFAULT_PROFILE, profile_dirs=()
) -> SstiScreens:
    """The SSTI unit-interaction-factor screen (``static/ssti_uif.py``) and the
    sub-synchronous impedance scan from the PCC (``static/subsync_scan.py``) of
    a prepared run, written to ``campus_ssti_uif.csv``,
    ``campus_subsync_scan.csv`` and ``campus_subsync_resonance.csv``.

    The campus's series capacitors (``Campus.series_caps``, GC-01b) enter the
    scan. Seen from the PCC a campus capacitor only adds impedance to an open
    branch, so each one is also scanned from its far-side bus
    (``series_caps.far_side``), where the units behind it see grid,
    transformer and capacitor in series. Every row carries the ``bus`` it was
    scanned from, and the verdict is the worst over all rows. A capacitor
    scanned with no crossing reads ``clear`` within the scan band. Without
    any capacitor the series verdict reads ``not evaluated`` (grid-side series
    compensation needs the TSP's data).

    The gensets' torsional modes (``Campus.torsional_modes``, GC-01c) go to
    every scan. Each judged series row carries ``mode_source``, the source of
    the mode it was judged on; one judged on an ``assumed`` mode is marked
    ``assumed``. A ``clear`` row reads ``check`` while any genset of the
    campus has no modes (``NO_MODES_FOR``: the screen never passes on the
    machines it knows only), and a ``clear`` resting on any ``assumed`` mode
    says so in its note (``ASSUMED_MODES``). A row with no series resonance in
    the band is clear whatever the modes in the band. A mode outside the scan
    band (``subsync_scan.out_of_band_note``) is never judged by the scan: every
    series row and the screen's notes name it, and no series row reads
    ``clear`` while one is given (GC-08d).

    While two links may be one connection (``run_unstated``) both screens rest
    on a grid that may be drawn too strong: no row and no verdict reads
    ``clear`` (``_screen_not_judged``), a series row left so shows no margin,
    no torsional band gets a limit, and ``unstated`` says why.
    Screening only: the binding answer is the EMT study."""
    from gridspine.static import harmonic_scan as hs
    from gridspine.static import series_caps as SC
    from gridspine.static import ssti_uif as su
    from gridspine.static import subsync_scan as ss

    run_dir = Path(run_dir)
    campus = load_run_campus(run_dir)
    code = load_grid_code(profile, extra_dirs=profile_dirs)
    threshold, t_cited = su.threshold_from_profile(code)
    uif = su.campus_uif(
        campus, threshold, assumed=bool(t_cited) and t_cited[0]["source"] != "code"
    )
    bus, cases, notes = hs.campus_cases(campus)
    clearance, c_cited = ss.clearance_from_profile(code)
    assumed = bool(c_cited) and c_cited[0]["source"] != "code"
    net, caps = campus.net, campus.series_caps
    far = [(c, b) for c, b in SC.far_side(net, bus) if b != bus]
    points = [bus] + [b for _, b in far]
    modes = campus.torsional_modes
    studies = [
        (
            b,
            ss.subsync_scan(
                net,
                b,
                cases,
                series_caps=caps,
                torsional_modes=modes,
                clearance_hz=clearance,
                clearance_assumed=assumed,
                notes=notes,
            ),
        )
        for b in dict.fromkeys(points)
    ]
    name = net.bus["name"].astype(str)
    scan = pd.concat(
        [s.scan.assign(bus=name[b]) for b, s in studies], ignore_index=True
    )
    resonance = _mode_coverage(
        campus,
        pd.concat(
            [s.resonance.assign(bus=name[b]) for b, s in studies], ignore_index=True
        ),
    )
    # each far-side bus with no series crossing reads clear (check with a mode outside the band), naming the
    # capacitors scanned from it
    crossed = set(resonance.loc[resonance["kind"] == ss.SERIES, "bus"])
    band = f"{ss.F_MIN_HZ:g}-{float(net.f_hz) - ss.F_MIN_HZ:g} Hz"
    # the same clearance, assumed flag and label as the scan's own rows
    base = (
        resonance.iloc[0][["clearance_hz", "assumed", "label"]].to_dict()
        if len(resonance)
        else {}
    )
    # a mode outside the band is never judged by the scan, so the row reads check and names it (GC-08d)
    outside = ss.out_of_band_note(modes, float(net.f_hz))

    def no_resonance(b):
        caps_b = sorted(c for c, fb in far if fb == b)
        if outside:
            return (
                "check",
                f"{outside}; series capacitor(s) {caps_b} scanned, no series resonance in the {band} scan band",
            )
        return (
            "clear",
            f"clear in the {band} scan band: series capacitor(s) {caps_b} scanned, no series resonance",
        )

    far_rows = [
        {
            "case": case,
            "kind": ss.SERIES,
            "verdict": v,
            "bus": name[b],
            **base,
            "note": n,
        }
        for b, _ in studies[1:]
        if name[b] not in crossed
        for v, n in [no_resonance(b)]
        for case in cases
    ]
    if far_rows:
        resonance = pd.concat([resonance, pd.DataFrame(far_rows)], ignore_index=True)
    unstated, band_rows = run_unstated(run_dir), uif.rows
    if unstated:
        was_clear = resonance["verdict"] == "clear"
        resonance = _screen_not_judged(resonance)
        resonance.loc[was_clear, "margin_hz"] = (
            math.nan
        )  # not judged, so no margin shown for it, as in _mode_coverage
        worst = {
            k: "not evaluated" if getattr(uif, k) == "clear" else getattr(uif, k)
            for k in ("verdict", "island_verdict")
        }
        uif = dataclasses.replace(
            uif,
            rows=_screen_not_judged(uif.rows),
            notes=[_unjudged_note(unstated), *uif.notes],
            **worst,
        )
        band_rows = uif.rows.assign(verdict="not evaluated")
    bands = _bands(su, band_rows, modes, clearance, c_cited, code, resonance)
    if unstated:
        bands = [{**b, "not_judged": _unjudged_note(unstated)} for b in bands]
    sub = ss.SubsyncStudy(scan=scan, resonance=resonance, notes=studies[0][1].notes)
    series = sub.resonance[sub.resonance["kind"] == ss.SERIES]["verdict"]
    verdict = (
        next(v for v in SUBSYNC_VERDICT_ORDER if v in set(series))
        if len(series)
        else "not evaluated"
    )
    for fname, df in (
        (SSTI_UIF_CSV, uif.rows),
        (SUBSYNC_SCAN_CSV, sub.scan),
        (SUBSYNC_RESONANCE_CSV, sub.resonance),
    ):
        _write_text_atomic(run_dir / fname, df.to_csv(index=False))
    return SstiScreens(
        uif=uif,
        subsync=sub,
        subsync_verdict=verdict,
        threshold=su.DEFAULT_THRESHOLD if threshold is None else threshold,
        uif_threshold=t_cited,
        clearance_hz=ss.DEFAULT_CLEARANCE_HZ if clearance is None else clearance,
        subsync_clearance=c_cited,
        bands=bands,
        unstated=_unstated_summary(unstated),
    )


def _bands(su, rows, modes, clearance, c_cited, code, resonance) -> list:
    """``ssti_uif.band_limits`` of the campus's torsional modes (DC study-chain 08); [] without modes. The
    clearance and eps are the profile's, else assumed; a citation whose source is not ``code`` is assumed too."""
    if not modes:
        return []
    from gridspine.static import subsync_scan as ss

    eps, e_cited = su.pulsation_from_profile(code)
    return su.band_limits(
        rows,
        modes,
        ss.DEFAULT_CLEARANCE_HZ if clearance is None else clearance,
        clearance_assumed=clearance is None or c_cited[0]["source"] != "code",
        eps_pu=eps,
        eps_assumed=bool(e_cited) and e_cited[0]["source"] != "code",
        resonance=resonance,
    )


# --- the P–V/Q–V margin at the PCC (study harness issue 18) ---------------

VOLTAGE_STABILITY_CSV = "campus_voltage_stability.csv"
#: Why the screen did not run: no minimum short-circuit level the user stated.
NO_SK_MIN = "no S_k''min entered"
VS_NO_OPERATING_POINT = "no_operating_point"
#: One row per period, every column present on every row.
VS_COLUMNS = (
    "period",
    "verdict",
    "planned_mw",
    "hour",
    "pf",
    "e_pu",
    "nose_mw",
    "nose_is_lower_bound",
    "margin_mw",
    "margin_pct",
    "nose_below_planned",
    "q_margin_mvar",
    "qmin_at_sweep_edge",
    "v_poc_pu",
    "sk_min_mva",
    "rx_min",
    "c",
    "vn_kv",
    "basis",
    "note",
    "engine_note",
)


def _vs_net(vn_kv, e_pu, sk_min_mva, rx, c, f_hz):
    """The grid-side screening net: a source at ``e_pu`` behind the Thevenin
    impedance Z = c·Un²/S_k''min with R/X ``rx``, and the PCC as the PoC."""
    import pandapower as pp

    z = c * vn_kv**2 / sk_min_mva
    x = z / math.sqrt(1.0 + rx**2)
    net = pp.create_empty_network(f_hz=f_hz)
    src = pp.create_bus(net, vn_kv=vn_kv, name="SOURCE")
    pcc = pp.create_bus(net, vn_kv=vn_kv, name="PCC")
    pp.create_ext_grid(net, src, vm_pu=e_pu, name="GRID")
    pp.create_line_from_parameters(
        net,
        src,
        pcc,
        length_km=1.0,
        r_ohm_per_km=rx * x,
        x_ohm_per_km=x,
        c_nf_per_km=0.0,
        max_i_ka=1e6,
        name="THEVENIN",
    )
    return net


class _Imports(NamedTuple):
    """The imports of one period's sized hours in the capacity expansion (``PCC_CSV``), MW, without the campus
    losses: ``{hour: MW}`` of the hours whose intact load flow has a solution and of those without one, and the
    largest losses a solution adds (0 without one)."""

    solved: dict
    unsolved: dict
    losses: float


def _imports(lf_pcc, pcc, period) -> _Imports:
    rows = lf_pcc[
        (lf_pcc["period"] == period) & (lf_pcc["case"] == "intact")
    ].set_index("hour")
    model = pcc[pcc["period"] == period].set_index("hour")["import_mw"].astype(float)
    model = model[model.index.isin(rows.index)]
    ok = rows["converged"].astype(bool).reindex(model.index)
    more = (rows["p_mw"].astype(float) - model)[model.index[ok]]
    return _Imports(
        {int(h): float(x) for h, x in model[ok].items()},
        {int(h): float(x) for h, x in model[~ok].items()},
        max(0.0, float(more.max())) if len(more) else 0.0,
    )


def _unsolved_note(imports) -> str:
    """The hours without a load flow solution, the five with the most import by name ("" when there is none)."""
    most = sorted(imports.unsolved.items(), key=lambda kv: -kv[1])[:5]
    names = ", ".join(f"hour {h} ({x:.4g} MW)" for h, x in sorted(most))
    if len(imports.unsolved) > len(most):
        names += f" and {len(imports.unsolved) - len(most)} more"
    return (
        f"no load flow solution at {names}, import in the capacity expansion"
        if names
        else ""
    )


def _vs_period(lf, bus, period, rated_mw, imports=_Imports({}, {}, 0.0)):
    """The operating point of one period from its converged intact hours: ``(planned_mw, planned_from, pf,
    pf_note, e_pu, e_note, hour)``, or the reason there is none (a string). An hour without a
    solution (``imports``) binds with its import in the capacity expansion and the largest losses of the others,
    when that is the largest."""
    from gridspine.static.voltage_stability import VoltageStabilitySettings

    pcc = lf["pcc"]
    rows = pcc[
        (pcc["period"] == period)
        & (pcc["case"] == "intact")
        & pcc["converged"].astype(bool)
    ]
    if rows.empty and rated_mw is None:
        return "; ".join(
            x
            for x in (
                "no converged hour and no rated import (the connection capacity)",
                _unsolved_note(imports),
            )
            if x
        )
    pf_default = VoltageStabilitySettings().pf
    peak = hour = None
    pf, pf_note = (
        pf_default,
        f"no converged hour: probe power factor {pf_default:g} (lagging, the default)",
    )
    e_pu, e_note = 1.0, "E = 1.0 pu: no converged hour gives a PCC voltage"
    if not rows.empty:
        top = rows.loc[rows["p_mw"].astype(float).idxmax()]
        peak, hour = float(top["p_mw"]), int(top["hour"])
        p, q = float(top["p_mw"]), float(top["q_mvar"])
        if p > 0 and q > 0:
            pf, pf_note = (
                p / math.hypot(p, q),
                f"probe power factor {p / math.hypot(p, q):.4g} lagging, from hour {hour}",
            )
        else:
            pf_note = (
                f"hour {hour} draws no lagging reactive power: probe power factor {pf_default:g} "
                "(lagging, the default)"
            )
        b = lf["bus"]
        vm = b[
            (b["period"] == period)
            & (b["case"] == "intact")
            & (b["bus"].astype(str) == bus)
            & b["hour"].isin(rows["hour"])
        ]["vm_pu"].astype(float)
        if not vm.empty and vm.min() < 1.0:
            e_pu, e_note = (
                float(vm.min()),
                f"E = {vm.min():.4g} pu, the lowest converged PCC voltage of the period",
            )
        elif not vm.empty:
            e_note = "E = 1.0 pu: no converged PCC voltage of the period is lower"
    if peak is not None and peak > 0 and (rated_mw is None or peak >= rated_mw):
        planned, frm = (
            peak,
            f"planned load {peak:.4g} MW: the largest converged PCC import (hour {hour}) binds",
        )
    elif rated_mw is not None:
        planned, frm = (
            rated_mw,
            f"planned load {rated_mw:.4g} MW: the rated import (the connection capacity) binds",
        )
    else:
        planned, frm = (
            0.0,
            (
                "no converged hour imports from the grid and no rated import (the connection capacity) "
                "is entered"
            ),
        )
    if imports.unsolved:
        lost = max(imports.unsolved, key=imports.unsolved.get)
        if imports.unsolved[lost] + imports.losses > planned:
            planned = imports.unsolved[lost] + imports.losses
            frm = (
                f"planned load {planned:.4g} MW: the import of hour {lost} in the capacity expansion binds, with "
                f"{imports.losses:.3g} MW for the campus losses, the most of the hours with a solution"
            )
        frm = f"{frm}; {_unsolved_note(imports)}"
    if rated_mw is None and planned <= 0:
        return frm
    return planned, frm, pf, pf_note, e_pu, e_note, hour


def voltage_stability_campus(
    run_dir, profile: str = DEFAULT_PROFILE, profile_dirs=()
) -> dict:
    """The P–V nose and Q–V margin at the PCC of a sized run, per period
    (``static/voltage_stability.py`` on the grid-side screening net), written
    to ``campus_voltage_stability.csv``. Returns the summary: ``ledger``,
    ``notes`` and the equivalent's inputs.

    The equivalent is the grid seen from the PCC on its weakest state: a
    source behind Z = c_min·Un²/S_k''min (c_min from IEC 60909, R/X the
    PCC's ``rx_min``), intact only, since S_k''min already is the user's
    weakest grid state and campus-internal outages do not move the grid-side
    nose. Per period the probe is the largest of the converged PCC imports,
    the rated import (``p_connection_mw``) and the imports of the hours
    without a load flow solution (``_imports``), at the max-import
    hour's lagging power factor; the source EMF is the lowest converged PCC
    voltage of the period when below 1.0 pu. ``profile`` is accepted with the
    other screens' signature; the limits are the readiness rows'.

    The power factor and the voltage come from the load flow, so while two
    links may be one connection the summary has ``unstated_connections``
    (``_unstated_summary``) and a margin above its limit is not a pass."""
    from gridspine.static.island_sc_seq import c_factor
    from gridspine.static.voltage_stability import (
        SCREENING_BASIS,
        VOLTAGE_STABILITY_LEDGER,
        VoltageStabilitySettings,
        voltage_stability,
    )

    del profile, profile_dirs
    run_dir = Path(run_dir)
    n = _unchanged_project(run_dir)
    spec = _run_campus_spec(run_dir)
    campus = build_campus(spec)
    if campus.tie_normally_open:
        raise ContractError(
            "the tie to the grid is normally open: no grid infeed to collapse against"
        )
    net = campus.net
    eg = net.ext_grid[net.ext_grid["in_service"].astype(bool)]
    if eg.empty:
        raise ContractError("the campus has no grid connection")
    eg = eg.iloc[0]
    bus = int(eg["bus"])
    name = str(net.bus.at[bus, "name"])
    vn = float(net.bus.at[bus, "vn_kv"])
    sk = float(eg.get("s_sc_min_mva", math.nan))
    rx = float(eg.get("rx_min", math.nan))
    if not (math.isfinite(sk) and sk > 0) or _sk_source(spec, n)[1]:
        raise ContractError(NO_SK_MIN)
    if not (math.isfinite(rx) and rx >= 0):
        raise ContractError(f"the PCC's rx_min must be a number >= 0, got {rx!r}")
    p = campus.params
    rated = p[(p["element"] == name) & (p["param"] == "p_connection_mw")]["value"]
    rated_mw = float(rated.iloc[0]) if len(rated) and float(rated.iloc[0]) > 0 else None
    c = c_factor(vn, "min")
    lf = {
        "pcc": pd.read_csv(_require(run_dir, LF_PCC_CSV)),
        "bus": pd.read_csv(_require(run_dir, LF_BUS_CSV)),
    }
    pcc = campus_tables(run_dir)[1]
    periods = sorted(int(x) for x in pcc["period"].unique())
    rows, notes = [], []
    for period in periods:
        op = _vs_period(lf, name, period, rated_mw, _imports(lf["pcc"], pcc, period))
        base = {"period": period, "sk_min_mva": sk, "rx_min": rx, "c": c, "vn_kv": vn}
        if isinstance(op, str):
            rows.append({**base, "verdict": VS_NO_OPERATING_POINT, "note": op})
            continue
        planned, frm, pf, pf_note, e_pu, e_note, hour = op
        # The probe stops at twice the R = 0, unity-pf nose E²·S_k''/(2c), so a nose is always reached.
        cap = max(10.0 * planned, e_pu**2 * sk / c)
        st = VoltageStabilitySettings(
            pf=pf, max_cases=0, cap_mw=cap, step_pct=max(20.0, 2.0 * cap / planned)
        )
        out, _ = voltage_stability(
            _vs_net(vn, e_pu, sk, rx, c, float(net.f_hz)), "PCC", planned, None, st
        )
        r = out.iloc[0].to_dict()
        rows.append(
            {
                **base,
                **{
                    k: r.get(k)
                    for k in (
                        "verdict",
                        "nose_mw",
                        "nose_is_lower_bound",
                        "margin_mw",
                        "margin_pct",
                        "nose_below_planned",
                        "q_margin_mvar",
                        "qmin_at_sweep_edge",
                        "v_poc_pu",
                        "basis",
                    )
                },
                "planned_mw": planned,
                "hour": hour,
                "pf": pf,
                "e_pu": e_pu,
                "note": "; ".join(
                    x for x in (frm, pf_note, e_note, r.get("note") or "") if x
                ),
                "engine_note": r.get("note") or "",
            }
        )
        notes.append(f"period {period}: {frm}; {pf_note}; {e_note}")
    _write_text_atomic(
        run_dir / VOLTAGE_STABILITY_CSV,
        pd.DataFrame(rows, columns=list(VS_COLUMNS)).to_csv(index=False),
    )
    notes.insert(
        0,
        f"S_k''min {sk:g} MVA, R/X {rx:g}, c_min {c:g} at {vn:g} kV: "
        f"Z = c·Un²/S_k''min = {c * vn**2 / sk:.4g} Ω",
    )
    ledger = [
        *VOLTAGE_STABILITY_LEDGER,
        "grid-side equivalent: source behind Z = c_min·Un²/S_k''min (IEC 60909 c_min) with the PCC's "
        "rx_min; intact only, as S_k''min is the weakest grid state entered",
        "planned load per period: the largest of the converged PCC imports, the rated import, and the capacity "
        "expansion's import in hours without a load flow solution; "
        "power factor from the max-import hour (lagging), else the default",
        "source EMF: 1.0 pu, or the period's lowest converged PCC voltage when lower",
    ]
    unstated = run_unstated(run_dir)
    if unstated:
        notes.insert(0, _unjudged_note(unstated))
    return {
        "ledger": ledger,
        "notes": notes,
        "basis": SCREENING_BASIS,
        "sk_min_mva": sk,
        "rx_min": rx,
        "c": c,
        "vn_kv": vn,
        **_unstated_summary(unstated),
    }


def voltage_control_campus(
    run_dir, profile: str = DEFAULT_PROFILE, profile_dirs=()
) -> dict:
    """The plant's voltage-control strategy on a prepared run (plan GC-02,
    ``static/voltage_control.py``): the PoC P-Q chart across voltage
    (``campus_poc_pq.csv``), the profile's Q(V) droop in the load flow at
    every selected hour, intact and N-1, on the S_k''min and S_k''max grid
    equivalents (``campus_voltage_control_lf.csv``), and the scorecard rows
    (``campus_voltage_control.csv``). A setting the profile does not state
    makes its row "unknown"; a normally open tie or a PCC without S_k''
    leaves the droop unrun, with the reason in its row. While two links may
    be one connection (``run_unstated``) no row and no point of the chart
    reads "pass" (``_compliance_not_judged``)."""
    import copy

    from gridspine.static.voltage_control import (
        OUTCOME_COLUMNS,
        droop_from,
        grid_equivalent,
        outcome_rows,
        poc_pq_chart,
        scorecard_rows,
    )

    run_dir = Path(run_dir)
    code = load_grid_code(profile, extra_dirs=profile_dirs)
    hourly, pcc = campus_tables(run_dir)
    campus = load_run_campus(run_dir)
    p_ref = _p_ref(campus, pcc)[0]
    chart = poc_pq_chart(campus, code, p_ref)
    control, why = droop_from(code, campus)
    if control is not None and campus.tie_normally_open:
        control, why = (
            None,
            "the tie to the grid is normally open: no grid voltage to droop against",
        )
    if (
        control is not None
        and _sk_source(_run_campus_spec(run_dir), _unchanged_project(run_dir))[1]
    ):
        control, why = (
            None,
            NO_SK_MIN
            + ": the droop needs the grid's strength, not the typical fallback",
        )
    if control is not None:
        try:  # the grid's strength, both equivalents, before any hour runs
            for grid in ("min", "max"):
                grid_equivalent(copy.deepcopy(campus.net), grid)
        except ContractError as e:
            control, why = None, str(e)
    lf_rows = []
    if control is not None:
        selection = selected_hours(run_dir)
        for period, hour in selection[["period", "hour"]].itertuples(index=False):
            period, hour = int(period), int(hour)
            rows = hourly[(hourly["period"] == period) & (hourly["hour"] == hour)]
            for grid in ("min", "max"):
                flows = solve_cases(
                    campus, rows, control=dataclasses.replace(control, grid=grid)
                )
                lf_rows += outcome_rows({"period": period, "hour": hour}, grid, flows)
    outcomes = pd.DataFrame(lf_rows, columns=list(OUTCOME_COLUMNS))
    eg = campus.net.ext_grid.iloc[0]
    grid_note = (
        f"S_k''min {float(eg['s_sc_min_mva']):g} MVA (R/X {float(eg['rx_min']):g}), "
        f"S_k''max {float(eg['s_sc_max_mva']):g} MVA (R/X {float(eg['rx_max']):g}); "
        f"{C_BRACKET_NOTE}"
    )
    if float(eg["s_sc_max_mva"]) == float(eg["s_sc_min_mva"]):
        grid_note += ": no separate S_k''max entered, so the strong grid differs from the weak one only by c"
    card = _compliance_not_judged(
        run_dir, scorecard_rows(code, chart, outcomes, why, grid_note=grid_note)
    )
    words = (
        _chosen_hours_only(run_dir, outcomes[["period", "hour"]])
        if len(outcomes)
        else ""
    )
    if words:
        droop = card["check"] == "q_v_droop"
        card.loc[droop, "detail"] = card.loc[droop, "detail"] + f". {words}"
    unstated = run_unstated(run_dir)
    if unstated:
        passed = chart["status"] == "pass"
        chart.loc[passed, "detail"] = [
            f"{_unjudged_note(unstated)}. {d}"
            for d in chart.loc[passed, "detail"].fillna("")
        ]
        chart.loc[passed, "status"] = "unknown"
    _write_text_atomic(
        run_dir / POC_PQ_CSV, with_basis(chart, campus.net).to_csv(index=False)
    )  # LG-05 (GK A R3)
    _write_text_atomic(
        run_dir / VOLTAGE_CONTROL_LF_CSV,
        with_basis(outcomes, campus.net).to_csv(index=False),
    )
    _write_text_atomic(run_dir / VOLTAGE_CONTROL_CSV, card.to_csv(index=False))
    return {"chart": chart, "outcomes": outcomes, "scorecard": card, "p_ref_mw": p_ref}


# --- GC-03: planning criteria and grid strength in the campus run (TRGC 15) ---

PLANNING_CSV = "campus_planning.csv"
STRENGTH_CSV = "campus_strength.csv"
STRENGTH_GROUPS_CSV = "campus_strength_groups.csv"
#: The columns of both tables that rest on the fault level at a PoC.
STRENGTH_JUDGED = ("sk_", "scr_", "escr_", "wscr_", "band_")

#: Converter-interfaced unit kinds: off for the strength fault levels and the
#: PoCs of the SCR screen. A genset is not a converter, so not a PoC (GENSET_SK_NOTE).
IBR_KINDS = ("pv", "wind", "fuel_cell", "bess", "ups")
#: Per-case verdicts in ``campus_planning.csv``.
PLANNING_CASE_FAIL, PLANNING_CASE_PASS = FAIL, PASS
#: A case that would pass on a campus with two links that may be one
#: connection (``run_unstated``), and every case of a normally open
#: connection: neither a pass nor a fail.
PLANNING_CASE_NOT_JUDGED = "not_judged"
#: Summary verdicts: "not_evaluated" when nothing was screened, and
#: "incomplete" when a contingency was left out or not judged or an hour of the
#: project is missing; neither is a pass.
PLANNING_VERDICTS = ("pass", "fail", "incomplete", "not_evaluated")
#: Why no case of a campus whose connection is normally open is judged (``pcc.tie_normally_open``).
OPEN_TIE_PLANNING = (
    "the connection to the grid is normally open, and the outage check does not run on the island "
    "load flow yet."
)
NO_EMERGENCY_NOTE = "Judged on normal ratings: no emergency rating given"
UNIT_Q_NOTE = (
    "converter Q held at 0 (unity power factor), as in the campus load flow: "
    "the campus spec gives no unit Q; load Q from each load's power factor"
)


def _gc03_hour_net(campus, rows, hour: int):
    """The campus net carrying one hour, with the ``dispatch`` / ``loads`` /
    ``registry`` tables ``apply_snapshot`` and the static screens take.
    The hour goes on through ``apply_hour`` (the campus load flow's own
    mapping: load Q from each load's power factor, converter Q at 0); the
    tables are read back off that net so they agree with it."""
    import copy

    from gridspine.ingest.pandapower_source import registry_from_net
    from gridspine.static.campus_flow import apply_hour
    from gridspine.static.loadflow import apply_snapshot

    work = copy.deepcopy(campus)
    apply_hour(work, rows)
    net = work.net
    if net.load.empty:  # a plant that only exports: the tables below need one row to say that no load draws anything
        import pandapower as pp

        pp.create_load(net, int(net.bus.index[0]), p_mw=0.0, q_mvar=0.0, name="no load")
    # An out-of-service load draws nothing: zero it and keep it in, so the
    # per-bus loads table and the net agree. Same for an idle converter.
    off = ~net.load["in_service"].astype(bool)
    net.load.loc[off, ["p_mw", "q_mvar"]] = 0.0
    net.load.loc[off, "in_service"] = True
    off = ~net.sgen["in_service"].astype(bool)
    net.sgen.loc[off, ["p_mw", "q_mvar"]] = 0.0
    registry = registry_from_net(net)
    sgen = net.sgen.set_index(net.sgen["name"].astype(str))
    disp = []
    for uid, rec in registry.iterrows():
        if rec["kind"] == "res":
            s = sgen.loc[uid]
            disp.append(
                {
                    "unit_id": uid,
                    "hour": hour,
                    "p_mw": float(s["p_mw"]),
                    "q_mvar": float(s["q_mvar"]),
                    "status": int(bool(s["in_service"])),
                }
            )
        else:
            disp.append(
                {"unit_id": uid, "hour": hour, "p_mw": 0.0, "q_mvar": 0.0, "status": 1}
            )
    dispatch = pd.DataFrame(disp)
    names = net.bus["name"].astype(str)
    by_bus = (
        net.load.assign(bus=net.load["bus"].map(names))
        .groupby("bus")[["p_mw", "q_mvar"]]
        .sum()
    )
    loads = pd.DataFrame(
        {
            "bus": by_bus.index,
            "hour": hour,
            "p_mw": by_bus["p_mw"].values,
            "q_mvar": by_bus["q_mvar"].values,
        }
    )
    apply_snapshot(net, dispatch, loads, hour, registry)
    return net, dispatch, loads, registry


def _due_hours(n) -> dict:
    """``{period: [hours]}`` of the solved project ``n``: the hours a check over every hour has to judge."""
    from gridspine.producers.campus import _periods

    return {int(p): list(range(len(sns))) for p, sns in _periods(n)}


def due_hours(run_dir) -> dict:
    """``{period: [hours]}`` of the project the run was prepared from, refused when it changed since."""
    return _due_hours(_unchanged_project(Path(run_dir)))


def _every_hour(run_dir, hourly, due=None) -> tuple:
    """``(hours, missing)``: every ``(period, hour)`` of the solved project (``due``, read from it when None)
    that the run's tables have, and those they lack. Hours of the tables that the project does not have are refused."""
    in_tables = {
        (int(p), int(h))
        for p, h in hourly[["period", "hour"]].drop_duplicates().itertuples(index=False)
    }
    due = [
        (p, h)
        for p, hs in (due_hours(run_dir) if due is None else due).items()
        for h in hs
    ]
    if left := in_tables - set(due):
        raise ContractError(
            f"the run's tables have {len(left)} hours the solved project has not; prepare the run again"
        )
    return [h for h in due if h in in_tables], [h for h in due if h not in in_tables]


class _PlanningHour(NamedTuple):
    """One hour of the planning screen: a result row per outage, whether its net has an emergency rating, and why
    its load flow has no solution before any outage ("" when it has one)."""

    rows: list
    emergency: bool
    intact: str


def _planning_context(run_dir, profile, profile_dirs, contingencies, unsolved):
    """What every hour of the screen reads, built once per process."""
    campus = load_run_campus(run_dir)
    hourly, _ = campus_tables(run_dir)
    slices = {
        (int(p), int(h)): g[["unit_id", "p_mw", "status"]].reset_index(drop=True)
        for (p, h), g in hourly.groupby(["period", "hour"])
    }
    return (
        campus,
        slices,
        load_grid_code(profile, extra_dirs=profile_dirs),
        contingencies,
        unsolved,
    )


def _planning_hour(context, at) -> _PlanningHour:
    """The outages of one hour. An hour whose load flow has no solution before any outage, here or in the sizing
    (``unsolved``), fails every outage. Any other error ends the screen and names the hour."""
    from gridspine.static.contingency import BaseCaseNotConverged
    from gridspine.static.contingency_set import (
        branch_contingencies,
        unit_contingencies,
    )
    from gridspine.static.planning_criteria import screen_planning

    campus, slices, grid_code, cset, unsolved = context
    refuse_built(campus)
    period, hour = at
    try:
        net, dispatch, loads, registry = _gc03_hour_net(campus, slices[at], hour)
        emergency = any(
            c in t.columns and t[c].notna().any()
            for t, c in (
                (net.line, "max_i_ka_emergency"),
                (net.trafo, "sn_mva_emergency"),
            )
        )
        if cset is None:
            parts = [
                p
                for p in (branch_contingencies(net), unit_contingencies(registry))
                if len(p)
            ]
            cset = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()
        intact = (
            "the sizing found no load flow solution"
            if at in unsolved and not campus.tie_normally_open
            else ""
        )
        if not len(cset):
            return _PlanningHour([], emergency, intact)
        if campus.tie_normally_open:  # listed, not judged
            return _PlanningHour(
                cset[["contingency_id", "kind"]].to_dict("records"), emergency, ""
            )
        if not intact:
            try:
                res, _report = screen_planning(
                    net, cset, dispatch, loads, hour, registry, profile=grid_code
                )
            except BaseCaseNotConverged as exc:
                intact = str(exc)
        if intact:
            return _PlanningHour(
                [
                    {
                        "contingency_id": c,
                        "kind": k,
                        "intact": True,
                        "verdict": PLANNING_CASE_FAIL,
                        "converged": False,
                        "islanded": False,
                        "load_lost_mw": 0.0,
                        "stage2_branch": "",
                        "stage1_verdict": "not_solved",
                        "stage2_verdict": "not_solved",
                        "angle_verdict": "not_solved",
                        "note": f"{INTACT_UNSOLVED} ({intact})",
                    }
                    for c, k in zip(cset["contingency_id"], cset["kind"])
                ],
                emergency,
                intact,
            )
        if not emergency:
            res["note"] = [
                "; ".join(
                    x for x in (t if isinstance(t, str) else "", NO_EMERGENCY_NOTE) if x
                )
                for t in res["note"]
            ]
        rows = res.drop(columns="hour").to_dict("records")
        return _PlanningHour(
            [{**r, "verdict": _gc03_case_verdict(r)} for r in rows], emergency, ""
        )
    except ContractError as exc:
        raise ContractError(
            f"planning screen, period {period} hour {hour}: {exc}"
        ) from exc
    except Exception as exc:
        raise RuntimeError(
            f"planning screen, period {period} hour {hour}: {type(exc).__name__}: {exc}"
        ) from exc


def _chosen_hours_only(run_dir, hours: pd.DataFrame) -> str:
    """``campus_invest.chosen_hours_only`` for the ``hours`` a step ran, against every hour of the run."""
    from gridspine.static.campus_invest import chosen_hours_only

    pcc = campus_tables(run_dir)[1]
    return chosen_hours_only(
        len(hours.drop_duplicates()), len(pcc[["period", "hour"]].drop_duplicates())
    )


def _gc03_case_verdict(r) -> str:
    """A contingency fails unless stage 2 (after remedial action) passes with
    no load lost and the angle check does not fail. A case that does not
    converge, or islands the load, is a violation, never a skip."""
    if r["stage2_verdict"] != "pass" or r["angle_verdict"] == "fail":
        return PLANNING_CASE_FAIL
    if float(r["load_lost_mw"]) > LOAD_LOST_TOL_MW:
        return PLANNING_CASE_FAIL
    return PLANNING_CASE_PASS


def planning_campus(
    run_dir,
    profile: str = DEFAULT_PROFILE,
    profile_dirs=(),
    contingencies=None,
    source: str | None = None,
    workers=1,
    should_stop=None,
    progress=None,
) -> dict:
    """The planning-criteria screen (``static/planning_criteria.screen_planning``)
    of a sized run at every hour of the solved project, one row per period
    and outage in ``campus_planning.csv`` (``static/planning_hours``).
    Returns the summary.

    ``contingencies`` is the screened set: the campus N-1 (every in-service
    branch and converter or genset unit) when None, or the TSO's list
    (``ingest/contingency_list.read_contingency_list``), given read or as the
    ``Path`` of a stored ``.con`` / ``.csv``, read here onto the run's own
    campus net (each hour's net is a copy of it, so the elements match every
    hour). An imported list's excluded contingencies and its unmatched
    elements (with their line numbers) are carried into the summary, and the
    verdict is then never "pass" (fail closed). ``source`` names the list in
    the summary's ``source``. While the project does not say whether opposite
    links are one connection (``run_unstated``), the flow splits over the two
    in every case: an outage that would pass reads "not_judged" with the reason
    in its note (their count is the summary's ``not_judged``), a fail stays a
    fail with the reason added, and the summary's ``unstated_connections``
    holds the ``reason`` and the first pair's ``links``.

    A campus whose connection is normally open (``pcc.tie_normally_open``)
    does not run on the load flow this screens: its cases are listed, each
    "not_judged" and without a result, nothing is solved, and the summary's
    ``not_judged_reason`` says why, also with no case to list. The verdict is
    then "incomplete", or "not_evaluated" without a case.

    The hours due come from the solved project and are held against the run's
    tables: an hour the tables lack is not judged, and the verdict is then
    never "pass". The hours run over ``workers`` processes (default 1, this
    one); ``should_stop()`` and ``progress(done, total)`` are
    ``parallel.ordered_map``'s, and a stop or an error writes nothing."""
    from gridspine.ingest.contingency_list import read_contingency_list

    run_dir = Path(run_dir)
    load_grid_code(
        profile, extra_dirs=profile_dirs
    )  # refuse an unknown profile before any hour
    unstated = run_unstated(run_dir)
    why = unstated_reason(unstated) if unstated else ""
    open_tie = (
        load_run_campus(run_dir).tie_normally_open
    )  # refuses a campus with switches, which the screen can't judge yet
    hourly, _ = campus_tables(run_dir)
    hours, lacking = _every_hour(run_dir, hourly)
    due = {}
    for p, h in sorted([*hours, *lacking]):
        due.setdefault(p, []).append(h)
    if isinstance(contingencies, Path):
        contingencies = read_contingency_list(
            contingencies, load_run_campus(run_dir).net
        )
    imported = contingencies is not None
    unmatched = getattr(contingencies, "unmatched", None)
    unmatched = (
        []
        if unmatched is None
        else [  # the elements left out, each by its line in the list
            {
                "contingency_id": r["contingency_id"]
                if isinstance(r["contingency_id"], str)
                else "",
                "line": int(r["line"]),
                "element": str(r["element"]),
                "reason": str(r["reason"]),
            }
            for r in unmatched.to_dict("records")
        ]
    )
    cset = getattr(contingencies, "contingencies", contingencies)
    excluded = list(getattr(contingencies, "excluded", []) or [])
    lf = pd.read_csv(_require(run_dir, LF_PCC_CSV))
    lf = lf[(lf["case"] == "intact") & ~lf["converged"].astype(bool)]
    unsolved = frozenset((int(p), int(h)) for p, h in zip(lf["period"], lf["hour"]))
    ran = judge_hours(
        hours,
        _planning_hour,
        _planning_context,
        (run_dir, profile, tuple(profile_dirs), cset, unsolved),
        alike=alike_hours(hours, [hourly], unsolved),
        n_workers=workers,
        should_stop=should_stop,
        progress=progress,
    )
    rows = [
        {**r, "period": p, "hour": h}
        for (p, h), found in ran.items()
        for r in found.rows
    ]
    table = (
        not_judged_table(rows, due, UNJUDGED_NOTE + OPEN_TIE_PLANNING)
        if open_tie
        else outage_table(rows, due)
    )
    notes, not_converged, unscreened, missing = [], [], [], []
    for period, hs in due.items():
        found = {h: ran[(period, h)] for h in hs if (period, h) in ran}
        for out, picked, text in (
            (
                not_converged,
                [h for h, f in found.items() if f.intact],
                "no load flow solution before any outage",
            ),
            (
                unscreened,
                [h for h, f in found.items() if not f.rows],
                "no contingency to screen",
            ),
            (
                missing,
                [h for h in hs if h not in found],
                "not in the run's tables, so not judged",
            ),
        ):
            if picked:
                name = period_hours(period, picked)
                out.append(name)
                notes.append(f"{name}: {text}")
        if open_tie and (lost := [h for p, h in unsolved if p == period]):
            notes.append(
                f"The load flow with the connection closed found no solution in {period_hours(period, lost)}; "
                "the site does not run that way."
            )
    _record_workers(run_dir, "planning", used(workers, len(hours)))
    if why and len(table) and not open_tie:
        failed = table["verdict"] == PLANNING_CASE_FAIL
        table["note"] = [
            f"{SPLIT_FAIL_NOTE if f else UNJUDGED_NOTE}{why} {t}".strip()
            for f, t in zip(failed, table["note"].fillna(""))
        ]
        table.loc[~failed, "verdict"] = PLANNING_CASE_NOT_JUDGED
    _write_text_atomic(run_dir / PLANNING_CSV, table.to_csv(index=False))
    cases = int(len(table))
    failures = int((table["verdict"] == PLANNING_CASE_FAIL).sum()) if cases else 0
    not_judged = (
        int((table["verdict"] == PLANNING_CASE_NOT_JUDGED).sum()) if cases else 0
    )
    if not_converged or failures:
        verdict = "fail"
    elif cases == 0:
        verdict = "not_evaluated"
    elif (
        excluded
        or unscreened
        or missing
        or (table["verdict"] != PLANNING_CASE_PASS).any()
    ):
        verdict = "incomplete"
    else:
        verdict = "pass"
    if not open_tie:  # what the figures rest on: an open connection has none
        if not any(f.emergency for f in ran.values()):
            notes.append(NO_EMERGENCY_NOTE)
        notes.append(UNIT_Q_NOTE)
    label = (
        ("TSO list" + (f" {source}" if source else ""))
        if imported
        else "campus N-1 (branches and units)"
    )
    out = {
        "verdict": verdict,
        "hours_rule": HOURS_RULE,
        "cases": cases,
        "failures": failures,
        "excluded": excluded,
        "not_converged": not_converged,
        "unscreened": unscreened,
        "hours_missing": missing,
        "hours_total": sum(map(len, due.values())),
        "hours_judged": 0 if open_tie else len(hours),
        "source": label,
        "profile": load_grid_code(profile, extra_dirs=profile_dirs).get("name"),
        "notes": notes,
        "rules": JUDGING_RULES,
    }
    if imported:
        out["unmatched"] = unmatched
    if why:
        out.update({"not_judged": not_judged, **_unstated_summary(unstated)})
    if open_tie:
        out.update({"not_judged": not_judged, "not_judged_reason": OPEN_TIE_PLANNING})
    return out


def _gc03_source(campus, element, param) -> str:
    """The template source tag of a value taken from the campus spec: the
    spec's own tag when it is a template tag, else "assumed". The templates have
    no word for a value without a document that somebody gave, so it reads as the
    weaker one, never as a datasheet."""
    from gridspine.templates.unit_params import SOURCES

    p = campus.params
    hit = p[(p["element"].astype(str) == str(element)) & (p["param"] == param)]
    if hit.empty:
        return "assumed"
    src = str(hit["source"].iloc[0])
    return src if src in SOURCES else "assumed"


def _gc03_templates(campus, net):
    """IEC 60909 unit templates that reproduce the campus spec on ``net``:
    the grid as a source of S_k''min (mbase = S_k''min, x''d = 1, R/X =
    rx_min), each running genset (a ``gen``) with its own x''d, R/X and
    cos_phi, and each remaining sgen with its own k and R/X, so
    ``set_sc_params`` writes back the values the net already has."""
    from gridspine.templates.unit_params import UnitTemplates

    units, params = [], []
    for i in net.ext_grid.index:
        eg = net.ext_grid.loc[i]
        uid, sk, rx = str(eg["name"]), float(eg["s_sc_min_mva"]), float(eg["rx_min"])
        units.append(
            {
                "unit_id": uid,
                "model": "GENROU",
                "mbase_mva": sk,
                "include_in_inertia": False,
            }
        )
        bus = str(net.bus.at[eg["bus"], "name"])
        params += [
            (uid, "xd_pp", 1.0, "assumed"),
            (uid, "rx_sc", rx, _gc03_source(campus, bus, "rx_min")),
            (uid, "cos_phi", 1.0, "assumed"),
        ]
    for i in net.gen.index:
        g = net.gen.loc[i]
        uid, sn, xd = str(g["name"]), float(g["sn_mva"]), float(g["xdss_pu"])
        vn = float(net.bus.at[g["bus"], "vn_kv"])
        units.append(
            {
                "unit_id": uid,
                "model": "GENROU",
                "mbase_mva": sn,
                "include_in_inertia": False,
            }
        )
        params += [
            (uid, "xd_pp", xd, _gc03_source(campus, uid, "xd_pp")),
            (
                uid,
                "rx_sc",
                float(g["rdss_ohm"]) / (xd * vn**2 / sn),
                _gc03_source(campus, uid, "rx_sc"),
            ),
            (
                uid,
                "cos_phi",
                float(g["cos_phi"]),
                _gc03_source(campus, uid, "cos_phi_r"),
            ),
        ]
    for i in net.sgen.index:
        s = net.sgen.loc[i]
        uid = str(s["name"])
        units.append(
            {
                "unit_id": uid,
                "model": "inverter",
                "mbase_mva": float(s["sn_mva"]),
                "include_in_inertia": False,
            }
        )
        params += [
            (uid, "k_sc", float(s["k"]), _gc03_source(campus, uid, "k_sc")),
            (uid, "rx_sc", float(s["rx"]), _gc03_source(campus, uid, "rx_sc")),
        ]
    return UnitTemplates(
        units=pd.DataFrame(units).set_index("unit_id"),
        params=pd.DataFrame(params, columns=["unit_id", "param", "value", "source"]),
    )


#: A genset that runs in every hour of the period feeds S_k''min as a
#: synchronous machine (GC-13); the minimum case is the period's weakest hour.
GENSET_SK_NOTE = (
    "period {period}: genset(s) {names} run in every hour, so S_k'' carries each as a synchronous "
    "machine behind its x''d and R/X with the IEC 60909-0 correction K_G (K_S or K_SO behind its own "
    "unit transformer)"
)
#: A genset built in the period but standing still in some hour adds nothing.
GENSET_IDLE_NOTE = (
    "period {period}: genset(s) {names} do not run in every hour, so S_k'' leaves them out "
    "(the minimum case is the weakest hour)"
)
#: The SCR of a PoC at or below 1 kV: the minimum case applies c_min there (``voltage_factor``).
LV_C_NOTE = (
    "PoC at or below 1 kV: S_k'' carries the IEC 60909 voltage factor c_min = 0.90 (IEC 60909-0:2016 Table 1, 10 % tolerance assumed), "
    "so SCR and ESCR read 10 % low (conservative)"
)
#: Full N-1 up to this many branches; above it, outage_fault_levels pre-screens.
STRENGTH_OUTAGE_CAP = 200


def _gc03_fault_net(campus, block, *, keep_sgens: bool):
    """The IEC 60909 fault state of one period ``block`` of the hourly table:
    ``(hour, net, dispatch, loads, registry, running)``. The fault state is
    hour-independent (IEC 60909 neglects load, and apply_fault_state energises
    every remaining unit whatever its dispatch), so the period's first hour
    only carries the tables. A genset running in every hour of the period
    (a missing, NaN or non-positive hour is not running: fail closed) is a
    synchronous machine (``running``). ``keep_sgens`` False drops every
    converter (DC 11); True keeps them, so a rerun can judge or credit each by
    name (the minimum case adds no term for an uncredited sgen). ``campus`` is
    not changed."""
    import copy

    from gridspine.ingest.pandapower_source import registry_from_net
    from gridspine.static.island_sc import genset_machine

    units = campus.units
    gensets = set(units.index[units["kind"] == "genset"].astype(str))
    built = set(block.loc[block["status"] == 1, "unit_id"].astype(str))
    hour = int(block["hour"].min())
    sl = block[block["hour"] == hour][["unit_id", "p_mw", "status"]].reset_index(
        drop=True
    )
    net, dispatch, loads, registry = _gc03_hour_net(copy.deepcopy(campus), sl, hour)
    g_rows = block[block["unit_id"].astype(str).isin(gensets & built)]
    producing = g_rows[(g_rows["status"] == 1) & (g_rows["p_mw"] > P_TOL_MW)]
    hours = set(block["hour"])
    by_unit = producing.groupby(producing["unit_id"].astype(str))["hour"]
    running = {str(u) for u, h in by_unit if set(h) == hours}
    for i in net.sgen.index[net.sgen["name"].astype(str).isin(running)]:
        genset_machine(campus, net, i)
    if keep_sgens:
        net.sgen.drop(
            index=net.sgen.index[net.sgen["name"].astype(str).isin(running)],
            inplace=True,
        )
    else:
        net.sgen.drop(index=net.sgen.index, inplace=True)
    registry = registry_from_net(net)
    dispatch = pd.DataFrame(
        [
            {"unit_id": uid, "hour": hour, "p_mw": 0.0, "q_mvar": 0.0, "status": 1}
            for uid in registry.index
        ],
        columns=["unit_id", "hour", "p_mw", "q_mvar", "status"],
    )
    return hour, net, dispatch, loads, registry, running


def _gc03_strength(campus, hourly):
    """``strength_campus`` on a built campus and its hourly table: ``(per PoC,
    groups, outage method, notes)``."""
    from gridspine.static.strength import q_c_by_poc, strength_table
    from gridspine.static.strength_outages import outage_fault_levels
    from gridspine.static.voltage_factor import LV_KV

    if campus.tie_normally_open:
        raise ContractError(
            "the tie to the grid is normally open: no grid infeed to judge strength against"
        )
    units = campus.units
    ibr = units[units["kind"].isin(IBR_KINDS)]
    if ibr.empty:
        raise ContractError(
            "the campus has no converter-interfaced unit: no PoC to judge"
        )
    poc_buses = sorted(set(ibr["bus"].astype(str)))
    pocs = pd.DataFrame({"poc": poc_buses, "bus": poc_buses, "group": "campus"})
    comp = campus.compensation
    banks = comp[comp["kind"] == "capacitor_bank"] if len(comp) else comp
    on = banks[banks["bus"].astype(str).isin(poc_buses)] if len(banks) else banks
    off = banks[~banks["bus"].astype(str).isin(poc_buses)] if len(banks) else banks
    q_c = q_c_by_poc(on, {b: b for b in poc_buses}) if len(on) else None
    notes = []
    if len(off):
        extra = float(off["q_mvar"].abs().sum())
        base = (
            q_c
            if q_c is not None
            else pd.DataFrame(
                {"q_c_mvar": 0.0, "banks": ""}, index=pd.Index(poc_buses, name="poc")
            )
        )
        q_c = base.reindex(poc_buses).fillna({"q_c_mvar": 0.0, "banks": ""})
        q_c["q_c_mvar"] = q_c["q_c_mvar"].astype(float) + extra
        names = ", ".join(sorted(map(str, off.index)))
        notes.append(
            f"capacitor bank(s) {names} on no PoC: {extra:g} Mvar subtracted at every PoC (worst case)"
        )
    gensets = set(units.index[units["kind"] == "genset"].astype(str))
    per_poc, groups, method = [], [], ""
    for period, block in hourly.groupby("period"):
        period = int(period)
        built = set(block.loc[block["status"] == 1, "unit_id"].astype(str))
        stage_ibr = ibr[ibr.index.astype(str).isin(built)]
        p = (
            stage_ibr.groupby(stage_ibr["bus"].astype(str))["p_mw"]
            .sum()
            .reindex(poc_buses)
            .fillna(0.0)
        )
        stages = pd.DataFrame(
            {"stage": str(period), "poc": poc_buses, "p_mw": p.values}
        )
        # The fault state is hour-independent: IEC 60909 neglects load, and
        # apply_fault_state energises every remaining unit whatever its
        # dispatch, so the period's first hour only carries the tables.
        hour, net, dispatch, loads, registry, running = _gc03_fault_net(
            campus, block, keep_sgens=False
        )
        if running:
            notes.append(
                GENSET_SK_NOTE.format(period=period, names=", ".join(sorted(running)))
            )
        if (gensets & built) - running:
            notes.append(
                GENSET_IDLE_NOTE.format(
                    period=period, names=", ".join(sorted((gensets & built) - running))
                )
            )
        ofl = outage_fault_levels(
            net,
            dispatch,
            loads,
            hour,
            registry,
            _gc03_templates(campus, net),
            poc_buses,
            cap=STRENGTH_OUTAGE_CAP,
        )
        study = strength_table(pocs, stages, ofl.intact, ofl.outages, ofl.method, q_c)
        rows = study.pocs.assign(period=period)
        lv = rows["bus"].map(
            lambda b: (
                float(net.bus.loc[net.bus["name"].astype(str) == b, "vn_kv"].iloc[0])
                <= LV_KV
            )
        )
        rows.loc[lv, "note"] = (
            rows.loc[lv, "note"]
            .fillna("")
            .map(lambda t: "; ".join(x for x in (t, LV_C_NOTE) if x))
        )
        per_poc.append(rows)
        groups.append(study.groups.assign(period=period))
        method = ofl.method
    notes.append(
        "S_k'' is the IEC 60909 minimum case with every converter off, network "
        "transformers with the impedance correction K_T (IEC 60909-0 6.3.3); "
        "P is the rated power of the converters built in the period; the fault state does not depend "
        "on the hour (IEC 60909 neglects load)"
    )
    return (
        pd.concat(per_poc, ignore_index=True),
        pd.concat(groups, ignore_index=True),
        method,
        notes,
    )


RERUN_PERIODS_LINE = (
    "rerun: the worst S_k'' over the periods; a GFM unit is credited only in the "
    "periods it is built in"
)


class RerunUnavailable(ContractError):
    """The campus cannot carry the R5 short-circuit rerun (a strength-producer
    limitation): the caller falls back to same-bus GFM credit and ledgers why."""


def strength_rerun_campus(run_dir, units, buses):
    """``(rerun, lines)``: control strategy R5's short-circuit rerun
    (``control_strategy.strength_rerun``) on a prepared campus run, and the
    ledger lines it adds. Each period's fault state is DC 11's
    (``_gc03_fault_net``) with the converters kept, so the proposed GFM units
    are credited at their own buses and the judged GFL units go out by name.
    A GFM unit is credited only in the periods it is built in; the result per
    bus is the smallest S_k'' over the periods. Refused (ContractError) when
    the project changed since the run or a run file is missing or invalid;
    ``RerunUnavailable`` (a ContractError) only when the campus cannot carry
    the rerun. Neither the run nor its files are changed."""
    run_dir = Path(run_dir)
    _unchanged_project(run_dir)
    return campus_rerun(
        load_run_campus(run_dir), campus_tables(run_dir)[0], units, buses
    )


def campus_rerun(campus, hourly, units, buses):
    """``strength_rerun_campus`` on a built campus and its hourly table."""
    refuse_built(campus)
    from gridspine.static.control_strategy import strength_rerun

    if campus.tie_normally_open:
        raise RerunUnavailable(
            "the tie to the grid is normally open: no grid infeed to rerun against"
        )
    buses = list(dict.fromkeys(map(str, buses)))
    periods = []
    for _, block in hourly.groupby("period"):
        built = set(block.loc[block["status"] == 1, "unit_id"].astype(str))
        hour, net, dispatch, loads, registry, _ = _gc03_fault_net(
            campus, block, keep_sgens=True
        )
        names = set(net.sgen["name"].astype(str))
        here = [u for u in units if u.id in names]
        one = strength_rerun(
            net,
            dispatch,
            loads,
            hour,
            registry,
            _gc03_templates(campus, net),
            here,
            buses,
            cap=STRENGTH_OUTAGE_CAP,
        )
        periods.append((built, one))
    if not periods:
        raise RerunUnavailable("the run has no period to rerun")

    def rerun(gfm):
        worst = {}
        for built, one in periods:
            got = one({u: k for u, k in gfm.items() if u in built})
            for b in buses:
                worst[b] = min(worst.get(b, math.inf), float(got[b]))
        return worst

    return rerun, [RERUN_PERIODS_LINE] if len(periods) > 1 else []


def strength_campus(run_dir, profile: str = DEFAULT_PROFILE, profile_dirs=()) -> dict:
    """SCR, ESCR and WSCR per PoC and stage (``static/strength.strength_table``),
    intact and under the worst campus N-1 branch outage
    (``static/strength_outages.outage_fault_levels``), written to
    ``campus_strength.csv`` (per PoC) and ``campus_strength_groups.csv``
    (WSCR). Returns the summary. A static screen: the binding answer is the
    RMS/EMT study.

    S_k'' is the IEC 60909 minimum case: every converter (``IBR_KINDS``) is
    off, a genset that runs in every hour of the period feeds it as a
    synchronous machine with K_G (``GENSET_SK_NOTE``; any other genset adds
    nothing, ``GENSET_IDLE_NOTE``), and the grid is the campus spec's
    S_k''min and rx_min. A PoC is each bus carrying a converter;
    a stage is a period, with P the RATED power of the converters built in it.
    Capacitor banks off every PoC are subtracted at every PoC (worst case).

    While two links may be one connection (``run_unstated``), two cables in
    parallel give too high a fault level and one backs up the other: the
    fault levels, ratios and bands stay empty, each row's note says why, and
    the summary has ``unstated_connections`` as in ``planning_campus``."""
    del (
        profile,
        profile_dirs,
    )  # the bands are strength.py's; the limits are the readiness rows'
    run_dir = Path(run_dir)
    _unchanged_project(run_dir)
    campus = load_run_campus(run_dir)
    hourly, _ = campus_tables(run_dir)
    per_poc, groups, method, notes = _gc03_strength(campus, hourly)
    unstated = run_unstated(run_dir)
    if unstated:
        why = f"{UNJUDGED_NOTE}{unstated_reason(unstated)}"
        for table in (per_poc, groups):
            judged = [c for c in table.columns if c.startswith(STRENGTH_JUDGED)]
            table[judged] = None
            table["note"] = why
    _write_text_atomic(run_dir / STRENGTH_CSV, per_poc.to_csv(index=False))
    _write_text_atomic(run_dir / STRENGTH_GROUPS_CSV, groups.to_csv(index=False))
    return {
        **_unstated_summary(unstated),
        "pocs": sorted(per_poc["poc"].unique().tolist()),
        "stages": sorted(per_poc["stage"].unique().tolist()),
        "outage_method": method,
        "notes": notes,
        "basis": "static screen; binding answer is the RMS/EMT study",
    }


# --- the PowerFactory handoff and the field background (GC-05; TRGC 13, 14, 18) ---

POWERFACTORY_DIR = "powerfactory"
HARMONIC_SOURCES_CSV = "harmonic_sources.csv"
#: Converter-interfaced unit kinds: each should carry a harmonic spectrum.
CONVERTER_KINDS = ("bess", "pv", "wind", "fuel_cell", "ups")
NOT_IN_MODEL = "not in the network model"
#: The "with background" row's basis, pinned once.
SAME_LIMIT = (
    "judged against the same limit as the plant alone (conservative where that limit is an "
    "installation's emission share)"
)


def import_background_campus(
    run_dir, data, source: str, measured_on, filename: str | None = None
) -> dict:
    """Store a field measurement of the background voltage harmonics at the
    campus PCC (``ingest/background_harmonics.py``) as the run's
    ``background_harmonics.json``; the harmonic screen then adds a "with
    background" row. Returns the stored record."""
    from gridspine.ingest.background_harmonics import parse_background, save_background

    run_dir = Path(run_dir)
    campus = _run_campus_spec(run_dir)
    rec = parse_background(
        data,
        poc=str(campus["campus"]["pcc"]["bus"]),
        source=source,
        measured_on=measured_on,
        filename=filename,
    )
    save_background(run_dir, rec)
    return rec


def _with_background(
    run_dir: Path, pocs: pd.DataFrame, limits, law: str
) -> pd.DataFrame:
    """``pocs`` plus one "with background" row per PoC the stored background
    was measured at: the plant's U_h and the background summed per IEC
    61000-3-6, judged against the same limits. Unchanged when none is stored."""
    from gridspine.ingest.background_harmonics import (
        WITH_BACKGROUND,
        citation,
        combine,
        load_background,
    )
    from gridspine.static import harmonics as hm

    rec = load_background(run_dir)
    if rec is None:
        return pocs
    studied = [str(p) for p in pocs["poc"]]
    if rec["poc"] not in studied:
        raise ContractError(
            f"the background was measured at {rec['poc']!r}, which is no PoC of this study "
            f"({', '.join(studied)}); import it again for the PoC"
        )
    rows = []
    for row in pocs.to_dict("records"):
        if str(row["poc"]) != rec["poc"]:
            continue
        out = dict(row, label=f"{WITH_BACKGROUND}; {hm.LABEL}")
        if row["u_h_pct"] is None:
            out["note"] = f"{citation(rec)}; {SAME_LIMIT}; {row['note']}"
            rows.append(out)
            continue
        plant = row["u_h_pct"]
        j = hm.judge(combine(plant, rec["orders_pct"], law), limits)
        notes = [citation(rec), SAME_LIMIT, *j.pop("notes")]
        # An order the survey did not measure is unknown, never zero: like a unit
        # without input, it blocks a pass; a fail stays a fail.
        unmeasured = sorted(set(plant) - set(rec["orders_pct"]))
        if unmeasured:
            notes.append(
                "no background measured at order(s) "
                + ", ".join(map(str, unmeasured))
                + ": an unmeasured order blocks a pass"
            )
        if row["no_input_units"]:
            notes.append(
                "no input for "
                + hm.name_list(row["no_input_units"])
                + ": a missing unit blocks a pass"
            )
        if (unmeasured or row["no_input_units"]) and j["verdict"] == "pass":
            j["verdict"] = "unknown"
        out.update(j, note="; ".join(notes))
        rows.append(out)
    return (
        pd.concat([pocs, pd.DataFrame(rows, columns=pocs.columns)], ignore_index=True)
        if rows
        else pocs
    )


def _components_of(kind: str) -> list:
    """The network components a campus unit of ``kind`` can stand for."""
    from gridspine.producers.campus import _COMPONENT, _SERIES

    return [_COMPONENT[table] for table, _, kinds in _SERIES if kind in kinds]


def _dgs_spectra(campus: Campus, units: pd.DataFrame) -> tuple[dict, set, list]:
    """``(harmonics, converters, unmatched)`` for ``write_dgs``: the spectrum
    of every network element whose unit (by component and ``pypsa_name``) is a harmonic
    source of the project, as the harmonic screen reads it; the elements that
    should carry one; and the harmonic sources no network element stands for."""
    from gridspine.static import harmonics as hm

    by_unit = {}
    for rec in units.to_dict("records"):
        _, spectrum, source, _ = hm.unit_inputs(rec)
        by_unit[(rec["component"], str(rec["unit"]))] = {
            "spectrum": spectrum or {},
            "source": source,
        }
    pypsa = (
        campus.units["pypsa_name"].astype(str)
        if "pypsa_name" in campus.units.columns
        else pd.Series(dtype=str)
    )
    harmonics, matched = {}, set()
    for uid, name in pypsa.items():
        hits = [
            (c, name)
            for c in _components_of(campus.units.at[uid, "kind"])
            if (c, name) in by_unit
        ]
        if (
            len(hits) > 1
        ):  # as the campus's hourly results refuse it: which element it is cannot be told
            raise ContractError(
                f"unit {uid}: {name!r} names a {' and a '.join(c for c, _ in hits)} in the project; "
                "give them different names"
            )
        for hit in hits:
            harmonics[str(uid)] = by_unit[hit]
            matched.add(hit)
    converters = {
        str(u) for u, k in campus.units["kind"].items() if k in CONVERTER_KINDS
    }
    converters |= {
        str(c) for c, k in campus.compensation["kind"].items() if k == "statcom"
    }
    converters |= set(harmonics)
    return (
        harmonics,
        converters,
        [
            hm.unit_label({"component": c, "unit": name})
            for c, name in sorted(set(by_unit) - matched)
        ],
    )


def powerfactory_campus(run_dir, hours=None, *, filter_branches=()) -> list:
    """The PowerFactory handoff of a ranked run: per island critical hour
    (``island_hours``), or per ``(period, hour)`` given, a directory
    ``powerfactory/<campus>_p<period>_h<hour>/`` with the network as DGS
    (``handoff/dgs_writer.py``: Sk min and max at the PCC, each converter's
    harmonic spectrum), ``dgs_names.csv``, ``converter_controls.csv`` (each
    converter's control mode and tuned parameters, ``handoff/converter_controls``,
    joined to its DGS element by ``dgs_name``; its note is the manifest's
    ``converter_controls``), ``harmonic_sources.csv`` (every
    converter, with or without a spectrum, and any harmonic source the
    network does not model), the hour's pandapower load flow
    (``lf_bus.csv``, ``lf_branch_flow.csv``) and ``manifest.json`` (its
    ``not_written``: each value the DGS could not carry, one record per
    ``DgsExport.not_written`` row with its ``NOT_WRITTEN_COLUMNS``, a
    non-finite value as null; its ``notes``, when there are any: ``DgsExport.notes``,
    e.g. the series capacitors a short-circuit run should bypass) — so
    ``readback.results.read_back`` compares a PowerFactory export of it
    directly. Returns the directories. ``filter_branches`` (the chosen
    harmonic filter set, ``harmonic_filter_export.chosen_branches``) are
    ElmShnt filter rows in the DGS and fundamental shunts in the load flow,
    so the read-back compares like with like; the manifest lists them under
    ``harmonic_filter``."""
    import copy

    from gridspine.handoff import converter_controls as CC
    from gridspine.handoff.dgs_writer import (
        HARMONIC_COLUMNS,
        NOT_WRITTEN_COLUMNS,
        PENDING_VERIFICATION,
        write_dgs,
    )
    from gridspine.handoff.harmonic_filter_export import with_filter_shunts
    from gridspine.handoff.hour_reactive import reactive_manifest
    from gridspine.readback.results import DGS_NAMES_CSV
    from gridspine.static.campus_flow import apply_hour, apply_setpoints
    from gridspine.static.loadflow import run_lf

    run_dir = Path(run_dir)
    campus = load_run_campus(run_dir)
    spec = _run_campus_spec(run_dir)
    n = _unchanged_project(run_dir)
    harmonics, converters, unmatched = _dgs_spectra(
        campus, harmonic_units(n, str(spec["campus"]["pcc"]["bus"]))
    )
    extra = pd.DataFrame(
        [("unit", u, "", NOT_IN_MODEL, "", "") for u in unmatched],
        columns=list(HARMONIC_COLUMNS),
    )
    hourly, _ = campus_tables(run_dir)
    out_dirs = []
    for period, hour in island_hours(run_dir) if hours is None else hours:
        rows = hourly[(hourly["period"] == period) & (hourly["hour"] == hour)][
            ["unit_id", "p_mw", "status"]
        ]
        if rows.empty:
            raise ContractError(f"the run has no hour {hour} in period {period}")
        case = f"{campus.name}_p{period}_h{hour}"
        out = run_dir / POWERFACTORY_DIR / case
        out.mkdir(parents=True, exist_ok=True)
        hour_campus = dataclasses.replace(campus, net=copy.deepcopy(campus.net))
        apply_hour(hour_campus, rows.reset_index(drop=True))
        reactive = hour_reactive(run_dir, period, hour, rows)
        net = hour_campus.net
        apply_setpoints(net, reactive.setpoints or {})
        exp = write_dgs(
            net,
            out / f"{case}.dgs",
            title=f"{campus.name} p{period} h{hour}",
            harmonics=harmonics,
            converters=converters,
            filters=filter_branches,
        )
        exp.names.to_csv(out / DGS_NAMES_CSV, index=False)
        sources = (
            pd.concat([exp.harmonic_sources, extra], ignore_index=True)
            if len(extra)
            else exp.harmonic_sources
        )
        sources.to_csv(out / HARMONIC_SOURCES_CSV, index=False)
        (out / CC.CSV).write_text(
            CC.to_csv(CC.with_dgs_names(CC.converter_controls(hour_campus), exp.names)),
            encoding="utf-8",
            newline="\n",
        )
        lf = run_lf(with_filter_shunts(net, filter_branches))
        lf.bus.to_csv(out / "lf_bus.csv", index_label="bus")
        lf.branch_flow.to_csv(out / "lf_branch_flow.csv", index=False)
        manifest = {
            "case": case,
            "period": int(period),
            "hour": int(hour),
            "converged": bool(lf.converged),
            "f_hz": float(net.f_hz),
            "files": [
                f"{case}.dgs",
                DGS_NAMES_CSV,
                HARMONIC_SOURCES_CSV,
                CC.CSV,
                "lf_bus.csv",
                "lf_branch_flow.csv",
                "manifest.json",
            ],
            "converter_controls": f"{CC.TABLE_DOC} The .dgs carries no control attribute: none is "
            "verified for ElmGenstat; dgs_name joins each row to its element.",
            "no_spectrum": sorted(
                sources.loc[sources["status"] != "spectrum", "pp_name"]
            ),
            "not_written": _json_ready(
                exp.not_written[list(NOT_WRITTEN_COLUMNS)].to_dict("records")
            ),
            "pending_verification": [PENDING_VERIFICATION],
            **reactive_manifest(f"p{period}_h{hour}", reactive, filter_branches),
        }
        if exp.notes:  # only then, so a case without one keeps its bytes
            manifest["notes"] = list(exp.notes)
        if filter_branches:  # likewise only with a chosen set
            manifest["harmonic_filter"] = [b.name for b in filter_branches]
        _write_text_atomic(out / "manifest.json", json.dumps(manifest, indent=2) + "\n")
        out_dirs.append(out)
    return out_dirs
