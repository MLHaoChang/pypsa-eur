"""The project's one reliability goal (UX-flow audit row 1, W3b-R).

Section 8 owns the goal (allowed shortfall, energy strictness, MC draws) and
section 3 the site type; all four are stored on the solver config. Every
reliability study (EH reference design, the coupling loop, the margin loop,
the sequential MC) and the readiness mirror read them through
``effective_goal``, the only place that applies the order:

    the stored solver-config value
    → the project template's ``pack_overrides`` / ``recommended_archetype``
    → the study's own default (the pack's value; ``DEFAULT_MC_DRAWS`` draws).

Nothing is written on read: a template value stays a fallback until the
user saves a goal, and a saved value always wins.
"""
from __future__ import annotations

import logging

import math
from dataclasses import asdict
from typing import Any

# The goal fields the LP never reads. They are left out of every input
# fingerprint and digest (`goal_free_config`), so saving a goal neither marks
# a solve stale nor moves an investment-case digest. `ens_cap_permyriad` is
# also part of the goal but stays in: it is an LP constraint.
GOAL_FIELDS = frozenset({"target_lole_h", "mc_draws", "site_archetype"})

# Config fields no solve and no investment case reads (business case 08, GK B
# C1): always left out, so they leave every fingerprint and digest, and every
# one computed before they existed, unchanged.
# The load-growth inputs (homer-parity 04a) reach the LP only through the
# multipliers they derive into `load_scalers_by_carrier`, which is hashed. The
# template's assumed-value record reaches no solve (WALK-IMPROVE-1 b, GK B2 D2).
# The integrated design's goal is read by its run alone, which pins every setting itself.
NOT_LP_FIELDS = frozenset({"business_case", "finance_assumed", "load_growth_pct_per_year",
                           "load_growth_base_year", "load_scalers_derived",
                           "design_goal"})

ARCHETYPES = ("strong_grid", "weak_flexible", "off_grid")
logger = logging.getLogger("pypsa_gui.reliability_goal")

DEFAULT_ARCHETYPE = "strong_grid"
# The engine default every MC-based study shares (mc, coupling and margin
# loops, `DEFAULT_EH_MC_DRAWS`).
DEFAULT_MC_DRAWS = 500

# Where a value came from, as the studies' results name it.
STORED, TEMPLATE, DEFAULT, OVERRIDE = "stored", "template", "default", "override"


def _number(v: Any) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    try:
        v = float(v)
    except OverflowError:  # a whole number too large for a float
        return None
    return v if math.isfinite(v) else None


def valid_lole(v: Any) -> bool:
    n = _number(v)
    return n is not None and n >= 0


def valid_draws(v: Any) -> bool:
    from services.adequacy.mc import MAX_DRAWS

    return isinstance(v, int) and not isinstance(v, bool) and 1 <= v <= MAX_DRAWS


def valid_archetype(v: Any) -> bool:
    return v in ARCHETYPES


def valid_fraction(v: Any) -> bool:
    """A minimum renewable fraction PUT accepts: a finite number in 0–1."""
    n = _number(v)
    return n is not None and 0 <= n <= 1


def valid_positive(v: Any) -> bool:
    """A reserve product's response time or duration (chain 23): a finite number above 0."""
    n = _number(v)
    return n is not None and n > 0


def invalid_goal_fields(data: dict) -> dict[str, Any]:
    """The goal fields in a stored config that ``PUT /solver_config`` would
    refuse, with their values, and likewise the minimum renewable fraction
    (homer-parity 01a: 1.5 is an always-infeasible LP). A load or bundle
    import drops them to None (the resolver then falls back; the fraction is
    then off) and names them, never refuses the file."""
    from services.integrated_design import goal as design_goal

    checks = (("target_lole_h", valid_lole), (design_goal.FIELD, design_goal.valid), ("mc_draws", valid_draws),
              ("site_archetype", valid_archetype),
              ("min_renewable_fraction", valid_fraction),
              ("min_cfe_share", valid_fraction),
              ("reserve_share_load", valid_fraction),
              ("reserve_share_pv", valid_fraction),
              ("reserve_share_wind", valid_fraction),
              ("reserve_fast_share", valid_fraction),
              ("reserve_fast_response_s", valid_positive),
              ("reserve_fast_duration_min", valid_positive),
              ("reserve_spinning_response_min", valid_positive),
              ("reserve_spinning_duration_min", valid_positive))
    return {k: data[k] for k, ok in checks
            if (data or {}).get(k) is not None and not ok(data[k])}


