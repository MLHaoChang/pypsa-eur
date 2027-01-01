# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
The integrated design from beginning to end: the site without upgrades, then the cheapest set of units that reaches the
goal. The grid checks of the chosen design are a step of their own.

For every set of units on offer: the project's own optimisation with all sizes fixed says whether the site serves every
load when nothing fails, and what a year of running costs (``normal_operation``); the project's rule for running without
the grid is checked on it; the random outages are simulated (``reliability``); and what the simulation does not draw
goes on the bad end of the figures (``known_effects``). The search picks among them (``search``).

What the run cannot do is refused by name before it starts, or named in the result. It reads nothing but what
``inputs.take`` gave it.
"""

from __future__ import annotations

import dataclasses
import json
import logging
import math
import pathlib
import tempfile
import threading
import time
import traceback
from collections.abc import Callable, Mapping
from dataclasses import dataclass

import pypsa

from services.adequacy import one_unit, run_up
from services.adequacy.board_faults import LayoutError
from services.integrated_design import candidates as offers
from services.integrated_design import contracts as C
from services.integrated_design import (
    grid_checks,
    input_values,
    inputs,
    job,
    known_effects,
    normal_operation,
    reliability,
)
from services.integrated_design import search as S
from services.reports.chapters import fmt_money_short

logger = logging.getLogger(__name__)

NAME, VERSION = "integrated design", "1"
#: The search takes at most this long, as measured on the largest set; more sets than that are left out, dearest first.
BUDGET_S = 8 * 3600
#: More sets than this are never simulated, however fast they are.
MOST_SETS = 5_000
#: The project's campus model, in its folder.
#: The figures of the outages of all load, by the name of the simulated one.
_FIGURES = {"lole": "hours", "eens": "energy", "eens_share": "energy"}

_CALCULATED = C.Source(C.CALCULATED, "simulation of random outages")
_HELD = "The project does not say that it starts by itself when something fails, so its help is not counted"
#: By what the project states about the control of a battery.
_STATED = {
    "none": ("no_control", "It has no automatic control, so its help is not counted"),
    "automatic": (
        "control_not_counted",
        "The project says that it starts by itself when something fails. This version does not count that yet",
    ),
}
_AT_BEST = "The range reaches to what it could do at the best"
NO_DATA = "“{name}” has no failure data and is taken as never failing. Enter its failure rate and repair time"
#: Machines that fail together are out at the same time more often, so a site that needs all of them is short less often.
#: The good end of a range is taken this many times for each group of machines of one kind: the largest effect that the
#: published shares of joint failures have, rounded down.
TOGETHER = 0.92
_FULL_STORES = C.LeftOut(
    "full_stores",
    "Every modelled period starts with full batteries, so their help at its start is too good",
    C.WORSE,
)


#: Where the range covers empty and full storage at the start (``Yearly.start_unknown``).
_START_CUT = (
    "The repair time of “{name}” is too long to tell how full the storage starts, so the range covers empty and full "
    "storage. Check this repair time."
)
_NOT_SETTLED = (
    "The level of the storage does not settle, so the range covers empty and full storage at the start. If the storage "
    "should refill, check that enough supply can charge it."
)


def _storage_left_out(inputs, plan=None) -> tuple[C.LeftOut, ...]:
    """What the simulation says about the storage at the start: full where the modelled hours are the whole year, and
    otherwise as the hours before leave it (``run_up``), each stretch on its own. ``plan``: ``Yearly.start_unknown``."""
    out = [] if all(run_up.repeated(inputs)) else [_FULL_STORES]
    alone = max(
        len(run_up.stretches_in(inputs, *period)) if again else 1
        for period, again in zip(inputs.periods, run_up.repeated(inputs), strict=True)
    )
    if alone > 1:
        text = run_up.EACH_ALONE.format(n=alone)
        out.append(C.LeftOut("stretches_alone", text, C.BETTER))
    if plan is not None:
        out.append(C.LeftOut("storage_start", _START_CUT.format(name=plan.longest) if plan.refills else _NOT_SETTLED, C.EITHER))  # fmt: skip
    return tuple(out)


_SMALLER_BATTERY = C.LeftOut(
    "battery_failures",
    "A battery that can fail is simulated as a smaller one that never fails",
    C.EITHER,
)
_NO_DIFFERENCE = C.LeftOut(
    "running_cost",
    "What the upgrades add or save a year is not known, because the site as it is today has no yearly cost to compare "
    "with: {why}. The yearly cost shown is that of running the whole site plus the investment in the upgrades, without "
    "the equipment that is there already",
    C.EITHER,
)
_WEAR_UNREAD = C.LeftOut(
    "cell_wear",
    "The yearly running cost also holds the wear of battery cells. How much of it that is cannot be read",
    C.EITHER,
)
_OTHERS_FIRST = C.LeftOut(
    "others_first",
    "The figure of the critical load takes every other load as switched off before it, and as not needed by it, such as "
    "its cooling. The upper end of its range counts every hour in which any load of the site is short. Once the project can say that the "
    "other loads are switched off automatically before the critical one, the range gets narrower",
    C.WORSE,
)
#: MW. A generator that gives no more than this stands still.
_STILL_MW = 1e-3
_BRIDGES = "It bridges seconds to minutes and serves no hours"


def _raise(exc: job.Refused) -> None:
    raise exc


@dataclass(frozen=True)
class Reason:
    """Something missing or wrong in a project, before a run. ``place``: where it is put right, a key of
    ``words.PLACES``. ``blocks``: no run starts; else the run starts, and its answer stays open."""

    input: str
    why: str
    place: str | None
    blocks: bool = True


def reason_of(x: job.Refused) -> Reason:
    return Reason(x.input, str(x), x.place)


@dataclass(frozen=True)
class _Site:
    """What the run knows of the site and does not change between the sets."""

    network: object
    config: object
    folder: pathlib.Path
    goal: C.Goal
    offered: offers.Offered
    fleet: reliability.Fleet
    version: C.SiteVersion
    facts: C.Site
    loads_mwh: Mapping[str, float]
    #: The most each of them takes in an hour, MW.
    peaks_mw: Mapping[str, float]
    outside: frozenset[str]
    island: (
        Mapping | None
    )  # its settings for running without the grid, where they are a rule
    settings_without_grid: (
        Mapping | None
    )  # as the project wrote them, also where they are no rule
    batteries: Mapping[
        str, bool
    ]  # each battery of the site, and whether it only bridges
    found: tuple[C.InputValue, ...]  # the entered values that the result keeps
    no_data: Mapping[str, str]  # each unit without failure data, and the words
    held_back: tuple[C.LeftOut, ...]
    assumed: tuple[str, ...]
    left_out: tuple[C.LeftOut, ...]
    idle: tuple[str, ...]
    counted: tuple[str, ...]
    critical_mwh: float  # a year, 0 where no goal is about the critical load
    stop: threading.Event  # the run's

    @property
    def demand_mwh(self) -> float:
        return math.fsum(self.loads_mwh.values())

    @property
    def limits(self) -> tuple[C.ProjectLimit, ...]:
        if self.island is None:
            return ()
        text = "the project's settings for running without the grid"
        return (
            C.ProjectLimit(
                normal_operation.ISLAND,
                "The site can run without the grid",
                C.Source("user", text),
            ),
        )


class Judge:
    """``search.Judge`` on a site: what does not depend on the draws is worked out once for each set."""

    def __init__(self, site: _Site, kind: str = C.AS_IS):
        self.site, self.kind = site, kind
        self._fixed: dict[C.UnitSet, dict] = {}
        self._solved: normal_operation.Normal | None = None
        self.wear_unread = False
        #: Why a part of the site has no room kept on the grid import.
        self.untold: set[str] = set()
        self._kept: dict = {}
        self._folder = tempfile.TemporaryDirectory(prefix="design-dispatch-")

    def look(self, units: C.UnitSet, looks: int) -> C.Evaluated:
        return self._row(units, self.site.fleet.look(units, looks))

    def confirm(self, units: C.UnitSet) -> C.Evaluated:
        return self._row(units, self.site.fleet.confirm(units))

    @property
    def baseline(self) -> normal_operation.Normal:
        """The site without upgrades, when nothing fails."""
        if self._solved is None:
            self._solved = self._dispatch(C.UnitSet())
            if self._solved.refused:
                raise _not_solvable(self._solved.refused)
        return self._solved

    def _built(self, units: C.UnitSet):
        """The network with this set."""
        return _with(self.site.offered, units)

    def _dispatch(self, units: C.UnitSet) -> normal_operation.Normal:
        s = self.site
        built, room = self._built(units), ()
        if s.facts.grid != C.GRID_ABSENT:
            room, untold = grid_checks.room_of(built, s.folder)
            self.untold.update(untold)
        return normal_operation.dispatch(
            built,
            s.config,
            s.folder,
            # With the rows off the settings still say which units are equal and which batteries form the grid.
            island=self._without_grid(units) or self._as_written(units),
            room=room,
            stop=s.stop,
        )

    def figures(self, units: C.UnitSet) -> normal_operation.Normal:
        """``dispatched`` without the network."""
        return self._kept[units][0] if units.counts else self.baseline

    def dispatched(self, units: C.UnitSet) -> normal_operation.Normal:
        """The dispatch whose figures the set carries, with its network."""
        if not units.counts:
            return self.baseline
        normal, path = self._kept[units]
        if path is None:
            return normal
        from services import campus_electrical_service as ce

        with ce._netcdf_lock():
            return dataclasses.replace(normal, solved=pypsa.Network(path))

    def _keep(self, units: C.UnitSet, normal: normal_operation.Normal) -> None:
        """The dispatch of a set waits on disk until the search has chosen: in memory there are only its figures."""
        path = None
        if normal.solved is not None:
            from services import campus_electrical_service as ce

            path = pathlib.Path(self._folder.name) / f"{len(self._kept)}.nc"
            with ce._netcdf_lock():
                normal.solved.export_to_netcdf(path)
            normal = dataclasses.replace(normal, solved=None)
        self._kept[units] = normal, path

    def _without_grid(self, units: C.UnitSet) -> dict | None:
        """The project's rule for running without the grid, for this set."""
        s = self.site
        if s.island is None:
            return None
        return normal_operation.island_of(s.island, s.offered.members, units)

    def _as_written(self, units: C.UnitSet) -> dict | None:
        """The settings for running without the grid as the project wrote them, for this set, also where they are no
        rule."""
        written = self.site.settings_without_grid
        if written is None:
            return None
        return normal_operation.island_of(written, self.site.offered.members, units)

    def _must_start(self, built, normal: normal_operation.Normal) -> list[str]:
        """The generators with failure data that stand still in some hour when nothing fails, so that a failure can need
        them to start. Without a dispatch nobody knows, so then it is every one."""
        most = built.get_switchable_as_dense("Generator", "p_max_pu").max()
        drawn = [
            u.name
            for u in self.site.fleet.inputs.units
            if u.q > 0 and most.get(u.name, 0.0) > 0
        ]
        if normal.solved is None:
            return drawn
        runs = normal.solved.generators_t.p.reindex(columns=drawn, fill_value=0.0)
        return [x for x in drawn if (runs[x] <= _STILL_MW).any()]

    def _of_set(self, units: C.UnitSet) -> dict:
        """Everything of a set that no draw changes."""
        if units in self._fixed:
            return self._fixed[units]
        s = self.site
        normal = self.baseline if not units.counts else self._dispatch(units)
        if units.counts:
            self._keep(units, normal)
        limits = ()
        if (island := self._without_grid(units)) is not None:
            limits = (normal_operation.holds_island(normal, island, s.folder),)
        offered = {c.id: c for c in s.offered.candidates}
        chosen = [(offered[c], k) for c, k in units.counts.items()]
        # The difference to the site without upgrades; where that one has no running cost, the cost of the site itself.
        yearly, before = None, self.baseline.running_eur
        if normal.running_eur is not None:
            running = normal.running_eur - (before or 0.0)
            wear = self._wear(normal)
            yearly = {
                C.CAPITAL: math.fsum(k * (c.annual_cost_eur or 0.0) for c, k in chosen),
                C.OPERATION: running - wear,
                C.CELL_WEAR: wear,
            }
        built = self._built(units)
        held_back = [
            *s.held_back,
            *(
                C.LeftOut(c.id, NO_DATA.format(name=c.label), C.WORSE)
                for c, _ in chosen
                if c.repair_h is None
            ),
        ]
        try:
            sized = known_effects.of(
                built, outside=s.outside, loads_mwh=s.loads_mwh, peaks_mw=s.peaks_mw
            )
        except LayoutError as exc:
            sized = {}
            text = f"The faults of the switchboards could not be sized: {exc}"
            held_back.append(C.LeftOut(C.SWITCHGEAR, text, C.WORSE))
        if groups := _alike(built, s):
            text = (
                f"Machines of one kind can fail together, which is not counted yet: {'; '.join(groups)}. Mostly that adds "
                "hours; where all of them are needed it takes some away, and the good end of the range allows for it"
            )
            held_back.append(C.LeftOut("alike", text, C.WORSE))
        if starts := self._must_start(built, normal):
            text = f"{reliability.named(starts)}: taken as starting whenever needed. A failure to start is not counted yet"
            held_back.append(C.LeftOut("starts", text, C.WORSE))
        assumed = [
            *s.assumed,
            *(
                c.label
                for c, _ in chosen
                if c.repair_h is not None
                and c.sources["repair_h"].kind != "user"
                and (c.kind != "storage" or s.facts.grid == C.GRID_ABSENT)
            ),
        ]
        if assumed:
            text = (
                f"The failure data of {reliability.named(assumed)} are assumed, and which range they can have is not counted "
                "yet. Enter their failure rate and repair time"
            )
            held_back.append(C.LeftOut("assumed_data", text, C.EITHER))
        batteries = dict(s.batteries)
        batteries |= {c.id: False for c, _ in chosen if c.kind == "storage"}
        self._fixed[units] = dict(
            sized=sized,
            # A row of several machines is such a group of its own.
            alike=len(groups) + sum(1 for u in s.fleet.inputs.units if u.shares),
            held_back=tuple(held_back),
            assumed=tuple(f"failure data of {x}" for x in assumed),
            row=dict(
                capex_eur=math.fsum(k * (c.capex_eur or 0.0) for c, k in chosen),
                annual_parts=yearly,
                annual_of=C.OF_SITE if before is None else C.OF_DIFFERENCE,
                dispatch=normal.state,
                dispatch_reason=normal.reason,
                limits=limits,
                unpriced=tuple(c.id for c, _ in chosen if c.capex_eur is None),
                batteries=tuple(
                    self._use(b, bridges) for b, bridges in batteries.items()
                ),
            ),
        )
        return self._fixed[units]

    def _wear(self, normal: normal_operation.Normal) -> float:
        """The wear of battery cells in the running cost, as a difference like that one. 0 where it cannot be read: it
        stays in the running cost, and the result says so."""
        parts = normal.wear_eur, self.baseline.wear_eur
        if None in parts:
            self.wear_unread = True
            return 0.0
        return math.fsum((parts[0], -parts[1]))

    def _use(self, battery: str, bridges: bool) -> C.BatteryUse:
        from services.adequacy.grid_connection import _text

        if bridges:
            (why,) = C.BATTERY_CODES[C.BATTERY_NOT_COUNTED]
            return C.BatteryUse(battery, C.BATTERY_NOT_COUNTED, why, _BRIDGES)
        if self.site.facts.grid == C.GRID_ABSENT:
            return C.BatteryUse(battery, C.BATTERY_OFF_GRID)
        n = self.site.offered.network
        rows, name = n.storage_units, self.site.offered.members.get(battery, (battery,))
        said = _text(rows, name[0], "relief_control") if name[0] in rows.index else ""
        code, why = _STATED.get(said, ("no_control_stated", _HELD))
        return C.BatteryUse(battery, C.BATTERY_HELD, code, f"{why}. {_AT_BEST}")

    def _row(self, units: C.UnitSet, drawn: reliability.Yearly) -> C.Evaluated:
        s, fixed = self.site, self._of_set(units)
        design = C.design_version(
            s.version, self.kind, units, s.offered.candidates, C.NONE
        )
        scopes = {("lole", None): "h/yr", ("eens", None): "MWh/yr"}
        rows = [
            self._figure(index, C.ALL_LOAD, unit, share, drawn, fixed)
            for (index, share), unit in scopes.items()
        ]
        rows += [
            self._target(t, drawn, fixed)
            for t in s.goal.targets
            if not any(i.answers(t) for i in rows)
        ]
        return C.evaluated(
            design,
            s.facts,
            s.goal,
            fixed["row"]["capex_eur"],
            fixed["row"]["annual_parts"],
            rows,
            **{
                k: v
                for k, v in fixed["row"].items()
                if k not in ("capex_eur", "annual_parts")
            },  # fmt: skip
        )

    def _target(self, t: C.Target, drawn, fixed: Mapping) -> C.Index:
        why = not_judged(t)
        if why is None:
            return self._figure(t.index, t.subject, t.unit, t.share_of, drawn, fixed)
        return C.Index(
            t.index,
            t.subject,
            t.unit,
            _CALCULATED,
            product=t.product,
            duration=t.duration,
            share_of=t.share_of,
            state=C.NOT_JUDGED,
            reason=why,
        )

    def _figure(self, index, subject, unit, share, drawn, fixed: Mapping) -> C.Index:
        """The figure of the critical load is that of a site that switches off every other load first. Nobody has said
        that this one does, nor that the critical load can do without the others, so its upper end is that of the
        whole site."""
        s = self.site
        figure = getattr(drawn, _FIGURES[index])
        whole, demand = figure, s.demand_mwh
        if subject == C.CRITICAL_LOAD:
            figure, demand = drawn.critical[index != "lole"], s.critical_mwh
        part = 1 / demand if share == C.OF_DEMAND else 1.0
        sized = tuple(
            dataclasses.replace(x, adds=x.adds * part)
            for x in fixed["sized"].get("lole" if index == "lole" else "eens", ())
        )
        off_grid = s.facts.grid == C.GRID_ABSENT
        own, worst = (x.helped if off_grid else x.held for x in (figure, whole))
        matters = figure.matters or whole.matters
        good = (own.low if off_grid else figure.low) * TOGETHER ** fixed["alike"]
        most = {"h/yr": C.HOURS_A_YEAR, C.SHARE: 1.0}.get(unit, demand)
        value = min(own.value * part, most)
        high = worst.high * part + math.fsum(x.adds for x in sized)
        batteries = fixed["row"]["batteries"]
        beside = ()
        if matters and not off_grid:
            beside = (
                C.Beside(
                    C.BATTERY_HELP,
                    "With the full help of every battery",
                    *(x * part for x in dataclasses.astuple(figure.helped)),
                ),
            )
        return C.Index(
            index,
            subject,
            unit,
            _CALCULATED,
            value=value,
            low=min(good * part, value),
            high=max(value, min(high, most)),
            share_of=share,
            draws=drawn.draws,
            counted=s.counted,
            # Where a battery counts, what its simulation leaves out keeps the answer open.
            held_back=(
                *fixed["held_back"],
                *_storage_left_out(s.fleet.inputs, drawn.start_unknown),
                _SMALLER_BATTERY,
            )
            if off_grid and matters
            else fixed["held_back"],
            assumed=fixed["assumed"],
            reference=C.Amount(demand, "MWh/yr") if share == C.OF_DEMAND else None,
            worst=demand if index == "eens" else None,
            beside=beside,
            battery_matters=(matters and not off_grid) if batteries else None,
            sized=sized,
        )


