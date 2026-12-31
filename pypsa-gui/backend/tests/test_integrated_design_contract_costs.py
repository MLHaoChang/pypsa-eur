# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The contracts, tariffs and price series of a project count in the design run as they do in the project's own
optimisation (integrated design, issue 40): the same sizes cost the same a year, on every template the run accepts."""

from __future__ import annotations

import dataclasses
import queue
import shutil
import threading
import types

import pytest

from project_templates import eh_templates as T
from routers import projects
from services.integrated_design import contracts as C
from services.integrated_design import engine, inputs, job
from services.pypsa_service import ProjectContext, PyPSAService
from services.solver_service import SolverConfig, run_simulation
from tests import _year_base
from tests.test_eh_ipp import _bind_prices

HYBRID = "eh_ipp_hybrid"
#: With these the run starts. The hybrid plant has no load, so it is refused as shipped; here it has one of its own.
RUN = ["eh_datacenter", "eh_h2_hub", HYBRID, "eh_microgrid"]
GOAL = C.Goal(C.CAPEX, (C.Target("lole", C.ALL_LOAD, "<=", 10.0, "h/yr", C.Source(C.ASSUMED, "a test")),))  # fmt: skip


def project(template, load=True):
    """The network and the settings of a new project from ``template``, its price series bound."""
    n, cfg = _year_base.build_for_solve(T, template), T.solver_config(template)
    if template == HYBRID:
        _bind_prices(n, cfg)
        # Without its prices nothing on this site has a cost, and there would be nothing to optimise.
        n.generators.loc["pv_plant", "marginal_cost"] = 1.0
        if load:
            n.add("Load", "own use", bus="poi", p_set=2.0)
    return n, SolverConfig(**cfg)


def read(template, n, cfg, folder):
    shutil.copytree(projects._PROJECT_TEMPLATES_DIR / template, folder / "project")
    ctx = ProjectContext(network=n, storage_dir=str(folder / "project"))
    ctx.solver_state["solver_config"] = cfg
    taken = inputs.take(ctx, folder / "project", folder / "run")
    engine.refuse(taken.network, GOAL)
    run = types.SimpleNamespace(stopped=lambda: False, stop=threading.Event())
    return engine.read_site(taken, folder / "run", GOAL, run)


def own_cost(n, cfg, folder):
    """EUR a year of the project's own optimisation, with what it may build fixed at the least it must build."""
    for table, component, nom in (
        ("generators", "Generator", "p_nom"),
        ("storage_units", "StorageUnit", "p_nom"),
        ("links", "Link", "p_nom"),
        ("stores", "Store", "e_nom"),
    ):
        frame = getattr(n, table)
        for x in frame.index[frame[f"{nom}_extendable"].astype(bool)]:
            if least := float(frame.at[x, f"{nom}_min"]):
                frame.at[x, nom] = least
                frame.at[x, f"{nom}_extendable"] = False
            else:
                n.remove(component, x)
    ctx = PyPSAService.build_context()
    ctx.storage_dir, ctx.network = str(folder), n
    ctx.solver_state["solver_config"] = cfg
    log = queue.SimpleQueue()
    with PyPSAService.solving_context(ctx):
        ended = run_simulation(cfg, n, ctx.mutation_lock, threading.Event(), log)
    assert ended == ("ok", "optimal"), [log.get() for _ in range(log.qsize())][-5:]
    # One year in each of these templates.
    assert n.snapshot_weightings.objective.sum() == pytest.approx(8760)
    return float(n.objective)


def terms(cfg, which):
    """The settings with the terms of the project, with none, or with contracts that the plants are run by."""
    own = cfg.commercial
    if which == "steering":
        # Bought by the site and paid for each MWh, not settled after the solve as the shipped ones are.
        more = dict(
            changes_dispatch=True,
            settlement="physical",
            suspend_on_negative_price=None,
            seller="a wind farm",
            buyer=own["site_party"],
        )
        steering = [{**c, **more} for c in own["contracts"]]
        own = {**own, "contracts": steering}
    return dataclasses.replace(cfg, commercial=None if which == "none" else own)


@pytest.mark.parametrize(
    "template, which",
    [*((x, which) for x in RUN for which in ("own", "none")), (HYBRID, "steering")],
)
def test_the_same_sizes_cost_what_the_projects_own_optimisation_says(template, which, tmp_path):  # fmt: skip
    n, cfg = project(template)
    cfg = terms(cfg, which)
    found = engine.Judge(read(template, n, cfg, tmp_path)).baseline
    assert found.state == C.SERVED
    m, _ = project(template)
    assert found.running_eur == pytest.approx(own_cost(m, cfg, tmp_path / "run"), rel=1e-6, abs=1.0)  # fmt: skip


@pytest.mark.parametrize("template", sorted(T.BUILDERS))
def test_the_run_accepts_these_templates(template, tmp_path):
    """A template that is accepted later belongs in ``RUN``."""
    n, cfg = project(template, load=False)
    if template in RUN and template != HYBRID:
        assert read(template, n, cfg, tmp_path).loads_mwh
        return
    why = "no electrical load" if template == HYBRID else "in stages"
    with pytest.raises(job.Refused, match=why):
        read(template, n, cfg, tmp_path)
