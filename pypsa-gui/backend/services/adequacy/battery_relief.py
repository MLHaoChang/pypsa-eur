# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""When a battery counts in the outage simulation (BATTERY-RELIEF-1 and -2).

While a grid connection is in service, a battery relieves it after a failure only through an automatic control the
project states, with its own chance to fail. Otherwise the battery gives what it would have given in that hour without
the failure (planned use, such as peak shaving) and the rest is held. With no connection in service it counts as ever.

``Relief`` is that decision, one step at a time, for the site's own balance in ``mc._simulate_blocks`` and
``mc_zonal.simulate_zonal_blocks``. Both say which connections are in service and what would be missing without a
failure; the dispatch itself stays theirs. The rule and its conditions B1 to B13: ``.scratch/battery-relief/plan.md``.

Which battery covers the planned use (E4-60, GK A2): the one more likely to be no help in a failure, so that the others
stay free for it. First those without a control, then by the control's failure on demand, the highest first; equal ones
share by power. That order holds in every step where the site has batteries with and without a control, and where every
one has a control, while one of them has not started. Anywhere else the fullest goes first, as ever.
"""

from __future__ import annotations

import math
import zlib
from dataclasses import dataclass

import numpy as np

from services.adequacy.rare_outages import quoted

#: The spawn key the controls' streams sit under, far past any child ``spawn`` gives, like ``mc._POCKET_STREAM_KEY``.
_CONTROL_STREAM_KEY = 0x0BA77E1


@dataclass(frozen=True)
class ReliefControl:
    """A stated automatic control: the connections it watches, how fast it starts the battery and the chance that it
    does not when it is needed. Only a complete statement becomes one."""

    protects: tuple[str, ...]
    response_s: float
    failure_on_demand: float

    def __post_init__(self):
        if not self.protects:
            raise ValueError("a control names the connections it watches")
        if not (math.isfinite(self.response_s) and self.response_s > 0.0):
            raise ValueError("a control's start time must be above 0 s")
        if not 0.0 <= self.failure_on_demand <= 1.0:
            raise ValueError("a control's chance to fail must lie in [0, 1]")


@dataclass(frozen=True)
class Split:
    """One step's deficit, shared by two passes over the site's batteries (B3): all of them serve ``first``, then the
    ``free`` ones, with the power they have left, serve ``rest``. What ``rest`` leaves is held. ``mixed``: the draws
    in which the two passes differ, where two batteries may trade places without end inside a step. ``turns``: in the
    draws ``fixed``, a deficit in ``first`` goes to the batteries in this order, not to the fullest first (E4-60)."""

    first: (
        np.ndarray
    )  # (draws,): the deficit, or the planned part of it; a surplus stays negative
    rest: np.ndarray  # (draws,)
    free: np.ndarray  # (S, draws) bool
    mixed: np.ndarray  # (draws,) bool
    turns: np.ndarray | None = None  # (S,): 0 goes first; equal ones share by power
    fixed: np.ndarray | None = None  # (draws,) bool


class BatteryOrderUnknown(ValueError):
    """E4-60: with the batteries without a control first, the planned use alone would be short, so the hours would
    depend on an order nobody stated. Every reader shows this as "not decided" with the text, never as an error, 0 h or
    a missed goal. ``names``: the batteries with a control."""

    def __init__(self, names):
        names = list(names)
        one = len(names) == 1
        #: For a note that has little room.
        self.short = (
            f"Reliability goal not decided: only some batteries of this site react to a failure by themselves ({quoted(names)}). If the "
            "others cover the planned use first, they run empty too early, and some demand stays uncovered even when "
            "nothing fails. The app can't tell which battery would then be left for a failure, so it gives no hours "
            "without supply. To get a result, clear “Automatic overload control” on "
            f"{'that battery' if one else 'these batteries'}."
        )
        super().__init__(
            f"{self.short} All batteries then count for planned use only, which is on the safe side."
        )


def _built(p_nom) -> np.ndarray:
    """Which batteries are there: a size left over by the solver is none."""
    from services.adequacy.mc import SHORTFALL_TOL

    return np.asarray(p_nom) > SHORTFALL_TOL


def refuse_worse_order(inputs, missing) -> None:
    """Raise ``BatteryOrderUnknown`` where the batteries without a control, going first, would leave more of the planned
    use uncovered than the fullest going first. ``missing(by_level)``: the MWh short in the hours of ``inputs`` with
    nothing out, in either order."""
    from services.adequacy.mc import SHORTFALL_TOL

    if inputs.connection_unknown or not (inputs.import_idx or inputs.import_firm):
        return
    built = [s for s in inputs.storage if _built(s.p_nom_mw)]
    controlled = [s.name for s in built if s.control is not None]
    if 0 < len(controlled) < len(built):
        least = missing(True)
        if missing(False) > least + max(SHORTFALL_TOL, 1e-9 * least):
            raise BatteryOrderUnknown(controlled)


class Relief:
    """The batteries' treatment along one simulation call.

    ``stores``: the run's ``StorageSpec``s. ``connections``: the names of the site's grid connections, in the order of
    ``up``'s rows. ``unknown``: the app cannot tell which connection limits the site, so one counts as in service in
    every step (B5). ``use_controls=False`` holds the controlled batteries too (the figure without the control).
    ``order_by_level``: the fullest battery always covers the planned use first (``refuse_worse_order``)."""

    def __init__(
        self,
        stores,
        connections,
        *,
        seed,
        draws: int,
        unknown: bool = False,
        use_controls: bool = True,
        order_by_level: bool = False,
    ):
        self.order_by_level = bool(order_by_level)
        self.unknown = bool(unknown)
        self.draws = int(draws)
        self.names = tuple(connections)
        self.controls = (
            {s.name: s.control for s in stores if s.control is not None}
            if use_controls
            else {}
        )
        base = (
            seed
            if isinstance(seed, np.random.SeedSequence)
            else np.random.SeedSequence(seed)
        )
        # One number per step, draw and battery, drawn whether or not it is needed (B6): another design or an ELCC
        # run keeps the same starts.
        # The steps of a run-up (E4-35) have a stream of their own, so its length does not move the counted ones.
        self.rng = {
            (name, counted): np.random.default_rng(np.random.SeedSequence(
                entropy=base.entropy,
                spawn_key=(*base.spawn_key, _CONTROL_STREAM_KEY, zlib.crc32(str(name).encode()), *own)))
            for name in self.controls for counted, own in ((True, ()), (False, (1,)))
        }  # fmt: skip
        self.watched = {name: np.array([c in control.protects for c in self.names], dtype=bool)
                        for name, control in self.controls.items()}  # fmt: skip
        #: Whether in some draw a battery was held or its control was needed.
        self.matters = False

    def start_block(self, names) -> None:
        """A period, and in it each sampled day or week, starts new. ``names``: the batteries of this block, in the dispatch's row order."""
        self.rows = tuple(names)
        self.overload = np.zeros(self.draws, dtype=bool)
        self.failed = {name: np.zeros(self.draws, dtype=bool) for name in self.controls}

    def step(self, deficit, planned, up, soc, p_nom, *, counted=True) -> Split | None:
        """How the batteries may serve ``deficit`` ``(draws,)`` in this step; None: as ever, in every draw.
        ``planned``: what would be missing without a failure. ``up`` ``(connections, draws)``: which are in service.
        ``counted``: not a step of a run-up."""
        from services.adequacy.mc import SHORTFALL_TOL

        planned = np.maximum(planned, 0.0)
        in_use = np.ones(self.draws, dtype=bool) if self.unknown else up.any(axis=0)
        over = in_use & (deficit - planned > SHORTFALL_TOL)
        starts = over & ~self.overload
        self.overload = over
        for name, control in self.controls.items():
            fails = (
                self.rng[name, bool(counted)].random(self.draws)
                < control.failure_on_demand
            )
            self.failed[name] = np.where(starts, fails, self.failed[name])
        if not self.rows:  # a stage without a battery
            return None
        there = _built(np.reshape(p_nom, (len(self.rows), -1))).any(axis=1)
        ruled = np.array([name in self.controls for name in self.rows], dtype=bool)
        # Whether the order can matter, and whether it holds in every step.
        ordered = (
            not (self.unknown or self.order_by_level)
            and there.sum() > 1
            and (there & ruled).any()
        )
        always = ordered and not ruled[there].all()
        if not (always or over.any()):
            return None
        if not self.matters:
            able = ((soc > 0.0) & (np.reshape(p_nom, (len(self.rows), -1)) > 0.0)).any(
                axis=0
            )
            self.matters = bool((over & able).any())
        free = np.zeros((len(self.rows), self.draws), dtype=bool)
        for i, name in enumerate(self.rows):
            if name in self.controls and not self.unknown:
                free[i] = ~self.failed[name] & ~(up & ~self.watched[name][:, None]).any(
                    axis=0
                )
        # Where every battery may help, one pass is the whole of it.
        split = over & ~free.all(axis=0)
        turns = fixed = None
        if ordered:
            fixed = over & ~free[there].all(axis=0)
            last = [self.controls[x].failure_on_demand if x in self.controls else 1.0 for x in self.rows]  # fmt: skip
            turns = np.unique(-np.array(last), return_inverse=True)[1]
        if always:
            # Every step has both parts; without an overload any battery may serve the second.
            free |= ~over
            split = fixed = np.ones(self.draws, dtype=bool)
        if not split.any():
            return None
        first = np.where(split, np.minimum(deficit, planned), deficit)
        rest = np.where(split, deficit - first, 0.0)
        return Split(
            first,
            rest,
            free & split,
            split & free.any(axis=0) & (rest > 0.0),
            turns,
            fixed,
        )
