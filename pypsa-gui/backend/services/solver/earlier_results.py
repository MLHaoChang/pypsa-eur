"""The results of the run before, kept until the new run has a plan (E1-62).

A run in windows or period by period solves the study in parts and writes each part into the network as it goes. When a
later part ends without a plan, the network held the new results of the first parts beside the old ones of the rest, and
the pages, the exports and the saved file showed that mix as one result.

`take` remembers what the solver writes before the run starts; `put_back` returns the network to it, as a solve in one
go that finds no plan leaves it: the earlier results whole, or none.
"""

from __future__ import annotations

import copy

import pandas as pd

from services.solver import operational_gap

#: What a run writes on the network besides its tables. ``_objective`` is what makes a network read as solved.
_ATTRIBUTES = (
    "_objective",
    "_objective_constant",
    "_baseline_objective_constant",
    "_myopic_period_objectives",
    "_multi_invest",
)
#: What a run without a plan keeps of its own in ``n.meta``: which window failed.
_OWN_RECORDS = (operational_gap.GAP_KEY,)

RULE = "earlier_results_stay_whole"
VERSION = 1

KEPT = "The results shown are still those of the earlier run."
NONE = "This run has no results, and there are none of an earlier run."


def _varying(component) -> list[str]:
    """The tables over time that a solve writes: all that are no input, also those of the app's own variables."""
    status = component.defaults["status"]
    return [
        attr
        for attr in component.dynamic
        if not str(status.get(attr, "Output")).startswith("Input")
    ]


def _fixed(component) -> list[str]:
    """The columns of the asset table that a solve writes: the sizes chosen and the shadow prices of fixed limits.
    Not the electrical parts of the network (``sub_network`` and the like): they follow from the inputs."""
    return [
        c for c in component.static.columns if c.endswith("_opt") or c.startswith("mu")
    ]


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


def drop_a_plan_with_gaps(network) -> bool:
    """Empty the results of a stored network whose last run ended without a plan for all hours; whether it did
    (`gridspine.producers.unsolved_hours`)."""
    from gridspine.producers.unsolved_hours import has_unsolved_hours

    if not has_unsolved_hours(network):
        return False
    empty = Earlier.__new__(Earlier)
    empty.none_of(network)
    empty.put_back(network)
    network._plan_with_gaps = True
    return True


class Earlier:
    """The results on a network before a run."""

    def __init__(self, network):
        self.any = bool(network.is_solved)
        self._attributes = {
            a: copy.copy(vars(network)[a]) for a in _ATTRIBUTES if a in vars(network)
        }
        # Copies: a window writes into the tables in place.
        self._varying = {
            c.name: {a: c.dynamic[a].copy() for a in _varying(c)}
            for c in network.components
        }
        self._fixed = {c.name: c.static[_fixed(c)].copy() for c in network.components}
        self._meta = copy.deepcopy(dict(network.meta))
        #: Set once the run has a plan and publishes its own records: a stop after that has to undo those too.
        self.published = False
        self._done = False

    def none_of(self, network) -> None:
        """No results: what ``network`` holds before its first run."""
        self.any = self._done = self.published = False
        self._attributes = {"_objective": None, "_objective_constant": None}
        self._meta = {k: v for k, v in network.meta.items() if k != "vintage_results"}
        self._varying = {}
        self._fixed = {
            c.name: pd.DataFrame(
                0.0,
                index=c.static.index,
                columns=[x for x in _fixed(c) if x in c.defaults.index],
            )
            for c in network.components
        }

    def put_back(self, network) -> str:
        """Return ``network`` to these results, once the run's other changes are undone; what to tell the user."""
        if self._done:
            return KEPT if self.any else NONE
        for c in network.components:
            tables = self._varying.get(c.name, {})
            for attr in _varying(c):
                if attr in tables:
                    c.dynamic[attr] = tables[attr]
                else:
                    c.dynamic[attr] = pd.DataFrame(
                        index=network.snapshots,
                        columns=pd.Index([], name="name"),
                        dtype=float,
                    )
            columns = self._fixed.get(c.name, pd.DataFrame())
            for column in _fixed(c):
                if column in columns:
                    c.static[column] = columns[column].reindex(c.static.index)
                else:
                    del c.static[column]
        for attribute in _ATTRIBUTES:
            if attribute in self._attributes:
                setattr(network, attribute, self._attributes[attribute])
            else:
                vars(network).pop(attribute, None)
        # The scale of the failed run's own objective, set before the results were remembered.
        vars(network).pop("_pypsa_gui_objective_scale", None)
        own = {k: network.meta[k] for k in _OWN_RECORDS if k in network.meta}
        network.meta.clear()
        network.meta.update({**self._meta, **own})
        self._done = True
        return KEPT if self.any else NONE
