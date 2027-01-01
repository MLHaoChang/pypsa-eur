"""HiGHS solves a model with whole-number decisions without its presolve (E1-39).

With presolve HiGHS can report a wrong optimum at gap 0 for such a model, or "infeasible" for one that has a plan.
1.14.0 did so in 18 of 10,200 runs (510 random on/off plants, 20 random seeds each, checked with a second solver).
1.16.1 is much better but not free of it: it calls ``random_plant_22000`` of ``tests/data/whole_numbers`` infeasible
at random seed 30, where a plan of 22,000 exists. A model without whole-number decisions keeps every setting: it has
no such search.

Without presolve 1.14.0 still gave too dear a plan for some plants of several modules: 12 of 1,600 random models with a
ramp limit, by up to 4.3 %, and 1 of 250 with only start and stop limits, by 0.03 %. 1.16.1 gives the lowest cost for
all of them, so a plan of such a plant from before it reads out of date (``MODULES_RULE``).

linopy builds every HiGHS model of the backend, PyPSA's too, so it is set there: ``install`` wraps
``linopy.solvers.Highs._solve`` once per process, when the package ``services.solver`` is imported. A module that
solves outside the package imports it; ``tests/test_whole_numbers.py`` fails for one that does not. ``gridspine``
runs without the backend and passes the option itself.
"""

from __future__ import annotations

import functools
import logging

import highspy
from linopy import solvers

logger = logging.getLogger(__name__)

#: The solve rule (`solve_rules`) that makes a plan solved with presolve read out of date.
RULE = "whole_numbers_without_presolve"
VERSION = 1
#: The one that does so for a plan that HiGHS before 1.16.1 made of a plant of several modules with a limit.
MODULES_RULE = "modules_with_limits_highs_1_16"
MODULES_VERSION = 1

_SIZED = (
    ("generators", "p_nom"),
    ("links", "p_nom"),
    ("storage_units", "p_nom"),
    ("stores", "e_nom"),
    ("lines", "s_nom"),
    ("transformers", "s_nom"),
)


def touches(n, cfg=None) -> bool:
    """Whether a solve of ``n`` takes whole-number decisions: units that switch on and off (a relaxed plan's are
    checked with them afterwards), or sizes in whole modules. Only HiGHS has the fault."""
    if not _solved_by_highs(cfg):
        return False
    for comp in ("generators", "links"):
        g = _active(getattr(n, comp))
        if "committable" in g and g["committable"].fillna(False).astype(bool).any():
            return True
    return sizes_in_modules(n)


def sizes_in_modules(n) -> bool:
    """Whether a solve of ``n`` chooses a size in whole modules."""
    for comp, size in _SIZED:
        g = _active(getattr(n, comp))
        if {f"{size}_mod", f"{size}_extendable"} <= set(g.columns):
            sized = g[f"{size}_extendable"].fillna(False).astype(bool)
            if (sized & (g[f"{size}_mod"].fillna(0.0) > 0)).any():
                return True
    return False


def touches_modules(n, cfg=None) -> bool:
    """Whether a solve of ``n`` has a plant that switches several modules, of a fixed size or sized by the solve, with
    a ramp, start or stop limit below their full output. A ramp limit alone can bring the fault about, and
    so can start and stop limits."""
    from services.solver import committable_ramp, module_units

    if not _solved_by_highs(cfg):
        return False
    for comp in committable_ramp.COMPONENTS:
        c = n.c[comp]
        names = module_units.several(_active(c.static))
        if names.empty:
            continue
        full = c.da["p_max_pu"].sel(name=names).max("snapshot").clip(min=1.0) - 1e-9
        limits = committable_ramp.unit_limits(n, c, names, say=False)[:4]
        if any(bool((limit < full).any()) for limit in limits):
            return True
    return False


def _solved_by_highs(cfg) -> bool:
    return str(getattr(cfg, "solver_name", None) or "highs").lower() == "highs"


def _active(g):
    return g[g["active"].fillna(True).astype(bool)] if "active" in g else g


def has_whole_numbers(h: highspy.Highs, model=None) -> bool:
    """Of the model loaded in ``h``; ``model`` is linopy's own, where there is one, and spares a copy of the rows."""
    if model is not None:
        return bool(
            len(model.binaries)
            + len(model.integers)
            + len(list(model.variables.semi_continuous))
        )
    continuous = highspy.HighsVarType.kContinuous
    return any(kind != continuous for kind in h.getLp().integrality_)


def switch_presolve_off(h: highspy.Highs) -> None:
    """Whatever was asked for: a presolve a user pins would bring the fault back."""
    h.setOptionValue("presolve", "off")
    _status, now = h.getOptionValue("presolve")
    if now != "off":
        raise RuntimeError(
            "HiGHS did not switch presolve off, which a solve with whole-number decisions needs."
        )
    logger.info("Whole-number decisions: HiGHS solves without presolve")


def install() -> None:
    plain = solvers.Highs._solve
    if getattr(plain, RULE, False):
        return

    @functools.wraps(plain)
    def solve(self, h, *args, **kwargs):
        if has_whole_numbers(h, getattr(self, "model", None)):
            switch_presolve_off(h)
        return plain(self, h, *args, **kwargs)

    setattr(solve, RULE, True)
    solvers.Highs._solve = solve
