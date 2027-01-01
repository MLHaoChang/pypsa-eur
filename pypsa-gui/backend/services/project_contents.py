"""What a project is: the one table of the files and folders a project folder
holds, and which operations carry each one (project-io issue 01, PROJ-SELF-1).

Every copy path reads this table: the bundle export and import
(`routers/projects.py`), Save-As / Save-a-Copy (`_carry_sidecars_on_move`), a
scenario fork (`create_scenario`, `services/study/forks.py`), a snapshot
(`routers/snapshots.py`) and a template instantiation. The lists those modules
used to keep by hand (`_BUNDLE_FILES`, `_BUNDLE_DIRS`, ...) are derived from it
in `routers/projects.py`, so a new sidecar is added here once.

Names are literals, not the services' constants: importing every owning service
here would pull half the app into the router at import time. The guard in
`tests/test_project_contents.py` walks every module-level `SIDECAR_NAME` and
`*_FILE` constant and fails when one is neither in this table nor in
`NOT_CARRIED`, and fails when a table entry has no writer.

`experiments/` is deliberately absent: its plans name other projects' ids, so a
copy would hold duplicate or dangling plans (`test_bundle_provenance` pins it).
"""

from __future__ import annotations

import codecs as _codecs
import json as _json
import os as _os
import re as _re
import stat as _stat
import unicodedata as _unicodedata
import zipfile as _zipfile
import zlib as _zlib
from dataclasses import dataclass, field
from pathlib import PurePosixPath as _Posix

import numpy as _np

#: The operations a project's contents travel through.
BUNDLE = "bundle"  # export to .pypsaproj.zip and import from it
SAVE_AS = "save_as"  # Save-As / Save-a-Copy into another project
FORK = "fork"  # a scenario fork and the study option forks
SNAPSHOT = "snapshot"  # snapshot create, and its restore
TEMPLATE = "template"  # copied from a template folder into a new project
OPS = (BUNDLE, SAVE_AS, FORK, SNAPSHOT, TEMPLATE)

FILE, DIR = "file", "dir"

#: Groups, which the derived lists in `routers/projects.py` split on.
#: SIDECAR: a top-level file. CAMPUS: a file under `campus_electrical/`.
#: FOLDER: working-state folder. HISTORY: append-only records (SR-1, F10).
SIDECAR, CAMPUS, FOLDER, HISTORY = "sidecar", "campus", "folder", "history"

_ALL = frozenset({BUNDLE, SAVE_AS, FORK, SNAPSHOT})


@dataclass(frozen=True)
class Entry:
    path: str
    kind: str
    group: str
    carried_by: frozenset
    why: str
    #: op -> sub-paths of a DIR entry that op leaves out (and, on a snapshot
    #: restore, leaves in place on the live side).
    skip: dict = field(default_factory=dict)
    #: True for a name whose writer is still in review; the guard accepts a
    #: table entry without a writer only when this is set.
    pending_writer: str = ""


def _f(path, ops, why, group=SIDECAR, **kw):
    return Entry(path, FILE, group, frozenset(ops), why, **kw)


#: The files a model importer may store beside network.nc; `services.model_import_service`
#: refuses any other name a reader returns (project-io 04).
IMPORTER_SIDECARS = (
    "psse_case.json",
    "psse_dynamics.json",
    "psse_contingencies.json",
    "plexos_areas.json",
    "plexos_fuel_prices.json",
)


def _importer(path):
    return _f(path, _ALL, "an importer's record of the source model it read")


def _marker_entry() -> Entry:
    """The template marker's row. Named here only to say which operations copy
    it; every read goes through `services.template_marker` (its test exempts
    this function, as it does `solve_capture.sidecars`)."""
    return _f(
        "eh_template.json",
        _ALL - {FORK} | {TEMPLATE},
        "the template marker (UM07-KIND-1)",
    )


