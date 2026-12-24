# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The guard over the whole test run notes what the app does without the netCDF lock."""

import pytest
import xarray as xr

from services import control_strategy
from services.commercial.settlement_inputs import reserved_buses_in_netcdf
from services.pypsa_service import PyPSAService
from tests import netcdf_guard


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