def _with(offered: offers.Offered, units: C.UnitSet):
    """The network with exactly ``units`` of what is on offer."""
    n = offered.network.copy()
    component = {c.id: c.component for c in offered.candidates}
    for cid, names in offered.members.items():
        for name in names[units.counts.get(cid, 0) :]:
            n.remove(component[cid], name)
    return n


def _not_solvable(why: str, component: str = "") -> job.Refused:
    """The check before a solve found ``why``, at an element of the kind ``component``."""
    name = "Check before a calculation"
    place = "loads" if component == "Load" else "assets" if component else None
    what = "The project does not pass the check before a calculation."
    if why == normal_operation.NO_REASON:
        return job.Refused(f"{what} “Readiness and run” shows what is wrong.", name)  # fmt: skip
    return job.Refused(f"{what} {why} Correct that, and start again.", name, place)  # fmt: skip


def not_judged(t: C.Target) -> str | None:
    """Why this version gives no figure for a target, None when it does."""
    if t.subject not in (C.ALL_LOAD, C.CRITICAL_LOAD):
        return "This version simulates the electrical load only, not what the site delivers"
    if t.index not in _FIGURES:
        return "This version counts hours and energy, not the number of interruptions"
    if t.duration != C.ANY_LENGTH:
        return "This version does not tell long and short interruptions apart"
    return None