TABLE: tuple[Entry, ...] = (
    _f("network.nc", _ALL, "the network"),
    _f("user_ts.json", _ALL, "uploaded time series"),
    _f("solver_config.json", _ALL | {TEMPLATE}, "solver settings"),
    _f(
        "metadata.json",
        _ALL,
        "name, scenario labels, results flags and the project kind",
    ),
    _f(
        "reliability_exchange.json",
        _ALL,
        "the firm floor and derates that the study chain's reliability record in metadata.json names",
    ),
    _f("layout.json", _ALL, "diagram layout"),
    _f("results_state.pkl", _ALL, "side results of the last solve"),
    _f(
        "solve_snapshot.nc",
        _ALL,
        "the network the last solve solved, served while its run is stale (pg 14)",
    ),
    _f("adequacy_worksheet.json", _ALL, "the adequacy worksheet"),
    _f("adequacy_stress_scenarios.json", _ALL | {TEMPLATE}, "Class-C stress scenarios"),
    _f("asset_health.json", _ALL, "outage-rate provenance ledger (review S7)"),
    # DC chain 72: the user's own groups over this network's element names;
    # a template ships none (it would be a file nobody wrote).
    _f("adequacy_common_cause.json", _ALL, "common-cause groups fmeca and the MC read"),
    # DC chain 72 PR 2a: likewise the user's own maintenance windows.
    _f("adequacy_maintenance.json", _ALL, "maintenance windows fmeca and the MC read"),
    _f("sites.json", _ALL, "3D site view: sites, boundaries, placements"),
    _f("site_anchor.json", _ALL, "the confirmed site anchor (SC-01a)"),
    _f("map_layout.json", _ALL, "map view: routed branches, dragged bubbles"),
    _f("island_config.json", _ALL | {TEMPLATE}, "island control modes and dynamics"),
    _f("island_cuts.json", _ALL, "frequency cuts the user applied"),
    _f("library_refs.json", _ALL, "Library series pins (WP1.1c)"),
    _f("flow_acks.json", _ALL, "acknowledged project-flow warnings"),
    _f("flow_scope.json", _ALL, "the Run's work cards (W4a)"),
    _f("grid_readiness_limits.json", _ALL, "the user's grid-readiness limits"),
    _f("market_pack.json", _ALL, "what the last market-pack apply wrote (SCU06 K8a)"),
    _f(
        "sensitivity_case.json",
        _ALL - {FORK},
        "a case's baseline record; a fork of a case is not that case",
    ),
    # Dropped by every copy path until project-io 01. A fork does not take
    # them: a sensitivity case reads its base's marker (template_marker), and a
    # copy of its own would cut that link.
    _marker_entry(),
    _f(
        "cases.json",
        _ALL - {FORK} | {TEMPLATE},
        "a template's pre-built sensitivity cases",
    ),
    *(_importer(p) for p in IMPORTER_SIDECARS),
    _f("import_report.json", _ALL, "what a model import read, mapped and assumed"),
    # The campus electrical study (plan C9). A bundle carries the named files; Save As and a scenario carry
    # these outside `run/`, and both run folders below (E7-05, `services.campus_copy`). A saved snapshot carries none.
    # The grid-code documents and drafts stay with their licensee, so an uploaded grid code does too.
    *(
        _f(
            f"campus_electrical/{p}",
            {BUNDLE} if p.startswith("run/") else {BUNDLE, SAVE_AS, FORK},
            "campus electrical study",
            group=CAMPUS,
        )
        for p in (
            "campus_input.yaml",
            # What an edit of the island settings left in the campus file, and the settings it last followed.
            "island_sync.json",
            # DC 14 S3: the layout the campus file was drafted from, and the
            # one the run took (the layout pin; ``dc_layout``).
            "dc_layout_drafted.json",
            "run/dc_layout_used.json",
            "campus_assets.yaml",
            "run/campus_assets_used.yaml",
            "run/campus_investment.csv",
            "run/campus_cost.csv",
            "run/campus_compliance_invested.csv",
            "run/campus_invest_scope.json",
            "run/campus_branch_years.json",
            "island_study.json",
            # The project's grid code (GRID-04).
            "grid_code.json",
            # The background harmonics measurement the user uploaded, and its record (grid-compliance 29).
            "background/measurement.csv",
            "background/meta.json",
            # The TSO contingency list the user uploaded, its label map and its record (grid-compliance 26).
            "contingency_list/tso.con",
            "contingency_list/tso.csv",
            "contingency_list/tso.conmap.csv",
            "contingency_list/meta.json",
        )
    ),
    _f(
        "campus_electrical/settings.json",
        {SAVE_AS, FORK},
        "the last grid run's settings (N-1, margin, grid code), which the next run starts from",
        group=CAMPUS,
    ),
    _f(
        "campus_electrical/draft_notes.json",
        {SAVE_AS, FORK},
        "what drafting the campus file left out, shown beside it",
        group=CAMPUS,
    ),
    _f(
        "campus_electrical/gfm_applied.json",
        {SAVE_AS, FORK},
        "converter settings applied to this grid model and not solved since",
        group=CAMPUS,
    ),
    _f(
        "campus_electrical/control_applied.json",
        {SAVE_AS, FORK},
        "the converter settings from before the control strategy was applied",
        group=CAMPUS,
    ),
    *(
        Entry(
            f"campus_electrical/{d}",
            DIR,
            CAMPUS,
            frozenset({SAVE_AS, FORK}),
            "a grid run's results, whole, so that the copy can tell whether they are current (E7-05)",
            skip={
                op: (
                    "psse",
                    "powerfactory",
                    "psse_status.json",
                    "powerfactory_status.json",
                    "compliance",
                    "judgment_source.json",
                    ".emt_results",
                )
                for op in (SAVE_AS, FORK)
            },
        )
        for d in ("run", "run_milp")
    ),
    Entry("uploads", DIR, FOLDER, _ALL, "chat uploads"),
    Entry("reports", DIR, FOLDER, _ALL, "study reports"),
    Entry("studies", DIR, FOLDER, _ALL, "decision-study sidecars"),
    Entry("sites", DIR, FOLDER, _ALL, "3D site context"),
    # The grid-compliance tracker (GC-09): deliverable statuses, TSO comment log,
    # pack history. Project data, so it travels with the project; the lock file
    # beside it is a runtime lock and stays behind.
    Entry(
        "grid_compliance",
        DIR,
        FOLDER,
        _ALL,
        "the grid-compliance tracker",
        skip={op: ("tracker.lock",) for op in sorted(_ALL)},
    ),
    Entry(
        "library",
        DIR,
        FOLDER,
        _ALL,
        "copies of the pinned Library payloads (project-io 03)",
    ),
    Entry(
        "run_evidence",
        DIR,
        HISTORY,
        frozenset({BUNDLE, SAVE_AS}),
        "run history; a restore must not erase later runs, a fork did not run them",
    ),
    # The planning -> dynamics study. Its `run/` is a result: a snapshot leaves
    # it out (and a restore leaves the live one), so a restored study reads
    # stale through the normal checks. A fork keeps the base's kind and carries
    # gridspine/ without run/ (project-io 06); it clears the dispatch-source
    # paths so it never reads the base's files (PIO06-FORK-1).
    Entry(
        "gridspine",
        DIR,
        FOLDER,
        frozenset({BUNDLE, SAVE_AS, FORK, SNAPSHOT}),
        "the planning -> dynamics study",
        skip={SNAPSHOT: ("run",), FORK: ("run",)},
    ),
)

