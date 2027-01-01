from __future__ import annotations

import contextlib
import io
import json
import logging
import os
import pathlib
import pickle
import re
import shutil
import stat
import sys
import threading
import time
import uuid
import weakref
import zipfile
from dataclasses import asdict
from datetime import datetime, timezone
from typing import Any, Literal, NamedTuple

from fastapi import APIRouter, Body, Depends, File, HTTPException, Query, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel
from sqlalchemy.orm import Session as DBSession
import local_mode
from db.models import Session as SessionRow, User
from db.session import get_db
from deps import current_session, optional_user
from models.schemas import (
    CreateScenarioRequest,
    ImportFolderRequest,
    ImportSummary,
    ProjectInfo,
    ProjectSettings,
    RenameProjectRequest,
    UpdateProjectSettingsRequest,
    UpdateScenarioRequest,
)
from services import active_project, change_log_service
from services import project_contents as PC
from services import project_meta, saved_solve
from services.ac_pf_service import LP_DISPATCH_SAVED
from services.adequacy import old_study_costs
from services.atomic_io import (
    atomic_copy,
    atomic_write_bytes,
    atomic_write_text,
    atomic_write_with,
)
from services.results import solved_hours
from services.dispatch_status import network_has_dispatch
from services.failure_taxonomy import opened_run, saved_run
from services.project_context import RESULT_STATE_KEYS
from services.provenance_graph.runs import SavedRun
from services.pypsa_service import PyPSAService
from services.solver.earlier_results import drop_a_plan_with_gaps
from services.reports import store as report_store
from services.http_filenames import content_disposition
from settings import get_settings
from starlette.responses import StreamingResponse

logger = logging.getLogger(__name__)

router = APIRouter()


class MembersRequest(BaseModel):
    """Body for PUT /{id_or_name}/members — the desired member user-id set."""

    user_ids: list[str] = []
    # Optional role per user id (project-viewer-role 01). A member with no
    # entry keeps the stored role; a new member defaults to editor.
    roles: dict[str, Literal["editor", "viewer"]] = {}
    # An empty snapshot means the page saw no members. Older clients omit it.
    read_roles: dict[str, Literal["editor", "viewer"]] = {}


# The FLAT legacy store: <root>/<display-name>/network.nc. Distinct from
# `settings.projects_root`, which is org-scoped (<root>/<org>/<project>/) —
# pointing this at that one makes every `PROJECTS_DIR / <display-name>` lookup
# address an org-UUID directory instead: `_safe_project_dir`, the legacy-mode
# fallback in `_resolve_project_src`, and the free-name search in
# `_unique_project_name` all silently resolve against the wrong tree.
#
# Deliberately a module ATTRIBUTE rather than a function: tests/conftest.py's
# `tmp_projects_dir` fixture monkeypatches this name, and nine test files
# depend on that. Only the default moved — it used to be __file__-relative,
# which lands inside a read-only app bundle once the backend is frozen.
PROJECTS_DIR = pathlib.Path(get_settings().flat_projects_root)

# What a project is, and which operation carries each part: the one table in
# `services/project_contents.py` (project-io issue 01). The lists below are
# derived from it, so a new sidecar is added there once; the reasons each
# entry travels (or not) are recorded beside it.
#
# `_BUNDLE_FILES`: the top-level files bundles, Save-As and snapshots carry.
# Every loop over it tolerates an absent file, so an older bundle or snapshot
# without a newer name still imports. Every consumer reads bytes: a folder
# belongs in the folder lists, never here (review v2 BC-4).
_BUNDLE_FILES = PC.names(PC.BUNDLE, group=PC.SIDECAR)

# Bundle files a scenario fork (`create_scenario`, the study option forks)
# must not inherit, though bundles, copies and snapshots carry them.
_FORK_SKIPPED_FILES = frozenset(f for f in _BUNDLE_FILES if PC.FORK not in PC.entry(f).carried_by)

# The campus electrical study's files under `campus_electrical/` (plan C9):
# exported and imported with the bundle, each only when it exists. Save-As and
# a scenario copy the study through `services.campus_copy`; saved snapshots do not.
_BUNDLE_CAMPUS_FILES = PC.names(PC.BUNDLE, group=PC.CAMPUS)

# Per-project folders every project-to-project transition carries (Save-As,
# scenario fork, snapshot create + restore, bundle), through
# `_copy_bundle_dirs(src, dst, op=...)`. `studies/` is not taken by the study
# option forks (`services/study/forks.py` skips it). `reports/` is copied
# report by report under the report locks (07e); `sites/` as scene closures.
_BUNDLE_DIRS = PC.names(PC.FORK, group=PC.FOLDER)

# The folders a snapshot tracks: `_BUNDLE_DIRS` plus `gridspine/` (less its
# `run/`, which a restore leaves as it is).
_SNAPSHOT_DIRS = PC.names(PC.SNAPSHOT, group=PC.FOLDER)

# Per-project HISTORY: append-only records (SR-1, F10). Bundles and Save-As
# carry them; snapshots (a restore must never erase later runs) and forks do
# not. `experiments/` is deliberately absent: its plans name other projects.
_HISTORY_DIRS = PC.names(PC.SAVE_AS, group=PC.HISTORY)

# The metadata keys a decision-study option fork carries (S4), and a tornado's
# throw-away fork (S6: `owner_variant_id`, `throwaway`). Literals, to keep
# the router free of a services.study import;
# `tests/test_study_forks.py` pins them equal to `forks.OWNER_KEYS`.
_STUDY_FORK_META_KEYS = ("owner_study_id", "owner_base_project", "owner_option_id",
                         "owner_variant_id", "throwaway")

# A scenario-bundle fork's owner keys and overrides, and a base's bundle
# index (DC chain 31): round-tripped only by a save into the project's own
# directory, like the study-fork keys. `tests/test_scenario_bundle.py` pins
# them to `forks.BUNDLE_OWNER_KEYS` and `study_chain.bundle`'s two keys.
_SCENARIO_BUNDLE_META_KEYS = ("owner_bundle_id", "owner_bundle_base", "scenario_overrides",
                              "scenario_bundle")

# The bundle files `_save_context` writes itself on every save. `_carry_sidecars_on_move`
# copies every OTHER `_BUNDLE_FILES` entry from the source project; these it must
# not touch, or it would overwrite the freshly written network with the source's.
_SAVE_WRITTEN_FILES = frozenset({"network.nc", "metadata.json", "solver_config.json", "user_ts.json", "results_state.pkl",
                                 "solve_snapshot.nc"})

# Cap on the serialized blank-canvas layout document. Even a large network's
# schematic is a few hundred KB of coordinates; 4 MB bounds a malformed or
# abusive payload without ever clipping a legitimate one.
_MAX_LAYOUT_BYTES = 4 * 1024 * 1024

# Allowed characters in a project name. Anchored, so any path separator,
# null byte, or shell metacharacter is rejected. Length capped so a single
# huge name can't fill the FS or overflow path-length limits on Windows.
_PROJECT_NAME_RE = re.compile(r"^[A-Za-z0-9_\-. ]{1,64}$")


def _rm_onexc(func, path, _exc):  # noqa: ANN001 — shutil callback signature
    """
    shutil.rmtree error callback. On Windows a read-only attribute — set
    by OneDrive's sync engine, an AV scan, or the netcdf writer — makes
    ``os.unlink`` / ``os.rmdir`` raise ``PermissionError`` (WinError 5). Clear
    the read-only bit and retry the failing op. If it STILL fails the handle
    is genuinely locked, so re-raise and let `_force_rmtree`'s retry loop back
    off and try the whole tree again.
    """
    if os.path.islink(path):
        # NEVER chmod through a link. `shutil.rmtree` refuses a symlink root
        # by routing `Cannot call rmtree on a symbolic link` here with
        # `func=os.path.islink` — and `os.path.islink(path)` does not raise, so
        # the old body SWALLOWED that refusal after chmod-ing the link's TARGET
        # to 0o200. Measured: `_force_rmtree` on `snapshots/<id> -> /some/dir`
        # returned normally, left the target in place unreadable and
        # untraversable, and the delete route answered 204. Re-raise instead.
        raise OSError(f"refusing to remove a symbolic link: {path}")
    try:
        # ADD owner write to the current mode. `os.chmod(path, S_IWRITE)` alone
        # clears the read-only attribute on Windows but SETS 0o200 on POSIX: a
        # directory whose `rmdir` then fails (not empty: a file written into it
        # mid-removal) was left untraversable, and the next `stat` of a file in
        # it raised PermissionError (CI, 13 Oct). A directory also keeps owner
        # read and traverse, so the retry can list it.
        mode = stat.S_IMODE(os.lstat(path).st_mode) | stat.S_IWRITE
        if os.path.isdir(path):
            mode |= stat.S_IRWXU
        os.chmod(path, mode)
    except OSError:
        pass
    func(path)  # re-raises if the path is still locked


# `onexc` superseded `onerror` in Python 3.12; the callback body is identical
# (it only uses func + path) so one function serves both — we just pass it
# under whichever keyword the running interpreter accepts.
_RMTREE_KW = (
    {"onexc": _rm_onexc} if sys.version_info >= (3, 12) else {"onerror": _rm_onexc}
)


def _force_rmtree(target: pathlib.Path) -> None:
    """
    `shutil.rmtree` hardened for Windows / OneDrive-synced paths.

    Handles the two failure modes that broke plain `rmtree` here:
      * read-only files / dirs — cleared via the `_rm_onexc` callback;
      * transient locks (OneDrive sync handle, AV scan, an open file) — the
        whole call is retried a few times with a short backoff.

    Raises the final ``OSError`` if the tree genuinely can't be removed — and
    refuses a symlink outright rather than retrying it four times, since no
    amount of backoff turns a link into a tree.
    """
    if target.is_symlink():
        raise OSError(f"refusing to remove a symbolic link: {target}")
    last: OSError | None = None
    for attempt in range(4):
        try:
            shutil.rmtree(target, **_RMTREE_KW)
            return
        except OSError as exc:  # noqa: PERF203 — retry is the whole point
            last = exc
            if attempt < 3:
                # 0.4s → 0.8s → 1.2s — long enough for a OneDrive/AV handle
                # to clear, short enough that a real lock fails fast-ish.
                time.sleep(0.4 * (attempt + 1))
    if last is not None:
        raise last


# Dot-prefixed, so no project or snapshot listing and no legacy scan sees it.
_RETIRED_PREFIX = ".pypsa-deleting-"


def _retire_closed_dir(target: pathlib.Path) -> pathlib.Path | None:
    """
    Move a directory whose reports are closed (`project_registry.
    reports_closed_or_409`, study harness 07f) to a hidden sibling and return
    that, or None when `target` was already gone. A report writer still
    holding the old path then finds no directory there and fails
    (`ReportProjectGone`) instead of making `reports/<id>/` again under a
    half-removed tree.

    Only the move needs the caller's locks: `_remove_retired` runs after
    them, so a large tree never keeps the network lock's 5 s waiters out
    (GK B C4). The move is retried like `_force_rmtree` (a OneDrive or AV
    handle) and raises its last `OSError`; nothing is moved then.
    """
    if target.is_symlink():
        raise OSError(f"refusing to remove a symbolic link: {target}")
    retired = target.parent / f"{_RETIRED_PREFIX}{os.urandom(6).hex()}"
    for attempt in range(4):
        try:
            os.replace(target, retired)
            return retired
        except FileNotFoundError:
            return None
        except OSError:
            if attempt == 3:
                raise
            time.sleep(0.4 * (attempt + 1))
    return None


def _remove_retired(retired: pathlib.Path | None) -> None:
    """`_force_rmtree` a directory `_retire_closed_dir` moved aside. A failure
    leaves only that hidden directory, which is logged."""
    if retired is None:
        return
    try:
        _force_rmtree(retired)
    except OSError as exc:
        logger.warning("could not remove %s: %s", retired, exc)


def _remove_closed_dir(target: pathlib.Path) -> None:
    """`_retire_closed_dir` then `_remove_retired`, for a caller whose lock
    already spans the removal (snapshot prune, inside a snapshot create)."""
    _remove_retired(_retire_closed_dir(target))


@contextlib.contextmanager
def _reports_copy_guard(src: pathlib.Path | None = None, dst: pathlib.Path | None = None,
                        *, incoming=()):
    """
    `report_store.reports_copy_lock` for a route (study harness 07e): the
    report locks a bundle copy needs, taken before its first write. Busy →
    the report routes' own 409 `report_busy`, and nothing is written.

    Take it AFTER `PyPSAService.get_lock()` when the copy holds both: no
    report writer takes the network lock inside a report lock.
    """
    try:
        with report_store.reports_copy_lock(src, dst, incoming=incoming) as held:
            yield held
    except report_store.ReportBusy as exc:
        raise HTTPException(409, {
            "error_kind": "report_busy",
            "message": "A report of this project is being written, so its reports "
                       "could not be copied; nothing was changed. Try again in a moment.",
        }) from exc


def _copy_bundle_dirs(src: pathlib.Path, dst: pathlib.Path, *, op: str = PC.FORK) -> None:
    """
    Recursively copy each project folder `op` carries (`project_contents`)
    from `src` to `dst`,
    replacing any existing destination dir of the same name. No-op for
    sources that don't exist (legacy projects predate uploads/).

    Used by Save-As / Save-a-Copy / create_scenario / snapshot create and
    restore. A dir missing from `src` leaves `dst`'s copy in place; snapshot
    restore removes it afterwards when the snapshot's capture manifest says
    the dir was absent when the snapshot was taken.

    Errors are swallowed individually per dir so a failure copying
    one dir (e.g. an in-use file in uploads/) doesn't abort the
    project save itself — a future Save will retry.

    `reports/` is copied report by report under the report locks (study
    harness 07e), taken here before any dir is touched: `ReportBusy` is
    raised, not swallowed, and nothing was written. A route holds them
    already (`_reports_copy_guard`), so this is its backstop.
    """
    import shutil as _shutil

    from services.site_scene import store as scene_store

    # A scene-enabled Site travels as its closure only (D03): the pointer and
    # the one pointed generation, read under the scene mutex. Read it before
    # touching `dst`, so a missing generation (integrity_error, raised) leaves
    # the destination as it was. Orphan, superseded and failed generations
    # are never copied.
    scene_blobs = scene_store.closure_blobs(src)
    with report_store.reports_copy_lock(src, dst):
        for dname in PC.names(op, group=PC.FOLDER):
            src_d, dst_d = src / dname, dst / dname
            if not src_d.exists():
                continue
            if keep := PC.skipped(dname, op):
                try:
                    _replace_dir_keeping(src_d, dst_d, keep)
                except OSError as exc:
                    logger.warning("bundle: copy_bundle_dir %s → %s failed: %s", src_d, dst_d, exc)
                continue
            if dname == "sites":
                _swap_in_sites(src_d, dst_d, scene_blobs)
                continue
            try:
                if dname == report_store.REPORTS_DIRNAME:
                    report_store.copy_reports(src, dst)
                    continue
                if dst_d.exists():
                    _force_rmtree(dst_d)
                _shutil.copytree(str(src_d), str(dst_d))
            except OSError as exc:
                logger.warning(
                    "bundle: copy_bundle_dir %s → %s failed: %s",
                    src_d, dst_d, exc,
                )


def _replace_dir_keeping(src_d: pathlib.Path | None, dst_d: pathlib.Path, keep: tuple[str, ...]) -> None:
    """
    Make `dst_d` a copy of `src_d` except the sub-paths `keep`: those are never
    copied from `src_d`, and `dst_d`'s own are left where they are (a snapshot
    of `gridspine/` leaves out `run/`, and its restore keeps the live `run/`).
    `src_d` None empties `dst_d` the same way.
    """
    if dst_d.exists():
        for child in list(dst_d.iterdir()):
            if child.name in keep:
                continue
            if child.is_dir() and not child.is_symlink():
                _force_rmtree(child)
            else:
                child.unlink()
    if src_d is None:
        return
    shutil.copytree(str(src_d), str(dst_d), dirs_exist_ok=True,
                    ignore=lambda d, names: [n for n in names if pathlib.Path(d) == src_d and n in keep])


def _swap_in_sites(src_d: pathlib.Path, dst_d: pathlib.Path, scene_blobs: list) -> None:
    """
    Copy `sites/` (scene dirs as their closure only) into a temp sibling, then
    swap it in. An I/O error while building it leaves `dst_d` as it was.
    """
    from services.site_scene import store as scene_store

    stamp = f"{os.getpid()}-{time.time_ns()}"
    tmp_d = dst_d.with_name(f".{dst_d.name}.tmp-{stamp}")
    old_d = dst_d.with_name(f".{dst_d.name}.old-{stamp}")
    try:
        shutil.copytree(str(src_d), str(tmp_d), ignore=scene_store.ignore_scene_dirs(src_d))
        for rel, data in scene_blobs:
            target = tmp_d / pathlib.PurePath(rel).relative_to(dst_d.name)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        if dst_d.exists():
            os.replace(dst_d, old_d)
        os.replace(tmp_d, dst_d)
    except OSError as exc:
        logger.warning("bundle: copy_bundle_dir %s → %s failed: %s", src_d, dst_d, exc)
        if old_d.exists() and not dst_d.exists():
            os.replace(old_d, dst_d)
    finally:
        for leftover in (tmp_d, old_d):
            if leftover.exists():
                _force_rmtree(leftover)


def _copy_history_dirs(src: pathlib.Path, dst: pathlib.Path) -> None:
    """`_copy_bundle_dirs` for `_HISTORY_DIRS`: Save-As / Save-a-Copy only."""
    import shutil as _shutil
    for dname in _HISTORY_DIRS:
        src_d, dst_d = src / dname, dst / dname
        if not src_d.is_dir() or src_d.is_symlink():
            continue
        try:
            if dst_d.exists():
                _force_rmtree(dst_d)
            _shutil.copytree(str(src_d), str(dst_d))
        except OSError as exc:
            logger.warning("bundle: copy_history_dir %s → %s failed: %s", src_d, dst_d, exc)


def _safe_project_dir(name: str) -> pathlib.Path:
    r"""
    Return PROJECTS_DIR/name only if name is a safe, non-traversing token.

    Two checks: (1) the name must match `_PROJECT_NAME_RE` (no `/`, no `\\`,
    no `..`, no leading `.`); (2) the resolved path must live under
    PROJECTS_DIR. Both are belt-and-suspenders — defeating either is a P0
    security incident.
    """
    if not isinstance(name, str) or not _PROJECT_NAME_RE.match(name):
        raise HTTPException(
            400,
            f"Invalid project name: {name!r}. Allowed: letters, digits, "
            f"underscore, hyphen, dot, space (max 64 chars).",
        )
    # Reject names that start with a dot — would create hidden dirs on POSIX
    # and round-trip awkwardly through Windows Explorer.
    if name.startswith(".") or name in ("..", "."):
        raise HTTPException(400, f"Project name may not start with '.': {name!r}")
    dest = (PROJECTS_DIR / name).resolve()
    try:
        # is_relative_to was added in 3.9; this codebase targets 3.13 so it's fine.
        if not dest.is_relative_to(PROJECTS_DIR.resolve()):
            raise HTTPException(400, "Path traversal rejected.")
    except ValueError:
        raise HTTPException(400, "Path traversal rejected.")
    return dest


def _resolve_project_src(
    name: str,
    db: DBSession | None,
    user: User | None,
) -> tuple[pathlib.Path, str]:
    """
    Auth-aware resolution of a project's storage dir + canonical name.

    In auth mode this uses the SAME resolution path as every other DB-backed
    project route — ``require_user`` + ``resolve_project`` (which does the
    org-scoped id/name lookup AND tree-aware ACL gating, raising 404 for both
    "no such project" and "you can't see it") + the org-scoped
    ``storage_path`` — so read-only project sub-resources (layout, statistics,
    results bundle) can't become escape hatches that bypass the ACL via a flat
    ``_safe_project_dir(name)``.

    In legacy (auth-disabled) mode it degrades to the flat
    ``PROJECTS_DIR / name`` exactly as before.

    Returns ``(storage_dir, canonical_name)`` — the canonical name is the DB
    row's name in auth mode (so a caller that addressed the project by UUID
    still gets human-readable messages) or the passed ``name`` in legacy mode.
    """
    from services import project_registry

    project_registry.require_user(user)
    project = project_registry.resolve_project(db, user, name)
    return project_registry.project_dir(project), project.name


def _meta_path(project_dir: pathlib.Path) -> pathlib.Path:
    return project_dir / "metadata.json"


# Moved verbatim to `services/atomic_io.py` (phase 1b, E5) so the destructive
# write paths below and `routers/snapshots.py` share one implementation. The
# private names stay as aliases: fourteen call sites in this module use them,
# and renaming those would turn a move into a rewrite.
_atomic_write_with = atomic_write_with
_atomic_write_text = atomic_write_text


# Keys persisted via `results_state.pkl` — must match the save block in
# `save_project`. The canonical list now lives in services/project_context.py
# (RESULT_STATE_KEYS) as the single source of truth shared with the solver-state
# shape, so the persistence layer and the state definition can't drift. Aliased
# here under the historical name used across this module + the test harness.
_RESULTS_STATE_KEYS = RESULT_STATE_KEYS


# Schema version for the results_state.pkl payload. Bump when the shape of the
# persisted side-results changes incompatibly; readers reject unknown versions
# (skip + warn) rather than misread a newer layout. v1 = the first versioned
# envelope `{"__schema__": 1, "data": {<_RESULTS_STATE_KEYS>}}`. Bundles saved
# BEFORE versioning are a bare dict (no "__schema__") and still load via the
# legacy branch in `_unwrap_results_state`.
_RESULTS_STATE_SCHEMA = 1


# ── Restricted unpickler for results_state.pkl ────────────────────────────────
# `results_state.pkl` can arrive from an UNTRUSTED source: a shared
# `.pypsaproj.zip` imported via `import_bundle` writes the bundle's pickle to the
# project dir, and `pickle.loads` on attacker-controlled bytes is arbitrary code
# execution (a malicious `__reduce__` invokes e.g. os.system). This unpickler
# allows ONLY an EXACT, enumerated set of pure-data reconstruction callables that
# a legitimate results_state (DataFrames/Series + their Index/array internals +
# plain scalars) needs, and refuses every other global. Allowlisting by exact
# `(module, name)` — NOT by namespace prefix — is essential: a prefix like
# `pandas.*` would re-admit `pandas.read_pickle` / `pandas.eval` (which re-invoke
# the UNRESTRICTED stock unpickler / evaluate expressions) and reopen the RCE.
# The set was derived empirically across many DataFrame shapes (every freq,
# Datetime/Range/Multi index, object dtype, tz-aware, datetime/Decimal scalars).
# Applied at EVERY read site, so even a malicious pkl persisted to disk by an
# import is inert on load. A blocked/corrupt payload raises and the callers
# degrade gracefully (warn + no cached results — the netcdf still carries the LP
# dispatch, which is re-derivable). A rare un-enumerated legit class also fails
# safe (results dropped, never executed).
_SAFE_UNPICKLE_GLOBALS = frozenset({
    ("builtins", "slice"),
    ("datetime", "date"), ("datetime", "datetime"), ("datetime", "time"),
    ("datetime", "timedelta"), ("datetime", "timezone"),
    ("decimal", "Decimal"),
    ("numpy", "dtype"), ("numpy", "ndarray"),
    ("numpy._core.multiarray", "_reconstruct"),   # numpy >= 2
    ("numpy.core.multiarray", "_reconstruct"),    # numpy < 2
    ("numpy._core.multiarray", "scalar"),         # numpy scalars (np.float64, …)
    ("numpy.core.multiarray", "scalar"),
    ("pandas._libs.arrays", "__pyx_unpickle_NDArrayBacked"),
    ("pandas._libs.internals", "_unpickle_block"),
    ("pandas.core.arrays.datetimes", "DatetimeArray"),
    ("pandas.core.dtypes.dtypes", "DatetimeTZDtype"),
    ("pandas.core.frame", "DataFrame"),
    ("pandas.core.series", "Series"),
    ("pandas.core.indexes.base", "Index"),
    ("pandas.core.indexes.base", "_new_Index"),
    ("pandas.core.indexes.datetimes", "DatetimeIndex"),
    ("pandas.core.indexes.datetimes", "_new_DatetimeIndex"),
    ("pandas.core.indexes.multi", "MultiIndex"),
    ("pandas.core.indexes.range", "RangeIndex"),
    ("pandas.core.internals.managers", "BlockManager"),
    ("pandas.core.internals.managers", "SingleBlockManager"),
})
_SAFE_UNPICKLE_COPYREG = frozenset({"_reconstructor", "__newobj__", "__newobj_ex__"})
# DatetimeIndex/PeriodIndex carry a freq offset (Hour, Day, MonthEnd, …) from
# this module. Rather than enumerate every offset class, allow this module but
# ONLY for genuine DateOffset subclasses (all pure data) — so any freq works
# while any non-offset callable in the module is still refused.
_SAFE_UNPICKLE_OFFSETS_MODULE = "pandas._libs.tslibs.offsets"


class _SafeResultsUnpickler(pickle.Unpickler):
    """Unpickler that admits only an exact set of pure-data classes."""

    def find_class(self, module: str, name: str):  # type: ignore[override]
        if (module, name) in _SAFE_UNPICKLE_GLOBALS:
            return super().find_class(module, name)
        if module == "copyreg" and name in _SAFE_UNPICKLE_COPYREG:
            return super().find_class(module, name)
        if module == _SAFE_UNPICKLE_OFFSETS_MODULE:
            cls = super().find_class(module, name)  # import only; not called yet
            try:
                from pandas._libs.tslibs.offsets import BaseOffset
                if isinstance(cls, type) and issubclass(cls, BaseOffset):
                    return cls
            except Exception:
                pass
        raise pickle.UnpicklingError(
            f"Refusing to unpickle disallowed global {module}.{name} from "
            "results_state.pkl — only enumerated numpy/pandas data types are "
            "permitted (possible malicious or corrupt bundle)."
        )


def _safe_unpickle_results(data: bytes):
    """
    Deserialize a `results_state.pkl` payload with the restricted unpickler.
    Raises `pickle.UnpicklingError` on a disallowed class; every call site
    treats a load failure as "no cached results" (warn + skip).
    """
    return _SafeResultsUnpickler(io.BytesIO(data)).load()


def _unwrap_results_state(raw: object) -> dict | None:
    """
    Return the side-results dict from a loaded results_state.pkl payload,
    accepting BOTH the versioned envelope (`{"__schema__": N, "data": {...}}`)
    and the legacy bare dict (pre-versioning saves), with the IRR notes an older
    investment or business case lacks (`add_irr_notes`) and only readable costs
    of another money year (`money_text.check_stored`). Returns None when the
    payload isn't a dict, or carries a schema version this build doesn't
    understand (forward-incompat) — callers skip rather than misread.

    Study costs saved before their definition was corrected are withheld here, once
    for every reader of the file (`old_study_costs`).
    """
    from services.finance import business_case, money_text, report

    if not isinstance(raw, dict):
        return None
    if "__schema__" in raw:
        try:
            ver = int(raw["__schema__"])
        except (TypeError, ValueError, OverflowError):
            return None
        if ver != _RESULTS_STATE_SCHEMA:
            return None  # unknown / newer version — skip, don't guess
        data = raw.get("data")
        if not isinstance(data, dict):
            return None
        basis = raw.get(old_study_costs.BASIS_KEY)  # from a file: an array's != is no bool
        if type(basis) is not int or basis != old_study_costs.BASIS:
            old_study_costs.withhold(data)
        raw = data
    else:
        # Legacy bare dict (pre-versioning): the result keys ARE the top level.
        old_study_costs.withhold(raw)
    report.add_irr_notes(raw.get("investment_case_report"))
    money_text.check_stored(raw.get("investment_case_report"))
    business_case.add_irr_notes(raw.get("business_case_report"))
    return raw


def _map_eh_study_mirror(state: dict) -> None:
    """
    P33b D-1: put a restored FINISHED EH study record back on ``eh_study``.

    The mirror (``eh_study_record``) is mapped only when the ctx holds no
    ``eh_study`` of its own (an in-memory record is newer than the disk one),
    with ``thread`` / ``stop_event`` None so ``record_is_running`` reads it as
    finished. The mirror key is then ASSIGNED None, never popped: it is a
    declared field and the live dict keeps the declared key set.
    """
    rec = state.get("eh_study_record")
    if isinstance(rec, dict) and state.get("eh_study") is None:
        state["eh_study"] = {**rec, "thread": None, "stop_event": None}
    state["eh_study_record"] = None


def _saved_network_revision(project_dir: pathlib.Path) -> int:
    """P33b: the project's edit counter from metadata.json (0 when absent — an
    older save; a restored record then reads edited, the safe direction)."""
    try:
        return int(_read_meta(project_dir).get("network_revision") or 0)
    except (TypeError, ValueError):
        return 0


def _restore_network_revision(ctx, project_dir: pathlib.Path) -> None:
    ctx.network_revision = _saved_network_revision(project_dir)


def _register_created_context() -> None:
    """
    P33b 10a: make a just-created project's ctx RESIDENT under its own key.

    Template create and bundle import bind the fresh ctx but never registered
    it. Under a session the next request then hydrated a SECOND copy from the
    files the handler had just written (the first was orphaned in the scratch
    slot); with no session at all (local mode — the desktop build) the ctx
    lived only in the process foreground, so the next project switch dropped
    it, with every unsaved edit and the finished study record it held, and a
    re-activation hydrated a stale copy from disk. `load_project` registers
    (`PyPSAService.register`); this does the same, then moves the ctx out of
    the session's scratch slot (`rekey_context`, as undo and restore do).
    A fresh project row has no prior resident context, so no write-back runs.
    """
    ctx = PyPSAService.get_active_context()
    key = ctx.registry_key
    if key is None:
        return
    # Re-key FIRST (out of the scratch slot, under its own key), then register:
    # registering first left the ctx under both slots during the cap check,
    # which counted it twice and evicted an unrelated project a create early
    # (P33b gate N-3). `register` then sees `prior is ctx` — no write-back.
    PyPSAService.rekey_context(ctx)
    PyPSAService.register(key, ctx)


def _read_solve_snapshot(path: pathlib.Path):
    import pypsa

    n = pypsa.Network()
    with PyPSAService.get_netcdf_io_lock():
        PyPSAService.import_network_from_netcdf(n, path)
    return n


def _restore_solve_snapshot(project_dir: pathlib.Path, state_update) -> None:
    """The saved copy of the last solve's network (provenance-graph 14), or none: cleared first so a project
    without one never serves another's."""
    from services import solve_snapshot

    state_update(**{solve_snapshot.KEY: None})
    solve_snapshot.restore(project_dir, state_update, _read_solve_snapshot)


def _restore_results_state(project_dir: pathlib.Path, project_name: str) -> None:
    """
    Reset and (if present) restore `_state` side-results from
    `results_state.pkl`. Side-results are anything the netcdf can't carry:
    LP/PF deep-copy DataFrame pairs (?source= toggle), VOLL slack dispatch
    capture, AC-PF convergence map. Always resets the keys first so loading
    a project without side results doesn't inherit ghost state from a
    previously-loaded one. Pickle failures are warnings, not errors — the
    netcdf still contains every result the user can derive from the live
    network.
    """
    # Atomic clear-then-restore of every result key via `_state_update`
    # so concurrent `/results/ac_pf/status` polls don't observe a mix of
    # old and new state during the restore window.
    from routers.simulation import _state_update as _sim_state_update
    _sim_state_update(**{k: None for k in _RESULTS_STATE_KEYS})
    # P33b: the edit counter travels with the record it is compared against.
    # Every caller (load, bundle import, Saved-snapshot restore) restores the
    # active ctx from these files, so both are set here, together.
    _restore_network_revision(PyPSAService.get_active_context(), project_dir)
    _restore_solve_snapshot(project_dir, _sim_state_update)
    results_path = project_dir / "results_state.pkl"
    if not results_path.exists():
        _keep_lp_dispatch({}, project_name, project_dir)
        return
    try:
        restored = _safe_unpickle_results(results_path.read_bytes())
        data = _unwrap_results_state(restored)
        if data is None:
            # Not a dict, or a schema version this build doesn't understand.
            # Warn only when it LOOKED like a versioned payload we can't read
            # (a corrupt/legacy non-dict is already covered by the except).
            if isinstance(restored, dict) and "__schema__" in restored:
                change_log_service.log(
                    "warn", "Project", project_name,
                    f"results_state.pkl uses unsupported schema "
                    f"{restored.get('__schema__')!r} (this build expects "
                    f"{_RESULTS_STATE_SCHEMA}); skipped. Re-run the solve to "
                    f"repopulate side results (cost / dispatch unaffected).",
                )
            _keep_lp_dispatch({}, project_name, project_dir)
            return
        applied = {k: v for k, v in data.items() if k in _RESULTS_STATE_KEYS}
        if applied:
            _sim_state_update(**applied)
        _keep_lp_dispatch(applied, project_name, project_dir)
        with PyPSAService.get_solver_state_lock():
            _map_eh_study_mirror(PyPSAService.get_solver_state())
    except Exception as exc:
        change_log_service.log(
            "warn", "Project", project_name,
            f"Couldn't restore results_state.pkl ({type(exc).__name__}: {exc}). "
            f"Re-run the solve to repopulate side results (cost / dispatch "
            f"unaffected — they come from the netcdf).",
        )
        _keep_lp_dispatch({}, project_name, project_dir)


# (project dir, network.nc mtime) pairs whose load-flow dispatch was already
# disclosed: one warning per saved file, not one per background probe.
_FLOW_DISPATCH_DISCLOSED: set[tuple[str, int]] = set()


def _keep_lp_dispatch(data: dict, project_name: str, project_dir: pathlib.Path, ctx=None) -> None:
    """PF-SAVE-1 (GK A F5): a project saved before it carries the AC power
    flow's tables in network.nc. When its record keeps the LP's tables, the
    LP's win; when it keeps only the flow's, say the dispatch came from the
    load flow instead of showing it as the LP's. A save that carries
    `LP_DISPATCH_SAVED` holds the LP's tables whatever its record says, so it
    is never disclosed (GK A 3). `ctx` defaults to the active context."""
    ctx = ctx or PyPSAService.get_active_context()
    lp = data.get("lopf_results")
    with ctx.mutation_lock:
        saved_lp = isinstance(lp, dict) and lp and data.get("ac_pf_results")
        if saved_lp:
            from services.ac_pf_service import keep_lp_tables
            keep_lp_tables(ctx.network, lp)
        staged = _drop_staged_flow(ctx, project_dir, bool(saved_lp))
        if saved_lp or staged or _read_meta(project_dir).get(LP_DISPATCH_SAVED) is True:
            return
        # The saved condition names the last solve: `ac_pf` in it is a flow
        # (standalone or chained), anything else is an LP-only solve, whose
        # tables are the LP's even when an earlier flow's |V| is still there.
        # Read from metadata.json: the load paths default a missing condition
        # to "optimal" in `solver_state`, which would hide a legacy save that
        # has none. Only a save with no condition falls back to |V|, which the
        # LP never writes and a PF-SAVE-1 save holds empty.
        condition = str(_read_meta(project_dir).get("condition") or "")
        from_flow = ("ac_pf" in condition) if condition else (
            not ctx.network.buses_t.v_mag_pu.columns.empty
        )
    if from_flow:
        try:
            saved = (str(project_dir.resolve()), (project_dir / "network.nc").stat().st_mtime_ns)
        except OSError:
            saved = (str(project_dir), 0)
        if saved in _FLOW_DISPATCH_DISCLOSED:
            return
        _FLOW_DISPATCH_DISCLOSED.add(saved)
        change_log_service.log(
            "warn", "Project", project_name,
            "Dispatch saved from load flow: this project's results come from "
            "the AC power flow, not the LP, and its LP dispatch was not kept. "
            "Re-run the solve to see the LP dispatch.",
        )