def design(taken: inputs.Taken, folder: pathlib.Path, goal: C.Goal, run: job.Run) -> job.Finished:  # fmt: skip
    """``job.Engine``."""
    refuse(taken.network, goal)
    began = time.monotonic()
    site = read_site(taken, folder, goal, run)
    judge = Judge(site)
    run.check()
    judge.baseline  # noqa: B018 - refuses a project that no solve takes, before the first draw
    first = judge.look(C.UnitSet(), 1)
    needed = _least_cost(site, judge)
    seconds = {C.BASELINE: time.monotonic() - began}

    run.begin(C.UPGRADE)
    began = time.monotonic()
    up = S.search(
        goal,
        site.offered.candidates,
        judge,
        limit=_limit(site, judge),
        on_progress=run.progress,
        stopped=run.stopped,
    )
    first = next(r for r in up.simulated if not r.units.counts)
    seconds[C.UPGRADE] = time.monotonic() - began

    run.begin(C.COMPLIANCE)
    began = time.monotonic()
    compliance, not_covered, corrected = _compliance(site, judge, up, taken, run)
    dearer = []
    if corrected is not None:
        was = up.row.annual_cost_eur
        up = _repriced(up, judge.dispatched(up.row.units), corrected)
        if was is not None and _ranked_behind(
            goal.minimise, up, was, up.row.annual_cost_eur
        ):
            dearer = [C.LeftOut("import_room_rank", DEARER_NOW, C.EITHER)]
    seconds[C.COMPLIANCE] = time.monotonic() - began
    result = C.Result(
        site_version=site.version,
        site=site.facts,
        goal=goal,
        candidates=site.offered.candidates,
        baseline=_baseline(site, first, needed),
        upgrade=up,
        compliance=compliance,
        steps=_steps(up, compliance, seconds),
        verdict=C.Verdict(
            C.NOT_VALIDATED,
            _reasons(compliance),
        ),
        left_out=(
            *site.left_out,
            *_no_difference(judge.baseline),
            *_reserve_only_after(judge.baseline),
            *([_WEAR_UNREAD] if judge.wear_unread else []),
            *not_covered,
            *_room_told(corrected or judge.figures(up.row.units), judge.untold),
            *dearer,
        ),
        not_modelled=_not_modelled(site),
        time=_time_basis(site, judge),
        money_year=_money_year(taken.solver_config),
        limits=site.limits,
        inputs=site.found,
    )
    not_run = compliance.status == C.NOT_RUN
    return job.Finished(result, {C.COMPLIANCE: compliance.reason} if not_run else {})


