"""Replay solved Island Microgrid portfolios with the native reliability engine."""
import argparse
from dataclasses import replace
import hashlib
import json
from pathlib import Path

from services.adequacy.start_failures import START_FAILURE, START_FAILURE_HIGH


START_CASES = ((0.0094, "usual"), (0.0188, "adverse"))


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


def frozen_plan(project):
    import pypsa
    from services.adequacy import site_shortfall
    from services.adequacy.island_config import project_island
    from services.adequacy.joint_ends import at_bad_ends
    from services.adequacy.mc_loop_runner import project_outages
    from services.solver_service import SolverConfig

    config = SolverConfig(**json.loads((project / "solver_config.json").read_text()))
    network = pypsa.Network(project / "solve_snapshot.nc")
    plan, hub, scope = site_shortfall.read_loop(network, config, project_island(project))
    outages, _basis, _word = project_outages(network, plan.mc_inputs, project)
    plan = site_shortfall.with_fleet(plan, outages(plan.mc_inputs))
    return at_bad_ends(site_shortfall.ready(plan, hub, scope))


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
        "added_cost_eur": 0,
        "limit": limit,
        "seed": case["seed"],
        "sources_sha256": case["sources"],
        **{key: result.get(key) for key in ("lole_hours", "lole_ci", "n_samples", "goal")},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="CX-143 archive for the one-year or staged solved case")
    parser.add_argument("--limit", type=int, help="Override the archived app draw limit")
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be positive")
    case = load_case(args.archive)
    limit = case["limit"] if args.limit is None else args.limit
    plan = frozen_plan(case["project"])
    for probability, shares in START_CASES:
        row = measure(plan, case, probability, shares, limit)
        row["under_archived_draw_limit"] = limit < case["limit"]
        print(json.dumps(row, allow_nan=False), flush=True)


if __name__ == "__main__":
    main()