#: Module-level `SIDECAR_NAME` / `*_FILE` names that are NOT table entries, and why.
NOT_CARRIED: dict[str, str] = {
    ".eh_template.lock": "a lock file",
    ".metadata.lock": "a lock file",
    ".lock": "a lock file",
    ".uploads.lock": "a lock file",
    ".adequacy_ram_inputs.lock": "a lock file",
    "install.json": "the app install record, not a project file",
    "HARMONIC_FILTER_NOT_EXPORTED.txt": "written only inside a campus bundle download zip (DC review 08), never a project file",
    "OUT_OF_DATE.txt": "written only inside a grid study or campus bundle download zip, never a project file",
    "secret-key": "the app's session-signing key in the app-data dir (live-voice 18), never a project file",
    "live-fetch-audit.key": "the live-fetch audit HMAC key in the app-data dir (SCU 05 L4, dev/local mode only), never a project file",
    "chat.jsonl": "a per-conversation thread; forks copy it themselves",
    "study_solve.nc": "the Guided study's solve, saved beside the project for the grid checks and the investment case (DC coherence 04): read only while its run record is served here, so a copy, bundle, fork or snapshot never carries it",
    "study_solve.json": "the stamp of study_solve.nc (its run id and sha256); never carried, as study_solve.nc",
    "investment_sensitivity.json": "the investment case's sensitivity run: its queue jobs and record belong to this project folder; a copy runs its own (business-case 20)",
    "scenario_bundle_result.json": "a scenario-bundle fork's planning table: the fork's own stage record names it; a copy runs its own (DC chain 31)",
    "scenario_bundle_ram.json": "a scenario-bundle fork's RAM exchange: the fork's own RAM stage record cites it; a copy runs its own (DC chain 17)",
    "chosen.json": "inside control_settings/: the user's pick of an intent-comparison run held in this process (DC 10a); a copy runs and picks its own",
    "control_settings.json": "inside control_settings/: the sheet of the user's pick, bound to its chosen.json (DC 10a, GK A (50)); a copy picks its own",
    "control_settings.csv": "inside control_settings/: the sheet of the user's pick, bound to its chosen.json (DC 10a, GK A (50)); a copy picks its own",
    # Inside a folder the table carries whole.
    "record.json": "inside integrated_design_undo/: the one stored undo of a taken design, for this project folder alone (Shapes 09)",
    "before.json": "inside integrated_design_undo/, as record.json",
    "before.nc": "inside integrated_design_undo/, as record.json",
    "solve_check.json": "inside gridspine/run/ (GridSpine coherence 01); a bundle import drops the network path it names",
    "comments.json": "inside reports/",
    "context.json": "inside sites/",
    "generation.json": "inside sites/",
    "thumb.png": "inside sites/",
    # Inside grid_compliance/, which the table carries whole (the lock is skipped).
    "tracker.json": "inside grid_compliance/",
    "tracker.lock": "inside grid_compliance/; a lock file",
    # Campus electrical files the bundle does not carry (plan C9).
    "campus_cost_basis.json": "campus: derived on every run",
    "island_differences.json": "campus: derived on every run (island settings against the campus file)",
    "island_reserves_kept.json": "campus: derived on every run (whether its dispatch keeps the reserves for running without the grid)",
    "campus_milp_basis.json": "campus: derived on every run",
    "campus_milp_summary.json": "campus: derived on every run",
    "campus_profile_used.json": "campus: derived on every run",
    "background_used.json": "campus: derived on every run (the background harmonics the run took)",
    "contingency_list_used.json": "campus: derived on every run (the TSO contingency list the run took)",
    "campus_ratings_library.yaml": "campus: the library a run's ratings were priced from, kept with the run",
    "psse_status.json": "campus: derived on every run (the PSS/E bundle outcome)",
    "powerfactory_status.json": "campus: derived on every run (the PowerFactory bundle outcome)",
    "judgment_source.json": "campus: which EMT bundle a run's judgment came from; stays with that judgment",
    "market_prices.json": "the ENTSO-E zone pick: a copy decides again from the site pin",
}