def refuse(n, goal: C.Goal, refused: Callable[[job.Refused], None] = _raise) -> bool:
    """Refuses by name what this engine cannot do, whatever else the project enters. False: it can do nothing for this
    site or its goal, so what else is missing says nothing."""
    if len(n.investment_periods):
        refused(job.Refused(
            "The design cannot be worked out for a site in stages yet. Use a project with one period.",
            "Investment periods",
        ))  # fmt: skip
        return False
    whys = [not_judged(t) for t in goal.targets]
    if whys and None not in whys:
        refused(job.Refused(f"This version cannot judge the goal of this project. {whys[0]}.", "Goal", "goal"))  # fmt: skip
        return False
    for t in goal.targets:
        if t.duration != C.ANY_LENGTH:
            refused(job.Refused(
                f"{not_judged(t)}. Take the goal for one of them out, and start again.", "Goal", "goal"
            ))  # fmt: skip
    return True


@dataclasses.dataclass(frozen=True)
class _Inputs:
    """What the project enters, as far as it can be read."""

    found: tuple[C.InputValue, ...]
    island: Mapping | None
    facts: C.Site | None
    offered: offers.Offered
    scope: object
    outside: frozenset[str]
    loads: Mapping[str, float]
    critical: frozenset[str]
    critical_mwh: float
    fleet: reliability.Fleet | None
    held_back: tuple[C.LeftOut, ...]
    no_data: Mapping[str, str]


def read_inputs(n, cfg, folder: pathlib.Path, goal: C.Goal, refused: Callable[[job.Refused], None] = _raise, stopped=lambda: False) -> _Inputs:  # fmt: skip
    """The entered values that a run needs, without a solve or a draw. Everything that is missing or wrong goes to
    ``refused``, which raises it (a run) or notes it (``missing``); then the rest is read without it."""
    from services import flow_service, site_facts, year_basis
    from services.adequacy import ram_inputs
    from services.adequacy.island_config import (
        ContractError,
        SIDECAR_NAME,
        load_island_config,
    )
    from services.adequacy.link_supply import loop_scope
    from services.adequacy.metrics import horizon_years
    from services.adequacy.occurrence import OutageRateError
    from services.adequacy.unit_sizes import UnitSizeError

    found: tuple[C.InputValue, ...] = ()
    try:
        found = input_values.of(n, folder)
    except grid_checks.Unreadable as exc:
        refused(job.Refused(f"{exc}. Correct it in the electrical study, and start again.", "Campus file"))  # fmt: skip
    try:
        _money_year(cfg)
    except job.Refused as exc:
        refused(exc)
    try:
        # A solve puts the prices on the network, so whether they are there is not asked before it.
        _of_hours(lambda: year_basis.steps(n, None))
    except job.Refused as exc:
        refused(exc)
    island = None
    try:
        island = load_island_config(folder / SIDECAR_NAME)
    except ContractError as exc:
        # Its own words name the file and the keys in it.
        logger.warning("integrated design: the island settings are not read: %s", exc)
        refused(job.Refused(
            "The settings for running without the grid are not valid. Fix them in the Island block of Grid study (Expert), "
            "and start again.",
            "Settings for running without the grid",
        ))  # fmt: skip
    facts = site_facts.site(flow_service.read_template(folder), n)
    if facts is None:
        refused(job.Refused(
            "The app cannot tell how this site is connected to the grid. Say it at the grid connection, and start again.",
            "Grid connection", "connection",
        ))  # fmt: skip

    offered, scope, outside = offers.Offered((), n, {}, ()), None, frozenset()
    if not horizon_years(n) > 0:
        refused(job.Refused(
            "The weights of the time steps add up to 0 hours, so no year can be worked out. Correct them in Model Horizon › Snapshot weightings, "
            "and start again.",
            "Hours of the model", "project",
        ))  # fmt: skip
        return _Inputs(found, island, facts, offered, scope, outside, {}, frozenset(), 0.0, None, (), {})  # fmt: skip
    try:
        try:
            offered = offers.offer(n, cfg, island)
        except offers.Unusable as exc:
            for name, why in exc.reasons:
                refused(job.Refused(why, name, "assets"))
        scope = loop_scope(offered.network)
        outside = frozenset(map(str, scope.excluded_buses))
    except OutageRateError as exc:
        for why in _bad_rates(exc, offered):
            refused(job.Refused(why, "Failure data", "assets"))
    loads = _demand(n, cfg, outside)
    if not loads:
        refused(job.Refused(
            "The site has no electrical load, so no interruption can be counted. Add its load, and start again.",
            "Electrical load", "loads",
        ))  # fmt: skip
    critical, critical_mwh = frozenset(), 0.0
    if facts and loads and any(t.subject == C.CRITICAL_LOAD for t in goal.targets):
        critical = frozenset(facts.critical_loads)
        critical_mwh = math.fsum(loads.get(x, 0.0) for x in facts.critical_loads)
        if not critical_mwh:
            refused(job.Refused(
                "The goal is about the critical load, and no load that takes power stands at a bus marked as critical. Tick “Critical bus” at that "
                "bus, or take this goal out, and start again.",
                "Critical load", "assets",
            ))  # fmt: skip
            critical = frozenset()
    hourly = offers._demand(n, cfg)
    fleet = None
    try:
        # Without a scope the failure data are refused already.
        if scope is not None:
            fleet = reliability.fleet_of(
                offered.network,
                cfg,
                offered.members,
                demand_mwh=math.fsum(loads.values()),
                batteries_fail=facts is not None and facts.grid == C.GRID_ABSENT,
                stopped=stopped,
                loads={x: hourly[x].to_numpy(float) for x in loads},
                critical=critical,
                critical_mwh=critical_mwh,
                island=island,
            )
    except reliability.NotSupported as exc:
        for why in exc.args:
            place = "loads" if why in exc.of_loads else "assets"
            refused(job.Refused(why, "Supply of the loads", place))
    except OutageRateError as exc:
        # The simulation passes on a size that it cannot use as an error of this kind.
        if isinstance(exc.__cause__, UnitSizeError):
            refused(job.Refused(str(exc), "Unit size", "assets"))
        else:
            for why in _bad_rates(exc, offered):
                refused(job.Refused(why, "Failure data", "assets"))

    # Task 83: the plan counts the planned stops of process units, so only the other windows are "not counted yet".
    units = ram_inputs.process_units(n)
    held_back, stored = [], (
        ("common_causes", ram_inputs.not_modelled_note(folder), "Common causes that the project states are not counted yet", C.EITHER),
        ("maintenance", ram_inputs.maintenance_note(folder, units), "Planned maintenance that the project states is not counted yet", C.WORSE),
    )  # fmt: skip
    held_back += [C.LeftOut(k, text, way) for k, there, text, way in stored if there]
    held_back += stops_not_in_plan(n, folder)
    if fleet is not None:
        held_back += _several_in_one(fleet)
    if fleet is not None and fleet.undrawn:
        text = (
            f"An outage of a cable or transformer that feeds {reliability.named(fleet.undrawn)} is not counted, because the "
            "simulation cannot draw it"
        )
        held_back.append(C.LeftOut("feeders", text, C.WORSE))
    no_data = {} if scope is None else _without_data(n, offered, outside, scope)
    held_back += [C.LeftOut(x, why, C.WORSE) for x, why in no_data.items()]
    return _Inputs(found, island, facts, offered, scope, outside, loads, critical, critical_mwh, fleet, tuple(held_back), no_data)  # fmt: skip


