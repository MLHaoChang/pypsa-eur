# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""expert-catalogue 11: every time-series write path runs the catalogue range
check (`ranges.problem`) and refuses with the static-write kind and text.
A value equal to the stored one is never refused (C8, R4); restores never check (R5)."""
from __future__ import annotations

import asyncio
import io

import pandas as pd
import pypsa
import pytest
from fastapi import HTTPException, UploadFile

import routers.network as N
from services import chat_tools
from services.asset_schema import ranges
from services.pypsa_service import PyPSAService


def _net():
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=3, freq="h"))
    n.add("Bus", "b")
    n.add("StorageUnit", "s", bus="b", p_nom=10.0, max_hours=2.0)
    n.add("Store", "st", bus="b", e_nom=10.0)
    PyPSAService.set_network(n)
    return n


def _idx(n):
    return [str(x) for x in n.snapshots]


def _assert_refused(exc, cls, field):
    d = exc.value.detail
    assert exc.value.status_code == 422
    assert d["error_kind"] == ranges.ERROR_KIND == "value_out_of_range"
    assert d["component"] == cls and d["field"] == field
    assert d["message"] == ranges.problem(cls, field, float(d["value"]))


def _csv(n, col, vals):
    df = pd.DataFrame({col: vals}, index=n.snapshots)
    df.index.name = "timestamp"
    return df.to_csv()


def test_put_timeseries_refuses_out_of_range():
    n = _net()
    with pytest.raises(HTTPException) as e:
        N.set_timeseries("storage_units", "standing_loss",
                         {"index": _idx(n), "columns": ["s"], "data": [[0.0], [1.5], [0.0]]})
    _assert_refused(e, "StorageUnit", "standing_loss")
    assert "standing_loss" not in PyPSAService.get_network().storage_units_t or \
        PyPSAService.get_network().storage_units_t["standing_loss"].empty


def test_put_timeseries_refuses_zero_efficiency_dispatch():
    n = _net()
    with pytest.raises(HTTPException) as e:
        N.set_timeseries("storage_units", "efficiency_dispatch",
                         {"index": _idx(n), "columns": ["s"], "data": [[0.9], [0.0], [0.9]]})
    _assert_refused(e, "StorageUnit", "efficiency_dispatch")


def test_put_timeseries_in_range_still_writes():
    n = _net()
    N.set_timeseries("stores", "standing_loss",
                     {"index": _idx(n), "columns": ["st"], "data": [[0.0], [0.5], [1.0]]})
    assert PyPSAService.get_network().stores_t.standing_loss["st"].to_list() == [0.0, 0.5, 1.0]


def test_put_timeseries_unchanged_out_of_range_value_is_not_refused():
    """C8/R4: a stored bad cell sent back as it was is no change."""
    n = _net()
    n.stores_t["standing_loss"] = pd.DataFrame({"st": [0.0, 1.5, 0.0]}, index=n.snapshots)
    N.set_timeseries("stores", "standing_loss",
                     {"index": _idx(n), "columns": ["st"], "data": [[0.0], [1.5], [0.0]]})
    with pytest.raises(HTTPException):  # a changed bad cell is still refused
        N.set_timeseries("stores", "standing_loss",
                         {"index": _idx(n), "columns": ["st"], "data": [[0.0], [2.0], [0.0]]})


def test_profile_upload_path_refuses_and_writes_nothing():
    n = _net()
    before = dict(N._user_ts)
    bad = pd.DataFrame({"s": [0.9, 0.0, 0.9]}, index=n.snapshots)
    with pytest.raises(HTTPException) as e:
        N._apply_profile_upload(n, "storage_units", "efficiency_dispatch", "StorageUnit", bad)
    _assert_refused(e, "StorageUnit", "efficiency_dispatch")
    assert dict(N._user_ts) == before


def test_csv_upload_timeseries_route_refuses_and_writes_nothing():
    n = _net()
    before = dict(N._user_ts)
    up = UploadFile(filename="x.csv", file=io.BytesIO(_csv(n, "st", [0.0, 3.0, 0.0]).encode()))
    with pytest.raises(HTTPException) as e:
        asyncio.run(N.upload_timeseries("stores", "standing_loss", up))
    _assert_refused(e, "Store", "standing_loss")
    assert dict(N._user_ts) == before


def test_chat_upload_timeseries_tool_refuses():
    n = _net()
    with pytest.raises(HTTPException) as e:
        chat_tools.upload_timeseries("stores", "st", "standing_loss", _csv(n, "st", [0.0, 3.0, 0.0]))
    _assert_refused(e, "Store", "standing_loss")


def test_restore_never_checks():
    """R5: `_restore_user_ts` reloads a stored series without the range check."""
    import inspect
    from services import user_timeseries as U
    assert "_reject_out_of_range_timeseries" not in inspect.getsource(U._restore_user_ts)
    n = _net()
    key = ("stores", "standing_loss", "st")
    N._user_ts[key] = pd.Series([0.0, 1.5, 0.0], index=n.snapshots)
    try:
        U._reapply_user_ts_to_network(n)
    finally:
        N._user_ts.pop(key, None)
