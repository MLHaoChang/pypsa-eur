# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Notes every netCDF open, read, write and close the app makes without the lock.

HDF5 is not thread-safe: two threads inside it end the server with a
segmentation fault and no log line. ``conftest`` installs this for the whole
run and fails the test that made one. It notes rather than raises, because a
broad ``except`` in the app would swallow the error.

Every watched call then takes the lock itself, a test's own included. A test
writes a file without it, and a thread left over from an earlier test can be
reading another under the lock at that moment: nobody breaks the rule, and the
run ends. A call never waits longer than ``LOCK_WAIT_S``: it then goes on
without the lock, and the test fails with that reason.

``test_netcdf_lock_paths`` checks the same by reading the code;
this also sees a value loaded from a file after its lock was let go.

It does not see ``netCDF4.Dataset`` or h5py used directly, a read on a dask
worker thread, or a file that the garbage collector closes. An access on a
thread that outlives its test is charged to the test that runs by then, so the
note names the thread.
"""

import functools
import pathlib
import sys
import threading

import xarray as xr
from xarray.backends.netCDF4_ import NetCDF4ArrayWrapper, NetCDF4DataStore

from services.pypsa_service import PyPSAService

BACKEND = pathlib.Path(__file__).resolve().parents[1]
GRIDSPINE = BACKEND.parents[1] / "gridspine"
APP = tuple(
    f"{d}/"
    for d in (*(BACKEND / p for p in ("services", "routers", "harness")), GRIDSPINE)
)
# They leave the lock to their caller, so the caller is judged.
HELPERS = {
    "export_network_to_netcdf",
    "import_network_from_netcdf",
    "reserved_buses_in_netcdf",
    "invalid_names_in_netcdf",
    "_network_from_bytes",
}

# The app runs them in a spawned child process, which has its own HDF5 state; a
# test may call one directly. Same rows as in ``test_netcdf_lock_paths``.
CHILDREN = {
    ("services/profile_gen/cutout_cache.py", "_atlite_month_downloader"),
    ("routers/io.py", "_excel_child"),
    ("services/model_import_worker.py", "run"),
    ("services/solver/process_uc.py", "_init_worker"),
}
# Python itself: in CI it is installed inside the repository, under ``.pixi``.
PYTHON = tuple(f"{prefix}/" for prefix in {sys.prefix, sys.base_prefix})

#: Far beyond any read or write of a test.
LOCK_WAIT_S = 120.0

found: list[str] = []


def _app_caller() -> str | None:
    """The innermost frame of this repository, if it is the app's own."""
    frame = sys._getframe(2)
    while frame is not None:
        file, name = frame.f_code.co_filename, frame.f_code.co_name
        if file.startswith(str(BACKEND.parents[1])) and not file.startswith(PYTHON):
            if not file.startswith(APP):
                return None
            if (file.removeprefix(f"{BACKEND}/"), name) in CHILDREN:
                return None
            if name not in HELPERS:
                return f"{pathlib.Path(file).name}:{frame.f_lineno} {name}"
        frame = frame.f_back
    return None


def _watch(owner, name: str) -> None:
    real = getattr(owner, name)

    @functools.wraps(real)
    def watched(*args, **kwargs):
        lock = PyPSAService.get_netcdf_io_lock()
        if not lock._is_owned():
            caller = _app_caller()
            if caller is not None:
                thread = threading.current_thread()
                on = "" if thread is threading.main_thread() else f" on {thread.name}"
                found.append(f"{name} in {caller}{on}")
        held = lock.acquire(timeout=LOCK_WAIT_S)
        if not held:
            found.append(f"{name} after waiting {LOCK_WAIT_S:g} s for the netCDF lock")
        try:
            return real(*args, **kwargs)
        finally:
            if held:
                lock.release()

    setattr(owner, name, watched)


def install() -> None:
    _watch(xr, "open_dataset")
    _watch(xr.Dataset, "to_netcdf")
    _watch(NetCDF4ArrayWrapper, "_getitem")
    _watch(NetCDF4DataStore, "close")


def take() -> list[str]:
    """What was noted since the last call, once each."""
    out = sorted(set(found))
    found.clear()
    return out


def check() -> None:
    """Fail when anything was noted since the last call."""
    unlocked = take()
    assert not unlocked, (
        f"netCDF used without PyPSAService.get_netcdf_io_lock(): {unlocked}. HDF5 is "
        "not thread-safe: two threads in it at once end the server without a log line."
    )
