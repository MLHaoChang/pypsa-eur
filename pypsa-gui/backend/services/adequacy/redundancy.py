"""
Redundancy scenario enumeration (Phase 3a).

Discrete options at a fixed availability target — cost vs achieved ENS —
not FOR derating and not a joint MILP. Spec decision 5; plan Phase 3a.

Scenario economics price every invented asset from the generic defaults pack
(``REDUNDANCY_PACK_VERSION``, ``cost_basis`` ``defaults_pack:<version>``; IC S3
seeds, owner 2026-10-13): the spare generator as a gas genset, the spare
storage as the pack's 4 h battery (its cost per MW does not grow with the
train count; the trains scale its size), the invented spare conversion as a
fuel cell. Sub-solves use a private sink and
never write the caller's solver state (cf. sweep.py § private sink).
"""
from __future__ import annotations

import copy
import logging
import math
import queue
import threading
from typing import Any, Callable, Iterable

from models.energy_hub import AvailabilityTarget, ImportOverlaySpec

logger = logging.getLogger("pypsa_gui.redundancy")

DEFAULT_SCENARIOS: tuple[str, ...] = (
    "base",
    "n1_generation",
    "n1_conversion",
    "parallel_storage",
)

# Phase 3b — discrete outer-loop selection pins.
# MC certify cadence: finalists only (selected + dominated feasible), not every
# candidate in the integer domain. Coupling-loop control-flow only — no bisection.
MC_CERTIFY_CADENCE = "finalists_only"
MAX_TRAINS_BY_CLASS: dict[str, int] = {
    "base": 1,
    "n1_generation": 1,
    "n1_conversion": 1,
    "parallel_storage": 2,
}

_PLACEHOLDER_HEADROOM_MW = 50.0
#: The mark of an invented supply that the cost does not pay for (``_cost_note``).
UNPAID_SUPPLY = "firm_nameplate_zero_capex"
REDUNDANCY_PACK_VERSION = "2026-10-26"
REDUNDANCY_COST_BASIS = f"defaults_pack:{REDUNDANCY_PACK_VERSION}"
_PLACEHOLDER_STORAGE_MW = 40.0

# Positive conversion identity only. Never treat bare AC/electricity as
# conversion — those match grid-import Links on weak_flexible packs.
from models.energy_hub import EH_CONVERSION_ROLES, EH_IMPORT_ROLES  # noqa: E402

_CONVERSION_ROLES = EH_CONVERSION_ROLES
_CONVERSION_CARRIERS = ("H2", "heat", "methanol", "ammonia")
_IMPORT_ROLES = frozenset(EH_IMPORT_ROLES)


class RedundancyScenarioError(ValueError):
    pass


def parse_scenario_id(scenario_id: str) -> tuple[str, int]:
    """Split ``kind`` / ``kind@trains`` into ``(kind, trains)``."""
    sid = str(scenario_id)
    if "@" in sid:
        kind, _, rest = sid.partition("@")
        try:
            trains = int(rest)
        except ValueError as exc:
            raise RedundancyScenarioError(
                f"invalid train count in scenario id {scenario_id!r}") from exc
        if trains < 1:
            raise RedundancyScenarioError(
                f"train count must be >= 1 in scenario id {scenario_id!r}")
        return kind, trains
    return sid, 1


def expand_redundancy_domain(
    base_scenarios: Iterable[str] | None = None,
    *,
    max_trains_by_class: dict[str, int] | None = None,
) -> tuple[str, ...]:
    """Expand scenario kinds into a small integer train domain (P3b).

    Classes with ``max_trains == 1`` stay un-suffixed. Classes with
    ``max_trains > 1`` emit ``kind@1`` .. ``kind@N``.
    """
    caps = dict(MAX_TRAINS_BY_CLASS)
    if max_trains_by_class:
        caps.update({str(k): int(v) for k, v in max_trains_by_class.items()})
    seeds = (
        tuple(base_scenarios) if base_scenarios is not None else DEFAULT_SCENARIOS
    )
    out: list[str] = []
    seen: set[str] = set()
    for raw in seeds:
        kind, _trains_in = parse_scenario_id(raw)
        if "@" in str(raw):
            sid = str(raw)
            if sid not in seen:
                out.append(sid)
                seen.add(sid)
            continue
        n_max = int(caps.get(kind, 1))
        if n_max <= 1:
            if kind not in seen:
                out.append(kind)
                seen.add(kind)
        else:
            for t in range(1, n_max + 1):
                sid = f"{kind}@{t}"
                if sid not in seen:
                    out.append(sid)
                    seen.add(sid)
    return tuple(out)


