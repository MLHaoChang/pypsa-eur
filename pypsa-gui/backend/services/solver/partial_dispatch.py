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
and the rest of its results too (``Watch.keep_results``, ``nothing_written``).
"""

from __future__ import annotations

import copy
import functools

from pypsa.optimization.optimize import OptimizationAccessor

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

#: ``id(network)`` of each watched solve: whether it has written a solution yet. Not an attribute of the
#: network, which a save would export. The ``Watch`` holds the network, so its id is not reused meanwhile.
_written: dict[int, bool] = {}


def note_write(n) -> None:
    """The dispatch of ``n`` is about to change: no recorded solve describes it."""
    for key in FINGERPRINTS:
        n.meta.pop(key, None)
    n.meta[KEY] = True
    if id(n) in _written:
        _written[id(n)] = True


def is_partial(n) -> bool:
    return bool((getattr(n, "meta", None) or {}).get(KEY))


def nothing_written(n) -> bool:
    """True inside a solve that has written no solution: the results on ``n`` are the last solve's."""
    return _written.get(id(n)) is False


def _assign_solution(original):
    @functools.wraps(original)
    def assign_solution(self):
        if id(self._n) in _written:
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


class Watch:
    """
    Marks ``n`` when PyPSA assigns a solution to it, until ``close``.

    As a context, inside the solve lock, it remembers the results the network
    holds and puts them back when the solve wrote nothing: building the model
    drops and rewrites records of the last run before there is a solution.
    Create it before the LP chain is built, which already drops some.
    """

    def __init__(self, n) -> None:
        from services.solver import contingency_dispatch, firm_power, scuc

        self._n = n
        self._complete = False
        #: The modelling changes stand: ``keep_results`` waits for their undo.
        self.modelled = False
        self._meta: dict | None = None
        self._series: dict = {}
        self._sizes: dict = {}
        # The records the chain writes outside the lock, by name: another key may be an edit landing meanwhile.
        keys = (contingency_dispatch.META_KEY, firm_power.META_KEY, scuc.META_KEY)
        self._chain = {
            k: copy.deepcopy(n.meta[k]) if k in n.meta else _ABSENT for k in keys
        }
        self._attrs = {k: getattr(n, k, _ABSENT) for k in _RESULT_ATTRS}
        _written[id(n)] = False

    def __enter__(self) -> Watch:
        from services.solver.myopic import _NOM_TRIPLES

        meta = copy.deepcopy(dict(self._n.meta)) | self._chain
        self._meta = {k: v for k, v in meta.items() if v is not _ABSENT}
        self._series = _output_series(self._n)
        for _, attr, nom in _NOM_TRIPLES:
            self._sizes[attr] = getattr(self._n, attr)[f"{nom}_opt"].copy()
        return self

    def __exit__(self, *_exc) -> None:
        if not self.modelled:
            self.keep_results()

    def note(self) -> None:
        """A write outside PyPSA's assignment (the power flow)."""
        note_write(self._n)

    def keep_results(self) -> None:
        """
        Put the remembered results back when this solve wrote nothing. Call it
        once the modelling changes are undone: undoing them sums the vintages
        into ``*_nom_opt`` whether or not there was a solution.
        """
        n = self._n
        self.modelled = False
        if self._complete or not nothing_written(n):
            return
        if self._meta is not None:
            n.meta.clear()
        for key, value in (self._chain if self._meta is None else self._meta).items():
            n.meta.pop(key, None)
            if value is not _ABSENT:
                n.meta[key] = copy.deepcopy(value)
        for key, value in self._attrs.items():
            if value is not _ABSENT:
                setattr(n, key, value)
            elif key in vars(n):
                delattr(n, key)
        if self._meta is None:
            return  # refused before the lock: only the chain wrote
        for name, now in _output_series(n).items():
            before, tables = self._series[name], n.components[name].dynamic
            for key in now.keys() - before.keys():
                del tables[key]
            tables.update(before)
        for attr, sizes in self._sizes.items():
            table = getattr(n, attr)
            sizes = sizes[sizes.index.isin(table.index)]
            table.loc[sizes.index, sizes.name] = sizes

    def complete(self) -> None:
        """The solve succeeded: its whole dispatch is written."""
        self._complete = True
        self._n.meta.pop(KEY, None)

    def close(self) -> None:
        """
        Stop watching. The mark is set again: a stage inside the solve may
        have restored ``n.meta`` since (``operational_gap.reference``).
        """
        if self._meta is None:
            self.keep_results()
        elif not self._complete and not nothing_written(self._n):
            note_write(self._n)
        _written.pop(id(self._n), None)