def stops_not_in_plan(n, folder=None) -> list:
    """What the plan of ``n`` says it does not hold of the planned stops of process units (``planned_stops.apply``:
    hours that stand for the year, no dates, a file it could not read), as things a figure is held back by. With
    one of them no goal reads as reached (``contracts.target_state``); a stop can only make a figure worse."""
    from services.adequacy import planned_stops

    if folder is not None:
        # Before any solve nothing has applied the stops to ``n``, and lines of an older solve may still be on it.
        n = n.copy()
        planned_stops.carry_from(n, folder)
        planned_stops.apply(n)
    return [
        C.LeftOut(f"planned_stops_{k}", text.rstrip("."), C.WORSE)
        # A stop rounded up to whole steps is in the plan: a note on the reading, nothing that is missing.
        for k, text in enumerate(
            x for x in planned_stops.result_notes(n) if x != planned_stops.WHOLE_STEPS
        )
    ]


def _short(name: str) -> str:
    """``name`` on one line, and never so long that the sentence with it loses its end."""
    name = " ".join(str(name).split())
    return name if len(name) <= 100 else f"{name[:99]}…"


def _bad_rates(exc: Exception, offered: offers.Offered) -> list[str]:
    """What an ``OutageRateError`` says, a sentence for each element, without the terms of the reliability study. Its
    texts on links of one connection are in the user's words already. A unit on offer has the name of its row."""
    label = {c.id: c.label for c in offered.candidates}
    row = {x: label[cid] for cid, names in offered.members.items() for x in names}
    text = str(exc)
    if pairs := getattr(exc, "refused", ()):
        return [f"The outage rate of “{x}” is entered as {basis}, which is no rate of forced outages. Enter it as FOR or EFORd, or clear it." for x, basis in dict.fromkeys((_short(row.get(x, x)), _short(basis)) for x, basis in pairs)]  # fmt: skip
    if not text.startswith(("outage rate outside", "common-mode data refused")):
        return [text]
    return [
        f"The outage rate of “{x}” is {q}. It must be at least 0 and below 1. Correct it or clear it."
        for x, q in dict.fromkeys(
            (_short(row.get(x, x)), q) for x, q in getattr(exc, "bad", ())
        )
    ] or [
        "An outage rate or a repair time of a grid connection cannot be used. An outage rate must be at least 0 and "
        "below 1. Correct it or clear it."
    ]


#: What each thing is called that leaves the answer open, by the id of its ``LeftOut``.
_OPEN = {
    "common_causes": "Common causes",
    "maintenance": "Planned maintenance",
    "feeders": "Outages of feeders",
}


NOT_CHECKED = (
    "An internal error stopped the check of this project, and it would stop a run too. Save the project and check again. "
    "If it stays, restore the project from an earlier copy."
)
NOT_ALL_CHECKED = "The app could not check the rest of the project. Correct what is listed here, and check again."


def log_unforeseen(exc: Exception) -> None:
    # Never the message: it can hold a piece of a file.
    where = "".join(traceback.format_tb(exc.__traceback__))
    logger.error("integrated design: the check before a start failed (%s)\n%s", type(exc).__name__, where)  # fmt: skip


def missing(n, cfg, folder: pathlib.Path, goal: C.Goal) -> list[Reason]:
    """Everything that stops a run of this project, by name, and what leaves its answer open. The refusals are those of
    the run itself (``design``); nothing is solved or drawn."""
    out: list[job.Refused] = []
    if not refuse(n, goal, out.append):
        return [reason_of(x) for x in out]
    today, held_back, no_data, failed = n, (), {}, False
    try:
        got = read_inputs(n, cfg, folder, goal, out.append)
        today = _with(got.offered, C.UnitSet())
        held_back, no_data = got.held_back, got.no_data
    except Exception as exc:  # noqa: BLE001 - what is known already is still said, and perhaps the check below knows why
        failed = True
        log_unforeseen(exc)
    try:
        out += [_not_solvable(*x) for x in normal_operation.problems(today, cfg)]
    except Exception as exc:  # noqa: BLE001 - as above
        failed = True
        log_unforeseen(exc)
    reasons = [reason_of(x) for x in out]
    if failed:
        reasons.append(Reason("The project", NOT_ALL_CHECKED if out else NOT_CHECKED, None))  # fmt: skip
    for x in held_back:
        name = (
            "Failure data"
            if x.id in no_data
            else _OPEN.get(x.id, "Several machines in one row")
        )
        reasons.append(
            Reason(
                name,
                f"{x.text}.",
                "assets" if x.id in no_data else None,
                blocks=False,
            )
        )
    return reasons


