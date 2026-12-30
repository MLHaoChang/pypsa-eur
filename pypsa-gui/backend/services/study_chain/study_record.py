# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
What the project's own reliability study records on its study chain (issue 78 of ``dc-template-study-chain``): the
reliability stage, with the firm floor and the derates that a "Three futures" copy would hand to planning
(``ram_stage``).

The study makes one ``StudyRecord``. ``read_inputs`` runs under the hold that copies the network, ``keep_network`` on
that copy before the study changes it, so the record is made from the project as the study found it and an edit made
later leaves it out of date. ``write`` runs once the study has finished, outside the project's locks, and never raises.

The stage is done only with a floor made from sizes that an optimisation gave for the project as it was. Where the study
has run and there is none, the stage says so with what is missing (an attempt, ``mark_attempt``); a record from before
is kept but no longer speaks for the project. A study that failed does the same. One that the user stopped leaves
the stage as it was.

The study's own verdict on the goal goes into the record, and is what a reader is told: the diagram's availability is a
check beside it, never the answer.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import pathlib
from collections.abc import Mapping

from services import project_meta, study_chain
from services.study_chain import bundle as B
from services.study_chain import marking, ram_stage
from services.study_chain import record as R

logger = logging.getLogger(__name__)

#: The table that the project's reliability record cites; it goes wherever the record goes.
TABLE_FILE = "reliability_exchange.json"
LABEL = "Firm floor and derates"
#: The stage a finished study marks.
STAGE = "ram"
#: The ``stale_because`` codes that a new study settles without a new optimisation.
STUDY_ALONE = (R.SIZES_CODE, R.SETTINGS_CODE, R.STUDY_CODE, "basis:")
RAN = "The reliability study has run, but "
NO_OPTIMISATION = (
    f"{RAN}this step also needs the sizes of an optimisation that matches the project. "
    "Run the optimisation, then the study again."
)
NO_GOAL = (
    f"{RAN}the project has no availability goal, so there is nothing to plan for. "
    "Set the goal, then run the study again."
)
NO_VERDICT = (
    RAN + "it gave no verdict on the project's goal of {project} h a year. "
    "The study's page says why. Run the whole study again once that is solved."
)
OTHER_GOAL = (
    RAN
    + "with a goal of {study} h a year, and the project's saved goal is {project} h a year. "
    "Save the project with the goal you want, then run the study again."
)
NO_EXCHANGE = (
    f"{RAN}what it hands to planning could not be worked out. "
    "Run the study again. If this stays, tell the person who looks after the app."
)
FAILED = "The reliability study did not finish. Run it again."
_STATE = {"pass": "reached", "fail": "missed"}
_SIZED = (
    ("generators", "Generator", "p_nom"),
    ("links", "Link", "p_nom"),
    ("lines", "Line", "s_nom"),
    ("transformers", "Transformer", "s_nom"),
    ("storage_units", "StorageUnit", "p_nom"),
    ("stores", "Store", "e_nom"),
)
#: How many differences between the study's network and the project's a sentence names.
_NAMED = 3


class NothingToHand(str):
    """The reason when a study has no floor to hand on. ``solve_first``: what helps changes the network, so the
    optimisation runs again before the study."""

    def __new__(cls, reason: str, solve_first: bool):
        out = super().__new__(cls, reason)
        out.solve_first = solve_first
        return out


class ProjectGone(RuntimeError):
    """The project's folder no longer holds a project."""


def sizes(n) -> dict[str, float]:
    """The size an optimisation gave every asset it may size, by class and name, and where it built in stages each
    stage's. A size that is not a number is left out, so it never matches one that is."""
    out = {}
    for table, cls, attr in _SIZED:
        df = getattr(n, table)
        for name, size in df.loc[
            df[f"{attr}_extendable"].astype(bool), f"{attr}_opt"
        ].items():
            out[f"{cls} {name}"] = float(size)
    stages = (getattr(n, "meta", None) or {}).get("vintage_results")
    for cls, assets in (stages if isinstance(stages, dict) else {}).items():
        for name, entry in (assets if isinstance(assets, dict) else {}).items():
            for stage in (entry.get("periods") if isinstance(entry, dict) else 0) or ():
                key = f"{cls} {name} {stage.get('build_year')}"
                out[key] = float(stage.get("p_nom_opt"))
    # A solver may write minus zero.
    return {k: v + 0.0 for k, v in out.items() if math.isfinite(v)}