#: Costs of two LP solves closer than this share are equal: ten times HiGHS's
#: default tolerance (1e-7), as ``dc_curtailment.CARRY_IN_FLOOR_MWH`` (assumed).
COST_TOLERANCE = 1e-6
#: Below this many MW an option adds nothing: the solve's noise on a size
#: (assumed: 1 kW).
_ADDED_MW_FLOOR = 1e-3
#: The gap a solver stops at when none is passed: the documented default of
#: HiGHS (`mip_rel_gap`), Gurobi (`MIPGap`) and COPT (`RelGap`).
_SOLVER_MIP_GAP = 1e-4
_OPTION_WORDS = {
    "base": "Base design",
    "n1_generation": "Spare generation",
    "n1_conversion": "Spare conversion",
    "parallel_storage": "Parallel storage",
}


def option_words(scenario_id: str) -> str:
    """The option's id in words, as the panel shows it."""
    kind, _, count = scenario_id.partition("@")
    words = _OPTION_WORDS.get(kind)
    if words is None:
        return scenario_id
    return f"{words} ({count})" if count else words


def _cost_tolerance(cfg, network, *, whole_units: bool) -> float:
    """The relative accuracy of the compared costs: ten times the largest LP
    tolerance, or the MIP gap where a solve had whole units."""
    from services.solver.assumptions import _resolve_mip_kwargs
    from services.solver.process_uc import committable_counts

    options = dict(getattr(cfg, "solver_options", None) or {})
    # The solve's own rule: a gap the user set, else `mip_gap`.
    solver, gap = str(getattr(cfg, "solver_name", "highs")), getattr(cfg, "mip_gap", 0.01)
    gap_key = next(iter(_resolve_mip_kwargs(solver, gap, 0.0, None)), None)
    gaps = _resolve_mip_kwargs(solver, gap, 0.0, options)
    found = [COST_TOLERANCE]
    # Every solver names its LP tolerances "...tol..."; those on whole numbers
    # and the MIP gap say nothing about the cost of an LP.
    found += [10.0 * _finite_or_zero(v) for k, v in options.items()
              if "tol" in k.lower() and k != gap_key
              and not k.lower().startswith(("mip", "int"))]
    if whole_units:
        # `plan_uc` passes `mip_gap` on only with a committable unit.
        given = gap_key in options or any(committable_counts(network))
        found.append(_finite_or_zero(gaps.get(gap_key)) if given and gap_key
                     else _SOLVER_MIP_GAP)
    return max(found)


def _has_whole_units(network) -> bool:
    """Whether the finished solve had whole-number variables. Commitments that
    the solve relaxed to an LP have none."""
    kind = getattr(getattr(network, "model", None), "type", "")
    return str(kind).startswith(("MI", "I"))


def _finite_or_zero(value) -> float:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return 0.0
    return out if math.isfinite(out) else 0.0


def _built_mw(network, applied: list[dict[str, Any]]) -> dict[str, float]:
    """The solved size of every unit the option may build, by name."""
    frames = {"Generator": network.generators, "Link": network.links,
              "StorageUnit": network.storage_units}
    return {a["name"]: _finite_or_zero(frames[a["component"]].at[a["name"], "p_nom_opt"])
            for a in applied if a["component"] in frames
            and bool(frames[a["component"]].at[a["name"], "p_nom_extendable"])}


def _set_added_mw(options: list[dict[str, Any]], base_links: dict[str, float]) -> None:
    """``added_mw`` of each solved option: what it builds beyond the base
    design, or beyond the installed size when the base has no result."""
    for o in options:
        built = o.pop("built_mw", None)
        if built is None:
            continue
        standing = {a["name"]: a.get("base_mw", 0.0) for a in o["applied"]}
        o["added_mw"] = sum(
            max(mw - max(base_links.get(name, 0.0), _finite_or_zero(standing[name])), 0.0)
            for name, mw in built.items())


def _is_compared(option: dict[str, Any]) -> bool:
    """Whether the option has a cost and a verdict on the target."""
    cost = option.get("cost_at_target_eur")
    return (option.get("status") in ("ok", "optimal")
            and not option.get("not_applicable")
            and option.get("meets_target") is not None
            and cost is not None and math.isfinite(float(cost)))


def _selection_note(options, selected, equal) -> str | None:
    """What a bare "selected" hides: costs that are equal, options that were
    not compared."""
    said = []
    others = [o for o in options if o.get("scenario_id") != "base"]
    solved = [o for o in others if _is_compared(o)]
    built = [_finite_or_zero(o.get("added_mw")) for o in solved if "added_mw" in o]
    if (selected.get("scenario_id") == "base" and solved and len(built) == len(solved)
            and max(built) < _ADDED_MW_FLOOR):
        said.append("No option adds any equipment: the site meets the target "
                    "without it, so no extra equipment is recommended.")
    elif equal:
        said.append(f"Equal cost within the accuracy of the solve: "
                    f"{', '.join(option_words(o['scenario_id']) for o in (selected, *equal))}.")
        said.append("No extra equipment is recommended."
                    if selected.get("scenario_id") == "base"
                    else "The one that adds the least is selected.")
    left_out = [option_words(o["scenario_id"]) for o in options if not _is_compared(o)]
    if left_out:
        said.append(f"Not compared: {', '.join(left_out)}.")
    return " ".join(said) or None


