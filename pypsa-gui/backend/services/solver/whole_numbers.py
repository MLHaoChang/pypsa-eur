"""Which solves take whole-number decisions (E1-39).

HiGHS 1.14.0 could report a wrong optimum at gap 0 for such a model, or "infeasible" for one that has a plan. So a plan
it made with presolve reads out of date (``RULE``), and every new one is solved a second time and compared
(``gridspine.second_solve``, switched on for the whole process when the package ``services.solver`` is imported).
A module that solves outside the package imports it; ``tests/test_whole_numbers.py`` fails for one that does not.
"""

from __future__ import annotations

#: The solve rule (`solve_rules`) that makes a plan solved with presolve read out of date.
RULE = "whole_numbers_without_presolve"
VERSION = 1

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
    solver = getattr(cfg, "solver_name", None) or "highs"
    if str(solver).lower() != "highs":
        return False
    for comp in ("generators", "links"):
        g = _active(getattr(n, comp))
        if "committable" in g and g["committable"].fillna(False).astype(bool).any():
            return True
    for comp, size in _SIZED:
        g = _active(getattr(n, comp))
        if {f"{size}_mod", f"{size}_extendable"} <= set(g.columns):
            sized = g[f"{size}_extendable"].fillna(False).astype(bool)
            if (sized & (g[f"{size}_mod"].fillna(0.0) > 0)).any():
                return True
    return False


def _active(g):
    return g[g["active"].fillna(True).astype(bool)] if "active" in g else g