def _engine(record: Mapping) -> dict:
    """What says which calculation a study was made with."""
    from services.adequacy import assumed_ranges, engine_revision, study_rules

    keys = (engine_revision.ENGINE_KEY, assumed_ranges.RECORD_KEY, study_rules.KEY)
    return {k: record[k] for k in keys if k in record}


def setting_of(name: str) -> str:
    """The ``stale_because`` code of a changed settings file, by the setting that a page shows."""
    from services import template_marker
    from services.adequacy import grid_limits, island_config
    from services.campus_electrical_service import CAMPUS_FILE, SUBDIR
    from services.solver import island

    which = {
        island_config.SIDECAR_NAME: "island",
        island.CUTS_FILE: "frequency_cuts",
        f"{SUBDIR}/{CAMPUS_FILE}": "frequency",
        grid_limits.SIDECAR_NAME: "connection_limits",
        template_marker.MARKER_FILE: "site",
    }.get(name)
    return f"{R.SETTINGS_CODE}:{which}" if which else R.SETTINGS_CODE


def moved(project_dir, n, pinned: Mapping) -> tuple[list[str], bool]:
    """What changed of ``pinned`` (``record.STUDY_PINS``) since the study, as ``stale_because`` codes, and whether
    something could not be compared. ``n``: the project's network, None when it cannot be read now."""
    from services.adequacy import assumed_ranges, engine_revision, study_rules
    from services.adequacy.front_runner import study_basis_moved

    because, unread = [], n is None
    if n is not None:
        try:
            same = R.same_sizes(sizes(n), pinned["sizes"])
        except Exception:  # noqa: BLE001 - a damaged network: nothing says the sizes are the same
            logger.warning("the project's sizes cannot be read", exc_info=True)
            same, unread = True, True
        if not same:
            because.append(R.SIZES_CODE)
    files = study_basis_moved(project_dir, pinned["files"])
    because += sorted({setting_of(name) for name in files or ()})
    engine = pinned["engine"]
    try:
        corrected = (
            engine.get(engine_revision.ENGINE_KEY) != engine_revision.ENGINE_REVISION
            or assumed_ranges.ends_changed(engine)
            or study_rules.outdated(engine, n)
        )
    except Exception:  # noqa: BLE001 - as for the sizes: it is not known
        logger.warning("the study's calculation cannot be compared", exc_info=True)
        corrected, unread = False, True
    if corrected:
        because.append(R.STUDY_CODE)
    return because, unread or files is None


def lost_tables(project_dir, records: Mapping) -> dict[str, str]:
    """``{STAGE: why}`` when the table that the project's reliability record names is gone or no longer the one it was
    made with."""
    raw = records.get(STAGE)
    cited = raw.get("artefacts") if isinstance(raw, Mapping) else None
    for artefact in cited if isinstance(cited, list) else ():
        held = artefact.get("sha256") if isinstance(artefact, Mapping) else None
        if held is None:
            continue
        try:
            data = (pathlib.Path(project_dir) / TABLE_FILE).read_bytes()
        except OSError:
            return {STAGE: "the table of its firm floor cannot be read"}
        if hashlib.sha256(data).hexdigest() != held:
            return {STAGE: "the table of its firm floor has changed since"}
    return {}


def _units(models: Mapping) -> dict[str, tuple[float, float]]:
    """Size and unavailability of every block of the diagrams, by name."""
    from services.adequacy import rbd

    return {
        c.name: (c.capacity_mw, c.q)
        for m in models.values()
        if m is not None
        for c in rbd.components(m.root)
        if c.capacity_mw > 0
    }


NO_BAD_CASE = ". No bad case is known, so the floor may be too low"


def _assumed_data(n, models: Mapping) -> list[dict]:
    """One assumption for each machine in the diagrams whose failure data are an assumed range: the floor counts one
    end of it, the bad one where the range has one (``occurrence.resolve_outage_params``)."""
    from services.adequacy import assumed_ranges, rbd

    counted = {
        c.name: c.q
        for m in models.values()
        if m is not None
        for c in rbd.components(m.root)
        if c.source == assumed_ranges.SOURCE
    }
    if not counted:
        return []
    tables = [getattr(n, t) for t, _c, _s in _SIZED]
    asked = {
        name: assumed_ranges.range_of(df.loc[name])
        for df in tables
        if assumed_ranges.CLASS_COL in df.columns
        for name in df.index.intersection(list(counted))
    }
    out = []
    for name, q in sorted(counted.items()):
        known = (ends := asked.get(name)) is None or ends.bad is not None
        case, note = ("bad", "") if known else ("good", NO_BAD_CASE)
        out.append(
            {
                "item": f"Failure data of “{name}” are assumed: the firm floor counts the {case} case, "
                f"out {100 * q:.3g} % of the time{note}",
                "provenance": "assumed",
                "moves_result": True,
            }
        )
    return out