def select_redundancy_option(table: dict[str, Any]) -> dict[str, Any]:
    """Least-cost option among those meeting the ENS target (P3b).

    Costs that agree within ``cost_tolerance`` of the cheapest are equal:
    then no redundancy wins, and after it the option that adds the least.

    ``losers`` fail the same ENS metric (``meets_target`` False).
    ``equal_cost`` meet the target at the cost of the selected option;
    ``dominated`` meet it and cost more.
    """
    if table.get("aborted"):
        raise RedundancyScenarioError(
            "cannot select from an aborted redundancy compare")
    options = list(table.get("options") or [])
    feasible = [
        o for o in options
        if _is_compared(o) and o.get("meets_target") is True
    ]
    if not feasible:
        raise RedundancyScenarioError(
            "no feasible redundancy option meets the ENS target")
    cheapest = min(float(o["cost_at_target_eur"]) for o in feasible)
    margin = float(table.get("cost_tolerance") or COST_TOLERANCE) * abs(cheapest)
    equal = [o for o in feasible
             if float(o["cost_at_target_eur"]) - cheapest <= margin]
    selected = min(equal, key=lambda o: (o.get("scenario_id") != "base",
                                         float(o.get("added_mw") or 0.0)))
    selected_id = selected.get("scenario_id")
    losers = [
        o for o in options
        if o.get("scenario_id") != selected_id
        and o.get("status") in ("ok", "optimal")
        and not o.get("not_applicable")
        and o.get("meets_target") is False
    ]
    dominated = [
        o for o in feasible
        if o not in equal
    ]
    equal = [o for o in equal if o is not selected]
    return {
        "selected_id": selected_id,
        "selected": selected,
        "losers": losers,
        "dominated": dominated,
        "equal_cost": equal,
        "note": _selection_note(options, selected, equal),
        "selection_rule": "least_cost_meeting_ens_target",
        "certify_method": table.get("certify_method", "ens"),
        "mc_certify_cadence": MC_CERTIFY_CADENCE,
        "feasible_count": len(feasible),
    }


def _finite_base_mw(row, *, fallback: float = 0.0) -> float:
    """Finite MW base for headroom bumps — never ``inf``.

    Prefer a positive ``p_nom_opt`` (post-solve); otherwise positive ``p_nom``.
    Skip zeros so an unsolved ``p_nom_opt=0`` does not erase nameplate.
    """
    for col in ("p_nom_opt", "p_nom"):
        if col not in row.index:
            continue
        try:
            v = float(row[col])
        except (TypeError, ValueError):
            continue
        if math.isfinite(v) and v > 0:
            return v
    return float(fallback)


def _import_link_ids(n) -> set[str]:
    """Links that ``select_import_links`` would claim (or role-tagged imports)."""
    out: set[str] = set()
    if n.links is None or n.links.empty:
        return out
    if "eh_role" in n.links.columns:
        for i in n.links.index:
            if str(n.links.at[i, "eh_role"]) in _IMPORT_ROLES:
                out.add(str(i))
    try:
        from services.adequacy.archetypes import select_import_links
        out.update(select_import_links(n, ImportOverlaySpec()))
    except Exception:
        logger.debug("select_import_links unavailable; role filter only", exc_info=True)
    # eh_poc endpoints
    if n.buses is not None and not n.buses.empty and "eh_poc" in n.buses.columns:
        poc = {
            str(b) for b in n.buses.index
            if n.buses.at[b, "eh_poc"] is True
            or str(n.buses.at[b, "eh_poc"]).lower() in ("true", "1", "yes")
        }
        if poc:
            for i in n.links.index:
                b0 = str(n.links.at[i, "bus0"]) if "bus0" in n.links.columns else ""
                b1 = str(n.links.at[i, "bus1"]) if "bus1" in n.links.columns else ""
                if b0 in poc or b1 in poc:
                    out.add(str(i))
    return out


def _poc_touching_link_ids(n) -> set[str]:
    """Links with either endpoint tagged ``eh_poc`` (assessor B3)."""
    out: set[str] = set()
    if n.links is None or n.links.empty:
        return out
    if n.buses is None or n.buses.empty or "eh_poc" not in n.buses.columns:
        return out
    poc = {
        str(b) for b in n.buses.index
        if n.buses.at[b, "eh_poc"] is True
        or str(n.buses.at[b, "eh_poc"]).lower() in ("true", "1", "yes")
    }
    if not poc:
        return out
    for i in n.links.index:
        b0 = str(n.links.at[i, "bus0"]) if "bus0" in n.links.columns else ""
        b1 = str(n.links.at[i, "bus1"]) if "bus1" in n.links.columns else ""
        if b0 in poc or b1 in poc:
            out.add(str(i))
    return out


