"""The year study as a JOB: one config in, one `StudyResult` out.

Increment 4, task 1. `year_study` already has the stages (`dispatch_year`,
`study_dispatch`, `resume_from_dispatch` — follow-ups F3); what a job runner
needs on top is a serialisable configuration it can store beside the project,
a progress callback, and a stop. That is all this module adds — it holds no
modelling logic, and the backend's action layer calls nothing else.

`StudyConfig` validates on construction, so an impossible run is refused
before a directory is created, let alone a solver started. The same object is
written into the manifest (`config`), which makes a finished run reproducible
from its own artifacts.
"""
import dataclasses
from pathlib import Path

from gridspine.drivers.freshness import begin_run
from gridspine.drivers.progress import PROGRESS_RECORD, Progress
from gridspine.drivers.year_study import (
    dispatch_from_external,
    dispatch_from_network,
    dispatch_year,
    resume_from_dispatch,
    study_dispatch,
)
from gridspine.schema.contracts import ContractError


@dataclasses.dataclass(frozen=True)
class StudyConfig:
    """Everything the CLI takes, as data. Validated here, not at the solver."""

    #: where the artifacts go; created by the run, not by this object
    outdir: Path
    hours: int = 8760
    k: int = 5
    window: int = 168
    overlap: int = 24
    screen: bool = True
    n2_prune_threshold_pct: float = 0.0
    #: a finished run's directory to study instead of solving (F3); when set,
    #: `hours`, `window` and `overlap` describe that run, not this one
    from_dispatch: Path = None
    #: a SOLVED PyPSA network (a project's saved `network.nc` whose generators
    #: are the detailed grid's units) to study instead of solving (increment
    #: 5, D3); exclusive with `from_dispatch`, and `hours` then describes it
    from_network: Path = None
    #: a CLIENT-supplied dispatch file (CSV/Excel) whose unit ids are the
    #: detailed grid's, read by `producers.external` (increment 7, A1);
    #: exclusive with the other two sources, and `hours` then describes it
    from_external: Path = None
    #: the demand table that goes WITH `from_external`, or None when
    #: `from_external` is one Excel workbook carrying both sheets. Not a source
    #: on its own — demand without generation is not a dispatch — so setting it
    #: alone is refused rather than left sitting in the config doing nothing.
    from_external_loads: Path = None
    #: per-study template edits applied on top of the shipped library
    #: (`templates.unit_params.load_unit_templates(overlay=...)`); the library
    #: itself is never written, so two studies can disagree about a machine and
    #: each keeps its own provenance
    templates_overlay: Path = None

    def __post_init__(self):
        object.__setattr__(self, "outdir", Path(self.outdir))
        for name in ("from_dispatch", "from_network", "from_external",
                     "from_external_loads", "templates_overlay"):
            value = getattr(self, name)
            if value is not None:
                object.__setattr__(self, name, Path(value))
        # Every pair, not a hand-written pair at a time: increment 7 added a
        # third source, and a pair left unchecked would silently pick one of
        # them and study a dispatch the caller did not ask for.
        sources = [
            name for name in ("from_dispatch", "from_network", "from_external")
            if getattr(self, name) is not None
        ]
        if len(sources) > 1:
            raise ContractError(
                f"{', '.join(sources)} are exclusive: a study has one dispatch source"
            )
        if self.from_external_loads is not None and self.from_external is None:
            raise ContractError(
                "from_external_loads needs from_external: a demand table is not a "
                "dispatch source on its own"
            )
        for name in ("hours", "k"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ContractError(f"{name} must be a positive integer, got {value!r}")
        if isinstance(self.window, bool) or not isinstance(self.window, int) or self.window <= 0 or self.window % 24:
            raise ContractError(
                f"window must be a positive whole number of days, got {self.window!r}"
            )
        if isinstance(self.overlap, bool) or not isinstance(self.overlap, int) or not 0 <= self.overlap < self.window:
            raise ContractError(
                f"overlap must satisfy 0 <= overlap < window={self.window}, got {self.overlap!r}"
            )
        if not isinstance(self.screen, bool):
            raise ContractError(f"screen must be a bool, got {self.screen!r}")
        if not isinstance(self.n2_prune_threshold_pct, (int, float)) or self.n2_prune_threshold_pct < 0:
            raise ContractError(
                f"n2_prune_threshold_pct must be >= 0, got {self.n2_prune_threshold_pct!r}"
            )

    def to_json(self) -> dict:
        d = dataclasses.asdict(self)
        d["outdir"] = str(self.outdir)
        d["from_dispatch"] = None if self.from_dispatch is None else str(self.from_dispatch)
        d["from_network"] = None if self.from_network is None else str(self.from_network)
        d["from_external"] = None if self.from_external is None else str(self.from_external)
        d["from_external_loads"] = (
            None if self.from_external_loads is None else str(self.from_external_loads)
        )
        d["templates_overlay"] = None if self.templates_overlay is None else str(self.templates_overlay)
        d["n2_prune_threshold_pct"] = float(self.n2_prune_threshold_pct)
        return d

    @classmethod
    def from_json(cls, data: dict) -> "StudyConfig":
        known = {f.name for f in dataclasses.fields(cls)}
        unknown = sorted(set(data) - known)
        if unknown:
            raise ContractError(f"StudyConfig has no field(s) {unknown}")
        return cls(**data)


def _with_actual_hours(common: dict, dispatch) -> dict:
    """`common` with the config's `hours` replaced by the dispatch's own count.

    `hours` is an input to the rolling unit commitment and means nothing for a
    source that brings its own hours — but it was carried into the manifest's
    `config` untouched, so a 2-hour study from a client's file was recorded as
    `"hours": 2` beside `"config": {"hours": 8760}`, and the config is the half
    `get_config` hands the UI and the copilot. One manifest, one hour count.
    """
    return {
        **common,
        "config_json": {
            **common["config_json"],
            "hours": int(dispatch["hour"].nunique()),
        },
    }


def _clear_stale_errors(outdir) -> None:
    """Remove the PREVIOUS run's `error_<stage>.json` artifacts.

    `drivers.status.stage_status` reads them as the state of the run, and nothing
    ever removed one — while the run directory is per project and reused, so a
    study that failed at its dispatch stage made the next, successful run of the
    same project report `failed` over a complete manifest and real bundles. An
    error artifact describes a run, so clearing them is the first thing a run
    does; anything this run fails at writes its own.
    """
    out = Path(outdir)
    if not out.is_dir():
        return
    for path in out.glob("error_*.json"):
        path.unlink(missing_ok=True)


def run_study(config: StudyConfig, progress=None, stop_event=None, project_file=None, *, network_sha256=None):
    """Run `config` to a `StudyResult`, reporting progress and honouring a stop.

    `progress(stage, done, total)` is called at every stage boundary and inside
    the three loops that take real time (UC windows, the AC year pass, the
    per-hour screening); `stop_event` needs only `is_set()`. A set stop raises
    `StudyAborted` after the stage's `StageError` artifact is written, so the
    caller sees where it stopped and a run past the dispatch stage can be
    finished later with `from_dispatch`.

    Four dispatch sources, in precedence order: `from_dispatch` (another
    study's tables), `from_network` (a solved PyPSA network — D3),
    `from_external` (the client's own tables — increment 7), else the rolling
    unit commitment on case39.

    `project_file` is the project behind a `from_dispatch` run's tables, as the
    caller knows it (`drivers.freshness.project_now`).

    `network_sha256` is the `from_network` file the caller checked; a file
    saved since then is refused (`SourceChanged`).
    """
    if not isinstance(config, StudyConfig):
        raise ContractError(f"run_study takes a StudyConfig, got {type(config).__name__}")
    _clear_stale_errors(config.outdir)
    # What this run computes from, before it computes anything: the status
    # compares it with the config as it is later (project-io 07). A previous
    # run from other inputs is superseded first, so its dispatch never reads
    # as this run's.
    begin_run(config.outdir, config)
    bus = Progress(progress, stop_event, record=Path(config.outdir) / PROGRESS_RECORD)
    try:
        return _run(config, bus, project_file, network_sha256)
    finally:
        # The record is a live view of THIS run; once it ends, done or failed,
        # the run directory keeps only its artifacts (GK P6).
        bus.close()


def _run(config: StudyConfig, bus: Progress, project_file=None, network_sha256=None):
    common = dict(
        k=config.k, screen=config.screen,
        n2_prune_threshold_pct=config.n2_prune_threshold_pct,
        progress=bus, config_json=config.to_json(),
        templates_overlay=config.templates_overlay,
    )
    if config.from_dispatch is not None:
        return resume_from_dispatch(config.from_dispatch, config.outdir, project_file=project_file, **common)
    if config.from_network is not None:
        net, registry, dispatch, loads, source = dispatch_from_network(
            config.from_network, config.outdir, progress=bus, network_sha256=network_sha256,
        )
        return study_dispatch(
            config.outdir, net, registry, dispatch, loads, dispatch_source=source,
            **_with_actual_hours(common, dispatch),
        )
    if config.from_external is not None:
        net, registry, dispatch, loads, source = dispatch_from_external(
            config.from_external, config.from_external_loads, config.outdir,
            progress=bus,
        )
        return study_dispatch(
            config.outdir, net, registry, dispatch, loads, dispatch_source=source,
            **_with_actual_hours(common, dispatch),
        )
    net, registry, dispatch, loads = dispatch_year(
        config.outdir, hours=config.hours, window=config.window,
        overlap=config.overlap, progress=bus,
    )
    return study_dispatch(
        config.outdir, net, registry, dispatch, loads,
        window=config.window, overlap=config.overlap, **common,
    )
