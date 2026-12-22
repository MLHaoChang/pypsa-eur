"""Copy a project's grid study to another project folder: Save As, Save a Copy and a new scenario (E7-05).

What travels is said in one place, `project_contents`: the campus files and the two run folders, less what stays
behind (the uploaded grid-code documents, the PSS/E, PowerFactory and EMT hand-off files).

Every file keeps its time: some checks tell an old result by it.

The copy is one set. It is built beside the destination and swapped in, so a failure leaves none of it, and the
destination never keeps its own old study beside the network that replaced its own.

A run is judged current by the digest of the network file it read (`campus_electrical_service._stale`). A save
writes that file again under the new name, so the copy's digest is another one with the same contents. The copied
run is bound to the new file only when the run was current in the source and the two files hold the same network;
otherwise the recorded digest stays, and the copy reads out of date.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import time
from contextlib import contextmanager
from pathlib import Path, PurePosixPath

from services import project_contents as PC

logger = logging.getLogger(__name__)

SUBDIR = "campus_electrical"
NETWORK_FILE = "network.nc"
RUN_DIRS = ("run", "run_milp")

BUSY = (
    "The grid study was not copied, because a grid study is running or being copied. Save the copy again when it "
    "has finished."
)
FAILED = (
    "The grid study was not copied: its files could not be written. Save the copy again. If that fails too, draft "
    "the campus file in the copy and run the grid study there."
)
NOT_REMOVED = (
    "The grid study of the project saved over is still there: it is running, or its files could not be removed. "
    "Draft the campus file and run the grid study again before you use its results."
)
#: The status of a hand-off the original has files of, and the copy does not.
BUNDLES_LEFT = "The hand-off files stay with the project this one was copied from. Run the grid study again to write them here."
_BUNDLES = {"psse": "psse_status.json", "powerfactory": "powerfactory_status.json"}


class GridStudyNotCopied(RuntimeError):
    """`str(exc)` is a sentence for the user. The destination holds no grid study, or its own when that one is
    running. `busy`: one of the two was in use."""

    def __init__(self, *, busy: bool = False) -> None:
        super().__init__(BUSY if busy else FAILED)
        self.busy = busy


@contextmanager
def _idle(*campus_dirs: Path):
    """Hold every folder's run lock, or raise at once when a run or a joint optimisation has one."""
    from services import campus_electrical_service as ce

    held = []
    try:
        for d in sorted(set(campus_dirs)):
            lock = ce._lock(d / "run")
            if not lock.acquire(blocking=False):
                raise GridStudyNotCopied(busy=True)
            held.append(lock)
            if ce._record_running(ce._MILP_JOBS.get(str(d))):
                raise GridStudyNotCopied(busy=True)
        yield
    finally:
        for lock in held:
            lock.release()


def _carried(op: str) -> list[tuple[PC.Entry, PurePosixPath]]:
    """The table's grid study entries for ``op``, each with its path inside the campus folder."""
    return [
        (e, PurePosixPath(e.path).relative_to(SUBDIR))
        for e in PC.entries(op, group=PC.CAMPUS)
    ]


def _stage(src: Path, staged: Path, op: str) -> None:
    for e, rel in _carried(op):
        source = src / rel
        if source.is_symlink():
            continue
        if e.kind == PC.DIR:
            if source.is_dir():
                skip = PC.skipped(e.path, op)
                shutil.copytree(
                    source,
                    staged / rel,
                    symlinks=True,
                    ignore=lambda d, names, top=source, skip=skip: [
                        n
                        for n in names
                        if (Path(d) == top and n in skip) or (Path(d) / n).is_symlink()
                    ],
                )
        elif source.is_file():
            (staged / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, staged / rel)


def same_network(a: Path, b: Path) -> bool:
    """The two network files hold the same network: byte for byte, or every table, coordinate and attribute (an
    empty value equals an empty one) but the network's name. A file that cannot be read is no proof: False."""
    from services import campus_electrical_service as ce

    if ce._file_digest(a) == ce._file_digest(b):
        return True
    import xarray as xr

    try:
        with ce._netcdf_lock(), xr.open_dataset(a) as x, xr.open_dataset(b) as y:
            for ds in (x, y):
                ds.attrs.pop("network_name", None)
            return bool(x.identical(y))
    except (
        OSError,
        ValueError,
        RuntimeError,
    ):  # netCDF reports a damaged block as RuntimeError
        logger.warning(
            "network files %s and %s could not be compared", a, b, exc_info=True
        )
        return False


def _rewrite(path: Path, content: dict, indent: int | None = None) -> None:
    """Write ``content`` and keep the file's time: the app shows a manifest's as "run at"."""
    st = path.stat()
    path.write_text(json.dumps(content, indent=indent))
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))


def _keep_island_time(src: Path, dst: Path) -> None:
    """Give the copied island settings the original's time. They count as newer or older than the run by their
    file time (`run_actions._island_newer`), and a scenario writes them again."""
    from services.adequacy.island_config import SIDECAR_NAME

    a, b = src / SIDECAR_NAME, dst / SIDECAR_NAME
    if a.is_file() and b.is_file() and a.read_bytes() == b.read_bytes():
        st = a.stat()
        os.utime(b, ns=(st.st_atime_ns, st.st_mtime_ns))


