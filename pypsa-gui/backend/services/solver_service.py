import contextlib
import dataclasses
import functools
import logging
import logging.handlers
import math
import pathlib
import shutil
import queue
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

import pypsa

# ── Re-export façade: services/solver/ ───────────────────────────────────────
# These names are DEFINED in `services/solver/`, not here. They are imported
# back so that `services.solver_service` stays the single import surface for
# the whole solver layer — `routers/results.py`, `routers/compare.py`,
# `services/cost_totals.py`, `services/asset_results/compute.py` and nine test
# modules all import them from here, and none of them changed when the code
# moved. The imports are re-exports, not uses; `solver_service` itself calls
# only `fill_periodized_cost_defaults`.
#
# The carved modules never import back from here — dependencies run one way,
# and `tests/test_solver_facade_surface.py` enforces both halves of that.
from services import fuel_curve
from services.solver.diagnostics import (  # noqa: F401
    _diagnose_infeasibility,
    _emit_core_post_solve_diagnostics,
    _log_cost_decomposition_post_solve,
    _log_global_constraint_shadow_prices,
    _log_sclopf_post_solve,
)
from services.solver.myopic import (  # noqa: F401
    _capture_extendable_p_nom_opt_to_frozen_store,
    _defer_future_vintage_builds,
    _freeze_period_capacities,
    _outages_active_in_period,
    _patch_passive_branch_holes,
    _run_myopic_foresight,
)
from services.solver.objective import (  # noqa: F401
    _log_objective_conditioning,
    _a_broken_budget_is_a_failure,
    _no_solution_is_a_failure,
    _objective_conditioning,
    _rescale_results_for_objective,
    _wrap_with_capex_budget,
    _wrap_with_curtailment_cost,
    _wrap_with_objective_scale,
)
from services.solver.runtime import (  # noqa: F401
    SolveAborted,
    ValidationRefused,
    _AbortWatcher,
    _RollingWindowFailureCatcher,
    _SolveHeartbeat,
    _ThreadScopedQueueHandler,
    _check_stop,
    _safe_log,
    check_solver_availability,
)
from services.solver.assumptions import (  # noqa: F401
    _DISPATCH_FIX_ACCESSORS,
    _apply_modelling_assumptions,
    _canonical_load_carrier_key,
    _clear_dispatch_fix,
    _normalise_dynamic_indexes,
    _resolve_mip_kwargs,
    _resolve_presolve_kwargs,
    _sanitise_transformer_types,
    resolve_branch_outages,
)
from services.solver.vintage_store import (  # noqa: F401
    _MYOPIC_VINTAGE_SOURCE,
    _frozen_vintage_store,
)
from services.solver.periodized_costs import (  # noqa: F401
    _annuity,
    _pv_factor_series,
    _reference_build_year,
    fill_periodized_cost_defaults,
    fom_horizon_factor,
    fom_is_scaled,
    fom_per_horizon,
    upfront_cost_series,
    periodized_capital_costs,
    upfront_cost_series,
    ANNUITY_RATE_BASES,
    rates_in_force,
    with_periodized_cost_defaults,
)
from services.validation_service import has_errors, validate_for_run
from services.solver import capex_budget as _capex_budget
from services.solver import fixed_sizes as _fixed_sizes
from services.solver import held_reserves as _held_reserves
from services.solver import import_room as _import_room
from services.solver import operational as _operational
from services.solver import operational_gap as _operational_gap
from services.solver import partial_dispatch as _partial_dispatch
from services.solver import assumptions as _assumptions
from services.solver import built_rings as _built_rings
from services.solver import run_deadline as _run_deadline
from services.solver import whole_numbers
from services.solver.adequacy import (  # noqa: F401
    _prm_margin,
    _wrap_with_ens_cap,
    _wrap_with_import_energy_cap,
    _wrap_with_reserve_margin,
    reserve_margin_facts,
)
from services.solver.renewable_fraction import (
    _wrap_with_min_renewable_fraction,
    target_of as _rf_target_of,
)
from services.solver.operating_reserve import (
    PRODUCT_FIELDS as _OR_PRODUCT_FIELDS,
    SHARES as _OR_SHARES,
    _wrap_with_operating_reserve,
    shares_of as _or_shares_of,
)
from services.solver.island import (  # noqa: F401  (re-exported)
    IslandRefusal,
    _wrap_with_island,
)
from services.solver.island import solve_uc as _island_solve_uc
from services.solver.split_storage import _wrap_with_split_storage
from services.solver.typed_topology import put_back, typed_topology
from services.solver.bess_roles import _wrap_with_bess_roles
from services.solver.envelope_floors import _wrap_with_envelope_floors
from services.solver.pcs_statcom import _wrap_with_pcs_statcom
from services.solver.reserve_products import ReserveRefusal as _ReserveRefusal
from services.solver.reserve_products import _wrap_with_reserve_products
from services.solver.reserve_products import clear_solution as _clear_reserves
from services.solver.reserve_products import persist_solution as _persist_reserves
from services.solver.sizing_cuts import _wrap_with_sizing_cuts
from services.solver.pcs_statcom import persist_solution as _persist_pcs_statcom
from services.solver.pcs_statcom import clear_solution as _clear_pcs_statcom
from services.solver.pcs_statcom import HORIZON_BASIS as _PQ_HORIZON_BASIS
from services.solver.pcs_statcom import MAX_BASIS as _PQ_MAX_BASIS
from services.solver import lost_production as _lost_production
from services.solver import dc_curtailment as _dc_curtailment
from services.solver import cfe_constraint as _cfe
from services.solver import linked_periods as _linked_periods
from services.solver import firm_power as _firm_power
from services.solver import scuc as _scuc
from services.solver import contingency_dispatch as _contingency
from services.solver import battery_wear as _battery_wear
from services.solver import co2_cap as _co2_cap
from services.solver import open_branches as _open_branches
from services.solver import process_uc as _process_uc
from services.solver import inactive_parts as _inactive_parts
from services.solver import real_starts as _real_starts
from services.solver import ramp_limits as _ramp_limits
# Edge Investment Case commercial layer (spec §5.1): the PoC price writer and
# the LP-terms wrapper, re-exported with the rest of the solver seams.
from services.commercial.lp_bindings import (  # noqa: F401
    META_DEMAND as _IC_META_DEMAND,
    META_GROUP as _IC_META_GROUP,
    effective_strategy as _ic_effective_strategy,
    CommercialBindingError,
    _wrap_with_commercial_bindings,
    materialise_poc_prices,
)
from services.commercial.connection import (  # noqa: F401
    apply_commercial_for_solve,
)
# ── The branch's own dependencies ────────────────────────────────────────────
# The adequacy standards below (`reserve_margin_facts`, the ENS-cap and
# reserve-margin extra-functionality wrappers) are solver-layer code that
# post-dates the decomposition; they live in `services/solver/adequacy.py`
# and are re-exported here with the rest.
from services import period_utils as _period_utils  # noqa: F401
from services.adequacy.slack import (  # noqa: F401
    DSR_SLACK_CARRIER,
    DSR_SLACK_PREFIX,
    INVOLUNTARY_SLACK_CARRIER,
    INVOLUNTARY_SLACK_CARRIERS,
    VOLL_SLACK_PREFIX,
    is_slack_carrier,
    strip_slack_prefix,
)
from services.adequacy.window import snapshot_label as _snapshot_label  # noqa: F401
from services.pypsa_service import PyPSAService
from services.validation_service import _check_nonfinite_bounds  # noqa: F401
from services.vintage_service import apply_vintage_bounds, outside_limits  # noqa: F401