def differences(models: Mapping, studied) -> str | None:
    """How the network the study worked with (``studied``, after the site type's settings and its own optimisation)
    differs from the project's in what the diagram reads, as one sentence; None without a difference."""
    from services.adequacy.rbd import period_rbds
    from services.reports.evidence import _and

    ours = _units(models)
    try:
        theirs = _units(period_rbds(studied)) if studied is not None else None
    except ValueError:
        theirs = None
    if theirs is None:
        return "The network that the study worked with could not be compared with the project's."

    def other(a, b) -> bool:
        return not math.isclose(a, b, rel_tol=1e-4, abs_tol=1e-3)

    said = []
    for name in sorted(ours.keys() | theirs.keys()):
        mine, its = ours.get(name, (0.0, None)), theirs.get(name, (0.0, None))
        if other(mine[0], its[0]):
            said.append(f"“{name}” with {its[0]:.4g} MW instead of {mine[0]:.4g} MW")
        elif other(mine[1], its[1]):
            said.append(f"“{name}” with other failure data")
    if not said:
        return None
    more = len(said) - _NAMED
    if more > 0:
        said = [*said[:_NAMED], f"{more} more"]
    return f"The study worked with {_and(said)}; the firm floor uses the project's own values."


def _always_out(names: list[str]) -> str | None:
    """Why the floor and the study can disagree on machines without failure data."""
    from services.reports.evidence import _and

    if not names:
        return None
    one = len(names) == 1
    return (
        f"{_and([f'“{n}”' for n in names])} {'has' if one else 'have'} no failure data: the firm floor counts "
        f"{'it' if one else 'them'} as always out, the study as never failing, so the two can disagree."
    )