def entries(
    op: str, *, kind: str | None = None, group: str | None = None
) -> tuple[Entry, ...]:
    """The table entries `op` carries, in table order."""
    if op not in OPS:
        raise ValueError(f"unknown operation: {op}")
    return tuple(
        e
        for e in TABLE
        if op in e.carried_by
        and (kind is None or e.kind == kind)
        and (group is None or e.group == group)
    )


def names(
    op: str, *, kind: str | None = None, group: str | None = None
) -> tuple[str, ...]:
    return tuple(e.path for e in entries(op, kind=kind, group=group))


def entry(path: str) -> Entry | None:
    return next((e for e in TABLE if e.path == path), None)


def skipped(dname: str, op: str) -> tuple[str, ...]:
    """The sub-paths of folder `dname` that `op` leaves out."""
    e = entry(dname)
    return tuple(e.skip.get(op, ())) if e else ()


def allows_member(member: str) -> bool:
    """True when a bundle zip member is a path the table lets an import write."""
    if member in names(BUNDLE, kind=FILE):
        return True
    top = member.split("/", 1)[0]
    return member != top and top in names(BUNDLE, kind=DIR)


#: A bundle's own record of its members (issue 02). Only `bundle_manifest`
#: writes and reads it; it is never unpacked into a project.
MANIFEST = "manifest.json"


