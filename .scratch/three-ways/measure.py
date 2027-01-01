"""Compare shipped staged planning templates in isolated, single-threaded cells."""

from __future__ import annotations

import argparse
import json
import logging
import os
import platform
import re
import resource
import subprocess
import sys
import tempfile
import time
from importlib.metadata import version
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "pypsa-gui/backend"
TEMPLATES = (
    "eh_datacenter_staged",
    "eh_microgrid_staged",
    "eh_h2_hub_staged",
    "eh_ammonia_staged",
    "eh_concentrator_staged",
)
WAYS = (("full", None), ("stage", None), ("ahead", 4), ("ahead", 8), ("ahead", 12))
CELL_FIELDS = ("template", "way", "weeks", "time_base", "disabled")
REFUSED_SETTINGS = {
    "ens_cap_unsupported_strategy": "ens_cap_permyriad",
    "import_energy_cap_unsupported_strategy": "import_energy_cap_mwh_per_year",
    "min_renewable_fraction_unsupported_strategy": "min_renewable_fraction",
    "firm_power_unsupported_strategy": "firm_power",
    "min_cfe_share_unsupported_strategy": "min_cfe_share",
    "island_refused": "island_constraints",
    "inventory_cadence_needs_year": "delivery_interval_h",
}
TIMEOUT = 40 * 60
LIMIT = 6 * 1024**3
THREADS = {
    name: "1"
    for name in (
        "OMP_NUM_THREADS",
        "OPENBLAS_NUM_THREADS",
        "MKL_NUM_THREADS",
        "NUMEXPR_NUM_THREADS",
    )
}


def cell_key(row):
    return tuple(row[field] for field in CELL_FIELDS)


def empty_row(cell, status):
    return dict(
        zip(CELL_FIELDS, cell, strict=True),
        status=status,
        wall_seconds=None,
        build_seconds=None,
        solve_seconds=None,
        peak_mib=None,
        total_cost=None,
        sizes_by_year=None,
        missed_mwh_by_year=None,
    )


def size_difference(row, full):
    if row["sizes_by_year"] is None or full["sizes_by_year"] is None:
        return None
    largest = None
    for year, assets in row["sizes_by_year"].items():
        for asset, after in assets.items():
            before = full["sizes_by_year"].get(year, {}).get(asset)
            if before is None or after is None:
                continue
            if before == 0 and after != 0:
                return {"year": year, "asset": asset, "percent": "new"}
            delta = abs((after - before) / before) * 100 if before else 0
            if largest is None or delta > largest["percent"]:
                largest = {"year": year, "asset": asset, "percent": delta}
    return largest


def compare(rows):
    full = {
        (row["template"], row["time_base"], row["disabled"]): row
        for row in rows
        if row["way"] == "full" and row["status"] == "optimal"
    }
    results = []
    for row in rows:
        result = dict(row, cost_difference_pct=None, largest_size_difference=None)
        baseline = full.get((row["template"], row["time_base"], row["disabled"]))
        if baseline is not None and row["status"] == "optimal":
            if baseline["total_cost"] and row["total_cost"] is not None:
                result["cost_difference_pct"] = (
                    (row["total_cost"] - baseline["total_cost"])
                    / abs(baseline["total_cost"])
                    * 100
                )
            result["largest_size_difference"] = size_difference(row, baseline)
        results.append(result)
    return results