def read_site(taken: inputs.Taken, folder: pathlib.Path, goal: C.Goal, run: job.Run) -> _Site:  # fmt: skip
    """Everything the run needs to know of the site, once."""
    from services.adequacy.island_config import SIDECAR_NAME

    n, cfg, folder = taken.network, taken.solver_config, pathlib.Path(folder)
    got = read_inputs(n, cfg, folder, goal, stopped=run.stopped)
    island, facts, offered, scope = got.island, got.facts, got.offered, got.scope
    fleet, outside, loads = got.fleet, got.outside, got.loads
    if not grid_checks.available():
        why = "this build of the app has no campus study"
        absent = C.Absent("electrical_model", why)
        facts = dataclasses.replace(facts, absent=(*facts.absent, absent))
    imports = {str(m.name) for m in scope.link_models if m.model == "sampled_unit"}
    counted = ["unit", *(["grid"] if imports else [])]
    if fleet.inputs.pockets:
        counted.append("feeder")
    return _Site(
        network=n,
        config=cfg,
        folder=folder,
        goal=goal,
        offered=offered,
        fleet=fleet,
        version=C.site_version(_versions(taken, goal, island, facts)),
        facts=facts,
        loads_mwh=loads,
        peaks_mw=offers._demand(n, cfg)[list(loads)].max().to_dict(),
        outside=outside,
        island=island if cfg.island_constraints else None,
        settings_without_grid=None
        if island is None
        else json.loads((folder / SIDECAR_NAME).read_text()),
        batteries=_batteries(n, offered, outside),
        found=got.found,
        no_data=got.no_data,
        held_back=got.held_back,
        assumed=_assumed(fleet, offered),
        left_out=(
            *_left_out(offered, fleet, scope, facts.grid == C.GRID_ABSENT),
            *([_OTHERS_FIRST] if got.critical and set(loads) - got.critical else []),
        ),
        critical_mwh=got.critical_mwh,
        stop=run.stop,
        idle=tuple(str(m.name) for m in scope.link_models if m.model == "islanded"),
        counted=tuple(counted),
    )


def _demand(n, cfg, outside: frozenset[str]) -> dict[str, float]:
    """MWh a year of each electrical load of the site, as the simulation counts them."""
    from services.adequacy.metrics import horizon_years

    weights = n.snapshot_weightings["generators"].to_numpy(float)
    found = offers._demand(n, cfg)
    years = float(horizon_years(n))
    mwh = {
        str(x): float(found[x].to_numpy() @ weights) / years
        for x in found.columns
        if str(n.loads.at[x, "bus"]) not in outside
    }
    return {x: v for x, v in mwh.items() if v > 0}


def _versions(taken: inputs.Taken, goal, island, facts) -> dict[str, str]:
    from services.adequacy.island_config import SIDECAR_NAME

    offline = facts.grid == C.GRID_ABSENT
    return {
        "network": taken.network_fingerprint,
        "settings": taken.pins[inputs.SETTINGS],
        "goal": C.fingerprint(dataclasses.asdict(goal)),
        "outage_data": taken.pins[inputs.OUTAGE_INPUTS],
        "reliability_rules": taken.pins[inputs.RULES],
        "island_file": taken.files[SIDECAR_NAME] if island is not None else C.NONE,
        "grid_code": C.NONE if offline else taken.pins[inputs.GRID_CODE],
    }


def _own(n, offered: offers.Offered, outside: frozenset[str], table: str):
    """The rows of ``table`` that are the site's own, built and on: not on offer, not on the grid's side."""
    there = getattr(offered.network, table)
    new = {x for names in offered.members.values() for x in names}
    size = there["p_nom"].astype(float) > 0
    own = ~there.index.isin(list(new)) & ~there["bus"].astype(str).isin(outside)
    return there[own & size & there["active"].astype(bool)]


def _batteries(n, offered, outside) -> dict[str, bool]:
    from services.solver import bess_roles
    from services.solver.storage_inventory import list_storages

    own = set(_own(n, offered, outside, "storage_units").index.map(str))
    out = {x: not bess_roles.hourly_credit(bess_roles.role_of(offered.network.storage_units, x)) for x in sorted(own)}  # fmt: skip
    for s in list_storages(offered.network):
        if s.power_component != "storage_units" and s.p_nom_mw > 0:
            if str(s.bus) not in outside:
                out[s.name] = False
    return out


def _several_in_one(fleet: reliability.Fleet) -> list[C.LeftOut]:
    """A row that stands for several machines is drawn machine by machine, with their joint failures at the average."""
    out = []
    for u in fleet.inputs.units:
        if u.shares:
            name = u.name.removeprefix("link:")
            text = (
                f"{reliability.named([name])} stands for {len(u.shares)} machines. How often several of them fail together "
                "is counted at its average. Fewer such failures would shorten the hours down to the good end of the range; "
                "more of them could go beyond the bad end"
            )
            out.append(C.LeftOut(f"several:{name}", text, C.EITHER))
    return out


def _without_data(n, offered, outside, scope) -> dict[str, str]:
    """The site's own units that can supply in this run and have no failure data. Read from the size and the
    availability, never from what the dispatch did."""
    out = {}
    available = offered.network.get_switchable_as_dense("Generator", "p_max_pu")
    for name in _own(n, offered, outside, "generators").index:
        if not (available[name] > 0).any():
            continue
        if offers._outage(offered.network, "generators", name)[1] is None:
            out[str(name)] = NO_DATA.format(name=name)
    for m in scope.link_models:
        if m.model == "firm_block":
            out[str(m.name)] = NO_DATA.format(name=m.name)  # fmt: skip
    return out


def _assumed(fleet: reliability.Fleet, offered: offers.Offered) -> tuple[str, ...]:
    """The site's own machines whose failure data nobody entered. A battery whose help is not counted is none of them."""
    new = {x for names in offered.members.values() for x in names}
    machines = (*fleet.inputs.units, *(s for s in fleet.inputs.storage if s.q > 0))
    out = [
        u.name.removeprefix("link:") for u in machines if u.source == "carrier_default"
    ]
    for feeder in (f[0] for p in fleet.inputs.pockets for f in p.feeders):
        if offers._outage(offered.network, "links", feeder)[2].kind != "user":
            out.append(feeder)
    return tuple(x for x in dict.fromkeys(out) if x not in new)


def _alike(built, site: _Site) -> list[str]:
    """The machines of ``built`` with failure data that one cause can take out together (E4-40 will count it):
    generators of one technology, transformers and cables side by side, and batteries where they count."""
    groups: dict[tuple, list[str]] = {}
    tables = [("generators", ["carrier"]), ("links", ["bus0", "bus1"])]
    if site.facts.grid == C.GRID_ABSENT:
        tables.append(("storage_units", ["carrier"]))
    for df, by in tables:
        table = getattr(built, df)
        there = table[table["active"].astype(bool) & (table["p_nom"].astype(float) > 0)]
        can = built.get_switchable_as_dense(built.components[df].name, "p_max_pu").max()
        for name, row in there[can[there.index] > 0].iterrows():
            ends = [str(row[x]) for x in ("bus", "bus0", "bus1") if x in there]
            if any(x in site.outside for x in ends) and df != "links":
                continue
            if offers._outage(built, df, name)[1] is not None:
                key = tuple(sorted(str(row[x]) for x in by))
                groups.setdefault((df, key), []).append(str(name))
    return [reliability.named(x) for x in groups.values() if len(x) > 1]


def _left_out(offered, fleet, scope, off_grid: bool) -> tuple[C.LeftOut, ...]:
    out = [
        C.LeftOut(C.OUTAGE_LOAD_FLOW, "No load flow of the outage states was made", C.WORSE),
        C.LeftOut(C.COVERAGE, "Which share of the outage states the site can serve by its network is not worked out", C.EITHER),
        C.LeftOut("grid_behind", "The grid connection fails as one unit. What fails in the grid behind it is not simulated on its own", C.EITHER),
        *offered.left_out,
    ]  # fmt: skip
    if fleet.inputs.storage:
        out += [
            *_storage_left_out(fleet.inputs, fleet.start_unknown()),
            *([_SMALLER_BATTERY] if off_grid else []),
        ]
    new = {x for names in offered.members.values() for x in names}
    own = [u for u in fleet.inputs.units if u.name.removeprefix("link:") not in new]
    if text := one_unit.assumed_text(one_unit.assumed_rows(own)):
        out.append(C.LeftOut("unit_sizes", f"The result holds{text.removeprefix(',')}", C.EITHER))  # fmt: skip
    # The adequacy study writes this note for its own page.
    plain = {
        f"import Link {m.name}: no capacity in any hour; not counted": f"“{m.name}” has no capacity in any hour, so the grid behind it is not counted"
        for m in scope.link_models
    }
    notes = [plain.get(x, x) for x in fleet.inputs.fleet_notes if x != scope.loop_note]
    out += [C.LeftOut(f"note:{k}", x, C.EITHER) for k, x in enumerate(notes)]
    return tuple(out)


