# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
The figures of the shipped templates, worked out as the app does it.

A bare ``n.optimize()`` on a template gives other figures: it leaves out the project's own solver settings
(discounting, inflation, limits) and its island file. Use this script for the before and after of a change.

Usage, from ``pypsa-gui/backend``::

    python tests/template_figures.py solve <out dir> [<template>,...]
    python tests/template_figures.py study <out dir> [<template>,...] [--draws 500] [--seed 0] [--stages a,b]

``solve`` writes per template ``<template>.json`` (costs, CO2, energy and the sizes built) and the solved network
``<template>.nc``. ``study`` runs the Energy Hub study and writes ``<template>.study.json`` with its whole report.
The hours without supply and their 95 % range are ``lole_h_per_year`` and ``lole_ci`` of its certification.
Each file starts with where it came from: the commit, whether files were changed on top, the defaults pack and, for
a study, the draws and the seed. Without a template it takes all of them.

It is not a test, so its name keeps it out of the suite; it runs through pytest only for the clean backend that the
tests' fixtures give.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import pathlib
import queue
import subprocess
import sys
import threading
import time

import pytest

BACKEND = pathlib.Path(__file__).resolve().parents[1]
STAGES = "apply_pack,ens_solve,mc_certify,assemble"


def _git(*args) -> str:
    # Only the end is trimmed: a line of `git status --short` may start with a blank.
    return subprocess.run(
        ["git", *args], cwd=BACKEND, capture_output=True, text=True, check=True
    ).stdout.rstrip()


def _origin(tid: str) -> dict:
    from project_templates import eh_templates as T

    return {
        "template": tid,
        "commit": _git("rev-parse", "HEAD"),
        "changed_files": [x[3:] for x in _git("status", "--short").splitlines()],
        "defaults_pack": T.TEMPLATE_PACK_VERSION,
    }


def _write(name: str, data: dict) -> None:
    out = pathlib.Path(os.environ["FIGURES_OUT"])
    (out / name).write_text(json.dumps(data, indent=1, default=str))


def _read(answer):
    return json.loads(answer.body) if getattr(answer, "body", None) else answer


@contextlib.contextmanager
def open_as_project(tid, client, bound_ctx, monkeypatch, tmp_path):
    """The template as a project that the app has made from it: yields ``(network, settings)``.

    The app's own route does it, so prices are bound as in the app
    (``_bind_template_solver_config``): a template that sells or buys at a price series
    cannot be solved without. Inside the block the new project is the one that services
    read. The island file is read without its cuts, as ``tests.test_eh_staged_hubs._open``
    reads it.
    """
    import routers.simulation as sim_router
    from project_templates import eh_templates as T
    from services.adequacy.island_config import SIDECAR_NAME, load_island_config
    from services.pypsa_service import PyPSAService
    from services.solver import island as I

    made = client.post(f"/api/projects/from_template/{tid}", params={"name": tid})
    assert made.status_code == 200, (tid, made.text)
    issues = made.json().get("solver_config_issues", [])
    assert issues == [], (tid, issues)
    if tid in T.ISLAND_CONFIG:
        (tmp_path / SIDECAR_NAME).write_text(json.dumps(T.ISLAND_CONFIG[tid]))
        isl = load_island_config(tmp_path / SIDECAR_NAME)
        isl["cuts"] = []
        monkeypatch.setattr(I, "load_project_island", lambda: isl)
    with bound_ctx(client):  # after the create: the route made a new project
        yield PyPSAService.get_network(), sim_router._state["solver_config"]


def test_solve(tid, client, tmp_projects_dir, bound_ctx, monkeypatch, tmp_path):
    start = time.time()
    with open_as_project(tid, client, bound_ctx, monkeypatch, tmp_path) as (n, cfg):
        _solve_and_write(tid, n, cfg, start)