@dataclass
class SolverConfig:
    solver_name: str = "highs"
    mode: Literal["lopf", "pf"] = "lopf"
    transmission_losses: bool = False
    multi_investment_periods: bool = False
    solver_options: dict = field(default_factory=dict)
    extra_functionality_code: str = ""
    # ── Modelling assumptions (transient at solve time) ────────────────────
    # These five are applied via _apply_modelling_assumptions() right before
    # n.optimize() and reverted in a try/finally so the network state on disk
    # never reflects the LP transforms.
    discount_rate: float = 0.07         # used in annuity calc on extendable assets
    # Expected inflation rate (decimal, e.g. 0.02 = 2 %). Treated together
    # with ``discount_rate`` to derive the REAL discount used in the per-period
    # PV factor when ``auto_discount_periods`` is on:
    #   real_r = (1 + discount_rate) / (1 + inflation_rate) − 1
    # Default 0.0 ⇒ identity (real_r = discount_rate): users who entered a
    # REAL rate there keep that interpretation. The same real rate annuitises
    # every overnight cost (REAL-RATE-1; `periodized_costs.Rates`), an asset's
    # own nominal rate included.
    inflation_rate: float = 0.0
    # "real", or "nominal": the annuity at the nominal rate, as before
    # REAL-RATE-1. Never a choice for a new project; a stored config with an
    # inflation and no basis loads as "nominal" (`periodized_costs.stored_basis`),
    # so its figures do not move until the user switches.
    annuity_rate_basis: str = "real"
    default_lifetime: float = 25.0      # years; fallback when asset.lifetime is empty
    co2_price: float = 0.0              # €/tCO2 — added to fossil marginal_cost
    # Per-investment-period CO2 price override. Keyed by period year as str
    # (JSON keys are always strings), value €/tCO2. When non-empty AND the
    # network is multi-period, each snapshot's surcharge uses the price for
    # that snapshot's period: surcharge[g,t] = price[period(t)] × co2[carrier(g)] / efficiency[g].
    # Periods missing from the dict fall back to the scalar `co2_price`.
    # On flat (single-period) networks this dict is ignored — log a warning
    # at solve time so the user notices the silent no-op.
    co2_price_per_period: dict = field(default_factory=dict)
    # Pay the CO2 price for removed CO2 too: a generator on a carrier with
    # negative co2_emissions, or with an hourly figure below 0, earns it (owner decision CO2-REMOVAL-1).
    co2_price_pays_removal: bool = False
    # CO2 limit goal (DC template review 02): t CO2 per YEAR, written per
    # investment period as PyPSA's primary_energy CO2 cap for the solve only
    # (`services/solver/co2_cap.py`). None = off; 0 = no emissions at all.
    # Dropped from fingerprints while None (`reliability_goal.OFF_WHEN_NONE`).
    co2_limit_t_per_yr: float | None = None
    voll: float = 0.0                   # €/MWh — when >0, slack gens get added per bus
    # Reliability target (adequacy spec §5.1): unserved ELECTRICAL energy
    # cap in parts per ten thousand (‱) of the period's weighted electrical
    # demand. None = off. Enforced per investment period via
    # _wrap_with_ens_cap; requires voll > 0 (preflight warns otherwise).
    ens_cap_permyriad: float | None = None
    # Per-zone ceiling as a multiple of the system target, applied to each
    # zone's OWN demand (zone = bus `country`). None = no zone ceilings.
    ens_zone_cap_multiple: float | None = None
    # ── The reliability goal (W3b-R; services/reliability_goal.py) ───────
    # Read by the reliability studies, never by the LP: left out of every
    # input fingerprint (`reliability_goal.GOAL_FIELDS`). None = the
    # template's value, else the study's own default.
    target_lole_h: float | None = None  # allowed shortfall, h/yr
    mc_draws: int | None = None         # MC draws per evaluation
    site_archetype: str | None = None   # section 3's site type (EH archetype)
    # ── Energy import cap (EH spec §6 P17 amendment) ─────────────────────
    # PACK-ONLY: set by `archetypes.solver_config_patch_with_preflight` from a
    # weak_flexible pack, never a user global — absent from
    # SolverConfigSchema and stripped by projects._solver_config_from_dict.
    # Per period: Σ w·η·p0 over the grid→hub Links ≤ E × Σw / 8760.
    import_energy_cap_mwh_per_year: float | None = None
    import_energy_links: list = field(default_factory=list)
    # ── Planning reserve margin (Phase 8 spec §1) ─────────────────────────
    # Firm-capacity standard as a FRACTION (0.15 == 15 %). None/0 = off.
    # Enforced per active investment period by `_wrap_with_reserve_margin`:
    #   Σ d_g·P_g (extendable) + Σ d_g·p_nom_g (fixed) ≥ (1 + m) · peak_P
    # Bounds live on `SolverConfigSchema` — this dataclass validates nothing.
    reserve_margin: float | None = None
    # ── Minimum renewable fraction (homer-parity 01a) ─────────────────────
    # A FRACTION of the electricity used on site (load plus conversion draw);
    # None/0 = off. One row per period by
    # `renewable_fraction._wrap_with_min_renewable_fraction`. Bounds live on
    # `SolverConfigSchema`. Dropped from fingerprints while off
    # (`reliability_goal.goal_free_config`), so old identities hold.
    min_renewable_fraction: float | None = None
    # ── Minimum carbon-free energy share (DC study chain 24) ─────────────
    # The hourly-matched share `cfe_score` reports, a FRACTION; None/0 = off.
    # One row per period by `cfe_constraint.wrap_lp`. Dropped from fingerprints
    # while off (`reliability_goal.OFF_WHEN_FALSY`).
    min_cfe_share: float | None = None
    # ── Firm power (DC study chain 20) ────────────────────────────────────
    # The N-k firm-power rule (`services/solver/firm_power.py`): the on-site
    # dispatchable fleet plus batteries for `firm_power_bess_duration_h`
    # covers each period's peak after the k largest units trip. k is
    # `firm_power_k`, raised to what `firm_power_availability_target` (the
    # agreed availability metric, a fraction) needs. `firm_power_unit_mw`
    # overrides a unit's rating by asset name. All off by default and
    # dropped from fingerprints while off (`reliability_goal.OFF_WHEN_FALSY`).
    firm_power_k: int | None = None
    firm_power_availability_target: float | None = None
    firm_power_bess_duration_h: float | None = None
    firm_power_unit_mw: dict = field(default_factory=dict)
    # ── Operating reserve (homer-parity 01b) ──────────────────────────────
    # FRACTIONS of load, PV output and wind output held as dispatchable
    # headroom each snapshot (`operating_reserve._wrap_with_operating_reserve`);
    # all None/0 = off and dropped from fingerprints while off.
    reserve_share_load: float | None = None
    reserve_share_pv: float | None = None
    reserve_share_wind: float | None = None
    # Reserve products (DC study chain 23): the fast product's share of the
    # requirement (None/0 = no fast row), and the response time and sustain
    # duration of each product (None = 10 s / 10 min for fast, 10 min / 60 min
    # for spinning), `operating_reserve.products_of`.
    reserve_fast_share: float | None = None
    reserve_fast_response_s: float | None = None
    reserve_fast_duration_min: float | None = None
    reserve_spinning_response_min: float | None = None
    reserve_spinning_duration_min: float | None = None
    # ── Generator-contingency SCUC (DC study chain 22) ────────────────────
    # Off by default. When on, each listed contingency (empty = every
    # committable unit, every responding battery, the grid import) must
    # be covered by the others' response within `scuc_response_min` minutes
    # (`services/solver/scuc.py`).
    scuc: bool = False
    scuc_contingencies: list[str] = field(default_factory=list)
    scuc_response_min: float | None = None
    # ── Normal and emergency co-optimisation (DC study chain 26) ──────────
    # Off while empty. Each entry {kind, frequency_per_year, duration_h, name?,
    # outaged?, group?} adds a corrective dispatch of the island sidecar's
    # critical loads, weighted by its share of the year, on the same
    # capacities (`services/solver/contingency_dispatch.py`); needs voll > 0.
    contingency_scenarios: list[dict] = field(default_factory=list)
    # ── Island ride-through (campus island plan 2026-10-07, I2a) ──────────
    # Opt-in per project (owner Q5): the ride-through, bridge and fuel rows of
    # `services/solver/island.py`, read from the project's island_config.json.
    # Plain solve only; rolling horizon, SCOPF and myopic are refused.
    island_constraints: bool = False
    # How many of the period's highest-demand snapshots define the
    # peak-coincidence window used for must-take VRE credit. None ⇒ the
    # spec §2.3 rule, N = min(100, max(1, round(0.01 · |P_snapshots|))), with
    # every snapshot TIED at the Nth included.
    prm_peak_hours: int | None = None
    # Reference duration (hours) for the storage capacity haircut
    # `min(1, max_hours / prm_storage_duration_h)`. 4 h is the common
    # resource-adequacy convention.
    #
    # Both knobs live HERE and never as module constants: `InputsBlock.
    # assumptions_hash` is computed from `asdict(cfg)`, so a constant would be
    # invisible to it and two reports produced under different conventions
    # would carry the SAME hash — the Compare tab silently diffing
    # incomparable numbers.
    prm_storage_duration_h: float = 4.0
    # Demand-response tier (spec §4.4): voluntary, volume-capped, OPT-IN per
    # bus. price 0 = off. Never silently global — price set with an empty
    # bus list keeps the tier off and preflight warns (double-count hazard
    # against networks that already model DSR as a real asset).
    dsr_price_eur_per_mwh: float = 0.0
    dsr_share_of_load: float = 0.0      # DSR p_nom = share × bus peak load
    dsr_buses: list = field(default_factory=list)
    investment_periods: list = field(default_factory=list)  # list[int] of years
    # Per-investment-period load scaling. Keyed by period year as str (JSON
    # object keys are always strings), value is a multiplier (1.0 = 100 %,
    # unchanged). Applied transiently in _apply_modelling_assumptions: every
    # load, by profile or typed as one number, is multiplied in period P by
    # load_scalers[str(P)] before the LP and reverted after. Models load
    # growth across the horizon (e.g. {"2026": 1.0, "2027": 1.05,
    # "2030": 1.18}). Multi-period only; ignored for flat networks.
    #
    # LEGACY field: applied to ALL loads regardless of carrier. Use
    # `load_scalers_by_carrier` for per-carrier growth profiles.
    load_scalers: dict = field(default_factory=dict)
    # Per-carrier per-period load scaling. Outer key = carrier identifier
    # (canonical form matches loadCarrierKey in the frontend: 'electrical',
    # 'hydrogen', 'heat', or a passthrough carrier string), inner key =
    # period year (str), value = multiplier.
    #
    # Resolution order at LP time, per (load, period):
    #   1. `load_scalers_by_carrier[carrier_key][period_str]` (most specific)
    #   2. `load_scalers[period_str]` (legacy fallback, all carriers)
    #   3. 1.0 (identity — no scaling)
    #
    # Carrier matching uses `_canonical_load_carrier_key` (defined below)
    # which mirrors the frontend's `loadCarrierKey` so the same alias set
    # collapses '', 'AC', 'electricity', … into 'electrical'.
    load_scalers_by_carrier: dict = field(default_factory=dict)
    # Load growth, % per year per carrier, from `load_growth_base_year`
    # (homer-parity 04a). The route derives `load_scalers_by_carrier` from it
    # at write time and names the derived entries in `load_scalers_derived`;
    # the LP reads only the derived multipliers, so none of the three enters
    # a fingerprint (`reliability_goal.NOT_LP_FIELDS`).
    load_growth_pct_per_year: dict = field(default_factory=dict)
    load_growth_base_year: int | None = None
    load_scalers_derived: dict = field(default_factory=dict)
    # ── Period discounting (PV via ipw.objective) ──────────────────────────
    # When True, _apply_modelling_assumptions overwrites
    # `n.investment_period_weightings.objective[P]` with the present-value
    # factor `(1 + discount_rate)^-(P - ref_year) × period_years[P]`. PyPSA's
    # LP multiplies every cost (capex AND opex) per period by this weight,
    # so this knob applies a uniform social-discount to all future periods
    # — making the LP prefer building close to when capacity is needed
    # instead of "front-load everything in the first period" (the
    # undiscounted optimum). Reference year = first period in the horizon.
    # Reverted in restore() so the on-disk network keeps user-set weights.
    # Multi-period only; ignored for flat networks.
    auto_discount_periods: bool = False
    # ── CAPEX budget per period ────────────────────────────────────────────
    # Per-period upper bound on total NEW investment (overnight CAPEX). Keyed
    # by period year as str (JSON object keys are always strings), value in
    # EUR. Applied as the LP constraint:
    #   Σ over extendable assets with build_year=P:
    #     overnight_cost_g × Δp_nom_g ≤ capex_budget_per_period[str(P)]
    # On a project with a single period, one budget covers every extendable
    # asset whatever its build_year (`services/solver/capex_budget.py`).
    # Empty / missing entries are unconstrained (no upper bound for that
    # period). Models real-world planning constraints — utilities can't
    # build unlimited capacity in any single year regardless of LP
    # economics. Applied via the extra_functionality wrapper alongside the
    # curtailment-cost penalty.
    capex_budget_per_period: dict = field(default_factory=dict)
    # ── N-1 Security-Constrained LOPF ──────────────────────────────────────
    # When `sclopf=True` AND mode=="lopf", we route through
    # `n.optimize.optimize_security_constrained()`. The list of branches
    # treated as possible outages is composed from the four flags below;
    # see _resolve_branch_outages() for the merge logic.
    sclopf: bool = False
    sclopf_include_all_lines: bool = False
    sclopf_include_all_transformers: bool = False
    sclopf_voltage_threshold_kv: float = 0.0
    sclopf_extra_lines: list = field(default_factory=list)
    sclopf_extra_transformers: list = field(default_factory=list)
    # Contingency scope when SCLOPF runs under the myopic foresight strategy.
    # Ignored on the full-horizon SCLOPF path (which has only one snapshot
    # window anyway).
    #
    #  • "horizon"          — every snapshot in each myopic iteration
    #                         (current-period hourly + future-period
    #                         representative) is contingency-constrained.
    #                         Matches N-1-must-always-hold TSO convention.
    #  • "current_period"   — only the current-period hourly snapshots get
    #                         contingency constraints; the future-period
    #                         representative tail (when limited foresight is
    #                         on) is dropped from THIS iteration's LP
    #                         entirely. Cheaper, focuses safety on near-term
    #                         dispatch. Trade-off: limited foresight becomes
    #                         a no-op for SCLOPF iterations — capacity is
    #                         sized without forward-looking demand growth.
    #
    # Future-dated outage candidates (build_year > current_period) are
    # silently filtered out of any given iteration's contingency set — they
    # haven't been built yet, so contingencies against them aren't
    # meaningful. They re-enter the contingency set in the iteration whose
    # current_period >= build_year (i.e. once the line/transformer exists).
    sclopf_scope: Literal["horizon", "current_period"] = "horizon"
    # ── Stage 2: post-solve AC Power Flow ───────────────────────────────────
    # When True, run_simulation chains a Newton–Raphson AC PF after the LOPF
    # / SCLOPF stage with the dispatch fixed to the LP solution. Produces real
    # flows, voltages, and per-snapshot convergence. See `run_ac_pf_stage`.
    # When False, the user can still trigger Stage 2 on a previously-solved
    # network via the dedicated `POST /api/simulation/run_ac_pf` endpoint.
    run_ac_pf_after_lopf: bool = False
    # Slack bus override. Empty string ⇒ auto-pick the bus with the largest
    # aggregate generation (sum of p_nom over generators at that bus).
    ac_pf_slack_bus: str = ""
    # Newton-Raphson tolerance passed through to PyPSA's n.pf(x_tol=...).
    # PyPSA does NOT expose a max-iter knob; iterations are capped by the
    # tolerance alone. Adding a max_iter field here would mislead the UI.
    ac_pf_x_tol: float = 1e-6
    # ── Solver-presolve toggle ─────────────────────────────────────────────
    # Default ON: presolve typically cuts solve time 2-10× by eliminating
    # redundant rows/cols. Off only useful when debugging infeasibility (presolve
    # often masks the original culprit row). The dispatcher in
    # _resolve_presolve_kwargs() maps this to the solver-specific knob.
    presolve_enabled: bool = True
    # ── LP objective numerical-conditioning scale ──────────────────────────
    # Multiplier applied to the linopy model's objective expression right
    # before `model.solve()`. Affects solver INTERNAL numerics only — the
    # optimal x* is identical regardless of this factor (a linear-program
    # invariant: scaling the objective by a positive constant doesn't move
    # the argmin). The reported `n.objective` is divided back by the same
    # factor after the solve so user-facing € values stay in the original
    # units.
    #
    # When to use a non-default value:
    #   • LP costs spanning many orders of magnitude (e.g. capital_cost in
    #     €M alongside marginal_cost in €/MWh) can hit HiGHS / Gurobi's
    #     "objective value too large" / numerical-conditioning warnings.
    #     Setting scale < 1 (e.g. 1e-6 to convert € → M€) reduces coefficient
    #     range.
    #   • Tiny-LP precision issues (rare) — scale > 1 can recover bits.
    #   • 1.0 = identity (default).
    #
    # Range enforced at solve time: must be > 0 and finite. Anything else
    # is treated as 1.0 (a warning is logged so the user notices).
    user_objective_scale: float = 1.0
    # ── Automatic objective conditioning ───────────────────────────────────
    # When True, the solver picks an objective scale ITSELF (a power of 10)
    # from the spread of the model's cost coefficients, overriding
    # `user_objective_scale`. It only engages for genuinely ill-conditioned
    # models (geometric-mean coefficient far outside a healthy band) and is a
    # no-op otherwise — so leaving it on is safe for well-behaved networks.
    # The reported `n.objective` / duals are divided back exactly as for the
    # manual scale, so user-facing € are unchanged. Default OFF — the
    # always-on `[NUMERICS]` diagnostic recommends a value first; this just
    # applies it without a manual step.
    auto_objective_scale: bool = False
    # ── MIP knobs ──────────────────────────────────────────────────────────
    # Only consumed by the LP backend when at least one generator has
    # committable=True (the LP becomes a MILP — branch-and-bound over the
    # status / start_up / shut_down binaries). Defaults are PyPSA-friendly:
    # 1 % gap (good enough for capacity-planning UC), unbounded time.
    # `_resolve_mip_kwargs` maps to solver-specific keys, same dispatcher
    # pattern as presolve.
    mip_gap: float = 0.01       # relative MIP gap, decimal
    # True once somebody set the gap: an untouched one is 0.01 % for a plan with
    # process units (`process_uc.plan_gap`).
    mip_gap_chosen: bool = False
    mip_time_limit_s: float = 0  # seconds; 0 = no time limit
    # ── Process-unit commitment (grid-to-process ticket 03) ────────────────
    # How a planning solve commits the committable process units (Links with
    # eh_process): "auto" and "binary" plan with real starts and stops (a MILP);
    # only "auto" may fall back to the relaxed method when no such plan is found.
    # "linearised" passes PyPSA's network-wide linearized_unit_commitment.
    # See services/solver/process_uc.py and real_starts.py.
    # "relaxed" plans without real starts, by the method that suits the horizon:
    # the switch in Solver settings, and a solve compared with a relaxed plan.
    # "real_only" and "ranked" are the app's own (`real_starts.with_the_plans_method`).
    process_uc: Literal["auto", "linearised", "binary", "relaxed", "real_only", "ranked"] = "auto"
    # Capacity › sizing off (F1, `services/solver/fixed_sizes.py`): "off" sizes
    # as usual; "capacity_run" / "nameplate" dispatch on that source's sizes.
    fixed_sizes: Literal["off", "capacity_run", "nameplate"] = "off"
    # ── Solve strategy ──────────────────────────────────────────────────────
    # Three modes:
    #
    # • `"full"`     — single-shot LP over every snapshot. The default. Use
    #                  when the model fits comfortably in solver memory.
    # • `"rolling"`  — operational rolling via PyPSA's
    #                  `optimize_with_rolling_horizon(horizon=H, overlap=O)`.
    #                  Slices snapshots sequentially; carries storage SoC
    #                  via overlap. Designed for pure-dispatch problems —
    #                  rejected at validation when multi_investment_periods
    #                  is on (each window's LP solves an independent
    #                  capacity problem and later periods shed load
    #                  instead of expanding). Not compatible with SCLOPF
    #                  or auto-chained AC PF.
    # • `"myopic"`   — multi-period capacity expansion solved one period at
    #                  a time. For each period in order: solve an LP that
    #                  only sees that period's snapshots; freeze the
    #                  resulting capacities (extendable=False, p_nom =
    #                  p_nom_opt); move forward. Requires
    #                  multi_investment_periods=True. Phase 1 of the
    #                  "limited-foresight with aggregated future tail"
    #                  approach — Phase 2 will plug aggregated future-
    #                  period snapshots into `_build_iteration_snapshots`
    #                  so each iteration has forward visibility.
    solve_strategy: Literal["full", "rolling", "myopic"] = "full"
    rolling_horizon: int = 168
    rolling_overlap: int = 24
    # ── Limited-foresight (Phase 2 of myopic) ──────────────────────────────
    # When `solve_strategy == "myopic"` and `lf_aggregate_future == True`, each
    # rolling iteration includes the CURRENT period at full hourly detail PLUS
    # `lf_k_periods` representative blocks (each `lf_period_length_h` hours
    # long) for every future period — clustered via tsam, weighted so each
    # representative stands in for its cluster of original periods. Gives the
    # rolling solver forward visibility (so it doesn't under-build for known
    # demand growth) without the full LP's solve cost. Off by default — pure
    # myopic is the safe baseline.
    lf_aggregate_future: bool = False
    lf_k_periods: int = 8
    lf_period_length_h: int = 168           # 168 = weekly; 24 = daily
    lf_cluster_method: str = "hierarchical"  # tsam: hierarchical | k_means | k_medoids
    lf_include_extreme: bool = True         # append peak-load + renewable-drought period
    # Time base of a reduced solve (DC-CHAIN-D5): "clustered" is the tsam path
    # above; "monthly_linked" takes one representative day per month (medoid, or
    # the peak-load day), weighted by the month's days, with the storage SOC
    # chained day to day (`lf_linkage`; off = each day cyclic on its own).
    # See services/solver/linked_periods.py.
    lf_time_base: Literal["clustered", "monthly_linked"] = "clustered"
    lf_linkage: bool = True
    lf_day_selection: Literal["medoid", "peak_load"] = "medoid"
    # Edge Investment Case commercial layer (spec §5.1). A plain dict here;
    # the typed `CommercialConfig` lives on the API schema (P1 WP1.3). Any
    # Library ref nested in it is pinned by `services/library/bundle_pins`
    # at save (WP1.1c). None = no commercial layer: the LP is unchanged.
    commercial: dict | None = None
    # Edge Investment Case finance inputs (IC P4 WP4.6b): the `FinanceInputs`
    # JSON, validated and set ONLY by `PUT /api/simulation/finance` (If-Match);
    # the solver-config PUT keeps it. At solve time only its currency is read
    # (`commercial.binding.project_currency`), the one finance field the solve
    # fingerprint hashes (`workflow_tools._solve_read_config`): any other
    # finance edit never makes a dispatch stale.
    finance: dict | None = None
    # The finance inputs a template ships as assumptions, with their source
    # (`models.finance.parse_finance_assumed`; WALK-IMPROVE-1 b). A label for
    # the screens and the chat only: `goal_free_config` drops it, so it is in
    # no fingerprint, digest or investment-case key.
    finance_assumed: dict | None = None
    # Business case 08: the business-case inputs (`services.business_case.runner.
    # BusinessCaseConfig` JSON), set ONLY by `PUT /api/results/business_case/inputs`
    # (If-Match). Never an LP input: `goal_free_config` drops it, so it is in no
    # solve fingerprint, no config digest and no investment-case key (GK B C1).
    business_case: dict | None = None
    # The goal of the integrated design (`services/integrated_design/goal.py`, which validates and reads it).
    # Never an LP input (`reliability_goal.NOT_LP_FIELDS`). None = not set.
    design_goal: dict | None = None
    # AS-03 envelope floors (`EnvelopeFloors` on the API schema). None = no rows.
    envelope_floors: dict | None = None

    def __post_init__(self):
        if self.annuity_rate_basis not in ANNUITY_RATE_BASES:
            raise ValueError(f"annuity_rate_basis must be one of {', '.join(ANNUITY_RATE_BASES)} "
                             f"(got {self.annuity_rate_basis})")
        # ── Sanitize solver_options ───────────────────────────────────────
        # solver_options is a free-form dict forwarded to the solver (HiGHS,
        # Gurobi, …) for solver-specific tuning. Users sometimes accidentally
        # nest top-level SolverConfig fields here (notably `user_objective_scale`),
        # producing the documented "duplicate field, ambiguous precedence" bug:
        # the LP reads the top-level value via `cfg.user_objective_scale`, while
        # the nested copy gets passed to HiGHS as an unknown option name. If the
        # nested value disagrees with the top-level value, the user's intent is
        # silently lost.
        #
        # Strategy: at construction time, if any top-level field name appears
        # inside solver_options, lift the nested value to the top level WHEN
        # the top-level field is at its default — otherwise drop the nested
        # copy and let the top-level value win. Either way, solver_options no
        # longer shadows the top level.
        if not isinstance(self.solver_options, dict):
            return
        # Build the field name → default value map from the dataclass spec.
        from dataclasses import fields as _dc_fields
        defaults = {}
        for f in _dc_fields(self):
            if f.name == "solver_options":
                continue
            if f.default is not field:  # type: ignore[comparison-overlap]
                defaults[f.name] = f.default
        for key in list(self.solver_options.keys()):
            if key not in defaults:
                continue  # legitimate solver-specific option
            nested_val = self.solver_options.pop(key)
            top_val = getattr(self, key, None)
            top_is_default = top_val == defaults[key]
            if top_is_default and nested_val != defaults[key]:
                # Migrate nested → top
                try:
                    setattr(self, key, type(defaults[key])(nested_val))
                except (TypeError, ValueError):
                    pass