def _drop_staged_flow(ctx, project_dir: pathlib.Path, saved_lp: bool) -> bool:
    """Take a stored flow over investment periods out of a loaded project (`without_staged_flow`). ``network.nc``
    holds that flow's own tables when no LP table was kept and the last solve was a flow."""
    from services.ac_pf_service import saved_from_flow, without_staged_flow

    tables_from_flow = not saved_lp and saved_from_flow(_read_meta(project_dir))
    with ctx.solver_state_lock:
        changes = without_staged_flow(ctx.network, ctx.solver_state, tables_from_flow)
        ctx.solver_state.update(changes)
    return bool(changes)


def _saved_results_state(project_dir: pathlib.Path) -> dict:
    """The project's ``results_state.pkl`` data; ``{}`` when there is none
    or it cannot be read."""
    results_path = project_dir / "results_state.pkl"
    if not results_path.exists():
        return {}
    try:
        raw = _safe_unpickle_results(results_path.read_bytes())
    except Exception:
        return {}
    data = _unwrap_results_state(raw)
    return data if isinstance(data, dict) else {}


def _drop_unopened_staged_flow(n, project_dir: pathlib.Path) -> tuple[dict, str | None]:
    """The same for a project whose saved ``network.nc`` was read into ``n`` without opening it: its metadata as opening
    it would leave them, and why it reads as not solved when nothing but that flow was saved."""
    from services.ac_pf_service import drop_saved_staged_flow
    from services.period_utils import has_stages

    meta = _read_meta(project_dir)
    if not has_stages(n):
        return meta, None
    changes = drop_saved_staged_flow(n, meta, _saved_results_state(project_dir))
    if "status" in changes:
        return meta | {k: changes[k] for k in ("condition", "objective", "solve_time")}, changes["ac_pf_error"]
    return meta | ({"condition": _saved_condition(meta, n)} if meta.get("condition") else {}), None


def saved_flow_only(project_dir: pathlib.Path) -> str | None:
    """Why the saved ``network.nc`` holds no solve that a study may read: only a flow over investment periods. Reads
    the network only when its metadata leave that open."""
    from services.ac_pf_service import saved_from_flow

    if not saved_from_flow(_read_meta(project_dir)):
        return None
    import pypsa

    try:
        with PyPSAService.get_netcdf_io_lock():
            n = pypsa.Network(str(project_dir / "network.nc"))
    except Exception:  # noqa: BLE001 - the study reads the file next and says what is wrong with it
        logger.warning("whether %s holds only a power flow is not known", project_dir, exc_info=True)
        return None
    return _drop_unopened_staged_flow(n, project_dir)[1]


def _saved_condition(meta: dict, n) -> str:
    """The saved solve's condition. A flow over investment periods is not kept (`without_staged_flow`): the
    optimisation before it stands."""
    from services.period_utils import has_stages

    condition = meta.get("condition") or "optimal"
    return "optimal" if condition in ("ac_pf_ok", "lopf+ac_pf_ok") and has_stages(n) else condition


def _stored_meta(project_dir: pathlib.Path) -> dict:
    """
    Read a project's metadata.json. Returns {} for missing OR corrupted
    files — a malformed metadata.json must NOT 500 every endpoint that lists
    or loads the project. Callers already treat {} as "no metadata" (counts
    fall back to 0, parent_project to None).
    """
    p = _meta_path(project_dir)
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text())
    except (OSError, ValueError, RecursionError):
        # Corrupted / unreadable metadata. Degrade gracefully rather than
        # propagating a 500 — the project's network.nc is still usable.
        return {}
    return data if isinstance(data, dict) else {}


def _read_meta(project_dir: pathlib.Path) -> dict:
    """``_stored_meta`` with the figures of the last run read as numbers and a text (``saved_run``)."""
    data = _stored_meta(project_dir)
    return data | saved_run(data)


def _write_meta(project_dir: pathlib.Path, data: dict) -> None:
    _atomic_write_text(_meta_path(project_dir), json.dumps(data, indent=2))


# ── Scenario-tree helpers ────────────────────────────────────────────────────
# There are none here any more, and that is the point.
#
# The tree used to be reconstructed by scanning `PROJECTS_DIR` and walking the
# `metadata.parent_project` NAME pointers — `_find_direct_children`,
# `_find_descendants`, `_walk_ancestors`, `_would_cycle`. Since the projects
# router became ACL-gated and DB-backed, the parent graph is
# `Project.parent_project_id` and the authoritative walks are
# `project_registry.direct_children` / `.descendants`, which is what delete,
# rename and the ACL all call.
#
# The filesystem versions were left behind, unreferenced, for long enough that
# they read as live logic to anyone tracing how the scenario tree works — the
# most expensive kind of dead code, because it answers a question wrongly
# rather than not at all. `metadata.json` still carries `parent_project`, but
# only so a bundle export/import round-trips the tree; nothing reads it back
# to decide anything.


# ── Scenario category ────────────────────────────────────────────────────────

# The categories the UI offers. Presentational, so this list is the validating
# edge rather than a DB enum — see `Project.scenario_type`. A value outside it
# is refused on the way IN; a value already stored outside it (an older bundle,
# a hand-edited metadata.json) is passed through to the client, which shows no
# badge rather than breaking the row.
# `sensitivity` — Edge Investment Case scenario matrix (spec §10); a plain
# string column so adding it needed no migration (P0 WP0.4).
_SCENARIO_TYPES = ("baseline", "scenario", "stress", "sensitivity")

# The retired encoding: `"[stress] cold winter"` in `scenario_description`.
# Still READ here, never written — a bundle exported before migration 0004,
# from this app or an older install, arrives with the tag still inline and
# would otherwise import as an uncategorised project whose description shows
# the marker as prose.
_LEGACY_TAG_RE = re.compile(rf"^\[({'|'.join(_SCENARIO_TYPES)})\]\s*([\s\S]*)$")


def _split_legacy_tag(description: str | None) -> tuple[str | None, str | None]:
    """`("[stress] cold winter")` -> `("stress", "cold winter")`. Prose passes through."""
    if not description:
        return None, None
    match = _LEGACY_TAG_RE.match(description)
    if match is None:
        return None, description
    return match.group(1), (match.group(2).strip() or None)


def _scenario_fields_from_meta(meta: dict) -> dict[str, str | None]:
    """
    `scenario_type` + `scenario_description` out of a metadata.json.

    Prefers the explicit `scenario_type` key and falls back to decoding a
    legacy `[type]` prefix off the description, so a bundle written before
    0004 imports with its category intact instead of as prose.
    """
    # Anything that is no text (a damaged file) counts as not given.
    description, stored_type = (
        v if isinstance(v, str) else None for v in (meta.get("scenario_description"), meta.get("scenario_type")))
    if stored_type:
        return {"scenario_type": stored_type, "scenario_description": description}
    legacy_type, remainder = _split_legacy_tag(description)
    return {"scenario_type": legacy_type, "scenario_description": remainder}


def _validated_scenario_type(value: str | None) -> str | None:
    """Normalise + validate a category from a request body. None clears it."""
    if value is None:
        return None
    normalised = value.strip().lower()
    if not normalised:
        return None
    if normalised not in _SCENARIO_TYPES:
        raise HTTPException(
            400,
            f"Unknown scenario_type '{value}'. Expected one of: "
            f"{', '.join(_SCENARIO_TYPES)}.",
        )
    return normalised


def _reject_legacy_tag(description: str | None) -> str | None:
    """
    Refuse a description that still carries the retired `[type]` prefix.

    Silently accepting one would let the two channels disagree — a project
    stored as `scenario_type='stress'` with `"[baseline] …"` in its
    description has no correct rendering, and whichever surface won would look
    like the other was broken. A client that means the category should send
    `scenario_type`; this is the error that tells it so.
    """
    if description is None:
        return None
    legacy_type, remainder = _split_legacy_tag(description)
    if legacy_type is not None:
        raise HTTPException(
            400,
            f"description must not begin with '[{legacy_type}]' — that prefix was "
            f"how the category used to be stored. Send scenario_type="
            f"'{legacy_type}' and a description of "
            f"{remainder!r} instead.",
        )
    return description


def _project_info(project_dir: pathlib.Path) -> ProjectInfo:
    """
    Build a ProjectInfo from a project directory. Same shape as the
    rows returned by list_projects — extracted so single-project endpoints
    (POST /scenarios) can return identical data without duplicating the
    construction logic.
    """
    meta = _stored_meta(project_dir)  # as it is stored: a row says when its details cannot be read
    nc = project_dir / "network.nc"
    has_orphan = any(
        (project_dir / f"{fname}.tmp").exists() for fname in _BUNDLE_FILES
    )
    created_at = meta.get(
        "created_at",
        datetime.fromtimestamp(nc.stat().st_mtime, tz=timezone.utc).isoformat()
        if nc.exists() else datetime.now(tz=timezone.utc).isoformat(),
    )
    datetime.fromisoformat(created_at)  # refuses what is no date: the row then says so (`_project_info_db`)
    return ProjectInfo(
        name=project_dir.name,
        created_at=created_at,
        has_solver_config=(project_dir / "solver_config.json").exists(),
        bus_count=meta.get("bus_count", 0),
        snapshot_count=meta.get("snapshot_count", 0),
        objective=meta.get("objective"),
        study_finished=meta.get("eh_study_done") is True,
        has_orphan_tmp=has_orphan,
        parent_project=meta.get("parent_project"),
        settings=_settings_from_meta(meta),
        **_scenario_fields_from_meta(meta),
    )


def _settings_from_meta(meta: dict) -> ProjectSettings:
    """
    The `settings` table of a metadata.json as the DTO, defaults for anything
    missing or malformed — the same tolerance `services/project_settings.py`
    applies on the read side the network routes use.
    """
    from services import project_settings

    # The one per-field check `services/project_settings.read_settings` uses,
    # so ProjectInfo and the network routes agree on every stored value: a
    # bad one (a string flag, a non-finite or out-of-range autonomy) reads as
    # that field's default without taking its siblings down with it.
    return ProjectSettings(**project_settings.settings_from_table(meta.get(project_settings.SETTINGS_KEY)))


def _project_info_db(db, project) -> ProjectInfo:
    """
    Build a ProjectInfo for a DB-registry project (auth mode). Counts come from
    the on-disk bundle at ``storage_path`` when present, but the identity
    (``id`` / ``name`` / ``parent_project`` / ``scenario_description``) is
    authoritative from the DB row — the storage dir is UUID-keyed so its own
    ``metadata.json`` name/parent pointers are only kept in sync for bundle
    export/import round-trips.
    """
    from db.models import Project as _Project

    parent = None
    if project.parent_project_id is not None:
        parent = db.get(_Project, project.parent_project_id)
    created_at = (project.created_at or datetime.now(tz=timezone.utc)).isoformat()
    try:
        info = _info_from_files(project, parent, created_at)
        # As the answer is sent: a value that JSON or UTF-8 cannot carry counts as unreadable here.
        json.dumps(info.model_dump(mode="json"), allow_nan=False, ensure_ascii=False).encode()
    except Exception:  # noqa: BLE001 — one project's files never decide for the others
        logger.warning("Project %s: its details could not be read", project.id, exc_info=True)
        info = _with_row(
            ProjectInfo(name=project.name, created_at=created_at, has_solver_config=False, bus_count=0,
                        snapshot_count=0, details_unreadable=True), project, parent)
    return info


def _info_from_files(project, parent, created_at: str) -> ProjectInfo:
    """What the project's own files say, under its registry row."""
    from services import project_registry

    # `project_dir`, not the raw column: this runs for every row of
    # `GET /api/projects/`, and it must neither resolve against the CWD once
    # paths go relative nor create the directory of a deleted project.
    d = project_registry.project_dir(project)
    record = _meta_path(d)
    if record.exists() and not isinstance(json.loads(record.read_text()), dict):
        raise ValueError("metadata.json holds no record")
    if (d / "network.nc").exists():
        info = _project_info(d)
    else:
        info = ProjectInfo(
            name=project.name,
            created_at=created_at,
            has_solver_config=(d / "solver_config.json").exists(),
            bus_count=0,
            snapshot_count=0,
            # This branch is reached BOTH by a project that was never written
            # and by one whose files a local user deleted in Finder — and until
            # now the two were indistinguishable, because an empty project also
            # reports zero buses. `GET /{name}` already 404s for the second, so
            # the list was the only place still claiming it was fine.
            missing=not d.is_dir(),
        )
    _with_row(info, project, parent)
    if parent is not None:
        _mark_study_owned(info, d, parent)
    return info


def _with_row(info: ProjectInfo, project, parent) -> ProjectInfo:
    """``info`` with what the registry row decides."""
    info.name = project.name
    info.id = str(project.id)
    # The DB row wins over whatever `_project_info` decoded from the bundle's
    # metadata.json: the storage dir is UUID-keyed and its metadata is only
    # kept in sync for export/import round-trips, so a stale `[type]` prefix
    # down there must not override a category the user has since edited.
    info.scenario_description = project.scenario_description
    info.scenario_type = project.scenario_type
    info.project_kind = project.project_kind
    info.parent_project = parent.name if parent is not None else None
    return info


def _mark_study_owned(info: ProjectInfo, project_dir: pathlib.Path, parent) -> None:
    """
    Flag a decision study's fork in the list (plan F1-F, F3). The rule is
    `services/study/forks.py::is_study_owned`: the owner keys in the fork's
    metadata AND the database parent being the base they name. The study's
    name is read from the base's sidecar; a gone or unreadable record leaves
    it None, never fails the list.
    """
    meta = _read_meta(project_dir)
    bundle_id = meta.get("owner_bundle_id")
    if bundle_id and meta.get("owner_bundle_base") == str(parent.id):
        # A scenario-bundle fork (DC chain 31), the rule of `forks.is_bundle_owned`.
        info.bundle_owned = True
        info.owner_bundle_id = str(bundle_id)[:100]
    study_id = meta.get("owner_study_id")
    if not study_id or meta.get("owner_base_project") != str(parent.id):
        return
    from services import project_registry
    from services.study import store as study_store

    info.study_owned = True
    info.owner_study_id = str(study_id)[:100]
    try:
        info.owner_study_name = study_store.load_study(
            project_registry.project_dir(parent), str(study_id)).name
    except (study_store.StudyNotFound, study_store.StudyUnreadable, OSError):
        info.owner_study_name = None


def _serialize_registry_project(project) -> dict[str, str | None]:
    return {
        "id": str(project.id),
        "name": project.name,
        "org_id": str(project.org_id),
        "parent_project_id": (
            str(project.parent_project_id) if project.parent_project_id is not None else None
        ),
    }


def _raise_tenancy_http_error(exc: Exception) -> None:
    """Map a tenancy-service error onto its HTTP status (mirrors routers.admin)."""
    from services.tenancy_service import ConflictError, PermissionDenied, ValidationError

    if isinstance(exc, PermissionDenied):
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    if isinstance(exc, ConflictError):
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if isinstance(exc, ValidationError):
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    raise exc


def _serialize_project_lock(db: DBSession, project_id, user: User) -> dict[str, object] | None:
    """
    Thin adapter over `project_locks.serialize_lock` (which owns the shape so
    the write middleware in `main.py` can emit the same one without importing
    a router). M1: the delegate swallows a DB error into None, so a lock check
    that fails while BUILDING a 409 downgrades that 409's `lock` member to null
    instead of replacing a correct refusal with a 500.
    """
    from services import project_locks

    return project_locks.serialize_lock(
        db, project_id, user.id if user is not None else None
    )


def _check_project_lock(db: DBSession, project, user) -> None:
    """
    Check-only sibling of `_enforce_project_lock`: refuses a live FOREIGN lock
    without acquiring one for the caller.

    Use this where the write is incidental rather than an act of editing — a
    canvas layout flush, an attachment upload. Acquire-on-write is right for
    the edges that ARE the edit (save/rename/delete/scenario/members/snapshots,
    D4/D8), but wrong here twice over: it lets a passive caller take an idle
    project's lock just by touching it, and it leaves a 120 s claim behind that
    outlives the request. Free, expired, and the caller's own lock all pass.
    """
    if local_mode.is_local_mode():
        return
    if project is None or user is None:
        return
    from services import project_locks

    lock = project_locks.get_lock(db, project.id)
    if lock is not None and lock.holder_user_id != user.id:
        raise HTTPException(
            status_code=409,
            detail={
                "error_kind": "project_locked",
                "message": f"'{project.name}' is being edited by another user.",
                "lock": _serialize_project_lock(db, project.id, user),
            },
        )


def _enforce_project_lock(db: DBSession, project, user) -> None:
    """
    Write-edge lock gate (design D3/D4). Called from HANDLER BODIES — never a
    route decorator: chat's `_route` invokes handlers as plain functions, so a
    decorator dependency would silently never run for chat-driven writes.

    Auto-reacquire semantics: `acquire_lock` is idempotent for the current
    holder and succeeds on a free slot, so a holder whose heartbeat lapsed
    (laptop sleep) is re-armed by their next write instead of stranded. Only a
    live lock held by a DIFFERENT user raises.

    A harness run's hold on the project (study harness §6.6) refuses first, by
    the path's project rather than the active one, in local mode too.
    """
    from services import harness_locks

    if project is not None and harness_locks.refuses(project.id):
        raise HTTPException(status_code=409, detail=harness_locks.detail())
    if local_mode.is_local_mode():
        return
    if project is None or user is None:
        # First save creates the row after this point; nothing to lock yet.
        return
    from services import project_locks

    if project_locks.acquire_lock(db, project.id, user.id) is None:
        raise HTTPException(
            status_code=409,
            detail={
                "error_kind": "project_locked",
                "message": f"'{project.name}' is being edited by another user.",
                "lock": _serialize_project_lock(db, project.id, user),
            },
        )


@router.get("/")
def list_projects(
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
) -> list[ProjectInfo]:
    from services import project_acl, project_registry

    # The DB is the sole source of truth for what projects exist. The
    # `PROJECTS_DIR.iterdir()` scan that used to follow was the single-user
    # fallback and was already unreachable whenever auth was on; a storage key
    # with no row is now invisible here by design, and `tools/reconcile_storage`
    # (Step 1) is the channel that surfaces such drift.
    project_registry.require_user(user)
    projects = project_acl.list_accessible_projects(db, user)
    # One `project_role` per row, the same function the write gate uses (GK B3
    # V4). Its few indexed lookups are small next to the bundle read
    # `_project_info_db` already does per row.
    return [
        _project_info_db(db, p).model_copy(
            update=project_acl.access_fields(db, user, p)
        )
        for p in projects
    ]


# NOTE: `/unclaimed` and `/unclaimed/{legacy_name}/import` MUST stay ahead of
# the dynamic `GET /{name}` and `POST /{name}` routes further down this module,
# or FastAPI matches "unclaimed" as a project name.
#
# Both are closed in local mode (phase 1b, Task 1). `_scan_root(projects_root,
# pre_auth_layout=True)` treats every non-UUID-named top-level directory as a
# claimable leftover, and the import below `shutil.move`s it. That matches
# nothing while paths are `<org_uuid>/<project_uuid>/`; from Task 4 on, every
# local project sits at the top of the root under its own readable name and
# looks exactly like a leftover. Per-route, not router-level: this router must
# stay mounted locally.


@router.get("/unclaimed", dependencies=[Depends(local_mode.reject_in_local_mode)])
def list_unclaimed_projects(
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
) -> list[dict]:
    """
    Pre-auth projects on disk that have no row in the project registry yet.

    These are the flat ``<project-name>/`` directories a single-user install
    left behind, which become invisible the moment auth is switched on. Any
    authenticated user may enumerate them; importing one is a separate call.
    """
    from services import project_registry
    from services.legacy_migrate import list_legacy_projects

    project_registry.require_user(user)
    return [
        {
            "name": project.name,
            "parent_project": project.parent_project,
            "scenario_description": project.scenario_description,
            "scenario_type": project.scenario_type,
            "has_network": project.has_network,
            "descendant_names": project.descendant_names,
        }
        for project in list_legacy_projects()
    ]


@router.post(
    "/import-folder",
    dependencies=[Depends(local_mode.reject_unless_local_mode)],
)
def import_projects_from_folder(
    body: ImportFolderRequest,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
) -> dict:
    """
    Import every project under a folder the user names. Desktop app only.

    **Why this route exists.** The packaged app cannot reach a pre-desktop
    project tree at all: `resolve_legacy_root()` looks for `backend/projects`,
    which no bundle contains, and `PYPSAGUI_LEGACY_IMPORT_ROOT` is in the
    shell's `_MANAGED` set and therefore CLEARED on every frozen launch —
    deliberately, so a stale inherited variable cannot copy a tree the app never
    chose into the user's Documents. Correct, and it left a user who installed
    the app with no way in short of importing one file at a time.

    **Its position in this file is load-bearing.** It must stay above the
    dynamic `POST /{name}` further down, exactly as the `/unclaimed` note says.
    Measured while writing the tests: with the route declared below,
    `POST /api/projects/import-folder` matched `{name}` and ran the DESTRUCTIVE
    SAVE, serialising the in-memory network over a project literally called
    "import-folder" — and answered 200, so the test read as a passing preview.

    `apply=false` by default: the destructive version of this is one click on a
    path somebody typed, and `import_all` already has a faithful dry run.
    """
    from services import legacy_import, project_registry

    project_registry.require_user(user)

    source = pathlib.Path(body.path).expanduser()
    if not source.exists():
        raise HTTPException(400, f"That folder does not exist: {source}")
    if not source.is_dir():
        raise HTTPException(400, f"That path is not a folder: {source}")

    manifest = None
    if body.apply:
        # Same shape as the first-run import, including the timestamped
        # manifest — an import that cannot be rolled back is refused up front
        # rather than discovered afterwards.
        import app_paths

        stamp = datetime.now(tz=timezone.utc)
        manifest = app_paths.app_data_dir() / f"import-manifest-{stamp:%Y%m%dT%H%M%S}.json"

    report = legacy_import.import_all(
        db, source, local_mode.LOCAL_ORG_ID, user.id,
        apply=body.apply, manifest_path=manifest,
    )
    if body.apply and manifest is not None and not report.records:
        manifest.unlink(missing_ok=True)

    return {
        "source": str(source),
        "applied": body.apply,
        # A DRY RUN fills `would_import`; only an applied run fills `imported`.
        # Returning just the latter made a preview of a folder full of projects
        # answer with every list empty, which reads as "nothing to import" —
        # the precise wrong answer this preview exists to prevent.
        "would_import": report.would_import,
        "imported": report.imported,
        "already_imported": report.already_imported,
        "skipped": report.skipped,
        "collisions": report.collisions,
        "failed": report.failed,
        "warnings": report.warnings,
    }


@router.post(
    "/unclaimed/{legacy_name}/import",
    status_code=201,
    dependencies=[Depends(local_mode.reject_in_local_mode)],
)
def import_unclaimed_project(
    legacy_name: str,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
) -> dict:
    """
    Adopt a pre-auth project (and its scenario tree) into the caller's org.

    The caller gets a personal organization created on the spot if they don't
    have one, so a fresh super-admin can import in a single click.
    """
    from services import project_registry
    from services.legacy_migrate import claim_legacy_project
    from services.tenancy_service import (
        ConflictError,
        PermissionDenied,
        ValidationError,
        ensure_personal_org,
    )

    caller = project_registry.require_user(user)
    try:
        organization = ensure_personal_org(db, caller)
        result = claim_legacy_project(
            db,
            legacy_name,
            organization.id,
            caller.id,
            [],
            include_descendants=True,
        )
    except (PermissionDenied, ConflictError, ValidationError) as exc:
        _raise_tenancy_http_error(exc)
    except report_store.ReportBusy as exc:
        raise project_registry.report_busy_http("imported") from exc

    return {
        "root": _serialize_registry_project(result.root),
        "claimed": [_serialize_registry_project(project) for project in result.claimed],
        "warnings": result.warnings,
    }


def _bundle_report_ids(members: set[str]) -> frozenset[str]:
    """
    The report ids a bundle's `reports/` members name (study harness 07e).

    Each one names a lock file and a directory under the imported project, and
    the archive is untrusted: an entry that is neither a report id nor a
    report lock file refuses the import, 400 `invalid_report_id`.
    """
    ids = set()
    for member in members:
        parts = pathlib.PurePosixPath(member).parts
        if len(parts) < 2 or parts[0] != report_store.REPORTS_DIRNAME:
            continue
        if len(parts) == 2 and report_store.is_lock_file(parts[1]):
            continue  # `reports/.<id>.lock`, skipped on extraction
        try:
            ids.add(report_store.validate_report_id(parts[1]))
        except report_store.InvalidReportId as exc:
            raise HTTPException(400, {
                "error_kind": "invalid_report_id",
                "message": f"The bundle's reports folder holds '{parts[1]}', "
                           "which is not a report. Nothing was imported.",
            }) from exc
    return frozenset(ids)


def _extract_bundle(zf: zipfile.ZipFile, members: set[str], dest: pathlib.Path,
                    incoming_reports: frozenset[str]) -> None:
    """Write a bundle's members into `dest`, the import's private staging
    folder. `members` are the ones `project_contents.screen_members` allowed:
    no path among them leaves `dest`."""
    root = dest.resolve()
    for member in sorted(members):
        parts = pathlib.PurePosixPath(member).parts
        if parts[0] == report_store.REPORTS_DIRNAME and (
            len(parts) < 2 or parts[1] not in incoming_reports
        ):
            continue  # an exported lock file is not part of the bundle
        target = dest / member
        target.resolve().relative_to(root)  # screened already; never write outside
        target.parent.mkdir(parents=True, exist_ok=True)
        # Atomic because the process can be KILLED mid-write.
        atomic_write_bytes(target, zf.read(member))


def _bundle_staging_dir() -> pathlib.Path:
    """A fresh private folder beside the projects, for one import to unpack
    into before its project row exists. A dot folder: `storage_reconcile`
    never reads it as a project."""
    import tempfile

    root = pathlib.Path(get_settings().projects_root) / ".bundle-staging"
    root.mkdir(parents=True, exist_ok=True)
    return pathlib.Path(tempfile.mkdtemp(dir=root, prefix="import-"))


def _move_staged(staging: pathlib.Path, dest: pathlib.Path) -> None:
    """Move every staged file into `dest`, which may already hold the report
    lock files the caller holds."""
    for src in sorted(p for p in staging.rglob("*") if p.is_file()):
        target = dest / src.relative_to(staging)
        target.parent.mkdir(parents=True, exist_ok=True)
        os.replace(src, target)


def _bundle_project_kind(meta: dict) -> str | None:
    """The project kind a bundle's metadata.json names (GK B I1). Absent or
    null: the column default (a capacity-expansion project, as every bundle
    exported before the kind travelled). Anything else that is not a kind
    this app knows refuses the import, 422; a kind this build cannot run
    refuses as creating one would (503). The kind never grants more than
    creating that project here would."""
    raw = meta.get("project_kind")
    if raw is None:
        return None
    from services import gridspine_service as gs

    if not isinstance(raw, str) or raw not in gs.PROJECT_KINDS:
        shown = raw if isinstance(raw, str) else type(raw).__name__
        raise HTTPException(422, {
            "error_kind": "bundle_unknown_kind",
            "message": f"The bundle says it is a '{str(shown)[:40]}' project, which this app "
                       "does not know. Nothing was imported.",
        })
    if raw == gs.CAPACITY_EXPANSION:
        return None
    gs.require_gridspine()
    return raw


#: `StudyConfig` path fields every read derives from the project folder
#: (`gridspine_service.config_for_dir`), so a bundle's value is never used.
_GRIDSPINE_REDERIVED = frozenset({"outdir", "templates_overlay"})
#: Not a `StudyConfig` field: the GUI's name of the project a dispatch source
#: came from, which names a project on the exporting machine.
_GRIDSPINE_GUI_SOURCES = ("from_project",)


def _gridspine_path_fields() -> tuple[str, ...]:
    """The gridspine study fields that name a server path: every `StudyConfig`
    field typed `Path` (less the re-derived ones), plus `from_project`. A
    bundle's values name folders on the machine it came from (or, crafted, any
    folder here), so an import clears them; the user picks the source again.
    Derived, so a new `Path` field is cleared without a change here (GK B 64)."""
    import dataclasses
    from pathlib import Path

    from services import gridspine_service as gs

    if gs.StudyConfig is None:
        # No gridspine in this build: no planning kind imports, and a
        # capacity-expansion import never writes gridspine/.
        return _GRIDSPINE_GUI_SOURCES
    return tuple(
        f.name for f in dataclasses.fields(gs.StudyConfig)
        if f.type in (Path, "Path") and f.name not in _GRIDSPINE_REDERIVED
    ) + _GRIDSPINE_GUI_SOURCES


def _clear_gridspine_sources(staging: pathlib.Path) -> list[str]:
    """Clear the path fields of a staged `gridspine/config.json`; their names."""
    cfg = staging / "gridspine" / "config.json"
    if not cfg.is_file():
        return []
    try:
        data = json.loads(cfg.read_text())
    except (OSError, ValueError):
        return []
    if not isinstance(data, dict):
        return []
    cleared = [f for f in _gridspine_path_fields() if data.get(f) is not None]
    if cleared:
        data.update(dict.fromkeys(cleared))
        atomic_write_text(cfg, json.dumps(data, indent=2))
    return [f"gridspine.{f}" for f in cleared]


def _forget_solve_check(staging: pathlib.Path) -> None:
    """The planning run's solve check, when the bundle holds one, names a network file on the machine it came from:
    that path is never opened here, so the run is not verified (GridSpine coherence 01)."""
    run = staging / "gridspine" / "run"
    if (run / saved_solve.CHECK_FILE).is_file():
        saved_solve.write_check(run, SavedRun("unknown", saved_solve.IMPORTED, ""), "")


def _stripped_note(fields: list[str]) -> str:
    """The import result's plain words for what it cleared (GK B 64, ask 3)."""
    paths = [f.removeprefix("gridspine.") for f in fields if f.startswith("gridspine.")]
    parts = []
    if paths:
        parts.append(
            "Cleared the planning study's source settings ("
            + ", ".join(paths)
            + "): they named folders on the machine the bundle came from. "
            "Choose the study's sources again before running it."
        )
    if "extra_functionality_code" in fields:
        parts.append(
            "Removed the custom solver code (extra_functionality_code): a bundle's "
            "code is never run. Set it again in the solver settings if you wrote it."
        )
    return " ".join(parts)


def _discard_import(db: DBSession, project, dest: pathlib.Path | None, *,
                    session: SessionRow | None = None, prev_pointer=None) -> None:
    """Undo a bundle import that failed after its row was created (GK B I3).

    A failure after the swap also leaves the project's context resident and
    the session pointing at it; both go, or an eviction flush would write the
    deleted project's folder back (GK B 64, ask 2)."""
    from services import project_registry
    from services.auth_service import set_session_active_project

    try:
        PyPSAService.drop(project_registry.registry_key(project))
    except Exception:  # noqa: BLE001 — the original failure is the one to raise
        logger.exception("import_bundle: could not drop the context of %s", project.name)
    try:
        db.rollback()
        if session is not None and session.active_project_id == project.id:
            set_session_active_project(db, session, prev_pointer)
        project_registry.delete_project_row(db, project)
    except Exception:  # noqa: BLE001 — the original failure is the one to raise
        logger.exception("import_bundle: could not remove the row of %s", project.name)
    if dest is not None and dest.exists():
        _force_rmtree(dest)



def _bundle_network_owning_its_costs(zf: zipfile.ZipFile):
    """A bundle's `network.nc` parsed into a network that is not open yet, with its priced rows checked and
    re-derived (`network_crud.rederive_imported_parts`, 422 on a bad row) at the bundle's own discount rate:
    the project it restores brings its solver settings, read as every load reads them
    (`_solver_config_from_dict`). A `solver_config.json` that is present but cannot be read refuses the
    import (422); only an absent one uses the defaults. Returns the network, the rows whose owned cost the
    re-derive moved, and the rate's source ("bundle" or "default")."""
    import tempfile

    import pypsa

    from services.network_crud import rederive_imported_parts
    from services.solver.periodized_costs import rates_in_force
    from services.solver_service import SolverConfig

    if "solver_config.json" in zf.namelist():
        try:
            loaded = json.loads(zf.read("solver_config.json").decode("utf-8"))
            if not isinstance(loaded, dict):
                raise ValueError("not an object")
            # The raw values, before the dataclass coerces them: a bool or a string is not a rate (GK B 63).
            # Refused here as on project load (TCU 12): a project that is imported can be opened.
            refused = _stored_rates_problem(loaded)
            rate = None if refused else rates_in_force(_solver_config_from_dict(loaded))
        except Exception as exc:  # noqa: BLE001 - any unreadable settings file refuses, by name
            raise HTTPException(422, {
                "error_kind": "import_unreadable",
                "message": f"The bundle's solver settings (solver_config.json) cannot be read "
                           f"({type(exc).__name__}); nothing was imported.",
            }) from exc
        if refused:
            raise HTTPException(422, {
                "error_kind": "import_unreadable",
                "message": f"The bundle's solver settings (solver_config.json) cannot be used ({refused}); "
                           "nothing was imported.",
            })
        source = "bundle"
    else:
        rate, source = float(SolverConfig().discount_rate), "default"
    with tempfile.TemporaryDirectory() as tmp:
        path = pathlib.Path(tmp) / "network.nc"
        path.write_bytes(zf.read("network.nc"))
        candidate = pypsa.Network()
        with PyPSAService.get_netcdf_io_lock():
            PyPSAService.import_network_from_netcdf(candidate, path)
    before = _owned_costs(candidate)
    rederive_imported_parts(candidate, global_rate=rate)
    after = _owned_costs(candidate)
    # Only the rows whose owned cost moved: a bundle saved with its costs current re-derives to the same values,
    # so it reads as saved and lists nothing.
    moved = [label for label, value in after.items() if not before[label].equals(value)]
    return candidate, moved, source


def _owned_costs(n) -> dict:
    """{"Storage 'name'": the row's part-owned cost columns} for every row of a class with investment parts."""
    from services.asset_schema.derive import class_label, has_parts, owned_columns
    from services.asset_schema.schema import CLASS_ATTR, COMPOSITE

    out = {}
    for component_class in COMPOSITE:
        df = getattr(n, CLASS_ATTR[component_class])
        cols = [c for c in owned_columns(component_class) if c in df.columns]
        for name in df.index:
            if component_class == "Generator" and not has_parts(component_class, df.loc[name]):
                continue    # DC study chain 03: only a fuel cell's row has parts; the other generators stay out
            out[f"{class_label(component_class)} '{name}'"] = df.loc[name, cols].copy()
    return out

