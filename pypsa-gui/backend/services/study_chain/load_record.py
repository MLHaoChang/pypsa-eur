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
#: The inputs of a torsional limit that the grid study may assume, as the load profile's card names them.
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


def battery(manifest: dict, name: str, power: float, hours: float) -> tuple[str, str]:
    """``(state, sentence)`` of the battery ``name`` of ``power`` MW and ``hours`` h against what the profile asks for. Below the
    energy it has to move it is too small whatever part of it may be used. Between that and the nameplate energy the
    usable part decides, so an assumed one leaves the goal open."""
    from services.solver.load_smoothing import value
    from services.solver.load_smoothing_store import below, shortfall

    needs = [
        value(manifest["requirements"], k)
        for k in ("power_mw", "energy_mwh", "nameplate_mwh")
    ]
    if not all(R._plain_number(v) and v >= 0 for v in needs):
        raise ValueError("a requirement is not a number of 0 or more")
    if not all(R._plain_number(v) and v >= 0 for v in (power, hours)):
        return (
            NOT_DECIDED,
            f"The size of the battery “{name}” is not a number. Check it in the battery's settings",
        )
    need_mw, moves, need_mwh = needs
    energy = power * hours
    band, assumed = _band(manifest)
    has = f"has {power:.4g} MW and {energy:.4g} MWh"
    short = shortfall(power, hours, need_mw, need_mwh)
    if short == "power":
        return (
            MISSED,
            f"The battery “{name}” is too small: it {has}, and the load needs {need_mw:.4g} MW",
        )
    if short == "energy" and assumed and not below(energy, moves):
        return NOT_DECIDED, (
            f"The battery “{name}” {has}. That is enough for the {moves:.4g} MWh it has to move, but if it may only be used "
            f"{band}, it needs {need_mwh:.4g} MWh. That range is assumed: enter it in the load profile's settings"
        )
    if short == "energy":
        return (
            MISSED,
            f"The battery “{name}” is too small: it {has}, and the load needs {need_mwh:.4g} MWh",
        )
    return REACHED, (
        f"The battery “{name}” is large enough: it {has}, and the load needs {need_mw:.4g} MW and {need_mwh:.4g} MWh"
        + (f", if the battery may be used {band} (assumed)" if assumed else "")
    )


def _name(row: dict) -> str:
    span = f"{row['f_lo_hz']:g} to {row['f_hi_hz']:g} Hz"
    if not row.get("machine") or not row.get("mode_hz"):
        return span
    return f"{row['machine']} at {row['mode_hz']:g} Hz ({span})"


def _named(rows: list[dict]) -> str:
    return ". ".join(f"{_name(r)}: {r['reason'].rstrip('.')}" for r in rows)


def torsional(found: dict | None, power: float | None) -> list[tuple[str, str]]:
    """``(state, sentence)`` for the machines' torsional limits, ``found`` being ``load_smoothing_store``'s answer: None
    where the grid study gives none, and then nothing is said. ``power``: the battery's, None when it is not known."""
    from services.solver.load_smoothing_store import below
    from services.solver.torsional_bands import ASSUMED_INPUTS

    if found is None:
        return []
    if found["state"] != "current":
        return [
            (
                NOT_DECIDED,
                f"The torsional limits are not checked: {found['reason'].rstrip('.')}",
            )
        ]
    by: dict[str, list] = {}
    for row in found["rows"]:
        by.setdefault(row["state"], []).append(row)
    out = []
    if rows := by.pop("fail", None):
        out.append((MISSED, f"The torsional limit is not kept. {_named(rows)}"))
    if rows := by.pop("emt", None):
        out.append(
            (
                NOT_DECIDED,
                "The torsional limits need an EMT study, which this step does not replace: "
                + ", ".join(map(_name, rows)),
            )
        )
    shaped, passed = by.pop("pass_shaped", []), by.pop("pass", [])
    if rows := [r for rs in by.values() for r in rs]:
        out.append(
            (NOT_DECIDED, f"Some torsional limits are not checked. {_named(rows)}")
        )
    if shaped:
        need = found["power_floor_mw"]
        short = power is not None and below(power, need)
        state = MISSED if short else NOT_DECIDED if power is None else REACHED
        out.append(
            (
                state,
                "The torsional limits are kept only with at least "
                f"{need:.4g} MW of battery power for smoothing: {', '.join(map(_name, shaped))}",
            )
        )
    judged = [r for r in passed if r["limit_mw"] is not None]
    if judged:
        out.append(
            (
                REACHED,
                f"Within the torsional limit: {', '.join(map(_name, judged))}",
            )
        )
    if free := [r for r in passed if r["limit_mw"] is None]:
        out.append((REACHED, _named(free)))
    names = {a for r in shaped + judged for a in r["assumed"]}
    if names:
        listed = ", ".join(_ASSUMED_WORDS[a] for a in ASSUMED_INPUTS if a in names)
        out.append((REACHED, f"The torsional limits rest on assumed values: {listed}"))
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
        from services.solver.torsional_bands import read_bands

        run = ("current", self._manifest, None)
        read = read_bands(self._dir)
        bands = S._torsional(read, run)
        if bands and bands["state"] == "current" and len(bands["rows"]) != len(read[0]):
            bands = {"state": "not_evaluated", "reason": NO_FIGURE}
        n = self._probe.still
        name = V.run_unit(n)
        unit = n.storage_units.loc[name]
        size = "p_nom"
        if bool(unit.get("p_nom_extendable", False)):
            size = "p_nom_opt" if self._probe.optimised() else None
        if size is None:
            return [(NOT_DECIDED, NO_SIZE.format(name)), *torsional(bands, None)]
        power = float(unit[size])
        state, line = battery(self._manifest, name, power, float(unit["max_hours"]))
        if state == REACHED and _bridges(self._dir, name):
            line = f"{line}. {BRIDGES}"
        return [(state, line), *torsional(bands, power)]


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
