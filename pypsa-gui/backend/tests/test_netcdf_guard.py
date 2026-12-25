# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The guard over the whole test run notes what the app does without the netCDF lock."""

import contextlib
import threading

import pytest
import xarray as xr

from services import control_strategy
from services.commercial.settlement_inputs import reserved_buses_in_netcdf
from services.pypsa_service import PyPSAService
from tests import netcdf_guard
from tests import test_netcdf_lock_paths as paths


@pytest.fixture
def saved(tmp_path):
    path = tmp_path / "network.nc"
    xr.Dataset({"x": ("t", [1.0, 2.0])}).to_netcdf(path)
    return path


def _as_app(code: str, **names):
    """Run ``code`` as if it stood in a service."""
    exec(compile(code, control_strategy.__file__, "exec"), names)


def test_what_a_test_opens_itself_is_left_alone(saved):
    with xr.open_dataset(saved) as ds:
        assert ds.x.values.sum() == 3.0
    assert netcdf_guard.take() == []


def test_an_open_and_a_read_of_the_app_without_the_lock_are_noted(saved):
    _as_app(
        "with xr.open_dataset(path) as ds:\n    ds.x.values", xr=xr, path=str(saved)
    )
    noted = netcdf_guard.take()
    assert [n.split()[0] for n in noted] == ["_getitem", "close", "open_dataset"]
    assert all("control_strategy.py" in n for n in noted)


def test_a_value_loaded_after_the_lock_was_let_go_is_noted(saved):
    lock = PyPSAService.get_netcdf_io_lock()
    _as_app(
        "with lock:\n    ds = xr.open_dataset(path)\nds.x.values\nwith lock:\n    ds.close()",
        xr=xr,
        path=str(saved),
        lock=lock,
    )
    assert [n.split()[0] for n in netcdf_guard.take()] == ["_getitem"]


def test_a_write_of_the_app_is_noted_unless_it_holds_the_lock(tmp_path):
    ds, lock = xr.Dataset({"x": ("t", [1.0])}), PyPSAService.get_netcdf_io_lock()
    _as_app("with lock:\n    ds.to_netcdf(path)", ds=ds, lock=lock, path=tmp_path / "a")
    assert netcdf_guard.take() == []
    _as_app("ds.to_netcdf(path)", ds=ds, path=tmp_path / "b")
    assert "to_netcdf" in {n.split()[0] for n in netcdf_guard.take()}


def test_a_helper_is_judged_by_its_caller(saved):
    reserved_buses_in_netcdf(saved)  # this test is its caller
    assert netcdf_guard.take() == []
    _as_app("read(path)", read=reserved_buses_in_netcdf, path=saved)
    assert netcdf_guard.take()


def test_a_function_of_a_child_process_is_left_alone_and_only_that_one(saved):
    code = "def _excel_child(path):\n    read(path)\n_excel_child(path)"
    for rel, noted in (("routers/io.py", False), ("services/io.py", True)):
        exec(
            compile(code, str(netcdf_guard.BACKEND / rel), "exec"),
            {"read": _reader(), "path": saved},
        )
        assert bool(netcdf_guard.take()) is noted, rel


def _reader(file="/a/site-packages/lib.py"):
    """Opens a file as a library would: a frame of this file would end the search."""
    scope = {"xr": xr}
    code = "def read(path):\n    xr.open_dataset(path).close()"
    exec(compile(code, file, "exec"), scope)
    return scope["read"]


def test_a_frame_of_python_itself_does_not_hide_the_app(saved, monkeypatch):
    """In CI Python lies inside the repository, under ``.pixi``."""
    python = str(netcdf_guard.BACKEND.parents[1] / ".pixi/envs/test/lib/")
    monkeypatch.setattr(netcdf_guard, "PYTHON", (python,))
    _as_app("read(path)", read=_reader(f"{python}/contextlib.py"), path=saved)
    assert netcdf_guard.take()


def test_python_itself_is_known_where_it_is_installed():
    assert contextlib.__file__.startswith(netcdf_guard.PYTHON)


def test_another_thread_is_named(saved):
    run = threading.Thread(
        target=_as_app,
        args=("read(path)",),
        kwargs={"read": _reader(), "path": saved},
        name="late",
    )
    run.start()
    run.join()
    assert (
        all(n.endswith(" on late") for n in netcdf_guard.found) and netcdf_guard.take()
    )


@contextlib.contextmanager
def _held_elsewhere():
    """The lock in the hands of another thread, as one left by an earlier test."""
    held, let_go = threading.Event(), threading.Event()

    def hold():
        with PyPSAService.get_netcdf_io_lock():
            held.set()
            let_go.wait(30)

    thread = threading.Thread(target=hold)
    thread.start()
    assert held.wait(30)
    try:
        yield let_go
    finally:
        let_go.set()
        thread.join(30)


@pytest.mark.parametrize("access", ["open", "write", "value", "close"])
def test_what_a_test_does_itself_waits_for_the_lock(saved, tmp_path, access):
    ds, new = xr.open_dataset(saved), xr.Dataset({"x": ("t", [1.0])})
    run = {
        "open": lambda: xr.open_dataset(saved).close(),
        "write": lambda: new.to_netcdf(tmp_path / "new.nc"),
        "value": lambda: ds.x.values,
        "close": ds.close,
    }[access]
    done = threading.Event()
    thread = threading.Thread(target=lambda: (run(), done.set()))
    with _held_elsewhere() as let_go:
        thread.start()
        assert not done.wait(0.3)
        let_go.set()
        assert done.wait(30)
    thread.join(30)
    ds.close()
    assert netcdf_guard.take() == []


def test_a_thread_that_holds_the_lock_already_goes_on(saved):
    with PyPSAService.get_netcdf_io_lock(), xr.open_dataset(saved) as ds:
        assert ds.x.values.sum() == 3.0
    assert netcdf_guard.take() == []


def test_a_lock_that_is_never_let_go_fails_the_test_and_does_not_hang_it(
    saved, monkeypatch
):
    monkeypatch.setattr(netcdf_guard, "LOCK_WAIT_S", 0.1)
    with _held_elsewhere():
        xr.open_dataset(saved)  # goes on without the lock, as before
    with pytest.raises(AssertionError, match="0.1 s for the netCDF lock"):
        netcdf_guard.check()


def test_the_lock_is_let_go_when_the_access_fails(tmp_path):
    with pytest.raises(FileNotFoundError):
        xr.open_dataset(tmp_path / "none.nc")
    assert not PyPSAService.get_netcdf_io_lock()._is_owned()


def test_the_exceptions_are_those_of_the_check_by_reading():
    def rows(why):
        return {
            (rel, name) for (rel, name, _what), w in paths.ALLOWED.items() if w == why
        }

    assert rows(paths.CHILD) == netcdf_guard.CHILDREN
    assert {name for _rel, name in rows(paths.HELPER)} == netcdf_guard.HELPERS


def test_a_test_with_a_note_fails(saved, request):
    assert "netcdf_under_the_lock" in request.fixturenames  # it calls ``check``
    _as_app("read(path)", read=_reader(), path=saved)
    with pytest.raises(AssertionError, match="control_strategy.py"):
        netcdf_guard.check()
    netcdf_guard.check()  # noted once
