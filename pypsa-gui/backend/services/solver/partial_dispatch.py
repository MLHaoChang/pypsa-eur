# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
The results of the run before, kept until the new run has a plan, and the mark of a dispatch that is not whole.

A rolling or myopic solve writes one window or period at a time. When a later one fails, or the user aborts between
two, the network holds a mix of two solves, and the pages, the exports and the saved file showed it as one result.
``Watch`` remembers what the network held before the run and puts it back whole when the run ends without a plan; after
a first run there are no results (E1-62).

From the first write until then the recorded input fingerprints describe no dispatch on the network. They are gone, and
``KEY`` stands in ``n.meta`` (GridSpine coherence issue 01): a save or a copy in between keeps both facts, and so does a
network whose changes could not be undone or whose results could not be put back. A file saved with the mark reads out of
date until its next solve.
"""

from __future__ import annotations

import copy
import functools
import logging
from collections.abc import Callable

from pypsa.optimization.optimize import OptimizationAccessor

from services.solver import operational_gap

logger = logging.getLogger(__name__)

KEY = "assistant_solve_partial"
#: The input fingerprints a solve records: plain, then exact.
FINGERPRINTS = (
    "assistant_solve_input_fingerprint",
    "assistant_solve_exact_input_fingerprint",
)


#: The attributes of a network that describe its last solve; a save keeps the plain ones. ``_objective`` is what makes
#: a network read as solved.
RESULT_ATTRS = (
    "_objective",
    "_objective_constant",
    "_baseline_objective_constant",
    "_multi_invest",
    "_linearized_uc",
    "_myopic_period_objectives",
    "_pypsa_gui_objective_scale",
    "_solved_network_revision",
)
#: What to tell the user of the results after a run without a plan.
KEPT = "The results shown are still those of the earlier run."
NONE = "There are no results yet."
UNFINISHED = "The results here are incomplete, so do not use them. Run it again."

#: ``id(network)`` of each solve that holds its network's lock now. Not an attribute of the network, which a
#: save would export. The ``Watch`` holds the network, so its id is not reused meanwhile.
_watched: dict[int, Watch] = {}


def note_write(n) -> None:
    """The dispatch of ``n`` is about to change: no recorded solve describes it."""
    for key in FINGERPRINTS:
        n.meta.pop(key, None)
    n.meta[KEY] = True


def is_partial(n) -> bool:
    return bool((getattr(n, "meta", None) or {}).get(KEY))


def shown(n) -> str:
    """What to tell the user of the results on ``n`` after a run without a plan."""
    if not n.is_solved:
        return NONE
    return UNFINISHED if is_partial(n) else KEPT


def _assign_solution(original):
    @functools.wraps(original)
    def assign_solution(self):
        if id(self._n) in _watched:
            note_write(self._n)
        return original(self)

    return assign_solution


# PyPSA has one place that writes a solution, called per window by the rolling and myopic solves. Hooked on the
# class, not on the watched network: a copy would carry an instance's hook along, still bound to the original.
OptimizationAccessor.assign_solution = _assign_solution(
    OptimizationAccessor.assign_solution
)


def output_series(n) -> dict:
    """The series tables of ``n`` that are not inputs, by component and name."""
    from services.workflow_tools import _hashed_series

    out = {}
    for c in n.components:
        inputs = set(_hashed_series(c, unused=()))
        out[c.name] = {k: v for k, v in c.dynamic.items() if k not in inputs}
    return out


def _output_columns(n) -> dict:
    """The static columns of ``n`` that are not inputs, by component and name: the sizes and duals PyPSA writes and
    the app's own columns. Not the sub-networks, which PyPSA derives from the branches again."""
    out = {}
    for c in n.components:
        if c.name == "SubNetwork":
            continue
        status = c.defaults["status"].astype(str)
        inputs = set(status.index[status.str.contains("Input")]) | {"sub_network"}
        out[c.name] = {k: c.static[k].copy() for k in c.static if k not in inputs}
    return out


