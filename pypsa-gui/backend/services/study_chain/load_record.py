# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
What generating the load profile records on the study chain (issue 78 of ``dc-template-study-chain``): the stage "Load
and load-side BESS".

The record names the run and pins nothing of the network: the run's own fingerprint covers all it read (the load's
set-up, the settings, the ramp limit, the time zone and the battery's efficiencies), so prices and an applied schedule
leave the stage as it is. Every read compares that fingerprint with the project as it is now, from the run's manifests.

Whether the battery is large enough is worked out on every read too (``Now.verdict``), since its size changes after the
run. A copy of the project does not hold the run's files, so there the stage asks for the profile again.
"""

from __future__ import annotations

import logging
import pathlib
from typing import NamedTuple

import numpy as np

from services import project_meta, study_chain
from services.study_chain import bundle as B
from services.study_chain import record as R
from services.study_chain.run_record import ProjectGone

logger = logging.getLogger(__name__)

#: The stage a generated load profile marks, and the criterion it is made for.
STAGE, RAMP = "load", "poc_ramp"
NOT_BUILT = "The load profile could not be made from these settings. Change them, then generate it again."
NOT_STORED = "The load profile could not be saved. Generate it again."
NOT_RECORDED = (
    "The load profile was generated, but its study record could not be written. "
    "Generate it again. If this stays, tell the person who looks after the app."
)
REACHED, MISSED, NOT_DECIDED = R.VERDICTS
_WORST_FIRST = (MISSED, NOT_DECIDED, REACHED)
NOT_FINISHED = "The load profile was not finished. Generate it again."
CANT_COMPARE = "The app can't check now whether the battery is large enough"
CANT_READ = "The figures of the load profile cannot be read. Generate it again"
NO_SIZE = (
    "The size of the battery “{}” is not known: no optimisation matches the project now. "
    "Run the optimisation"
)
NO_FIGURE = (
    "the load profile does not hold a figure for each of them. Generate it again"
)
#: What to do about a battery that is too small: one whose size is entered, and one that the optimisation sizes.
ENLARGE, RAISE = (
    "Make it larger",
    "Raise its minimum size and run the optimisation again",
)
LET_IT_WORK = "Raise the share of its power that it may use to charge and discharge (p_min_pu and p_max_pu)"
SMOOTH_LESS = "smooth the load less, then generate the load profile again if you changed its settings"
#: What to do where the load is not shaped at all: more battery power would change nothing.
SHAPE = "Switch on “Shape the load around shaft-oscillation bands” in the load profile's settings"
#: The inputs of a shaft-oscillation limit that the grid study may assume, as the load profile's card names them.
_ASSUMED_WORDS = {"eps": "oscillation tolerance", "clearance": "frequency clearance"}

#: A battery that also carries the load through an outage may be emptied by the smoothing first.
BRIDGES = "Not checked here: whether it still bridges an outage at its lowest charge"


def _bridges(project_dir, name: str) -> bool:
    """Whether the island data holds the battery for riding through an outage: a UPS, or ride-through storage. Data
    that cannot be read may hold it, so it counts."""
    from services.adequacy.grid_readiness import _read_json, _ups_names
    from services.adequacy.island_config import SIDECAR_NAME

    path = pathlib.Path(project_dir) / SIDECAR_NAME
    if not path.is_file():
        return False
    island = _read_json(path)
    units, needs = (
        (island.get("units", {}), island.get("requirements", {}))
        if isinstance(island, dict)
        else (None, None)
    )
    listed = needs.get("ride_through_storage", []) if isinstance(needs, dict) else None
    if not isinstance(units, dict) or not isinstance(listed, list):
        return True
    return name in _ups_names(island) or name in listed


def _band(manifest) -> tuple[str, bool]:
    lo, hi = manifest["soc_band"]
    if not (R._plain_number(lo) and R._plain_number(hi) and 0 <= lo < hi <= 1):
        raise ValueError("the usable part of the battery is not a range")
    return f"from {100 * lo:.3g} % to {100 * hi:.3g} %", str(
        manifest["soc_source"]
    ).startswith("assumed")


class Size(NamedTuple):
    """The battery in one investment period (None: the plan has none). ``usable``: the MW it can both take and give in
    every hour of it."""

    power: float
    hours: float
    usable: float
    period: int | None = None

    def has(self) -> str:
        part = (
            f" (only {self.usable:.4g} MW of it can be used in every hour)"
            if self.usable < self.power
            else ""
        )
        return f"has {self.power:.4g} MW{part} and {self.power * self.hours:.4g} MWh"


def _sizes(n, name: str, column: str) -> list[Size]:
    """The battery ``name`` in each investment period: nothing where it is not built yet or at its end of life."""
    from services.adequacy.activity import active_mask, period_capacities
    from services.adequacy.stress_bundle import periods_of

    unit = n.storage_units.loc[name]
    give = n.get_switchable_as_dense("StorageUnit", "p_max_pu")[name]
    take = -n.get_switchable_as_dense("StorageUnit", "p_min_pu")[name]
    share = (
        np.clip(np.minimum(give.to_numpy(float), take.to_numpy(float)), 0.0, 1.0) + 0.0
    )
    out = []
    for period in periods_of(n):
        power, hours = float(unit[column]), slice(None)
        if period is not None:
            hours = n.snapshots.get_level_values(0) == period
            steps = period_capacities(
                n, "storage_units", "StorageUnit", "p_nom", int(period)
            )
            on = bool(active_mask(n, "storage_units", int(period))[name])
            power = float(steps.get(name, power if on else 0.0))
        usable = power * float(share[hours].min())  # a gap stays a gap
        out.append(Size(power, float(unit["max_hours"]), usable, period))
    return out


def battery(
    manifest: dict, name: str, size: Size, *, optimised: bool = False
) -> tuple[str, str]:
    """``(state, sentence)`` of the battery ``name`` of ``size`` against what the profile asks for. Below the
    energy it has to move it is too small whatever part of it may be used. Between that and the nameplate energy the
    usable part decides, so an assumed one leaves the goal open. ``optimised``: the optimisation chose the size."""
    from services.solver.load_smoothing import value
    from services.solver.load_smoothing_store import below, shortfall

    needs = [
        value(manifest["requirements"], k)
        for k in ("power_mw", "energy_mwh", "nameplate_mwh")
    ]
    if not all(R._plain_number(v) and v >= 0 for v in needs):
        raise ValueError("a requirement is not a number of 0 or more")
    if not all(R._plain_number(v) and v >= 0 for v in size[:3]):
        return (
            NOT_DECIDED,
            f"The size of the battery “{name}” is not a number. Check it in the battery's settings",
        )
    need_mw, moves, need_mwh = needs
    energy, has = size.power * size.hours, size.has()
    band, assumed = _band(manifest)
    short = shortfall(size.power, size.hours, need_mw, need_mwh)
    weak = below(size.usable, need_mw)
    if short == "energy" and assumed and not weak and not below(energy, moves):
        return NOT_DECIDED, (
            f"The battery “{name}” {has}. That is enough for the {moves:.4g} MWh it has to move, but if it may only be used "
            f"{band}, it needs {need_mwh:.4g} MWh. That range is assumed: enter it in the load profile's settings"
        )
    both = f"it {has}, and the load needs {need_mw:.4g} MW and {need_mwh:.4g} MWh" + (
        f", if the battery may be used {band} (assumed)" if assumed else ""
    )
    if not (short or weak):
        return REACHED, f"The battery “{name}” is large enough: {both}"
    step = RAISE if optimised else f"{ENLARGE}, or {SMOOTH_LESS}"
    if not short:
        step = LET_IT_WORK
    return MISSED, f"The battery “{name}” is too small: {both}. {step}"


def in_every_period(
    manifest: dict, name: str, sizes: list[Size], *, optimised: bool = False
) -> tuple[str, str]:
    """``battery`` over the plan's periods. The profile is made for one load, and that of an earlier period is not known:
    a battery that falls short in only some of them leaves the goal open."""
    found = [(s, battery(manifest, name, s, optimised=optimised)) for s in sizes]
    if len({state for _, (state, _) in found}) == 1:
        return min(found, key=lambda f: f[0].usable)[1]
    size, (_, line) = next(f for f in found if f[1][0] != REACHED)
    if size.power == 0:
        return NOT_DECIDED, (
            f"The battery “{name}” is not in service in {size.period}: it is built later, or at the end of its life. Check "
            "its build year and lifetime"
        )
    return NOT_DECIDED, (
        f"The battery “{name}” is not large enough in every period. In {size.period}: {line}. The load profile is made for "
        f"one load, and the app can't tell whether the load of {size.period} needs as much"
    )


def _name(row: dict) -> str:
    span = f"{row['f_lo_hz']:g} to {row['f_hi_hz']:g} Hz"
    if not row.get("machine") or not row.get("mode_hz"):
        return span
    return f"{row['machine']} at {row['mode_hz']:g} Hz ({span})"


def _named(rows: list[dict]) -> str:
    return ". ".join(f"{_name(r)}: {r['reason'].rstrip('.')}" for r in rows)


def torsional(
    found: dict | None,
    power: float | None,
    *,
    least: float | None = None,
    whole: float | None = None,
    optimised: bool = False,
) -> list[tuple[str, str]]:
    """``(state, sentence)`` for the machines' shaft-oscillation limits, ``found`` being ``load_smoothing_store``'s answer: None
    where the grid study gives none, and then nothing is said. ``power``: the battery's, None when it is not known.
    ``least``: what it has in the plan's period with the least, when that is less.
    ``whole``: its size, when it can use only ``power`` of it in every hour.
    ``optimised``: as in ``battery``."""
    from services.solver.load_smoothing import NOT_SHAPED
    from services.solver.load_smoothing_store import below
    from services.solver.torsional_bands import ASSUMED_INPUTS

    if found is None:
        return []
    if found["state"] != "current":
        return [
            (
                NOT_DECIDED,
                f"The shaft-oscillation limits are not checked: {found['reason'].rstrip('.')}",
            )
        ]
    by: dict[str, list] = {}
    for row in found["rows"]:
        by.setdefault(row["state"], []).append(row)
    out = []
    if rows := by.pop("fail", None):
        off = any(r["reason"] == NOT_SHAPED for r in rows)
        step = SHAPE if off else "Add battery power or smooth the load profile further"
        out.append(
            (
                MISSED,
                f"The shaft-oscillation limit is not kept. {_named(rows)}. {step}, "
                "then generate the load profile again",
            )
        )
    if rows := by.pop("emt", None):
        out.append(
            (
                NOT_DECIDED,
                "The shaft-oscillation limits need an EMT study, which this step does not replace: "
                + ", ".join(map(_name, rows)),
            )
        )
    shaped, passed = by.pop("pass_shaped", []), by.pop("pass", [])
    if rows := [r for rs in by.values() for r in rs]:
        out.append(
            (
                NOT_DECIDED,
                f"Some shaft-oscillation limits are not checked. {_named(rows)}",
            )
        )
    if shaped:
        need = found["power_floor_mw"]
        short = power is not None and below(power, need)
        state = MISSED if short else NOT_DECIDED if power is None else REACHED
        line = (
            f"The shaft-oscillation limits are kept only with at least {need:.4g} MW of battery power for smoothing: "
            f"{', '.join(map(_name, shaped))}"
        )
        if state == REACHED and least is not None and below(least, need):
            state = NOT_DECIDED
            line = f"{line}. The battery has less in a part of the plan: {least:.4g} MW"
        if short:
            size = power if whole is None else whole
            step = RAISE if optimised else ENLARGE
            has = f"the battery has {size:.4g} MW"
            if power < size:
                has = f"{has} (only {power:.4g} MW of it can be used in every hour)"
                step = step if below(size, need) else LET_IT_WORK
            line = f"{line}, and {has}. {step}"
        out.append((state, line))
    judged = [r for r in passed if r["limit_mw"] is not None]
    if judged:
        out.append(
            (
                REACHED,
                f"Within the shaft-oscillation limit: {', '.join(map(_name, judged))}",
            )
        )
    if free := [r for r in passed if r["limit_mw"] is None]:
        out.append((REACHED, _named(free)))
    names = {a for r in shaped + judged for a in r["assumed"]}
    if names:
        listed = ", ".join(_ASSUMED_WORDS[a] for a in ASSUMED_INPUTS if a in names)
        out.append(
            (REACHED, f"The shaft-oscillation limits rest on assumed values: {listed}")
        )
    return out


class Now:
    """The project's load profile as it is at this read; ``probe`` is ``study_chain.NetworkProbe``."""

    def __init__(self, project_dir, probe) -> None:
        self._dir, self._probe = pathlib.Path(project_dir), probe
        self._manifest: dict | None = None

    def moved(self, pinned: dict) -> tuple[list[str], bool]:
        """What of the run (``record.LOAD_PINS``) no longer holds, as ``stale_because`` codes, and whether something
        could not be compared."""
        try:
            return self._moved(pinned)
        except Exception:  # noqa: BLE001 - a damaged file or network: it is not known
            logger.warning("the load profile cannot be compared", exc_info=True)
            return [], True

    def _moved(self, pinned: dict) -> tuple[list[str], bool]:
        from services import dc_hires_settings
        from services.adequacy.grid_readiness import RampUnreadable, ramp_in
        from services.solver import load_smoothing_store as S
        from services.solver import load_smoothing_view as V

        stored, hires = S.read_manifests(self._dir)
        if stored is None or hires is None or not S.windows_there(self._dir, hires):
            return [R.LOAD_GONE_CODE], False
        n = self._probe.still
        if n is None:
            return [], True
        try:
            ramp = ramp_in(self._dir, n)
        except RampUnreadable:
            return [], True
        spec, settings = (
            V.project_spec(self._dir),
            dc_hires_settings.project_settings(self._dir),
        )
        unit = V.run_unit(n)
        if None in (ramp, spec, settings, unit):
            return [R.LOAD_CODE], False
        load, smoothing = settings
        run = S.current_run(
            self._dir,
            n,
            spec,
            ramp,
            unit,
            load=load,
            smoothing=smoothing,
            timezone=self._probe.timezone,
            manifests=(stored, hires),
        )
        if run is None or run["digest"] != pinned["digest"]:
            return [R.LOAD_CODE], False
        self._manifest = run
        return [], False

    def verdict(self) -> dict:
        """``{"state", "line"}`` (``record.VERDICTS``) of the run that ``moved`` found to be current."""
        if self._manifest is None:
            return {"state": NOT_DECIDED, "line": CANT_COMPARE}
        try:
            found = self._found()
        except Exception:  # noqa: BLE001 - a manifest changed by hand
            logger.warning("the load profile's figures cannot be read", exc_info=True)
            found = [(NOT_DECIDED, CANT_READ)]
        found.sort(key=lambda f: _WORST_FIRST.index(f[0]))
        return {"state": found[0][0], "line": ". ".join(line for _, line in found)}

    def _found(self) -> list[tuple[str, str]]:
        from services.solver import load_smoothing_store as S
        from services.solver import load_smoothing_view as V
        from services.solver.torsional_bands import read_judged

        run = ("current", self._manifest, None)
        read = read_judged(self._dir)
        bands = S._torsional(read, run)
        if bands and bands["state"] == "current" and len(bands["rows"]) != len(read[0]):
            bands = {"state": "not_evaluated", "reason": NO_FIGURE}
        n = self._probe.still
        name = V.run_unit(n)
        unit = n.storage_units.loc[name]
        size, chosen = "p_nom", bool(unit.get("p_nom_extendable", False))
        if chosen:
            size = "p_nom_opt" if self._probe.optimised() else None
        if size is None:
            return [(NOT_DECIDED, NO_SIZE.format(name)), *torsional(bands, None)]
        sizes = _sizes(n, name, size)
        state, line = in_every_period(self._manifest, name, sizes, optimised=chosen)
        if state == REACHED and _bridges(self._dir, name):
            line = f"{line}. {BRIDGES}"
        if not all(R._plain_number(s.usable) for s in sizes):
            return [(state, line), *torsional(bands, None)]
        most, least = (f(sizes, key=lambda s: s.usable) for f in (max, min))
        limits = torsional(
            bands,
            most.usable,
            least=least.usable,
            whole=most.power,
            optimised=chosen,
        )
        return [(state, line), *limits]