def effective_goal(cfg: Any, template: dict | None) -> dict[str, dict[str, Any]]:
    """``{field: {"value", "source"}}`` for ``target_lole_h`` (h/yr),
    ``ens_cap_permyriad`` (‱), ``mc_draws`` and ``site_archetype``.
    ``cfg`` is a SolverConfig or its dict; ``template`` the project's
    ``eh_template.json`` (None for a project without one). A ``default``
    value of None means "the pack's own value"; a ``default`` LOLE also
    carries ``assumed``, that pack's target (None when it has none)."""
    get = cfg.get if isinstance(cfg, dict) else (lambda k: getattr(cfg, k, None))
    po = (template or {}).get("pack_overrides") or {}

    def pick(stored: Any, ok, templated: Any, default: Any) -> dict[str, Any]:
        if stored is not None and ok(stored):
            return {"value": stored, "source": STORED}
        if templated is not None and ok(templated):
            return {"value": templated, "source": TEMPLATE}
        return {"value": default, "source": DEFAULT}

    def ens_ok(v: Any) -> bool:
        n = _number(v)
        return n is not None and n > 0       # 0 / None = no ENS target

    archetype = pick(get("site_archetype"), valid_archetype,
                     (template or {}).get("recommended_archetype"),
                     DEFAULT_ARCHETYPE)
    target = pick(get("target_lole_h"), valid_lole, po.get("target_lole_h"), None)
    if target["source"] == DEFAULT:
        # Walkthrough asset-investment 01: the site type's own pack target,
        # the goal the EH study certifies against when nothing sets one. It
        # is ASSUMED, never the value: a reader keyed on `value` (the loops,
        # the run digests) sees no goal, as before; a screen names this one.
        target = {**target, "assumed": pack_target_lole_h(archetype["value"])}
    return {
        "target_lole_h": target,
        "ens_cap_permyriad": pick(get("ens_cap_permyriad"), ens_ok,
                                  po.get("ens_cap_permyriad"), None),
        "mc_draws": pick(get("mc_draws"), valid_draws, None, DEFAULT_MC_DRAWS),
        "site_archetype": archetype,
    }


def pack_target_lole_h(archetype: str) -> float | None:
    """The site type's own pack LOLE target (h/yr): the pack factory the EH
    study certifies with (``eh_study_runner._PACK_FACTORY``). None when the
    pack has none (strong_grid) or the site type is unknown."""
    try:
        from services.adequacy.eh_study_runner import _PACK_FACTORY

        factory = _PACK_FACTORY.get(archetype)
        availability = factory().availability if factory is not None else None
    except Exception:                                   # noqa: BLE001
        # A pack that cannot be built (or a runner that cannot be imported)
        # assumes nothing; the study refuses it.
        logger.exception("site type %r: its pack could not be built", archetype)
        return None
    target = getattr(availability, "target_lole_h", None)
    return float(target) if target is not None else None


def availability_criterion(goal: dict[str, dict[str, Any]]) -> dict:
    """The study basis's availability criterion (DC chain 40,
    ``services.study_chain.basis``) from ``effective_goal``'s result: LOLE in
    h/yr, judged ``<=``. The stored or templated target is the value; without
    one, the site type's own pack target (``assumed``). With neither the
    study has no availability target, and the criterion is ``reported`` with
    no value. Each is the user's or the app's choice of reliability goal,
    never a grid-code figure, so the source is a user choice."""
    base = {"unit": "h/yr", "metric": "LOLE", "source": "user_choice"}
    target, archetype = goal["target_lole_h"], goal["site_archetype"]["value"]
    if target["value"] is not None:
        where = "solver settings" if target["source"] == STORED else "template"
        return {**base, "value": float(target["value"]), "pass_rule": "<=",
                "note": f"the project's reliability goal ({where})"}
    if target.get("assumed") is not None:
        return {**base, "value": float(target["assumed"]), "pass_rule": "<=",
                "note": f"assumed: the {archetype} pack's own LOLE target"}
    return {**base, "value": None, "pass_rule": "reported",
            "note": f"no availability target: the {archetype} pack gives none"}