# ── Safe bundle staging (issue 01, GK B I2) ──────────────────────────────────

#: The most a bundle may unpack to. The upload itself is capped by
#: `services.upload_guard`; this caps what its members inflate to.
MAX_UNPACKED_BYTES = int(
    _os.environ.get("PYPSA_GUI_MAX_BUNDLE_UNPACKED_BYTES", str(4 * 1024**3))
)
#: The most a campus file or an asset library of a bundle may hold. The editor keeps at most 1 MB of either; twice
#: that leaves room for one that the app drafted or wrote with longer line ends.
MAX_YAML_BYTES = 2_000_000


class BundleRefused(ValueError):
    """A bundle that may not be imported: `detail` is the 400's body, an
    `error_kind` and a message a user can act on."""

    def __init__(self, detail: dict):
        super().__init__(detail["message"])
        self.detail = detail
        self.kind = detail["error_kind"]
        self.message = detail["message"]


def _folded(member: str) -> str:
    # NFC as well: macOS stores names decomposed, so "é" and "e\u0301" are one file there.
    return "/".join(
        _unicodedata.normalize("NFC", p.rstrip(". ")).casefold()
        for p in member.split("/")
    )


#: How many levels a JSON file of a project may have; none of the app's own comes near it.
MAX_JSON_DEPTH = 100
#: For each byte, the levels it adds.
_LEVELS = _np.zeros(256, _np.int64)
_LEVELS[[*b"[{"]], _LEVELS[[*b"]}"]] = 1, -1
_NOT_NESTING = bytes(set(range(256)) - set(b'[]{}"\n'))
_ESCAPED = _re.compile(rb"\\[^\n]")
_CHUNK = 1 << 18


def _nested(zf: _zipfile.ZipFile, info: _zipfile.ZipInfo) -> int:
    """How many levels the JSON member ``info`` has, counted without parsing it; the most of a line for JSON lines.
    It is read in pieces and counted only until it has more than ``MAX_JSON_DEPTH``."""
    lines = info.filename.lower().endswith("l")
    most = level = in_text = 0
    rest, decode = b"", bytes
    try:
        with zf.open(info) as part:
            code = _json.detect_encoding(part.peek(4)[:4])
            if not code.startswith("utf-8"):
                decode = _codecs.getincrementaldecoder(code)("replace").decode
            for piece in iter(lambda: part.read(_CHUNK), b""):
                if decode is not bytes:
                    piece = decode(piece).encode("utf-8", "replace")
                piece = rest + piece
                if lines:
                    piece = piece.replace(b"\r", b"\n")
                piece = _ESCAPED.sub(b"", piece)
                # The other half of a last backslash is in the next piece.
                rest = piece[-1:] if piece.endswith(b"\\") else b""
                marks = _np.frombuffer(
                    piece.translate(
                        None, _NOT_NESTING if lines else _NOT_NESTING + b"\n"
                    ),
                    _np.uint8,
                )
                if not marks.size:
                    continue
                # The last line end up to each mark: a text and the levels end with their line.
                at = _np.arange(marks.size)
                line = _np.maximum.accumulate(_np.where(marks == ord("\n"), at, -1))
                quotes = _np.cumsum(marks == ord('"'))
                texts = quotes - _np.where(line >= 0, quotes[line], -in_text)
                steps = _np.cumsum(_np.where(texts % 2, 0, _LEVELS[marks]))
                levels = steps - _np.where(line >= 0, steps[line], -level)
                most, level, in_text = (
                    max(most, int(levels.max())),
                    int(levels[-1]),
                    int(texts[-1] % 2),
                )
                if most > MAX_JSON_DEPTH:
                    break
    except (
        _zipfile.BadZipFile,
        _zlib.error,
        EOFError,
        NotImplementedError,
        RuntimeError,
    ):
        return 0  # whoever unpacks it says what is wrong with the archive
    return most


