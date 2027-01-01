"""Measure one shipped solve per fresh process (Linux/macOS).

Example: python -m smoke.memory_per_run eh_datacenter --threads 1
Use an external memory limit and wall timeout on unfamiliar hardware.
"""

from __future__ import annotations

import argparse
import json
import os
import queue
import secrets
import sys
import tempfile
import threading
import time
from importlib.metadata import version
from pathlib import Path
from unittest.mock import patch


def _peak_mib():
    import resource

    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return round(peak / (2**20 if sys.platform == "darwin" else 1024), 1)


def _bind_ipp_prices(network, settings):
    from project_templates import eh_ipp
    from services.commercial import lp_bindings, settlement_inputs

    prices = eh_ipp.price_shape("base")
    commercial = settings["commercial"]
    missing_export = lp_bindings.write_export_price(
        network, commercial["export_link"], prices
    )
    missing_import = lp_bindings.write_import_price(
        network, [commercial["poc_link"]], prices
    )
    if missing_export or missing_import:
        raise ValueError(
            f"IPP price alignment missed {missing_export} export and {missing_import} import hours"
        )
    settlement_inputs.write_reference_series(
        network,
        {
            settlement_inputs.contract_column(contract["id"]): (
                prices.to_numpy(),
                contract["reference_price"],
            )
            for contract in commercial["contracts"]
        },
        frame=settlement_inputs.REF_PRICE_ATTR,
    )


def _measured_worker_row(slot):
    """Run the production window in the spawned process after NetCDF loading."""
    import highspy

    from services.solver import process_uc

    threads = []
    run = highspy.Highs.run

    def observed(instance, *args, **kwargs):
        threads.append(instance.getOptionValue("threads")[1])
        return run(instance, *args, **kwargs)

    with patch.object(highspy.Highs, "run", observed):
        row = process_uc._row_in_worker(slot)
    row["worker_memory"] = {"peak_MiB": _peak_mib(), "threads": threads}
    return row


def measure(template, threads, full_year=False, check_worker=False):
    import highspy
    from pypsa.optimization.optimize import OptimizationAccessor

    from project_templates import eh_templates as templates
    from routers.projects import _solver_config_from_dict
    from services.solver_service import run_simulation
    from services.solver import process_uc
    from services.project_context import ProjectContext
    from services.pypsa_service import PyPSAService

    start = time.perf_counter()
    if template == "eh_site":
        from project_templates import eh_site

        params = eh_site.site_params({"site_type": "campus"})
        network = eh_site.build_eh_site(params)
        settings = eh_site.solver_config(params, network)
        island = eh_site.island_config(params)
    else:
        if full_year:
            from project_templates import eh_concentrator

            network = eh_concentrator.build_eh_concentrator_staged(
                templates, time_base="year"
            )
        else:
            network = templates.BUILDERS[template]()
        settings = templates.solver_config(template)
        island = templates.island_config(template)
    directory = os.environ["PROJECTS_ROOT"]
    Path(directory).mkdir(exist_ok=True)
    if template in templates.PRICE_SERIES:
        templates.PRICE_SERIES[template](Path(directory))
    if template == "eh_ipp_hybrid":
        _bind_ipp_prices(network, settings)
    if island is not None:
        (Path(directory) / templates.ISLAND_FILE).write_text(json.dumps(island))
    ctx = ProjectContext(network, storage_dir=directory)
    config = _solver_config_from_dict(settings)
    config.solver_options["threads"] = threads
    phases = {"template": time.perf_counter() - start, "build": 0.0, "solver": 0.0}
    observed = []
    windows = []
    solve_in_workers = process_uc._solve_in_workers

    def one_worker(n, cfg, options, slots, workers):
        with patch.object(process_uc, "_row_in_worker", _measured_worker_row):
            rows = solve_in_workers(n, cfg, options, slots, 1)
        for row in rows:
            windows.append((row["status"], row.pop("worker_memory")))
        return rows

    def timer(function, phase):
        def timed(instance, *args, **kwargs):
            if phase == "solver":
                observed.append(instance.getOptionValue("threads")[1])
            before = time.perf_counter()
            result = function(instance, *args, **kwargs)
            phases[phase] += time.perf_counter() - before
            return result

        return timed

    logs = queue.SimpleQueue()
    with (
        PyPSAService.solving_context(ctx),
        # Two selects the production subprocess path. Only one child is
        # started for the worker probe. The default keeps checks in-process.
        patch.object(
            process_uc, "check_workers", return_value=2 if check_worker else 1
        ),
        patch.object(process_uc, "_solve_in_workers", one_worker),
        patch.object(
            OptimizationAccessor,
            "create_model",
            timer(OptimizationAccessor.create_model, "build"),
        ),
        patch.object(highspy.Highs, "run", timer(highspy.Highs.run, "solver")),
    ):
        status, condition = run_simulation(
            config,
            network,
            threading.RLock(),
            threading.Event(),
            logs,
            state_update=lambda **kw: None,
        )
    phases["total"] = time.perf_counter() - start
    if (
        status != "ok"
        or condition != "optimal"
        or set(observed) != {threads}
        or not phases["build"]
    ):
        errors = []
        while not logs.empty():
            line = logs.get_nowait()
            if isinstance(line, str) and line.startswith("[VALIDATION] ERROR:"):
                errors.append(line)
        raise RuntimeError((status, condition, observed, phases, errors))
    result = {
        "template": template,
        "snapshots": len(network.snapshots),
        "stages": len(network.investment_periods) or 1,
        "threads": threads,
        "solves": len(observed),
        "peak_MiB": _peak_mib(),
        "seconds": {k: round(v, 3) for k, v in phases.items()},
        "versions": {k: version(k) for k in ("pypsa", "linopy", "highspy")},
    }
    if check_worker:
        worker_threads = [t for _, sample in windows for t in sample["threads"]]
        if (
            not windows
            or any(status != "ok" for status, _ in windows)
            or set(worker_threads) != {threads}
        ):
            raise RuntimeError(f"No verified worker measurement: {windows}")
        result["check_worker"] = {
            "peak_MiB": max(sample["peak_MiB"] for _, sample in windows),
            "windows": len(windows),
            "solves": len(worker_threads),
        }
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("template")
    parser.add_argument("--threads", type=int, choices=(1, 2, 4), required=True)
    parser.add_argument(
        "--check-worker",
        action="store_true",
        help="Measure a single spawned worker running the check windows",
    )
    parser.add_argument(
        "--concentrator-year",
        action="store_true",
        help="Use the full chronological year for the concentrator",
    )
    args = parser.parse_args()
    if args.concentrator_year and args.template != "eh_concentrator_staged":
        parser.error("--concentrator-year requires eh_concentrator_staged")
    with tempfile.TemporaryDirectory() as root:
        for key in (
            "PROJECTS_ROOT",
            "PYPSAGUI_APP_DATA_DIR",
            "LEGACY_ROOT",
            "FLAT_PROJECTS_ROOT",
        ):
            os.environ[key] = str(Path(root) / key)
        os.environ["DATABASE_URL"] = "sqlite+pysqlite:///:memory:"
        os.environ["SECRET_KEY"] = secrets.token_hex(32)
        for key in (
            "OPENBLAS_NUM_THREADS",
            "MKL_NUM_THREADS",
            "OMP_NUM_THREADS",
            "NUMEXPR_NUM_THREADS",
            "POLARS_MAX_THREADS",
        ):
            os.environ[key] = "1"
        print(
            json.dumps(
                measure(
                    args.template,
                    args.threads,
                    args.concentrator_year,
                    args.check_worker,
                )
            )
        )