@router.post("/import_bundle")
async def import_bundle(
    file: UploadFile = File(...),
    name: str | None = None,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
    session: SessionRow | None = Depends(current_session),
    dry_run: bool = False,
):
    """
    Restore a project from a .pypsaproj.zip bundle.

    ``dry_run=true`` runs every check a real import runs and answers what it
    would create, writing nothing (project-io 02, GK B I8).

    Writes the bundle to ``projects/{name}/`` (defaulting to the bundle's
    metadata name or the uploaded filename) and loads it into the live network.

    NOTE: this route MUST be registered before ``POST /{name}`` so FastAPI does
    not interpret ``import_bundle`` as a value for the ``name`` path parameter
    of the save endpoint (which would silently call save_project).
    """
    # ★ Precheck BEFORE any destructive work (Phase 11 review).
    # The guard inside `reset_network` fires too late here: by then this
    # route has already committed the project row and written its files. Worse, the retry the
    # refusal advises then fails FOREVER, because the committed row makes
    # every attempt 409 with "already exists" instead.
    from services import project_registry

    project_registry.require_user(user)
    # A dry run reports a running study as a warning: it swaps nothing.
    study_warnings: list[str] = []
    try:
        PyPSAService.refuse_if_study_running("import a project bundle")
    except HTTPException as exc:
        if not dry_run:
            raise
        study_warnings.append(str(exc.detail))
    from services.upload_guard import read_capped
    data = await read_capped(file)

    # Named separately, because it is the one malformed case whose fix is
    # somewhere else entirely. A user pointed the app at a `.pypsaproj.zip` in
    # their Documents and reported the IMPORT as broken; the file was 0 bytes —
    # a download that never wrote anything, from before the export path was
    # fixed to fetch first and save second. `zipfile` says "File is not a zip
    # file", which reads as "this app cannot open my project" and sends the
    # user looking for a bug in the importer instead of re-exporting.
    if not data:
        raise HTTPException(
            400,
            f"'{file.filename or 'That file'}' is empty (0 bytes), so there is "
            f"nothing to import. It is most likely a download that did not "
            f"finish — export or download the project again and retry.",
        )

    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise HTTPException(400, f"Not a valid zip bundle: {exc}") from exc

    from services import bundle_manifest

    try:
        allowed, ignored = await run_in_threadpool(PC.screen_members, zf)
        # The manifest (project-io 02, GK B I7): a damaged or newer bundle is
        # refused here, before anything is unpacked; no manifest is a warning.
        warnings = bundle_manifest.check(zf) + study_warnings
    except PC.BundleRefused as exc:
        raise HTTPException(400, exc.detail) from exc
    members = set(allowed)
    if "network.nc" not in members:
        raise HTTPException(400, "Bundle is missing network.nc")

    # Read the bundle's metadata ONCE — the name is not the only thing in it
    # worth keeping. Corrupt/absent metadata degrades to {}, exactly as
    # `_read_meta` does for an on-disk bundle.
    bundle_meta: dict = {}
    if "metadata.json" in members:
        try:
            loaded = json.loads(zf.read("metadata.json").decode("utf-8"))
            if isinstance(loaded, dict):
                bundle_meta = loaded
        except Exception:
            bundle_meta = {}

    target_name = (name or "").strip()
    if not target_name:
        target_name = str(bundle_meta.get("name", "") or "").strip()
    if not target_name:
        base = (file.filename or "imported_project")
        for ext in (".pypsaproj.zip", ".zip"):
            if base.lower().endswith(ext):
                base = base[: -len(ext)]
                break
        target_name = base or "imported_project"

    # The caller and the name are checked before any network loading or re-derive, so a refusal that
    # needs neither costs neither and is the first refusal. The row insert's `IntegrityError` stays the
    # backstop for a race. A dry run still answers `would_conflict` instead of refusing.
    if not dry_run:
        project_registry.require_user(user)
        project_registry._org_id_for(db, user)
        if project_registry.find_project(db, user, target_name, name_only=True) is not None:
            raise HTTPException(409, f"Project '{target_name}' already exists")

    # TCU 11: the bundle's network is an upload like the network imports, so its investment parts own their
    # rows' costs. A priced part that cannot be derived refuses the import here, before the project row or
    # any file exists; the priced rows are re-derived at the bundle's own rate.
    candidate, rederived, rate_source = _bundle_network_owning_its_costs(zf)

    # `target_name` may come from a zip's metadata.json — never trust it.
    # Every refusal comes BEFORE the project row exists (project-io 01, GK B
    # I3): the bundle is unpacked into a private staging folder and checked
    # there, so a refused import leaves no row and no folder behind.
    # A bad report id refuses the import.
    incoming_reports = _bundle_report_ids(members)
    project_kind = _bundle_project_kind(bundle_meta)
    if project_kind is None:
        # A capacity-expansion project holds no gridspine/ (require_planning).
        gs_members = {m for m in members if m.startswith("gridspine/")}
        members -= gs_members
        ignored = sorted({*ignored, *gs_members})
    staging = _bundle_staging_dir()
    try:
        _extract_bundle(zf, members, staging, incoming_reports)
        stripped_fields = _clear_gridspine_sources(staging)
        _forget_solve_check(staging)
        staged_nc = staging / "network.nc"
        from services.commercial.settlement_inputs import reserved_buses_in_netcdf

        with PyPSAService.get_netcdf_io_lock():
            reserved = reserved_buses_in_netcdf(staged_nc)
        if reserved:
            # `ic:` names the commercial reference frames' columns (P2 WP2.2-0):
            # refused before anything is swapped (review 0b #2).
            raise HTTPException(422, f"bus names starting 'ic:' are reserved: {reserved[:5]}")
        # OPEN-ITEMS item 8, also before the swap: a new import may not bring in a
        # name the create routes would refuse.
        from services.component_names import invalid_names_in_netcdf, refuse_invalid_names

        with PyPSAService.get_netcdf_io_lock():
            invalid_names = invalid_names_in_netcdf(staged_nc)
        refuse_invalid_names(invalid_names)
        # The pinned Library copies (project-io 03, GK B3 L1/L5), checked before
        # the row exists so a bad copy leaves nothing behind.
        _refuse_bad_library_copies(staging, members)

        if dry_run:
            return _import_dry_run(
                db, user, staging, target_name, project_kind, members,
                ignored=ignored, stripped=stripped_fields, rederived=rederived,
                rate_source=rate_source, warnings=warnings)

        # Carry the bundle's scenario labels onto the ROW, not just onto the
        # files: `_project_info_db` serves the DB row. The parent link is
        # deliberately NOT restored: a bundle is a single project, and its
        # `parent_project` names a project that may not exist here. Imports
        # land as roots. A second import of the same name gets the 409.
        prev_pointer = session.active_project_id if session is not None else None
        _imported_project = project_registry.create_root(
            db, user, target_name, **_scenario_fields_from_meta(bundle_meta),
        )
        dest = None
        try:
            if project_kind is not None:
                _imported_project.project_kind = project_kind
                db.commit()
            dest = project_registry.ensure_project_dir(_imported_project)
            with _reports_copy_guard(None, dest, incoming=incoming_reports):
                _move_staged(staging, dest)
            return _open_imported_bundle(
                db, session, _imported_project, dest, file.filename,
                candidate=candidate, rederived=rederived, rate_source=rate_source,
                stripped_fields=stripped_fields, ignored=ignored, warnings=warnings)
        except BaseException:
            _discard_import(db, _imported_project, dest,
                            session=session, prev_pointer=prev_pointer)
            raise
    finally:
        _force_rmtree(staging)


def _carries_user_code(cfg_data: dict) -> bool:
    """True when a bundle's solver settings carry `extra_functionality_code`,
    which every import strips (see `_open_imported_bundle`)."""
    return bool(str(cfg_data.get("extra_functionality_code") or "").strip())


def _refuse_bad_library_copies(staging: pathlib.Path, members: set[str]) -> None:
    """400 `bundle_corrupt` when the staged `library/` folder holds a copy that
    does not hash to its pin, a file that is no pin's copy, or a pin whose id
    is not a Library name (`project_copies.staged_problems`)."""
    from services.library import bundle_pins
    from services.library import project_copies

    pins, _issues = bundle_pins.read_pins(staging)
    # The config's own refs pin their copies too: a bundle whose sidecar was
    # dropped or is unreadable still carries the copies its config names.
    cfg_path = staging / "solver_config.json"
    if cfg_path.is_file():
        # Already read as a JSON object by `_bundle_network_owning_its_costs`.
        pins += bundle_pins.collect_pins(json.loads(cfg_path.read_text()))
    problems = project_copies.staged_problems(staging, members, pins)
    if problems:
        raise HTTPException(
            400,
            {
                "error_kind": "bundle_corrupt",
                "message": f"{problems[0]} The bundle is damaged or was changed after "
                "export. Nothing was imported; export it again.",
            },
        )


def _import_dry_run(
    db: DBSession,
    user,
    staging: pathlib.Path,
    target_name: str,
    project_kind: str | None,
    members: set[str],
    *,
    ignored: list[str],
    stripped: list[str],
    rederived: list[str],
    rate_source: str,
    warnings: list[str],
) -> dict:
    """What `import_bundle` would create from the checked, staged bundle.

    Reads only: no row, no project folder; the caller removes `staging`.
    The fields are the ones the real import reports (`stripped`, `ignored`,
    `rederived`, `rederived_at_default_rate`, `warnings`, `dropped_goal`);
    `would_conflict` is the 409 the real import would answer for a name
    already taken. Checks that run only after the move (library pins,
    hydration) are not part of the answer.
    """
    from services import project_registry

    stripped = list(stripped)
    dropped_goal: list[dict] = []
    cfg_path = staging / "solver_config.json"
    if cfg_path.is_file():
        # `_bundle_network_owning_its_costs` has already refused (422) a
        # solver_config.json that is not a readable JSON object.
        cfg_data = json.loads(cfg_path.read_text())
        if _carries_user_code(cfg_data):
            stripped.append("extra_functionality_code")
        dropped_goal = _dropped_goal(cfg_data)
    clash = project_registry.find_project(db, user, target_name, name_only=True)
    return {
        "dry_run": True,
        "name": target_name,
        "project_kind": project_kind,
        "members": sorted(members),
        "would_conflict": clash is not None,
        "stripped": stripped,
        # The same plain words the real import answers with, for the preview.
        **({"stripped_note": _stripped_note(stripped)} if stripped else {}),
        "ignored": list(ignored),
        "rederived": list(rederived),
        "rederived_at_default_rate": bool(rederived) and rate_source == "default",
        "warnings": list(warnings),
        **({"dropped_goal": dropped_goal} if dropped_goal else {}),
    }


def _open_imported_bundle(db: DBSession, session: SessionRow | None, _imported_project,
                          dest: pathlib.Path, filename: str | None, *,
                          candidate, rederived: list[str], rate_source: str,
                          stripped_fields: list[str], ignored: list[str],
                          warnings: list[str]) -> dict:
    """The import's swap and hydration, once its files are in `dest`. Any
    failure here is undone by the caller (`_discard_import`)."""
    from services import project_registry

    target_name = _imported_project.name
    from services import dirty_state, undo_service
    with PyPSAService.get_lock():
        # A different project: a fresh context (own undo, counter 0, no result
        # state of the project being left — P33b gate B-1). The clears apply
        # to the new context, never to the resident one being left.
        # The network checked and re-derived above, parsed from this same network.nc.
        PyPSAService.reset_network(network=candidate)
        undo_service.clear()
        dirty_state.clear()  # memory and disk now agree
        if rederived:
            dirty_state.mark_dirty()  # unless costs were re-derived: then the file still holds the stale ones
        n = PyPSAService.get_network()
        # Bind identity atomically with the swap (see load_project for the
        # rationale on why this must be inside the lock, not after).
        project_registry.bind_context(
            PyPSAService.get_active_context(), _imported_project
        )
    _register_created_context()

    # Persist the pointer, mirroring activate_project. Written AFTER the swap
    # succeeds so a failed import does not leave the session pointing at a
    # project it never reached. Without this, `resolve_for_session` reads the
    # stale pointer on the next request and silently reverts the switch.
    if session is not None:
        active_project.set_active_project(db, session, _imported_project)

    cfg_path = dest / "solver_config.json"
    from routers.simulation import _state
    dropped_goal: list[dict] = []
    if cfg_path.exists():
        cfg_data = json.loads(cfg_path.read_text())
        # `extra_functionality_code` is exec()-ed in-process with full FS and
        # network privileges, and `PUT /api/simulation/solver_config` refuses to
        # set it for a non-admin. A bundle is a SECOND writer of the same field
        # (`_solver_config_from_dict` keeps every live SolverConfig key), so
        # without this an unprivileged member reached the identical capability by
        # uploading a zip -- verified end to end.
        #
        # STRIPPED UNCONDITIONALLY, for every importer including an org admin.
        # Gating on `user_code_authorized(db, user)` asks "is the importer
        # privileged", but the security question is "did the importer AUTHOR
        # this code", and a bundle cannot answer it. An admin who imports a
        # .pypsaproj.zip a colleague sent them got that colleague's Python
        # exec()-ed, and `_compile_extra_functionality` runs the MODULE BODY,
        # so side effects fire at compile time. `results_state.pkl` in the same
        # archive already goes through the restricted unpickler for every
        # importer; this field gets the same rule.
        #
        # Cost: an admin moving their OWN project by bundle loses the field and
        # re-sets it through the gated PUT. `stripped` keeps that from being silent.
        #
        # Stripped from the FILE as well as the loaded config: leaving it on
        # disk plants it in a project an admin may later open, and
        # `load_project` would then hand it to a solve.
        #
        # Stripped and reported rather than 403-ing the whole import: the bundle
        # is already extracted by this point, and refusing here would leave a
        # half-imported project. The response names the field so this is never
        # a silent difference between what was uploaded and what was imported.
        if _carries_user_code(cfg_data):
            cfg_data.pop("extra_functionality_code", None)
            stripped_fields.append("extra_functionality_code")
            cfg_path.write_text(json.dumps(cfg_data, indent=2))
        # Shared legacy-tolerant loader (filter unknown keys + coerce removed
        # enum values) — same path load_project uses, so a bundle from an older
        # GUI version imports instead of 500-ing on an unexpected key.
        _state["solver_config"] = _solver_config_from_dict(cfg_data)
        dropped_goal = _dropped_goal(cfg_data)
    else:
        # Defaults, not the previously open project's config (WP1.1c review #2).
        from services.solver_service import SolverConfig
        _state["solver_config"] = SolverConfig()
    from services.commercial import market_packs  # noqa: PLC0415
    market_packs.clear_pending(_state)

    from routers.network import (
        _ensure_snapshots_cover_user_ts,
        _reapply_user_ts_to_network,
        _restore_user_ts,
    )
    try:
        user_ts_path = dest / "user_ts.json"
        if user_ts_path.exists():
            _restore_user_ts(json.loads(user_ts_path.read_text()))
        else:
            _restore_user_ts({})
        n = PyPSAService.get_network()
        # Saved network.nc may have a smaller snapshot index than the user-uploaded
        # time series in user_ts.json. Expand n.snapshots to match the longest
        # uploaded series before re-applying so the bundle round-trip preserves
        # full-resolution data and the GUI shows the real snapshot count.
        with PyPSAService.get_lock():
            _ensure_snapshots_cover_user_ts(n)
        # Set n.name so the StatusBar / meta endpoint reflect the project name
        # rather than PyPSA's "Unnamed Network" default. The authoritative
        # loaded-project binding was already set inside the swap lock above.
        n.name = target_name
        _reapply_user_ts_to_network(n)
    finally:
        # PG-04a F1: the restored `user_ts` land after the revision moved, so a
        # fingerprint a header poll cached in between stands for the network
        # without them; move the inputs stamp once they are in, or the step failed.
        from services import dirty_state as _dirty

        _dirty.bump_inputs()

    # Bundle import is a load path too — restore side-results so the LP/PF
    # toggle, lost-load panel, and AC-PF badges hydrate immediately rather
    # than waiting for the user to re-run the solve.
    _restore_results_state(dest, target_name)

    # Hydrate lifecycle indicators (status/objective/solve_time) the same
    # way load_project does, so a bundle of a solved project shows up as
    # "completed" in the header instead of "idle". Gated on actually having
    # dispatch tables, matching save_project's `has_results` flag.
    has_dispatch_bundle = network_has_dispatch(n)
    meta_bundle = _read_meta(dest)
    # Atomic multi-key apply via `_state_update` so a concurrent
    # `GET /api/simulation/status` can't observe a half-applied tuple
    # (e.g. status="completed" but objective=None during the bare-dict
    # assignment window). Mirror of the F11 fix on the solver-worker
    # write path; same race vector via the project-import handler.
    from routers.simulation import _state_update as _sim_state_update
    _sim_state_update(**opened_run(n, meta_bundle | {"condition": _saved_condition(meta_bundle, n)}, bool(has_dispatch_bundle and meta_bundle.get("has_results"))))

    # Persist the pointer, mirroring activate_project. Written AFTER the swap
    # succeeds so a failed import does not leave the session pointing at a
    # project it never reached. Without this, `resolve_for_session` reads the
    # stale pointer on the next request and silently reverts the switch.
    if session is not None:
        active_project.set_active_project(db, session, _imported_project)
    from routers.io import _rederived_note

    change_log_service.log(
        "import", "Project", target_name,
        f"Imported project bundle '{filename}' as '{target_name}' "
        f"({len(n.buses)} buses, {len(n.snapshots)} snapshots)" + _rederived_note(rederived)
        + (f". {_stripped_note(stripped_fields)}" if stripped_fields else ""),
    )
    from routers.simulation import _state as _sim_state
    library_issues = _library_pin_issues(
        db, _imported_project, dest,
        _sim_state.get("solver_config") if cfg_path.exists() else None)
    return {
        "imported": target_name,
        "library_issues": library_issues,
        # Present only when the import dropped something the caller was not
        # authorized to set, so a stripped field is never a silent difference
        # between the uploaded bundle and the imported project.
        **({"stripped": stripped_fields,
            "stripped_note": _stripped_note(stripped_fields)} if stripped_fields else {}),
        # Archive members no table entry names: reported, never written (GK B I2).
        **({"ignored": ignored} if ignored else {}),
        # An old bundle with no manifest, so nothing was checked for damage (project-io 02).
        **({"warnings": warnings} if warnings else {}),
        # Likewise each reliability-goal value the bundle carried that PUT
        # would refuse: imported as "not set" (W3b-R), named here.
        **({"dropped_goal": dropped_goal} if dropped_goal else {}),
        # The priced rows whose costs were re-derived from their parts (TCU 11).
        **({"rederived": rederived} if rederived else {}),
        # The bundle had no solver settings, so the costs were re-derived at the default discount rate.
        **({"rederived_at_default_rate": True} if rederived and rate_source == "default" else {}),
        "summary": ImportSummary(
            buses=len(n.buses),
            generators=len(n.generators),
            lines=len(n.lines),
            links=len(n.links),
            storage_units=len(n.storage_units),
            stores=len(n.stores),
            loads=len(n.loads),
            transformers=len(n.transformers),
            snapshots=len(n.snapshots),
        ),
    }


# ── Project templates ────────────────────────────────────────────────────────
# Bundled starter networks live in backend/project_templates/<id>/network.nc.
# They are bare .nc files (no user_ts / solver_config) — see
# project_templates/_build.py for how they're generated. `create_from_template`
# copies the .nc into a fresh project dir and loads it, so the user ends up
# with an ordinary, fully-editable project rather than a read-only example.
_PROJECT_TEMPLATES_DIR = pathlib.Path(__file__).parent.parent / "project_templates"
_TEMPLATE_DEFAULT_NAMES = {
    "3bus": "3-Bus Tutorial",
    "ieee14": "IEEE 14-Bus",
    "belgium": "Belgium Grid",
    "ieee39": "IEEE 39-Bus (New England)",
    # P19 Energy Hub templates (project_templates/eh_templates.py).
    "eh_datacenter": "Data Center Energy Hub",
    "eh_h2_hub": "Industrial Hydrogen Hub",
    "eh_microgrid": "Island Microgrid",
    # E2E demo plan 2026-10-14, slice 8.
    "eh_datacenter_staged": "Data Center Energy Hub (staged growth)",
    # The generic site (generic-site E2E, G1): parametrized, built at create
    # from the request body (project_templates/eh_site.py).
    "eh_site": "Generic Site Energy Hub",
    # The staged H2 hub and microgrid (generic-site E2E, H1/M1).
    "eh_h2_hub_staged": "Industrial Hydrogen Hub (staged growth)",
    "eh_microgrid_staged": "Island Microgrid (staged growth)",
    # Grid-to-process ticket 05 (project_templates/eh_ammonia.py).
    "eh_ammonia_staged": "Green Ammonia Hub (staged growth)",
    # Grid-to-process ticket 10 (project_templates/eh_concentrator.py).
    "eh_concentrator_staged": "Mining Concentrator (staged growth)",
    # IPP renewables + BESS ticket 03 (project_templates/eh_ipp.py).
    "eh_ipp_hybrid": "Renewables IPP with battery",
}

# Sidecars a template directory may carry beside network.nc (P19): the EH
# template metadata, its Class-C stress registry and its solver settings.
# An allow-list, never a directory copy.
_TEMPLATE_SIDECARS = PC.names(PC.TEMPLATE)


def _eh_templates_module():
    """``project_templates/eh_templates.py``, or None."""
    return _template_code("_eh_templates", "eh_templates.py")


def _template_code(module: str, file: str):
    """A Python file of ``project_templates``, or None.

    Loaded by FILE PATH (the directory is shipped as data, not as a
    package), so it works in a checkout and in the frozen app alike.
    """
    import importlib.util

    path = _PROJECT_TEMPLATES_DIR / file
    if not path.is_file():
        return None
    spec = importlib.util.spec_from_file_location(module, path)
    if spec is None or spec.loader is None:
        return None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


#: The other templates that this version's code builds; "belgium" is made from a workflow's output, a file only.
_CLASSIC_BUILDERS = {"3bus": "build_3bus", "ieee14": "build_ieee14", "ieee39": "build_ieee39"}


def _template_builder(template_key: str):
    """The builder of ``template_key`` in this version's code, or None."""
    if name := _CLASSIC_BUILDERS.get(template_key):
        return getattr(_template_code("_classic_templates", "_build.py"), name, None)
    mod = _eh_templates_module()
    return None if mod is None else getattr(mod, "BUILDERS", {}).get(template_key)


# The data-center templates that take an opt-in AI-training load profile
# (DC grid readiness 01): a body ``{"dc_load": {...}}``. No body, no change.
_DC_LOAD_TEMPLATES = ("eh_datacenter", "eh_datacenter_staged")


def _template_params(template_key: str) -> set[str]:
    """The create-body keys a template takes: ``dc_load`` on the data
    centers (DC 01), ``planning`` on the staged examples built for entered
    years (E1). Empty for every other template."""
    keys = {"dc_load"} if template_key in _DC_LOAD_TEMPLATES else set()
    mod = _eh_templates_module() if template_key.startswith("eh_") else None
    if mod is not None and template_key in getattr(mod, "NATIVE_PLANNING", {}):
        keys.add("planning")
    return keys


def _planned_network(mod, template_key: str, planning, load_spec):
    """The template built for ``planning``, refused as ``planning_invalid``
    (422) when it does not build or fails the template rules a shipped
    template must pass (``_build.py``): nothing is created then."""
    from services.process_template_rules import refusals

    try:
        n = mod.BUILDERS[template_key](load_spec=load_spec, planning=planning)
        refused = refusals(n, mod.solver_config(template_key, planning))
    except ValueError as exc:
        refused = [str(exc)]
    if refused:
        raise HTTPException(422, {"error_kind": "planning_invalid",
                                  "code": "planning_invalid", "field": "planning",
                                  "message": "planning: the example does not build for "
                                             f"{list(planning.years)} → {planning.end_year}: "
                                             + "; ".join(refused)})
    return n


def _eh_site_module():
    """``project_templates/eh_site.py``, loaded by FILE PATH like the EH templates."""
    import importlib.util

    path = _PROJECT_TEMPLATES_DIR / "eh_site.py"
    spec = importlib.util.spec_from_file_location("_eh_site", path)
    if not path.is_file() or spec is None or spec.loader is None:
        raise HTTPException(404, "Template 'eh_site' is registered but eh_site.py is missing.")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _stored_rates_problem(data: dict) -> str | None:
    """Why the rates of a stored solver_config.json cannot be used, or None: a discount rate the annuity cannot
    take (a null included; a missing key is the default), an unknown `annuity_rate_basis`, or an inflation that
    leaves no usable real rate."""
    from services.solver.periodized_costs import ANNUITY_RATE_BASES, rate_in_force, rates_in_force

    basis = data.get("annuity_rate_basis")
    if basis is not None and basis not in ANNUITY_RATE_BASES:
        shown = str(basis).encode("ascii", "backslashreplace").decode()
        return f"annuity_rate_basis must be one of {', '.join(ANNUITY_RATE_BASES)} (got {shown[:40]})"
    try:
        if "discount_rate" in data:
            rate_in_force(data["discount_rate"])
        rates_in_force(data).real()
    except (TypeError, ValueError, OverflowError) as exc:
        # The text may repeat the stored value: keep it short and writable as UTF-8.
        text = str(exc).encode("utf-8", "backslashreplace").decode()
        return text if len(text) <= 300 else f"{text[:300]}…"
    return None


def _refuse_unusable_stored_rate(cfg_path: pathlib.Path, what: str) -> None:
    """422 `invalid_solver_config_rate` when a project's solver_config.json holds rates that cannot be used
    (`_stored_rates_problem`), as the bundle import refuses them (TCU 12). Called before anything is reset, so
    the open project stays as it was. An unreadable file is left to the loader."""
    if not cfg_path.exists():
        return
    try:
        data = json.loads(cfg_path.read_text())
    except (OSError, ValueError):
        return
    if isinstance(data, dict) and (problem := _stored_rates_problem(data)):
        raise HTTPException(422, {
            "code": "invalid_solver_config_rate",
            "error_kind": "invalid_solver_config_rate",
            "message": f"{what} was not opened: its solver_config.json discount_rate "
                       f"cannot be used ({problem}). Fix the file; the open project is unchanged.",
        })


def _solver_config_from_dict(data: dict):
    """
    Build a SolverConfig from a (possibly legacy/foreign) solver_config.json dict.

    Older or externally-produced bundles may carry keys that no longer exist on
    the dataclass — `SolverConfig(**data)` raises TypeError on those — or omit
    keys added since they were saved, which should fall back to the current
    default rather than error. Filter to the live field set and coerce removed
    enum values, so the project-load AND bundle-import paths accept legacy files
    identically (import_bundle previously did the raw `SolverConfig(**data)` and
    500'd on any non-current bundle).
    """
    from dataclasses import fields as _dc_fields

    from services.solver_service import SolverConfig
    # EH P17: the energy import cap is PACK-ONLY (spec §6 amendment) — a
    # saved or foreign config can never switch it on for an ordinary solve.
    pack_only = {"import_energy_cap_mwh_per_year", "import_energy_links"}
    valid_keys = {f.name for f in _dc_fields(SolverConfig)} - pack_only
    clean = {k: v for k, v in (data or {}).items() if k in valid_keys}
    # The 'lpf' mode was removed in v1.x — coerce any legacy value to 'lopf'.
    if clean.get("mode") == "lpf":
        clean["mode"] = "lopf"
    # The reliability goal (W3b-R) is validated as PUT validates it; a value
    # PUT would refuse loads as "not set" (logged; load_project and bundle
    # import also name it in their responses), never as a bad goal.
    from services.reliability_goal import invalid_goal_fields
    for key, value in invalid_goal_fields(clean).items():
        logger.warning("solver_config: ignoring invalid %s=%r", key, value)
        clean[key] = None
    from services.solver.periodized_costs import stored_basis
    if clean.get("annuity_rate_basis") is None:
        clean["annuity_rate_basis"] = stored_basis(clean)
    return SolverConfig(**clean)


def _dropped_goal(cfg_data: dict) -> list[dict]:
    """The stored goal values a load ignores, as ``[{field, value}]``."""
    from services.reliability_goal import invalid_goal_fields
    return [{"field": k, "value": v if _json_finite(v) else ascii(v)}
            for k, v in invalid_goal_fields(cfg_data).items()]


def _json_finite(v) -> bool:
    """A value a JSON response can carry as-is (no NaN / inf and no half a character, at any depth)."""
    try:
        json.dumps(v, allow_nan=False, ensure_ascii=False).encode()
    except ValueError:
        return False
    return True


def _unique_project_name(base: str) -> str:
    """
    Return `base`, or `base 2` / `base 3` / … if a non-empty project of
    that name already exists. Keeps a repeat template click from silently
    overwriting the earlier import. An existing but EMPTY project dir is
    treated as reusable.
    """
    candidate = base
    suffix = 2
    while True:
        d = PROJECTS_DIR / candidate
        if not d.is_dir() or not (d / "network.nc").exists():
            return candidate
        # Reuse the dir ONLY when its metadata PARSED and explicitly reports an
        # empty network. `_read_meta` returns {} when metadata.json is missing
        # or corrupt — the old `.get("bus_count", 0) == 0` treated that as
        # "empty" and silently overwrote a real project whose metadata merely
        # failed to parse (a data-loss path). Requiring a truthy `meta` makes a
        # corrupt-metadata project fall through to a suffixed name instead.
        meta = _read_meta(d)
        if meta and meta.get("bus_count", None) == 0:
            return candidate
        candidate = f"{base} {suffix}"
        suffix += 1


@router.get("/from_template/eh_site/form")
def get_site_template_form(user: User | None = Depends(optional_user)) -> dict:
    """The generic site's form data (generic-site E2E, G2): each site type's
    full preset, the load shapes and the bounds, so the Guided form shows
    every default before a project exists. Global, read-only."""
    from services import project_registry

    project_registry.require_user(user)
    return _eh_site_module().form_schema()


@router.post("/from_template/{template_id}")
def create_from_template(
    template_id: str,
    name: str | None = None,
    params: dict | None = Body(default=None),
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
    session: SessionRow | None = Depends(current_session),
):
    """
    Create a new project from a bundled starter network.

    `template_id` is one of the keys in `_TEMPLATE_DEFAULT_NAMES`. The
    template's `network.nc` is copied into a fresh `projects/<name>/` dir and
    loaded into the live network. The result is an ordinary editable project.

    MUST be registered before `POST /{name}` so FastAPI does not interpret
    `from_template` as a value for the `name` path parameter of save_project.
    """
    if template_id == "blank":
        PyPSAService.refuse_if_study_running("create a blank project")
        return _create_blank_project(name, params, db, user, session)

    # ★ Precheck BEFORE any destructive work (Phase 11 review).
    # The guard inside `reset_network` fires too late here: by then this
    # route has already committed the project row and written its files. Worse, the retry the
    # refusal advises then fails FOREVER, because the committed row makes
    # every attempt 409 with "already exists" instead.
    PyPSAService.refuse_if_study_running("create a project from a template")
    made = _materialise_from_template(template_id, name, params, db, user)
    _created_project, dest = made.project, made.dest
    from services import project_registry

    # Reset + load, mirroring import_bundle / load_project.
    from services import dirty_state, undo_service
    with PyPSAService.get_lock():
        # A different project: a fresh context (own undo, counter 0, no result
        # state of the project being left — P33b gate B-1). The clears apply
        # to the new context, never to the resident one being left.
        PyPSAService.reset_network()
        undo_service.clear()
        dirty_state.clear()  # memory and disk now agree
        n = PyPSAService.get_network()
        with PyPSAService.get_netcdf_io_lock():
            PyPSAService.import_network_from_netcdf(n, dest / "network.nc")
        # Bind identity atomically with the swap (see load_project rationale).
        project_registry.bind_context(
            PyPSAService.get_active_context(), _created_project
        )
    _register_created_context()

    # Persist the pointer, mirroring activate_project. Written AFTER the swap
    # succeeds so a failed create does not leave the session pointing at a
    # project it never reached. Without this, `resolve_for_session` reads the
    # stale pointer on the next request and silently reverts the switch.
    if session is not None:
        active_project.set_active_project(db, session, _created_project)

    return _finish_created_project(made, db, user, session)


def _create_blank_project(
    name: str | None,
    params: dict | None,
    db: DBSession,
    user: User | None,
    session: SessionRow | None,
) -> dict:
    """Build an empty saved project without resetting the user's open context."""
    from datetime import UTC

    from services import project_registry

    user = project_registry.require_user(user)
    if params is not None:
        raise HTTPException(422, {
            "error_kind": "template_params_invalid",
            "message": "Blank projects take no parameters.",
        })
    requested = (name or "").strip()
    if not requested:
        raise HTTPException(422, {
            "error_kind": "project_name_required",
            "message": "Enter a name for the blank project.",
        })

    ctx = PyPSAService.build_context()
    project = _enter_project_name(db, user, requested)

    owned_dir_stat = None
    try:
        dest = project_registry.project_dir(project)
        dest.mkdir(parents=True)
        owned_dir_stat = dest.lstat()
        network = ctx.network
        network.name = project.name
        with PyPSAService.get_netcdf_io_lock():
            _atomic_write_with(
                dest / "network.nc",
                lambda path: PyPSAService.export_network_to_netcdf(network, path),
            )
        stamp = datetime.now(UTC).isoformat()
        summary = ImportSummary(
            buses=0, generators=0, lines=0, links=0, storage_units=0,
            stores=0, loads=0, transformers=0, snapshots=len(network.snapshots),
        )
        _write_meta(dest, {
            "created_at": stamp,
            "last_saved": stamp,
            "bus_count": summary.buses,
            "snapshot_count": summary.snapshots,
            "objective": None,
            "has_results": False,
            "condition": None,
            "solve_time": None,
            "user_ts_count": 0,
            "network_revision": 0,
            "parent_project": None,
            "scenario_description": None,
            **_real_rate_birth_mark(ctx.solver_state["solver_config"]),
        })
        project_registry.bind_context(ctx, project)
        if session is not None:
            active_project.set_active_project(db, session, project)
    except Exception:
        _release_project_name(db, project, dest if owned_dir_stat else None, owned_dir_stat)
        raise

    # Register while the old request context is still active so that
    # the resident cap cannot evict it as part of creating this project.
    PyPSAService.register(ctx.registry_key, ctx)
    PyPSAService.activate_context(ctx)
    change_log_service.log(
        "import", "Project", network.name, f"Created blank project '{network.name}'"
    )
    return {"imported": network.name, "summary": summary, "solver_config_issues": []}


def _enter_project_name(db, user, name: str, *, scenario_description: str | None = None):
    """Atomically reserve a project name and normalize concurrent conflicts."""
    from services import project_registry

    detail = {
        "error_kind": "project_exists",
        "message": "A project with this name already exists.",
    }
    if project_registry.find_project(db, user, name) is not None:
        raise HTTPException(409, detail)
    try:
        return project_registry.create_root(
            db, user, name, scenario_description=scenario_description
        )
    except HTTPException as exc:
        if exc.status_code == 409:
            raise HTTPException(409, detail) from exc
        raise


