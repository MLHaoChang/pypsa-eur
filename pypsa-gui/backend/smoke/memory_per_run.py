"""Measure one shipped solve per fresh process (Linux/macOS).

Example: python -m smoke.memory_per_run eh_datacenter --threads 1
Use an external memory limit and wall timeout on unfamiliar hardware.
"""

from __future__ import annotations

import argparse
import json
import os
import queue
import resource
import secrets
import sys
import tempfile
import threading
import time
from importlib.metadata import version
from pathlib import Path
from unittest.mock import patch


def measure(template, threads, full_year=False):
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
        settings = eh_site.solver_config(params)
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
    if island is not None:
        (Path(directory) / templates.ISLAND_FILE).write_text(json.dumps(island))
    ctx = ProjectContext(network, storage_dir=directory)
    config = _solver_config_from_dict(settings)
    config.solver_options["threads"] = threads
    phases = {"template": time.perf_counter() - start, "build": 0.0, "solver": 0.0}
    observed = []

    def timer(function, phase):
        def timed(instance, *args, **kwargs):
            if phase == "solver":
                observed.append(instance.getOptionValue("threads")[1])
            before = time.perf_counter()
            result = function(instance, *args, **kwargs)
            phases[phase] += time.perf_counter() - before
            return result

        return timed

    with (
        PyPSAService.solving_context(ctx),
        # Keep all check windows in the measured process. Child RSS and
        # solver calls would otherwise be absent from these counters.
        patch.object(process_uc, "check_workers", return_value=1),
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
            queue.SimpleQueue(),
            state_update=lambda **kw: None,
        )
    phases["total"] = time.perf_counter() - start
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    if (
        status != "ok"
        or condition != "optimal"
        or set(observed) != {threads}
        or not phases["build"]
    ):
        raise RuntimeError((status, condition, observed, phases))
    return {
        "template": template,
        "snapshots": len(network.snapshots),
        "stages": len(network.investment_periods) or 1,
        "threads": threads,
        "solves": len(observed),
        "peak_MiB": round(peak / (2**20 if sys.platform == "darwin" else 1024), 1),
        "seconds": {k: round(v, 3) for k, v in phases.items()},
        "versions": {k: version(k) for k in ("pypsa", "linopy", "highspy")},
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("template")
    parser.add_argument("--threads", type=int, choices=(1, 2, 4), required=True)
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
        print(json.dumps(measure(args.template, args.threads, args.concentrator_year)))