def _limit(site: _Site, judge: Judge) -> C.SearchLimit | None:
    """How many sets there is time for, measured on the largest one: it is the slowest."""
    of = S.on_offer(site.offered.candidates)
    largest = C.UnitSet({c.id: c.max_units for c in site.offered.candidates})
    began = time.monotonic()
    judge.look(largest, 1)
    first = time.monotonic()
    judge.look(largest, 2)
    # The later looks draw again and solve nothing again.
    each = first - began + (S.LOOKS - 1) * (time.monotonic() - first)
    each = max(each, 1e-3)
    sets = max(1, min(MOST_SETS, int(BUDGET_S / each)))
    if of <= sets:
        return None
    return C.SearchLimit(
        sets,
        f"the largest set takes up to {each:.0f} s, and a run takes at most {BUDGET_S / 3600:g} hours and {MOST_SETS:,} sets",
    )


NO_ROOM = "The design keeps no room on the grid import for the loss of one unit, because {why}"
#: Said after it where the check of that loss runs.
ROOM_IS_CHECKED = (
    ". Whether the import then stays within its rating is for the check “{check}”"
)
ROOM_COSTS = (
    "Keeping room on the grid import for the loss of one unit adds {money} a year to the running cost. How much room is "
    "needed is an estimate that leaves out the reactive power of the units"
)
ROOM_COST_UNKNOWN = (
    "What keeping room on the grid import adds to the yearly running cost is not known, because the optimisation without "
    "that room gave no cost to compare with"
)
ABOVE_CONTRACT = (
    "If one unit fails, the site at first draws up to {mw} MW from the grid plus the site's losses, above the {contracted} "
    "MW import capacity in the project. Ask the grid operator whether this is allowed for a short time"
)
BOTH_WAYS = (
    "In {hours} the optimisation charges {some} of the equal batteries {names} while {others}. The result spreads this "
    "evenly, so in {those} each is shown charging and discharging at once. Only the difference reaches the site. The "
    "running cost stays the same"
)
DEARER_NOW = (
    "It is not shown that this design is the cheapest that reaches the goal. After the load flow it was optimised "
    "again with more room on the grid import, and it now costs more a year than another design did before. The other "
    "designs were not optimised again"
)
#: The share of the running cost by which two solves of the same thing can differ.
_SAME_COST = 1e-4


def _no_difference(baseline: normal_operation.Normal) -> tuple[C.LeftOut, ...]:
    if baseline.running_eur is not None:
        return ()
    why = (
        "it does not serve its load"
        if baseline.state == C.NOT_SERVED
        else "its optimisation gave no answer"
    )
    return (
        dataclasses.replace(_NO_DIFFERENCE, text=_NO_DIFFERENCE.text.format(why=why)),
    )


def _reserve_only_after(baseline: normal_operation.Normal) -> tuple[C.LeftOut, ...]:
    """The mark on the yearly difference where the site as it is does not keep the project's rule for running without the
    grid."""
    if baseline.without_rule is None:
        return ()
    return (
        C.LeftOut(
            "reserve_cost",
            "The site as it is today does not keep the project’s rule for running without the grid, so its running cost "
            "leaves that reserve out. What upgrades that keep it add a year includes the cost of keeping it",
            C.EITHER,
        ),
    )


def _least_cost(site: _Site, judge: Judge) -> str | None:
    """What the project's own optimisation would build so that the site serves its load, in words. A comparison only:
    the search starts from the site as it is. None for a site that needs nothing."""
    if judge.baseline.state != C.NOT_SERVED:
        return None
    n = site.network.copy()
    found = normal_operation.dispatch(n, site.config, site.folder, stop=site.stop)
    if found.state == C.NOT_SERVED:
        return "Also with every size free, the project's own optimisation does not serve every load"
    if found.solved is None:
        return (
            "Which sizes would serve the load at the least cost could not be worked out"
        )
    built = []
    for df in ("generators", "storage_units", "links", "lines", "transformers"):
        rows = getattr(found.solved, df)
        size = "p_nom" if "p_nom" in rows else "s_nom"
        unit = "MW" if size == "p_nom" else "MVA"
        for name, row in rows[rows[f"{size}_extendable"].astype(bool)].iterrows():
            if row[f"{size}_opt"] > max(row[f"{size}_min"], 0.0) + _STILL_MW:
                built.append((row[f"{size}_opt"], (name, unit)))
    if not built:
        return None
    built.sort(key=lambda x: -x[0])
    most = reliability.MOST_NAMED
    names = [f"“{name}” ({size:,.4g} {unit})" for size, (name, unit) in built[:most]]
    more = len(built) - len(names)
    return (
        "For comparison, and not part of this design: the sizes with the lowest yearly cost that serve the load when "
        f"nothing fails are {', '.join(names)}{f' and {more} more' if more > 0 else ''}"
    )


def _baseline(site: _Site, first: C.Evaluated, needed: str | None) -> C.Baseline:
    # Whether it serves its load stands beside the note, with the reason (`Evaluated.dispatch`).
    note = {
        C.SERVED: "The site as it is today serves every load when nothing fails",
        C.NOT_SERVED: "This is the site as it is today. The upgrades also have to add what serves the load when "
        "nothing fails",
    }.get(first.dispatch, "This is the site as it is today")
    if needed:
        note += f". {needed}"
    if site.idle:
        note += f". Not counted as supply: {reliability.named(site.idle)}, because no hour gives it any capacity"
    return C.Baseline(
        kind=C.AS_IS,
        note=note,
        result=first,
        batteries=tuple(site.batteries),
        no_outage_data=tuple(site.no_data),
    )


def _room_told(normal: normal_operation.Normal, untold: set[str]) -> list[C.LeftOut]:
    """What the result says about the room on the grid import of its chosen set."""
    from services.solver import import_room

    checked = ROOM_IS_CHECKED.format(check=grid_checks.LOSS_OF_ONE)
    out = [C.LeftOut("import_room_not_asked", NO_ROOM.format(why=why) + ("" if why == import_room.NO_STUDY else checked), C.WORSE) for why in sorted(untold)]  # fmt: skip
    if normal.without_room:
        out.append(C.LeftOut("import_room", NO_ROOM.format(why=normal.without_room) + checked, C.WORSE))  # fmt: skip
    elif normal.room_eur is None:
        out.append(C.LeftOut("import_room_cost", ROOM_COST_UNKNOWN, C.EITHER))
    elif normal.room_eur > _SAME_COST * abs(normal.running_eur or 0.0):
        money = fmt_money_short(normal.room_eur, "EUR").replace("\xa0", " ")
        out.append(C.LeftOut("import_room_cost", ROOM_COSTS.format(money=money), C.EITHER))  # fmt: skip
    if normal.after_loss:
        mw, contracted = normal.after_loss
        places = 1 if f"{mw:.1f}" != f"{contracted:.1f}" else 2
        said = ABOVE_CONTRACT.format(mw=f"{mw:.{places}f}", contracted=f"{contracted:.{places}f}")  # fmt: skip
        out.append(C.LeftOut("import_after_loss", said, C.EITHER))
    if normal.mixed_hours:
        out.append(C.LeftOut("equal_batteries", _both_ways(normal.mixed_hours, normal.mixed_units), C.EITHER))  # fmt: skip
    return out