def _release_project_name(db, project, folder: pathlib.Path | None = None,
                          owned_stat=None) -> None:
    """Release a failed reservation after removing only the directory we made."""
    from services import project_registry

    if folder is not None and owned_stat is not None:
        try:
            if os.path.samestat(owned_stat, folder.lstat()):
                shutil.rmtree(folder)
        except FileNotFoundError:
            pass
        except OSError:
            logger.exception("Could not remove the failed project directory")
    try:
        db.rollback()
        project_registry.delete_project_row(db, project)
    except Exception:
        logger.exception("Could not release the failed project reservation")


class _Materialised(NamedTuple):
    project: Any
    target_name: str
    dest: pathlib.Path
    template_id: str
    template_series: list


def _materialise_from_template(template_id: str, name: str | None, params: dict | None,
                               db: DBSession, user: User | None, *,
                               project_id=None) -> _Materialised:
    """The checked project row and its files for `create_from_template`, with
    no context swap: every check the route makes for the user (template and
    params, the workspace's create permission and name rules via
    `project_registry.create_root`, the Library series) runs here. The route
    then loads it into the live network; the study harness's hand-over
    (`services.run_handover`, issue 21) opens it in its own context instead
    and never moves the foreground project (GK B A3)."""
    # The KEY from the registry, not the string off the URL. `in` already
    # decided this is one of a fixed set, so the two are equal by construction
    # — but only one of them is a value this module owns, and it is the one
    # that goes on to name a directory. CodeQL reported the caller's string
    # tainted into `_PROJECT_TEMPLATES_DIR / ... / "network.nc"`; a membership
    # test is not a barrier it models, the same way `is_relative_to` and a
    # `re.sub` allowlist are not.
    template_key = next(
        (known for known in _TEMPLATE_DEFAULT_NAMES if known == template_id), None
    )
    if template_key is None:
        raise HTTPException(
            404,
            f"Unknown template '{template_id}'. Available: "
            f"{', '.join(sorted(_TEMPLATE_DEFAULT_NAMES))}.",
        )
    # The generic site is parametrized (G1): its parameters are checked and
    # its network and sidecars built BEFORE the project row exists, so a
    # refused parameter set (a stage whose peak is above the energized
    # connection, say) leaves nothing behind. Other templates take none.
    site = None
    dc = None
    planned = None
    if template_key == "eh_site":
        site_mod = _eh_site_module()
        try:
            site_p = site_mod.site_params(params)
        except site_mod.SiteParamsError as exc:
            # The field, so the Guided form puts the message beside it.
            raise HTTPException(422, {"code": "site_params_invalid", "field": exc.field,
                                      "message": str(exc)})
        site_net = site_mod.build_eh_site(site_p)
        site = (site_mod, site_p, site_net, site_mod.solver_config(site_p, site_net))
    elif params is not None and _template_params(template_key):
        # Checked, and the network built, before the project row exists too:
        # the opt-in AI-training load (DC 01) and the planning years (E1).
        from services.dc_load_profile import DcLoadError

        allowed = _template_params(template_key)
        extra = sorted(set(params) - allowed)
        if extra:
            raise HTTPException(422, {"error_kind": "template_params_invalid",
                                      "code": "template_params_invalid", "field": extra[0],
                                      "message": f"{extra[0]}: unknown parameter (this template "
                                                 f"takes only {', '.join(sorted(allowed))})"})
        tpl_mod = _eh_templates_module()
        planning = None
        if "planning" in params:
            try:
                planning = tpl_mod.planning_spec(template_key, params["planning"])
            except tpl_mod.PlanningError as exc:
                raise HTTPException(422, {"error_kind": "planning_invalid",
                                          "code": "planning_invalid", "field": exc.field,
                                          "message": str(exc)}) from exc
        from services.dc_assumed import stated_workload

        dc_spec, dc_assumed = None, None
        if "dc_load" in params:
            try:
                dc_spec, dc_assumed = tpl_mod.dc_load_create(
                    template_key, params.get("dc_load"), planning=planning)
            except DcLoadError as exc:
                raise HTTPException(422, {"error_kind": "dc_load_invalid",
                                          "code": "dc_load_invalid", "field": exc.field,
                                          "message": str(exc)}) from exc
        if planning is None:
            built_net = tpl_mod.BUILDERS[template_key](load_spec=dc_spec)
            from services.dc_candidates import stated as _candidates

            if dc_spec is not None and (
                dc_spec.backup.mode != "genset"
                or any(v is not None for v in _candidates(dc_spec).values())
            ):
                # The strings are in the network: write the sidecar built with
                # them, not the example's (DC walkthrough 01). Gensets keep the copy.
                # So does an offered candidate: its ledger rows and finance
                # entries are in the sidecars built with it (DC COH 12b).
                planned = (tpl_mod, None, dc_spec)
        else:
            built_net = _planned_network(tpl_mod, template_key, planning, dc_spec)
            planned = (tpl_mod, planning, dc_spec)
        dc = (built_net, tpl_mod.dc_load_meta(
                  template_key, dc_spec, dc_assumed,
                  stated_workload(params.get("dc_load")))
              if dc_spec else None)
    elif params is not None:
        raise HTTPException(422, f"Template '{template_key}' takes no parameters.")
    src_nc = _PROJECT_TEMPLATES_DIR / template_key / "network.nc"
    template_network = None
    if site is not None:
        template_network = site[2]
    elif dc is not None:
        template_network = dc[0]
    elif builder := _template_builder(template_key):
        # network.nc is a gitignored build artifact, which an update by `git pull` leaves as an older version made
        # it. The builders are quick and do not solve, so this version's code always wins over that file.
        try:
            template_network = builder()
        except ImportError:  # the 39-bus case needs gridspine, which an installation may lack
            logger.warning("template %s cannot be built here; its file is used", template_key, exc_info=True)
    if not src_nc.exists() and template_network is None:
        raise HTTPException(
            404,
            "This template's example network has not been built on this "
            "installation, so it cannot be created here. Choose another "
            "template, or reinstall the app.",
        )

    # `name` is optional — default to the template's friendly name, then
    # uniquify so clicking the same template twice doesn't clobber the first.
    requested = (name or "").strip() or (
        (site[1]["name"] or site[0].template_meta(site[1])["name"]) if site is not None
        else _TEMPLATE_DEFAULT_NAMES[template_key])
    from services import project_registry

    project_registry.require_user(user)
    # The template's price series (IPP ticket 02): read, checked and minted into the
    # creating org's Library BEFORE the project row exists, so a bad series refuses the
    # create and leaves nothing behind (minting is idempotent on content).
    template_series, series_refs = _mint_template_series(db, user, template_key, planned)
    _created_project = project_registry.create_root(db, user, requested, project_id=project_id)
    target_name = _created_project.name
    dest = project_registry.ensure_project_dir(_created_project)
    # `copy2` opens the destination for writing before it reads the source, so
    # a template that cannot be read leaves a truncated `network.nc` behind.
    if template_network is not None:
        with PyPSAService.get_netcdf_io_lock():
            template_network.export_to_netcdf(str(dest / "network.nc"))
    else:
        atomic_copy(src_nc, dest / "network.nc")
    if site is not None:
        site[0].write_sidecars(dest, site[1], site[2], site[3],
                               entered=site[0].entered_fields(params))
    elif planned is not None:
        # Built for the entered years: the sidecars are written for them,
        # never copied from the example's.
        planned[0].write_sidecars(dest, template_key, planned[1], load_spec=planned[2])
    else:
        for sidecar in _TEMPLATE_SIDECARS:
            src = _PROJECT_TEMPLATES_DIR / template_key / sidecar
            if src.is_file():
                atomic_copy(src, dest / sidecar)
    from services import flow_scope

    if "load_flow" in flow_scope.preset_for({"id": template_key})[1].get("grid", ()):
        # Issue 51: the grid preset's Load flow is on exactly when the solver
        # flag it owns is (`flow_scope.OWNED`), and a grid template ships no
        # config, so the project starts with the flag on.
        cfg_path = dest / "solver_config.json"
        cfg = json.loads(cfg_path.read_text()) if cfg_path.is_file() else {}
        atomic_write_text(cfg_path, json.dumps({**cfg, "run_ac_pf_after_lopf": True},
                                               indent=2, sort_keys=True) + "\n")
    if site is None and template_series:
        from services.library import bundle_pins
        from services.library import template_series as TS

        cfg_path = dest / "solver_config.json"
        cfg = TS.apply_refs(json.loads(cfg_path.read_text()) if cfg_path.is_file() else {},
                            template_series, series_refs)
        atomic_write_text(cfg_path, json.dumps(cfg, indent=2, sort_keys=True) + "\n")
        # Pin what the config now names, as a save does (WP1.1c): an unpinned ref
        # reads `library_ref_stale` on the first open.
        bundle_pins.write_pins(dest, bundle_pins.collect_pins(cfg))
        _write_library_copies(db, _created_project.org_id, dest)
    if dc is not None and dc[1] is not None:
        # The opt-in's spec, dynamic envelope and ledger, per project
        # (`services.dc_load_profile.read_envelope`; get_eh_template serves it).
        meta_path = dest / "eh_template.json"
        meta = json.loads(meta_path.read_text()) if meta_path.is_file() else {}
        from services.dc_load_profile import META_KEY

        meta[META_KEY] = dc[1]
        atomic_write_text(meta_path, json.dumps(meta, indent=2, sort_keys=True) + "\n")

    from services import example_site

    example_site.apply(dest, template_key)
    return _Materialised(_created_project, target_name, dest, template_id, template_series)


def _finish_created_project(made: _Materialised, db: DBSession, user: User | None,
                            session: SessionRow | None) -> dict:
    """The created project's solver state, metadata and template bindings, on
    the context the caller has made active (the route: the live one after its
    swap; the hand-over: the new project's own, request-scoped). With no
    `session` nothing moves a session's active-project pointer."""
    _created_project, target_name, dest, template_id, template_series = made
    # Templates ship without user_ts — reset it; solver_config is the
    # template's own when it ships one (P19 EH templates set VOLL), else the
    # defaults, so no stale state from a previously-open project leaks in.
    from routers.network import _reapply_user_ts_to_network, _restore_user_ts
    _restore_user_ts({})
    # Atomic lifecycle reset via `_state_update` (see F11 / G2 rationale).
    from services.solver_service import SolverConfig

    from routers.simulation import _state
    from routers.simulation import _state_update as _sim_state_update
    _tpl_cfg = dest / "solver_config.json"
    if _tpl_cfg.is_file():
        try:
            _state["solver_config"] = _solver_config_from_dict(
                json.loads(_tpl_cfg.read_text()))
        except (OSError, ValueError, TypeError):
            _state["solver_config"] = SolverConfig()
    else:
        _state["solver_config"] = SolverConfig()
    from services.commercial import market_packs  # noqa: PLC0415
    market_packs.clear_pending(_state)
    _sim_state_update(status="idle", condition=None, objective=None, solve_time=None)

    n = PyPSAService.get_network()
    n.name = target_name
    # The authoritative loaded-project binding was set inside the swap lock above.
    _reapply_user_ts_to_network(n)

    _write_meta(dest, {
        "created_at": datetime.now(tz=timezone.utc).isoformat(),
        "last_saved": datetime.now(tz=timezone.utc).isoformat(),
        "bus_count": len(n.buses),
        "snapshot_count": len(n.snapshots),
        "objective": None,
        "has_results": False,
        "condition": None,
        "solve_time": None,
        "user_ts_count": 0,
        # P33b gate S-4: a fresh project's edit counter, on disk from creation
        # (the new context starts at 0; a cold hydrate then agrees with memory).
        "network_revision": int(PyPSAService.get_active_context().network_revision or 0),
        "parent_project": None,
        "scenario_description": None,
        # The template the project was made from: a grid template ships no
        # marker, and its scope preset reads this (`flow_scope.preset_template`).
        "template_id": template_id,
        **_real_rate_birth_mark(_state["solver_config"]),
    })
    # A template's commercial config and finance inputs (slice D4) are bound
    # and validated as their PUT routes do; one that does not is dropped and
    # reported, never stored unbound. After the metadata, so the project is
    # complete whatever the bind does (#283 review).
    solver_config_issues = _bind_template_solver_config(user, dest / "solver_config.json")
    if template_series:
        # The bind materialised the minted series on the network (its price frames): write
        # them into network.nc, as a save would, so a reopen before the first save prices
        # the same dispatch (IPP ticket 02).
        with PyPSAService.get_lock(), PyPSAService.get_netcdf_io_lock():
            _atomic_write_with(dest / "network.nc",
                               lambda p: PyPSAService.export_network_to_netcdf(n, p))

    # Persist the pointer, mirroring activate_project. Written AFTER the swap
    # succeeds so a failed create does not leave the session pointing at a
    # project it never reached. Without this, `resolve_for_session` reads the
    # stale pointer on the next request and silently reverts the switch.
    if session is not None:
        active_project.set_active_project(db, session, _created_project)
    change_log_service.log(
        "import", "Project", target_name,
        f"Created project '{target_name}' from template '{template_id}' "
        f"({len(n.buses)} buses, {len(n.snapshots)} snapshots)",
    )
    return {
        "imported": target_name,
        "summary": ImportSummary(
            buses=len(n.buses),
            generators=len(n.generators),
            lines=len(n.lines),
            links=len(n.links),
            storage_units=len(n.storage_units),
            stores=len(n.stores),
            loads=len(n.loads),
            transformers=len(n.transformers),
            snapshots=len(n.snapshots),
        ),
        "solver_config_issues": solver_config_issues,
    }


def _mint_template_series(db, user, template_key: str, planned=None) -> tuple[list, dict]:
    """(the template's price series, {name: Library ref}) minted in the user's org; ([], {})
    when it ships none. A bad series or meta is a typed 422 before anything is created.
    ``planned`` (the module, Planning, spec) mints them for the entered years (E1d): written
    and checked against that year's case, not the example's."""
    import tempfile

    from services import library_acl
    from services.library import template_series as TS

    mod, planning = (planned[0], planned[1]) if planned is not None else (None, None)
    if mod is not None and template_key not in mod.PRICE_SERIES:
        return [], {}
    try:
        with tempfile.TemporaryDirectory() as tmp:
            if mod is None:
                src = _PROJECT_TEMPLATES_DIR / template_key
                if (src / TS.DIR).is_dir():
                    TS.verify(src)
                series = TS.read(src)
            else:
                mod.PRICE_SERIES[template_key](tmp, mod._planned(template_key, planning))
                TS.verify(tmp)
                series = TS.read(tmp)
        if not series:
            return [], {}
        org = library_acl.org_of(db, user)
        if org is None:
            raise TS.TemplateSeriesError("library_org_unknown",
                                         "the template ships price series and your account "
                                         "has no organisation Library to store them in")
        # A ref the template names but does not ship is refused before minting.
        cfg_path = _PROJECT_TEMPLATES_DIR / template_key / "solver_config.json"
        if mod is not None or cfg_path.is_file():
            tpl_cfg = (json.loads(cfg_path.read_text()) if mod is None
                       else mod.solver_config(template_key, planning))
            TS.apply_refs(tpl_cfg, series, {ts.name: _PlaceholderRef() for ts in series})
            # The illustrative series and the study's money basis must agree (gatekeeper).
            clash = TS.basis_conflicts(series, tpl_cfg.get("finance"))
            if clash:
                raise TS.TemplateSeriesError("template_series_basis_mismatch",
                                             "; ".join(clash))
        refs = TS.mint(db, org, series, created_by=getattr(user, "id", None))
    except TS.TemplateSeriesError as exc:
        raise HTTPException(422, {"error_kind": exc.code, "code": exc.code,
                                  "message": str(exc)}) from exc
    return series, refs


class _PlaceholderRef:
    """Stands in for a minted ref while the targets are checked (nothing is written)."""

    def model_dump(self, mode: str = "json") -> dict:
        return {}


def _bind_template_solver_config(user, cfg_path: pathlib.Path) -> list[dict]:
    """Bind the template's `commercial` block on the new project the way
    `PUT /api/simulation/solver_config` does (`binding.check_site_connection`,
    `binding.bind_commercial_on_context`; its value flows checked as
    `PUT /commercial/value_flows` does) and validate its `finance` block as
    `PUT /api/simulation/finance` does (slice D4). A block that does not bind
    is removed from the stored config and from the project's
    `solver_config.json`, and returned as `{field, code, message}`."""

    from pydantic import ValidationError

    from models.commercial import CommercialConfig
    from models.finance import FinanceInputs
    from routers.simulation import _state
    from services.commercial import binding
    from services.commercial import participants as P
    from services.solver_service import SolverConfig

    cfg = _state["solver_config"]
    merged = asdict(cfg)
    issues: list[dict] = []
    if cfg.commercial is not None:
        try:
            parsed = CommercialConfig.model_validate(cfg.commercial)
            binding.check_site_connection(PyPSAService.get_network(), parsed.poc_link,
                                          parsed.export_link, direction_only=True,
                                          group_members=parsed.group_members)
            if parsed.value_flows is not None:
                vf = P.parse_value_flows(parsed.value_flows)
                problems = P.value_flows_problems(vf, parsed, PyPSAService.get_network())
                if problems:
                    raise binding.BindingRefusal(422, "value_flows_invalid", "; ".join(problems))
            merged["commercial"] = binding.bind_commercial_on_context(
                PyPSAService.get_active_context(), parsed, user=user, solver_cfg=cfg)
        except ValidationError as exc:
            issues.append({"field": "commercial", "code": "commercial_config_invalid",
                           "message": str(exc.errors()[0]["msg"])})
        except P.ValueFlowsInvalid as exc:
            issues.append({"field": "commercial", "code": exc.code, "message": str(exc)})
        except binding.BindingRefusal as exc:
            issues.append({"field": "commercial", "code": exc.code, "message": exc.message})
        except Exception:   # noqa: BLE001 — the project exists; report, never a 500
            logger.exception("template commercial block failed to bind")
            issues.append({"field": "commercial", "code": "commercial_bind_failed",
                           "message": "the template's commercial settings could not be applied"})
    if cfg.finance is not None:
        try:
            merged["finance"] = FinanceInputs.model_validate(cfg.finance).model_dump(mode="json")
        except ValidationError as exc:
            issues.append({"field": "finance", "code": "finance_inputs_invalid",
                           "message": str(exc.errors()[0]["msg"])})
        except Exception:   # noqa: BLE001 — as above
            logger.exception("template finance block failed to validate")
            issues.append({"field": "finance", "code": "finance_bind_failed",
                           "message": "the template's finance inputs could not be applied"})
    if cfg.finance_assumed is not None:
        from models.finance import parse_finance_assumed

        try:
            parse_finance_assumed(cfg.finance_assumed)
        except (ValidationError, ValueError) as exc:
            issues.append({"field": "finance_assumed", "code": "finance_assumed_invalid",
                           "message": str(exc)})
    for issue in issues:
        merged[issue["field"]] = None
    if merged.get("finance") is None:
        # A label for inputs the project does not hold labels nothing.
        merged["finance_assumed"] = None
    _state["solver_config"] = SolverConfig(**merged)
    if issues and cfg_path.is_file():
        try:
            data = json.loads(cfg_path.read_text())
            for issue in issues:
                data.pop(issue["field"], None)
            atomic_write_text(cfg_path, json.dumps(data, indent=2, sort_keys=True) + "\n")
        except (OSError, ValueError):
            pass   # the stored config already dropped it; a later save rewrites the file
    return issues


@router.post("/{name}")
def save_project(
    name: str,
    objective: float | None = None,
    force: bool = False,
    clear_undo: bool = True,
    expect: str | None = None,
    rebind: bool = False,
    replace_results: bool = False,
    *,
    create_only: bool = False,
    parent_project_override: str | None = None,
    scenario_description_override: str | None = None,
    apply_overrides: bool = False,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
    session: SessionRow | None = Depends(current_session),
):
    """
    Persist the ACTIVE project's in-memory network to ``projects/<name>/``.

    Thin wrapper over `_save_context` bound to the active ProjectContext — the
    public route + every internal caller (autosave, Ctrl+S, create_scenario)
    saves the foreground project, so this is byte-identical to the pre-B4.3
    monolithic body. `_save_context` carries the entire save logic, parameterised
    on a ctx, so the B4.3 dispatcher can save a BACKGROUND project's context
    directly without co-opting the foreground.

    `clear_undo` lives HERE (not in `_save_context`) because the undo stack is
    inherently active-scoped (`undo_service.clear()` always targets the active
    ctx). An explicit user save discards the in-memory revert history so revert
    can't roll back across the checkpoint; autosave passes clear_undo=False to
    keep it intact. A background save (dispatcher) must NOT touch the foreground's
    undo at all, which is exactly what calling `_save_context` directly achieves.
    """
    from services import project_acl, project_registry

    project_registry.require_user(user)
    # The source project is checked first, whatever the target name.
    _source_project(PyPSAService.get_active_context().project_uuid, db, user)
    # Refused BEFORE `create_root`, which commits a project row: a refusal
    # after it would leave the row behind and the retry would fail with
    # "already exists" — the Phase 11 review's own finding, in the save path.
    _refuse_save_during_study(PyPSAService.get_active_context())
    # Likewise a Save-As / Save-a-Copy whose source has a report being written
    # (study harness 07e). `_save_context` takes the locks again, and holds
    # them, around its writes.
    project = project_registry.find_project(db, user, name)
    if create_only and project is not None:
        raise HTTPException(409, {
            "error_kind": "project_exists",
            "message": "A project with this name already exists.",
        })
    # By the project's own name, as `_save_context` compares it: `name` may
    # be the bound project's id.
    _refuse_copy_of_busy_reports(
        PyPSAService.get_active_context(),
        project.name if project is not None else name, db, user,
    )
    ctx = PyPSAService.get_active_context()
    if project is None and expect == name and (ctx.project_uuid or ctx.network.buses.empty):
        # The tab saves the project it has open, and it was renamed (the context
        # is another project's) or deleted (it is empty) elsewhere. The first
        # save of a new network is neither. Refused before
        # `create_root`, which would bring it back.
        raise HTTPException(409, {
            "error_kind": "project_gone",
            "message": f"The project {name} no longer exists: it was renamed or deleted. "
                       "Reopen it from the Projects page.",
        })
    if create_only:
        if force or rebind or replace_results:
            raise HTTPException(422, {
                "error_kind": "create_only_options_invalid",
                "message": "Create-only saves do not accept force, rebind, or replace_results.",
            })
        from routers.simulation import _solver_in_flight_ctx

        # Guard mutable state before reserving the name. The network lock is
        # held only around the checks and the actual save, not around DB work.
        ctx = PyPSAService.get_active_context()
        with ctx.mutation_lock:
            if _solver_in_flight_ctx(ctx):
                raise HTTPException(409, {
                    "error_kind": "solver_in_flight",
                    "message": "Wait for the solver to finish before saving, then retry.",
                })
            loaded = ctx.loaded_project
            if expect is not None and loaded is not None and expect != loaded:
                raise HTTPException(409,
                    f"The backend has project '{loaded}' open. Reopen '{expect}' and retry.")
        project = _enter_project_name(
            db, user, name, scenario_description=scenario_description_override
        )
        created_id = str(project.id)
        owned_stat = None
        storage_dir = None
        try:
            with ctx.mutation_lock:
                was_unbound = ctx.loaded_project is None
                storage_dir = project_registry.project_dir(project)
                storage_dir.mkdir(parents=True)
                owned_stat = storage_dir.lstat()
                _enforce_project_lock(db, project, user)
                result = _save_context(
                    ctx,
                    project.name,
                    project_row=project,
                    objective=objective,
                    force=False,
                    expect=expect,
                    rebind=False,
                    replace_results=False,
                    save_wait=5,
                    parent_project_override=parent_project_override,
                    scenario_description_override=scenario_description_override,
                    apply_overrides=apply_overrides,
                    storage_dir=storage_dir,
                    db=db,
                    user=user,
                )
            if session is not None and (rebind or was_unbound):
                active_project.set_active_project(db, session, project)
        except Exception as exc:
            if ctx.project_uuid == created_id:
                if session is not None:
                    try:
                        db.rollback()
                        active_project.set_active_project(db, session, project)
                    except Exception:
                        logger.exception("Could not reopen the newly created project")
                created = {"created": True, "project_id": created_id}
                if isinstance(exc, HTTPException):
                    detail = exc.detail if isinstance(exc.detail, dict) else {"message": exc.detail}
                    raise HTTPException(exc.status_code, {**detail, **created},
                                        headers=exc.headers) from exc
                logger.exception("A newly created project could not finish saving")
                raise HTTPException(500, {
                    "error_kind": "project_save_incomplete",
                    "message": "The project was created, but saving did not finish. Retry with a regular save.",
                    **created,
                }) from exc
            _release_project_name(db, project, storage_dir, owned_stat)
            raise

        if clear_undo:
            from services import dirty_state, undo_service
            undo_service.clear()
            dirty_state.clear()
        return result
    if project is None:
        # First save of a new project — register a root row in the DB.
        project = project_registry.create_root(
            db, user, name, scenario_description=scenario_description_override
        )
    else:
        project_acl.ensure_project_access(db, user, project)
    storage_dir = project_registry.ensure_project_dir(project)
    _enforce_project_lock(db, project, user)
    name = project.name
    # Captured BEFORE the save, which is what performs the claim. Mirrors
    # `_save_context`'s own condition (`loaded is None or rebind`) — keying on
    # `project_uuid` instead would treat a name-only binding as unbound and
    # move the pointer on a Save-a-Copy, which must never rebind.
    was_unbound = PyPSAService.get_active_context().loaded_project is None
    from services import dirty_state

    # A copy under another name leaves the open project's own file as it was.
    own_file = rebind or was_unbound or ctx.loaded_project == name
    with dirty_state.keeping_undo(ctx) if own_file and not clear_undo else contextlib.nullcontext():
        result = _save_context(
            PyPSAService.get_active_context(),
            name,
            project_row=project,
            objective=objective,
            force=force,
            expect=expect,
            rebind=rebind,
            replace_results=replace_results,
            save_wait=5,  # a request holds a worker thread and can be repeated
            parent_project_override=parent_project_override,
            scenario_description_override=scenario_description_override,
            apply_overrides=apply_overrides,
            storage_dir=storage_dir,
            db=db,
            user=user,
        )
    # Step 0b: if this save CLAIMED or REBOUND the context (a draft becoming a
    # real project, or Save-As), the session is now looking at that project —
    # move its pointer to match. Without this the context is re-keyed from the
    # session's `scratch:` slot to `org:uuid` while the pointer still says
    # "unbound", so the very next request resolves an empty scratch and the
    # user's just-saved work vanishes from their screen.
    #
    # A Save-a-Copy (`rebind=False` on an already-bound context) deliberately
    # does NOT move the pointer: the live network still belongs to the original
    # project, which is the only valid autosave target.
    if session is not None and (rebind or was_unbound):
        active_project.set_active_project(db, session, project)

    # Saved state is the new baseline — explicit user-triggered saves discard
    # the undo stack so revert can't roll back across the checkpoint. Autosave
    # passes clear_undo=false to keep the in-memory revert history intact.
    if clear_undo:
        from services import undo_service
        undo_service.clear()
        dirty_state.clear()  # memory and disk now agree
    return result



# `_study_in_flight_detail` moved to `services/study_state.py` (P27a) so the
# network-edit handlers can raise the same dict; re-imported under its old
# name for this module's two callers (save, activate), which keep the default
# `keys` (every study).
from services.study_state import (  # noqa: E402
    study_in_flight_detail as _study_in_flight_detail,
)


def _refuse_save_during_study(ctx) -> None:
    detail = _study_in_flight_detail(ctx.solver_state, "save the project")
    if detail:
        raise HTTPException(status_code=409, detail=detail)


def _source_project(project_uuid: str | None, db, user):
    """The row of the project a save starts from, or None when it has none
    (an unsaved draft, or a project deleted since). 404 when the caller may
    not access it."""
    from db.models import Project
    from services import project_acl

    if not project_uuid:
        return None
    project = db.get(Project, uuid.UUID(project_uuid))
    return None if project is None else project_acl.ensure_project_access(db, user, project)


def _save_source_dir(loaded: str, db=None, user=None, *,
                     project_uuid: str | None = None) -> pathlib.Path | None:
    """Where the project a save started from lives: through the registry in
    auth mode (storage is org-scoped), else the flat projects dir.

    With `project_uuid` (the context's binding) and a user, the row decides,
    not the name: 404 when the user may not access it, None when it no longer
    exists."""
    if project_uuid and db is not None and user is not None:
        from services import project_registry

        source = _source_project(project_uuid, db, user)
        return None if source is None else project_registry.project_dir(source)
    src_dir = _safe_project_dir(loaded)
    if db is not None and user is not None:
        from services import project_registry

        src_project = project_registry.find_project(db, user, loaded)
        if src_project is not None:
            src_dir = project_registry.project_dir(src_project)
    return src_dir


def _refuse_copy_of_busy_reports(ctx, name: str, db=None, user=None) -> None:
    """409 `report_busy` when a save to another name would copy a report that
    is being written. A save to the bound project copies none."""
    loaded = ctx.loaded_project
    if loaded is not None and loaded != name:
        with ctx.mutation_lock, _reports_copy_guard(
            _save_source_dir(loaded, db, user, project_uuid=ctx.project_uuid)
        ):
            pass


def _carry_sidecars_on_move(
    ctx,
    *,
    loaded: str | None,
    name: str,
    rebind: bool,
    dest: pathlib.Path,
    db=None,
    user=None,
    force: bool = False,
    source_uuid: str | None = None,
) -> str | None:
    """
    Carry a project's sidecars when a save's TARGET differs from its binding.

    Three kinds of sidecar, travelling differently:

    * `chat.jsonl` — ALWAYS copied (owner decision CHAT-COPY-1): the original
      keeps its thread, which other members share. `rebind=True` (Save-As,
      Duplicate) also re-resolves where the live session writes its next turn.
      A chat already at `dest` is replaced only with `force`, the confirmed
      overwrite; without it `dest` keeps its own.
    * `uploads/` and every other `_BUNDLE_DIRS` entry — ALWAYS copied.
      Reference material a user may want in both projects. `_HISTORY_DIRS`
      (run evidence) likewise, so the copy keeps its provenance.
    * Every `_BUNDLE_FILES` sidecar the save does not write itself
      (`layout.json`, `sites.json`, the adequacy sidecars, …) — ALWAYS copied,
      REPLACING whatever the destination holds: a forced Save-As over an
      existing project must not keep the overwritten project's schematic.
      The five files `_save_context` writes (`network.nc`, `metadata.json`,
      `solver_config.json`, `user_ts.json`, `results_state.pkl`) are excluded
      because the save has already written the correct ones. Before this loop
      only chat and uploads travelled, so Save-As, Save-a-Copy and the Clone
      wizard silently lost `layout.json`.

    The grid study under `campus_electrical/` travels in `_carry_grid_study`.

    Callers: `_save_context` only. `create_scenario` copies the bundle tuples
    directly and never calls this.

    `loaded` is the PRE-rebind name and must be passed explicitly:
    `ctx.loaded_project` has already been re-bound to `name` by the time this
    runs, so a lineage helper left to infer its own source resolves src == dst
    and silently no-ops. That bug happened once already (the "Phase 4
    walkthrough bug").

    Both halves are BEST-EFFORT and independent. The network is on disk before
    this runs, so raising here would report failure for a save that succeeded —
    and a lineage failure must not stop the uploads copy. They differ in one
    respect on purpose: the copy failure is logged, because a silently empty
    `uploads/` gives a user nothing to go on.

    In auth mode the SOURCE directory resolves through the registry, not the
    flat projects dir: storage is org-scoped, so the flat path is wrong or
    absent and copying from it carries nothing.

    Returns a sentence for the save's response when the source could not be
    read at all, so nothing was carried; None otherwise.

    Extracted from `_save_context`; see `tests/test_save_sidecar_carry_seam.py`.
    """
    # Chatbot integration v6 Phase 4 — chat.jsonl lineage (F12).
    # `loaded` captured at line 940 BEFORE the rebind at line 1043 reflects
    # the SOURCE project; `name` is the TARGET. The rebind flag distinguishes:
    #   * rebind=True  + source != target → Save-As / Duplicate: COPY chat.jsonl, new persist path
    #   * rebind=False + source != target → Save-a-Copy / create_scenario: COPY
    #   * source == target OR source is None → no lineage transition needed
    # Best-effort: chat-history lineage must not fail the project save itself,
    # so `handle_save_lineage` swallows OSErrors internally.
    if loaded is not None and loaded != name:
        # Resolve the SOURCE directory ONCE, for both sidecars. It used to be
        # resolved for `uploads/` only, a few lines down, while the chat half
        # resolved by name inside `chat_service` — and the flat
        # `PROJECTS_DIR / name` shape that resolution uses is not where a
        # project lives under tenancy, so Save-As and Save-a-Copy carried no
        # conversation at all there. One resolution, used by both, is also the
        # only way the two cannot drift apart again.
        try:
            src_dir = _save_source_dir(loaded, db, user, project_uuid=source_uuid)
        except HTTPException:
            src_dir = None  # not accessible; the save itself is already on disk
        if src_dir is None:  # or the source project no longer exists
            return (
                f"“{name}” was saved, but without the chat, uploads, layout, reports, studies "
                "and run history, because the project it was saved from is no longer available "
                "to you."
            )

        try:
            from services import chat_service
            mode = (
                chat_service.SAVE_LINEAGE_REBIND
                if rebind
                else chat_service.SAVE_LINEAGE_COPY
            )
            # Pass `loaded` (the PRE-rebind project name) explicitly. By the
            # time this hook fires, `ctx.loaded_project` has already been
            # re-bound to `name` at line 1043 above — without the explicit
            # source, the lineage helper would resolve src == dst and the
            # copy would be a no-op (Phase 4 walkthrough bug).
            chat_service.handle_save_lineage(
                ctx, target_name=name, mode=mode, source_name=loaded,
                source_dir=src_dir, target_dir=dest, replace=force,
            )
        except Exception:  # noqa: BLE001 — never abort save on lineage failure
            pass

        # Chatbot uploads (Phase A) — uploads/ travels alongside the project
        # bundle on cross-project save transitions. Unlike chat.jsonl this is
        # ALWAYS a COPY (uploads are reference materials the user may want
        # available in both projects, not a per-conversation thread). Same
        # best-effort guard — a copy failure must not abort the user's save.
        try:
            # Destination is the already-resolved `dest` (the org-scoped
            # storage dir in auth mode, or the flat PROJECTS_DIR/name in legacy
            # mode); `src_dir` was resolved the same way above, and is shared
            # with the chat half so the two sidecars cannot disagree about
            # where the source project is.
            _copy_bundle_dirs(src_dir, dest, op=PC.SAVE_AS)
            _copy_history_dirs(src_dir, dest)
        except report_store.ReportBusy:
            raise  # never a silent skip (07e); `_save_context` holds the locks
        except Exception:  # noqa: BLE001 — best-effort, never abort save
            logger.exception("save: _copy_bundle_dirs(%s → %s) failed", loaded, name)

        # The bundle-file sidecars the save itself does not write. Copy-and-
        # replace, one file at a time, each best-effort: a failure on one
        # must not stop the rest (a missing layout is a nuisance; a missing
        # worksheet is lost user work).
        for fname in _BUNDLE_FILES:
            if fname in _SAVE_WRITTEN_FILES:
                continue
            src_file = src_dir / fname
            if not src_file.is_file():
                continue
            try:
                shutil.copy2(src_file, dest / fname)
            except OSError:
                logger.exception("save: sidecar copy %s (%s → %s) failed", fname, loaded, name)
    return None


