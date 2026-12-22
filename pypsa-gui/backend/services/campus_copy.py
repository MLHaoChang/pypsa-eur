"""Copy a project's grid study to another project folder: Save As, Save a Copy and a new scenario (E7-05).

What travels is said in one place, `project_contents`: the campus files and the two run folders, less what stays
behind (the uploaded grid-code documents, the PSS/E, PowerFactory and EMT hand-off files).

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
    "The grid study was not copied: a grid study is running. Copy the project again when it has finished, "
    "or run the grid study in the copy."
)
FAILED = "The grid study was not copied: its files could not be written. Run the grid study in the copy."
#: In place of the bundle status files, which name folders the copy does not hold.
BUNDLES_LEFT = "The hand-off files stay with the project this one was copied from. Run the grid study again to write them here."
_BUNDLE_STATUS = ("psse_status.json", "powerfactory_status.json")


class GridStudyNotCopied(RuntimeError):
    """`str(exc)` is a sentence for the user; the destination holds no grid study. `busy`: a study was running."""

    @property
    def busy(self) -> bool:
        return str(self) == BUSY


@contextmanager
def _idle(*campus_dirs: Path):
    """Hold every folder's run lock, or raise at once when a run or a joint optimisation has one."""
    from services import campus_electrical_service as ce

    held = []
    try:
        for d in sorted(set(campus_dirs)):
            lock = ce._lock(d / "run")
            if not lock.acquire(blocking=False):
                raise GridStudyNotCopied(BUSY)
            held.append(lock)
            if ce._record_running(ce._MILP_JOBS.get(str(d))):
                raise GridStudyNotCopied(BUSY)
        yield
    finally:
        for lock in held:
            lock.release()


def _relative(op: str) -> tuple[PC.Entry, ...]:
    return PC.entries(op, group=PC.CAMPUS)


def _stage(src: Path, staged: Path, op: str) -> None:
    for e in _relative(op):
        rel = PurePosixPath(e.path).relative_to(SUBDIR)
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
    """The two network files hold the same network: byte for byte, or every table and attribute but its name."""
    from services import campus_electrical_service as ce

    if ce._file_digest(a) == ce._file_digest(b):
        return True
    import numpy as np
    import xarray as xr

    def attrs(ds):
        return {k: v for k, v in ds.attrs.items() if k != "network_name"}

    with ce._netcdf_lock(), xr.open_dataset(a) as x, xr.open_dataset(b) as y:
        ax, ay = attrs(x), attrs(y)
        return (
            set(x.variables) == set(y.variables)
            and all(x[v].variable.identical(y[v].variable) for v in x.variables)
            and set(ax) == set(ay)
            and all(np.array_equal(ax[k], ay[k]) for k in ax)
        )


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
        path.write_text(json.dumps(m, indent=2))
    # The joint optimisation records the digest of the run's manifest it was made from.
    basis_file = staged / ce.MILP_SUBDIR / ce.MILP_BASIS_FILE
    if basis_file.is_file():
        basis = json.loads(basis_file.read_text())
        if basis.get("inputs", {}).get(ce.cs.CAMPUS_MANIFEST) == was:
            basis["inputs"][ce.cs.CAMPUS_MANIFEST] = ce._sha256_file(manifest)
            basis_file.write_text(json.dumps(basis))
    for name in _BUNDLE_STATUS:
        (staged / "run" / name).write_text(json.dumps({"skipped": BUNDLES_LEFT}))


def _swap(staged: Path, aside: Path, d: Path, op: str) -> None:
    """Take the destination's carried files out and put the staged ones in; on a failure `d` holds neither."""
    for e in _relative(op):
        rel = PurePosixPath(e.path).relative_to(SUBDIR)
        if (d / rel).exists() or (d / rel).is_symlink():
            (aside / rel).parent.mkdir(parents=True, exist_ok=True)
            os.replace(d / rel, aside / rel)
    placed: list[Path] = []
    try:
        for e in _relative(op):
            rel = PurePosixPath(e.path).relative_to(SUBDIR)
            if (staged / rel).exists():
                (d / rel).parent.mkdir(parents=True, exist_ok=True)
                os.replace(staged / rel, d / rel)
                placed.append(d / rel)
    except OSError:
        for path in placed:
            shutil.rmtree(path) if path.is_dir() else path.unlink(missing_ok=True)
        raise


def copy_grid_study(src: Path, dst: Path, *, op: str) -> None:
    """Make `dst`'s grid study a copy of `src`'s, for `op` (SAVE_AS or FORK). A source without one leaves `dst`
    without one. Raises `GridStudyNotCopied`, with nothing of either study left in `dst`, except that a study
    running in `dst` is left alone. The network must be in `dst` already."""
    from services import campus_electrical_service as ce

    src, dst = Path(src), Path(dst)
    s, d = src / SUBDIR, dst / SUBDIR
    if (
        not ce.CAMPUS_AVAILABLE
        or s.resolve() == d.resolve()
        or not (s.is_dir() or d.is_dir())
    ):
        return
    stamp = f"{os.getpid()}-{time.time_ns()}"
    staged, aside = (dst / f".{SUBDIR}.{part}-{stamp}" for part in ("new", "old"))
    with _idle(d):
        try:
            staged.mkdir()
            aside.mkdir()
            try:
                with _idle(s):
                    if s.is_dir() and not s.is_symlink():
                        _stage(s, staged, op)
                        _bind(src, dst, staged)
            except BaseException:
                shutil.rmtree(staged)
                staged.mkdir()
                _swap(staged, aside, d, op)
                raise
            _swap(staged, aside, d, op)
        except GridStudyNotCopied:
            raise
        except Exception as exc:  # noqa: BLE001 - the caller tells the user; the reason is logged
            logger.exception("grid study not copied: %s to %s", src, dst)
            raise GridStudyNotCopied(FAILED) from exc
        finally:
            for left in (staged, aside):
                shutil.rmtree(left, ignore_errors=True)