def _window_failed(gap) -> bool:
    return operational_gap.well_formed(gap) and bool(gap["windows"]["failed"])


class Watch:
    """
    Marks ``n`` when PyPSA assigns a solution to it, while the solve runs, and
    keeps the results it held before.

    A context entered inside the solve lock, before the LP chain is built: a
    solve told to stop may still hold the network when the next one starts,
    and building the chain and the model drops and rewrites records of the
    last run before there is a solution.
    """

    def __init__(self, n) -> None:
        self._n = n
        self._complete = self._back = False
        #: Undoes the modelling changes, once they stand; calling it again does nothing.
        self.undo: Callable[[], None] | None = None
        #: Writes the topology columns back as the user typed them.
        self.retype: Callable[[], None] | None = None
        #: Withdraws what the run published beside the network, once it did.
        self.unpublish: Callable[[], None] | None = None
        #: What to tell the user of the results, after a run without a plan.
        self.said: str | None = None

    def __enter__(self) -> Watch:
        n = self._n
        self._meta = copy.deepcopy(dict(n.meta))
        self._attrs = {k: copy.copy(vars(n)[k]) for k in RESULT_ATTRS if k in vars(n)}
        # Copies: a window writes into the tables in place.
        self._series = {
            name: {k: table.copy() for k, table in tables.items()}
            for name, tables in output_series(n).items()
        }
        self._columns = _output_columns(n)
        _watched[id(n)] = self
        return self

    def __exit__(self, kind, *_exc) -> None:
        """For every way out without a plan, before another run or reader can take the lock: undo the modelling
        changes, then put the earlier results back. Only when both went well may their fingerprints stand."""
        try:
            if self._complete and kind is None:
                return
            whole = True
            for step in (self.undo, self.retype, self.put_back, self.unpublish):
                try:
                    if step is not None:
                        step()
                except Exception:
                    whole = False
                    logger.exception("a run without a plan could not be undone")
            if not whole:
                note_write(self._n)
            self.said = shown(self._n)
        finally:
            _watched.pop(id(self._n), None)

    def note(self) -> None:
        """A write outside PyPSA's assignment (the power flow)."""
        note_write(self._n)

    def put_back(self) -> None:
        """
        Return the network to the remembered results, or to none. After the
        modelling changes are undone: undoing them sums the vintages into
        ``*_nom_opt`` whether or not there was a solution.
        """
        n = self._n
        if self._back:
            return
        for name, now in output_series(n).items():
            if name not in self._series:
                continue  # the sub-networks PyPSA found while it built the model
            before, tables = self._series[name], n.components[name].dynamic
            for key in now.keys() - before.keys():
                del tables[key]
            tables.update(before)
        for name, now in _output_columns(n).items():
            columns, table = self._columns[name], n.components[name].static
            for key in now.keys() - columns.keys():
                del table[key]
            for key, values in columns.items():
                values = values[values.index.isin(table.index)]
                table.loc[values.index, key] = values
        for key in RESULT_ATTRS:
            vars(n).pop(key, None)
        vars(n).update(self._attrs)
        gap = n.meta.get(operational_gap.GAP_KEY)
        n.meta.clear()
        n.meta.update(self._meta)
        # Which window failed stays, but not in place of the comparison that belongs to the earlier results.
        before = self._meta.get(operational_gap.GAP_KEY)
        if _window_failed(gap) and (before is None or _window_failed(before)):
            n.meta[operational_gap.GAP_KEY] = gap
        self._back = True

    def complete(self) -> None:
        """The solve succeeded: its whole dispatch is written. An error or a stop before the run leaves the lock still
        puts the earlier results back."""
        self._complete = True
        self._n.meta.pop(KEY, None)
        # This plan has no gaps (`earlier_results.had_gaps`).
        vars(self._n).pop("_plan_with_gaps", None)