def _bundle_status(run: Path, folder: str, name: str) -> dict:
    """The copy's status of one kind of hand-off files: they stayed behind when ``run`` has any, else why the
    run wrote none, in its own words."""
    from services import campus_electrical_service as ce

    if ce._psse_bundle_dirs(run / folder):
        return {"skipped": BUNDLES_LEFT}
    try:
        status = json.loads((run / name).read_text())
    except (OSError, ValueError):
        return {}
    if not isinstance(status, dict):
        return {}
    return {k: status[k] for k in ("skipped", "error") if status.get(k)}


def _bind(src: Path, dst: Path, staged: Path) -> None:
    """Point the copied run at the destination's network file (see the module docstring)."""
    from services import campus_electrical_service as ce

    manifest = staged / "run" / ce.cs.CAMPUS_MANIFEST
    if not manifest.is_file():
        return
    was = ce._sha256_file(manifest)
    ran_on = json.loads(manifest.read_text()).get("network_sha256")
    nc, new = src / NETWORK_FILE, dst / NETWORK_FILE
    current = (
        nc.is_file()
        and new.is_file()
        and ce._file_digest(nc) == ran_on
        and same_network(nc, new)
    )
    for name in RUN_DIRS:
        path = staged / name / ce.cs.CAMPUS_MANIFEST
        if not path.is_file():
            continue
        m = json.loads(path.read_text())
        m["network_path"] = str(
            dst / Path(str(m.get("network_path") or NETWORK_FILE)).name
        )
        if current and m.get("network_sha256") == ran_on:
            m["network_sha256"] = ce._file_digest(new)
        _rewrite(path, m, indent=2)
    # The joint optimisation records the digest of the run's manifest it was made from.
    basis_file = staged / ce.MILP_SUBDIR / ce.MILP_BASIS_FILE
    if basis_file.is_file():
        basis = json.loads(basis_file.read_text())
        if basis.get("inputs", {}).get(ce.cs.CAMPUS_MANIFEST) == was:
            basis["inputs"][ce.cs.CAMPUS_MANIFEST] = ce._sha256_file(manifest)
            _rewrite(basis_file, basis)
    for folder, name in _BUNDLES.items():
        status = _bundle_status(src / SUBDIR / "run", folder, name)
        if status:
            (staged / "run" / name).write_text(json.dumps(status))


def _remove(path: Path) -> None:
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)


def _clear(d: Path, op: str) -> None:
    """Take the carried files out of ``d``, and a run's backup, which the next grid run would put back. One that
    cannot be removed does not keep the others: the first failure is raised at the end."""
    from services import campus_electrical_service as ce

    failed: list[OSError] = []
    for rel in (*(rel for _, rel in _carried(op)), ce._RUN_BACKUP):
        try:
            _remove(d / rel)
        except OSError as exc:
            failed.append(exc)
    if failed:
        raise failed[0]


def _place(staged: Path, d: Path, op: str) -> None:
    for _, rel in _carried(op):
        if (staged / rel).exists():
            (d / rel).parent.mkdir(parents=True, exist_ok=True)
            os.replace(staged / rel, d / rel)


def clear_grid_study(dst: Path, *, op: str) -> None:
    """Take the grid study out of a project another network is saved over. Raises like `copy_grid_study`."""
    copy_grid_study(None, dst, op=op)


def copy_grid_study(src: Path | None, dst: Path, *, op: str, source=None) -> None:
    """Make `dst`'s grid study a copy of `src`'s, for `op` (SAVE_AS or FORK). A source without one, or no source,
    leaves `dst` without one. Raises `GridStudyNotCopied`, with nothing of either study left in `dst`, except that
    a study running in `dst` is left alone. The network and the island settings must be in `dst` already.

    `source` is the project row of `src`: with it, the record that applied converter settings wait for a solve is
    read once first, which drops it when the solve has been made (`campus_island_tuning.applied_record`)."""
    from services import campus_electrical_service as ce

    dst = Path(dst)
    s, d = Path(src) / SUBDIR if src else None, dst / SUBDIR
    has = s is not None and s.is_dir()
    if (
        not ce.CAMPUS_AVAILABLE
        or not (has or d.is_dir())
        or (has and s.resolve() == d.resolve())
    ):
        return
    staged = dst / f".{SUBDIR}.new-{os.getpid()}-{time.time_ns()}"
    with _idle(d):
        try:
            if has:
                staged.mkdir()
                with _idle(s):
                    if s.is_symlink():
                        raise OSError(f"{s} is a link")
                    if source is not None:
                        from services.campus_island_tuning import applied_record

                        applied_record(source)
                    _stage(s, staged, op)
                    _bind(Path(src), dst, staged)
                    _keep_island_time(Path(src), dst)
            _clear(d, op)
            if has:
                _place(staged, d, op)
        except Exception as exc:  # the caller tells the user; the reason is logged
            try:
                _clear(d, op)
            except OSError:
                logger.exception("grid study not removed from %s", dst)
            if isinstance(exc, GridStudyNotCopied):
                raise
            logger.exception("grid study not copied: %s to %s", src, dst)
            raise GridStudyNotCopied() from exc
        finally:
            shutil.rmtree(staged, ignore_errors=True)