class StudyRecord:
    """One study's record on the project in ``ctx``; a project that was never saved records nothing."""

    def __init__(self, ctx, record: dict) -> None:
        self._ctx, self._record = ctx, record
        self._project = getattr(ctx, "project_uuid", None)
        self._dir = self._folder()
        self._rows: list | None = None
        self._network = None
        self._left_out: tuple[list[dict], dict] = ([], {})
        self._limits: dict[str, dict] = {}
        self._optimised = False
        self._problem: Exception | None = None

    def _folder(self) -> pathlib.Path | None:
        folder = getattr(self._ctx, "storage_dir", None)
        return pathlib.Path(folder) if folder else None

    def read_inputs(self) -> None:
        """Under the hold that copies the network: what the study finds in the project."""
        if self._dir is None:
            return
        try:
            from services.workflow_tools import solve_freshness

            self._optimised = solve_freshness(self._ctx)["results_current"]
            self._rows, problem = study_chain._ledger(self._dir)
            if self._rows is None:
                raise study_chain.StudyChainStoreError(problem)
            self._limits = study_chain.stage_limits(self._dir, STAGE)
            self._left_out = ram_stage.not_modelled(self._dir)
        except Exception as exc:  # noqa: BLE001 - said by `write`
            logger.exception("what the study finds in the project cannot be read")
            self._problem = exc

    def keep_network(self, network) -> None:
        """The study's private copy, before the study changes it."""
        if self._dir is None or not self._optimised:
            return
        try:
            self._network = network.copy()
        except Exception as exc:  # noqa: BLE001 - said by `write`
            logger.exception("the study's network cannot be kept")
            self._problem = exc

    def write(self, status: str, report: dict | None = None, studied=None) -> None:
        """Mark the stage once the study has ended: ``report`` as stored, ``studied`` the network of its own solve."""
        if self._dir is None or status == "aborted":
            return
        if getattr(self._ctx, "project_uuid", None) == self._project:
            self._dir = self._folder() or self._dir  # renamed since the study started
        runs = None  # what the user still has to run, once the study itself went well
        try:
            overrides, problem = project_meta.read_key_checked(
                self._dir, B.OVERRIDES_KEY
            )
            if overrides is not None:
                return  # a "Three futures" copy: its stages belong to its own run
            if problem:
                raise study_chain.StudyChainStoreError(problem)
            reason = FAILED
            if status == "done":
                runs = [marking.RELIABILITY_STUDY]
                reason = self._store(report or {}, studied)
                if reason == NO_OPTIMISATION or getattr(reason, "solve_first", False):
                    runs = [marking.OPTIMISATION, *runs]
        except ProjectGone:
            logger.info("the study's project is gone; nothing recorded")
            return
        except Exception:  # noqa: BLE001 - the study itself is fine
            logger.exception("the study's record was not written")
            reason = NO_EXCHANGE
        if reason is None:
            return
        try:
            study_chain.mark_attempt(
                self._dir,
                STAGE,
                R.FAILED,
                reason=reason,
                guard=self._still_there,
                next_runs=runs,
            )
        except Exception:  # noqa: BLE001
            logger.exception("the reliability stage was not marked")

    def _store(self, report: dict, studied) -> str | None:
        """Write the table and the record; else why the stage is not done."""
        from services.adequacy.eh_review import review_report
        from services.adequacy.verdict_line import verdict_line
        from services.study_chain import availability as AV

        if self._problem is not None:
            raise self._problem
        if not self._optimised or self._network is None:
            return NO_OPTIMISATION
        goal = self._limits["availability"]["value"]
        if goal is None:
            return NO_GOAL
        summary = review_report(report, self._record)["summary"]
        aimed = summary.get("target_lole_h")
        if aimed is None:
            return NO_VERDICT.format(project=f"{float(goal):g}")
        if not math.isclose(aimed, float(goal), rel_tol=1e-9):
            return OTHER_GOAL.format(study=f"{aimed:g}", project=f"{float(goal):g}")
        stamp = report.get("input_stamp") or {}
        verdict = {
            "state": _STATE.get(summary.get("verdict"), "not_decided"),
            "line": (verdict_line(summary) or "Not decided").rstrip("."),
        }
        left_out, fields = self._left_out
        study = {
            "sizes": sizes(self._network),
            "files": self._record.get("sidecar_digests") or {},
            "engine": _engine(self._record),
        }
        # Named by what it read and found: the same study run again gives the same record, which then stays as it is.
        run_id = R.fingerprint([stamp.get("digest"), goal, study, verdict, left_out])
        artefact_id = f"{TABLE_FILE}#{run_id}"
        try:
            ex = ram_stage.exchange(
                self._network,
                AV.availability_from_lole(float(goal)),
                artefact_id,
                run_id,
            )
        except ram_stage.NothingHeld as held:
            cause = held.reason.removeprefix(f"{ram_stage.NO_FLOOR_HELD}: ")
            return NothingToHand(
                f"{RAN}there is no firm floor to hand to planning: {cause} {held.next_step}",
                held.network_edit,
            )
        failed = sorted(
            {
                name
                for m in ex.models.values()
                if m is not None
                for name in m.assumptions.get("assumed_failed") or ()
            }
        )
        notes = [differences(ex.models, studied), _always_out(failed)]
        if said := " ".join(filter(None, notes)):
            verdict["note"] = said
        table = json.dumps({**ex.table, **fields, "study_verdict": verdict}, indent=2)
        self._write_both(
            table,
            network_fingerprint=stamp.get("digest"),
            solve_rules=stamp.get("solve_rules"),
            all_rows=self._rows,
            judged=self._limits,
            artefacts=[
                {
                    "kind": "table",
                    "id": artefact_id,
                    "label": LABEL,
                    "sha256": hashlib.sha256(table.encode()).hexdigest(),
                }
            ],
            assumptions=left_out
            + [
                {
                    "item": f"No failure data for “{name}”: counted as always out",
                    "provenance": "assumed",
                    "moves_result": True,
                }
                for name in failed
            ]
            + _assumed_data(self._network, ex.models),
            study=study,
            verdict=verdict,
            **ex.record,
        )
        return None

    def _write_both(self, table: str, **kw) -> None:
        """The table first, inside the record's own write, so the two always belong together; a refused record puts the
        table back."""
        from services.atomic_io import atomic_write_bytes

        path = self._dir / TABLE_FILE
        before: list[bytes | None] = []

        def guard(stored) -> None:
            self._still_there(stored)
            before.append(path.read_bytes() if path.exists() else None)
            atomic_write_bytes(path, table.encode())

        try:
            study_chain.record_stage(self._dir, STAGE, guard=guard, **kw)
        except Exception:
            if before and before[0] is None:
                path.unlink(missing_ok=True)
            elif before:
                atomic_write_bytes(path, before[0])
            raise

    def _still_there(self, _stored) -> None:
        # under the lock of the write; a deleted project's folder is moved away, so no write can bring it back
        if not project_meta.meta_path(self._dir).is_file():
            raise ProjectGone("the project's folder no longer holds a project")