def _carry_grid_study(*, loaded: str | None, name: str, dest: pathlib.Path, db=None, user=None,
                      source_uuid: str | None = None, replaces: bool = False) -> str | None:
    """Make the saved project's grid study (`campus_electrical/`) the one of the project the save started from:
    copied as one set (`services.campus_copy`). When that project is no longer available, or `replaces` says that a
    network of no project was saved over this one, the study of the replaced project is taken out. Returns a
    sentence for the user when that failed, else None; the network is on disk before this runs."""
    from services.campus_copy import (
        NOT_REMOVED,
        GridStudyNotCopied,
        clear_grid_study,
        copy_grid_study,
    )

    src_dir = source = None
    if loaded is not None and loaded != name:
        try:
            src_dir = _save_source_dir(loaded, db, user, project_uuid=source_uuid)
            if db is not None and user is not None:
                from services import project_registry

                source = (_source_project(source_uuid, db, user) if source_uuid
                          else project_registry.find_project(db, user, loaded))
        except HTTPException:
            src_dir = None  # not accessible; `_carry_sidecars_on_move` tells the user
    elif not replaces:
        return None
    try:
        if src_dir is None:
            clear_grid_study(dest, op=PC.SAVE_AS)
        else:
            copy_grid_study(src_dir, dest, op=PC.SAVE_AS, source=source)
    except GridStudyNotCopied as exc:
        return NOT_REMOVED if src_dir is None else str(exc)
    return None


def _saves_its_own_directory(bound_dir, loaded: str | None, name: str,
                             dest: pathlib.Path) -> bool:
    """
    True when a save writes a network back into the directory it was bound
    to before the save: the context's storage directory is ``dest``, or (a
    legacy name-only binding with no directory) its project name is
    ``name``. A first save of an unbound network and a save of another
    project's network over ``dest`` are not.
    """
    if bound_dir:
        try:
            return pathlib.Path(bound_dir).resolve() == pathlib.Path(dest).resolve()
        except OSError:
            return False
    return loaded is not None and loaded == name


#: The metadata key that says a project was made after REAL-RATE-1. A template project
#: without it is from before, sized at the nominal rate; only creation writes it.
REAL_RATE_KEY = "real_rate"


def _real_rate_birth_mark(cfg) -> dict:
    """The mark a new template project starts with: only beside the template's own inflation."""
    from services.solver.periodized_costs import rates_in_force

    return {REAL_RATE_KEY: {"born": True}} if rates_in_force(cfg).inflation else {}


def _carried_settings(existing_meta: dict, bound_dir, loaded: str | None, name: str,
                      dest: pathlib.Path) -> dict:
    """
    The `settings`, `template_id` and `real_rate` entries a save writes into
    ``dest``'s metadata.json.

    A save of a directory's own network keeps that directory's table. A save
    of another bound project's network (Save-As, Save-a-Copy, a forced Save-As
    over a third project) takes the SOURCE's table, as its layout and sidecars
    travel (`_carry_sidecars_on_move`): reading the destination's instead
    dropped the choice on a copy to a new name and kept the overwritten
    project's on a forced one. A network bound to no directory (new, or never
    saved) has no table, so it writes none (the defaults) and never inherits
    the destination's leftovers. Returns ``{}`` when there is no table to write.
    """
    source_meta = _carry_source_meta(existing_meta, bound_dir, loaded, name, dest)
    table = source_meta.get("settings")
    out = {"settings": table} if isinstance(table, dict) else {}
    if isinstance(source_meta.get("template_id"), str):
        out["template_id"] = source_meta["template_id"]
    if REAL_RATE_KEY in source_meta:
        out[REAL_RATE_KEY] = source_meta[REAL_RATE_KEY]
    return out


def _carry_source_meta(existing_meta: dict, bound_dir, loaded: str | None, name: str,
                       dest: pathlib.Path) -> dict:
    """The metadata a save carries per-project keys from (`_carried_settings`)."""
    if _saves_its_own_directory(bound_dir, loaded, name, dest):
        return existing_meta
    if bound_dir:
        return _read_meta(pathlib.Path(bound_dir))
    return {}


def _carried_weather(existing_meta: dict, bound_dir, loaded: str | None, name: str,
                     dest: pathlib.Path) -> dict:
    """The weather choice and the cutout record a save writes into ``dest``'s
    metadata.json, from the same source as `_carried_settings` (project-io 03,
    GK B3): they belong to the network's series, so they travel with it."""
    from services.profile_gen import weather_prefs

    source_meta = _carry_source_meta(existing_meta, bound_dir, loaded, name, dest)
    keys = (weather_prefs.META_KEY, weather_prefs.CUTOUTS_KEY)
    return {k: source_meta[k] for k in keys if k in source_meta}


def _carried_study_chain(existing_meta: dict, bound_dir, loaded: str | None, name: str,
                         dest: pathlib.Path) -> dict:
    """The DC study chain's stage records (DC chain 01) a save writes into
    ``dest``'s metadata.json, from the same source as `_carried_settings`:
    the records describe the network's study, so they travel with it. Their
    writer is `services.study_chain.record_stage`; a save never drops them."""
    from services import study_chain

    source_meta = _carry_source_meta(existing_meta, bound_dir, loaded, name, dest)
    key = study_chain.META_KEY
    return {key: source_meta[key]} if key in source_meta else {}


# What `results_state.pkl` holds, in the words of the question before it is removed.
# A key without a word is counted under "other result tables".
_STORED_RESULT_WORDS = {
    "last_lost_load": "lost load",
    "adequacy_report": "adequacy",
    "last_reserve_margin": "reserve margin",
    "last_solve_settings": "solve settings",
    "ac_pf_results": "AC power flow",
    "investment_case_report": "investment case",
    "business_case_report": "business case",
    "eh_study_record": "finished study",
}


def _results_to_save(ctx) -> dict:
    """What a save of ``ctx`` puts into ``results_state.pkl``."""
    # P33b D-1: the finished EH study record's mirror, derived from the LIVE
    # record (never from the always-None mirror key), compared against the
    # `network_revision` written to metadata.json when it is restored.
    from services.study_state import finished_study_record
    state = {k: ctx.solver_state.get(k) for k in _RESULTS_STATE_KEYS}
    state["eh_study_record"] = finished_study_record(ctx.solver_state.get("eh_study"))
    return state


def _results_a_save_drops(ctx, dest: pathlib.Path) -> list[str]:
    """The kinds of result tables stored in ``dest`` that a save of ``ctx`` would
    remove without putting any in their place."""
    if not (dest / "results_state.pkl").exists():
        return []
    if any(v is not None for v in _results_to_save(ctx).values()):
        return []
    kept = [k for k, v in _saved_results_state(dest).items() if v is not None]
    if not kept:  # a file that cannot be read may still hold some
        return ["stored results"]
    words = [w for k, w in _STORED_RESULT_WORDS.items() if k in kept]
    return words + ["other result tables"] * bool(set(kept) - set(_STORED_RESULT_WORDS))


def results_a_save_drops(name: str, *, db: DBSession, user: User) -> list[str]:
    """`_results_a_save_drops` for the open network saved as ``name``, for the
    assistant's confirmation card. Empty for a project the user may not open."""
    from services import project_acl, project_registry

    project = project_registry.find_project(db, user, name)
    if project is None or not project_acl.can_access_project(db, user, project):
        return []
    ctx = PyPSAService.get_active_context()
    if ctx.loaded_project == project.name:
        return []
    return _results_a_save_drops(ctx, project_registry.project_dir(project))


def _refuse_dropping_stored_results(ctx, name: str, dest: pathlib.Path) -> None:
    """409 `stored_results_replaced` when this save would remove the result tables
    stored with ``name`` and has none to put in their place."""
    words = _results_a_save_drops(ctx, dest)
    if not words:
        return
    named = "" if words == ["stored results"] else f": {', '.join(words)}"
    raise HTTPException(409, {
        "error_kind": "stored_results_replaced",
        "message": f"Project “{name}” has stored results that the open network does not have{named}. "
                   "Saving under this name removes them. "
                   "To keep them, save under another name.",
        "results": words,
    })


def _check_save_allowed(
    ctx,
    name: str,
    *,
    loaded: str | None,
    expect: str | None,
    force: bool,
    rebind: bool,
    nc_path: pathlib.Path,
    dest: pathlib.Path,
    replace_results: bool = False,
):
    """
    Refuse a save that would destroy data. Returns the network to write.

    Four guards, in this order, and the order is the point — `ctx.network` is
    read BETWEEN the second and third exactly as it was inline, so no guard sees
    a network it did not see before.

    1. **identity** — `expect` asserts which project the caller believes is
       active. A mismatch means the network was swapped out from under it and
       saving would write the wrong one.
    2. **cross-project claim** (v6 F1) — the network is bound to A, the caller
       saves to B, and B already has a network on disk. Overwriting silently was
       the footgun: no UI signal that B had just been destroyed. `rebind`
       (Save-As) or `force` is the opt-in.
    3. **empty network** — never overwrite a project that had buses with a blank
       one. This is what stops autosave wiping a project after a server restart,
       when the browser still holds `currentProject` but the backend is empty.
    4. **stored results**: the network is not the one this project has open (an
       import unbinds it, and the undo of the import does not bind it again) and
       carries no results, while the project has some stored. `replace_results`
       is the user's yes to this one question; `force` covers it too.

    MUST be called INSIDE `ctx.mutation_lock`, after `loaded` has been read
    there. Both halves are a TOCTOU requirement, not a style: reading the
    binding outside the lock observes a torn value, and raising outside it lets
    another tab swap the binding between the check and the write.

    That invariant used to be asserted by reading this file's TEXT and comparing
    line numbers (`test_save_guard_source_placement_invariant`), which could not
    survive this extraction — and, because it matched the first occurrence of
    each anchor ANYWHERE in the file, would have kept passing while comparing
    lines in unrelated functions. It is now asserted by observation in
    `tests/test_save_guards_seam.py`: the lock's `__exit__` must receive the
    HTTPException, which is direct proof the raise happened inside it.
    """
    if expect is not None and loaded is not None and expect != loaded:
        raise HTTPException(
            409,
            f"Backend network is bound to project '{loaded}', not "
            f"'{expect}'. It was loaded/swapped out from under this client "
            f"(another tab, an external client, or a load that bypassed "
            f"this save's caller). Refusing to overwrite '{name}' with the "
            f"wrong network. Reload '{expect}' to resync, then retry.",
        )
    # Cross-project name-claim guard (chatbot integration v6 F1).
    # Refuses POST /projects/B while the active network is bound to a
    # DIFFERENT project (loaded != name) and B already has a network on
    # disk — the legacy code silently overwrote B's data with A's network
    # and left the binding on A (Save-a-Copy / create_scenario semantics).
    # For the chat agent (and any external client) this is the cross-project
    # overwrite footgun: there is no UI signal that B was just nuked. The
    # caller must explicitly opt in: ?rebind=true (Save-As — claim B as the
    # new binding, accepts overwrite as part of the claim) or ?force=true
    # (acknowledged overwrite). Same-project re-save (loaded == name) and
    # first-save of an UNBOUND network (loaded is None — the existing
    # bind/claim at the end of this lock block handles it) both fall through
    # so autosave + first-save flows are unchanged.
    #
    # Gate on `nc_path.exists()` (not `dest.exists()`): `_safe_project_dir`
    # above already `mkdir(exist_ok=True)`s the directory, so `dest.exists()`
    # is always True at this point. `nc_path.exists()` is the standard
    # "project has a network on disk" signal (matches the empty-network
    # safety check below).
    #
    # PLACEMENT INVARIANT (v6 F1 line-anchored): this guard MUST sit INSIDE
    # the `with ctx.mutation_lock:` block opened above, AFTER the
    # `loaded = ctx.loaded_project` read above. Outside the lock would risk
    # a TOCTOU race where `loaded` reads stale before another tab's load
    # swaps the binding; reading `loaded` outside the lock would observe
    # a torn value. Phase 0 QA Gate B asserts the literal line ordering.
    if (
        nc_path.exists()
        and not force
        and not rebind
        and loaded is not None
        and loaded != name
    ):
        raise HTTPException(
            409,
            f"Project '{name}' already exists on disk and the in-memory "
            f"network is bound to a DIFFERENT project ('{loaded}'). "
            f"Refusing to overwrite '{name}' with '{loaded}'s network. "
            f"Use ?rebind=true (Save-As) to claim '{name}' as the new "
            f"binding, or ?force=true to acknowledge the overwrite. "
            f"Without one of these, you would silently destroy "
            f"'{name}' while leaving the active project on '{loaded}'.",
        )
    n = ctx.network

    # Safety: never silently overwrite a project that had data with an
    # empty network. Guards autosave after a server restart, when the
    # in-memory network is blank but currentProject is still set in the
    # browser's localStorage. ?force=true bypasses (the "New Project"
    # overwrite flow).
    if not force and nc_path.exists() and n.buses.empty:
        existing_meta = _read_meta(dest)
        if existing_meta.get("bus_count", 0) > 0:
            raise HTTPException(
                409,
                f"Refusing to overwrite project '{name}' "
                f"({existing_meta['bus_count']} buses) with an empty network. "
                "Load the project first or reset it explicitly.",
            )
    if not force and not replace_results and loaded != name:
        _refuse_dropping_stored_results(ctx, name, dest)
    return n




@contextlib.contextmanager
def _meta_locked_or_409(project_dir, message: str | None = None):
    """``project_meta.locked``; a lock still busy past its bound
    (``MetadataBusy``) is HTTP 409 ``project_metadata_busy`` with ``message``.
    Any other TimeoutError, from the block itself, passes on as it is."""
    try:
        with project_meta.locked(project_dir):
            yield
    except project_meta.MetadataBusy as exc:
        raise HTTPException(409, project_meta.busy_detail(message)) from exc


_SAVE_LOCKS: weakref.WeakValueDictionary[str, threading.RLock] = weakref.WeakValueDictionary()
_SAVE_LOCKS_GUARD = threading.Lock()


@contextlib.contextmanager
def _one_save_at_a_time(dest: pathlib.Path, *, timeout: float):
    """One writer of ``dest``'s network and results files in this process. Take it
    after `ctx.mutation_lock`; nothing takes that lock while holding this one. An
    entry goes with its last holder. Still busy after ``timeout`` → 409, nothing written;
    -1 waits until it is free: an evicted network or a finished solve has no second try."""
    with _SAVE_LOCKS_GUARD:
        lock = _SAVE_LOCKS.setdefault(str(dest.resolve()), threading.RLock())
    if not lock.acquire(timeout=timeout):
        raise HTTPException(409, project_meta.busy_detail(
            "Another save of this project is still running; nothing was saved. Retry in a moment."))
    try:
        yield
    finally:
        lock.release()


def _save_context(ctx, name: str, *args, **kwargs):
    """
    `_write_context` (the save itself; its docstring is the contract), with
    the report locks a Save-As / Save-a-Copy needs (study harness 07e).

    A save whose target differs from the context's binding copies the
    source's `reports/` over the target's. It takes the report locks of both
    before anything is written, after `ctx.mutation_lock` (the order
    `_reports_copy_guard` documents) and keeps that lock for the whole save,
    so the binding it read is the one the save copies from. Busy → 409
    `report_busy` and nothing is written. A save to the bound project copies
    no reports and takes neither here.
    """
    with contextlib.ExitStack() as held:
        held.enter_context(ctx.mutation_lock)
        loaded = ctx.loaded_project
        if loaded is None or loaded == name:
            held.close()
        else:
            storage_dir = kwargs.get("storage_dir")
            held.enter_context(_reports_copy_guard(
                _save_source_dir(loaded, kwargs.get("db"), kwargs.get("user"),
                                 project_uuid=ctx.project_uuid),
                storage_dir if storage_dir is not None else _safe_project_dir(name),
            ))
        return _write_context(ctx, name, *args, **kwargs)


def _write_context(
    ctx,
    name: str,
    objective: float | None = None,
    force: bool = False,
    expect: str | None = None,
    rebind: bool = False,
    replace_results: bool = False,
    *,
    parent_project_override: str | None = None,
    scenario_description_override: str | None = None,
    apply_overrides: bool = False,
    persist_user_ts: bool = True,
    storage_dir: pathlib.Path | None = None,
    db: DBSession | None = None,
    user: User | None = None,
    project_row=None,
    solver_config_override=None,
    save_wait: float = -1,
):
    """
    Persist `ctx`'s in-memory network to ``projects/<name>/``.

    Behaviour-preserving extraction of the former `save_project` body,
    parameterised on a ProjectContext so the same logic serves both the
    foreground (active ctx, via the `save_project` wrapper) and a background
    solve's own ctx (B4.3 dispatcher). Every per-project handle is read from
    `ctx`: the in-flight gate (`_solver_in_flight_ctx(ctx)`), the mutation lock
    (`ctx.mutation_lock`), the network (`ctx.network`), the on-disk binding
    (`ctx.loaded_project`), and the solver-state reads (`ctx.solver_state`). The
    netCDF I/O lock stays GLOBAL (`PyPSAService.get_netcdf_io_lock()` — it guards
    process-global HDF5, not per-project state). Undo-clear is NOT here (it is
    active-scoped; the wrapper owns it).

    Identity guard (``expect``): a caller that is saving what it believes is
    the *active* project (autosave, explicit Ctrl+S) passes ``expect=<that
    project>``. If the backend's in-memory network is actually bound to a
    DIFFERENT project (it was swapped by a load in another browser tab, an
    external client, or any flow the caller didn't account for), the save is
    refused with 409 rather than serialising the wrong network under ``name``
    — the cross-project overwrite that destroyed a project on 2026-05-28.
    The check reads the binding under ``get_lock()``, atomically with respect
    to the network swap that loads perform. Callers that intentionally write
    under a different name (Save a Copy, first save of a new project,
    ``create_scenario``) simply omit ``expect``.

    Rebind (``rebind``): set True when this save should make ``name`` the
    backend's loaded project going forward — i.e. the caller will treat
    ``name`` as the active project after the save (Save-As to a new name,
    cloning a project, first save of a new network). The in-memory network has
    just been written to ``name``'s folder, so binding to ``name`` is always
    consistent with disk. Save-a-Copy leaves ``rebind`` False so the live
    network stays bound to the ORIGINAL project (the only valid autosave
    target); without this the post-Save-As autosave/Ctrl+S would 409 forever
    against the stale old binding until the user reloaded.

    Stored results (``replace_results``): the caller has asked the user and may
    remove the result tables stored under ``name`` (`stored_results_replaced`).

    Scenario-tree fields: when ``apply_overrides=True`` the two `*_override`
    kwargs replace the values that would otherwise round-trip from existing
    metadata. This collapses the previous two-write pattern in
    ``create_scenario`` (save then patch) into a single atomic metadata
    write — closing the brief inconsistency window when a concurrent
    GET /api/projects would observe a project with no parent_project set.
    """
    # Refuse to serialise while a solver worker is still alive — even after
    # /abort has flipped status to "aborted", HiGHS/Gurobi can stay in
    # native code for several seconds, during which PyPSA's `n.add()` calls
    # (vintage expansion, slack generators) are racing with our
    # `n.export_to_netcdf()`. The resulting netcdf is at best inconsistent
    # ("unable to infer dtype on variable 'X'"), at worst corrupted on the
    # next reload. Surfacing a clean 409 here is much friendlier than
    # letting the export fail with an opaque HDF5 error.
    from routers.simulation import _solver_in_flight_ctx
    if _solver_in_flight_ctx(ctx):
        # Structured detail so the chat agent surfaces a typed error frame
        # consistent with activate_project (Phase 4 QA: error-handling-matrix).
        raise HTTPException(
            status_code=409,
            detail={
                "error_kind": "solver_in_flight",
                "message": (
                    "Cannot save while a solver worker is still active — "
                    "the in-memory network carries transient LP transforms "
                    "(vintage rows, slack generators, dispatch fix) that "
                    "would be serialised into the project on disk. Wait for "
                    "the solver to finish its current LP iteration (the "
                    "lock-status indicator in the header polls every 0.5 s) "
                    "and retry."
                ),
            },
        )
    _refuse_save_during_study(ctx)

    # `storage_dir` (auth mode) is a pre-resolved org-scoped path; legacy mode
    # falls back to the flat `PROJECTS_DIR / name`.
    dest = storage_dir if storage_dir is not None else _safe_project_dir(name)
    dest.mkdir(parents=True, exist_ok=True)
    nc_path = dest / "network.nc"
    from routers.network import (
        _backup_network_ts_to_user_ts,
        _reapply_user_ts_to_network,
        _serialize_user_ts,
    )

    # Identity guard + atomic export. The identity check, the network capture,
    # the empty-network safety check, the time-series reapply, the netcdf
    # export, and the first-save claim ALL run under ONE `get_lock()`
    # acquisition. This guarantees the bytes written under `name` are the very
    # network whose identity the guard approved: a concurrent load swaps the
    # network AND re-binds `_loaded_project` under the same lock, so it cannot
    # interleave between the guard passing and the export — closing the
    # cross-project overwrite race (2026-05-28 incident) even against a second
    # client/tab. The netcdf I/O lock nests INSIDE (pypsa_lock OUTER,
    # netcdf_io_lock INNER — the documented order) to keep the HDF5 write
    # serialised against concurrent compare-state / results-summary reads.
    # `_one_save_at_a_time`: another context can save the same project. Its network
    # and results files must not mix with these, nor come between the guard and them.
    with ctx.mutation_lock, _one_save_at_a_time(dest, timeout=save_wait):
        # Fix review, F2: re-checked INSIDE the lock the export holds. The
        # gate above is the cheap early refusal; `_publish_study` takes this
        # same lock to publish, so a study that was not live here cannot
        # become live until the export below has finished.
        _refuse_save_during_study(ctx)
        # `expect` lets a caller assert which project it believes is active
        # (autosave, explicit Ctrl+S). Refuse only when it asserted an identity
        # AND the backend is bound to a genuinely DIFFERENT project. `loaded is
        # None` (fresh / unbound network) falls through — the claim at the end
        # of this block establishes the binding.
        loaded = ctx.loaded_project
        # Which DIRECTORY the network belongs to, read with `loaded` and
        # before the claim below can rebind it: decides whether this save
        # writes a project's own network back (its study-fork ownership
        # round-trips) or another network over it (it does not).
        bound_dir = getattr(ctx, "storage_dir", None)
        source_uuid = getattr(ctx, "project_uuid", None)
        n = _check_save_allowed(
            ctx, name,
            loaded=loaded, expect=expect, force=force, rebind=rebind,
            nc_path=nc_path, dest=dest, replace_results=replace_results,
        )

        # Ensure time series round-trip correctly:
        # 1. Backup any imported-network ts into the store (skips all-NaN/existing)
        # 2. Reapply the store so the .nc captures current profiles
        # 3. THEN export — the .nc now contains correct data
        #
        # `store=ctx.user_ts` names the store EXPLICITLY, and it is `ctx`'s own —
        # the project being saved. Both helpers pair a network with a store, and
        # feeding them a network from one project and a store from another is what
        # (1) ingested this project's `_t` profiles into someone else's store and
        # (2) overwrote this network's baked profiles with someone else's uploads.
        # Passing the pair removes the mismatch instead of gating around it: for a
        # foreground save `ctx.user_ts` IS what the bare `_user_ts` view resolves
        # to, so this is the same call it always made, and for a background ctx it
        # is now the right store rather than a reason to skip.
        #
        # `persist_user_ts` is therefore no longer what PREVENTS a cross-project
        # clobber — it is now only a caller's choice about whether this save
        # rewrites `user_ts.json` at all. The unattended callers (shutdown
        # flush, resident-cap eviction, solve queue) answer it with
        # `project_context.may_rewrite_user_ts`.
        if persist_user_ts:
            _backup_network_ts_to_user_ts(n, store=ctx.user_ts)
            _reapply_user_ts_to_network(n, store=ctx.user_ts)

        # Persist solve-time _state fields that n.export_to_netcdf doesn't
        # capture. Without these, after reload:
        #   • `?source=lopf` falls back to the live network — which is the
        #     AC-PF state when both stages ran (Stage 2 mutates lines_t.p0
        #     / buses_t.v_mag_pu in-place), corrupting the LP/PF toggle.
        #   • `last_lost_load` (VOLL slack dispatch, captured before the
        #     slack generators are removed) is gone forever — the Lost Load
        #     panel reports "no data" even though the original solve shed load.
        #   • AC PF convergence list, slack-bus pick, and stripped-VOLL list
        #     reset — the LoadFlow tab's per-snapshot badges go blank.
        # Pickle is lossless for pandas DataFrames (preserves MultiIndex,
        # dtypes, _t-schema). The DataFrame dicts here are bounded by the
        # number of snapshots × component count, same order of magnitude as
        # the .nc itself, so disk overhead is acceptable.
        results_state = _results_to_save(ctx)
        results_path = dest / "results_state.pkl"

        def _write_network() -> None:
            # Atomic replace so a crash mid-save leaves the previous file intact.
            with PyPSAService.get_netcdf_io_lock():
                _atomic_write_with(
                    nc_path,
                    lambda p: PyPSAService.export_network_to_netcdf(n, p))

        def _write_results(p: pathlib.Path) -> None:
            # The network goes in once the results are safely beside it: a write
            # that fails leaves the earlier network with its earlier results.
            p.write_bytes(payload)
            _write_network()

        if any(v is not None for v in results_state.values()):
            # Versioned envelope so a future shape change can be detected on load
            # (see `_unwrap_results_state`). Legacy bare-dict bundles still load.
            payload = pickle.dumps({
                "__schema__": _RESULTS_STATE_SCHEMA, "data": results_state,
                old_study_costs.BASIS_KEY: old_study_costs.BASIS})
            _atomic_write_with(results_path, _write_results)
        else:
            _write_network()
            # A run that produced no result-side data (e.g. a fresh import
            # before any solve, or a save after Reset) shouldn't leave a stale
            # pickle around to confuse the next load.
            try:
                results_path.unlink(missing_ok=True)
            except OSError:
                pass

        # Bind/claim — atomic with the export, keyed off the binding read at the
        # top of THIS lock block (it can't have changed; we hold the lock
        # throughout). Two cases bind the network to `name`:
        #   • `loaded is None` — first-save CLAIM of a fresh/unbound network.
        #   • `rebind` — the caller is making `name` the active project under a
        #     possibly-different prior binding (Save-As, clone). We just wrote
        #     the in-memory network to `name`'s folder, so binding to `name` is
        #     consistent with disk.
        # A save under `name` while ALREADY bound elsewhere WITHOUT rebind
        # (Save a Copy, create_scenario writing the base network under a new
        # scenario name) leaves the binding untouched — the live network still
        # belongs to its original project, the only valid autosave target.
        if loaded is None or rebind:
            if project_row is not None:
                # Bind the full tenant identity, not just the name. The resident
                # registry is keyed `org:uuid`; a name-only bind would leave the
                # ctx keyed by its display name and reintroduce the cross-org
                # collision Step 0a removes.
                from services import project_registry as _registry
                _registry.bind_context(ctx, project_row)
                # The context's identity just changed, so its registry slot must
                # too — a first save promotes a session's `scratch:` draft into a
                # real project, and anything looking it up by `org:uuid` would
                # otherwise miss it and hydrate a duplicate from disk.
                PyPSAService.rekey_context(ctx)
            else:
                ctx.loaded_project = name
            try:
                n.name = name
            except Exception:
                pass

    # Save solver config if present.
    #
    # `solver_config_override` is the config that ACTUALLY produced this save,
    # passed by the solve queue. A queued job deliberately solves with the
    # config snapshotted at enqueue rather than whatever the context holds now
    # (see the comment at the head of `services/solve_queue.py`: a
    # `PUT /solver_config` after enqueue used to change the solve silently) —
    # but this write used the CONTEXT's config regardless, so `network.nc` held
    # one solve and the `solver_config.json` beside it described another. The
    # original defect was not closed, it moved from the solve to the record of
    # the solve.
    #
    # An override rather than writing the snapshot back into the live context:
    # the user may have edited their config after enqueueing, and that edit is
    # theirs to keep. Only the FILE has to match the solve.
    # SCU06B-PIN-1: the config and the pending market-pack pin are read together,
    # under the solver lock, so the pin written is the one this config carries.
    with ctx.solver_state_lock:
        cfg = solver_config_override if solver_config_override is not None else (
            ctx.solver_state.get("solver_config")
        )
        pending_pin = (ctx.solver_state.get("pending_market_pack")
                       if solver_config_override is None else None)
    if cfg is not None:
        _atomic_write_text(dest / "solver_config.json", json.dumps(asdict(cfg), indent=2))
        # Pin the Library versions the config references (WP1.1c).
        from services.library import bundle_pins
        bundle_pins.write_pins(dest, bundle_pins.collect_pins(asdict(cfg)))
        # ...and keep a copy of each pinned payload in `library/` (project-io 03).
        _write_library_copies(
            db,
            project_row.org_id
            if project_row is not None
            else getattr(ctx, "org_id", None),
            dest,
        )

    # The network the last solve solved, so the run still serves its own figures after an edit
    # (provenance-graph 14); no copy held removes an earlier save's file.
    from services import solve_snapshot
    with PyPSAService.get_netcdf_io_lock():
        solve_snapshot.save(ctx, dest, lambda path, snap: _atomic_write_with(
            path, lambda p: PyPSAService.export_network_to_netcdf(snap, p)))

    # Save all time series (user-uploaded + captured from network) alongside the
    # network, reading THIS ctx's own store — never "whatever is active on the
    # calling thread", which is how a background save used to be able to write
    # the foreground's profiles into another project's `user_ts.json`.
    #
    # Still gated on `persist_user_ts`, but the gate now means only "does this
    # caller want `user_ts.json` rewritten"; it is no longer the thing that keeps
    # one project's profiles out of another's directory (`store=` is). See the
    # note beside the backup/reapply pair above.
    # `user_ts_data` is read below by the metadata build (`user_ts_count`,
    # `ts_columns_saved`) REGARDLESS of persist_user_ts, so it must always be
    # bound — default to {} (a skipped save reports 0 ts columns, correct).
    user_ts_data: dict = {}
    if persist_user_ts:
        user_ts_data = _serialize_user_ts(store=ctx.user_ts)
        user_ts_path = dest / "user_ts.json"
        if user_ts_data:
            _atomic_write_text(user_ts_path, json.dumps(user_ts_data, indent=2))
        elif user_ts_path.exists():
            user_ts_path.unlink()
        ctx.user_ts_unreadable = False

    # Cache metadata. The netcdf export already captures every PyPSA `*_t`
    # result table (generators_t.p, lines_t.p0, buses_t.marginal_price, etc.) —
    # so reloading the project surfaces a previous solve's results without
    # re-running. We persist the matching simulation `_state` fields here so
    # the header status indicator + SnapshotPicker can hydrate to "completed"
    # on load instead of showing Idle while the Results panel quietly shows
    # numbers. Objective falls back to _state when the caller didn't pass one.
    obj = objective
    if obj is None:
        obj = ctx.solver_state.get("objective")
    has_dispatch = network_has_dispatch(n)
    # Preserve scenario-tree fields written at creation time. Save() runs on
    # every autosave + every explicit Ctrl+S; without this round-trip, the
    # first save after creating a scenario would clobber `parent_project` and
    # detach the child from its tree. Both fields are write-once via the
    # POST /scenarios endpoint and never set by any other code path.
    #
    # Lock the read-modify-write block: two saves racing here could see
    # the same `existing_meta` and overwrite each other's parent_project
    # (e.g. autosave fires while POST /scenarios is patching the field).
    # The PyPSA lock is the canonical mutex for any state coupled to the
    # in-memory network — save_project is one of the few mutating endpoints
    # that wasn't yet acquiring it. `last_saved` (`created_at`) carries the
    # original creation timestamp forward; only mtime conveys "last saved".
    # The metadata file lock (`project_meta.locked`) is the one every
    # read-modify-write of metadata.json holds, so a key another writer sets
    # mid-save (a study-chain record) is read here and carried.
    with ctx.mutation_lock, _meta_locked_or_409(dest, project_meta.SAVE_BUSY_MESSAGE):
        existing_meta = _read_meta(dest)
        # Detect the silent-detachment hazard: a re-save of a project whose
        # network.nc exists but whose metadata.json is missing or corrupted
        # (`_read_meta` returned {}). We can't recover the old parent_project
        # from anywhere — but writing `parent_project=None` here would
        # permanently detach a scenario from its tree. We can't prevent the
        # loss, but we make it LOUD instead of silent so the user can
        # re-link the scenario via the Scenarios panel.
        if (
            not apply_overrides
            and not existing_meta
            and nc_path.exists()
            and not n.buses.empty
        ):
            change_log_service.log(
                "warn", "Project", name,
                f"metadata.json for '{name}' was missing or corrupted on save — "
                f"if this project was a scenario, its parent link was lost and "
                f"must be re-created from the Scenarios panel.",
            )
        # Scenario-tree fields: caller can override via `apply_overrides=True`,
        # otherwise they round-trip from existing metadata (the autosave path).
        # The override path lets `create_scenario` set parent_project in the
        # same atomic write as the rest of the metadata — no half-state where
        # a GET /api/projects would see the new project as a root.
        #
        # The round-trip branch reads through `_scenario_fields_from_meta`, so
        # a bundle still carrying the retired `[type]` prefix inline is written
        # back SPLIT — the on-disk metadata migrates itself on the next save,
        # matching what migration 0004 did to the DB rows.
        if apply_overrides:
            new_parent = parent_project_override
            legacy_type, stripped = _split_legacy_tag(scenario_description_override)
            new_desc = stripped
            new_type = legacy_type
        else:
            new_parent = existing_meta.get("parent_project")
            scen_fields = _scenario_fields_from_meta(existing_meta)
            new_desc = scen_fields["scenario_description"]
            new_type = scen_fields["scenario_type"]
        _write_meta(dest, {
            "created_at": existing_meta.get(
                "created_at", datetime.now(tz=timezone.utc).isoformat()
            ),
            "last_saved": datetime.now(tz=timezone.utc).isoformat(),
            "bus_count": len(n.buses),
            "snapshot_count": len(n.snapshots),
            "objective": obj,
            # Result-state fields — written when an actual solve is in memory so
            # the load path can restore the lifecycle indicators consistently.
            "has_results": bool(has_dispatch),
            "condition":   ctx.solver_state.get("condition") if has_dispatch else None,
            "solve_time":  ctx.solver_state.get("solve_time") if has_dispatch else None,
            "user_ts_count": len(user_ts_data),
            # P33b: the edit counter the saved EH study record is compared to.
            "network_revision": int(ctx.network_revision or 0),
            # Issue 23: the project list reads this, not the pickle.
            "eh_study_done": (results_state["eh_study_record"] or {}).get("status") == "done",
            # PF-SAVE-1: network.nc holds the LP's tables after a load flow.
            # A live |V| is a flow's left by a save from before it (loaded
            # with no LP record): that file is still disclosed on reload.
            LP_DISPATCH_SAVED: bool(n.buses_t.v_mag_pu.columns.empty),
            "parent_project": new_parent,
            "scenario_description": new_desc,
            "scenario_type": new_type,
            # Decision-study fork ownership (S4, `services/study/forks.py`):
            # round-tripped from THIS directory's metadata, and only when the
            # network being written is this directory's own — a fork's own
            # saves (the queue's post-solve save, the Expert view's Ctrl+S)
            # keep it. A save into another directory never gains it, and a
            # forced Save-As / Save-a-Copy of ANOTHER network over a fork's
            # directory drops it (gate S4 [N], S9): the directory now holds
            # the user's work, which a re-run or the study's delete would
            # otherwise remove as the study's.
            **({k: existing_meta[k] for k in (*_STUDY_FORK_META_KEYS, *_SCENARIO_BUNDLE_META_KEYS)
                if k in existing_meta}
               if _saves_its_own_directory(bound_dir, loaded, name, dest) else {}),
            # Per-project settings (plan M2, AS-AUTONOMY-1) round-trip:
            # `PATCH /{name}/settings` is their only writer, and a save that
            # dropped the key would silently reset the user's choice.
            **_carried_settings(existing_meta, bound_dir, loaded, name, dest),
            **_carried_weather(existing_meta, bound_dir, loaded, name, dest),
            **_carried_study_chain(existing_meta, bound_dir, loaded, name, dest),
        })
    ts_columns_saved = len(user_ts_data) if isinstance(user_ts_data, dict) else 0
    # Flat-count the leaves of the nested {comp: {attr: {col: ...}}} structure.
    if ts_columns_saved and isinstance(user_ts_data, dict):
        ts_columns_saved = sum(
            len(cols) for attrs in user_ts_data.values() if isinstance(attrs, dict)
            for cols in attrs.values() if isinstance(cols, dict)
        )
    change_log_service.log(
        "save", "Project", name,
        f"Saved project '{name}' ({len(n.buses)} buses, {len(n.snapshots)} snapshots, "
        f"{ts_columns_saved} time-series columns)",
    )
    # NB: the undo-stack clear (the old `if clear_undo: undo_service.clear()`)
    # lives in the `save_project` wrapper, not here — it is inherently
    # active-scoped (`undo_service.clear()` targets the active ctx), so a
    # background save must NOT run it (it would wipe the FOREGROUND's undo).

    # A forced save by a network that belonged to no project replaces the one in
    # this folder, chat included. Without `force`, or when the caller says it has
    # this project open (`expect`), it may be the project's own save after a
    # network import or a reset, so its chat stays. A bound network: see below.
    if loaded is None and force and expect != name:
        from services import chat_service

        chat_service.discard_overwritten_chat(ctx, dest)

    side_files_warning = _carry_sidecars_on_move(
        ctx, loaded=loaded, name=name, rebind=rebind,
        dest=dest, db=db, user=user, force=force, source_uuid=source_uuid,
    )
    grid_study_warning = _carry_grid_study(
        loaded=loaded, name=name, dest=dest, db=db, user=user, source_uuid=source_uuid,
        replaces=loaded is None and force and expect != name,  # as the chat above: the replaced project's own
    )

    # SCU06B-PIN-1: the pin goes last, after the config and every other write, so a
    # failed pin write cannot cut the save short. It is written only for the
    # project the pending apply was made in (`bound_dir`, read before any rebind);
    # a pin pending for another folder is dropped. Save a Copy leaves the live
    # session's pin pending for the original; a Save As (rebind) or a save into
    # the pin's own folder clears it. A failed pin write is a warning on a save
    # that otherwise completed: the pin stays pending and the next save retries.
    pin_warning = None
    if pending_pin and cfg is not None:
        from services.commercial import market_packs  # noqa: PLC0415
        if pending_pin["dir"] != str(bound_dir):
            with ctx.solver_state_lock:
                if ctx.solver_state.get("pending_market_pack") is pending_pin:
                    market_packs.clear_pending(ctx.solver_state)
        else:
            try:
                market_packs.flush_pending(pending_pin, dest)
            except OSError as exc:
                pin_warning = f"The market-pack pin could not be written ({exc}); it stays pending."
                logger.warning("market-pack pin not written for %r", name, exc_info=True)
                change_log_service.log("warn", "Project", name, pin_warning)
            else:
                if rebind or pending_pin["dir"] == str(dest):
                    with ctx.solver_state_lock:
                        if ctx.solver_state.get("pending_market_pack") is pending_pin:
                            market_packs.clear_pending(ctx.solver_state)

    return {
        "saved": name,
        "path": str(dest),
        "ts_columns_saved": ts_columns_saved,
        "bus_count": len(n.buses),
        "snapshot_count": len(n.snapshots),
        **({"market_pack_pin_warning": pin_warning} if pin_warning else {}),
        **({"side_files_warning": side_files_warning} if side_files_warning else {}),
        **({"grid_study_warning": grid_study_warning} if grid_study_warning else {}),
    }


