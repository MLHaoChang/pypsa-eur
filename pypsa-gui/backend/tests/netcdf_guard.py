# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Notes every netCDF open, read, write and close the app makes without the lock.

HDF5 is not thread-safe: two threads inside it end the server with a
segmentation fault and no log line. ``conftest`` installs this for the whole
run and fails the test that made one. It notes rather than raises, because a
broad ``except`` in the app would swallow the error. What a test itself opens
is left alone. ``test_netcdf_lock_paths`` checks the same by reading the code;
this also sees a value loaded from a file after its lock was let go.
"""

import functools
import pathlib
import sys

import xarray as xr
from xarray.backends.netCDF4_ import NetCDF4ArrayWrapper, NetCDF4DataStore

from services.pypsa_service import PyPSAService

BACKEND = pathlib.Path(__file__).resolve().parents[1]
GRIDSPINE = BACKEND.parents[1] / "gridspine"
APP = tuple(
    f"{d}/"
    for d in (*(BACKEND / p for p in ("services", "routers", "harness")), GRIDSPINE)
)
NOT_APP = (f"{GRIDSPINE}/tests/",)
# They leave the lock to their caller, so the caller is judged.
HELPERS = {
    "export_network_to_netcdf",
    "import_network_from_netcdf",
    "reserved_buses_in_netcdf",
    "invalid_names_in_netcdf",
    "_network_from_bytes",
}

# The app runs them in a spawned child process, which has its own HDF5 state; a
# test may call one directly. ``test_netcdf_lock_paths`` lists the same ones.
CHILDREN = {
    ("io.py", "_excel_child"),
    ("model_import_worker.py", "run"),
    ("process_uc.py", "_init_worker"),
}

found: list[str] = []


def _app_caller() -> str | None:
    """The innermost frame of this repository, if it is the app's own."""
    frame = sys._getframe(2)
    while frame is not None:
        file, name = frame.f_code.co_filename, frame.f_code.co_name
        if file.startswith(str(BACKEND.parents[1])) and "site-packages" not in file:
            if not file.startswith(APP) or file.startswith(NOT_APP):
                return None
            if (pathlib.Path(file).name, name) in CHILDREN:
                return None
            if name not in HELPERS:
                return f"{pathlib.Path(file).name}:{frame.f_lineno} {name}"
        frame = frame.f_back
    return None


def _watch(owner, name: str) -> None:
    real = getattr(owner, name)

    @functools.wraps(real)
    def watched(*args, **kwargs):
        if not PyPSAService.get_netcdf_io_lock()._is_owned():
            caller = _app_caller()
            if caller is not None:
                found.append(f"{name} in {caller}")
        return real(*args, **kwargs)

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