def _run_process_uc_check(network, config, merged_solver_options, phase) -> dict:
    """The binary operational check (``services.solver.process_uc.binary_check``), with its
    result in the live log. The MIP gap and time limit always apply to its binary solves."""
    opts = _resolve_mip_kwargs(config.solver_name, getattr(config, "mip_gap", 0.01),
                               getattr(config, "mip_time_limit_s", 0),
                               dict(merged_solver_options or {}))
    phase(f"Binary operational check: {len(_process_uc.process_committable(network))} "
          "committable process unit(s), "
          + ("one week per season of each period" if _process_uc.is_year_base(network)
             else "two weeks of each period's window" if _process_uc.is_window_base(network)
             else "one window per period")
          + f", capacities fixed, up to {_process_uc.check_workers()} at once")
    t0 = time.monotonic()
    try:
        check = _process_uc.binary_check(network, config, solver_options=opts)
    except Exception as exc:                                     # noqa: BLE001
        # binary_check records per-period failures itself; this guards the
        # wrapper so the check can never fail the planning run.
        check = _process_uc.unverified_payload(network, f"{type(exc).__name__}: {exc}", t0)
    for row in check["periods"]:
        label = row["period"] if row["period"] is not None else "window"
        phase(f"Binary check {label}: {_process_uc.result_line(row)}")
    phase(("WARN: " if check["flagged"] or check["status"] != "ok" else "") + check["message"])
    return check


def _revision_or_none(network) -> int | None:
    """The network revision of the context that owns `network` (the sizing
    record's provenance): the thread's solving context (a queued solve of a
    background project) or the active one, whichever holds this very network.
    None when neither does (a private copy, a qa script): no provenance rather
    than the foreground's, which on the dispatcher thread is another project's
    (SQ-FG)."""
    try:
        from services import dirty_state
        from services.pypsa_service import PyPSAService

        # The solving context first, and the active one only when it does not
        # hold the network: on the dispatcher the active context is the
        # foreground, so it is not even read there (#1282's decoy check).
        solving = PyPSAService._transient_target(ensure=False)
        if solving is not None and solving.network is network:
            return dirty_state.revision(solving)
        active = PyPSAService.get_active_context()
        if active.network is network:
            return dirty_state.revision(active)
    except Exception:                                         # noqa: BLE001
        pass
    return None


def plan_uc(network, config, solver_options: dict, phase=lambda _msg: None, *,
            solver_name: str | None = None) -> tuple[dict, dict]:
    """The unit-commitment part of a planning solve, built once for `run_simulation` and the sizing loop's inner
    solve (DC study chain 25, GK A U1): `(solver_options, process_uc_kwargs)`.

    `solver_options` gains the MIP knobs (`mip_gap`, `mip_time_limit_s`) when a generator or link is committable;
    `process_uc_kwargs` are the process units' planning keywords (`process_uc.planning_uc_kwargs`). A linearised
    keyword on a modular committable unit is refused. The plain mode's relax (`process_uc.relax_for_plan`) and
    the island's keywords (`full_solve_uc`) are the caller's, around its solve. `solver_name` is the solver the
    knobs are mapped for (default the project's)."""
    opts = solver_options
    gens, links = _process_uc.committable_counts(network)
    if gens or links:
        # MIP knobs: only relevant when a unit is committable (the LP otherwise has no integer variables and the
        # solver ignores mip_gap / time_limit). Same dispatcher pattern as presolve.
        gap = _process_uc.plan_gap(network, config)
        limit = _process_uc.next_time_limit(network, config)
        opts = _resolve_mip_kwargs(solver_name or config.solver_name, gap, limit, opts)
        phase(f"Unit commitment active: {gens} committable generator(s), {links} committable link(s), "
              f"MIP gap {gap:.3g}"
              + (f", time limit {int(limit)}s" if limit > 0 else ""))
    # Process units (grid-to-process ticket 03): linearised UC in planning, unless `process_uc` keeps the plan
    # binary. Nothing is written to the network; `{}` without a committable process unit.
    proc = _process_uc.planning_uc_kwargs(network, config)
    note = _process_uc.planning_uc_note(network, config)
    if note:
        phase(note)
    _process_uc.refuse_linearised_modular(network, dict(proc))
    return opts, proc


@contextlib.contextmanager
def full_solve_uc(network, config, process_uc_kwargs: dict, phase=lambda _msg: None):
    """The UC keywords of one full-horizon solve: the island's fixed gensets (campus island I2c, committed for
    this solve and restored after it) merged with `process_uc_kwargs`; both only set
    linearized_unit_commitment=True, passed once. A modular committable unit was refused already (`plan_uc`, and
    the island's inside `island.solve_uc`)."""
    with _island_solve_uc(network, config) as island_kw:
        uc_kwargs = _process_uc.merge_uc_kwargs(island_kw, process_uc_kwargs)
        relaxed = _process_uc.island_relaxes_binary_note(network, config, island_kw)
        if relaxed:
            phase(relaxed)
        yield uc_kwargs


def build_lp_chain(network, config, log_queue):
    """The extra_functionality chain of a project solve: user code, then every LP wrap in order (objective
    scale last). `run_simulation` and the AS-06 sizing loop both build their LP from it, so the two cannot
    drift. Raises what `_compile_extra_functionality` raises."""
    extra_fn = _compile_extra_functionality(config.extra_functionality_code)
    # Twelve linked representative days (DC-CHAIN-D5): the storage balance on the day layout, first so every
    # later wrap sees the rebuilt rows. No-op unless the network is on linked days.
    extra_fn = _linked_periods._wrap_with_linked_periods(network, extra_fn, log_queue=log_queue)
    # homer-parity 02a (GK B ruling 1): a fuel curve the LP cannot price refuses every solve path. Read here,
    # before the transient transforms; raised when the LP is built.
    extra_fn = fuel_curve.wrap_lp(network, extra_fn, log_queue)
    # DC study chain 02 (GK A C1-C3): PyPSA leaves start-up and shut-down costs unweighted; weight them
    # like a marginal cost on a representative week or multi-period solve. No-op when unweighted.
    from services.solver.process_uc import wrap_start_cost_weighting

    extra_fn = wrap_start_cost_weighting(network, extra_fn, log_queue)
    # DC study chain 42: PyPSA 1.1.2 drops a committable generator's status from its ramp rows when the
    # component has a plain extendable generator; write those rows with the status. No-op when none is ramped.
    from services.solver import committable_ramp

    # An island's generators are committed later, around the solve (`full_solve_uc`).
    extra_fn = committable_ramp.wrap_lp(
        network, extra_fn, log_queue, island=bool(getattr(config, "island_constraints", False))
    )
    # Wrap whatever the user wrote (or nothing) with our auto-curtailment-cost
    # callback if any generator carries a non-zero `curtailment_cost`. This
    # mirrors the user's expectation that "set curtailment_cost on a renewable
    # → the optimiser pays for curtailing it" without forcing them to write
    # any extra_functionality code themselves. The wrapper chains both
    # callbacks so user-provided code still runs.
    extra_fn = _wrap_with_curtailment_cost(network, extra_fn, log_queue=log_queue)
    # Per-period CAPEX budget constraint — applied via extra_functionality
    # so PyPSA's LP picks up the linopy constraint. Only adds work when
    # the config dict is non-empty.
    extra_fn = _wrap_with_capex_budget(network, extra_fn, config, log_queue=log_queue)
    # Reliability target: per-period ENS cap (+ per-zone ceilings) on the
    # involuntary slack dispatch. Adds work only when a target is set.
    extra_fn = _wrap_with_ens_cap(network, extra_fn, config, log_queue=log_queue)
    # Energy import cap (EH pack only). Adds work only when set.
    extra_fn = _wrap_with_import_energy_cap(
        network, extra_fn, config, log_queue=log_queue)
    # Firm-capacity standard: a per-period planning reserve margin on
    # derated installed capacity. Adds work only when a margin is set.
    extra_fn = _wrap_with_reserve_margin(
        network, extra_fn, config, log_queue=log_queue)
    # Firm power (DC study chain 20): the N-k rule, one row per period.
    # Adds work only when firm_power_k or its availability target is set.
    extra_fn = _firm_power._wrap_with_firm_power(
        network, extra_fn, config, log_queue=log_queue)
    # Minimum renewable fraction (homer-parity 01a): one energy row per
    # period. Adds work only when a target is set.
    extra_fn = _wrap_with_min_renewable_fraction(
        network, extra_fn, config, log_queue=log_queue)
    # Minimum hourly-matched carbon-free energy share (DC study chain 24):
    # rows per local hour and one per period. Adds work only when a target is set.
    extra_fn = _cfe.wrap_lp(network, extra_fn, config, log_queue=log_queue)
    # Operating reserve (homer-parity 01b): one headroom row per snapshot.
    # Adds work only when a share is set.
    extra_fn = _wrap_with_operating_reserve(
        network, extra_fn, config, log_queue=log_queue)
    # Generator-contingency SCUC (DC study chain 22): one row per contingency
    # and snapshot, on top of the operating reserve. Adds work only when on.
    extra_fn = _scuc._wrap_with_scuc(network, extra_fn, config, log_queue=log_queue)
    # Normal and emergency co-optimisation (DC study chain 26): a corrective dispatch of the
    # critical load per contingency scenario on the same capacities. Adds work only when set.
    extra_fn = _contingency._wrap_with_contingency_dispatch(network, extra_fn, config, log_queue=log_queue)
    # Island ride-through, bridge and fuel rows (campus island I2a).
    # Opt-in; refused, with the reason, on a path that is not the plain
    # LOPF as it will actually run (see `_wrap_with_island`).
    extra_fn = _wrap_with_island(network, extra_fn, config, log_queue=log_queue)
    extra_fn = _import_room.wrap_lp(network, extra_fn)
    # Split power/energy storage (AS-02): the E/P-hour range, C-rate cap and
    # power tie of each Store tagged by `split_storage`. No-op when none is.
    extra_fn = _wrap_with_split_storage(network, extra_fn, log_queue=log_queue)
    # Battery roles (DC chain 04): a load-side unit follows the smoothing schedule. No-op when none is.
    extra_fn = _wrap_with_bess_roles(network, extra_fn, log_queue=log_queue)
    # Envelope floors, headroom, backup reserve and run-hour caps (AS-03). No-op when unset.
    extra_fn = _wrap_with_envelope_floors(network, extra_fn, config, log_queue=log_queue)
    extra_fn = _wrap_with_pcs_statcom(network, extra_fn, log_queue=log_queue)  # AS-05 PCS/STATCOM rows
    extra_fn = _wrap_with_sizing_cuts(network, extra_fn, log_queue=log_queue)  # AS-06 sizing-loop cuts
    # Reserve products on backup storage (DC 06): headroom above the backup floor. No-op without products.
    extra_fn = _wrap_with_reserve_products(network, extra_fn, config, log_queue=log_queue)
    # Curtailable data-centre load (DC-07 S2): the duration's energy-proxy rows. No-op when off.
    extra_fn = _dc_curtailment._wrap_with_dc_curtailment(network, extra_fn, log_queue=log_queue)
    # CO2 limit goal (DC review 02): rebuild its cap rows so a generator with a per-snapshot
    # intensity (services.co2_override) counts at it. No-op when off.
    extra_fn = _co2_cap.wrap_lp(network, extra_fn, config, log_queue=log_queue)
    # Connection schedule in MW on a link the solve sizes (E8-12). No-op without a schedule.
    from services.adequacy import energization

    extra_fn = energization.wrap_lp(network, extra_fn)
    # Planned stops of process units (task 83): a unit with on/off states is off in its stop. No-op without one.
    from services.adequacy import planned_stops

    extra_fn = planned_stops.wrap_lp(network, extra_fn)
    # Battery wear (REAL-RATE issue 05): the cells' yearly cost at the life their use leaves them, as the
    # finance step replaces them. No-op without priced cells or under a fixed replacement rule.
    extra_fn = _battery_wear.wrap_lp(network, extra_fn, config, log_queue=log_queue)
    # Edge Investment Case LP-level commercial terms (peaks, ratchets,
    # tiers, group caps; spec §5.1). After the reserve margin, before the
    # objective scale, which must stay last.
    extra_fn = _wrap_with_commercial_bindings(
        network, extra_fn, config, log_queue=log_queue)
    # User-supplied numerical-conditioning scale on the LP objective.
    # Multiplies model.objective by a positive constant right before
    # solve. Adds work only when scale ≠ 1.0.
    extra_fn = _wrap_with_objective_scale(network, extra_fn, config, log_queue=log_queue)
    return extra_fn


def _mip_price_limit(n, config):
    """`harness/solve_validity.mip_price_limit`, imported lazily (assistant-assurance 17)."""
    from harness.solve_validity import mip_price_limit

    return mip_price_limit(n, config)


def _applied_record(solver_name, solver_options, uc_kwargs, process_uc_mode, plan=None):
    """`harness/solve_validity.applied_record`, imported lazily (assistant-assurance 18)."""
    from harness.solve_validity import applied_record

    return applied_record(solver_name, solver_options, uc_kwargs, process_uc_mode, plan)


def _seal_applied(network, record) -> None:
    """Seal `record` in `network.meta` next to the input fingerprints, or drop
    a previous solve's record when this one has none (assistant-assurance 18)."""
    from harness.solve_validity import APPLIED_KEY

    if record is None:
        network.meta.pop(APPLIED_KEY, None)
    else:
        network.meta[APPLIED_KEY] = record