def _conversion_links(n) -> list[str]:
    """The site's conversion Links by positive identity, best match first;
    never guess / never import.

    Explicit ``eh_role`` in ``_CONVERSION_ROLES`` always wins, even if the
    link's carrier would also match the import-carrier fallback. Import-role
    or PoC-touching links are never selected (assessor B3). Bare AC /
    electricity without a conversion role is not conversion identity: such a
    link is not listed. Nor is a link that is switched off.

    Carrier-only import matches (``select_import_links`` AC/DC fallback)
    must not veto a positive conversion role — that would ban every AC
    ``eh_conversion`` Link used by live N-1 fixtures.
    """
    if n.links is None or n.links.empty:
        return []
    links = n.links
    banned = _import_link_ids(n)
    poc_touch = _poc_touching_link_ids(n)
    roles = {str(i): str(links.at[i, "eh_role"]) if "eh_role" in links.columns
             else "" for i in links.index}
    free = [i for i in roles if bool(links.at[i, "active"])]

    # 1) Positive role match (overrides import-carrier false positives).
    #    B3: refuse import-ROLE tags and PoC-touching endpoints only.
    out = [i for role in _CONVERSION_ROLES for i in free
           if roles[i] == role and i not in poc_touch]
    # 2) Conversion carriers only, excluding anything import selection claims.
    if "carrier" in links.columns:
        out += [i for i in free if i not in out and i not in banned
                and str(links.at[i, "carrier"]) in _CONVERSION_CARRIERS]
    return out


def _site_load_bus(n) -> str | None:
    """The bus of the site's largest electrical load in service by its highest
    hour, where a spare stands; None when the site has none."""
    from services.adequacy.site_peak import electric_loads

    names = [x for x in electric_loads(n) if bool(n.loads.at[x, "active"])]
    if not names:
        return None
    peaks = n.get_switchable_as_dense("Load", "p_set")[names].max()
    return str(n.loads.at[peaks.idxmax(), "bus"])


def _buses_that_reach(n, target: str) -> set[str]:
    """The electrical buses whose power can flow to ``target``: over Lines and
    Transformers either way, over a Link in its own direction (both ways when
    it is reversible). A branch that is off or a closed Link (``p_max_pu`` 0)
    carries nothing."""
    from services.adequacy.site_peak import electric_bus

    into: dict[str, set[str]] = {}
    for df in (n.lines, n.transformers):
        df = df[df["active"].astype(bool)]
        for a, b in zip(df["bus0"], df["bus1"]):
            into.setdefault(str(b), set()).add(str(a))
            into.setdefault(str(a), set()).add(str(b))
    series = set(n.links_t.p_max_pu.columns)
    for name, row in n.links.iterrows():
        closed = name not in series and float(row["p_max_pu"]) <= 0.0
        if not row["active"] or closed:
            continue
        a, b = str(row["bus0"]), str(row["bus1"])
        if electric_bus(n, a) and electric_bus(n, b):
            into.setdefault(b, set()).add(a)
            if _reversible(n, name):
                into.setdefault(a, set()).add(b)
    seen, todo = {target}, [target]
    while todo:
        new = into.get(todo.pop(), set()) - seen
        seen |= new
        todo += new
    return seen


def _reversible(n, link: str) -> bool:
    """Whether the Link may run backwards in some hour."""
    series = n.links_t.p_min_pu
    low = series[link].min() if link in series.columns else n.links.at[link, "p_min_pu"]
    return float(low) < 0.0


def _delivers_to(n, link: str, buses: set[str]) -> bool:
    """Whether an output of ``link`` brings power to one of ``buses``."""
    row = n.links.loc[link]
    outputs = [(row["bus1"], row["efficiency"])] + [
        (row[c], row.get(f"efficiency{c[3:]}", 0.0)) for c in n.links.columns
        if c.startswith("bus") and c[3:].isdigit() and int(c[3:]) >= 2]
    if _reversible(n, link):
        outputs.append((row["bus0"], 1.0))
    return any(str(bus) in buses and float(eff) > 0.0 for bus, eff in outputs)


def _has_investment_cost(n, link: str) -> bool:
    row = n.links.loc[link]
    return any(_finite_or_zero(row.get(c)) > 0.0
               for c in ("capital_cost", "overnight_cost"))


def _na_mutation(scenario_id: str, reason: str) -> dict[str, Any]:
    return {
        "scenario_id": scenario_id,
        "applied": [],
        "cost_basis": REDUNDANCY_COST_BASIS,
        "not_applicable": True,
        "not_applicable_reason": reason,
    }