def active_goal(solver_state: dict) -> dict[str, dict[str, Any]]:
    """The open project's goal: its live solver config and its template."""
    from services import network_lengths
    from services.flow_service import read_template

    project_dir = network_lengths.active_project_dir()
    template = read_template(project_dir) if project_dir is not None else None
    return effective_goal(solver_state.get("solver_config"), template)


def goal_sources(goal: dict, overridden: set[str] | frozenset[str] = frozenset()) -> dict[str, str]:
    """Each field's source as a study result names it; a field the request
    set itself is an ``override``."""
    return {k: (OVERRIDE if k in overridden else v["source"]) for k, v in goal.items()}


# Opt-in LP fields added after fingerprints existed: left out while off
# (None or 0, which change no outcome), so every fingerprint and digest
# computed before the field existed still matches (homer-parity 01a R1).
OFF_WHEN_FALSY = frozenset({"min_renewable_fraction", "min_cfe_share", "reserve_share_load",
                            "reserve_share_pv", "reserve_share_wind",
                            "scuc", "scuc_contingencies", "scuc_response_min", "contingency_scenarios",
                            "reserve_fast_share", "reserve_fast_response_s", "reserve_fast_duration_min",
                            "reserve_spinning_response_min", "reserve_spinning_duration_min",
                            "firm_power_k", "firm_power_availability_target",
                            "firm_power_bess_duration_h", "firm_power_unit_mw",
                            "mip_gap_chosen", "co2_price_pays_removal"})
# Opt-in LP fields whose 0 is a setting (the CO2 limit's 0 means no
# emissions): left out only while None, for the same reason.
OFF_WHEN_NONE = frozenset({"co2_limit_t_per_yr"})
# The linked representative days (DC-CHAIN-D5) are read only by the sizing loop's inner rounds, which run live
# and keep no stamp; the plain solve never reads them (GK A (41): a setting enters a fingerprint only when the
# solve behind it reads it). Always left out.
LINKED_DAY_FIELDS = frozenset({"lf_time_base", "lf_linkage", "lf_day_selection"})


def goal_free_config(cfg: Any) -> dict:
    """The solver config as a dict without the goal fields the LP never
    reads, nor an opt-in field that is off: the input to every fingerprint
    and digest of the config."""
    d = cfg if isinstance(cfg, dict) else asdict(cfg)
    return {k: v for k, v in d.items()
            if k not in GOAL_FIELDS and k not in NOT_LP_FIELDS
            and k not in LINKED_DAY_FIELDS
            # The annuity's basis is an input only where it moves the rate: a config stored before it existed,
            # and any config without an inflation, keeps its identity.
            and not (k == "annuity_rate_basis" and (v != "real" or not d.get("inflation_rate")))
            and not (k in OFF_WHEN_FALSY and _off(v))
            and not (k in OFF_WHEN_NONE and v is None)}


def _off(v: Any) -> bool:
    """An opt-in field that changes no outcome: None, 0, or a non-finite
    float (NaN / inf, which the LP reads as off too)."""
    return not v or (isinstance(v, float) and not math.isfinite(v))