def _both_ways(hours: int, names: tuple[str, ...]) -> str:
    shown = [f"“{x}”" for x in names[:5]]
    if len(names) > 5:
        shown.append(f"{len(names) - 5} more")
    listed = f"{', '.join(shown[:-1])} and {shown[-1]}" if len(shown) > 1 else "".join(shown)  # fmt: skip
    pair = len(names) == 2
    return BOTH_WAYS.format(
        hours=f"{hours} hour{'s' if hours != 1 else ''}",
        some="one" if pair else "some",
        names=listed,
        others="the other discharges" if pair else "others discharge",
        those="those hours" if hours != 1 else "that hour",
    )


def _ranked_behind(minimise: str, up: C.Upgrade, was: float, now: float) -> bool:
    """Whether another set that meets the goal cost more than the chosen one did and costs less than it does. Only
    where the sets are ranked by what they cost over their life: the running cost has no part in a ranking by investment.
    """
    return minimise == C.LIFETIME_COST and any(
        i != up.chosen
        and x.fits() is True
        and x.annual_cost_eur is not None
        and was <= x.annual_cost_eur < now
        for i, x in enumerate(up.simulated)
    )


def _repriced(up: C.Upgrade, was: normal_operation.Normal, now: normal_operation.Normal) -> C.Upgrade:  # fmt: skip
    """``up`` with the running cost of its chosen set taken from ``now``, the dispatch its grid checks are of."""
    row = up.row
    if row.annual_cost_eur is None or None in (was.running_eur, now.running_eur):
        return up
    running = now.running_eur - was.running_eur
    wear = 0.0
    if None not in (was.wear_eur, now.wear_eur):
        wear = now.wear_eur - was.wear_eur
    parts = dict(row.annual_parts)
    parts[C.OPERATION] += running - wear
    parts[C.CELL_WEAR] += wear
    new = dataclasses.replace(row, annual_parts=parts, annual_cost_eur=math.fsum(parts.values()))  # fmt: skip
    simulated = tuple(new if i == up.chosen else x for i, x in enumerate(up.simulated))
    confirmed = up.confirmed
    if confirmed is not None:
        confirmed = dataclasses.replace(confirmed, annual_parts=parts, annual_cost_eur=new.annual_cost_eur)  # fmt: skip
    return dataclasses.replace(up, simulated=simulated, confirmed=confirmed)


def _compliance(site: _Site, judge: Judge, up: C.Upgrade, taken, run: job.Run) -> tuple[C.Compliance, tuple[C.LeftOut, ...], normal_operation.Normal | None]:  # fmt: skip
    from services import campus_electrical_service as ce

    design, units = up.row.design, up.row.units
    if "electrical_model" in {a.part for a in site.facts.absent}:
        why = "this build of the app has no campus study"
        return (
            C.Compliance(design, C.NOT_RUN, (), reason=why, cause=C.MODEL_ABSENT),
            (),
            None,
        )
    island = judge._as_written(units)
    code = None if site.facts.grid == C.GRID_ABSENT else taken.grid_code
    normal = judge.dispatched(units)
    # The site without upgrades is what every cost is a difference to: its dispatch is not corrected.
    kept: dict | None = {} if units.counts else None
    try:
        compliance, not_covered = grid_checks.run(
            judge._built(units),
            site.config,
            island,
            site.folder,
            code,
            taken.pins[inputs.GRID_CODE],
            design,
            stop=run.stop,
            normal=normal,
            kept=kept,
        )
    except ce.CampusRunAborted as exc:
        raise S.Stopped from exc
    now = (kept or {}).get("normal")
    return compliance, not_covered, None if now is normal else now


def _reasons(compliance: C.Compliance) -> tuple[str, ...]:
    """Why this design is not validated."""
    told = {
        C.FAIL: C.CHECKS_FAIL,
        C.OPEN: C.CHECKS_OPEN,
        C.NOT_RUN: f"The grid checks were not made: {compliance.reason}",
    }.get(compliance.status)
    flow = "No load flow of the outage states was made"
    return (flow, told) if told else (flow,)


def _steps(up: C.Upgrade, compliance: C.Compliance, seconds) -> tuple[C.Step, ...]:
    def step(name, engine, told="", reason=None):
        status = C.DONE if reason is None else C.NOT_RUN
        return C.Step(
            name, status, engine, VERSION, seconds.get(name, 0.0), told, reason
        )

    return (
        step(C.BASELINE, NAME, "the site without upgrades"),
        step(C.UPGRADE, NAME, f"{up.count} of {up.of} sets simulated"),
        step(
            C.OUTAGE_LOAD_FLOW,
            "load flow",
            reason="this version makes no load flow of the outage states",
        ),
        step(
            C.COMPLIANCE,
            grid_checks.NAME,
            told=f"{len(compliance.checks)} checks",
            reason=compliance.reason if compliance.status == C.NOT_RUN else None,
        ),
    )


def _not_modelled(site: _Site) -> tuple[str, ...]:
    out = [
        k
        for k in C.NOT_MODELLED
        if k not in (C.OTHER_CAUSES, *C.MUST_STAY_ON, C.MAINTENANCE_SEASON)
    ]
    if site.fleet.inputs.pockets:
        out += C.MUST_STAY_ON
    return tuple(out)


def _time_basis(site: _Site, judge: Judge) -> C.TimeBasis:
    solved = judge.baseline.solved
    n = site.network if solved is None else solved
    return _hours(n, site.config.commercial, site.folder)


def _hours(n, commercial, folder: pathlib.Path) -> C.TimeBasis:
    from services import year_basis
    from services.adequacy import ram_inputs

    # Whether there are any is what counts. Windows that cannot be read count as some.
    windows = int(ram_inputs.maintenance_note(folder) is not None)
    return _of_hours(
        lambda: year_basis.read(
            n, commercial=commercial, maintenance_windows=windows
        ).time_basis()
    )


def _of_hours(read: Callable):
    try:
        return read()
    except ValueError as exc:
        raise job.Refused(
            f"The app cannot tell which hours the model covers: {exc}",
            "Hours of the model",
            "project",
        ) from exc


def _money_year(config) -> int:
    """The year whose prices the project's costs are in."""
    found = (config.finance or {}).get("currency_year")
    if not found:
        raise job.Refused(
            "The project does not say which year its prices are of. Set “Currency year” in the finance inputs.",
            "Currency year",
            "finance",
        )
    try:
        if float(found) == int(float(found)):
            return int(float(found))
    except (TypeError, ValueError, OverflowError):
        pass
    raise job.Refused(
        "“Currency year” in the finance inputs is not a whole year. Correct it, and start again.",
        "Currency year",
        "finance",
    )