def apply_redundancy_scenario(n, scenario_id: str, *, cfg=None) -> tuple[Callable[[], None], dict]:
    """Mutate ``n`` for a scenario; return ``(undo, mutation_record)``.

    ``mutation_record`` describes what changed so options are falsifiable.
    Economics are priced from the defaults pack (``REDUNDANCY_COST_BASIS``)
    unless ``cost_basis == "none"``, annuitised at the real rate of ``cfg`` like
    every other asset of the solve (the pack's own rate without a ``cfg``).
    When a scenario cannot enlarge the feasible set, ``not_applicable`` is set
    and ``applied`` is empty (monotone headroom; assessor D2).
    """
    kind, trains = parse_scenario_id(scenario_id)

    if kind == "base":

        return lambda: None, {
            "scenario_id": "base",
            "applied": [],
            "cost_basis": "none",
            "not_applicable": False,
        }

    snap: dict[str, Any] = {
        "buses": n.buses.copy(deep=True) if n.buses is not None else None,
        "generators": n.generators.copy(deep=True) if n.generators is not None else None,
        "storage_units": (
            n.storage_units.copy(deep=True)
            if n.storage_units is not None else None),
        "links": n.links.copy(deep=True) if n.links is not None else None,
        # AS-11: a solve writes e_nom_opt, e and p on a split storage's Store.
        "stores": n.stores.copy(deep=True) if n.stores is not None else None,
        "stores_t": {attr: df.copy(deep=True) for attr, df in n.stores_t.items()},
    }
    applied: list[dict[str, Any]] = []
    bus = _site_load_bus(n)
    if bus is None:
        return lambda: None, _na_mutation(
            scenario_id, "the site has no electrical load for a spare to back up")

    from services.solver.periodized_costs import rates_in_force

    project_rate = None if cfg is None else rates_in_force(cfg).real()

    def _price(component: str, name: str, technology: str) -> dict[str, Any]:
        from services.library.defaults_pack.pricing import price_from_pack

        return price_from_pack(n, component, name, technology,
                               version=REDUNDANCY_PACK_VERSION, project_rate=project_rate)

    def _pack_efficiency() -> float:
        from services.library.defaults_pack.loader import load_defaults_pack

        return float(load_defaults_pack(REDUNDANCY_PACK_VERSION).value("gas-genset.investment.efficiency").value)

    if kind == "n1_generation":
        if "eh_spare_gen" not in n.generators.index:
            n.add(
                "Generator", "eh_spare_gen", bus=bus, carrier="gas",
                p_nom=0.0, p_nom_extendable=True,
                p_nom_max=_PLACEHOLDER_HEADROOM_MW, marginal_cost=180.0,
                efficiency=_pack_efficiency(),
            )
            pricing = _price("generators", "eh_spare_gen", "gas-genset")
            applied.append({
                "component": "Generator",
                "name": "eh_spare_gen",
                "action": "add",
                "bus": bus,
                "p_nom_max": _PLACEHOLDER_HEADROOM_MW,
                "capital_cost": pricing["capital_cost"],
                "fom_cost": pricing["fom_cost"],
                "annualised_cost_eur_per_mw_yr": pricing["annualised_cost_eur_per_mw_yr"],
                "marginal_cost": 180.0,
                "carrier": "gas",
                "pricing": pricing,
            })
    elif kind == "n1_conversion":
        conversions = _conversion_links(n)
        reach = _buses_that_reach(n, bus)
        delivering = [x for x in conversions if _delivers_to(n, x, reach)]
        # One that can be compared goes first.
        link_name = next((x for x in delivering if _has_investment_cost(n, x)),
                         next(iter(delivering), None))
        if conversions and link_name is None:
            return lambda: None, _na_mutation(
                scenario_id,
                "no conversion unit of this site delivers power to its load "
                f"({', '.join(conversions)}), so a larger one cannot back it up")
        if link_name is not None:
            row = n.links.loc[link_name]
            fixed = not bool(row["p_nom_extendable"])
            # A fixed unit has its installed size, whatever an older solve built.
            base_mw = (_finite_or_zero(row["p_nom"]) if fixed
                       else _finite_base_mw(row))
            target_max = base_mw + _PLACEHOLDER_HEADROOM_MW
            old_max_f: float | None
            try:
                old_max_f = float(row["p_nom_max"]) if "p_nom_max" in n.links.columns else None
            except (TypeError, ValueError):
                old_max_f = None
            if old_max_f is not None and math.isfinite(old_max_f):
                # The limit of a unit that cannot grow says nothing.
                if old_max_f >= target_max and not fixed:
                    # Would shrink or leave unchanged — not a redundancy enlarge.
                    def undo_na() -> None:
                        pass
                    return undo_na, _na_mutation(
                        scenario_id,
                        f"{link_name} can already grow to {old_max_f:g} MW here, and "
                        f"this option would allow {target_max:g} MW",
                    )
                new_max = target_max  # strictly > old_max_f
            else:
                # Missing / inf: force finite enlargement from nameplate.
                new_max = target_max
            if not _has_investment_cost(n, link_name):
                # The solve refuses a unit it could enlarge for nothing.
                return lambda: None, _na_mutation(
                    scenario_id,
                    f"{link_name} has no investment cost, so a larger one cannot be "
                    "compared: enter its capital cost in the model")
            n.links.at[link_name, "p_nom_max"] = new_max
            n.links.at[link_name, "p_nom_extendable"] = True
            if fixed:
                # The unit stands already: the solve may add to it, not save
                # its cost by leaving it out.
                n.links.at[link_name, "p_nom_min"] = base_mw
            if "eh_role" not in n.links.columns:
                n.links["eh_role"] = ""
            n.links.at[link_name, "eh_role"] = "eh_n1_conversion"
            applied.append({
                "component": "Link",
                "name": link_name,
                "action": "raise_p_nom_max",
                "base_mw": base_mw,
                "old_p_nom_max": old_max_f,
                "new_p_nom_max": new_max,
                "headroom_mw": _PLACEHOLDER_HEADROOM_MW,
            })
        else:
            # No identifiable conversion Link: invent a spare path rather than
            # mutating an import / random AC link (assessor D1). It runs from
            # its own supply to the site's load.
            if "eh_n1_conv_bus" not in n.buses.index:
                n.add("Bus", "eh_n1_conv_bus", carrier="AC")
            if "eh_n1_conv_feeder" not in n.generators.index:
                n.add(
                    "Generator", "eh_n1_conv_feeder", bus="eh_n1_conv_bus",
                    carrier="gas", p_nom=_PLACEHOLDER_HEADROOM_MW,
                    marginal_cost=180.0, efficiency=_pack_efficiency(),
                )
            if n.links is None or "eh_spare_conversion" not in getattr(
                    n.links, "index", []):
                n.add(
                    "Link", "eh_spare_conversion",
                    bus0="eh_n1_conv_bus", bus1=bus,
                    p_nom=0.0, p_nom_extendable=True,
                    p_nom_max=_PLACEHOLDER_HEADROOM_MW,
                    efficiency=0.95, carrier="H2",
                )
                if "eh_role" not in n.links.columns:
                    n.links["eh_role"] = ""
                n.links.at["eh_spare_conversion", "eh_role"] = "eh_n1_conversion"
            conv_pricing = _price("links", "eh_spare_conversion", "fuel-cell")
            # Disclose every invented component (assessor B1) — the feeder is
            # firm nameplate with zero capital cost, not a mere link upgrade.
            applied.extend([
                {
                    "component": "Bus",
                    "name": "eh_n1_conv_bus",
                    "action": "add",
                    "carrier": "AC",
                },
                {
                    "component": "Generator",
                    "name": "eh_n1_conv_feeder",
                    "action": "add",
                    "bus": "eh_n1_conv_bus",
                    "p_nom": _PLACEHOLDER_HEADROOM_MW,
                    "capital_cost": 0.0,
                    "marginal_cost": 180.0,
                    "carrier": "gas",
                    "note": UNPAID_SUPPLY,
                },
                {
                    "component": "Link",
                    "name": "eh_spare_conversion",
                    "action": "add_conversion_path",
                    "bus0": "eh_n1_conv_bus",
                    "bus1": bus,
                    "p_nom_max": _PLACEHOLDER_HEADROOM_MW,
                    "capital_cost": conv_pricing["capital_cost"],
                    "fom_cost": conv_pricing["fom_cost"],
                    "annualised_cost_eur_per_mw_yr": conv_pricing["annualised_cost_eur_per_mw_yr"],
                    "carrier": "H2",
                    "pricing": conv_pricing,
                },
            ])
    elif kind == "parallel_storage":
        p_max = float(_PLACEHOLDER_STORAGE_MW) * float(trains)
        if "eh_spare_storage" not in n.storage_units.index:
            n.add(
                "StorageUnit", "eh_spare_storage", bus=bus, carrier="battery",
                p_nom=0.0, p_nom_extendable=True,
                p_nom_max=p_max, max_hours=4.0,
                efficiency_store=0.9, efficiency_dispatch=0.9,
            )
            pricing = _price("storage_units", "eh_spare_storage", "battery")
            applied.append({
                "component": "StorageUnit",
                "name": "eh_spare_storage",
                "action": "add",
                "bus": bus,
                "p_nom_max": p_max,
                "capital_cost": pricing["capital_cost"],
                "fom_cost": pricing["fom_cost"],
                "annualised_cost_eur_per_mw_yr": pricing["annualised_cost_eur_per_mw_yr"],
                "max_hours": 4.0,
                "trains": int(trains),
                "pricing": pricing,
            })
    else:
        raise RedundancyScenarioError(
            f"unknown redundancy scenario {scenario_id!r} (kind={kind!r})")

    def undo() -> None:
        if snap["buses"] is not None:
            n.buses = snap["buses"]
        if snap["generators"] is not None:
            n.generators = snap["generators"]
        if snap["storage_units"] is not None:
            n.storage_units = snap["storage_units"]
        if snap["stores"] is not None:
            n.stores = snap["stores"]
        for attr, df in snap["stores_t"].items():
            n.stores_t[attr] = df
        if snap["links"] is not None:
            n.links = snap["links"]
        elif kind == "n1_conversion":
            if n.links is not None and not n.links.empty:
                n.links = n.links.iloc[0:0].copy()

    return undo, {
        "scenario_id": scenario_id,
        "applied": applied,
        "cost_basis": REDUNDANCY_COST_BASIS,
        "not_applicable": False,
        "trains": int(trains),
        "kind": kind,
    }