def render(document):
    rows = document["rows"]
    lines = [
        "# Three ways to plan years",
        "",
        f"Source base commit `{document['commit']}`.",
        "",
        "Machine and solver: " + json.dumps(document["machine"], sort_keys=True),
        "",
        "Look-ahead requests use `lf_k_periods` with 168-hour periods. Each measured week has one available week, so requests for 4, 8 and 12 do not exercise different sample counts here.",
        "Sizes use MW or MWh for stores and MVA for passive branches, on the model's carrier basis.",
        "",
        "| Template | Way | Requested weeks | Time base | Disabled field | Status | Wall s | Build s | Solve s |"
        " Peak MiB | Cost EUR | Sized assets by year | Missed MWh by year | Cost change % | Largest size change |",
        "|" + "---|" * 15,
    ]

    def value(item):
        if item is None:
            return "—"
        if isinstance(item, dict):
            return json.dumps(item, sort_keys=True).replace("|", r"\|")
        return str(item).replace("|", r"\|")

    fields = (
        *CELL_FIELDS,
        "status",
        "wall_seconds",
        "build_seconds",
        "solve_seconds",
        "peak_mib",
        "total_cost",
        "sizes_by_year",
        "missed_mwh_by_year",
        "cost_difference_pct",
        "largest_size_difference",
    )
    for row in rows:
        lines.append("| " + " | ".join(value(row[field]) for field in fields) + " |")
    optimal = [
        row
        for row in rows
        if row["status"] == "optimal" and row["wall_seconds"] is not None
    ]
    fastest = min(optimal, key=lambda row: row["wall_seconds"], default=None)
    alternatives = [
        row
        for row in optimal
        if row["way"] != "full" and row["cost_difference_pct"] is not None
    ]
    closest = min(
        alternatives, key=lambda row: abs(row["cost_difference_pct"]), default=None
    )

    def describe(row):
        parts = [row["template"], row["way"], row["time_base"]]
        if row["disabled"] is not None:
            parts.append(f"{row['disabled']} off")
        if row["weeks"] is not None:
            parts.append(f"{row['weeks']} requested weeks")
        return ", ".join(parts)

    lines += [
        "",
        f"The fastest measured cell was {describe(fastest)}."
        if fastest
        else "No optimal cell had a wall-time measurement.",
        f"The closest alternative by total cost was {describe(closest)}."
        if closest
        else "No alternative had a comparable full-horizon cost.",
        "The refused settings and their issue codes are listed in the status column.",
        "Cells limited by time or memory, missing full-year inputs, and non-optimal solves have no comparison.",
        "Next, repeat matched viable cells on full hourly input before choosing a default.",
    ]
    return "\n".join(lines) + "\n"


def replace_text(path, contents):
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(contents)
    temporary.replace(path)


def save(path, document):
    document["rows"] = compare(document["rows"])
    replace_text(path, json.dumps(document, indent=2, allow_nan=False) + "\n")
    replace_text(path.with_suffix(".md"), render(document))


def normalize_refusal(row):
    prefix = "error: island_refused: "
    if row["status"].startswith(prefix):
        row["reason"] = row["status"].removeprefix(prefix)
        row["status"] = "refused: island_refused"
    return row


def run_cells(document, path, cells, run):
    completed = {cell_key(row) for row in document["rows"]}
    for cell in cells:
        if cell not in completed:
            document["rows"].append(normalize_refusal(run(cell)))
            save(path, document)
            completed.add(cell)


def period_sizes(network):
    from services.period_utils import active_assets
    from services.results.sizing import finite
    from services.solver.myopic import _NOM_TRIPLES

    results = {str(year): {} for year in network.investment_periods}
    vintages = network.meta.get("vintage_results", {})
    for kind, table, nominal in _NOM_TRIPLES:
        assets = getattr(network, table)
        if assets.empty:
            continue
        active = {
            year: active_assets(network, table, int(year))
            for year in network.investment_periods
        }
        for name, asset in assets.iterrows():
            breakdown = vintages.get(kind, {}).get(str(name))
            if not asset.get(f"{nominal}_extendable", False) and breakdown is None:
                continue
            for year in network.investment_periods:
                size = 0.0
                if breakdown is None:
                    if active[year].loc[name]:
                        size = finite(asset.get(f"{nominal}_opt"))
                else:
                    if active[year].loc[name]:
                        size = float(breakdown.get("initial_capacity", asset[nominal]))
                    if asset.get("active", True):
                        for vintage in breakdown["periods"]:
                            start = vintage["build_year"]
                            lifetime = vintage.get("lifetime") or asset.lifetime
                            if start <= year < start + lifetime:
                                size += float(vintage["p_nom_opt"])
                results[str(year)][f"{kind}/{name}"] = size
    return results


def missed_load(network, captured):
    from services.period_utils import snapshot_weights

    lost = captured.get("last_lost_load", {}).get("lost_load_t")
    if lost is None:
        return None
    weights = snapshot_weights(network, "generators", sns=lost.index)
    return {
        str(year): float(mwh)
        for year, mwh in lost.sum(axis=1).mul(weights).groupby(level=0).sum().items()
    }


