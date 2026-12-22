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
and its sizes and prices too (``Watch.keep_sizes``, ``nothing_written``).
"""

from __future__ import annotations

import copy

KEY = "assistant_solve_partial"
#: The input fingerprints a solve records: plain, then exact.
FINGERPRINTS = (
    "assistant_solve_input_fingerprint",
    "assistant_solve_exact_input_fingerprint",
)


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


class Watch:
    """
    Marks ``n`` when PyPSA assigns a solution to it, until ``close``.

    PyPSA has one place that writes a solution, ``n.optimize.assign_solution``,
    called per window by the rolling and myopic solves. Only this network's
    accessor is wrapped, so a copy's own solve never marks it.
    """

    def __init__(self, n) -> None:
        self._n = n
        self._complete = False
        self._sizes: dict = {}
        self._vintages = None
        _written[id(n)] = False
        accessor = n.optimize

        def assign_solution():
            note_write(n)
            return type(accessor).assign_solution(accessor)

        accessor.assign_solution = assign_solution

    def note(self) -> None:
        """A write outside PyPSA's assignment (the power flow)."""
        note_write(self._n)

    def remember_sizes(self) -> None:
        """Keep the last solve's sizes, before this solve's modelling changes touch them."""
        from services.solver.myopic import _NOM_TRIPLES

        for _, attr, nom in _NOM_TRIPLES:
            self._sizes[attr] = getattr(self._n, attr)[f"{nom}_opt"].copy()
        self._vintages = copy.deepcopy(self._n.meta.get("vintage_results"))

    def keep_sizes(self) -> None:
        """
        Put the remembered sizes back when this solve wrote nothing: undoing
        the modelling changes sums the vintages into ``*_nom_opt`` whether or
        not there was a solution.
        """
        if not nothing_written(self._n):
            return
        for attr, sizes in self._sizes.items():
            table = getattr(self._n, attr)
            sizes = sizes[sizes.index.isin(table.index)]
            table.loc[sizes.index, sizes.name] = sizes
        if self._vintages is None:
            self._n.meta.pop("vintage_results", None)
        else:
            self._n.meta["vintage_results"] = self._vintages

    def complete(self) -> None:
        """The solve succeeded: its whole dispatch is written."""
        self._complete = True
        self._n.meta.pop(KEY, None)

    def close(self) -> None:
        """
        Stop watching. The mark is set again: a stage inside the solve may
        have restored ``n.meta`` since (``operational_gap.reference``).
        """
        vars(self._n.optimize).pop("assign_solution", None)
        if not self._complete and not nothing_written(self._n):
            note_write(self._n)
        _written.pop(id(self._n), None)