def run_simulation(
    config: SolverConfig,
    network: pypsa.Network,
    lock: threading.Lock,
    stop_event: threading.Event,
    log_queue: queue.SimpleQueue,
    state_update: Callable[..., None] | None = None,
    *,
    uc_check: bool = True,
) -> tuple[str, str]:
    # `uc_check=False` leaves out the binary operational check of a plan with
    # committable process units. Only for a trial solve whose `state_update` is
    # a private sink that is thrown away: nobody could read the check's result.
    # `state_update` is the sink for this solve's side-results (lost-load,
    # AC-PF). It's injected (not imported) so a multi-project dispatcher can
    # point it at the SOLVING project's ProjectSolverState rather than the
    # foreground module-global `_state` — a background solve must not clobber
    # the project the user is currently viewing. The `/run` worker passes
    # `routers.simulation._state_update`; the standalone qa_*.py scripts pass
    # nothing (None) — they inspect the network directly and don't need the
    # state side-channel, so the writes below are simply skipped for them.
    def _emit_state(**kw) -> None:
        if state_update is not None:
            state_update(**kw)
    queue_handler = _ThreadScopedQueueHandler(log_queue)
    root_logger = logging.getLogger()
    root_logger.addHandler(queue_handler)

    # Phase markers — defined first so the gate-error branch can use them.
    def phase(msg: str) -> None:
        log_queue.put(f"[PHASE] {msg}")

    if (_linked_note := _linked_periods.plain_solve_note(config)) is not None:
        phase(f"WARN: {_linked_note}")

    t_start = time.time()
    # Provenance-graph 14: no copy of an earlier solve outlives this one (a failed, aborted or refused
    # solve leaves none); a successful one keeps its own below.
    from services import solve_snapshot
    solve_snapshot.begin(network, state_update)
    status, condition = "error", "unknown"
    # Filled by `_apply_modelling_assumptions` on the LOPF path; empty otherwise.
    captured: dict = {}
    tmp_log, _drop_solve_log = _make_solve_log_path()
    tail_stop = threading.Event()
    tail_thread: threading.Thread | None = None
    # Abort watcher — injects KeyboardInterrupt into THIS (worker) thread when
    # the user aborts during the native `n.optimize()` window, so a long HiGHS
    # solve is cancelled mid-iteration instead of running to completion. Armed
    # only across the solve region (see `_abort_watcher.arm/disarm` below);
    # outside it the cooperative `_check_stop` handles aborts. No-op when
    # stop_event is None (qa scripts).
    _abort_watcher = _AbortWatcher(stop_event, threading.get_ident())
    _abort_watcher.start()
    # Heartbeat — emits an elapsed-time `[PHASE]` ping every 15s while the LP is
    # in HiGHS's native solve (which can be silent for minutes during presolve).
    # Bracketed by begin()/end() at the SAME points the abort watcher arms/
    # disarms, so it's quiet during setup + post-solve and only chatters while
    # the genuinely-long, log-silent solve is running.
    _heartbeat = _SolveHeartbeat(log_queue)
    _heartbeat.start()
    # Always-bound so the outer except handlers can revert the modelling
    # transforms even when an exception fires in the window between
    # `_apply_modelling_assumptions` and the solve try/finally (an abort at the
    # pre-LP checkpoint, or presolve/MIP option resolution). Reassigned to a
    # once-guarded wrapper after the apply; stays None on the PF path / pre-apply.
    restore_modelling = None
    release_inputs = lambda: None  # noqa: E731 — issue 30; bound under the lock below
    # One time limit for all solves of this run. Not as a decorator: `run_simulation` stays its own code object.
    _one_time_limit = _run_deadline.begin()
    typed = None
    # Keeps the results before this run until it has a plan. From the first solution written until then, no recorded
    # solve describes the dispatch (coherence 01).
    _writes = _partial_dispatch.Watch(network)
    try:
        # Compile user code + curtailment wrapper INSIDE the try so a
        # ValueError (e.g. user-code disabled gate) or SyntaxError gets
        # surfaced as a graceful `[PHASE] Failed` instead of crashing the
        # worker before any sentinel is emitted on log_queue (which would
        # hang the SSE consumer waiting for `None`).
        tmp_log.touch()
        tail_thread = threading.Thread(
            target=_tail_log_file, args=(tmp_log, log_queue, tail_stop), daemon=True
        )
        tail_thread.start()
        with lock, _writes:
            # Under the lock: it clears records of the last run, and an aborted solve may still be winding down.
            extra_fn = build_lp_chain(network, config, log_queue)
            # SP-1: held before the first lasting normalisation, so a reader
            # outside the lock hashes the inputs the solve started from until
            # `refresh()` below publishes the normalised ones: never a mix.
            # A raise before the restore is released by the outer `finally`.
            from services.workflow_tools import hold_solve_inputs
            release_inputs = hold_solve_inputs(network, lock)
            # What the project's own run reads at this same moment (`study_chain.run_record`).
            if (on_inputs := getattr(state_update, "on_inputs", None)) is not None:
                on_inputs()
            typed = typed_topology(network)
            _writes.retype = lambda: put_back(network, typed, {})  # a run that failed has no answer
            # Study harness #42: a resident network misses the Link port frames
            # another network's multi-port Link added to PyPSA's shared table.
            from services.solver.link_ports import ensure_link_port_frames
            ensure_link_port_frames(network)
            phase(
                f"Loading network state — {len(network.buses)} buses, "
                f"{len(network.snapshots)} snapshots, mode={config.mode}, solver={config.solver_name}"
            )

            _check_stop(stop_event, phase, "before validation")
            controls = network.generators["control"].copy()  # the solve marks a slack in each island
            phase("Running pre-flight validation...")
            issues = validate_for_run(network, config)
            if issues:
                for iss in issues:
                    tag = "ERROR" if iss.severity == "error" else "WARN"
                    where = f"{iss.component_class} '{iss.name}'" if iss.component_class else "(network)"
                    log_queue.put(f"[VALIDATION] {tag}: {where} — {iss.message} [{iss.code}]")
            err_count = sum(1 for i in issues if i.severity == "error")
            warn_count = sum(1 for i in issues if i.severity == "warning")
            if has_errors(issues):
                phase(f"Validation failed: {err_count} error(s). Aborting.")
                # Set the vars (not a literal return) so the terminal
                # failure-classification in the outer `finally` sees the right
                # condition and emits a "validation" failure card.
                status, condition = "error", "validation_failed"
                return status, condition
            phase(f"Validation passed ({warn_count} warning{'s' if warn_count != 1 else ''}).")
            _check_stop(stop_event, phase, "after validation, before modelling assumptions")

            # The reserve-margin stash, once the LP build has written one. Bound
            # here rather than inside the lopf branch because
            # `_diagnose_infeasibility` (outside it) reads it: the report step
            # deletes the network attribute, so an infeasible PRM run would
            # otherwise get the generic "no obvious structural cause" hint.
            _margin_targets = None
            # Task 83: the planned stops that are in this solve, to name them
            # if it finds no plan (their record goes with the undo).
            _stop_causes: list[str] = []
            # A run that failed between the wrapper and the report step left
            # its stash on the network: the delete at the report step is inside
            # the try body and none of the outer handlers touch it, and each
            # wrapper is a no-op without its standard so nothing overwrites it.
            # The NEXT solve — one that set no standard — then published a
            # result built on the dead run's targets: a margin verdict, or an
            # adequacy report claiming an energy target was set and binding.
            # Both stashes share the exposure; clear both before anything can
            # read them.
            for _stale in ("_reserve_margin_targets", "_ens_cap_targets"):
                try:
                    delattr(network, _stale)
                except AttributeError:
                    pass
            # AS-12: likewise the PCS/STATCOM sizes; a success persists this run's after the solve.
            _clear_pcs_statcom(network)
            _clear_reserves(network)  # DC 06: likewise the reserve commitments
            _dc_curtailment.clear(network)  # DC-07 S2: likewise the curtailment record and series
            t_solve = time.time()
            # Clean up stale `transformer.type` strings that don't match any
            # row in n.transformer_types. The GUI's presets are display
            # labels, not PyPSA types — leaving them in place crashes the
            # solve. Applies to both solve modes (lopf, pf) since PF also
            # resolves transformer types.
            _sanitise_transformer_types(network, phase)
            # Re-broadcast every user-uploaded time series from `_user_ts`
            # onto the live `_t` tables. Without this, a profile uploaded
            # while the network was flat (DatetimeIndex) ends up missing
            # from `n.generators_t.p_max_pu` when the user later promotes
            # to MultiIndex snapshots, and the LP silently falls back to
            # scalar `p_max_pu = 1.0` — renewables dispatch flat at their
            # rated capacity and the build pattern becomes meaningless.
            # The reapply helper handles all 4 cases (flat↔multi, with
            # broadcasting via level-1 timestep match) and is idempotent.
            # Imported here to avoid a circular top-level import.
            # GATED on "is this the FOREGROUND/active network?", because this
            # call passes a network but NOT a store, so it reapplies whatever
            # store the calling thread resolves. `/run` copies the request's
            # context into its worker (`contextvars.copy_context()`), so there
            # `network IS` the resolved network and the store is that project's
            # own — reapply. The QUEUE dispatcher thread carries no request
            # context and resolves the process foreground instead, which is a
            # DIFFERENT project (or a fresh empty context): reapplying there would
            # overlay another project's uploaded profiles onto this network
            # wherever an asset name collides, corrupting its LP and its persisted
            # dispatch. Skip it — the background netcdf already carries baked,
            # solve-ready profiles (`_hydrate_context_from_disk`). Closes the C2
            # end-to-end QA `_user_ts` cross-talk finding.
            #
            # The store is per-`ProjectContext` now, so the sound fix is to pass
            # the solved context's own store (`_reapply_user_ts_to_network` takes
            # `store=`). That needs `run_simulation` to receive the ctx, not just
            # its network; until it does, this gate is what keeps the pairing
            # honest.
            try:
                from services.pypsa_service import PyPSAService as _PS
                _is_foreground = network is _PS.get_network()
            except Exception:
                _is_foreground = True  # fail safe → preserve legacy reapply
            # ALSO gated on "is a deliberate transient profile mutation in
            # force?" — the adequacy sweep (classes B and C) works by mutating
            # the very `_t` tables this reapply restores: a class-C scenario
            # scales loads_t.p_set / generators_t.p_max_pu, a class-B link
            # outage zeroes links_t.p_max_pu. The sweep runs on the FOREGROUND
            # network, so `_is_foreground` is True and the reapply overwrote
            # every one of those mutations with the pristine uploaded profile
            # before the LP was built.
            #
            # The contingency then solved an UNMUTATED network, came back
            # "ok", and reported ΔEUE = 0 — so a cold snap + Dunkelflaute
            # priced at exactly zero criticality. It only bit where the
            # profiles came from `_user_ts`, i.e. anything uploaded through
            # the GUI, which is the normal workflow; a network built in
            # process (as every unit test does) has an empty store and was
            # unaffected, which is why nothing caught it.
            _transient_profiles = bool(
                getattr(network, "_adequacy_transient_profiles", False))
            if _is_foreground and not _transient_profiles:
                try:
                    from routers.network import _reapply_user_ts_to_network as _reapply_ts
                    _reapply_ts(network)
                    phase("Re-applied user-uploaded time series to network "
                          "(_t tables aligned to current snapshots).")
                except Exception as exc:
                    phase(f"WARN: could not re-apply user time series: {type(exc).__name__}: {exc}")
            elif _transient_profiles:
                phase("Skipped _user_ts reapply (adequacy sweep: a transient "
                      "contingency mutation is in force and the uploaded "
                      "profiles would overwrite it).")
            else:
                phase("Skipped _user_ts reapply (background project solve — netcdf "
                      "carries baked profiles; the store this thread resolves "
                      "belongs to a different project).")
            # Belt-and-suspenders index sync: makes sure every _t DataFrame's
            # row index matches n.snapshots before the LP. Catches stale
            # MultiIndex residue from a previous multi-period solve that
            # wasn't fully reset on demotion, which otherwise crashes
            # `assign_duals` with `KeyError: DatetimeIndex(...) not in index`
            # after a successful solve.
            _normalise_dynamic_indexes(network, phase)
            # Phase 12f: `validate_for_run` above ran BEFORE
            # `_reapply_user_ts_to_network` and before the reindex just done,
            # and both MANUFACTURE non-finite cells from perfectly legal input
            # — a finite 3-hour profile against a 5-snapshot horizon reindexes
            # to `[0.5, 0.6, 0.7, NaN, NaN]`, and a flat frame against
            # MultiIndex snapshots reindexes to all-NaN. A non-finite value in
            # one of the five finite-default bounds MASKS its LP row, so the
            # solve would build a plan the network cannot deliver. Re-checked
            # here, where those cells first exist.
            #
            # A bare return is safe at THIS point only: `restore_modelling` is
            # not bound until later, so there is nothing to undo. The two later
            # checkpoints must raise instead — see them.
            if config.mode == "lopf":
                _nf = _check_nonfinite_bounds(network)
                if _nf:
                    for _i in _nf:
                        log_queue.put(
                            f"[VALIDATION] ERROR: {_i.component_class} "
                            f"'{_i.name}' — {_i.message} [{_i.code}]")
                    phase(f"Validation failed: {len(_nf)} error(s). Aborting.")
                    status, condition = "error", "validation_failed"
                    return status, condition
            # Clear stale *_t.p_set persisted by a prior AC-PF dispatch fix.
            # PyPSA's create_model adds a `Generator-p_set` equality constraint
            # for every non-null row, locking dispatch. Plain LOPF still solves
            # (it re-produces the same answer) but SCLOPF cannot redispatch to
            # honour contingency LODF constraints — the LP goes infeasible at
            # presolve. Cleared in both modes so PF also sees a clean state
            # whenever the user wants to resolve from scratch.
            _clear_dispatch_fix(network, phase)
            # homer-parity 02a: a generator fuel curve sets its marginal and stand-by costs from the curve and
            # the current p_nom (pre-flight refused a curve it cannot price). Lasting and idempotent: the form
            # writes the same values, so this only catches a p_nom edited another way.
            fuel_curve.apply(network)
            # Issue 30 / SP-1: the lasting normalisations above (transformer
            # types, user series, dynamic indexes, a stale dispatch fix) are
            # done: retake the snapshot as these inputs, which the network
            # keeps. From here to the restore, readers outside the lock hash
            # them, never the transient transforms below.
            release_inputs.refresh()

            # assistant-assurance 18: the options and commitment the solve call
            # applied, sealed next to the input fingerprints below. Stays None
            # on a path that runs no optimisation (power flow). A previous
            # solve's record goes now, so a failed or aborted solve keeps none.
            _applied = None
            _seal_applied(network, None)
            if config.mode == "lopf":
                # SCLOPF dispatches to PyPSA's
                # `n.optimize.optimize_security_constrained()`, which adds
                # one constraint per (branch_outage, monitored_branch) via
                # the LODF matrix. The dispatch decision must be feasible
                # in the base case AND under every contingency. We resolve
                # the user's branch-selection knobs (all lines / all trafos
                # / voltage threshold / extra picks) into a list here.
                use_sclopf = bool(getattr(config, "sclopf", False))
                if use_sclopf:
                    outages = resolve_branch_outages(network, config)
                    if not outages:
                        phase("SCLOPF requested but no branches selected — "
                              "falling back to plain LOPF.")
                        use_sclopf = False
                # Build the dispatch-mode label so the log doesn't mislead
                # the user when myopic + SCLOPF are combined. The actual
                # dispatch goes through `_run_myopic_foresight` (which then
                # routes each iteration through `optimize_security_constrained`),
                # NOT the full-horizon SCLOPF branch.
                _is_myopic_dispatch = (
                    getattr(config, "solve_strategy", "full") == "myopic"
                    and config.multi_investment_periods
                )
                if use_sclopf and _is_myopic_dispatch:
                    phase(
                        f"Optimising via {config.solver_name} (myopic + SCLOPF, "
                        f"{len(outages)} contingency(ies), "
                        f"scope={getattr(config, 'sclopf_scope', 'horizon')})..."
                    )
                elif use_sclopf:
                    phase(f"Optimising via {config.solver_name} (SCLOPF, "
                          f"{len(outages)} contingency(ies))...")
                else:
                    phase(f"Optimising via {config.solver_name} (LOPF)...")
                # Surface the resolved contingency list so the user can
                # verify their selection at a glance. Capped at 8 names to
                # avoid wall-of-text in the log panel for huge sets — the
                # full list is always in the saved solver_config.json.
                if use_sclopf:
                    preview = ", ".join(f"{cls[0]}:{name}" for cls, name in
                                        [(c, n) for c, n in outages[:8]])
                    suffix = "" if len(outages) <= 8 else f" (+{len(outages) - 8} more)"
                    phase(f"  contingency set: {preview}{suffix}")
                # Apply modelling assumptions (discount rate, CO2 price, VOLL,
                # investment periods) only for the LOPF solve — PF/LPF are
                # pure power-flow sims and don't read these cost knobs. The
                # restore callback runs in finally so the on-disk state never
                # reflects the LP transforms — important so export_to_netcdf
                # writes originals and re-solves don't double-apply.
                # `captured` collects solve-only data (VOLL slack dispatch)
                # that the restore step would otherwise wipe.
                # Edge Investment Case (WP1.4a): the connection agreement is a
                # transient transform like the modelling assumptions. Applied
                # first, undone LAST (chained after their restore), so the
                # assumptions snapshot and restore the agreement's state.
                # WP1.3 PoC prices are transient too (spec §5.1; re-review #1/#2):
                # the user's marginal_cost is never modified on disk. Runs with
                # no commercial config as well — its commit clears stale frames.
                # Capacity › sizing off (F1): pin every extendable size to the
                # chosen source BEFORE the commercial binding, so the
                # connection agreement pins the connection (a fixed design). The bounds are always restored, last of all, by
                # `_real_restore`; `_writes` keeps every static result
                # column when the solve finds no plan.
                _unfreeze = lambda: None   # noqa: E731
                _fixed = getattr(config, "fixed_sizes", "off")
                if _fixed != "off":
                    from services.adequacy.sweep import freeze_capacities

                    _undo_freeze = freeze_capacities(
                        network, transient=False, **_fixed_sizes.freeze_kwargs(network, _fixed))
                    _frozen = {"v": True}

                    def _unfreeze() -> None:
                        # Once: every exit path below calls it, and so do the
                        # outer handlers (through `restore_modelling`) for a
                        # raise before the guarded restore is set.
                        if _frozen["v"]:
                            _undo_freeze()
                            _frozen["v"] = False  # after: a failed undo is tried again, and not taken for done

                    restore_modelling = _writes.undo = _unfreeze
                    phase(f"Sizing off: dispatching on fixed sizes from "
                          f"{'the capacity run' if _fixed == 'capacity_run' else 'the nameplate'}.")
                _emit_state(sizing=_fixed_sizes.run_label(network, config))
                _capex_budget.record(network, config)
                try:
                    # The strategy that will actually RUN (rolling falls back to
                    # full with SCLOPF or multi-period; WP1.5a review #7).
                    _ic_strategy = _ic_effective_strategy(
                        getattr(config, "solve_strategy", "full"), sclopf=use_sclopf,
                        multi_period=bool(config.multi_investment_periods))
                    _ic_conn = apply_commercial_for_solve(
                        network, getattr(config, "commercial", None),
                        log=lambda m: _safe_log(log_queue, m),
                        solve_strategy=_ic_strategy,
                        multi_period=bool(config.multi_investment_periods),
                        inflation=rates_in_force(config).inflation)
                except CommercialBindingError as exc:
                    _unfreeze()
                    log_queue.put(f"[COMMERCIAL] ERROR: {exc}")
                    phase("Commercial binding failed. Aborting.")
                    status, condition = "error", "commercial_binding_failed"
                    return status, condition
                # A connection energized in steps (absolute MW, E2E slice 8):
                # p_max_pu = min(own, E / p_nom) on a fixed link for this solve
                # (a sized one gets rows in `build_lp_chain`), after the
                # agreement so its cap composes; undone before it.
                from services.adequacy.energization import apply_energization

                # Planned stops of process units (task 83): out in the hours
                # of their windows, for this solve; after the schedule, undone
                # before it.
                from services.adequacy import planned_stops

                _energization_undo = lambda: None   # noqa: E731
                _stops_undo = lambda: None   # noqa: E731
                try:
                    _energization_undo = apply_energization(network)
                    _stops_undo = planned_stops.apply(network)
                    _stop_causes = planned_stops.causes(network)
                    _real_restore, captured = _apply_modelling_assumptions(network, config, phase, sclopf=use_sclopf)
                except BaseException:
                    _stops_undo()
                    _energization_undo()
                    _ic_conn.undo()
                    _unfreeze()
                    raise
                _assumptions_restore = _real_restore

                def _real_restore() -> None:
                    try:
                        _assumptions_restore()
                    finally:
                        try:
                            try:
                                _stops_undo()
                            finally:
                                _energization_undo()
                        finally:
                            try:
                                _ic_conn.undo()
                            finally:
                                _unfreeze()
                # Once-guarded restore wrapper. The network now carries the LP
                # transforms; restore MUST run exactly once before the network
                # can be serialised. The solve try/finally below calls this on
                # the normal/solve-error path, and the outer except handlers
                # call it too — the guard makes a double-call a no-op and (more
                # importantly) guarantees restore even if the window between
                # here and that try raises (abort checkpoint, presolve/MIP
                # resolution) and skips the inner finally entirely.
                _restore_done = {"v": False}

                def _guarded_restore() -> None:
                    if _restore_done["v"]:
                        return
                    _real_restore()
                    # Marked AFTER the restore, not before. The defensive second
                    # call in the KeyboardInterrupt handler exists for exactly
                    # one case — an interrupt landing mid-restore — and with the
                    # flag set first, that call found it already True and did
                    # nothing, leaving the network half-restored. Re-running is
                    # safe: `_run_undo_actions` guards every entry and is
                    # documented idempotent.
                    _restore_done["v"] = True

                restore_modelling = _guarded_restore
                _writes.undo = _guarded_restore
                # Clear any stale loss DataFrames from a previous solve. PyPSA
                # only writes `lines_t.loss` / `transformers_t.loss` when the LP
                # is built with transmission_losses=True; toggling the kwarg
                # off in a subsequent run leaves the old values in place, which
                # makes the LoadFlow "losses" panel report data from a run that
                # didn't happen. Wipe before each solve so the panel reflects
                # exactly this run.
                try:
                    network.lines_t.loss = network.lines_t.loss.iloc[0:0]
                except Exception:
                    pass
                try:
                    network.transformers_t.loss = network.transformers_t.loss.iloc[0:0]
                except Exception:
                    pass
                # Merge presolve toggle into solver_options. User-supplied
                # values in solver_options win (so power users can override
                # with explicit `{"presolve": "choose"}` etc.).
                merged_solver_options = _resolve_presolve_kwargs(
                    config.solver_name, config.presolve_enabled, config.solver_options
                )
                pinned = merged_solver_options == (config.solver_options or {})
                if merged_solver_options.get("presolve", "off") != "off" and whole_numbers.touches(network, config):
                    phase("Presolve: on, but off wherever decisions are whole numbers (on/off units, modules), because "
                          "HiGHS can report a wrong optimum with it"
                          + ("; your solver option for it doesn't change that." if pinned else "."))
                elif not pinned:
                    phase(f"Presolve: {'on' if config.presolve_enabled else 'off'} "
                          f"(solver={config.solver_name})")
                # MIP knobs and the process units' planning keywords (`plan_uc`, one
                # construction with the sizing loop's inner solve: DC chain 25). The
                # UC keywords the plan actually solved with (the full branch adds the
                # island's); the binary check runs after a linearised plan, or a
                # plain one on the year base.
                merged_solver_options, proc_uc_kwargs = plan_uc(network, config, merged_solver_options, phase)
                plan_uc_kwargs = dict(proc_uc_kwargs)
                _uc_mode = _process_uc.planning_uc_mode(network, config)
                _plain = _uc_mode == "plain"
                # Solve-strategy dispatch. Three modes share the same lifecycle
                # (apply_modelling → optimise → restore) but branch differently
                # at the solve step:
                #   • "myopic"  — sequential per-period LP (this section's
                #                 driver, designed so Phase 2 mixed-resolution
                #                 future tail slots in via _build_iteration_snapshots)
                #   • "rolling" — PyPSA's operational rolling (forbidden with
                #                 multi-period; auto-falls back to full)
                #   • "full"    — default, single-shot LP
                # NOTE: `not use_sclopf` USED to be a guard here back when
                # SCLOPF wasn't supported under myopic. As of the Phase-1
                # myopic+sclopf feature, `_run_myopic_foresight` dispatches
                # internally to `optimize_security_constrained` per iteration,
                # so myopic now subsumes SCLOPF when both are enabled.
                # The one decision the solve's stamp records too (template-e2e 18).
                _dispatched = _assumptions.dispatched_strategy(config, sclopf=use_sclopf)
                use_myopic = _dispatched == "myopic"
                # DC 07: an operational run (rolling on fixed sizes) never falls
                # back to the full horizon below; it is refused instead (C6).
                _operational.fallback_refusal(config, sclopf=use_sclopf)
                network.meta.pop(_operational.META_KEY, None)
                _operational_gap.clear(network)  # DC 07 S3: a gap never outlives its run (C25)
                use_rolling = _dispatched == "rolling"
                if (getattr(config, "solve_strategy", "full") == "rolling" and not use_sclopf
                        and config.multi_investment_periods):
                    phase(
                        "Rolling-horizon is incompatible with multi-investment "
                        "periods (PyPSA's optimize_with_rolling_horizon solves "
                        "each window independently without period weightings, "
                        "so capacity decisions don't coordinate across periods "
                        "and later periods shed load instead of expanding). "
                        "Falling back to full-horizon LP."
                    )
                    use_rolling = False
                if use_rolling:
                    H = max(1, int(getattr(config, "rolling_horizon", 168)))
                    O = max(0, int(getattr(config, "rolling_overlap", 24)))
                    if O >= H:
                        raise ValueError(
                            f"rolling_overlap ({O}) must be < rolling_horizon ({H})."
                        )
                    # DC-07 C20: the operational run carries the duration rows in across
                    # its windows (D must fit the first window); plain rolling refuses them.
                    if _operational.is_operational(config):
                        _dc_curtailment.check_window(network, H)
                    else:
                        _dc_curtailment.refuse_rolling()
                    phase(
                        f"Rolling-horizon solve: {len(network.snapshots)} snapshots "
                        f"in windows of {H} (overlap {O})"
                    )
                if not use_myopic:
                    # A myopic run leaves `_myopic_period_objectives` on the
                    # network, and nothing else clears it. Re-solving the SAME
                    # network full-horizon then left the stale marker in place,
                    # and every "did this run go myopic?" test downstream —
                    # `_compute_run_objective`, the Summary line,
                    # `/results/objective_decomposition` — keys off exactly that
                    # marker. Clear it so the marker means "THIS run was myopic".
                    network._myopic_period_objectives = []
                if use_myopic:
                    # Periods live on n.investment_periods (Snapshots →
                    # Multi-period promotion). cfg.investment_periods is an
                    # optional override and is typically empty.
                    try:
                        _periods_for_log = list(network.investment_periods)
                    except Exception:
                        _periods_for_log = list(config.investment_periods or [])
                    phase(
                        f"Myopic foresight: {len(_periods_for_log)} "
                        f"period(s) solved sequentially at full hourly detail."
                    )
                # Per-iteration capacity-freeze undos for the myopic driver.
                # Stacked on top of `restore_modelling` in the finally block so
                # the network goes back to its pre-solve state regardless of
                # which branch ran (myopic, rolling, sclopf, full).
                # Capacity-freeze undos from completed myopic periods. Pass
                # this list BY REFERENCE into `_run_myopic_foresight` so the
                # partial state is preserved if the user aborts mid-loop —
                # _run_myopic_foresight raises SolveAborted with the list
                # already populated, and the outer `finally` below walks it
                # in reverse to revert the freezes. Without by-reference
                # passing, the inner function's local list disappears with
                # the exception and the network keeps stale extendable=False
                # / p_nom=p_nom_opt rows from completed periods.
                myopic_undo: list = []
                # Re-normalise dynamic indexes AFTER `_apply_modelling_assumptions`.
                # The up-front pass at run_simulation's entry runs BEFORE the
                # modelling step, but step 4 (`set_investment_periods` cfg-only
                # flat→MultiIndex promotion) and step 7 (transient vintage
                # expansion via `n.add()`) can leave `_t` frames with a stale
                # shape / a dropped `.name='snapshot'`. Without this second pass
                # the full-horizon, SCLOPF, and rolling `n.optimize()` branches
                # below crash with cryptic `dim_0` / `'snapshot' is not a valid
                # dimension` errors. The myopic driver re-normalises per
                # iteration (so it's already covered); the call is idempotent
                # and cheap (shape + index comparison), so running it here for
                # every branch is the structural fix.
                fixed_idx = _normalise_dynamic_indexes(network, phase)
                if fixed_idx:
                    phase(
                        f"Normalised {fixed_idx} stale dynamic index/indexes "
                        "after modelling assumptions, pre-LP."
                    )
                # Phase 12f, the LAST gate before the LP. Step 4 of
                # `_apply_modelling_assumptions` promotes flat snapshots to a
                # MultiIndex, which is why the normalise above exists — and it
                # reindexes to NaN exactly as the earlier one does, so a frame
                # that was finite at the first two checkpoints can be
                # non-finite here.
                #
                # This one RAISES rather than returning. `restore_modelling` is
                # bound by now and the outer `finally` does NOT call it, so a
                # bare return would leave the network carrying the vintage
                # clones, the VOLL slack tier and recomputed capital costs that
                # this run added. `except Exception` below restores them.
                if config.mode == "lopf":
                    _nf = _check_nonfinite_bounds(network)
                    if _nf:
                        raise ValidationRefused(
                            "after modelling assumptions", _nf)
                # Last cooperative checkpoint before kicking off the LP. ARM the
                # abort watcher across the whole solve try-body (the long native
                # n.optimize() is what matters; post-solve diagnostics are also in
                # the window but harmless — see _AbortWatcher). A user abort now
                # injects KeyboardInterrupt into this thread, which lands at
                # linopy's HiGHS-run poll tick (≤0.1s) → h.cancelSolve() → clean
                # interrupt. Disarmed in the solve `finally` BEFORE the restore
                # walk, so injection never overlaps restore_modelling.
                # Read-only numerical-conditioning report (and a WARN +
                # recommended scale when the objective is ill-conditioned).
                # After modelling assumptions so VOLL slacks / vintage rows are
                # included; before the solve so the user sees it up front.
                _log_objective_conditioning(network, log_queue)
                if opening := _open_branches.opening_text(network, network.snapshots):
                    phase(opening)
                _check_stop(stop_event, phase, "before LP solve")
                _abort_watcher.arm()
                _heartbeat.begin("Optimising")
                # The year base plans the process units as a plain LP (`process_uc.relax_for_plan`);
                # put back before the check and, at the latest, in the finally below.
                _undo_plain = lambda: None  # noqa: E731
                _built_rings.forget(network)
                if (use_sclopf or (use_rolling and not _operational.is_operational(config))) and (
                        refused := _built_rings.refusal(network, config)):
                    raise ValueError(refused)
                # Fixed sizes are known before the solve: their lines have the impedances of those sizes in it.
                _undo_held = _built_rings.give(network, _built_rings.held_sizes(network))
                _real_plan = None  # how a plan with real starts was made (`real_starts.Plan`)
                try:
                    _undo_plain = _process_uc.relax_for_plan(network, config)
                    if use_myopic:
                        status, condition, _ = _run_myopic_foresight(
                            network, config, phase,
                            merged_solver_options=merged_solver_options,
                            extra_fn=extra_fn,
                            tmp_log=tmp_log,
                            stop_event=stop_event,
                            iteration_undo=myopic_undo,
                            uc_kwargs=proc_uc_kwargs,
                        )
                    elif use_sclopf:
                        # PyPSA's optimize_security_constrained has a bug
                        # in its branch_outages handling: anything that's a
                        # list-or-pd.Index gets wrapped with
                        # `pd.MultiIndex.from_product([("Line",), input])`,
                        # which destroys (component, name) tuples and
                        # incorrectly forces every entry to be a Line.
                        # Passing a plain Python tuple bypasses the elif
                        # entirely (tuple isn't list-or-Index), so the
                        # downstream `branches_i.intersection(...)` call
                        # gets the right (Line, name)/(Transformer, name)
                        # tuples and the LP includes both component
                        # classes in the contingency set.
                        status, condition = network.optimize.optimize_security_constrained(
                            branch_outages=tuple(outages),
                            multi_investment_periods=config.multi_investment_periods,
                            extra_functionality=extra_fn,
                            solver_name=config.solver_name,
                            log_fn=str(tmp_log),
                            **_process_uc.sclopf_model_kwargs(network, proc_uc_kwargs),
                            **merged_solver_options,
                        )
                        status, condition = _no_solution_is_a_failure(network, status, condition, phase)
                        status, condition = _a_broken_budget_is_a_failure(network, config, status, condition, phase)
                        _capture_extendable_p_nom_opt_to_frozen_store(network, phase)
                        _rescale_results_for_objective(network, log_queue=log_queue)
                        # PyPSA's SCLOPF leaves NaN in passive-branch _t
                        # outputs for snapshots outside the LP slice; patch
                        # them to 0 so /results/* and comparison views see
                        # consistent data. See `_patch_passive_branch_holes`
                        # docstring for the failure mode this works around.
                        _patch_passive_branch_holes(network, phase)
                    elif use_rolling and _operational.is_operational(config):
                        # DC 07: dispatch the frozen design window by window, each
                        # window's status checked (services/solver/operational.py).
                        _operational.refuse_sizeable(network)
                        with _operational.non_cyclic(network) as _cyclic_off:
                            if _cyclic_off:
                                phase(f"Operational run: cyclic state of charge is off for "
                                      f"{len(_cyclic_off)} storage(s); window 1 starts from "
                                      "the configured initial state "
                                      "[operational_cyclic_off].")
                            try:
                                _windows = _operational.run_windows(
                                    network, horizon=H, overlap=O,
                                    solver_name=config.solver_name,
                                    transmission_losses=bool(config.transmission_losses),
                                    extra_functionality=extra_fn,
                                    **proc_uc_kwargs,
                                    **merged_solver_options,
                                )
                                _failed = None
                            except _operational.OperationalWindowFailed as _wexc:
                                _windows, _failed = None, _wexc
                        _capture_extendable_p_nom_opt_to_frozen_store(network, phase)
                        _rescale_results_for_objective(network, log_queue=log_queue, windowed=True)
                        if _failed is not None:
                            phase(f"{_failed} [{_failed.kind}]")
                            status = _failed.window["status"]
                            condition = (f"{_failed.kind}: window "
                                         f"{_failed.window['index'] + 1}: "
                                         f"{_failed.window['condition']}")
                            network.meta.pop(_operational.META_KEY, None)
                        else:
                            _operational_report = _operational.report(
                                network, config, horizon=H, overlap=O,
                                window_records=_windows, cyclic_off=_cyclic_off)
                            network.meta[_operational.META_KEY] = _operational_report
                            phase(f"Operational run: {len(_windows)} window(s) solved; "
                                  f"stitched opex {_operational_report['opex']:.6g}.")
                            status, condition = "ok", "optimal"
                    elif use_rolling:
                        # PyPSA's rolling-horizon returns the network itself
                        # (not a (status, condition) tuple) and, on a non-ok
                        # window, only LOGS a warning and CONTINUES — it does NOT
                        # raise. So a clean return does NOT mean every window
                        # solved. Previously this hardcoded status="ok"/"optimal"
                        # unconditionally, masking an infeasible window as a
                        # successful run. Attach a handler that captures each
                        # failed window's (status, condition) for the duration of
                        # the call, then surface a real failure if ANY window
                        # failed.
                        _roll_catcher = _RollingWindowFailureCatcher()
                        _roll_logger = logging.getLogger("pypsa.optimization.abstract")
                        _roll_logger.addHandler(_roll_catcher)
                        try:
                            with _operational.keep_initial_state(network):
                                network.optimize.optimize_with_rolling_horizon(
                                    horizon=H,
                                    overlap=O,
                                    solver_name=config.solver_name,
                                    transmission_losses=bool(config.transmission_losses),
                                    extra_functionality=extra_fn,
                                    **proc_uc_kwargs,
                                    **merged_solver_options,
                                )
                        finally:
                            _roll_logger.removeHandler(_roll_catcher)
                        _capture_extendable_p_nom_opt_to_frozen_store(network, phase)
                        _rescale_results_for_objective(network, log_queue=log_queue, windowed=True)
                        if _roll_catcher.failures:
                            _fst, _fcond = _roll_catcher.failures[0]
                            phase(
                                f"Rolling-horizon: {len(_roll_catcher.failures)} "
                                f"window(s) failed to solve (first: {_fst}/{_fcond}). "
                                "The dispatch is incomplete — treating the run as "
                                "failed."
                            )
                            status, condition = _fst, _fcond
                        else:
                            status, condition = "ok", "optimal"
                    else:
                        # Linearised unit commitment for the island's fixed
                        # gensets (campus island I2c): the plain solve only,
                        # committed for this solve and restored after it.
                        # The process units' keyword composes with it: both
                        # only set linearized_unit_commitment=True, passed once.
                        def _optimize(uc_kwargs, options) -> tuple[str, str]:
                            _check_stop(stop_event, phase, "before the next solve")
                            ensure_link_port_frames(network)
                            return network.optimize(
                                solver_name=config.solver_name,
                                transmission_losses=bool(config.transmission_losses),
                                multi_investment_periods=config.multi_investment_periods,
                                extra_functionality=extra_fn,
                                log_fn=str(tmp_log),
                                solver_options=options,
                                # Surface ALL constraint duals (not just the
                                # placeholder set). Without this, line / transformer
                                # capacity duals (mu_upper / mu_lower) are computed
                                # but discarded — the /results/line_duals endpoint
                                # then has nothing to report. ~negligible solver
                                # cost; just extra DataFrame writes after the solve.
                                assign_all_duals=True,
                                **uc_kwargs,
                            )

                        def _size(solve) -> tuple[str, str]:
                            """One solve, or where lines are sized in a ring as many as their impedances need."""
                            def _solve_once() -> tuple[str, str]:
                                got = _no_solution_is_a_failure(network, *solve(), phase)
                                got = _a_broken_budget_is_a_failure(network, config, *got, phase)
                                # Reverse user_objective_scale on n.objective + LP duals
                                # so the post-solve diagnostics below (and every
                                # downstream /results/* consumer) see user-facing
                                # € values regardless of the scaling factor used.
                                _rescale_results_for_objective(network, log_queue=log_queue)
                                return got

                            return _built_rings.size(
                                network, network.snapshots, _solve_once, phase,
                                rounding=_built_rings.rounding(network, config, merged_solver_options))

                        if _uc_mode == "binary":
                            # Process units with real starts and stops (E1-30, part 2):
                            # the plan, its prices and the fallback.
                            _in_ring = bool(_built_rings.candidates(network, network.snapshots))

                            def _attempt(process_kwargs, options):
                                with full_solve_uc(network, config, process_kwargs, phase) as uc_kwargs:
                                    got = _optimize(uc_kwargs, options)
                                    # Here, where an island's gensets are still marked as switched on and off and a
                                    # relaxed process unit as always on. A plan with real starts is checked at the end.
                                    if uc_kwargs or _process_uc.planning_uc_mode(network, config) != "binary":
                                        got = _ramp_limits.broken_is_a_failure(network, *got, phase)
                                    return *got, uc_kwargs

                            _held = bool(getattr(config, "island_constraints", False))
                            # Where solves are compared by cost (lines sized in a ring) or run again without the held
                            # reserves, none of them may fall back by itself: a plan without real starts looks
                            # cheaper, and it would come before anybody looked for real starts without the reserves.
                            _real_only = (
                                _real_starts.searches_for_real_starts_only(network, config)
                                if _in_ring or _held else None)

                            def _options_now() -> dict:
                                # Several plans are solved: each solve gets what the run has left, not the limit
                                # that was right before the first.
                                if not (_in_ring or _held):
                                    return merged_solver_options
                                return _process_uc.options_for_next_trial(network, config, merged_solver_options)

                            def _plan(cfg) -> tuple[str, str]:
                                nonlocal _real_plan
                                _real_plan = _real_starts.solve_plan_of(
                                    network, cfg, _attempt, options=_options_now(), phase=phase)
                                # The search in a ring takes "optimal" as proven to the solver's own gap.
                                if _in_ring and _real_plan.status == "ok" and _real_plan.why:
                                    return "ok", "time_limit"
                                return _real_plan.status, _real_plan.condition

                            def _relaxed_plan(why) -> tuple[str, str]:
                                nonlocal _real_plan
                                _real_plan = _real_starts.relaxed_plan_of(
                                    network, config, _attempt, options=_options_now(), why=why)
                                return _real_plan.status, _real_plan.condition

                            def _checked(got) -> tuple[str, str]:
                                if _real_plan.relaxed:
                                    return got
                                return _ramp_limits.broken_is_a_failure(network, *got, phase)

                            def _held_or_not(solve) -> tuple[str, str]:
                                # With the reserves, and without them where they can be why no plan was found.
                                return _held_reserves.solve(network, config, solve, phase) if _held else solve()

                            _no_plan: list = [None]  # why the last search with real starts only found none

                            def _real_search() -> tuple[str, str]:
                                *got, _no_plan[0] = _real_starts.first_search(
                                    _size, functools.partial(_plan, _real_only),
                                    lambda: _real_plan.why if _real_plan is not None else None)
                                return (got[0], got[1]) if _no_plan[0] is not None else _checked((got[0], got[1]))

                            if _real_only is None:
                                status, condition = _held_or_not(
                                    lambda: _checked(_size(functools.partial(_plan, config))))
                            else:
                                status, condition = _held_or_not(_real_search)
                                if _no_plan[0] is not None and status != "aborted":
                                    # Only now, as a whole, without real starts.
                                    phase(
                                        ("Process units: no size of the lines in the ring has a plan with real starts "
                                         if _in_ring else "Process units: no plan with real starts was found ")
                                        + f"({_no_plan[0]}); "
                                        + ("searching" if _in_ring else "solving") + " once more without them")
                                    status, condition = _held_or_not(
                                        lambda: _size(functools.partial(_relaxed_plan, _no_plan[0])))
                            plan_uc_kwargs, _uc_mode = _real_plan.uc_kwargs, _real_plan.mode
                            _plain = _uc_mode == "plain"
                        else:
                            with full_solve_uc(network, config, proc_uc_kwargs, phase) as plan_uc_kwargs:
                                def _sized() -> tuple[str, str]:
                                    return _size(lambda: _optimize(plan_uc_kwargs, merged_solver_options))

                                def _solve_plan() -> tuple[str, str]:
                                    # Here, where an island's gensets are still marked as switched on and off.
                                    return _ramp_limits.broken_is_a_failure(network, *_sized(), phase)

                                if getattr(config, "island_constraints", False):
                                    status, condition = _held_reserves.solve(network, config, _solve_plan, phase)
                                else:
                                    # Not through ``_solve_plan``: each step more makes the traceback of a failed solve
                                    # longer, and the assistant gets a log over its limit only in part.
                                    status, condition = _sized()
                                    status, condition = _ramp_limits.broken_is_a_failure(network, status, condition, phase)
                        if status in ("ok", "optimal"):
                            captured[_assumptions.RESULTS_WRITTEN] = True
                            _inactive_parts.zero_inactive_results(network)  # before anything below reads them
                        _capture_extendable_p_nom_opt_to_frozen_store(network, phase)
                        # Same post-solve diagnostics the myopic path emits,
                        # so full-horizon LPs are equally inspectable. Passes
                        # `current_period="ALL"` since the LP solved every
                        # period jointly — there's no single iteration period.
                        if status in ("ok", "optimal"):
                            try:
                                _emit_core_post_solve_diagnostics(network, network.snapshots, "ALL", phase)
                                _log_cost_decomposition_post_solve(network, config, network.snapshots, "ALL", phase)
                                _log_global_constraint_shadow_prices(network, log_queue)
                            except Exception as exc:
                                phase(f"Post-solve diagnostic failed: {exc}")
                    if use_myopic or use_rolling:
                        status, condition = _ramp_limits.broken_is_a_failure(network, status, condition, phase)
                    if status in ("ok", "optimal"):
                        captured[_assumptions.RESULTS_WRITTEN] = True
                        _inactive_parts.zero_inactive_results(network)
                    # The mandatory binary operational check after a
                    # linearised (or year-base plain) plan with committable process units (design
                    # §2.3). On copies, before the restore so the solve-time
                    # transforms are on them; it never fails the run.
                    _proc_check = None
                    _undo_held()
                    _undo_plain()     # the units' commitment back before the check copies them
                    if (status in ("ok", "optimal") and config.mode == "lopf"
                            and (plan_uc_kwargs.get("linearized_unit_commitment") or _plain)
                            and len(_process_uc.process_committable(network))
                            and not getattr(network, "_ic_operational", False)):
                        if uc_check:
                            _proc_check = _run_process_uc_check(
                                network,
                                dataclasses.replace(config, process_uc=_process_uc.RELAXED)
                                if _real_plan is not None and _real_plan.relaxed else config,
                                merged_solver_options, phase)
                        else:
                            # Never None: that says "nothing to check".
                            _proc_check = _process_uc.unverified_payload(
                                network, _process_uc.NOT_RUN, time.monotonic())
                            phase(_proc_check["message"])
                    _emit_state(last_process_uc_check=_proc_check)
                finally:
                    # DISARM the abort watcher FIRST — the solve window is over.
                    # From here on the restore walk + modelling-assumption unwind
                    # MUST complete; an injected KeyboardInterrupt mid-restore
                    # would leave vintage rows / slacks on the network. After
                    # disarm, a pending abort is honoured cooperatively (the
                    # KeyboardInterrupt that already landed propagates as normal;
                    # any further abort signal is a no-op here).
                    _abort_watcher.disarm()
                    # DC 22: stamp the SCUC solve time; report the runtime.
                    _scuc_rec = _scuc.finish(network)
                    # DC 20: the built fleet's actual trip and the margin left after it.
                    # Only of a plan: a run in parts that failed has an objective too, of its last good part (E1-62).
                    if status in ("ok", "optimal") and getattr(network, "objective", None) is not None:
                        _firm_power.finish(network)
                        _battery_wear.finish(network)
                        # DC 26: the per-mode cost split, expected shortfall and scope, kept with the run.
                        # Inside the finally: a failure here is reported, never hides the solve's own error
                        # or skips the restores below.
                        try:
                            _contingency.finish(network)
                        except Exception as _cexc:
                            phase(f"Contingency co-optimisation result not stored: {_cexc}")
                    if _scuc_rec is not None:
                        phase(f"SCUC runtime: {len(_scuc_rec['builds'])} build(s), "
                              f"{_scuc_rec['build_s']:.2f} s building rows, "
                              f"{_scuc_rec['solve_s']:.2f} s solving.")
                    try:
                        _undo_held()
                        _undo_plain()
                    except Exception as exc:
                        phase(f"Restoring the process units' commitment failed: {exc}")
                    _heartbeat.end()  # silence pings before the restore walk
                    # Reverse myopic capacity-freezes first (innermost layer),
                    # then unwind the modelling-assumption transforms. Each
                    # entry is ("col", attr, col, idx, original) matching the
                    # convention `_apply_modelling_assumptions` uses, so we
                    # can share the walk implementation. Errors here are
                    # swallowed per-entry so one bad row doesn't strand the
                    # rest of the network in a half-restored state.
                    for action in reversed(myopic_undo):
                        try:
                            if action[0] == "col":
                                _, attr_name, col, idx, original = action
                                df = getattr(network, attr_name, None)
                                if df is None:
                                    continue
                                valid = [i for i in idx if i in df.index]
                                if valid:
                                    df.loc[valid, col] = original.loc[valid]
                            elif action[0] == "call":
                                action[1]()
                        except Exception as exc:
                            phase(f"Myopic restore: skipped one entry ({exc})")
                    restore_modelling()
                    put_back(network, typed)  # before anything below records what this solve ran on
                    release_inputs()  # restored: the live inputs are the solve's inputs again
                # Every LOPF path (full incl. the island's linearised UC,
                # SCLOPF, rolling, myopic) passed `merged_solver_options` and
                # `plan_uc_kwargs`; `harness/solve_validity` reads this record.
                _applied = _applied_record(
                    config.solver_name, merged_solver_options, plan_uc_kwargs, _uc_mode, _real_plan)
                if (status in ("ok", "optimal") and config.multi_investment_periods
                        and (_outside := outside_limits(network))):
                    # E1-22: a plan that built past its limits per period is no result.
                    phase(f"ERROR: sizes outside their limits per period: {'; '.join(_outside)}")
                    status, condition = "error", f"limits_per_period_broken: {'; '.join(_outside)}"
                # Persist the commercial price frame only for a solve that
                # produced a dispatch (re-review #5: no rows mixing one run's
                # prices with another run's dispatch).
                if status in ("ok", "optimal"):
                    from services.project_context import cleared_result_state
                    _writes.unpublish = lambda: _emit_state(**cleared_result_state())
                    # AS-12: the PCS/STATCOM sizes live only in n.model; keep them on the network.
                    # Rolling and myopic rebuild the rows per LP; keep the largest size over them (AS-14).
                    for _warning in _persist_pcs_statcom(
                            network, basis=_PQ_MAX_BASIS if (use_rolling or use_myopic) else _PQ_HORIZON_BASIS):
                        phase(f"[PQ] WARN: {_warning}")
                    _persist_reserves(network)  # DC 06: the committed reserve MW
                    # A sizing solve records its sizes: the fixed-size run's
                    # "capacity_run" source (F1). Never an operational one.
                    if (getattr(config, "fixed_sizes", "off") == "off"
                            and not getattr(network, "_ic_operational", False)):
                        _fixed_sizes.record_sizing(network, _revision_or_none(network))
                    # The edit counter this solve read: grid readiness says when a solved size is older than an edit.
                    network._solved_network_revision = _revision_or_none(network)
                    _ic_conn.commit()
                    # The DSR dispatch record (IC P2 WP2.2-0): committed, or
                    # cleared, only after a successful non-operational solve.
                    from services.commercial.settlement_inputs import commit_dsr
                    commit_dsr(network, captured.get("dsr_t"), captured.get("dsr_total_mwh"))
                    # DC-07 S2: the curtailed energy, apart from unserved energy.
                    _dc_curtailment.commit(network, captured)
                    # Template-e2e 18: the basis this solve was priced on, stamped only now it succeeded.
                    # So is its CO2 price, which the cost of a kept dispatch is read with (E1-05).
                    from services.co2_override import record_price
                    _assumptions.commit_solve_basis(network, captured)
                    record_price(network, config)
                    # Published only after a successful solve, like the commit
                    # (WP1.5a review #6); None after a plain successful solve.
                    _emit_state(last_commercial_terms=(
                        {**_ic_conn.facts,
                         "demand_peaks": network.meta.get(_IC_META_DEMAND),
                         "group": network.meta.get(_IC_META_GROUP)}
                        if _ic_conn.facts.get("poc_link") else None))
                # Adequacy report — emitted whenever a target was enforced
                # AND the solve actually produced a dispatch, INCLUDING the
                # nothing-shed case (achieved 0, binding=voll).
                #
                # The status guard is load-bearing, not defensive. Without it
                # an INFEASIBLE solve still built a report, and every number
                # in it read as the best possible outcome: achieved ENS 0.0,
                # shed hours 0.0, every zone at 0, target met — because there
                # is no dispatch to measure, not because nothing was shed. The
                # cost field carried over from the previous feasible solve, so
                # the report was even internally consistent. A user who set an
                # ambitious target and got an unsolvable LP would read
                # "reliability target met" off a plan that does not exist,
                # which is the exact inversion of the truth.
                #
                # 204 (no report) is the same convention /results/lost_load
                # already used after a failed solve — the two surfaces
                # disagreed, and lost_load was the one that was right.
                _ens_targets = getattr(network, "_ens_cap_targets", None)
                # The reserve-margin stash follows `_ens_cap_targets`'s
                # lifecycle exactly: it is SOLVE-TIME truth (the peaks were
                # measured against the load-scaling transforms, which restore
                # has since reverted), so it must never outlive the solve that
                # produced it — otherwise the next run's report would be built
                # against this run's targets.
                #
                # It is read and deleted HERE, before the report, and kept in a
                # local: `_diagnose_infeasibility` runs after this block and
                # needs it, and the report fires when EITHER standard was
                # enforced.
                _margin_targets = getattr(network, "_reserve_margin_targets", None)
                try:
                    delattr(network, "_reserve_margin_targets")
                except AttributeError:
                    pass
                # Published only on a solve that produced a dispatch — the
                # identical guard the ENS cap carries below, for the identical
                # reason: with no plan to measure, a margin block would report
                # the previous solve's firm capacity as this one's.
                # UX overhaul S2b: the settings this solve actually used, so
                # /results/{lost_load,adequacy,reserve_margin} can tell "solved
                # without this standard" from "not solved" — and answer from
                # the solve, never from the Solver Settings draft (which the
                # user may have edited since). None after a failed solve, for
                # the same reason the stashes below are: no dispatch to judge.
                _emit_state(last_solve_settings=({
                    "voll_eur_per_mwh": float(getattr(config, "voll", 0.0) or 0.0),
                    "ens_target_applied": bool(_ens_targets),
                    "ens_cap_permyriad": getattr(config, "ens_cap_permyriad", None),
                    "reserve_margin_applied": bool(_margin_targets),
                    "reserve_margin": (
                        max(_rm.values()) if isinstance(_rm := getattr(config, "reserve_margin", None), dict)
                        else _rm),
                    # Only when on: an off solve's settings stay byte-identical (01a R1).
                    **({"min_renewable_fraction": _rf_target}
                       if (_rf_target := _rf_target_of(config)) is not None else {}),
                    **({"min_cfe_share": _cfe_target}
                       if (_cfe_target := _cfe.target_of(config)) is not None else {}),
                    **({k: getattr(config, k, None) for k in _OR_SHARES}
                       if _or_shares_of(config) is not None else {}),
                    # The reserve products (chain 23): a set one only, so a default solve's settings stay as they were.
                    **({k: v for k in _OR_PRODUCT_FIELDS if (v := getattr(config, k, None)) is not None}
                       if _or_shares_of(config) is not None else {}),
                    # SCUC reads the spinning duration with the reserve off too: a set one is recorded then as well.
                    **({"reserve_spinning_duration_min": _v}
                       if _or_shares_of(config) is None and _scuc.enabled(config)
                       and (_v := getattr(config, "reserve_spinning_duration_min", None)) is not None else {}),
                    # assistant-assurance 17: an integer (MIP) solve's bus
                    # prices are 0.0, not prices. Judged here, with the config
                    # this solve used; only when on, like the keys above.
                    **({"price_limit": _price_limit}
                       if not (_real_plan is not None and _real_plan.priced)
                       and (_price_limit := _mip_price_limit(network, config)) else {}),
                } if status in ("ok", "optimal") else None))
                _margin_payload = None
                if not _margin_targets:
                    # 12c-0 shipped-code review, finding 3: the HTTP route
                    # clears `last_reserve_margin` at solve START, but the
                    # loops call this function directly, so a margin-less
                    # solve here left the PREVIOUS solve's payload on
                    # `/results/reserve_margin` — a stale standard the plan
                    # the loop built never met. Cleared from the one place
                    # every solve passes through.
                    _emit_state(last_reserve_margin=None)
                if _margin_targets and status in ("ok", "optimal"):
                    try:
                        from services.adequacy.report import (
                            reserve_margin_payload,
                        )
                        _margin_payload = reserve_margin_payload(
                            network, _margin_targets,
                            partial=getattr(config, "solve_strategy", "full") == "myopic")
                        # Emitted into solver state like `last_lost_load`, so
                        # /results/reserve_margin serves the PERSISTED stash
                        # rather than recomputing peaks from restored loads.
                        _emit_state(last_reserve_margin=_margin_payload)
                        phase(
                            "Reserve margin: firm-capacity result captured for "
                            f"{len(_margin_payload.get('by_period') or [])} "
                            "period(s)."
                        )
                    except Exception as exc:
                        phase(f"Reserve-margin result skipped: {exc}")
                if _ens_targets and status not in ("ok", "optimal"):
                    phase(
                        f"Adequacy report skipped: solve was {condition!r} — a "
                        "target cannot be evaluated against a dispatch that "
                        "does not exist."
                    )
                    try:
                        delattr(network, "_ens_cap_targets")
                    except AttributeError:
                        pass
                    _ens_targets = None
                # EITHER standard, not just the energy cap: a margin-only run
                # used to produce no report at all, leaving the margin
                # invisible exactly when it was the only standard in force.
                if _ens_targets or _margin_payload:
                    try:
                        from services.adequacy.report import (
                            build_adequacy_report,
                        )
                        _emit_state(adequacy_report=build_adequacy_report(
                            network, config, _ens_targets or {}, captured,
                            margin_payload=_margin_payload, status=status))
                        phase("Adequacy report built (target evaluation).")
                    except Exception as exc:
                        phase(f"Adequacy report skipped: {exc}")
                    finally:
                        try:
                            delattr(network, "_ens_cap_targets")
                        except AttributeError:
                            pass
                # Save captured lost-load (if any) into the simulation state
                # so the /results/lost_load endpoint can serve it.
                # The lost-production capture (grid-to-process ticket 08) rides in the
                # same record (`captured["lost_production"]`): saved, reloaded and
                # handed to every reader with it.
                if status in ("ok", "optimal") and (
                        captured.get("lost_load_t") is not None or captured.get("lost_production")):
                    try:
                        # Keyed to the network as restored, so a later edit reads it stale.
                        _lost_production.stamp(network, captured)
                        _emit_state(last_lost_load=captured)
                        phase(
                            f"Lost load captured: {captured.get('lost_load_total_mwh', 0):.1f} MWh "
                            f"(cost {captured.get('lost_load_cost_eur', 0):,.0f} EUR)"
                        )
                    except Exception:
                        pass
            elif config.mode == "pf":
                phase("Solving non-linear AC power flow (Newton–Raphson)...")
                from services.solver import pf_parts, pf_reactive
                from services.solver.pf_seed import run_pf as _run_pf
                _writes.note()
                kept_limits = pf_reactive.nothing_kept()
                pf_parts.solve(network, lambda m: _run_pf(m, phase, kept=kept_limits))
                pf_reactive.say(kept_limits, phase)
                _held_reserves.flow_solved(network)
                status, condition = "ok", "ok"
            solve_secs = time.time() - t_solve
            phase(
                f"Solve complete (status={status}, condition={condition}, {solve_secs:.2f} s)"
            )

            # Explainability: on a CONFIRMED-infeasible solve, point at the likely
            # structural cause (HiGHS exposes no exact IIS). Read-only, runs only
            # when infeasible — so the hints are safe pointers, never a false
            # block. Gurobi additionally gets its native infeasibility report.
            if status not in ("ok", "optimal") and "infeasible" in str(condition).lower():
                try:
                    _diagnose_infeasibility(
                        network, config, log_queue,
                        margin_targets=_margin_targets)
                except Exception as _dexc:
                    phase(f"Infeasibility diagnosis skipped: {_dexc}")
                from services.solver.diagnostics import add_constraint_hint
                for _cause in _stop_causes:
                    phase(f"[PLANNED STOP] {_cause}")
                    add_constraint_hint("planned_stop", _cause, "maintenance")

            # CO2 limit goal (DC review 02): its caps and duals, and after a
            # confirmed-infeasible solve its typed refusal with the least
            # emissions reachable (one extra LP). None when the goal is off.
            _co2 = captured.get("co2_cap")
            _co2_lhs = _co2_cap.take_lhs(network)
            # Confirmed infeasible only: "infeasible_or_unbounded" is not.
            if _co2 is not None and str(condition).lower() == "infeasible":
                phase("CO₂ limit: the solve is infeasible. One extra LP finds the "
                      "least emissions reachable without the limit.")
                _co2 = dict(_co2, refusal=_co2_cap.unreachable(
                    network, _co2, _co2_lhs, config.solver_name,
                    getattr(config, "solver_options", None) or {}))
                phase(_co2["refusal"]["message"])
            _emit_state(last_co2_cap=_co2)

            if status not in ("ok", "optimal"):
                _writes.put_back()  # after the diagnosis, before anything reads the network as a result

            # Post-process — PyPSA already populates the result DataFrames in
            # place during n.optimize() / n.pf(). We don't need to
            # store anything, but emit a one-line summary so the user sees what
            # got produced and can deep-link into the Results panel.
            phase("Storing results...")
            try:
                summary_bits = []
                if hasattr(network, "generators_t") and not network.generators_t.p.empty:
                    summary_bits.append(f"generators_t.p: {network.generators_t.p.shape}")
                if hasattr(network, "storage_units_t") and not network.storage_units_t.state_of_charge.empty:
                    summary_bits.append(f"storage SoC: {network.storage_units_t.state_of_charge.shape}")
                if hasattr(network, "lines_t") and not network.lines_t.p0.empty:
                    summary_bits.append(f"lines_t.p0: {network.lines_t.p0.shape}")
                if hasattr(network, "buses_t") and not network.buses_t.marginal_price.empty:
                    summary_bits.append(f"prices: {network.buses_t.marginal_price.shape}")
                if summary_bits:
                    phase("Stored: " + ", ".join(summary_bits))
            except Exception as exc:
                # Don't fail the run on a logging hiccup
                log_queue.put(f"[PHASE] Result-summary logging failed: {exc}")

            # PyPSA convention: total system cost = n.objective +
            # n.objective_constant. n.objective is the solver's variable-only
            # value; the constant carries existing-capacity CAPEX (PyPSA's
            # contribution) AND our curtailment wrapper's non-extendable
            # capacity offset (so the LP merit-order subsidy is balanced in
            # the reported total). Showing just `n.objective` looks negative
            # when those constants are large.
            #
            # MYOPIC EXCEPTION: `network.objective` here is the LAST iteration's
            # LP only — every earlier period's contribution is gone from this
            # lens, so this line used to report ~-75% of the true horizon cost
            # while the status bar showed a different wrong number and the
            # Economics tab showed the right one. Report the same statistics-
            # based horizon total the status bar and Economics use, and label it
            # so the per-period LP value is still identifiable in the log.
            obj = float(network.objective) if getattr(network, "objective", None) is not None else None
            obj_const = float(getattr(network, "_objective_constant", 0.0) or 0.0)
            wall = time.time() - t_start
            _myopic_ran = bool(getattr(network, "_myopic_period_objectives", None))
            if _myopic_ran:
                from services.cost_totals import horizon_system_cost
                _horizon = horizon_system_cost(network, config)
                if _horizon is not None:
                    obj_str = (
                        f"€{_horizon:,.2f} (myopic horizon total; "
                        f"final-period LP={obj:,.2f})" if obj is not None
                        else f"€{_horizon:,.2f} (myopic horizon total)"
                    )
                else:
                    obj_str = "n/a"
            elif obj is not None:
                total = obj + obj_const
                obj_str = (
                    f"€{total:,.2f} (solver={obj:,.2f} + constant={obj_const:,.2f})"
                )
            else:
                obj_str = "n/a"
            phase(f"Summary — objective={obj_str}, wall_time={wall:.2f} s")

            # Honour abort BEFORE kicking off Stage 2 — the LP has finished
            # by now; if the user clicked Abort while Stage 1 was running,
            # don't auto-chain another expensive non-linear PF.
            _check_stop(stop_event, phase, "after LP, before AC PF auto-chain")
            # Stage 2: auto-chain AC PF if the user opted in. Runs only on LOPF
            # mode and only when the LP stage succeeded — otherwise there's no
            # dispatch to fix. Failures here don't roll back Stage 1 results;
            # the AC PF outcome lives in _state alongside the LP results, and
            # the frontend's result-source toggle decides which to render.
            if (config.run_ac_pf_after_lopf
                    and config.mode == "lopf"
                    and status in ("ok", "optimal")):
                try:
                    # Lazy import: ac_pf_service imports SolverConfig /
                    # _normalise_dynamic_indexes / _DISPATCH_FIX_ACCESSORS back
                    # from this module at module level, so importing it here (not
                    # at top level) is what keeps the dependency acyclic.
                    from services.ac_pf_service import run_ac_pf_stage
                    # SP-1: the stage fixes dispatch into `p_set` and sets
                    # controls in place, after the LOPF's hold was released;
                    # unlocked readers hash the inputs from before it.
                    from services.workflow_tools import hold_solve_inputs
                    release_ac_pf = hold_solve_inputs(network, lock)
                    try:
                        ac_pf_out = run_ac_pf_stage(network, config, log_queue, controls)
                    finally:
                        release_ac_pf()
                    try:
                        # Atomic update — the status-poll endpoint reads
                        # `ac_pf_results` + `ac_pf_convergence` together and
                        # a bare `.update(dict)` between two reads can show
                        # `available=True` with a half-populated convergence
                        # list. The injected `state_update` holds `_state_lock`
                        # for the full multi-key apply so the poll sees all-or-none.
                        _emit_state(**ac_pf_out)
                    except Exception:
                        pass
                    # Flip `condition` so /api/simulation/status reflects that
                    # AC PF also ran (otherwise it shows the LP's "optimal"
                    # and there's no way to tell from the status card alone
                    # that Stage 2 followed). Mirrors the standalone trigger
                    # in routers/simulation.py which uses the same string.
                    condition = "lopf+ac_pf_ok"
                except Exception as exc:
                    # Push the full traceback so the user can diagnose a
                    # PF failure (singular-matrix slack, bad bus voltage,
                    # stale `_t` MultiIndex producing `dim_0` / `cannot
                    # include dtype 'M' in a buffer`, etc.). Without
                    # this, the inner `except` swallowed the frame info
                    # and a cryptic xarray/linopy/pandas error surfaced
                    # with no path forward — same diagnostic black hole
                    # CLAUDE.md flags for the outer LP `except` branch.
                    import traceback as _tb
                    tb_str = _tb.format_exc()
                    phase(f"Stage 2: AC PF failed — {exc}")
                    log_queue.put(f"ERROR: Stage 2 AC PF: {exc}")
                    for line in tb_str.rstrip().split("\n"):
                        log_queue.put(f"TRACEBACK: {line}")
                    from services.run_grid_pf import flow_error
                    condition = f"{condition}; ac_pf_failed: {flow_error(exc)}"
            if status in ("ok", "optimal"):
                _writes.complete()
                # Persist input provenance with results under the SAME solve
                # lock. Axis alignment alone cannot detect parameter edits.
                try:
                    from services.solver import cut_origin
                    from services.workflow_tools import _record_solve_inputs
                    _record_solve_inputs(network, config)
                    _seal_applied(network, _applied)
                    # The network as solved, so a later value edit still serves this run's figures (pg 14).
                    solve_snapshot.take(network, config, state_update)
                except Exception as exc:
                    network.meta.pop("assistant_solve_input_fingerprint", None)
                    network.meta.pop("assistant_solve_exact_input_fingerprint", None)
                    network.meta.pop(cut_origin.META_KEY, None)
                    network.meta.pop(cut_origin.HOURS_KEY, None)
                    _seal_applied(network, None)
                    phase(f"Result input provenance unavailable: {type(exc).__name__}")
    except KeyboardInterrupt:
        # The abort watcher injected this to cancel the native HiGHS solve mid-
        # iteration (linopy caught it → h.cancelSolve() → PyPSA returned, then
        # it re-propagated here). Translate to the SAME clean-abort path as a
        # cooperative `_check_stop`: revert modelling transforms, status=aborted.
        # The solve `finally` already disarmed the watcher and ran the inner
        # restore, but call the once-guarded restore_modelling again defensively
        # (idempotent) in case the interrupt landed before the inner finally.
        if restore_modelling is not None:
            try:
                restore_modelling()
            except Exception as _rexc:
                log_queue.put(f"[PHASE] WARN: modelling restore after abort failed: {_rexc}")
        log_queue.put("[PHASE] Aborted by user (solver interrupted mid-iteration). "
                      "Modelling assumptions reverted.")
        status, condition = "aborted", "user_aborted:native_solve"
    except SolveAborted as exc:
        # Clean user-requested abort. Revert the modelling transforms here too:
        # if the abort fired at the pre-LP checkpoint (before the solve
        # try/finally was entered) the inner finally never ran, so call the
        # once-guarded restore to guarantee the network is back to its pre-LP
        # state before any autosave can persist vintage rows / VOLL slacks /
        # rebased build-years. Idempotent — a no-op if the inner finally
        # already restored. Don't dump a traceback — abort is intentional.
        if restore_modelling is not None:
            try:
                restore_modelling()
            except Exception as _rexc:
                log_queue.put(f"[PHASE] WARN: modelling restore after abort failed: {_rexc}")
        log_queue.put(f"[PHASE] Aborted by user at: {exc}. Modelling assumptions reverted.")
        status, condition = "aborted", f"user_aborted:{exc}"
    except IslandRefusal as exc:
        # A refusal, not a crash (campus island I2a): the rows cannot be
        # built as configured. Nothing was applied yet, but restore anyway.
        if restore_modelling is not None:
            try:
                restore_modelling()
            except Exception as _rexc:
                log_queue.put(f"[PHASE] WARN: modelling restore after refusal failed: {_rexc}")
        log_queue.put(f"[PHASE] Refused: {exc}")
        status, condition = "error", f"island_refused: {exc}"
    except _process_uc.LinearisedModularRefusal as exc:
        # A refusal, not a crash (DC study chain 02, GK A N2 on #2310): linearised UC
        # with a modular committable unit, refused before the LP is built.
        if restore_modelling is not None:
            try:
                restore_modelling()
            except Exception as _rexc:
                log_queue.put(f"[PHASE] WARN: modelling restore after refusal failed: {_rexc}")
        log_queue.put(f"[PHASE] Refused: {exc}")
        status, condition = "error", f"linearised_modular_refused: {exc}"
    except _contingency.ContingencyDispatchError as exc:
        # A refusal, not a crash (DC 26): the contingency scenarios cannot be co-optimised as configured;
        # the text names the scenario and field (GK A (63) D5).
        if restore_modelling is not None:
            try:
                restore_modelling()
            except Exception as _rexc:
                log_queue.put(f"[PHASE] WARN: modelling restore after refusal failed: {_rexc}")
        log_queue.put(f"[PHASE] Refused: {exc}")
        status, condition = "error", f"contingency_refused: {exc}"
    except _dc_curtailment.DcCurtailmentRefused as exc:
        # A refusal, not a crash (DC 07 S2): the curtailable load cannot be modelled as asked.
        if restore_modelling is not None:
            try:
                restore_modelling()
            except Exception as _rexc:
                log_queue.put(f"[PHASE] WARN: modelling restore after refusal failed: {_rexc}")
        log_queue.put(f"[PHASE] Refused: {exc} [{exc.kind}]")
        status, condition = "error", f"curtailment_refused: {exc.kind}: {exc}"
    except _ReserveRefusal as exc:
        # A refusal, not a crash (DC grid readiness 06): the reserve rows cannot be
        # built as configured; the condition names the typed kind.
        if restore_modelling is not None:
            try:
                restore_modelling()
            except Exception as _rexc:
                log_queue.put(f"[PHASE] WARN: modelling restore after refusal failed: {_rexc}")
        log_queue.put(f"[PHASE] Refused: {exc} [{exc.kind}]")
        status, condition = "error", f"reserve_refused: {exc.kind}: {exc}"
    except _operational.OperationalRefused as exc:
        # A refusal, not a crash (DC 07): the operational run cannot run as asked.
        if restore_modelling is not None:
            try:
                restore_modelling()
            except Exception as _rexc:
                log_queue.put(f"[PHASE] WARN: modelling restore after refusal failed: {_rexc}")
        log_queue.put(f"[PHASE] Refused: {exc} [{exc.kind}]")
        status, condition = "error", f"operational_refused: {exc.kind}: {exc}"
    except ValidationRefused as exc:
        # Phase 12f: a refusal, not a failure. Same restore as the generic
        # handler (the network must not autosave carrying the run's vintage
        # clones or VOLL slack tier), but logged the way preflight logs a
        # validation error and reported under the same condition, with no
        # traceback — nothing crashed.
        if restore_modelling is not None:
            try:
                restore_modelling()
            except Exception as _rexc:
                log_queue.put(f"[PHASE] WARN: modelling restore after refusal failed: {_rexc}")
        for _i in exc.issues:
            log_queue.put(
                f"[VALIDATION] ERROR: {_i.component_class} '{_i.name}' — "
                f"{_i.message} [{_i.code}]")
        log_queue.put(
            f"[PHASE] Validation failed {exc.where}: {len(exc.issues)} "
            "error(s). Aborting. Modelling assumptions reverted.")
        status, condition = "error", "validation_failed"
    except Exception as exc:
        # Revert modelling transforms FIRST — a failure in the window between
        # _apply_modelling_assumptions and the solve try/finally skips the
        # inner finally, and the network must not be autosaved carrying
        # transient LP transforms. Once-guarded → no-op if already restored.
        if restore_modelling is not None:
            try:
                restore_modelling()
            except Exception as _rexc:
                log_queue.put(f"[PHASE] WARN: modelling restore after error failed: {_rexc}")
        import traceback as _tb
        tb_str = _tb.format_exc()
        log_queue.put(f"[PHASE] Failed: {exc}")
        log_queue.put(f"ERROR: {exc}")
        # Push the full traceback so the UI / backend log shows where the LP
        # construction actually died. Without this, an internal linopy/xarray
        # error like "snapshot is not a valid dimension" surfaces with no
        # filename and impossible to debug from the user side.
        for line in tb_str.rstrip().split("\n"):
            log_queue.put(f"TRACEBACK: {line}")
        status, condition = "error", str(exc)
        # CO2 limit goal (DC review 02): a failed solve carries no stale goal
        # result; a refusal of the goal itself carries its code.
        _co2_cap.take_lhs(network)
        _emit_state(last_co2_cap=(
            {"limit_t_per_yr": None, "rows": [],
             "refusal": {"code": exc.code, "message": str(exc)}}
            if isinstance(exc, _co2_cap.Co2CapRefusal) else None))
    finally:
        _run_deadline.finish(_one_time_limit)
        # Tear down the abort watcher FIRST so no stray KeyboardInterrupt can be
        # injected during cleanup (disarm already stopped injection at the solve
        # boundary; shutdown joins the watcher thread).
        _abort_watcher.shutdown()
        _heartbeat.shutdown()
        if _writes.said:
            log_queue.put(f"[PHASE] {_writes.said}")
        if typed is not None and status in ("ok", "optimal"):
            with lock:
                put_back(network, typed)
        release_inputs()  # issue 30: after every handler's restore; idempotent
        root_logger.removeHandler(queue_handler)
        tail_stop.set()
        # tail_thread may be None if the log file could not be made.
        if tail_thread is not None:
            tail_thread.join(timeout=2)
        _drop_solve_log()
        # Classify the terminal outcome into an actionable failure card (or
        # None on success/abort) and stash it on the lifecycle state via the
        # same sink the rest of the state flows through, so /status and the SSE
        # `done` payload can surface "why it failed + what to try". Emitting
        # None on success clears any stale card from a prior run. Best-effort —
        # a taxonomy hiccup must never block the sentinel below.
        try:
            from services.failure_taxonomy import classify_failure
            _card = classify_failure(status, condition)
            if _card and _writes.said:
                _card["hint"] = f"{_card['hint']} {_writes.said}"
            _emit_state(last_failure=_card)
        except Exception:
            pass
        # ALWAYS emit the SSE sentinel — without this the consumer
        # (loop.run_in_executor in routers/simulation.py) blocks forever on
        # queue.get and the UI is stuck in "running" until manual abort.
        log_queue.put(None)

    return status, condition