def _access_denied(path: pathlib.Path) -> HTTPException:
    """
    Turn an OS-level refusal to read a project file into something actionable.

    macOS privacy (TCC) gates `~/Documents`, `~/Desktop` and `~/Downloads`, and
    the default projects root lives under `~/Documents`. A denial arrives as
    `PermissionError: [Errno 1] Operation not permitted` — EPERM, not the
    EACCES you would get from real filesystem permissions — on a file whose
    mode, owner and ACL are all perfectly normal and which the same user can
    read from a shell. Nothing about it looks like a permissions problem, so
    the raw error reads as a corrupt install.

    It is also PARTIAL, which is what makes it confusing: a file the user once
    picked in an open dialog carries a `com.apple.macl` grant and keeps
    working, so `network.nc` loads and its sidecars next to it do not. And the
    grant is keyed to the app binary, so every rebuild of an ad-hoc-signed
    build can drop it.

    Reported as 503: the request is not malformed and the caller is not
    unauthorised — the server cannot reach the bytes until the user changes a
    setting outside the app.
    """
    if sys.platform == "darwin":
        detail = (
            f"macOS is blocking access to '{path.name}' in {path.parent}. "
            "Grant access in System Settings → Privacy & Security → Files and "
            "Folders → GridSpine (enable 'Documents Folder'), or give it "
            "Full Disk Access, then reopen the project. Note that rebuilding "
            "or replacing the app resets this permission."
        )
    else:
        detail = (
            f"The operating system denied access to '{path.name}' in "
            f"{path.parent}. Check the folder's permissions, then reopen the "
            "project."
        )
    return HTTPException(503, detail)


def _queue_solve_running(registry_id: str | None) -> bool:
    """
    True while the solve queue is RUNNING a job for `registry_id`.

    Read from the job table rather than from the context, because the table is
    authoritative from the instant `_run_job` flips a job to `running` —
    including the few instructions before it has resolved a context at all, or
    marked one `kind="queue"`. That window is precisely when a racing
    registration would strand the solve, so the earlier signal is the useful
    one. Unkeyed (legacy / hand-made) jobs match nothing here: they never
    register a context either, so they cannot be stranded by one.
    """
    if registry_id is None:
        return False
    from services.solve_queue import has_own_lane, solve_queue

    return any(
        j.get("project_key") == registry_id and j.get("status") == "running"
        and not has_own_lane(j.get("kind"))
        for j in solve_queue.list_jobs()
    )


def _queue_solve_conflict(name: str) -> HTTPException:
    """
    The 409 a load must raise while the queue owns the project's context.

    Structured detail in the same shape `activate_project` and `_save_context`
    use, so the chat agent surfaces one typed `solver_in_flight` frame for
    every refusal-during-a-solve and the frontend's `formatApiDetail` prints
    the message.
    """
    return HTTPException(
        status_code=409,
        detail={
            "error_kind": "solver_in_flight",
            "message": (
                f"'{name}' is being solved by the queue right now. Opening it "
                f"would replace the context that solve is writing into, and "
                f"its results would be lost. Wait for the job to finish, or "
                f"abort it, then reopen the project."
            ),
        },
    )


def _tariff_ref_load_issues(cfg, project_name: str | None) -> list[dict]:
    """`[issue]` when the loaded config's inline import tariff no longer hashes
    to its `import_tariff_ref` (`import_tariff_ref_conflict_on_load`), logged;
    `[]` otherwise. Flagged, never repaired (the solve refuses the copy)."""
    from services.commercial.binding import tariff_ref_load_issue

    issue = tariff_ref_load_issue(getattr(cfg, "commercial", None)) if cfg is not None else None
    if issue is None:
        return []
    change_log_service.log("warn", "Project", project_name or "(unsaved)",
                           f"{issue['code']} ({issue['reason']}): {issue['message']}")
    return [issue]


def _write_library_copies(db, org_id, project_dir: pathlib.Path) -> list[str]:
    """`bundle_pins.write_copies`, which never fails the caller: a copy that
    cannot be written now is written by a later save or load, and until then
    the org's Library serves the pin (project-io 03)."""
    if db is None or org_id is None:
        return []
    from uuid import UUID

    from services.library import bundle_pins

    try:
        return bundle_pins.write_copies(db, UUID(str(org_id)), project_dir)
    except Exception:  # noqa: BLE001 - logged; the copies are filled on the next save or load
        logger.exception(
            "project-io 03: Library copies for %s not written", project_dir
        )
        return []


def _migrate_library_copies(db, project, src: pathlib.Path, user) -> list[str]:
    """Fill a project's missing Library copies on load (project-io 03
    migration), only for a caller who may write it now: local mode, or the
    holder of its edit lock (GK B3 L3). A viewer's, or anyone else's, load
    only reads; the org's Library serves the pins as before, and the next
    save fills the copies. Writes nothing but `library/`."""
    if db is None or project is None:
        return []
    if not local_mode.is_local_mode():
        lock = _serialize_project_lock(db, project.id, user)
        if not (lock and lock.get("yours")):
            return []
    return _write_library_copies(db, project.org_id, src)


def _library_pin_issues(db, project, src: pathlib.Path, cfg) -> list[dict]:
    """
    Re-check the project's Library pins (WP1.1c) against ITS org's Library and
    log each issue. Reported, never repaired: the config keeps naming the
    pinned version, and resolution at solve time refuses a mismatch.
    """
    from services.library import bundle_pins

    # The Library tariff ref's inline copy is re-hashed on EVERY load (IC P4
    # WP4.6b): no database needed, so single-user mode checks it too.
    local = _tariff_ref_load_issues(cfg, getattr(project, "name", None))
    if db is None or project is None:
        return local
    issues = local + bundle_pins.check_pins(
        db, project.org_id, src, config=asdict(cfg) if cfg is not None else {})
    for issue in issues[len(local):]:
        change_log_service.log(
            "warn", "Project", project.name,
            f"Library pin {issue['code']} ({issue['reason']}): {issue['message']}",
        )
    return issues


def _hydrate_context_from_disk(ctx, src: pathlib.Path, name: str, *, allow_networkless: bool = False) -> None:
    """
    Populate a (typically OFF-TO-THE-SIDE, background) ProjectContext from the
    on-disk project at ``src`` WITHOUT touching the active pointer or the
    foreground's ``_state``.

    Used by the B4.3 dispatcher when it solves a project that is NOT the
    foreground: it builds a fresh ctx (own network + own mutation_lock + own
    solver_state) and hydrates the disk state into THAT ctx, so the subsequent
    solve + `_save_context(ctx, …)` never reach the active foreground.

    Minimal correct subset for a clean background solve + save:
      * import ``network.nc`` into ``ctx.network`` (under ``ctx.mutation_lock``
        + the GLOBAL netCDF I/O lock — HDF5 is process-global, not per-project);
      * restore solver_config from ``solver_config.json`` (legacy-tolerant via
        ``_solver_config_from_dict``), else a default ``SolverConfig()``;
      * restore the ``results_state.pkl`` side-results into ``ctx.solver_state``;
      * set ``ctx.network.name`` + ``ctx.loaded_project`` to ``name``.

      * restore ``user_ts.json`` into ``ctx.user_ts``.

    That last one used to be the documented exception: the store was a module
    global belonging to the foreground and ``_restore_user_ts`` REPLACES a store
    wholesale, so hydrating a background project's profiles into it would clobber
    the foreground's. The store is per-``ProjectContext`` now and
    ``_restore_user_ts`` takes ``store=``, so it writes only into the context
    being hydrated — which is what this comment used to promise for "a later
    phase".

    It is not cosmetic, because the sidecar can hold MORE than the netcdf does.
    ``network.nc`` carries each ``_t`` table at exactly ``n.snapshots``, while
    ``user_ts.json`` carries the uploaded series at its own length; the two
    diverge the moment snapshots are narrowed, which is exactly what
    ``sample_weeks`` does (upload a year, sample a few representative weeks — the
    store keeps the full year, and ``_annual_hourly_reference`` later reads it).
    With an empty store the next save ran ``_backup_network_ts_to_user_ts``,
    ingested the NARROW ``_t`` columns and serialised them over the wider series
    on disk: opening a project and saving it destroyed data nobody touched.

    RESTORE-OR-CLEAR, mirroring ``load_project``: a project with no sidecar
    leaves the store EMPTY rather than whatever the caller happened to pass in,
    so a hydrated context always describes the project on disk and nothing else.

    Does NOT reapply onto the network. The netcdf is already solve-ready (the
    save path reapplies before exporting), and the reapply would align the
    restored series down to the current snapshots — throwing away the very rows
    this restore exists to preserve. The save path reapplies when it matters.
    """
    from services.solver_service import SolverConfig

    nc_path = src / "network.nc"
    with ctx.mutation_lock:
        if nc_path.exists() or not allow_networkless:
            # Into a fresh network, never the one the context holds: PyPSA's
            # import skips every component a populated network already has
            # (keeping its old static row, `p_nom_opt` included) while it
            # takes the new series. A queued solve's write-back re-hydrates the
            # RESIDENT context, which then read the solve's dispatch against
            # its pre-solve capacities. Built in full first, then swapped
            # (as `load_project` and `reset_network` do): a failed import
            # leaves the context's network as it was.
            import pypsa

            fresh = pypsa.Network()
            with PyPSAService.get_netcdf_io_lock():
                PyPSAService.import_network_from_netcdf(fresh, nc_path)
                ctx.network = fresh
            # As every swap does (`set_network`, `reset_network`, activation):
            # the freed old network's `id` may be reused by a later one, which
            # must not read the old network's id-keyed derived results.
            PyPSAService._clear_swap_caches()
        ctx.loaded_project = name

    # User-uploaded series for THIS project, into THIS context's store.
    #
    # Tolerant of a broken sidecar rather than fatal: this function runs on the
    # per-session resolver, i.e. TWICE per authenticated request on every route,
    # so a corrupt `user_ts.json` that raised here would 500 the whole app rather
    # than one project. The netcdf still carries the baked profiles, so an empty
    # store degrades to exactly the old behaviour. Same tolerance, and the same
    # changelog channel, as the `results_state.pkl` restore below.
    from routers.network import _restore_user_ts

    user_ts_path = src / "user_ts.json"
    user_ts_data: dict = {}
    ctx.user_ts_unreadable = False
    if user_ts_path.exists():
        try:
            user_ts_data = json.loads(user_ts_path.read_text())
        except Exception as exc:  # noqa: BLE001 — a corrupt sidecar is not fatal
            ctx.user_ts_unreadable = True
            change_log_service.log(
                "warn", "Project", name,
                f"Couldn't read user_ts.json ({type(exc).__name__}: {exc}). The "
                f"netcdf still carries the profiles; only series longer than the "
                f"saved snapshot range are affected.",
            )
            user_ts_data = {}
    _restore_user_ts(user_ts_data, store=ctx.user_ts)

    # Solver config (legacy-tolerant; default when absent).
    #
    # `exists()` answering True is NOT permission to read: a macOS privacy
    # denial lets the stat through and refuses the open. Defaulting on a
    # denial would be worse than failing — the project would open with a
    # DIFFERENT solver configuration than the one on disk, and the next save
    # would write that over the user's real settings.
    cfg_path = src / "solver_config.json"
    if cfg_path.exists():
        try:
            raw_cfg = cfg_path.read_text()
        except PermissionError as exc:
            raise _access_denied(cfg_path) from exc
        ctx.solver_state["solver_config"] = _solver_config_from_dict(
            json.loads(raw_cfg)
        )
    else:
        ctx.solver_state["solver_config"] = SolverConfig()
    from services.commercial import market_packs  # noqa: PLC0415
    market_packs.clear_pending(ctx.solver_state)  # a reload discards an unsaved apply's pin

    # Side-results (LP/PF DataFrame pairs, VOLL capture, AC-PF convergence) into
    # THIS ctx's solver_state. Mirrors `_restore_results_state` but writes the
    # ctx dict directly instead of the active-scoped `_state_update`. Always
    # reset the keys first so a project without a pkl can't inherit ghost state.
    for k in _RESULTS_STATE_KEYS:
        ctx.solver_state[k] = None
    _restore_solve_snapshot(src, ctx.solver_state.update)
    results_path = src / "results_state.pkl"
    if results_path.exists():
        try:
            data = _unwrap_results_state(_safe_unpickle_results(results_path.read_bytes()))
            if isinstance(data, dict):
                for k, v in data.items():
                    if k in _RESULTS_STATE_KEYS:
                        ctx.solver_state[k] = v
            _map_eh_study_mirror(ctx.solver_state)
        except Exception as exc:
            change_log_service.log(
                "warn", "Project", name,
                f"Couldn't restore results_state.pkl for background solve "
                f"({type(exc).__name__}: {exc}). The netcdf still carries the "
                f"dispatch; only side-results are affected.",
            )

    ctx.solver_state["eh_study_record"] = None
    _restore_network_revision(ctx, src)

    try:
        ctx.network.name = name
    except Exception:
        pass

    # Lifecycle indicators (status/condition/objective/solve_time) from metadata
    # when the imported network carries dispatch — so the B8 cold-activate path
    # surfaces a previously-solved project as "completed" with its objective in
    # the StatusBar, instead of a misleading "idle" beside populated result
    # tables (B8 QA C2). Mirrors load_project's hydration. Harmless for the B4.3
    # dispatcher caller: it resets the lifecycle to "running" immediately after.
    nctx = ctx.network
    has_dispatch = network_has_dispatch(nctx)
    meta = _read_meta(src) if has_dispatch else {}
    ctx.solver_state.update(opened_run(nctx, meta | {"condition": _saved_condition(meta, nctx)}, has_dispatch))
    _keep_lp_dispatch(
        {k: ctx.solver_state.get(k) for k in ("lopf_results", "ac_pf_results")},
        name, src, ctx,
    )


@router.post("/{project_id}/activate")
def activate_project(
    project_id: str,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
    session: SessionRow | None = Depends(current_session),
) -> dict:
    """
    Make ``project_id`` the active context — the B8 instant in-memory switch.

    The literal ``/activate`` suffix segment disambiguates this from
    ``GET /{name}`` (a bare single-segment match), so route ordering is moot.

    Two fast paths:
      * RESIDENT (a context for this id is already in the registry — e.g. it was
        loaded once via the old foreground path, or read path-scoped under B6, or
        solved in the background): ``set_active`` does a pure pointer swap under
        ``_registry_lock``. No disk I/O — the whole point.
      * NON-resident saved project: build a fresh ctx OFF TO THE SIDE, hydrate it
        from disk, then ``activate_context(register=True)`` to publish + register
        it atomically. (Slower the first time; instant thereafter.)

    Guard: refuse (409) if a FOREGROUND solve is in flight on the CURRENTLY-active
    ctx — moving ``_active`` out from under a live foreground ``/run`` is unsafe
    (B4.1 QA). A background QUEUE solve runs on its OWN ctx and does NOT trip
    ``_solver_in_flight()`` (which keys on the active ctx), so switching away
    while the queue solves a DIFFERENT project is allowed — that is the payoff.
    """
    from services import project_acl, project_registry

    project_registry.require_user(user)
    project = project_registry.resolve_project(db, user, project_id)
    src = project_registry.project_dir(project)
    lock_info = _serialize_project_lock(db, project.id, user)
    registry_id = project_registry.registry_key(project)
    networkless_study = (project.project_kind == "planning_dynamics"
                        and (src / "gridspine" / "config.json").is_file())
    if not (src / "network.nc").exists() and not networkless_study:
        raise HTTPException(404, f"Project '{project_id}' not found")

    # Foreground-solve guard. Check BEFORE any swap so we never half-move state.
    # A solve in flight on the active ctx is safe to switch AWAY from IFF it is a
    # QUEUE dispatcher job solving the active project in place: the dispatcher
    # writes through a CAPTURED ctx closure (ctx.network / ctx.mutation_lock /
    # ctx_state_update over ctx.solver_state) — NOT the active `_state` proxy — so
    # moving `_active` to another project leaves it solving its captured ctx in
    # the background and saving itself on completion (B4.3 isolation). The active
    # project's running queue job also keeps it protected from B9 eviction. Only a
    # LEGACY `/run` worker (which writes via the active proxy that FOLLOWS
    # `_active`) is unsafe to switch away from → 409 only in THAT case.
    from routers.simulation import _solver_in_flight
    if _solver_in_flight():
        from services.solve_queue import has_own_lane, solve_queue
        active_id = PyPSAService.get_active_id()
        queue_solving_active = active_id is not None and any(
            j.get("project_key") == active_id and j.get("status") == "running"
            and not has_own_lane(j.get("kind"))
            for j in solve_queue.list_jobs()
        )
        if not queue_solving_active:
            # Structured detail so the chat agent can surface this as a
            # typed error frame (v4-MAJOR-1 family — solver_in_flight).
            raise HTTPException(
                status_code=409,
                detail={
                    "error_kind": "solver_in_flight",
                    "message": (
                        "Finish or abort the running solve before switching "
                        "projects."
                    ),
                },
            )
    # A study on the current project is the same refusal `GET /{name}` (load)
    # already makes (M12): switching would leave it running on a project the
    # user can neither see nor abort, and the eviction it can then suffer
    # would save a mid-study network. The study's own sentence, so the user
    # can abort it by name.
    _study = _study_in_flight_detail(PyPSAService.get_solver_state(),
                                     "switch projects")
    if _study:
        raise HTTPException(status_code=409, detail=_study)

    evicted: list[str] = []
    library_issues: list[dict] = []
    # Hold this key's hydrate lock across the MISS so a concurrent cold path
    # (a path-scoped read, the session resolver, the solve dispatcher) cannot
    # build a SECOND context for the same project. A resident hit takes no
    # lock at all, so the instant tab switch is unchanged.
    # Lock order: hydrate -> _registry_lock -> solve_queue._lock.
    with PyPSAService.hydrate_or_adopt(registry_id) as resident:
        if resident is not None:
            # Resident → instant pointer swap. Already in the registry, so no
            # new registration and no eviction can fire.
            PyPSAService.set_active(registry_id)
        else:
            # Cold: build, hydrate from disk, then publish + register atomically.
            # activate_context(register=True) runs the B9 cap check and returns any
            # projects evicted to make room — the freshly-activated project is
            # protected (it's the new active id) so it's never its own victim.
            ctx = PyPSAService.build_context()
            if networkless_study:
                _hydrate_context_from_disk(ctx, src, project.name, allow_networkless=True)
            else:
                _hydrate_context_from_disk(ctx, src, project.name)
            project_registry.bind_context(ctx, project)
            evicted = PyPSAService.activate_context(ctx, register=True)
            _migrate_library_copies(db, project, src, user)
            library_issues = _library_pin_issues(
                db, project, src, ctx.solver_state.get("solver_config"))

    # Persist the pointer (Step 0b). Until this, "which project am I looking
    # at" lived only in process memory, so it was shared by every user on the
    # pod and lost on restart. Written AFTER the swap succeeds so a failed
    # activation does not leave the session pointing somewhere it never got to.
    if session is not None:
        active_project.set_active_project(db, session, project)

    # `activated` is the DISPLAY NAME: the caller may have addressed the project
    # by uuid, but everything downstream (frontend `currentProject`, autosave
    # `expect=`, chat.jsonl path) speaks names. `evicted` likewise — it lets the
    # frontend drop those projects' retained React Query caches.
    if resident is not None:
        # A context can be resident without ever having been checked (the
        # session resolver, the solve dispatcher and path-scoped reads hydrate
        # without it; WP1.1c review #3). Check its IN-MEMORY config's refs —
        # the sidecar on disk may lag unsaved edits.
        from services.library import bundle_pins
        cfg = PyPSAService.get_active_context().solver_state.get("solver_config")
        library_issues = bundle_pins.check_pins(
            db,
            project.org_id,
            None,
            config=asdict(cfg) if cfg is not None else {},
            copies_dir=src,
        )
        for issue in library_issues:
            change_log_service.log(
                "warn", "Project", project.name,
                f"Library pin {issue['code']} ({issue['reason']}): {issue['message']}")
        library_issues = _tariff_ref_load_issues(cfg, project.name) + library_issues
    return {"activated": project.name, "evicted": evicted, "lock": lock_info,
            "library_issues": library_issues,
            **project_acl.access_fields(db, user, project)}


@router.post("/{project_id}/lock")
def acquire_project_lock(
    project_id: str,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
) -> dict[str, object]:
    from services import project_locks, project_registry

    user = project_registry.require_user(user)
    project = project_registry.resolve_project(db, user, project_id)
    lock = project_locks.acquire_lock(db, project.id, user.id)
    if lock is None:
        raise HTTPException(
            status_code=409,
            detail={
                "error_kind": "project_locked",
                "message": "Project is locked by another user.",
                "lock": _serialize_project_lock(db, project.id, user),
            },
        )
    return {"lock": _serialize_project_lock(db, project.id, user)}


@router.post("/{project_id}/lock/heartbeat")
def heartbeat_project_lock(
    project_id: str,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
) -> dict[str, object]:
    from services import project_locks, project_registry

    user = project_registry.require_user(user)
    project = project_registry.resolve_project(db, user, project_id)
    if not project_locks.heartbeat_lock(db, project.id, user.id):
        raise HTTPException(
            status_code=409,
            detail={
                "error_kind": "project_lock_not_held",
                "message": "Project lock is not held by this user.",
                "lock": _serialize_project_lock(db, project.id, user),
            },
        )
    return {"lock": _serialize_project_lock(db, project.id, user)}


@router.delete("/{project_id}/lock")
def release_project_lock(
    project_id: str,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
) -> dict[str, bool]:
    from services import project_locks, project_registry

    user = project_registry.require_user(user)
    project = project_registry.resolve_project(db, user, project_id)
    project_locks.release_lock(db, project.id, user.id)
    return {"released": True}


def _edits_are_not_the_callers(db, user, project, lock_info) -> bool:
    from services import project_write_gate

    if lock_info is not None and not lock_info.get("yours"):
        return True
    return project_write_gate.is_viewer(db, user, str(project.id))


def _edit_mark(ctx) -> tuple[int, list]:
    """What an edit moves: the counter once it is done, and usually the undo
    stack before it starts."""
    return ctx.network_revision, list(ctx.undo.stack)


def _moved_since(ctx, mark: tuple[int, list]) -> bool:
    """Whether replacing `ctx` now would lose an edit, a result or a running
    solve or study that was not there at `mark`."""
    from routers.simulation import _solver_in_flight_ctx
    from services.project_context import running_study_key

    revision, stack = _edit_mark(ctx)
    return (
        revision != mark[0]
        or [id(step) for step in stack] != [id(step) for step in mark[1]]
        or ctx.results_unsaved
        or _solver_in_flight_ctx(ctx)
        or running_study_key(ctx.solver_state) is not None
    )


def _changed_while_opening(name: str) -> HTTPException:
    return HTTPException(409, {
        "error_kind": "project_changed_while_opening",
        "message": f"{name} changed while it was being opened, so it was not "
                   "opened and the new changes are kept. Try again.",
    })