def _assumed(manifest: dict, defaults: bool) -> list[dict]:
    """What the run itself assumed."""
    items = (
        ["Load profile settings: the app's own values, none were entered"]
        if defaults
        else []
    )
    band, assumed = _band(manifest)
    if assumed:
        items.append(f"The part of the battery that may be used: {band}")
    return [{"item": i, "provenance": "assumed", "moves_result": True} for i in items]


def _own(project_dir) -> bool:
    """Whether the stages of this project are its own: those of a "Three futures" copy belong to its run."""
    overrides, problem = project_meta.read_key_checked(project_dir, B.OVERRIDES_KEY)
    if problem:
        raise study_chain.StudyChainStoreError(problem)
    return overrides is None


def _guard(project_dir):
    def still_there(_stored) -> None:
        # under the lock of the write; a deleted project's folder is moved away, so no write can bring it back
        if not project_meta.meta_path(pathlib.Path(project_dir)).is_file():
            raise ProjectGone("the project's folder no longer holds a project")

    return still_there


def write(project_dir, digest: str, limits: dict | None, *, defaults: bool) -> None:
    """Mark the stage with the run ``digest``, just stored. ``limits``: ``study_chain.stage_limits`` as read before the
    run, None when it could not be read. Never raises: the run itself is fine."""
    from services.solver.load_smoothing_store import read_manifests

    try:
        if not _own(project_dir):
            return
        manifest = read_manifests(project_dir)[0]
        if limits is None or manifest is None or manifest.get("digest") != digest:
            raise study_chain.StudyChainStoreError("the run cannot be read back")
        study_chain.record_stage(
            project_dir,
            STAGE,
            judged={RAMP: limits[RAMP]},
            assumptions=_assumed(manifest, defaults),
            load={"digest": digest},
            guard=_guard(project_dir),
        )
    except ProjectGone:
        logger.info("the load profile's project is gone; nothing recorded")
    except Exception:  # noqa: BLE001
        logger.exception("the load profile's record was not written")
        failed(project_dir, NOT_RECORDED, ran=True)


def failed(project_dir, reason: str, *, ran: bool = False) -> None:
    """Mark the stage as not finished; an older record no longer speaks for it. Never raises."""
    from services.study_chain import marking

    try:
        if _own(project_dir):
            study_chain.mark_attempt(
                project_dir,
                STAGE,
                R.FAILED,
                reason=reason,
                guard=_guard(project_dir),
                next_runs=[marking.LOAD_PROFILE] if ran else None,
            )
    except Exception:  # noqa: BLE001
        logger.exception("the load stage was not marked")