def _make_solve_log_path() -> tuple[pathlib.Path, Callable[[], None]]:
    """
    A path for this solve's live log, plus the callable that removes it.

    Returns the path of a file that does NOT exist yet, inside a directory that
    does. That split is the whole point. pypsa hands the solver `log_fn` as a
    NAME and the solver opens it itself, so there is no descriptor to pass
    around and `mkstemp` buys nothing — the file has to be creatable by someone
    else later. What must not be creatable by someone else is the DIRECTORY it
    sits in, and `mkdtemp` makes that 0700 at creation, before anything can be
    inside it.

    The path this replaced came from `tempfile.mktemp`, which returns a name
    that is free at that instant and leaves the caller to create the file. On a
    shared host anything that can write the temp directory owns the gap
    (CWE-377): pre-create the path to read a tenant's solve log, or point it at
    a file the solver will overwrite. CodeQL reports it as
    `py/insecure-temporary-file`.

    One directory per solve, so two concurrent solves cannot interleave their
    output into each other's log — and the caller must call the cleanup, or a
    long-lived process accumulates one directory per solve.
    """
    directory = pathlib.Path(tempfile.mkdtemp(prefix="pypsagui-solve-"))

    def _cleanup() -> None:
        # `ignore_errors` covers the normal case (the solver never wrote the
        # file, because compile raised before the solve) as well as a Windows
        # handle still being open.
        shutil.rmtree(directory, ignore_errors=True)

    return directory / "solve.log", _cleanup