@router.get("/{name}", response_model=None)
def load_project(
    name: str,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
    session: SessionRow | None = Depends(current_session),
) -> ImportSummary | dict[str, object]:
    from services import project_acl, project_registry

    project_registry.require_user(user)
    project = project_registry.resolve_project(db, user, name)
    src = project_registry.project_dir(project)
    lock_info = _serialize_project_lock(db, project.id, user)
    name = project.name
    registry_id = project_registry.registry_key(project)
    nc_path = src / "network.nc"
    if not nc_path.exists():
        raise HTTPException(404, f"Project '{name}' not found")
    _refuse_unusable_stored_rate(src / "solver_config.json", f"Project '{name}'")

    # TWO INDEPENDENT REFUSALS guard this route, for two different kinds of
    # work in flight. A queued solve and a live study are separate states:
    # neither check implies the other, so both run, and both sit here before
    # `undo_service.clear()` so a refusal costs the caller nothing.
    # ★ Precheck BEFORE any destructive work (Phase 11 review, BLOCKER 3b).
    # The guard inside `reset_network` fires too late: by then this route
    # has already called `undo_service.clear()`, so a REFUSED load destroys
    # the undo history of the project the user is still looking at. Placed
    # after the 404 so a missing project is still reported as missing.
    PyPSAService.refuse_if_study_running("load a project")

    # ONE ProjectContext per project, always — and this route is the fifth path
    # that can break it. It builds nothing (so it satisfies R2 as worded), but
    # it ends by RE-REGISTERING the caller's own context under this project's
    # key. Do that while the queue is solving the project and the dispatcher's
    # context becomes an orphan that still solves and still saves at
    # completion, while this freshly-loaded copy — read from the PRE-solve file
    # — takes the registry slot and writes over the results on its next save.
    # That is defect D-1's exact shape, reached through a READ method, which
    # `main.py`'s `/api/projects/` solver gate does not cover.
    #
    # REFUSE rather than adopt the solving context. Adoption would keep the
    # invariant literally true, but this path does not build a context — it
    # RE-BINDS one, and its callers treat what comes back as theirs to
    # re-key: the clone wizard does `load(src)` then `save(dest, rebind=true)`,
    # which would move the live solving context's identity onto another
    # project mid-solve and make the dispatcher's own save 409 against its
    # `expect=`. A refusal is also the only honest answer for a route whose
    # contract is "read this project off disk": the file is about to be
    # rewritten by the solve.
    #
    # Checked HERE, before `undo_service.clear()` and the `reset_network()`
    # below, so a refusal costs the caller nothing — no half-load, no lost
    # undo stack. Re-checked at the registration itself (the disk read is the
    # widest part of the window between the two).
    if _queue_solve_running(registry_id):
        raise _queue_solve_conflict(name)

    # Crash-recovery surface. `_atomic_write_with` renames `.tmp → final` as
    # the last step; a `.tmp` sibling means a prior save was killed mid-write.
    # The main file is still the previous good version, but warn so the user
    # can investigate (the orphan won't auto-promote — that's a deliberate
    # safety choice; users decide whether to commit the partial write).
    tmp_orphan = nc_path.with_suffix(".nc.tmp")
    if tmp_orphan.exists():
        # Don't raise — load proceeds against the known-good `network.nc`.
        # Logged via the changelog so a UI banner can surface it later.
        change_log_service.log(
            "warn", "Project", name,
            f"Orphaned partial save detected at '{tmp_orphan.name}' (last save "
            f"was interrupted). Project loaded from the previous good copy.",
        )

    # A load REPLACES this project's resident context with the copy on disk,
    # and the registration below must not write the displaced one back
    # (OPEN-ITEMS 13): memory would hold the disk copy while disk held the
    # displaced edit. When that context is the caller's own, the UI has asked
    # before discarding it ("discard and reload"). When it is NOT — the caller
    # is on another project and this one is merely resident, e.g. the clone
    # wizard's `load(src)` — nobody chose to discard it, so persist its unsaved
    # work FIRST and the read below picks it up: memory and disk then agree on
    # the edited copy and nothing is lost. The same when the caller is only a
    # viewer, or someone else holds the edit lock: the context is shared, so
    # the edits in it are not the caller's to discard.
    displaced = PyPSAService._contexts.get(registry_id)
    kept_mark: tuple[int, list] | None = None
    if (
        displaced is not None
        and (displaced is not PyPSAService.get_active_context()
             or _edits_are_not_the_callers(db, user, project, lock_info))
    ):
        from routers.simulation import _solver_in_flight_ctx

        # Reading the disk copy would leave a running study or solve on a context
        # nobody holds, and after a failed save it would drop those edits, so
        # the load is refused instead. The study check above reads the caller's
        # own context, not this one.
        PyPSAService.refuse_if_study_running("load a project", ctx=displaced)
        from services import dirty_state

        # Before the save, so an edit during it counts as moved (`_moved_since`).
        kept_mark = _edit_mark(displaced)
        results_unsaved = displaced.results_unsaved
        unsaved = dirty_state.unsaved(displaced)
        if not unsaved and _solver_in_flight_ctx(displaced):
            raise HTTPException(409, {
                "error_kind": "solver_in_flight",
                "message": f"{project.name} is being solved right now, and opening it would "
                           "lose the results. Nothing was changed. "
                           "Try again when the run has finished.",
            })
        if unsaved:
            if displaced.network.buses.empty:
                # The save never writes an empty network over a saved one.
                raise HTTPException(409, {
                    "error_kind": "unsaved_edits_not_saved",
                    "message": f"{project.name} has unsaved edits that removed every bus, and "
                               "those are not saved automatically. Nothing was changed. Save or "
                               "undo them where they were made, then try again.",
                })
            # Cleared before the save, so results marked during it still show.
            displaced.results_unsaved = False
            if not PyPSAService._save_evicted_ctx(registry_id, displaced):
                displaced.results_unsaved = displaced.results_unsaved or results_unsaved
                raise HTTPException(409, {
                    "error_kind": "unsaved_edits_not_saved",
                    "message": f"{project.name} has unsaved edits that cannot be saved right now, "
                               "for example because it is being solved. Nothing was changed. "
                               "Try again when the run has finished.",
                })

    # The loaded project gets its own empty undo stack and a clean dirty flag:
    # `reset_network()` builds a fresh context (P33b gate B-1), so the clears
    # below apply to IT. They used to run before the swap — on the project
    # being left, whose resident context then read clean and lost its history.
    from services import dirty_state, undo_service

    # What a context another request hydrates during the read below starts at,
    # and the file being read: a solve can finish and save during the read.
    fresh_mark = (_saved_network_revision(src), [])
    read_from = nc_path.stat().st_mtime_ns
    with PyPSAService.get_lock():
        PyPSAService.refuse_if_study_running()
        n = PyPSAService.read_network_file(nc_path)
        try:
            PyPSAService.reset_network(network=n)
        except HTTPException:  # a study started during the read
            if displaced is None or displaced is not PyPSAService.get_active_context():
                raise
            raise _changed_while_opening(project.name) from None
        undo_service.clear()
        dirty_state.clear()  # memory and disk now agree
        # Bind identity atomically with the swap — inside the SAME lock that
        # `reset_network()` just set to None. Otherwise a concurrent save could
        # observe the transient unbound state (loaded is None) and wrongly
        # claim/overwrite. `n.name` (display) is set below; this binding is the
        # authoritative signal the save-time `expect` guard enforces against.
        project_registry.bind_context(PyPSAService.get_active_context(), project)
        # No longer a draft, so it leaves the session's scratch slot.
        PyPSAService.discard_bound_scratch(PyPSAService._request_scratch.get())

    cfg_path = src / "solver_config.json"
    from routers.simulation import _state
    dropped_goal: list[dict] = []
    if cfg_path.exists():
        data = json.loads(cfg_path.read_text())
        # Shared legacy-tolerant loader: filter to the live dataclass field set
        # (a missing key picks up the current default; unknown keys would
        # otherwise raise TypeError) and coerce removed enum values. Same path
        # import_bundle uses, so both routes accept old files identically.
        _state["solver_config"] = _solver_config_from_dict(data)
        dropped_goal = _dropped_goal(data)
    else:
        # No file → defaults, not the PREVIOUS project's config (which
        # `reset_network` carries forward): a later save would otherwise write
        # that project's settings, commercial block and Library pins into this
        # one (WP1.1c review #2; `create_from_template` already does this).
        from services.solver_service import SolverConfig
        _state["solver_config"] = SolverConfig()
    from services.commercial import market_packs  # noqa: PLC0415
    market_packs.clear_pending(_state)  # a reload discards an unsaved apply's pin

    # Hydrate simulation state from metadata when the saved network has
    # dispatch tables. Without this, even though `n.generators_t.p` etc. are
    # populated by the netcdf import, the GUI's status indicator stays "idle"
    # and the SnapshotPicker stays disabled — confusing for users who saved
    # a solved project and expect to see results immediately on reload.
    n_loaded = PyPSAService.get_network()
    has_dispatch = network_has_dispatch(n_loaded)
    meta = _read_meta(src)
    # Corruption signal: the cached metadata.json bus_count is what the project
    # LIST shows (it never opens network.nc); load reads the actual file. A
    # mismatch means the cached metadata drifted from disk — interrupted save,
    # external edit, or a partial write — so the list may have advertised a
    # count the file doesn't back. Surface it via the changelog (same channel as
    # the orphan-.tmp warning) so a UI banner can flag possible corruption
    # rather than silently trusting either number. Only compare when metadata
    # actually recorded a count (a missing/corrupt metadata.json returns {}).
    cached_bus_count = meta.get("bus_count")
    actual_bus_count = len(n_loaded.buses)
    if cached_bus_count is not None and cached_bus_count != actual_bus_count:
        change_log_service.log(
            "warn", "Project", name,
            f"Metadata mismatch: project list cached bus_count={cached_bus_count} "
            f"but network.nc has {actual_bus_count} buses. Possible interrupted "
            f"save or external edit — verify the project is intact.",
        )
    # Atomic lifecycle hydration via `_state_update` so a concurrent
    # `GET /api/simulation/status` poll can't read a half-applied tuple
    # (see F11 / G2). Without this, header could briefly display
    # "Completed €n/a" or "Idle €123M" at the load instant.
    from routers.simulation import _state_update as _sim_state_update
    # Gate on `has_dispatch` ALONE — it's computed from the actual loaded
    # network DataFrames (authoritative), whereas `meta["has_results"]` is a
    # cached flag that can drift stale (e.g. a hand-edited / older bundle, or a
    # save that didn't refresh it). The old `and meta.get("has_results")`
    # AND-gate let a stale/absent flag suppress genuinely-present dispatch,
    # leaving the GUI showing "idle" on a solved project. Metadata is still
    # used for the display-only objective/condition/solve_time values.
    _sim_state_update(**opened_run(n_loaded, meta | {"condition": _saved_condition(meta, n)}, has_dispatch))

    # Restore the solve-time _state side-results from results_state.pkl
    # (counterpart of the save block in save_project). Same helper used by
    # the bundle-import path so both routes restore consistently.
    _restore_results_state(src, name)

    # Restore user-uploaded time series (always reset first, then reload if saved)
    from routers.network import (
        _ensure_snapshots_cover_user_ts,
        _reapply_user_ts_to_network,
        _restore_user_ts,
    )
    try:
        user_ts_path = src / "user_ts.json"
        if user_ts_path.exists():
            user_ts_data = json.loads(user_ts_path.read_text())
            _restore_user_ts(user_ts_data)
        else:
            _restore_user_ts({})

        # If user_ts.json contains a longer time index than network.nc captured,
        # expand n.snapshots so the GUI surfaces the real time-series resolution
        # (otherwise the loaded project would silently truncate to network.nc's
        # snapshot count and the user's uploaded data would be invisible).
        n = PyPSAService.get_network()
        with PyPSAService.get_lock():
            _ensure_snapshots_cover_user_ts(n)
        # Surface the project name to the GUI's StatusBar (which reads n.name via
        # /network/meta). The authoritative loaded-project binding was already set
        # atomically inside the swap lock above.
        n.name = name
        # Re-apply restored profiles to the network's _t tables (aligned to current
        # snapshots) so that simulation picks up the correct time series.
        _reapply_user_ts_to_network(n)
    finally:
        # PG-04a F1: the restored `user_ts` land after the revision moved, so a
        # fingerprint a header poll cached in between stands for the network
        # without them; move the inputs stamp once they are in, or the step failed.
        from services import dirty_state as _dirty

        _dirty.bump_inputs()
    # Register the now-bound active ctx in the resident registry (B8) so a later
    # tab switch back to this project finds it resident and does an INSTANT
    # in-memory pointer swap instead of re-loading from disk. Opening a project
    # the old (foreground) way therefore makes it switchable instantly next time.
    #
    # Under the key's hydrate lock, like every other path that publishes a
    # context for a project: on a registry MISS the lock is held here, so a
    # cold dispatcher cannot build and register a second context for the same
    # project underneath this insert; on a HIT it is not taken (the fast path
    # is deliberately lock-free), but a hit means the dispatcher can only ADOPT
    # what is already resident, never build. Lock order: hydrate ->
    # _registry_lock (inside `register`) -> solve_queue._lock (inside
    # `_queue_solve_running`), which is the documented order.
    with PyPSAService.hydrate_or_adopt(registry_id) as resident:
        ctx = PyPSAService.get_active_context()
        # The entry check happened before the disk read; a job can have started
        # since. Registering now would strand it, so refuse — but leave nothing
        # behind that could reach the project's directory on its own. The
        # context is bound to the project and NOT registered at this point,
        # which is exactly what an eviction write-back (`_save_evicted_ctx`)
        # persists; and merely unbinding it is worse, because `_save_context`
        # treats an unbound context as a first-save claim under ANY name. A
        # fresh empty context is the one state neither can misuse — and it
        # costs nothing extra, since this request's `reset_network()` already
        # replaced whatever the caller had open.
        if resident is not ctx and _queue_solve_running(registry_id):
            with PyPSAService.get_lock():
                PyPSAService.reset_network()
            raise _queue_solve_conflict(name)
        # The same for the holder: they can have edited, or started a solve or a
        # study, during the disk read. Their context stays the registered one.
        # So can someone whose context was registered during the read.
        mark = kept_mark if resident is displaced else fresh_mark
        try:
            on_disk = nc_path.stat().st_mtime_ns
        except FileNotFoundError:  # deleted during the read
            with PyPSAService.get_lock():
                PyPSAService.reset_network()
            raise HTTPException(404, f"Project '{name}' not found") from None
        if on_disk != read_from or (
            resident is not None and mark is not None and _moved_since(resident, mark)
        ):
            with PyPSAService.get_lock():
                PyPSAService.reset_network()
            raise _changed_while_opening(project.name)
        # Under the project's own key only, as `_register_created_context` does.
        # After the refusals above: this replaces the project's resident entry.
        PyPSAService.rekey_context(ctx)
        # No write-back of the displaced context: see `displaced` above.
        PyPSAService.register(registry_id, ctx, write_back=False)
    # Persist the pointer, mirroring activate_project. Written AFTER the swap
    # succeeds so a failed load does not leave the session pointing at a project
    # it never reached. Without this, `resolve_for_session` reads the stale
    # pointer on the next request and silently reverts the switch.
    #
    # Placed after the hydrate-lock block on purpose: a queue-solve refusal
    # raises inside it, so a refused load never reaches this line — which is
    # precisely the "failed load must not move the pointer" property above.
    if session is not None:
        active_project.set_active_project(db, session, project)
    change_log_service.log(
        "load", "Project", name,
        f"Loaded project '{name}' ({len(n.buses)} buses, {len(n.generators)} generators, {len(n.snapshots)} snapshots)",
    )
    summary = ImportSummary(
        buses=len(n.buses),
        generators=len(n.generators),
        lines=len(n.lines),
        links=len(n.links),
        storage_units=len(n.storage_units),
        stores=len(n.stores),
        loads=len(n.loads),
        transformers=len(n.transformers),
        snapshots=len(n.snapshots),
    )
    from routers.simulation import _state as _sim_state

    _migrate_library_copies(db, project, src, user)
    library_issues = _library_pin_issues(
        db, project, src, _sim_state.get("solver_config")
    )
    return {
        **summary.model_dump(),
        "lock": lock_info,
        "library_issues": library_issues,
        **project_acl.access_fields(db, user, project),
        **({"dropped_goal": dropped_goal} if dropped_goal else {}),
    }


def _create_scenario_db(db, user, base: str, req: CreateScenarioRequest) -> ProjectInfo:
    """`_copy_scenario_db` under the base's report locks (study harness 07e),
    taken before the child's row or directory exists: busy → 409
    `report_busy` and nothing is created."""
    from services import project_registry

    project_registry.require_user(user)
    base_dir = project_registry.project_dir(project_registry.resolve_project(db, user, base))
    with _reports_copy_guard(base_dir):
        return _copy_scenario_db(db, user, base, req)


def _copy_scenario_db(db, user, base: str, req: CreateScenarioRequest) -> ProjectInfo:
    """
    Auth-mode scenario create. Unlike the legacy path (which serialises the
    live in-memory singleton), this copies ``base``'s on-disk bundle into the
    child's org-scoped storage dir and records ``parent_project_id`` in the DB
    — so a member can branch a project they have tree access to without first
    loading it into the process-global network.
    """
    from services import project_registry

    project_registry.require_user(user)
    base_project = project_registry.resolve_project(db, user, base)
    base_dir = project_registry.project_dir(base_project)

    if project_registry.find_project(db, user, req.name) is not None:
        raise HTTPException(409, f"Project '{req.name}' already exists")

    desc = _reject_legacy_tag((req.description or "").strip() or None)
    scen_type = _validated_scenario_type(req.scenario_type)
    base_name = base_project.name
    source_changed = HTTPException(
        409, "The base project's files changed during the copy. No scenario was created."
    )
    try:
        source_directory = base_dir.stat()
    except (FileNotFoundError, NotADirectoryError) as exc:
        raise source_changed from exc
    if not stat.S_ISDIR(source_directory.st_mode):
        raise source_changed

    def base_directory_changed() -> bool:
        try:
            return not os.path.samestat(source_directory, base_dir.stat())
        except (FileNotFoundError, NotADirectoryError):
            return True

    child = project_registry.create_scenario(
        db, user, base_project, req.name,
        scenario_description=desc, scenario_type=scen_type,
    )
    child_dir = project_registry.ensure_project_dir(child)

    try:
        for fname in _BUNDLE_FILES:
            if fname in _FORK_SKIPPED_FILES:
                continue
            src_file = base_dir / fname
            if src_file.exists():
                atomic_write_bytes(child_dir / fname, src_file.read_bytes())
        # A user-created scenario is a whole copy of its base, studies/
        # included. S4's study option forks (`services/study/forks.py`) must
        # NOT copy this way: they walk the bundle themselves and SKIP
        # `studies/` and `results_state.pkl`, or every option fork would
        # carry the study that owns it (review v1 B7, review v2 BC-4).
        _copy_bundle_dirs(base_dir, child_dir)
        from services import gridspine_service
        gridspine_service.clear_dispatch_source_in_dir(child_dir)
        from services.campus_copy import GridStudyNotCopied, copy_grid_study

        try:
            copy_grid_study(base_dir, child_dir, op=PC.FORK, source=base_project)
        except GridStudyNotCopied as exc:
            raise HTTPException(409, {
                "error_kind": "grid_study_not_copied",
                "message": "The scenario was not created: this project's grid study is running or being copied. "
                           "Create it again when that has finished." if exc.busy else
                           "The scenario was not created: the project's grid study could not be copied. Try again.",
            }) from exc
        # The conversation travels with the branch, which is what
        # `SAVE_LINEAGE_SCENARIO_COPY` documents for the legacy path — this
        # one carried the bundle and left the history behind, so a scenario
        # created from a project started blank. `chat.jsonl` is deliberately
        # not in `_BUNDLE_FILES`: it is a per-conversation thread, not part of
        # the exportable bundle, and the two lists must not be conflated.
        from services.chat_service import CHAT_FILENAME as _CHAT

        for fname in (_CHAT, _CHAT + ".1"):
            src_file = base_dir / fname
            if src_file.exists():
                atomic_write_bytes(child_dir / fname, src_file.read_bytes())

        # Keep metadata.json's NAME pointer in sync with the DB parent id so
        # bundle export/import (which only carries the flat metadata) round-trips
        # the scenario tree. The DB parent_project_id remains authoritative.
        with project_meta.locked(child_dir):
            meta = _read_meta(child_dir)
            now = datetime.now(tz=timezone.utc).isoformat()
            meta["parent_project"] = base_name
            meta["scenario_description"] = desc
            meta["scenario_type"] = scen_type
            meta.setdefault("created_at", now)
            meta["last_saved"] = now
            _write_meta(child_dir, meta)
        result = _project_info_db(db, child)
        if base_directory_changed():
            raise source_changed
    except Exception as exc:
        try:
            project_registry.delete_project_row(db, child)
        except Exception:
            pass
        try:
            _force_rmtree(child_dir)
        except OSError:
            pass
        if exc is not source_changed and base_directory_changed():
            raise source_changed from exc
        raise

    change_log_service.log(
        "scenario_create", "Project", req.name,
        f"Created scenario '{req.name}' from base '{base_name}'"
        + (f": {desc[:80]}" if desc else ""),
    )
    return result


@router.post("/{base}/scenarios", status_code=201)
def create_scenario(
    base: str,
    req: CreateScenarioRequest,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
) -> ProjectInfo:
    """
    Create a scenario branched off ``base``.

    The current in-memory network is saved as a new project named ``req.name``
    with ``metadata.parent_project = base``. The base project on disk is NOT
    modified — the scenario diverges from the in-memory state at the moment
    of creation. The new scenario does not auto-activate; the caller (UI)
    decides whether to switch.

    Status: 201 on success, 400 for invalid name / self-parent, 404 if base
    is missing, 409 if the target name already exists.
    """
    return _create_scenario_db(db, user, base, req)


@router.patch("/{name}/scenario")
def update_scenario_metadata(
    name: str,
    req: UpdateScenarioRequest,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
) -> ProjectInfo:
    """
    Edit a project's scenario category and description after creation.

    Until this route existed both were write-once, set in the branch dialog and
    never changeable: a mistyped description, or a scenario that turned out to
    be the baseline, could only be corrected by branching a replacement and
    deleting the original. The category in particular was stored as a `[type]`
    prefix INSIDE the description, so "changing the type" meant editing a piece
    of syntax the UI never showed you.

    Applies to any project, not only branches. A root is very often the
    baseline, and refusing to let it say so is an artificial restriction — the
    category describes the project's role in a study, and roots have one.

    PARTIAL: only the keys actually present in the body are written, so a
    caller changing the category cannot blank the description as a side
    effect. `null` clears a field; omitting the key leaves it untouched. This
    is the `exclude_unset` discipline the rest of this codebase learned the
    hard way from partial PUTs resetting omitted fields to schema defaults.

    Permission mirrors rename/delete (org admin, tree-root creator, or the
    scenario's own creator) — editing how a project is labelled in a shared
    workspace is the same class of act as renaming it.

    Errors:
      400 — unknown scenario_type, or a description still carrying a `[type]`
            prefix (send `scenario_type` instead; the two channels must not
            disagree)
      403 — not yours to edit
      404 — no such project
    """
    from services import project_acl, project_registry

    project_registry.require_user(user)
    project = project_registry.resolve_project(db, user, name)
    if not project_acl.can_delete_project(db, user, project):
        raise HTTPException(403, f"You do not have permission to edit '{project.name}'")

    submitted = req.model_dump(exclude_unset=True)
    if not submitted:
        # Nothing asked for is not an error, but it must not stamp
        # `updated_at` or write a metadata file either — a no-op is a no-op.
        # It must not take the lock either, which is why the gate sits BELOW
        # this return: `_enforce_project_lock` ACQUIRES (D4/D8), so gating an
        # empty PATCH would hand the writer a 120 s hold for a call that
        # changes nothing.
        return _project_info_db(db, project)

    _enforce_project_lock(db, project, user)

    if "description" in submitted:
        raw = submitted["description"]
        project.scenario_description = _reject_legacy_tag(
            (raw or "").strip() or None
        )
    if "scenario_type" in submitted:
        project.scenario_type = _validated_scenario_type(submitted["scenario_type"])

    project.updated_at = datetime.now(tz=timezone.utc)
    db.commit()
    db.refresh(project)

    # Mirror into metadata.json so a bundle export carries the edit. The DB
    # stays authoritative, so a failure here is logged rather than fatal —
    # refusing the whole edit because a directory is momentarily unwritable
    # would be a worse trade than a bundle whose sidecar lags one field.
    try:
        project_dir = project_registry.project_dir(project)
        if not project_dir.is_dir():
            logger.info(
                "scenario metadata for '%s' not mirrored: no storage directory "
                "(the project has never been saved)", project.name,
            )
        else:
            # TimeoutError on a busy lock is an OSError: logged below.
            with project_meta.locked(project_dir):
                meta = _read_meta(project_dir)
                if not meta:
                    # `_read_meta` flattens missing, corrupt AND unreadable to {} —
                    # and on macOS "unreadable" includes the ~/Documents TCC
                    # PermissionError this app hits after a rebuild. Skipping
                    # silently made a bundle export quietly disagree with the DB
                    # with nothing anywhere to explain it. We do not WRITE a fresh
                    # metadata.json here: this route owns two label fields, and
                    # inventing the other dozen keys (bus_count, objective,
                    # parent_project…) from nothing would replace a readable
                    # sidecar's worth of lost data with a wrong one.
                    logger.warning(
                        "scenario metadata for '%s' not mirrored: metadata.json is "
                        "missing or unreadable, so a bundle export of this project "
                        "will not carry the edit until it is next saved",
                        project.name,
                    )
                else:
                    meta["scenario_description"] = project.scenario_description
                    meta["scenario_type"] = project.scenario_type
                    _write_meta(project_dir, meta)
    except OSError as exc:  # noqa: BLE001
        logger.warning(
            "could not mirror scenario metadata for '%s': %s", project.name, exc
        )

    change_log_service.log(
        "update_scenario", "Project", project.name,
        f"Scenario metadata updated on '{project.name}'"
        + (f" · type={project.scenario_type}" if project.scenario_type else "")
        + (f" · {project.scenario_description[:60]}" if project.scenario_description else ""),
    )
    return _project_info_db(db, project)


@router.patch("/{name}/settings")
def update_project_settings(
    name: str,
    req: UpdateProjectSettingsRequest,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
) -> ProjectInfo:
    """
    Edit the project's settings table in `metadata.json` (plan M2: "Derive
    lengths from geometry"). PARTIAL like `/scenario`: only the keys present
    are written, so a one-flag PATCH cannot reset its future siblings.

    The file is the only store — there is no DB column — so the project must
    have a storage directory (it has been saved at least once; 409 otherwise).
    A metadata.json that is missing or unreadable is NOT invented here: the
    save path owns the dozen other keys, and writing `{"settings": …}` alone
    over a lost file would hide the loss `save_project` warns about. The
    setting changes how edits behave, so it is a write edge: the lock is
    ENFORCED (acquired) as for the scenario labels.

    Errors: 404 no such project (or not yours); 409 locked by another user,
    or never saved; 422 a non-boolean flag, a backup autonomy that is not a
    finite number in (0, 720] h, or an unknown key.
    """
    from services import project_registry, project_settings

    project_registry.require_user(user)
    project = project_registry.resolve_project(db, user, name)
    submitted = req.model_dump(exclude_unset=True)
    if not submitted:
        return _project_info_db(db, project)
    _enforce_project_lock(db, project, user)

    project_dir = project_registry.project_dir(project)
    if not project_dir.is_dir():
        raise HTTPException(409, f"Save '{project.name}' before changing its settings.")
    # The read-modify-write runs under the resident context's mutation lock,
    # the one `_save_context` holds around its own metadata.json rewrite, so a
    # save racing this PATCH cannot write back the table it read before the
    # edit. No resident context means no save of this project is in flight.
    resident = PyPSAService.get_context(project_registry.registry_key(project))
    with (resident.mutation_lock if resident is not None else contextlib.nullcontext(),
          _meta_locked_or_409(project_dir)):
        meta = _read_meta(project_dir)
        if not meta:
            raise HTTPException(
                409,
                f"metadata.json for '{project.name}' is missing or unreadable; save the project and retry.",
            )
        table = meta.get(project_settings.SETTINGS_KEY)
        if not isinstance(table, dict):
            table = {}
        for key, value in submitted.items():
            if value is None:
                table.pop(key, None)       # null = back to the default
            else:
                table[key] = value
        meta[project_settings.SETTINGS_KEY] = table
        _write_meta(project_dir, meta)

    changed = ", ".join(f"{k}={v}" for k, v in submitted.items())
    change_log_service.log(
        "update_settings", "Project", project.name,
        f"Project settings updated on '{project.name}' · {changed}",
    )
    return _project_info_db(db, project)


def _parse_shown_scenario_ids(shown: str | None) -> set[uuid.UUID] | None:
    if shown is None:
        return None
    if shown == "":
        return set()
    tokens = [token.strip() for token in shown.split(",")]
    if any(not token for token in tokens):
        raise HTTPException(422, {
            "error_kind": "shown_scenarios_invalid",
            "message": "The shown value must be a comma-separated list of scenario IDs.",
        })
    if len(tokens) > 1000:
        raise HTTPException(422, {
            "error_kind": "shown_scenarios_invalid",
            "message": "At most 1,000 scenario IDs may be supplied.",
        })
    try:
        return {uuid.UUID(token) for token in tokens}
    except (ValueError, AttributeError) as exc:
        raise HTTPException(422, {
            "error_kind": "shown_scenarios_invalid",
            "message": "The shown value must be a comma-separated list of scenario IDs.",
        }) from exc


def _refuse_unshown_descendants(db, project, shown_ids: set[uuid.UUID]) -> list:
    from services import project_registry

    unshown = [child for child in project_registry.descendants(db, project)
               if child.id not in shown_ids]
    if unshown:
        names = [child.name for child in unshown]
        raise HTTPException(409, detail={
            "error_kind": "scenarios_changed",
            "message": "Scenarios changed since the delete confirmation was shown. Review the updated list and try again.",
            "descendants": names,
        })
    return unshown


def _delete_project_db(db, user, name: str, cascade: bool, shown: str | None = None) -> dict:
    """
    Auth-mode delete. Access is gated by ``can_delete_project`` (org admin,
    tree-root creator, or the scenario's own creator); descendants come from
    the DB parent graph and are removed leaves-first with their storage dirs.
    """
    from services import project_acl, project_registry

    project_registry.require_user(user)
    shown_ids = _parse_shown_scenario_ids(shown)
    if shown_ids is not None and not cascade:
        raise HTTPException(422, {
            "error_kind": "shown_requires_cascade",
            "message": "The shown scenario list can only be used with cascade=true.",
        })
    project = project_registry.resolve_project(db, user, name)
    if not project_acl.can_delete_project(db, user, project):
        raise HTTPException(403, f"You do not have permission to delete '{project.name}'")
    _enforce_project_lock(db, project, user)

    child_projects = project_registry.descendants(db, project)
    if shown_ids is not None:
        _refuse_unshown_descendants(db, project, shown_ids)
    if child_projects and not cascade:
        names = [c.name for c in child_projects]
        preview = ", ".join(names[:5])
        ellipsis = "…" if len(names) > 5 else ""
        raise HTTPException(
            status_code=409,
            detail={
                "error_kind": "descendants_exist",
                "message": (
                    f"Cannot delete '{project.name}' — it has {len(names)} "
                    f"child scenario(s): {preview}{ellipsis}. Pass "
                    f"?cascade=true to delete recursively."
                ),
                "descendants": names,
            },
        )
    from services import harness_locks

    for child in child_projects:
        if harness_locks.refuses(child.id):
            raise HTTPException(status_code=409, detail=harness_locks.detail())
        _check_project_lock(db, child, user)

    # Refuse while the queue holds an ACTIVE job for the project or any child.
    # Deleting under the queue is worse than a race: a queued job fails at
    # dispatch on the missing directory with a raw `queue_error`, and a
    # RUNNING job's completion save (`_save_context` → `mkdir(parents=True)`)
    # RE-CREATES the deleted directory, orphaned from any DB row and invisible
    # to every ACL. Same `solver_in_flight` shape as the load/activate guards
    # (`_queue_solve_conflict`), which already refuse for exactly this class
    # of reason — delete was the asymmetric gap.
    from services.solve_queue import solve_queue

    target_keys = {project_registry.registry_key(p) for p in [project, *child_projects]}
    active_jobs = [
        j for j in solve_queue.list_jobs()
        if j.get("project_key") in target_keys
        and j.get("status") in ("queued", "running")
    ]
    if active_jobs:
        raise HTTPException(
            status_code=409,
            detail={
                "error_kind": "solver_in_flight",
                "message": (
                    f"Cannot delete '{project.name}' — the solve queue holds "
                    f"{len(active_jobs)} active job(s) for it"
                    + (" or its scenarios" if child_projects else "")
                    + ". Abort the job(s) in the Solve Queue panel, then delete."
                ),
            },
        )

    # template-e2e 12 (b): a study solves a private copy and no longer holds
    # the network lock, so the lock below does not wait for it any more. A
    # project whose resident context runs one is refused, not deleted out from
    # under the study that will publish into it.
    for t in [project, *child_projects]:
        t_ctx = PyPSAService.get_context(project_registry.registry_key(t))
        if t_ctx is not None:
            PyPSAService.refuse_if_study_running(
                "delete the project", ctx=t_ctx, swap=False, where=f"“{t.name}”")

    deleted: list[str] = []
    failed: list[str] = []
    dropped: list[tuple[str, Any]] = []
    retired: list[pathlib.Path | None] = []
    # A scenario-bundle fork leaves its base's index when deleted (DC chain
    # 31, GK A C8). Read before the row goes: a deleted row has no id.
    own_id, parent_row = str(project.id), (
        db.get(type(project), project.parent_project_id)
        if project.parent_project_id is not None else None
    )
    # Leaves-first: reverse the BFS order so a child is always removed before
    # its parent, keeping the DB parent graph consistent at every step.
    targets = list(reversed(child_projects)) + [project]
    # Resolve, never ensure — creating a directory here and then rmtree-ing
    # it would turn "already gone" into churn on the user's disk.
    target_dirs = {t.name: project_registry.project_dir(t) for t in targets}
    # Study harness 07f: every target's reports are closed before the first is
    # removed (busy → 409, nothing deleted), and a running report job refuses
    # the delete (GK B Q1), asked once no new job can start (C2). The network
    # lock first, then the report locks (07e, L1).
    try:
        with PyPSAService.get_lock(), contextlib.ExitStack() as closed:
            for target_dir in target_dirs.values():
                closed.enter_context(project_registry.reports_closed_or_409(target_dir, "deleted"))
            project_registry.refuse_running_report(target_dirs, "delete it")
            # Re-read the graph immediately before the first removal. A row
            # added after this check keeps its parent via SET NULL when the
            # root is deleted, and its directory is never part of `targets`.
            if shown_ids is not None:
                _refuse_unshown_descendants(db, project, shown_ids)
            for target in targets:
                target_dir = target_dirs[target.name]
                try:
                    if target_dir.exists():
                        retired.append(_retire_closed_dir(target_dir))
                except OSError as exc:  # noqa: BLE001
                    failed.append(target.name)
                    change_log_service.log(
                        "warn", "Project", target.name,
                        f"Could not fully delete '{target.name}': {exc}.",
                    )
                    continue
                # Capture the registry key BEFORE the row is deleted — it is derived
                # from `(org_id, id)`, which a deleted/expired row can no longer supply.
                dropped.append((target.name, project_registry.registry_key(target)))
                project_registry.delete_project_row(db, target)
                deleted.append(target.name)
    finally:
        # Outside the network lock: removing a moved tree can take long (GK B
        # C4). In a `finally`, so a failure after a move leaves no hidden tree.
        for path in retired:
            _remove_retired(path)
    # Evicting a context takes its own locks.
    for target_name, target_key in dropped:
        try:
            PyPSAService.drop(target_key)
        except Exception as exc:  # noqa: BLE001
            logger.warning("could not evict resident context for '%s': %s", target_name, exc)
    if parent_row is not None and deleted and deleted[-1] == targets[-1].name:
        try:
            from services.study_chain import bundle_run

            bundle_run.forget_fork(project_registry.project_dir(parent_row), own_id)
        except Exception:  # noqa: BLE001 - the GET read lists a gone fork as deleted
            logger.exception("delete: scenario bundle index of '%s' not updated", parent_row.name)

    change_log_service.log("delete_project", "Project", project.name, f"Deleted project '{project.name}'")
    if failed and not deleted:
        raise HTTPException(500, f"Failed to delete '{project.name}': {', '.join(failed)}.")
    return {"deleted": deleted, "failed": failed}


@router.delete("/{name}")
def delete_project(
    name: str,
    cascade: bool = False,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
    shown: str | None = None,
) -> dict:
    """
    Delete a project. By default, refuses if the project has children
    (scenarios pointing to it as their parent). Pass ``?cascade=true`` to
    delete recursively.

    Cascade deletion processes leaves-first (reverse-BFS) so the on-disk
    tree stays consistent at every step — a crash mid-cascade leaves a
    valid (smaller) tree, not a dangling-parent state.

    Returns ``{"deleted": [name, ...descendants]}`` (200, not 204) so the
    caller can reconcile client state — specifically, the frontend must
    clear `currentProject` if it (or one of its ancestors) was in the
    deleted set, otherwise the autosave loop would resurrect the deleted
    project directory on its next tick.
    """
    return _delete_project_db(db, user, name, cascade, shown)


def _rename_project_db(db, user, name: str, req: RenameProjectRequest) -> ProjectInfo:
    """
    Auth-mode rename. Phase 1b (E1) put the project's NAME on disk, so in
    LOCAL mode `project_registry.rename_project` MOVES the directory too (and
    refuses while a solve holds it); in web mode only
    the DB ``name`` (and the metadata.json name/parent pointers used for bundle
    round-trips) change. Permission mirrors delete (org admin, tree-root
    creator, or the scenario's own creator).
    """
    from services import project_acl, project_registry

    project_registry.require_user(user)
    new_name = req.new_name.strip()
    if not new_name:
        raise HTTPException(400, "new_name is required")

    project = project_registry.resolve_project(db, user, name)
    if not project_acl.can_delete_project(db, user, project):
        raise HTTPException(403, f"You do not have permission to rename '{project.name}'")
    _enforce_project_lock(db, project, user)
    old_name = project.name
    if new_name == old_name:
        raise HTTPException(400, "new_name must differ from the current name")
    if project_registry.find_project(db, user, new_name) is not None:
        raise HTTPException(409, f"Project '{new_name}' already exists")

    children = project_registry.direct_children(db, project)
    # Captured BEFORE the registry call. `rename_project` rebinds resident
    # contexts (it must: otherwise every rename leaves the context on the old
    # name and the next save 409s), which sets `ctx.loaded_project` to the NEW
    # name — so a `get_loaded_project() == old_name` test after the call is
    # always False and the in-memory `n.name` update below silently stopped
    # happening. Caught by `tests/qa_rename_project.py` and by nothing in the
    # unit suite.
    was_active = PyPSAService.get_loaded_project() in (old_name, new_name)
    project = project_registry.rename_project(db, project, new_name)

    # Sync metadata.json name pointer on the renamed project + parent pointer
    # on direct children (best-effort; DB is authoritative).
    dest = project_registry.project_dir(project)
    try:
        with project_meta.locked(dest):
            meta = _read_meta(dest)
            if meta:
                meta["name"] = new_name
                meta["last_saved"] = datetime.now(tz=timezone.utc).isoformat()
                _write_meta(dest, meta)
    except OSError as exc:  # TimeoutError: the metadata lock stayed busy
        logger.warning("rename: name pointer of '%s' not synced: %s", new_name, exc)
    for child in children:
        child_dir = project_registry.project_dir(child)
        try:
            with project_meta.locked(child_dir):
                child_meta = _read_meta(child_dir)
                if child_meta.get("parent_project") == old_name:
                    child_meta["parent_project"] = new_name
                    _write_meta(child_dir, child_meta)
        except OSError as exc:  # TimeoutError: the metadata lock stayed busy
            logger.warning("rename: parent pointer of '%s' not synced: %s", child.name, exc)

    with PyPSAService.get_lock():
        if was_active:
            n = PyPSAService.get_network()
            try:
                n.name = new_name
            except Exception:
                pass
            # `project` is the same row with its name already updated, so this
            # rebinds the name AND keeps the tenant identity/storage path — a
            # name-only rebind would drop them and re-key the resident context.
            _renamed_ctx = PyPSAService.get_active_context()
            project_registry.bind_context(_renamed_ctx, project)
            PyPSAService.rekey_context(_renamed_ctx)

    change_log_service.log("rename_project", "Project", new_name, f"Renamed project '{old_name}' → '{new_name}'")
    return _project_info_db(db, project)


@router.post("/{name}/rename")
def rename_project(
    name: str,
    req: RenameProjectRequest,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
) -> ProjectInfo:
    """
    Rename a project on disk and reparent any child scenarios.

    Side effects, in order:

      1. Directory rename ``projects/{name}/`` → ``projects/{new_name}/`` —
         atomic on the same filesystem so a crash mid-rename leaves either
         the old or the new path on disk, never both.
      2. ``metadata.json`` `name` and `last_saved` fields updated at the
         new location.
      3. If the renamed project is currently the active singleton, the
         in-memory ``n.name`` is updated to match — subsequent autosaves
         then target the new directory. Protected by the PyPSA lock.
      4. Every direct-child scenario's ``parent_project`` pointer is
         rewritten to the new name. We only update direct children — the
         transitive descendants reference their immediate parent, not the
         root, so the tree stays consistent without recursion.
      5. A changelog entry is recorded summarising the rename.

    Errors:
      400 — invalid new name, or new name == old name
      404 — source project not found
      409 — target name already exists
      500 — directory rename failed (file lock, AV, OneDrive sync handle)
    """
    return _rename_project_db(db, user, name, req)


# Component dispatch frames surfaced in the background results bundle (A6) — the
# headline per-snapshot time series a finished queued project produced, served
# WITHOUT loading it into the active slot. Each is (bundle_key, accessor, attr).
_BUNDLE_FRAMES = (
    ("generators", "generators_t", "p"),
    ("storage_soc", "storage_units_t", "state_of_charge"),
    ("line_loading", "lines_t", "p0"),
)