def eh_request_with_goal(body: Any, goal: dict) -> tuple[Any, dict[str, str]]:
    """The EH study request with each goal field it omits taken from the
    goal, and each field's source. A field the request sets wins for that
    run (``override``); a ``default`` leaves the pack's own value."""
    overridden: set[str] = set()
    update: dict[str, Any] = {}
    if body.archetype is None:
        update["archetype"] = goal["site_archetype"]["value"]
    else:
        overridden.add("site_archetype")
    po = dict(body.pack_overrides or {})
    for key in ("target_lole_h", "ens_cap_permyriad"):
        if po.get(key) is not None:
            overridden.add(key)
        elif goal[key]["source"] != DEFAULT:
            po[key] = goal[key]["value"]
            # A target certifies with the MC: strong_grid's factory metric
            # is 'none', which the pack refuses beside a target (as
            # `buildEhStudyBody` sets it).
            if key == "target_lole_h" and po.get("certification_metric") is None:
                po["certification_metric"] = "mc_lole"
    if po != (body.pack_overrides or {}):
        update["pack_overrides"] = po
    # A non-object `mc` is left for the runner to refuse.
    mc = dict(body.mc or {}) if body.mc is None or isinstance(body.mc, dict) else None
    if mc is not None:
        if mc.get("draws") is not None:
            overridden.add("mc_draws")
        elif goal["mc_draws"]["source"] != DEFAULT:
            mc["draws"] = goal["mc_draws"]["value"]
            update["mc"] = mc
    sources = goal_sources(goal, overridden)
    return (body.model_copy(update=update) if update else body), sources


def loop_goal(body: Any, goal: dict, nyears: float | None) -> tuple[float | None, int, dict[str, str]]:
    """``(target, draws, sources)`` for the coupling and margin loops. A
    request's own ``target_lole_h`` is HORIZON-basis hours and wins; the
    goal's h/yr target goes on the horizon basis here (× ``nyears``, the
    identity when the horizon is unknown, as the panel's `wireTarget`).
    ``sources`` names only the two fields a loop reads: the margin loop's
    payload carries no ENS-space key."""
    overridden: set[str] = set()
    target = getattr(body, "target_lole_h", None)
    if target is not None:
        overridden.add("target_lole_h")
    elif goal["target_lole_h"]["value"] is not None:
        target = float(goal["target_lole_h"]["value"])
        if nyears is not None and math.isfinite(nyears) and nyears > 0:
            target *= nyears
    draws = getattr(body, "draws", None)
    if draws is not None:
        overridden.add("mc_draws")
    else:
        draws = goal["mc_draws"]["value"]
    sources = goal_sources(goal, overridden)
    return target, int(draws), {k: sources[k] for k in ("target_lole_h", "mc_draws")}


def assumed_lole(goal: dict) -> float | None:
    """The site type's goal (h/yr) a screen names when none is set; None
    when a goal is set or the site type has none. A missing or non-number
    `assumed` reads as none (GK B 65 C9)."""
    t = goal["target_lole_h"]
    return _number(t.get("assumed")) if t["value"] is None else None


def no_target_hint(solver_state: dict) -> str:
    """The loops' refusal tail when no goal is set (GK A 30, A1): name the
    site type's assumed goal, which the loop never uses unless it is set."""
    lole = assumed_lole(active_goal(solver_state))
    return "" if lole is None else (
        f" (the site type assumes {lole:g} h/yr; type it there to search against it)")


def active_loop_goal(body: Any, solver_state: dict) -> tuple[float | None, int, dict[str, str]]:
    """`loop_goal` for the open project: its goal on the live network's
    horizon (read only when the request leaves the target to the goal)."""
    from services.adequacy.metrics import horizon_years
    from services.pypsa_service import PyPSAService

    nyears = None
    if getattr(body, "target_lole_h", None) is None:
        n = PyPSAService.get_network()
        nyears = float(horizon_years(n)) if n is not None else None
    return loop_goal(body, active_goal(solver_state), nyears)


def stored_config(project_dir) -> dict | None:
    """A project's solver config as a dict: the live one when it is the open
    project, else its saved ``solver_config.json``; None when neither reads."""
    import json
    import os

    from services import network_lengths
    from services.pypsa_service import PyPSAService

    active = network_lengths.active_project_dir()
    if active is not None and os.path.realpath(active) == os.path.realpath(project_dir):
        try:
            return asdict(PyPSAService.get_solver_state()["solver_config"])
        except Exception:                                # noqa: BLE001 — read the file
            pass
    try:
        raw = json.loads((project_dir / "solver_config.json").read_text("utf-8"))
    except (OSError, ValueError):
        return None
    return raw if isinstance(raw, dict) else None