def _tail_log_file(
    path: pathlib.Path,
    q: queue.SimpleQueue,
    stop: threading.Event,
) -> None:
    with open(path) as f:
        while not stop.is_set():
            line = f.readline()
            if line:
                q.put(line.rstrip())
            else:
                time.sleep(0.05)


_USER_CODE_GATE_ENV = "PYPSA_GUI_ALLOW_USER_CODE"


def user_code_enabled() -> bool:
    """
    True iff the operator has explicitly opted in to executing user-supplied
    Python via the `extra_functionality_code` field. Off by default — the field
    is `exec()`-ed in-process with full FS / network privileges. Set
    `PYPSA_GUI_ALLOW_USER_CODE=1` (or `true`/`yes`) to enable.

    THIS FLAG IS NOT THE WHOLE GATE, and the reasoning it used to carry was
    wrong. It said "the GUI has no auth layer" and described deployments as
    "single-user / localhost": both were true when written and neither is now.
    `main.py` refuses any unauthenticated `/api/*` request, and the product has
    organizations and memberships. Corrected here because a reader who believes
    the risk was "no auth" concludes it is solved and relaxes the gate.

    What the flag actually is: the DEPLOYMENT's kill switch, process-wide, which
    cannot be granted per project or per org. Authorization is enforced
    separately and at the edge by `routers/simulation._gate_user_code`, which
    additionally requires an org admin (or super-admin) to SET the field — being
    a project's lock holder is not a privilege level. Both conditions must hold;
    admin does not override an operator who never opted in. Local mode is exempt
    from the admin half: the desktop build has one seeded identity and no org.

    The compile-time check below is defence in depth, not the primary gate: the
    solve worker has no request context, so it can test this flag and nothing
    about the caller.
    """
    import os
    val = os.environ.get(_USER_CODE_GATE_ENV, "").strip().lower()
    return val in ("1", "true", "yes", "on")


def _compile_extra_functionality(code_str: str):
    if not code_str.strip():
        return None
    # Hard gate: refuse to compile user code unless the operator opted in.
    if not user_code_enabled():
        raise ValueError(
            f"extra_functionality_code is disabled in this deployment. "
            f"Set the environment variable {_USER_CODE_GATE_ENV}=1 before "
            f"starting the backend to enable. Only do this for trusted "
            f"single-user / localhost setups — the field runs arbitrary "
            f"Python in-process with no sandbox."
        )
    ns: dict = {}
    exec(compile(code_str, "<extra_functionality>", "exec"), ns)
    fn = ns.get("extra_functionality")
    if fn is None:
        raise ValueError(
            "extra_functionality code must define a function named 'extra_functionality(n, snapshots)'"
        )
    return fn