def _solve_and_write(tid, n, cfg, start):
    import routers.results as R
    from services.pypsa_service import PyPSAService
    from services.solver_service import run_simulation

    status, cond = run_simulation(
        cfg, n, PyPSAService.get_lock(), threading.Event(), queue.SimpleQueue()
    )
    assert status in ("ok", "optimal"), (tid, status, cond)
    periods = len(n.investment_periods) > 0
    energy = n.generators_t.p.mul(n.snapshot_weightings.generators, axis=0)
    years = 1.0
    if periods:
        per = n.investment_period_weightings.years
        years = float(per.sum())
        energy = energy.mul([per[y] for y in n.snapshots.get_level_values(0)], axis=0)
    built = {}
    for c, a in (
        ("generators", "p_nom"),
        ("links", "p_nom"),
        ("storage_units", "p_nom"),
        ("stores", "e_nom"),
    ):
        df = getattr(n, c)
        if len(df):
            new = df.loc[df[f"{a}_extendable"].astype(bool), f"{a}_opt"]
            built[c] = new.astype(float).round(3).to_dict()
    _write(
        f"{tid}.json",
        {
            **_origin(tid),
            "basis": f"sum over {years:g} years" if periods else "a year",
            "cost_total": _read(R.get_cost_breakdown()).get("total"),
            "co2_t": _read(R.get_emissions()).get("total_tCO2"),
            "mwh": energy.sum().round(1).to_dict(),
            "built": built,
            "seconds": round(time.time() - start),
        },
    )
    n.export_to_netcdf(pathlib.Path(os.environ["FIGURES_OUT"]) / f"{tid}.nc")


def test_study(tid, client, tmp_projects_dir, bound_ctx, monkeypatch, tmp_path):
    start = time.time()
    with open_as_project(tid, client, bound_ctx, monkeypatch, tmp_path) as (n, cfg):
        _study_and_write(tid, n, cfg, start)


def _study_and_write(tid, n, cfg, start):
    from models import energy_hub as M
    from project_templates import eh_templates as T
    from services.adequacy import eh_study
    from services.pypsa_service import PyPSAService

    draws, seed = int(os.environ["FIGURES_DRAWS"]), int(os.environ["FIGURES_SEED"])
    pack = getattr(M, f"default_{T.TEMPLATE_META[tid]['recommended_archetype']}_pack")()
    report = eh_study.run_eh_study(
        n,
        pack.model_copy(update={"mc_draws": draws, "mc_seed": seed}),
        cfg,
        lock=PyPSAService.get_lock(),
        stop_event=threading.Event(),
        log_queue=queue.SimpleQueue(),
        stages=tuple(os.environ["FIGURES_STAGES"].split(",")),
    )
    _write(
        f"{tid}.study.json",
        {
            **_origin(tid),
            "draws": draws,
            "seed": seed,
            "report": report.model_dump(mode="json"),
            "seconds": round(time.time() - start),
        },
    )


def pytest_generate_tests(metafunc):
    metafunc.parametrize("tid", os.environ["FIGURES_TEMPLATES"].split(","))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("what", choices=("solve", "study"))
    ap.add_argument("out", type=pathlib.Path)
    ap.add_argument("templates", nargs="?", default="")
    ap.add_argument("--draws", type=int, default=500)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--stages", default=STAGES)
    a = ap.parse_args(argv)
    sys.path[:0] = [str(BACKEND), str(BACKEND.parents[1])]
    from project_templates import eh_templates as T

    tids = a.templates.split(",") if a.templates else sorted(T.BUILDERS)
    if unknown := sorted(set(tids) - set(T.BUILDERS)):
        ap.error(
            f"no template {', '.join(unknown)}; there are {', '.join(sorted(T.BUILDERS))}"
        )
    a.out.mkdir(parents=True, exist_ok=True)
    os.environ |= {
        "FIGURES_OUT": str(a.out.resolve()),
        "FIGURES_TEMPLATES": ",".join(tids),
        "FIGURES_DRAWS": str(a.draws),
        "FIGURES_SEED": str(a.seed),
        "FIGURES_STAGES": a.stages,
    }
    os.chdir(BACKEND)
    return pytest.main(["-q", "-p", "no:cacheprovider", f"{__file__}::test_{a.what}"])


if __name__ == "__main__":
    raise SystemExit(main())