def solve(cell):
    import queue
    import threading
    from unittest.mock import patch

    from highspy import Highs
    from project_templates import eh_concentrator, eh_templates
    from pypsa.optimization.optimize import OptimizationAccessor
    from routers.projects import _solver_config_from_dict
    from services.cost_totals import horizon_system_cost
    from services.project_context import ProjectContext
    from services.pypsa_service import PyPSAService
    from services.solver import process_uc
    from services.solver_service import run_simulation
    from services.validation_service import validate_for_run
    from smoke.memory_per_run import _peak_mib

    template, way, weeks, time_base, disabled = cell
    if time_base == "year" and template != "eh_concentrator_staged":
        return empty_row(
            cell, "unavailable: no shipped native full-year input for this builder"
        )
    start = time.perf_counter()
    if template == "eh_concentrator_staged":
        network = eh_concentrator.build_eh_concentrator_staged(
            eh_templates, time_base=time_base
        )
    else:
        network = eh_templates.BUILDERS[template]()
    if len(network.investment_periods) < 2:
        return empty_row(cell, f"refused: {template} has no staged planning years")
    if time_base == "week" and any(
        len(network.snapshots[network.snapshots.get_level_values(0) == year]) != 168
        for year in network.investment_periods
    ):
        return empty_row(
            cell, "unavailable: shipped builder does not provide one week per stage"
        )
    settings = eh_templates.solver_config(template)
    settings.update(
        solve_strategy="full" if way == "full" else "myopic",
        lf_aggregate_future=way == "ahead",
    )
    if weeks is not None:
        settings.update(
            lf_k_periods=weeks, lf_period_length_h=168, lf_time_base="clustered"
        )
    if disabled == "delivery_interval_h":
        if "delivery_interval_h" in network.stores:
            network.stores["delivery_interval_h"] = 0
    elif disabled == "firm_power":
        settings.update(firm_power_k=None, firm_power_availability_target=None)
    elif disabled == "island_constraints":
        settings["island_constraints"] = False
    elif disabled is not None:
        settings[disabled] = None
    config = _solver_config_from_dict(settings)
    config.solver_options["threads"] = 1
    errors = [
        issue.code
        for issue in validate_for_run(network, config)
        if issue.severity == "error"
    ]
    if errors:
        return empty_row(cell, "refused: " + ", ".join(dict.fromkeys(errors)))

    phases = {"build": 0.0, "solve": 0.0}
    captured = {}

    def timed(function, phase):
        def wrapped(*args, **kwargs):
            before = time.perf_counter()
            try:
                return function(*args, **kwargs)
            finally:
                phases[phase] += time.perf_counter() - before

        return wrapped

    logs = queue.SimpleQueue()
    directory = Path(os.environ["PROJECTS_ROOT"])
    directory.mkdir(exist_ok=True, parents=True)
    if template in eh_templates.PRICE_SERIES:
        eh_templates.PRICE_SERIES[template](directory)
    island = eh_templates.island_config(template)
    if island is not None and disabled != "island_constraints":
        (directory / eh_templates.ISLAND_FILE).write_text(json.dumps(island))
    ctx = ProjectContext(network, storage_dir=str(directory))
    with (
        PyPSAService.solving_context(ctx),
        patch.object(process_uc, "check_workers", return_value=1),
        patch.object(
            OptimizationAccessor,
            "create_model",
            timed(OptimizationAccessor.create_model, "build"),
        ),
        patch.object(Highs, "run", timed(Highs.run, "solve")),
    ):
        status, condition = run_simulation(
            config,
            network,
            threading.RLock(),
            threading.Event(),
            logs,
            state_update=lambda **update: captured.update(update),
        )
    row = empty_row(cell, str(condition or status))
    row.update(
        wall_seconds=round(time.perf_counter() - start, 3),
        build_seconds=round(phases["build"], 3),
        solve_seconds=round(phases["solve"], 3),
        peak_mib=_peak_mib(),
    )
    while not logs.empty():
        message = str(logs.get_nowait())
        if "[ERROR]" in message or "Error" in message:
            print(message, file=sys.stderr)
    if status not in ("ok", "optimal") or condition != "optimal":
        row["status"] = f"{status}: {condition}"
        return normalize_refusal(row)
    row.update(
        status="optimal",
        total_cost=horizon_system_cost(network, config),
        sizes_by_year=period_sizes(network),
        missed_mwh_by_year=missed_load(network, captured),
    )
    return row


