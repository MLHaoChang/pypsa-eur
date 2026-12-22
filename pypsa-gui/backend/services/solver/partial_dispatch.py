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

A solve that fails before writing anything leaves the last run's record alone.
"""

from __future__ import annotations

KEY = "assistant_solve_partial"
_FINGERPRINTS = (
    "assistant_solve_input_fingerprint",
    "assistant_solve_exact_input_fingerprint",
)


def note_write(n) -> None:
    """The dispatch of ``n`` is about to change: no recorded solve describes it."""
    for key in _FINGERPRINTS:
        n.meta.pop(key, None)
    n.meta[KEY] = True


def is_partial(n) -> bool:
    return bool((getattr(n, "meta", None) or {}).get(KEY))


class Watch:
    """
    Marks ``n`` when PyPSA assigns a solution to it, until ``close``.

    PyPSA has one place that writes a solution, ``n.optimize.assign_solution``,
    called per window by the rolling and myopic solves. Only this network's
    accessor is wrapped, so a copy's own solve never marks it.
    """

    def __init__(self, n) -> None:
        self._n = n
        self._wrote = False
        accessor = n.optimize

        def assign_solution():
            self.note()
            return type(accessor).assign_solution(accessor)

        accessor.assign_solution = assign_solution

    def note(self) -> None:
        """A write outside PyPSA's assignment (the power flow)."""
        self._wrote = True
        note_write(self._n)

    def complete(self) -> None:
        """The solve succeeded: its whole dispatch is written."""
        self._wrote = False
        self._n.meta.pop(KEY, None)

    def close(self) -> None:
        """
        Stop watching. The mark is set again: a stage inside the solve may
        have restored ``n.meta`` since (``operational_gap.reference``).
        """
        vars(self._n.optimize).pop("assign_solution", None)
        if self._wrote:
            note_write(self._n)