@router.get("/{name}/results_bundle")
def get_results_bundle(
    name: str,
    source: str = "lopf",
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
):
    """
    Read-only per-snapshot dispatch for a SAVED (non-active) project — the
    multi-project solve queue's "view a finished job's results without loading
    it" path (Phase A / C1). Loads network.nc into a TRANSIENT network (the
    active singleton is untouched, exactly like /compare-state) and returns the
    headline dispatch time series the project's last solve produced.

    Unlike /compare-state (aggregated KPI summaries), this returns the
    per-snapshot {index, columns, data} payloads the Dispatch charts render.

    `source`:
      • "lopf" (default) — dispatch from the saved network's own _t tables.
      • "ac_pf"          — dispatch from results_state.pkl's `ac_pf_results`
                           snapshot (the AC power-flow stage), falling back
                           per-frame to the network's _t when a key is absent
                           (same fallback contract as /results/* ?source=).
    Invalid values coerce to "lopf" (fail-soft).

    204 when the project has no dispatch at all (never solved); 404 when the
    project / network.nc is missing.
    """
    import pypsa as _pypsa
    from fastapi import Response

    from services.serialization import ts_payload as _ts_payload

    src = source if source in ("lopf", "ac_pf") else "lopf"
    project_dir, name = _resolve_project_src(name, db, user)
    nc_path = project_dir / "network.nc"
    if not nc_path.exists():
        raise HTTPException(404, f"Project '{name}' not found")

    temp_n = _pypsa.Network()
    try:
        with PyPSAService.get_netcdf_io_lock():
            temp_n.import_from_netcdf(str(nc_path))
            drop_a_plan_with_gaps(temp_n)
    except Exception as exc:  # noqa: BLE001 — surface PyPSA-side errors, path-stripped
        msg = str(exc).replace(str(PROJECTS_DIR.resolve()), "<projects>")
        raise HTTPException(500, f"Failed to load project '{name}': {msg}")

    meta, unsolved_reason = _drop_unopened_staged_flow(temp_n, project_dir)

    # AC-PF dispatch (+ convergence) live ONLY in results_state.pkl — the netcdf
    # can't carry them. None when the project never ran Stage 2. Same shape as
    # _state["ac_pf_results"]: a {'<accessor>_t.<attr>': DataFrame} dict.
    from services.period_utils import has_stages

    ac_pf_snap: dict | None = None
    ac_pf_convergence_list = None
    results_path = project_dir / "results_state.pkl"
    if results_path.exists():
        try:
            data = _unwrap_results_state(_safe_unpickle_results(results_path.read_bytes()))
            if isinstance(data, dict) and not has_stages(temp_n):
                snap = data.get("ac_pf_results")
                ac_pf_snap = snap if isinstance(snap, dict) else None
                ac_pf_convergence_list = data.get("ac_pf_convergence_list")
                ac_pf_snap = ac_pf_snap and {
                    key: solved_hours.mask(df, key, data, temp_n.snapshots) for key, df in ac_pf_snap.items()}
        except Exception:  # noqa: BLE001 — corrupt pkl ⇒ treat AC-PF as absent
            ac_pf_snap = None

    def _frame(accessor_name: str, attr: str):
        """AC-PF snapshot first (source=ac_pf), else the network's own _t frame."""
        key = f"{accessor_name}.{attr}"
        if src == "ac_pf" and isinstance(ac_pf_snap, dict) and key in ac_pf_snap:
            return ac_pf_snap[key]
        acc = getattr(temp_n, accessor_name, None)
        return getattr(acc, attr, None) if acc is not None else None

    def _payload_or_none(df):
        if df is None or getattr(df, "empty", True):
            return None
        try:
            return _ts_payload(df)
        except Exception:  # noqa: BLE001
            return None

    frames = {key: _payload_or_none(_frame(acc, attr)) for key, acc, attr in _BUNDLE_FRAMES}

    lopf_available = bool(
        getattr(temp_n, "is_solved", False) and network_has_dispatch(temp_n)
    )
    ac_pf_available = isinstance(ac_pf_snap, dict) and len(ac_pf_snap) > 0

    if not any(v is not None for v in frames.values()) and not (
        lopf_available or ac_pf_available or unsolved_reason):
        return Response(status_code=204)

    # Carrier map so the client can group/colour the generation stack without a
    # second query (the saved network owns the generator→carrier mapping).
    carriers: dict[str, str] = {}
    if not temp_n.generators.empty and "carrier" in temp_n.generators.columns:
        carriers = {str(k): str(v) for k, v in temp_n.generators["carrier"].items()}

    return {
        "available": any(v is not None for v in frames.values()),
        "source": src,
        "source_available": {"lopf": lopf_available, "ac_pf": ac_pf_available},
        "objective": meta.get("objective"),
        "condition": meta.get("condition"),
        "solve_time": meta.get("solve_time"),
        "unsolved_reason": unsolved_reason,
        "ac_pf_convergence_list": ac_pf_convergence_list if src == "ac_pf" else None,
        "carriers": carriers,
        "generators": frames.get("generators"),
        "storage_soc": frames.get("storage_soc"),
        "line_loading": frames.get("line_loading"),
    }


@router.get("/{name}/layout")
def get_layout(
    name: str,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
) -> dict:
    """
    Read a project's blank-canvas layout — the "latent coordinates".

    Returns the opaque layout document the frontend canvas persists (node
    positions + edge waypoints), or ``{}`` when none has been saved yet.

    This is deliberately a project sub-resource, NOT part of the network
    model: the layout is pure presentation state, decoupled from the
    geographic ``bus.x`` / ``bus.y`` that the satellite/hybrid map view and
    the clustering algorithms consume. The backend treats the document as
    opaque — its internal shape is the frontend canvas's concern.
    """
    src, name = _resolve_project_src(name, db, user)
    if not src.exists():
        raise HTTPException(404, f"Project '{name}' not found")
    layout_path = src / "layout.json"
    if not layout_path.exists():
        return {}
    # A denial is NOT corruption, and the difference is destructive. `{}` means
    # "no layout saved", so the canvas runs its layout algorithm and the next
    # scheduleSave writes those generated positions over a layout.json that was
    # perfectly good and merely unreadable — the user's schematic, silently
    # replaced. Corruption still degrades (the file really is unusable and the
    # algorithm is the best answer); a permission denial is surfaced so the
    # canvas keeps whatever it already has and the user is told what to fix.
    try:
        raw = layout_path.read_text()
    except PermissionError as exc:
        raise _access_denied(layout_path) from exc
    except (OSError, UnicodeDecodeError):
        return {}
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError):
        # Corrupted layout — degrade to "no layout" so the canvas falls back
        # to its layout algorithm rather than 500-ing the whole project open.
        return {}
    return data if isinstance(data, dict) else {}


def _serialized_layout(layout: dict) -> str:
    """The text `layout.json` would hold, or the 413 for a document over the cap.
    The route and the chat edit card both call this."""
    serialized = json.dumps(layout, separators=(",", ":"))
    if len(serialized.encode("utf-8")) > _MAX_LAYOUT_BYTES:
        raise HTTPException(
            413,
            f"Layout document exceeds the {_MAX_LAYOUT_BYTES // (1024 * 1024)} MB cap.",
        )
    return serialized


@router.put("/{name}/layout")
def put_layout(
    name: str,
    layout: dict,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
) -> dict:
    """
    Persist the blank-canvas layout for a project.

    The body is an opaque JSON object — the backend does not interpret its
    structure. It is written atomically to ``layout.json`` in the project
    directory and travels with the project bundle via ``_BUNDLE_FILES``.
    Capped at ``_MAX_LAYOUT_BYTES`` to bound a malformed/abusive payload.
    """
    dest, name = _resolve_project_src(name, db, user)
    if not dest.exists():
        raise HTTPException(404, f"Project '{name}' not found")
    # `_resolve_project_src` resolves a PATH, not a row — re-resolve the row so
    # the lock can be checked. A row-absent project is the legacy flat-storage
    # path (no DB registry entry, no lock table to speak of), so it's ungated.
    #
    # CHECK-ONLY (D8), deliberately NOT `_enforce_project_lock`: every other
    # gated write edge is a user act, but the canvas PUTs a layout on drag-
    # settle and on remount, so acquire-on-write here would let a passive
    # viewer take an idle project's lock — and keep renewing it — purely by
    # looking at it.
    #
    # This predicate used to be spelled out inline here, and `_check_project_lock`
    # was later factored out of it for the uploads edges — leaving two copies of
    # one rule. That is the drift shape that produced the solve-queue abort bug:
    # two guards that agree until somebody edits one. One definition now.
    from services import project_registry

    lock_project = project_registry.find_project(db, user, name)
    _check_project_lock(db, lock_project, user)
    # Compact (no indent): layout.json is a machine-written coordinate blob,
    # never hand-read — pretty-printing only inflates the on-disk size.
    serialized = _serialized_layout(layout)
    _atomic_write_text(dest / "layout.json", serialized)
    return {"saved": name}


@router.get("/{name}/sites")
def get_sites(
    name: str,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
) -> dict:
    """
    The project's 3D site document (`sites.json`): sites, boundaries, bus
    membership and asset placements. Same degrade rules as `/layout`:
    missing or corrupt → the empty document; a permission denial is surfaced,
    never reported as "no sites". See services/site_service.py.
    """
    from services import site_service
    from services.site_scene import store as scene_store

    src, name = _resolve_project_src(name, db, user)
    if not src.exists():
        raise HTTPException(404, f"Project '{name}' not found")
    try:
        # A scene-enabled Site is projected from its pointed generation (D03);
        # every other Site, and a project with none, reads sites.json as before.
        doc = scene_store.project_sites(src)
    except PermissionError as exc:
        raise _access_denied(src / site_service.SITES_FILE) from exc
    return _bound_sites(src, doc)


def _bound_sites(src: pathlib.Path, doc: dict) -> dict:
    """
    The open project's document as its network sees it (D06): an entry whose
    component instance is gone is hidden and listed in `unbound_keys`. Another
    project's document is returned as stored. Read-only: binding a new key is
    the PUT's job.
    """
    from services import site_bindings
    from services.pypsa_service import PyPSAService
    from services.site_scene import store as scene_store

    n = site_bindings.open_network(src)
    if n is None:
        return doc
    enabled = scene_store.enabled_site_ids(src)
    owned = site_bindings.owned_footprints(src, enabled)
    with PyPSAService.get_lock():
        return site_bindings.project_view(doc, n, enabled, owned)


@router.put("/{name}/sites")
def put_sites(
    name: str,
    sites: dict,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
) -> dict:
    """
    Persist the site document. Validated (422 names the field), capped like
    the layout (413), lock-CHECKED like the layout (409, never acquiring —
    the canvas writes on drag-settle). The one side effect: a `sites/<id>/`
    context cache whose site is no longer in the document is removed.
    """
    from services import project_registry, site_bindings, site_service
    from services.site_scene import store as scene_store

    dest, name = _resolve_project_src(name, db, user)
    if not dest.exists():
        raise HTTPException(404, f"Project '{name}' not found")
    lock_project = project_registry.find_project(db, user, name)
    _check_project_lock(db, lock_project, user)
    try:
        site_service.validate_sites(sites)
    except site_service.SitesInvalid as exc:
        raise HTTPException(422, str(exc)) from exc
    # A scene-enabled Site has one writer, its scene (D03): a whole-document
    # PUT that would change or drop it, or a footprint it owns, is refused
    # (409 scene_managed_site), whatever the client says. The guard, the write
    # and the prune run under the scene mutex, so an adoption cannot land
    # between the check and the write. When this is the open project, the
    # network lock is taken first: the component delete and rename hooks hold
    # it when they take the scene mutex, so one order everywhere (D06).
    with contextlib.ExitStack() as held:
        n = site_bindings.open_network(dest)
        if n is not None:
            held.enter_context(PyPSAService.get_lock())
            n = site_bindings.open_network(dest)       # still open, under the lock
        held.enter_context(scene_store.project_lock(dest))
        scene_store.guard_legacy_put(dest, sites)      # SceneError -> main's handler
        sites = _stamp_sites(dest, sites, n)
        try:
            site_service.write_sites(dest, sites)
            scene_store.fill_empty_sites(dest, sites)
        except site_service.SitesTooLarge as exc:
            raise HTTPException(413, str(exc)) from exc
        # The document is on disk; a problem listing or removing orphan context
        # caches must not turn that success into a 500.
        try:
            site_service.prune_site_dirs(dest, sites, rmtree=_force_rmtree)
        except OSError:
            logger.warning("sites: orphan context prune failed for %s", name, exc_info=True)
    return {"saved": name, "sites": len(sites["sites"])}


def _stamp_sites(dest: pathlib.Path, sites: dict, n) -> dict:
    """
    PUT under the network lock (when `n` is the open network) and the scene
    mutex: bind new keys to the open network's instances and keep hidden stale
    entries (D06).
    """
    from services import site_bindings, site_service
    from services.site_scene import store as scene_store

    sites = {k: v for k, v in sites.items() if k != "unbound_keys"}
    if n is None:
        return sites
    on_disk = site_service.read_sites(dest)
    return site_bindings.stamp(sites, on_disk, n, scene_store.enabled_site_ids(dest))


def _site_context_dir(dest: pathlib.Path, site_id: str) -> tuple[pathlib.Path, dict]:
    """
    `<project>/sites/<id>` for a site that is in the document. An id that
    fails `site_dir`'s containment check is 404 BEFORE any I/O, the same
    answer as an unknown id, so a traversal probe learns nothing.
    """
    from services import site_service

    try:
        target = site_service.site_dir(dest, site_id)
    except site_service.SitesInvalid as exc:
        raise HTTPException(404, f"Site '{site_id}' not found") from exc
    try:
        doc = site_service.read_sites(dest)
    except PermissionError as exc:
        raise _access_denied(dest / site_service.SITES_FILE) from exc
    for site in doc["sites"]:
        if site.get("id") == site_id:
            return target, site
    raise HTTPException(404, f"Site '{site_id}' not found")


@router.get("/{name}/sites/{site_id}/context")
def get_site_context(
    name: str,
    site_id: str,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
) -> dict:
    """
    The cached site context (OSM footprints + terrain) for one site. Never
    fetches: 404 on a cache miss, so the canvas decides when to spend the
    upstream call (POST below). Reads are never lock-gated.
    """
    from services import site_context

    src, name = _resolve_project_src(name, db, user)
    if not src.exists():
        raise HTTPException(404, f"Project '{name}' not found")
    target, _site = _site_context_dir(src, site_id)
    doc = site_context.read_cached(target)
    if doc is None:
        raise HTTPException(404, f"No cached context for site '{site_id}'")
    return doc


@router.post("/{name}/sites/{site_id}/context")
def fetch_site_context(
    name: str,
    site_id: str,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
) -> dict:
    """
    Fetch the context for the site's boundary from Overpass + the terrain
    tiles, cache it as `sites/<id>/context.json` and return it. 502 with the
    upstream's actionable message when a source refuses; lock-CHECKED like
    every other project-dir write (409, never acquiring).
    """
    from services import project_registry, site_context

    dest, name = _resolve_project_src(name, db, user)
    if not dest.exists():
        raise HTTPException(404, f"Project '{name}' not found")
    lock_project = project_registry.find_project(db, user, name)
    _check_project_lock(db, lock_project, user)
    target, site = _site_context_dir(dest, site_id)
    try:
        doc = site_context.fetch_context(site["boundary"])
    except site_context.SiteContextTooLarge as exc:
        # The request is the problem (a district-sized boundary), not the upstream.
        raise HTTPException(422, str(exc)) from exc
    except site_context.SiteContextUnavailable as exc:
        raise HTTPException(502, str(exc)) from exc
    try:
        site_context.write_cached(target, doc)
    except OSError:
        # The document is in hand; a cache that cannot be written costs the
        # next open another fetch, not this one its answer.
        logger.warning("site context: cache write failed for %s/%s", name, site_id, exc_info=True)
    return doc


@router.delete("/{name}/sites/{site_id}/context")
def delete_site_context(
    name: str,
    site_id: str,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
) -> dict:
    """Drop the cached context so the next open refetches (lock-CHECKED)."""
    from services import project_registry, site_context

    dest, name = _resolve_project_src(name, db, user)
    if not dest.exists():
        raise HTTPException(404, f"Project '{name}' not found")
    lock_project = project_registry.find_project(db, user, name)
    _check_project_lock(db, lock_project, user)
    target, _site = _site_context_dir(dest, site_id)
    return {"cleared": site_context.clear_cached(target)}


@router.get("/{name}/sites/{site_id}/thumbnail")
def get_site_thumbnail(
    name: str,
    site_id: str,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
):
    """
    The site's last capture from the 3D view (`sites/<id>/thumb.png`, plan 3
    S5), inline PNG; 404 when none was taken. Reads are never lock-gated.
    `no-store`: the canvas replaces it after every fresh solve and the hub
    card must show the new one.
    """
    from fastapi import Response

    from services import site_service

    src, name = _resolve_project_src(name, db, user)
    if not src.exists():
        raise HTTPException(404, f"Project '{name}' not found")
    target, _site = _site_context_dir(src, site_id)
    data = site_service.read_thumbnail(target)
    if data is None:
        raise HTTPException(404, f"No thumbnail for site '{site_id}'")
    return Response(content=data, media_type="image/png", headers={"Cache-Control": "no-store"})


@router.put("/{name}/sites/{site_id}/thumbnail")
async def put_site_thumbnail(
    name: str,
    site_id: str,
    request: Request,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
) -> dict:
    """
    Store the capture the 3D view took of this site (raw PNG body,
    `Content-Type: image/png`). 415 for any other content type, 413 over
    `MAX_THUMB_BYTES`, 422 when the bytes are not a PNG; lock-CHECKED like
    every other project-dir write (409, never acquiring). The site must be
    in the document (404 otherwise, the same answer as a traversal probe).
    """
    from services import project_registry, site_service

    dest, name = _resolve_project_src(name, db, user)
    if not dest.exists():
        raise HTTPException(404, f"Project '{name}' not found")
    content_type = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    if content_type != "image/png":
        raise HTTPException(415, "thumbnail must be sent as image/png")
    lock_project = project_registry.find_project(db, user, name)
    _check_project_lock(db, lock_project, user)
    target, _site = _site_context_dir(dest, site_id)
    data = await request.body()
    try:
        site_service.validate_thumbnail(data)
    except site_service.ThumbnailTooLarge as exc:
        raise HTTPException(413, str(exc)) from exc
    except site_service.ThumbnailInvalid as exc:
        raise HTTPException(422, str(exc)) from exc
    site_service.write_thumbnail(target, data)
    return {"saved": name, "site": site_id, "bytes": len(data)}


@router.get("/{name}/map_layout")
def get_map_layout(
    name: str,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
) -> dict:
    """
    The project's map document (`map_layout.json`): routed branches and
    dragged asset bubbles. Same degrade rules as `/layout`: missing or
    corrupt → the empty document; a permission denial is surfaced, never
    reported as "no routes". See services/map_layout_service.py.
    """
    from services import map_layout_service

    src, name = _resolve_project_src(name, db, user)
    if not src.exists():
        raise HTTPException(404, f"Project '{name}' not found")
    try:
        return map_layout_service.read_map_layout(src)
    except PermissionError as exc:
        raise _access_denied(src / map_layout_service.MAP_LAYOUT_FILE) from exc


@router.put("/{name}/map_layout")
def put_map_layout(
    name: str,
    layout: dict,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
) -> dict:
    """
    Persist the map document. Unlike `/layout` the shape is validated (422
    names the field; unknown keys are kept), capped like the layout (413,
    the same `_MAX_LAYOUT_BYTES`), lock-CHECKED like the layout (409, never
    acquiring — the map writes on every waypoint drag-settle).
    """
    from services import map_layout_service, project_registry

    dest, name = _resolve_project_src(name, db, user)
    if not dest.exists():
        raise HTTPException(404, f"Project '{name}' not found")
    lock_project = project_registry.find_project(db, user, name)
    _check_project_lock(db, lock_project, user)
    try:
        map_layout_service.validate_map_layout(layout)
    except map_layout_service.MapLayoutInvalid as exc:
        raise HTTPException(422, str(exc)) from exc
    try:
        map_layout_service.write_map_layout(dest, layout, max_bytes=_MAX_LAYOUT_BYTES)
    except map_layout_service.MapLayoutTooLarge as exc:
        raise HTTPException(413, str(exc)) from exc
    return {"saved": name, "routes": len(layout["routes"]), "bubbles": len(layout["bubbles"])}


def _require_active_project(dest: pathlib.Path, name: str) -> None:
    """
    The geometry import and the OSM suggestions read the LIVE network (bus
    coordinates, branch names) — that is the active project's. A project
    that is not the one open answers 409 rather than a report against the
    wrong network.
    """
    from services import network_lengths

    active = network_lengths.active_project_dir()
    if active is None or os.path.realpath(active) != os.path.realpath(dest):
        raise HTTPException(409, f"Open project '{name}' first: geometry is matched against the loaded network.")


def _placed_buses_and_branches(n) -> tuple[dict[str, tuple[float, float]], list]:
    from services.map_geometry_import import Branch
    from services.network_geometry import _bus_coord

    buses: dict[str, tuple[float, float]] = {}
    for b in n.buses.index:
        c = _bus_coord(n, str(b))
        if c is not None:
            buses[str(b)] = c
    branches = []
    for kind, attr in (("line", "lines"), ("link", "links"), ("tr", "transformers")):
        df = getattr(n, attr, None)
        if df is None or df.empty:
            continue
        for nm in df.index:
            branches.append(Branch(kind, str(nm), str(df.at[nm, "bus0"]), str(df.at[nm, "bus1"])))
    return buses, branches


def _check_import_tolerance(tolerance_m: float) -> None:
    from services import map_geometry_import as mgi

    if not (0 < tolerance_m <= mgi.MAX_TOLERANCE_M):
        raise HTTPException(422, f"tolerance_m must be between 0 and {mgi.MAX_TOLERANCE_M:g} m")


def _import_cap_message() -> str:
    from services import map_geometry_import as mgi

    return f"Geometry upload exceeds the {mgi.MAX_IMPORT_BYTES // (1024 * 1024)} MB cap."


def _parse_import_features(data: bytes, filename: str | None):
    """The geometry file's features, or its 413 / 422. Pure; the import route and the edit card share it."""
    from services import map_geometry_import as mgi

    if len(data) > mgi.MAX_IMPORT_BYTES:
        raise HTTPException(413, _import_cap_message())
    try:
        return mgi.parse_features(data, filename)
    except mgi.GeometryImportInvalid as exc:
        raise HTTPException(422, str(exc)) from exc


def _import_match_report(dest: pathlib.Path, name: str, features, tolerance_m: float) -> dict:
    """The match report of `features` against the active project; nothing is written."""
    from services import map_geometry_import as mgi
    from services import site_service

    _require_active_project(dest, name)
    n = PyPSAService.get_network()
    with PyPSAService.get_lock():
        buses, branches = _placed_buses_and_branches(n)
    try:
        existing_ids = {s.get("id") for s in site_service.read_sites(dest)["sites"] if isinstance(s, dict)}
    except PermissionError as exc:
        raise _access_denied(dest / site_service.SITES_FILE) from exc
    return mgi.match_features(features, branches, buses, tolerance_m=tolerance_m, existing_site_ids=existing_ids)


@router.post("/{name}/map_layout/import")
async def import_map_geometry(
    name: str,
    request: Request,
    apply: bool = False,
    tolerance_m: float = 50.0,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
) -> dict:
    """
    Adopt routes and site boundaries from a GeoJSON FeatureCollection or a
    KML document (plan 2, M3). The body is the file itself (JSON) or a
    multipart upload under `file`. LineStrings match a branch by `name`, else
    by their ends snapping to two placed buses within `tolerance_m`; Polygons
    become sites. The answer is the MATCH REPORT and nothing is written
    unless `apply=true`: then routes land with `source: 'import'`, sites are
    appended, and — with "Derive lengths from geometry" on — the applied
    Lines and Links get their length from the geometry, the rescale previews
    coming back under `lengths`. Lock-CHECKED on apply (409), 413 over the
    cap, 422 on malformed GeoJSON/KML.
    """
    from services import map_geometry_import as mgi
    from services import map_layout_service, network_lengths, project_registry, project_settings, site_service

    dest, name = _resolve_project_src(name, db, user)
    if not dest.exists():
        raise HTTPException(404, f"Project '{name}' not found")
    _check_import_tolerance(tolerance_m)
    cap_msg = _import_cap_message()
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > mgi.MAX_IMPORT_BYTES:
        raise HTTPException(413, cap_msg)
    filename: str | None = None
    if request.headers.get("content-type", "").startswith("multipart/form-data"):
        form = await request.form()
        upload = form.get("file")
        if upload is None or not hasattr(upload, "read"):
            raise HTTPException(422, "Multipart body needs a `file` part holding GeoJSON or KML.")
        data = await upload.read()
        filename = getattr(upload, "filename", None)
    else:
        data = await request.body()
    features = _parse_import_features(data, filename)
    if apply:
        # The lock is checked BEFORE anything is matched: a refusal must not
        # depend on whose network happens to be loaded.
        lock_project = project_registry.find_project(db, user, name)
        _check_project_lock(db, lock_project, user)

    report = _import_match_report(dest, name, features, tolerance_m)
    report["applied"] = False
    if not apply:
        return report
    try:
        written = mgi.apply_report(dest, report)
    except (map_layout_service.MapLayoutInvalid, site_service.SitesInvalid) as exc:
        raise HTTPException(422, str(exc)) from exc
    report["applied"] = True
    report["written"] = written
    change_log_service.log(
        "import", "MapLayout", name,
        f"Imported geometry: {len(written['routes'])} route(s), {len(written['sites'])} site(s)",
    )
    length_keys = [k for k in written["routes"] if k.split(":", 1)[0] in network_lengths.LENGTH_KINDS]
    if length_keys and project_settings.derive_lengths_enabled(dest):
        report["lengths"] = network_lengths.apply_lengths_from_geometry(length_keys)
    return report


@router.get("/{name}/map_layout/osm_suggestions")
def osm_suggestions(
    name: str,
    bbox: str,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
) -> dict:
    """
    OSM power ways and substations in `bbox` (`min_lng,min_lat,max_lng,max_lat`)
    for the map's suggestion layer (plan 2, M3). Read-only — the suggestions
    live in memory with a TTL, never in the project. 422 for a malformed or
    district-sized bbox; a refusal upstream answers 429 (rate limited) or 504
    (timed out) with the setting to change, else 502.
    """
    from services import osm_suggestions as osm

    src, name = _resolve_project_src(name, db, user)
    if not src.exists():
        raise HTTPException(404, f"Project '{name}' not found")
    try:
        box = osm.parse_bbox(bbox)
    except osm.OsmBboxInvalid as exc:
        raise HTTPException(422, str(exc)) from exc
    try:
        return osm.fetch_suggestions(box)
    except osm.OsmUnavailable as exc:
        raise HTTPException(exc.status, str(exc)) from exc


def _project_bundle_bytes(name: str, src: pathlib.Path | None = None, *,
                          project_kind: str | None = None) -> bytes:
    """
    Materialise a zipped project bundle (.pypsaproj.zip) as bytes.

    Bundles every project file in `_BUNDLE_FILES` (network.nc, user_ts.json,
    solver_config.json, metadata.json, layout.json) into one zip so the user
    can store it anywhere. The schematic layout travels with the bundle so the
    blank-canvas view survives a round-trip through another machine.

    Split out from `download_bundle` so the chat-tool layer can persist the
    bytes as a downloadable `agent_export` artifact (a StreamingResponse can't
    be returned as a chat-tool result). ``src`` lets an auth-mode caller pass a
    pre-resolved (ACL-gated, org-scoped) storage dir instead of the flat path.
    """
    if src is None:
        src = _safe_project_dir(name)
    nc_path = src / "network.nc"
    if not nc_path.exists():
        raise HTTPException(404, f"Project '{name}' not found")

    buf = io.BytesIO()
    # The report locks (study harness 07e): no report is read while one
    # write to it is in progress; busy → 409 `report_busy`.
    with _reports_copy_guard(src) as reports_held, \
            zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for fname in _BUNDLE_FILES:
            p = src / fname
            if fname == "metadata.json" and project_kind:
                # The kind lives on the DB row; the bundle carries it in its
                # metadata so an import can restore it (project-io 01, I1).
                zf.writestr(fname, json.dumps({**_read_meta(src), "project_kind": project_kind}, indent=2))
            elif p.exists():
                zf.write(p, arcname=fname)
        for fname in _BUNDLE_CAMPUS_FILES:
            p = src / fname
            if p.is_file():
                zf.write(p, arcname=fname)
        # Chatbot uploads (Phase A) — locked decision row 6: uploads/ travels
        # with the bundle. Walk each _BUNDLE_DIRS recursively so an exported
        # bundle round-trips on import with all reference files intact.
        # A scene-enabled Site's scene goes in as its closure only (D03),
        # read under the scene mutex; nothing else under sites/<id>/scene.
        from services.site_scene import store as scene_store
        scene_blobs = scene_store.closure_blobs(src)
        for dname in PC.names(PC.BUNDLE, kind=PC.DIR):
            d = src / dname
            if not d.is_dir():
                continue
            left_out = PC.skipped(dname, PC.BUNDLE)
            for root, _dirs, files in os.walk(d):
                root_p = pathlib.Path(root)
                for fname in files:
                    full = root_p / fname
                    if scene_store.is_scene_path(full.relative_to(src)):
                        continue
                    rel = full.relative_to(src)
                    if len(rel.parts) > 1 and rel.parts[1] in left_out:
                        # A sub-path the table leaves out of the bundle
                        # (grid_compliance/tracker.lock).
                        continue
                    if (dname == report_store.REPORTS_DIRNAME
                            and rel.parts[1] not in reports_held["src"]):
                        # A lock file, a report created meanwhile, or a stray
                        # file an import would refuse.
                        continue
                    arc = rel.as_posix()
                    zf.write(full, arcname=arc)
        for rel, data in scene_blobs:
            zf.writestr(rel.as_posix(), data)
    change_log_service.log(
        "export", "Project", name, f"Downloaded project bundle '{name}.pypsaproj.zip'",
    )
    from services import bundle_manifest

    return bundle_manifest.add_to(buf.getvalue(), project_kind=project_kind)


@router.get("/{name}/bundle")
def download_bundle(
    name: str,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
):
    """Stream a zipped project bundle (.pypsaproj.zip) to the browser."""
    from services import project_registry

    project_registry.require_user(user)
    project = project_registry.resolve_project(db, user, name)
    src = project_registry.project_dir(project)
    name, project_kind = project.name, project.project_kind
    # The client may read slowly; the answer holds no connection meanwhile.
    db.close()
    return StreamingResponse(
        io.BytesIO(_project_bundle_bytes(name, src, project_kind=project_kind)),
        media_type="application/zip",
        headers={"Content-Disposition": content_disposition(f"{name}.pypsaproj.zip")},
    )


@router.get("/{name}/workbook")
def download_workbook(
    name: str,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
):
    """The project as last saved, as the Excel input workbook (IMPORTS-1); unsaved edits are not in it."""
    from services import excel_workbook, project_registry

    project_registry.require_user(user)
    project = project_registry.resolve_project(db, user, name)
    src = project_registry.project_dir(project)
    name, org_id = project.name, str(project.org_id)
    # The client may read slowly; the answer holds no connection meanwhile.
    db.close()
    data = excel_workbook.export_bytes(src, name)
    change_log_service.log(
        "export", "Project", name,
        f"Downloaded the Excel input workbook of '{name}' (as last saved)",
        org_id=org_id,
    )
    return StreamingResponse(
        io.BytesIO(data),
        media_type=excel_workbook.MIME,
        headers={"Content-Disposition": content_disposition(f"{name}.xlsx")},
    )


@router.get("/{name}/members")
def get_project_members(
    name: str,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
) -> list[dict]:
    """
    List the members assigned to a project's tree root (auth mode only).

    Membership always attaches to the tree ROOT — the ACL grants access to
    every project in a tree via a single root membership — so this returns the
    root's assignment list regardless of which node in the tree is addressed.
    """
    from services import project_registry

    project_registry.require_user(user)
    project = project_registry.resolve_project(db, user, name)
    return project_registry.list_root_members(db, project)


@router.put("/{name}/members")
def put_project_members(
    name: str,
    body: MembersRequest,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
) -> list[dict]:
    """
    Replace the member set on a project's tree root (auth mode only).

    Requires manage permission (org admin or the tree-root creator). Each
    supplied user id must belong to the project's organization.
    """
    import uuid as _uuid

    from services import project_acl, project_registry

    project_registry.require_user(user)
    project = project_registry.resolve_project(db, user, name)
    if not project_acl.can_manage_membership(db, user, project):
        raise HTTPException(403, "You do not have permission to manage members on this project")
    _enforce_project_lock(db, project, user)

    try:
        user_ids = [_uuid.UUID(str(uid)) for uid in body.user_ids]
    except (ValueError, TypeError) as exc:
        raise HTTPException(400, "user_ids must be valid UUID strings") from exc

    def parse_roles(
        field: str, entries: dict[str, Literal["editor", "viewer"]]
    ) -> dict[_uuid.UUID, str]:
        try:
            parsed = {_uuid.UUID(uid): role for uid, role in entries.items()}
        except ValueError as exc:
            raise HTTPException(400, f"{field} keys must be valid UUID strings") from exc
        if len(parsed) != len(entries):
            raise HTTPException(400, f"{field} names the same user more than once")
        return parsed

    roles = parse_roles("roles", body.roles)
    read_roles = (
        parse_roles("read_roles", body.read_roles) if "read_roles" in body.model_fields_set else None
    )
    return project_registry.set_root_members(
        db, user, project, user_ids, roles, read_roles=read_roles
    )


@router.get("/{name}/statistics")
def project_statistics(
    name: str,
    limit: int = Query(5, ge=1, le=25),
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
):
    """Counts plus the LC-15 asset `summary`. The caller's ACTIVE project is
    summarised from its live network (unsaved edits included); any other from
    its saved files, so a peek never switches the active project."""
    from services import project_registry, project_summary

    project_registry.require_user(user)
    project = project_registry.resolve_project(db, user, name)
    src, name = project_registry.project_dir(project), project.name
    ctx = PyPSAService.get_active_context()
    live = ctx.project_uuid == str(project.id)
    if live:
        n = PyPSAService.get_network()
        solver_config = ctx.solver_state.get("solver_config")
    else:
        nc_path = src / "network.nc"
        if not nc_path.exists():
            raise HTTPException(404, f"Project '{name}' not found")
        import pypsa
        # netCDF4/HDF5 share process-global, thread-unsafe state — this transient
        # read must hold the io lock or it races concurrent reads/writes (e.g. a
        # compare-state/results-summary fan-out, or a background solve once that
        # lands) and surfaces as "NetCDF: HDF error". No pypsa lock needed (we
        # never touch the live singleton here).
        with PyPSAService.get_netcdf_io_lock():
            n = pypsa.Network(str(nc_path))
        cfg_path = src / "solver_config.json"
        solver_config = (_solver_config_from_dict(json.loads(cfg_path.read_text()))
                         if cfg_path.exists() else _solver_config_from_dict({}))
    meta = _read_meta(src)
    return {
        "name": name,
        "meta": meta,
        "buses": len(n.buses),
        "generators": len(n.generators),
        "lines": len(n.lines),
        "snapshots": len(n.snapshots),
        "carriers": n.generators.carrier.unique().tolist() if not n.generators.empty else [],
        "summary": project_summary.summarise(
            n, solver_config=solver_config, project_id=str(project.id), project_name=name,
            root=src, live_ctx=ctx if live else None, limit=limit),
    }