def limited_cell(cell):
    with tempfile.TemporaryDirectory(prefix="three-ways-") as temp:
        # Keep all third-party output off the result channel, without buffering it in RAM.
        result_file = Path(temp) / "result.json"
        env = dict(
            os.environ,
            **THREADS,
            PYTHONDONTWRITEBYTECODE="1",
            PROJECTS_ROOT=temp,
            PYTHONPATH=os.pathsep.join((str(ROOT), str(BACKEND))),
        )
        try:
            process = subprocess.run(
                [
                    sys.executable,
                    __file__,
                    "--cell",
                    json.dumps(cell),
                    "--output",
                    str(result_file),
                ],
                cwd=BACKEND,
                env=env,
                stdout=subprocess.DEVNULL,
                timeout=TIMEOUT,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return empty_row(cell, "over 40 min")
        if process.returncode or not result_file.exists():
            return empty_row(cell, f"child exited with code {process.returncode}")
        return json.loads(result_file.read_text())


def all_cells(path):
    source = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
    ).strip()
    machine = {
        "architecture": platform.machine(),
        "cores": os.cpu_count(),
        "memory_mib": os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") // 2**20,
        **{name: version(name) for name in ("highspy", "pypsa", "linopy")},
    }
    document = (
        json.loads(path.read_text())
        if path.exists()
        else {"commit": source, "machine": machine, "rows": []}
    )
    measured_source = document["commit"]
    if document["machine"] != machine or (
        measured_source != source
        and (
            not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", measured_source)
            or subprocess.run(
                [
                    "git",
                    "diff",
                    "--quiet",
                    "--no-ext-diff",
                    measured_source,
                    source,
                    "--",
                    ".",
                    ":(exclude).scratch/three-ways/measure.py",
                    ":(exclude).scratch/three-ways/results.json",
                    ":(exclude).scratch/three-ways/results.md",
                    ":(exclude)pypsa-gui/backend/tests/test_three_ways_measure_table.py",
                    ":(exclude)doc/release-notes.d/codex-cx-180-three-ways-measured.md",
                ],
                cwd=ROOT,
                check=False,
                capture_output=True,
            ).returncode
            != 0
        )
    ):
        raise ValueError("results were produced with a different commit or machine")
    if any(
        row["status"].startswith("error: island_refused: ") for row in document["rows"]
    ):
        for row in document["rows"]:
            normalize_refusal(row)
        save(path, document)
    elif path.exists():
        # A stopped run can leave the derived report behind the saved JSON.
        report = path.with_suffix(".md")
        expected = render(document)
        if not report.exists() or report.read_text() != expected:
            replace_text(report, expected)

    def run(cell):
        name, way, weeks, base, disabled = cell
        if base == "year":
            week = next(
                (
                    row
                    for row in document["rows"]
                    if cell_key(row) == (name, way, weeks, "week", disabled)
                ),
                None,
            )
            if (
                week is None
                or week["status"] != "optimal"
                or week["wall_seconds"] >= 300
            ):
                return empty_row(
                    cell,
                    "not measured: matching week did not finish optimally in under 5 min",
                )
        return limited_cell(cell)

    for base in ("week", "year"):
        for name in TEMPLATES:
            cells = [(name, way, weeks, base, None) for way, weeks in WAYS]
            run_cells(document, path, cells, run)
            alternatives = set()
            for row in document["rows"]:
                if (
                    row["template"] != name
                    or row["time_base"] != "week"
                    or row["disabled"] is not None
                ):
                    continue
                refusal = row["status"].removeprefix("refused: ")
                for code in refusal.split(", "):
                    if code in REFUSED_SETTINGS:
                        field = REFUSED_SETTINGS[code]
                        alternatives.update(
                            {
                                (name, "full", None, base, field),
                                (name, row["way"], row["weeks"], base, field),
                            }
                        )
            run_cells(document, path, sorted(alternatives, key=str), run)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--all", action="store_true")
    mode.add_argument("--template")
    mode.add_argument("--cell", help=argparse.SUPPRESS)
    parser.add_argument("--way", choices=("full", "stage", "ahead"))
    parser.add_argument("--weeks", type=int, choices=(4, 8, 12))
    parser.add_argument("--year", action="store_true")
    parser.add_argument(
        "--output", type=Path, default=Path(__file__).with_name("results.json")
    )
    args = parser.parse_args()
    if args.cell:
        resource.setrlimit(resource.RLIMIT_AS, (LIMIT, LIMIT))
        logging.getLogger("pypsa").setLevel(logging.WARNING)
        sys.path.insert(0, str(BACKEND))
        cell = tuple(json.loads(args.cell))
        try:
            row = solve(cell)
        except MemoryError:
            row = empty_row(cell, "over 6 GB")
        args.output.write_text(json.dumps(row, allow_nan=False))
    elif args.all:
        all_cells(args.output)
    else:
        if args.template not in TEMPLATES:
            parser.error(f"refused: {args.template} is not a shipped staged template")
        if not args.way or (args.weeks is not None and args.way != "ahead"):
            parser.error("provide --way; --weeks applies only to ahead")
        weeks = (args.weeks or 8) if args.way == "ahead" else None
        base = "year" if args.year else "week"
        print(
            json.dumps(
                limited_cell((args.template, args.way, weeks, base, None)),
                allow_nan=False,
            )
        )


if __name__ == "__main__":
    main()
