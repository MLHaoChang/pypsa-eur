# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
The mark of a solve that ended part-way through writing its dispatch.

A rolling or myopic solve writes one window or period at a time. When a later
one fails, or the user aborts between two, the network holds a mix of two
solves. The recorded input fingerprints still describe the older one, so
undoing the edit would make them match again (GridSpine coherence issue 01).
From the first write until the solve succeeds, the fingerprints are gone and
``KEY`` stands in ``n.meta``; a save keeps both facts.

A solve that fails before writing anything leaves the last run's record alone,
and the rest of its results too (``Watch.keep_results``).
"""

from __future__ import annotations

import copy
import functools
import logging
from collections.abc import Callable

from pypsa.optimization.optimize import OptimizationAccessor

logger = logging.getLogger(__name__)

KEY = "assistant_solve_partial"
#: The input fingerprints a solve records: plain, then exact.
FINGERPRINTS = (
    "assistant_solve_input_fingerprint",
    "assistant_solve_exact_input_fingerprint",
)


#: The attributes of a network that describe its last solve; a save keeps the plain ones.
_RESULT_ATTRS = (
    "_objective",
    "_objective_constant",
    "_baseline_objective_constant",
    "_multi_invest",
    "_linearized_uc",
    "_myopic_period_objectives",
    "_pypsa_gui_objective_scale",
)
_ABSENT = object()

#: ``id(network)`` of each solve that holds its network's lock now. Not an attribute of the network, which a
#: save would export. The ``Watch`` holds the network, so its id is not reused meanwhile.
_watched: dict[int, Watch] = {}


def note_write(n) -> None:
    """The dispatch of ``n`` is about to change: no recorded solve describes it."""
    for key in FINGERPRINTS:
        n.meta.pop(key, None)
    n.meta[KEY] = True
    if id(n) in _watched:
        _watched[id(n)].wrote = True


def is_partial(n) -> bool:
    return bool((getattr(n, "meta", None) or {}).get(KEY))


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


def _output_series(n) -> dict:
    """The series tables of ``n`` that are not inputs, by component and name. By reference: a solve that writes
    nothing replaces or drops such a table, it never fills one in place."""
    from services.workflow_tools import _hashed_series

    out = {}
    for c in n.components:
        inputs = set(_hashed_series(c))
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


class Watch:
    """
    Marks ``n`` when PyPSA assigns a solution to it, while the solve runs.

    A context entered inside the solve lock, before the LP chain is built: a
    solve told to stop may still hold the network when the next one starts.
    It remembers the results the network holds and puts them back when the
    solve wrote nothing: building the chain and the model drops and rewrites
    records of the last run before there is a solution.
    """

    def __init__(self, n) -> None:
        self._n = n
        self._complete = False
        self.wrote = False
        #: Undoes the modelling changes, once they stand; calling it again does nothing.
        self.undo: Callable[[], None] | None = None

    def __enter__(self) -> Watch:
        n = self._n
        self._meta = copy.deepcopy(dict(n.meta))
        self._attrs = {k: getattr(n, k, _ABSENT) for k in _RESULT_ATTRS}
        self._series = _output_series(n)
        self._columns = _output_columns(n)
        _watched[id(n)] = self
        return self

    def __exit__(self, *_exc) -> None:
        """Undo what a solve that raised left standing, before another can take the lock. The mark is set again: a
        stage inside the solve may have restored ``n.meta`` since (``operational_gap.reference``)."""
        try:
            if self.undo is not None:
                try:
                    self.undo()
                except Exception:
                    # The solve's own handler tries again and says so in its log.
                    logger.exception("modelling restore failed")
            self.keep_results()
            if self.wrote and not self._complete:
                note_write(self._n)
        finally:
            _watched.pop(id(self._n), None)

    def note(self) -> None:
        """A write outside PyPSA's assignment (the power flow)."""
        note_write(self._n)

    def keep_results(self) -> None:
        """
        Put the remembered results back when this solve wrote nothing. After
        the modelling changes are undone: undoing them sums the vintages into
        ``*_nom_opt`` whether or not there was a solution.
        """
        n = self._n
        if self._complete or self.wrote:
            return
        n.meta.clear()
        n.meta.update(self._meta)
        for key, value in self._attrs.items():
            if value is not _ABSENT:
                setattr(n, key, value)
            elif key in vars(n):
                delattr(n, key)
        for name, now in _output_series(n).items():
            if name not in self._series:
                continue  # the sub-networks PyPSA found while it built the model
            before, tables = self._series[name], n.components[name].dynamic
            for key in now.keys() - before.keys():
                del tables[key]
            tables.update(before)
        for name, columns in self._columns.items():
            table = n.components[name].static
            for key, values in columns.items():
                values = values[values.index.isin(table.index)]
                table.loc[values.index, key] = values

    def complete(self) -> None:
        """The solve succeeded: its whole dispatch is written."""
        self._complete = True
        self._n.meta.pop(KEY, None)
