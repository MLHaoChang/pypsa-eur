"""Plans from before a run without a plan gave the earlier results back (E1-62).

A run in windows or period by period solves the study in parts and writes each part into the network as it goes. When a
later part ended without a plan, the network held the new results of the first parts beside the old ones of the rest.
`partial_dispatch.Watch` puts the earlier results back since; this module finds what was stored before: a plan that may
be such a mix (a solve rule), and a first run whose results cover only some of the hours.
"""

from __future__ import annotations

import pandas as pd

from services.solver import partial_dispatch
from services.solver.unsolved_hours import has_unsolved_hours

RULE = "earlier_results_stay_whole"
VERSION = 1

#: The mark on a network whose stored results had gaps. Not a plain value: PyPSA writes every plain attribute into a file
#: (a netCDF file refuses a True), and sets what a file holds.
GAPS = ("results for some hours",)


def touches(n, cfg) -> bool:
    """Whether the project is solved in parts. A plan from before this rule may be such a mix, and nothing stored with
    it says so."""
    from services.commercial.lp_bindings import effective_strategy

    years = bool(getattr(cfg, "multi_investment_periods", False))
    strategy = effective_strategy(
        getattr(cfg, "solve_strategy", None),
        sclopf=bool(getattr(cfg, "sclopf", False)),
        multi_period=years,
    )
    return strategy == "rolling" or (strategy == "myopic" and years)


def has_unreadable_results(network) -> bool:
    """Whether a stored result series is not numbers."""
    for component in network.components:
        status = component.defaults["status"]
        for attr, df in component.dynamic.items():
            result = attr in status.index and str(status[attr]).startswith("Output")
            if result and not all(dtype.kind in "biuf" for dtype in df.dtypes):
                return True
    return False


def empty_results(network) -> None:
    """Leave the network as one never solved."""
    for name, tables in partial_dispatch.output_series(network).items():
        for attr in tables:
            network.components[name].dynamic[attr] = pd.DataFrame(
                index=network.snapshots, columns=pd.Index([], name="name"), dtype=float
            )
    for c in network.components:
        # The sizes chosen and the shadow prices: what only a solve writes.
        for column in [k for k in c.static if k.endswith("_opt") or k.startswith("mu")]:
            if column in c.defaults.index:
                c.static[column] = 0.0
            else:
                del c.static[column]
    for attribute in partial_dispatch.RESULT_ATTRS:
        vars(network).pop(attribute, None)
    network._objective = network._objective_constant = None
    for key in ("vintage_results", partial_dispatch.KEY):
        network.meta.pop(key, None)


def drop_a_plan_with_gaps(network) -> bool:
    """Empty the results of a stored network when they cover only some of its hours (`unsolved_hours`) or cannot be
    read; whether they did."""
    unreadable = has_unreadable_results(network)
    if not (unreadable or has_unsolved_hours(network)):
        return False
    empty_results(network)
    if not unreadable:
        network._plan_with_gaps = GAPS
    return True


def had_gaps(network) -> bool:
    """Whether `drop_a_plan_with_gaps` emptied the results of this network, or of the one it is a copy of, and no solve
    since has a plan."""
    mark = getattr(network, "_plan_with_gaps", None)
    return isinstance(mark, tuple) and mark == GAPS
