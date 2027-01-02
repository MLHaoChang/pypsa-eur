"""Replay solved Island Microgrid portfolios with the native reliability engine."""
import argparse
from dataclasses import replace
import hashlib
import json
from math import sqrt
from pathlib import Path

from gridspine.templates.campus_assets import load_asset_library, library_entries, value
from project_templates.eh_templates import GRID_SUPPLY_FOR, GRID_SUPPLY_MTTR_H, TEMPLATE_PACK_VERSION
from services.adequacy.assumed_ranges import CLASS_COL, CLASSES, End
from services.adequacy.bop import cable_feeder
from services.adequacy.range_certificate import network_at
from services.adequacy.start_failures import START_FAILURE, START_FAILURE_HIGH
from services.library.defaults_pack.loader import load_defaults_pack
from services.solver.assumptions import auto_discount_factors
from services.solver.periodized_costs import _annuity, real_rate


START_CASES = ((0.0094, "usual"), (0.0188, "adverse"))
FEEDER_LENGTH_KM = 1.0
FEEDER_CABLE = "CB_11_AL95"
FEEDER_POWER_FACTOR = 0.90


def digest(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def load_case(archive):
    """Use the app's saved configuration, solved network, and sampling settings."""
    snapshots = sorted(archive.glob("tmp/**/solve_snapshot.nc"))
    if len(snapshots) != 1:
        raise ValueError(f"Expected one solved network under {archive}, found {len(snapshots)}")
    project = snapshots[0].parent
    loop = archive / "loop.json"
    settings = json.loads(loop.read_text())
    inputs = [
        loop,
        *(path for path in sorted(project.glob("*.json")) if path.is_file()),
        snapshots[0],
    ]
    return {
        "project": project,
        "sources": {path.name: digest(path) for path in inputs},
        "goal": settings["target_lole_h"],
        "years": settings["horizon_years"],
        "seed": settings["seed"],
        "first": settings["draws"],
        "limit": settings["draws_limit"],
        "system_cost_eur": settings["iterations"][0]["cost_eur"],
    }


def start_case(fleet, probability, shares):
    """Select one native start endpoint while preserving explicit per-set rates."""
    if fleet is None or fleet.starts is None or fleet.starts.high is None:
        return fleet
    usual = fleet.starts
    adverse = usual.high
    if usual.blocked or adverse.blocked:
        raise ValueError("Expected the original fleet without start-measurement overrides")
    pairs = tuple(zip(usual.sets, adverse.sets, strict=True))
    if any(i != j for (i, _), (j, _) in pairs):
        raise ValueError("Ordinary and adverse start models cover different units")
    defaults = (START_FAILURE, START_FAILURE_HIGH)
    if not any((low, high) == defaults for (_, low), (_, high) in pairs):
        return fleet
    model = usual if shares == "usual" else adverse
    sets = tuple(
        (i, probability if (low, high) == defaults else rate)
        for (((i, low), (_, high)), (_, rate)) in zip(pairs, model.sets, strict=True)
    )
    return replace(fleet, starts=replace(model, sets=sets, high=None, measured={}))


def plan_at(plan, probability, shares):
    hub = start_case(plan.mc_inputs, probability, shares)
    zonal = plan.zonal_inputs
    if zonal is not None:
        areas = tuple(
            replace(area, grid=start_case(area.grid, probability, shares))
            for area in zonal.areas
        )
        zonal = replace(zonal, hub=hub, areas=areas)
    return replace(plan, mc_inputs=hub, zonal_inputs=zonal)


def portfolio_cost(network, config, additions):
    """Fixed-dispatch increment at library annualized rates and app period weights."""
    factors = auto_discount_factors(network, config)
    real = real_rate(config.discount_rate, config.inflation_rate)
    weight = 1.0 if factors is None else sum(factors["factors"].values())
    costs = library_costs()
    overnight = annual = 0.0
    sources = []
    for name, amount in additions.items():
        if not amount:
            continue
        for quantity, price, life, fom, key in costs[name]:
            investment = amount * quantity * price
            overnight += investment
            annual += investment * (_annuity(real, life) + fom)
            sources.append(key)
    return {
        "added_overnight_eur": overnight,
        "added_cost_eur": annual * weight,
        "cost_source": f"Defaults pack {TEMPLATE_PACK_VERSION}",
        "cost_rows": sources,
        "cost_basis": "baseline dispatch + annualized new assets at app period weights",
    }


def frozen_plan(project, candidate):
    import pypsa
    from services.adequacy import site_shortfall
    from services.adequacy.island_config import project_island
    from services.adequacy.joint_ends import at_bad_ends
    from services.adequacy.mc_loop_runner import project_outages
    from services.solver_service import SolverConfig

    config = SolverConfig(**json.loads((project / "solver_config.json").read_text()))
    network = pypsa.Network(project / "solve_snapshot.nc")
    periods = tuple(network.investment_periods)
    additions = {kind: getattr(candidate, kind) for kind in ("diesel", "power", "energy", "feeder")}
    suffix = f"_{periods[0]}" if periods else ""
    changes = portfolio_cost(network, config, additions)
    if candidate.feeder:
        if not periods:
            raise ValueError("The second feeder is the staged candidate")
        changes.update(add_feeder(network))
    if candidate.diesel:
        add_diesel(network, candidate.diesel, suffix)
    if candidate.power or candidate.energy:
        add_battery(network, candidate.power, candidate.energy, suffix)
    if candidate.library_outages:
        if periods:
            raise ValueError("The library sensitivity is the one-year candidate")
        if network.links.at["subsea_tie", "p_max_pu"] != 0:
            raise ValueError("Expected the baseline mainland tie to be open")
        network = sensitivity(network, candidate.library_outages)
    plan, hub, scope = site_shortfall.read_loop(network, config, project_island(project))
    outages, _basis, _word = project_outages(network, plan.mc_inputs, project)
    plan = site_shortfall.with_fleet(plan, outages(plan.mc_inputs))
    plan = at_bad_ends(site_shortfall.ready(plan, hub, scope))
    if candidate.feeder:
        pocket, = [p for p in plan.critical_pockets if "hospital" in p.buses]
        if (set(pocket.feeders) != {"hospital_feeder", "hospital_feeder_2"}
                or pocket.bound or pocket.no_data
                or max(pocket.load) > min(pocket.feeder_mw["hospital_feeder_2"])):
            raise ValueError("The site did not model an independent, full hospital supply path")
        changes["feeder_joint_unavailability"] = pocket.u
    return plan, changes


def measure(plan, case, probability, shares, limit):
    from services.adequacy import site_shortfall
    from services.adequacy.joint_ends import worse_end

    goal = case["goal"]
    start_plan = plan_at(plan, probability, shares)

    def judge(site):
        result = site_shortfall.draw(
            site, goal, first=min(case["first"], limit), limit=limit, seed=case["seed"]
        )
        return site_shortfall.withheld(site, result, goal)

    _, result = worse_end(start_plan, judge)
    return {
        "probability": probability,
        "common_cause_shares": shares,
        "goal_h": goal,
        "horizon_years": case["years"],
        "system_cost_eur": case["system_cost_eur"],
        "limit": limit,
        "seed": case["seed"],
        "sources_sha256": case["sources"],
        **{key: result.get(key) for key in ("lole_hours", "lole_ci", "n_samples", "goal")},
    }


def library_costs():
    pack = load_defaults_pack(TEMPLATE_PACK_VERSION)

    def part(key, quantity):
        return (
            quantity,
            float(pack.value(f"{key}.overnight").value),
            float(pack.value(f"{key}.lifetime").value),
            float(pack.value(f"{key}.fom_share").value or 0.0),
            key,
        )

    return {
        "diesel": [part("diesel-genset.investment", 3)],
        "power": [part("battery.power", 1)],
        "energy": [part("battery.energy", 1)],
        "feeder": [part(f"cable.{FEEDER_CABLE.lower()}.investment", FEEDER_LENGTH_KM), part("switchgear.sg_11_25p0.investment", 2)],
    }


def add_feeder(network):
    name = "hospital_feeder_2"
    original = network.links.loc["hospital_feeder"]
    end = End(*cable_feeder(FEEDER_LENGTH_KM))
    cable, = library_entries(load_asset_library(), "cables", id=FEEDER_CABLE)
    rating = sqrt(3) * value(cable["vn_kv"]) * value(cable["max_i_ka"]) * FEEDER_POWER_FACTOR
    network.add(
        "Link", name, bus0=original.bus0, bus1=original.bus1, p_nom=rating,
        efficiency=original.efficiency, carrier=original.carrier,
    )
    network.links.loc[name, ["outage_rate_value", "mttr_hours", "outage_rate_basis"]] = [
        end.out, end.hours_to_repair, "FOR",
    ]
    return {"feeder_mw": rating, "failures_per_year": end.failures_per_year, "repair_h": end.hours_to_repair}


def add_diesel(network, count, suffix):
    original = network.generators.loc[f"diesel_new{suffix}"]
    for i in range(1, count + 1):
        name = f"cx157_diesel_{i}"
        network.add(
            "Generator", name, bus=original.bus, carrier=original.carrier,
            p_nom=3.0, p_nom_opt=3.0, efficiency=original.efficiency,
            marginal_cost=original.marginal_cost, build_year=original.build_year,
            lifetime=original.lifetime,
        )
        for key in ("outage_rate_value", "outage_rate_basis", "mttr_hours"):
            if key in original.index:
                network.generators.at[name, key] = original[key]


def add_battery(network, power, energy, suffix):
    name = f"bess_new{suffix}"
    frame = network.storage_units
    base = float(frame.at[name, "p_nom_opt"])
    changed = base + power
    if changed > float(frame.at[name, "p_nom_max"]):
        raise ValueError("Battery converter capacity exceeds the template equipment limit")
    if changed <= 0 and energy:
        raise ValueError("Cannot add energy to a StorageUnit without converter power")
    frame.at[name, "p_nom_opt"] = changed
    if changed > 0:
        frame.at[name, "max_hours"] = (base * float(frame.at[name, "max_hours"]) + energy) / changed


def sensitivity(network, case):
    gen = network.generators
    gen.loc["mainland_supply", ["outage_rate_value", "mttr_hours", "outage_rate_basis"]] = [
        GRID_SUPPLY_FOR, GRID_SUPPLY_MTTR_H, "FOR",
    ]
    ranges = {"pv_plant": "solar_park", "wind_turbines": "wind_farm"}
    ends = {}
    for name, kind in ranges.items():
        gen.at[name, CLASS_COL] = kind
        ends["generators", name] = getattr(CLASSES[kind].range, case)
    return network_at(network, ends)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="CX-143 archive for the one-year or staged solved case")
    parser.add_argument("--limit", type=int, help="Override the archived app draw limit")
    parser.add_argument("--diesel", type=int, default=0, help="Additional independent 3 MW diesel sets")
    parser.add_argument("--power", type=int, default=0, help="Additional battery converter MW")
    parser.add_argument("--energy", type=int, default=0, help="Additional battery storage MWh")
    parser.add_argument("--feeder", action="store_true", help="Add a second staged hospital feeder")
    parser.add_argument("--library-outages", choices=("good", "bad"), help="One-year generation outage sensitivity")
    parser.add_argument("--start-case", choices=("usual", "adverse"), help="Evaluate one start endpoint")
    args = parser.parse_args()
    if min(args.diesel, args.power, args.energy) < 0:
        parser.error("additions must be nonnegative")
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be positive")
    case = load_case(args.archive)
    limit = case["limit"] if args.limit is None else args.limit
    plan, changes = frozen_plan(case["project"], args)
    portfolio = {key: getattr(args, key) for key in ("diesel", "power", "energy", "feeder", "library_outages")}
    for probability, shares in START_CASES:
        if args.start_case and shares != args.start_case:
            continue
        row = measure(plan, case, probability, shares, limit)
        row.update(changes, portfolio=portfolio)
        row["total_fixed_dispatch_eur"] = row["system_cost_eur"] + row["added_cost_eur"]
        row["under_archived_draw_limit"] = limit < case["limit"]
        print(json.dumps(row, allow_nan=False), flush=True)


if __name__ == "__main__":
    main()