def _cost_note(applied: list[dict[str, Any]]) -> str | None:
    """What an option's cost leaves out: the supply behind an invented spare
    conversion."""
    for a in applied:
        if a.get("note") == UNPAID_SUPPLY:
            return (f"the cost leaves out the {a['p_nom']:g} MW supply behind it. "
                    "Only that supply's running cost is counted.")
    return None


def _detach_solver_model(network) -> None:
    """Clear attached solver model so ``network.copy()`` is allowed.

    Side effect: mutates ``network.model.solver_model`` on the *input*
    network (sets it to ``None``). Callers that still need the live model
    must re-attach it themselves.
    """
    model = getattr(network, "model", None)
    if model is not None and getattr(model, "solver_model", None) is not None:
        model.solver_model = None


def compare_redundancy_scenarios(
    network,
    cfg,
    *,
    lock,
    stop_event: threading.Event,
    log_queue: queue.Queue | None = None,
    scenarios: Iterable[str] | None = None,
    availability: AvailabilityTarget | None = None,
    store: dict | None = None,
    pack_hash: str | None = None,
    assumptions_hash: str | None = None,
    select: bool = True,
    max_solves: int | None = None,
) -> dict[str, Any]:
    """Solve each scenario at a fixed ENS target; return comparison table.

    Certify method for P3a is **ENS**. Sub-solves use a private sink (N2).
    Pass ``pack_hash`` / ``assumptions_hash`` for staleness detection (N4).
    ``max_solves`` is the caller's remaining LP budget (EH study ceiling):
    the loop stops before exceeding it and flags ``budget_exhausted``.
    """
    from services.solver_service import SolverConfig, run_simulation

    if scenarios is not None:
        scenarios = expand_redundancy_domain(tuple(scenarios))
    else:
        scenarios = expand_redundancy_domain(DEFAULT_SCENARIOS)
    if not scenarios:
        raise RedundancyScenarioError("need at least one redundancy scenario")
    log_queue = log_queue or queue.SimpleQueue()

    ens_cap = None
    if availability is not None:
        ens_cap = availability.ens_cap_permyriad
    if ens_cap is None:
        ens_cap = getattr(cfg, "ens_cap_permyriad", None)
    if ens_cap is None or float(ens_cap) <= 0:
        raise RedundancyScenarioError(
            "redundancy compare requires ens_cap_permyriad > 0")

    options: list[dict[str, Any]] = []
    solves_attempted = 0
    aborted = False
    budget_exhausted = False
    effective_voll_used: float | None = None
    voll_was_defaulted = False
    base_links: dict[str, float] = {}
    whole_units = False
    for sid in scenarios:
        if stop_event.is_set():
            aborted = True
            break
        if max_solves is not None and solves_attempted >= max_solves:
            budget_exhausted = True
            break
        _detach_solver_model(network)
        nn = network.copy()
        undo, mutation = apply_redundancy_scenario(nn, sid, cfg=cfg)
        if mutation.get("not_applicable"):
            options.append({
                "scenario_id": sid,
                "status": "not_applicable",
                "condition": mutation.get("not_applicable_reason"),
                "cost_at_target_eur": None,
                "achieved_ens_mwh": None,
                "cap_mwh": None,
                "binding": None,
                "binding_metric": "ens",
                "meets_target": None,
                "excludes_shed_cost": True,
                "cost_basis": mutation["cost_basis"],
                "applied": mutation["applied"],
                "not_applicable": True,
            })
            try:
                undo()
            except Exception:
                logger.exception("redundancy N/A undo failed for %s", sid)
            continue

        sink: dict = {}
        try:
            cfg_i = copy.copy(cfg) if cfg is not None else SolverConfig()
            try:
                cfg_i.ens_cap_permyriad = float(ens_cap)
            except Exception:
                pass
            voll_defaulted = False
            if float(getattr(cfg_i, "voll", 0.0) or 0.0) <= 0:
                cfg_i.voll = 150.0
                voll_defaulted = True
            effective_voll = float(cfg_i.voll)
            effective_voll_used = effective_voll
            voll_was_defaulted = voll_was_defaulted or voll_defaulted
            solves_attempted += 1
            status, condition = run_simulation(
                cfg_i, nn, lock, stop_event, log_queue,
                state_update=lambda **kw: sink.update(kw),
                uc_check=False,
            )
            rep = sink.get("adequacy_report") if isinstance(
                sink.get("adequacy_report"), dict) else {}
            tgt = (rep or {}).get("target") or {}
            system = tgt.get("system") or {}
            cost = (rep or {}).get("cost") or {}
            achieved = system.get("achieved_ens_mwh")
            cap = system.get("cap_mwh")
            meets: bool | None
            if achieved is not None and cap is not None and float(cap) > 0:
                meets = float(achieved) <= float(cap) * (1.0 + 1e-4)
            else:
                meets = None
            options.append({
                "scenario_id": sid,
                "status": status,
                "condition": condition,
                "cost_at_target_eur": cost.get("total_system_cost_eur"),
                "achieved_ens_mwh": achieved,
                "cap_mwh": cap,
                "binding": tgt.get("binding"),
                "binding_metric": "ens",
                "meets_target": (
                    bool(meets) and status in ("ok", "optimal")
                    if meets is not None else None),
                "excludes_shed_cost": True,
                "cost_basis": mutation["cost_basis"],
                "applied": mutation["applied"],
                "built_mw": _built_mw(nn, mutation["applied"]),
                "cost_note": _cost_note(mutation["applied"]),
                "not_applicable": False,
                "effective_voll": effective_voll,
                "voll_defaulted": voll_defaulted,
            })
            whole_units = whole_units or _has_whole_units(nn)
            if sid == "base" and status in ("ok", "optimal"):
                grow = nn.links[nn.links["p_nom_extendable"].astype(bool)]
                base_links = {str(k): _finite_or_zero(v)
                              for k, v in grow["p_nom_opt"].items()}
        finally:
            try:
                undo()
            except Exception:
                logger.exception("redundancy scenario undo failed for %s", sid)
            _detach_solver_model(nn)

    _set_added_mw(options, base_links)
    solved = [
        o for o in options
        if o.get("status") in ("ok", "optimal") and not o.get("not_applicable")
    ]
    out = {
        "certify_method": "ens",
        "ens_cap_permyriad": float(ens_cap),
        "cost_tolerance": _cost_tolerance(cfg, network, whole_units=whole_units),
        "pack_hash": pack_hash,
        "assumptions_hash": assumptions_hash,
        "options": options,
        "solves_attempted": solves_attempted,
        "aborted": aborted,
        "budget_exhausted": budget_exhausted,
        "comparable_solved": len(solved),
        "effective_voll": effective_voll_used,
        "voll_defaulted": voll_was_defaulted,
        # P11 (plan R3): the pinned cadence says finalists are MC-certified,
        # but the EH study certifies only the ENS plan. Disclosed here rather
        # than by changing the pinned cadence value.
        "finalists_mc_certified": False,
        "finalists_mc_note": (
            "redundancy options are compared and selected on ENS only; MC "
            "LOLE certification covers the ENS plan, not each finalist"),
    }
    if select and budget_exhausted:
        out["selection"] = None
        out["selection_error"] = (
            "budget_solves exhausted before every option was solved")
    elif select and not aborted:
        try:
            out["selection"] = select_redundancy_option(out)
        except RedundancyScenarioError as exc:
            out["selection"] = None
            out["selection_error"] = str(exc)
    elif select and aborted:
        out["selection"] = None
        out["selection_error"] = "compare aborted before selection"
    if store is not None:
        store["eh_redundancy_comparison"] = out
    return out


def redundancy_section_status(table: dict[str, Any]) -> tuple[str, str | None]:
    """Map a comparison table to (section_status, note) — assessor D3 honesty."""
    if table.get("aborted"):
        return "not_established", "redundancy compare aborted mid-loop"
    if table.get("budget_exhausted"):
        return ("not_established",
                "budget_solves exhausted mid-compare; options are partial")
    options = table.get("options") or []
    solved = [
        o for o in options
        if o.get("status") in ("ok", "optimal") and not o.get("not_applicable")
    ]
    if len(solved) < 1:
        return "not_established", "no redundancy option solved"
    if len(solved) < 2:
        return "not_established", "fewer than two comparable solved options"
    notes = ((table.get("selection") or {}).get("note"), selected_cost_note(table))
    return "ok", " ".join(filter(None, notes)) or None


def selected_cost_note(table: dict[str, Any]) -> str | None:
    """The selected option's ``cost_note`` with its subject; None without
    one."""
    selected = (table.get("selection") or {}).get("selected_id")
    note = next((o.get("cost_note") for o in table.get("options") or []
                 if selected and o.get("scenario_id") == selected), None)
    return f"{option_words(selected)}: {note}" if note else None