def _shown(name: str) -> str:
    """A bundle's file name as a sentence can hold it."""
    name = "".join(c if c.isprintable() else "?" for c in name)
    return name if len(name) <= 100 else name[:99] + "…"


def screen_members(
    zf: _zipfile.ZipFile, *, max_unpacked: int | None = None
) -> tuple[list[str], list[str]]:
    """`(allowed, ignored)` member names of a bundle zip, or `BundleRefused`.

    Refused: an absolute path, a `..` part, a drive letter or backslash, a
    symlink, two members that are one file on a case-folding file system
    (case, trailing dot or space), and members that unpack to more than
    `MAX_UNPACKED_BYTES`. Ignored (reported, never written): a member the
    table does not list. Directory entries and `MANIFEST` are neither.
    """
    cap = MAX_UNPACKED_BYTES if max_unpacked is None else max_unpacked
    allowed, ignored, seen, total = [], [], {}, 0
    for info in zf.infolist():
        name = info.filename
        if info.is_dir():
            continue
        parts = _Posix(name).parts
        if (
            "\\" in name
            or name.startswith("/")
            or ".." in parts
            or not parts
            or (len(parts[0]) >= 2 and parts[0][1] == ":")
        ):
            raise BundleRefused(
                {
                    "error_kind": "bundle_unsafe_path",
                    "message": f"The bundle holds '{_shown(name)}', a path outside the project. Nothing was imported.",
                }
            )
        if _stat.S_ISLNK(info.external_attr >> 16):
            raise BundleRefused(
                {
                    "error_kind": "bundle_unsafe_path",
                    "message": f"The bundle holds '{_shown(name)}' as a link. Nothing was imported.",
                }
            )
        folded = _folded(name)
        if folded in seen:
            raise BundleRefused(
                {
                    "error_kind": "bundle_name_clash",
                    "message": f"The bundle holds both '{_shown(seen[folded])}' and '{_shown(name)}', which are one file "
                    "on Windows and macOS. Nothing was imported.",
                }
            )
        seen[folded] = name
        total += info.file_size
        if total > cap:
            raise BundleRefused(
                {
                    "error_kind": "bundle_too_large",
                    "message": f"The bundle unpacks to more than {cap // 1024**2} MB. Nothing was imported.",
                }
            )
        if (
            folded.startswith("campus_electrical/")
            and folded.endswith(".yaml")
            and info.file_size > MAX_YAML_BYTES
        ):
            raise BundleRefused(
                {
                    "error_kind": "bundle_too_large",
                    "message": f"The bundle's file '{_shown(name)}' is larger than {MAX_YAML_BYTES // 10**6} MB. "
                    "Nothing was imported.",
                }
            )
        if folded.endswith((".json", ".jsonl")) and _nested(zf, info) > MAX_JSON_DEPTH:
            raise BundleRefused(
                {
                    "error_kind": "bundle_corrupt",
                    "message": f"The bundle's file '{_shown(name)}' cannot be read. Nothing was imported.",
                }
            )
        if name != MANIFEST:
            (allowed if allows_member(name) else ignored).append(name)
    for folded, name in seen.items():
        parts = folded.split("/")
        for i in range(1, len(parts)):
            parent = "/".join(parts[:i])
            if parent in seen:
                raise BundleRefused(
                    {
                        "error_kind": "bundle_unsafe_path",
                        "message": f"The bundle holds '{_shown(seen[parent])}' as a file and '{_shown(name)}' inside it. "
                        "Nothing was imported.",
                    }
                )
    return allowed, ignored
