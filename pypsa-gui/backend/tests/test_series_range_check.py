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
from services.asset_schema import ranges
from services.pypsa_service import PyPSAService
from tests.test_workflow_tools import baseline  # noqa: F401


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
    shown = d["value"]
    value = {"infinity": float("inf"), "minus infinity": float("-inf")}.get(shown)
    assert d["message"] == ranges.problem(
        cls, field, float(shown) if value is None else value
    )


def _csv(n, col, vals):
    df = pd.DataFrame({col: vals}, index=n.snapshots)
    df.index.name = "timestamp"
    return df.to_csv()


def test_put_timeseries_refuses_out_of_range():
    n = _net()
    with pytest.raises(HTTPException) as e:
        N.set_timeseries(
            "storage_units",
            "standing_loss",
            {"index": _idx(n), "columns": ["s"], "data": [[0.0], [1.5], [0.0]]},
        )
    _assert_refused(e, "StorageUnit", "standing_loss")
    assert (
        "standing_loss" not in PyPSAService.get_network().storage_units_t
        or PyPSAService.get_network().storage_units_t["standing_loss"].empty
    )


def test_put_timeseries_refuses_zero_efficiency_dispatch():
    n = _net()
    with pytest.raises(HTTPException) as e:
        N.set_timeseries(
            "storage_units",
            "efficiency_dispatch",
            {"index": _idx(n), "columns": ["s"], "data": [[0.9], [0.0], [0.9]]},
        )
    _assert_refused(e, "StorageUnit", "efficiency_dispatch")


def test_put_timeseries_in_range_still_writes():
    n = _net()
    N.set_timeseries(
        "stores",
        "standing_loss",
        {"index": _idx(n), "columns": ["st"], "data": [[0.0], [0.5], [1.0]]},
    )
    assert PyPSAService.get_network().stores_t.standing_loss["st"].to_list() == [
        0.0,
        0.5,
        1.0,
    ]


def test_put_timeseries_unchanged_out_of_range_value_is_not_refused():
    """C8/R4: a stored bad cell sent back as it was is no change."""
    n = _net()
    n.stores_t["standing_loss"] = pd.DataFrame(
        {"st": [0.0, 1.5, 0.0]}, index=n.snapshots
    )
    N.set_timeseries(
        "stores",
        "standing_loss",
        {"index": _idx(n), "columns": ["st"], "data": [[0.0], [1.5], [0.0]]},
    )
    with pytest.raises(HTTPException):  # a changed bad cell is still refused
        N.set_timeseries(
            "stores",
            "standing_loss",
            {"index": _idx(n), "columns": ["st"], "data": [[0.0], [2.0], [0.0]]},
        )


def test_profile_upload_path_refuses_and_writes_nothing():
    n = _net()
    before = dict(N._user_ts)
    bad = pd.DataFrame({"s": [0.9, 0.0, 0.9]}, index=n.snapshots)
    with pytest.raises(HTTPException) as e:
        N._apply_profile_upload(
            n, "storage_units", "efficiency_dispatch", "StorageUnit", bad
        )
    _assert_refused(e, "StorageUnit", "efficiency_dispatch")
    assert dict(N._user_ts) == before


def test_csv_upload_timeseries_route_refuses_and_writes_nothing():
    n = _net()
    before = dict(N._user_ts)
    up = UploadFile(
        filename="x.csv", file=io.BytesIO(_csv(n, "st", [0.0, 3.0, 0.0]).encode())
    )
    with pytest.raises(HTTPException) as e:
        asyncio.run(N.upload_timeseries("stores", "standing_loss", up))
    _assert_refused(e, "Store", "standing_loss")
    assert dict(N._user_ts) == before


def test_chat_upload_timeseries_tool_refuses_through_dispatch(baseline):  # noqa: F811
    from harness.loop import dispatch_tool_call
    from harness.session import ChatSession

    n = PyPSAService.get_network()
    n.add("Store", "st_rc", bus=n.buses.index[0], e_nom=10.0)
    csv = "timestamp,st_rc\n" + "".join(f"{t},3.0\n" for t in n.snapshots[:3])
    session = ChatSession()
    frames = []
    for event, data in dispatch_tool_call(
        session,
        {
            "id": "r1",
            "name": "upload_timeseries",
            "input": {
                "component": "stores",
                "name": "st_rc",
                "attribute": "standing_loss",
                "csv_content": csv,
            },
        },
        [],
        guided=True,
    ):
        frames.append((event, data))
        if event == "tool_pending_confirmation":
            session.record_decision(data["confirmation_token"], "approve")
    errors = [d for e, d in frames if e == "tool_error"]
    assert [d["error_kind"] for d in errors] == ["value_out_of_range"], frames


def test_restore_never_checks():
    """R5: `_restore_user_ts` reloads a stored series without the range check."""
    import inspect
    from services import user_timeseries as U

    assert "_reject_out_of_range_timeseries" not in inspect.getsource(
        U._restore_user_ts
    )
    n = _net()
    key = ("stores", "standing_loss", "st")
    N._user_ts[key] = pd.Series([0.0, 1.5, 0.0], index=n.snapshots)
    try:
        U._reapply_user_ts_to_network(n)
    finally:
        N._user_ts.pop(key, None)


def test_unchanged_skip_pins_each_cell():
    """A bad value stored at another hour is not 'unchanged' (per-cell compare)."""
    n = _net()
    n.stores_t["standing_loss"] = pd.DataFrame(
        {"st": [0.0, 1.5, 0.0]}, index=n.snapshots
    )
    with pytest.raises(HTTPException) as e:
        N.set_timeseries(
            "stores",
            "standing_loss",
            {"index": _idx(n), "columns": ["st"], "data": [[1.5], [0.0], [0.0]]},
        )
    _assert_refused(e, "Store", "standing_loss")


def test_legacy_unchanged_cell_not_refused_on_csv_and_profile_upload():
    n = _net()
    n.stores_t["standing_loss"] = pd.DataFrame(
        {"st": [0.0, 1.5, 0.0]}, index=n.snapshots
    )
    same = pd.DataFrame({"st": [0.0, 1.5, 0.0]}, index=n.snapshots)
    N._apply_profile_upload(n, "stores", "standing_loss", "Store", same)
    up = UploadFile(
        filename="x.csv", file=io.BytesIO(_csv(n, "st", [0.0, 1.5, 0.0]).encode())
    )
    asyncio.run(N.upload_timeseries("stores", "standing_loss", up))


def _multi_net():
    n = pypsa.Network()
    hours = pd.date_range("2030-01-01", periods=3, freq="h")
    n.set_snapshots(pd.MultiIndex.from_product([[2030, 2040], hours]))
    n.set_investment_periods([2030, 2040])
    n.add("Bus", "b")
    n.add("Store", "st", bus="b", e_nom=10.0)
    PyPSAService.set_network(n)
    return n, hours


def test_multi_period_flat_upload_in_range_succeeds_on_both_paths():
    n, hours = _multi_net()
    n.stores_t["standing_loss"] = pd.DataFrame({"st": [0.1] * 6}, index=n.snapshots)
    flat = pd.DataFrame({"st": [0.2, 0.3, 0.4]}, index=hours)
    N._apply_profile_upload(n, "stores", "standing_loss", "Store", flat)
    flat.index.name = "timestamp"
    up = UploadFile(filename="x.csv", file=io.BytesIO(flat.to_csv().encode()))
    asyncio.run(N.upload_timeseries("stores", "standing_loss", up))


def test_multi_period_unchanged_bad_cell_not_refused_changed_one_is():
    n, hours = _multi_net()
    n.stores_t["standing_loss"] = pd.DataFrame(
        {"st": [0.0, 1.5, 0.0] * 2}, index=n.snapshots
    )
    same = pd.DataFrame({"st": [0.0, 1.5, 0.0]}, index=hours)
    N._apply_profile_upload(n, "stores", "standing_loss", "Store", same)
    changed = pd.DataFrame({"st": [0.0, 2.5, 0.0]}, index=hours)
    with pytest.raises(HTTPException) as e:
        N._apply_profile_upload(n, "stores", "standing_loss", "Store", changed)
    _assert_refused(e, "Store", "standing_loss")
    changed.index.name = "timestamp"
    up = UploadFile(filename="x.csv", file=io.BytesIO(changed.to_csv().encode()))
    with pytest.raises(HTTPException) as e:
        asyncio.run(N.upload_timeseries("stores", "standing_loss", up))
    _assert_refused(e, "Store", "standing_loss")


@pytest.mark.parametrize("attr", ["ramp_limit_up", "ramp_limit_down"])
@pytest.mark.parametrize("bad", [float("inf"), float("-inf")])
def test_infinite_ramp_limit_series_is_refused(attr, bad):
    """The non-finite gate lets inf through where the engine default is NaN; the
    range check refuses it here, as it does on a static write."""
    n = _net()
    n.add("Generator", "g", bus="b", p_nom=10.0)
    with pytest.raises(HTTPException) as e:
        N.set_timeseries(
            "generators",
            attr,
            {"index": _idx(n), "columns": ["g"], "data": [[0.5], [bad], [0.5]]},
        )
    _assert_refused(e, "Generator", attr)


def test_unchanged_cells_matches_period_cells_on_a_multi_period_store():
    """A (period, timestep) upload is compared with the same (period, timestep)."""
    from services.user_timeseries import _unchanged_cells

    n, _ = _multi_net()
    old = pd.Series([0.0, 1.5, 0.0, 0.0, 0.0, 0.0], index=n.snapshots)
    new = pd.Series([0.0, 0.0, 0.0, 0.0, 0.0, 0.0], index=n.snapshots)
    assert _unchanged_cells(new, old).tolist() == [True, False, True, True, True, True]


def _store_multi(n, rows):
    n.stores_t["standing_loss"] = pd.DataFrame({"st": rows}, index=n.snapshots)


def test_flat_over_multi_nan_in_one_period_is_not_unchanged():
    """A NaN stored in one period must not let a bad flat cell through."""
    n, hours = _multi_net()
    _store_multi(n, [0.0, float("nan"), 0.0, 0.0, 1.5, 0.0])
    flat = pd.DataFrame({"st": [0.0, 1.5, 0.0]}, index=hours)
    with pytest.raises(HTTPException) as e:
        N._apply_profile_upload(n, "stores", "standing_loss", "Store", flat)
    _assert_refused(e, "Store", "standing_loss")


def test_flat_over_multi_every_period_must_match():
    n, hours = _multi_net()
    _store_multi(n, [0.0, 1.5, 0.0, 0.0, 0.0, 0.0])
    flat = pd.DataFrame({"st": [0.0, 1.5, 0.0]}, index=hours)
    with pytest.raises(HTTPException) as e:
        N._apply_profile_upload(n, "stores", "standing_loss", "Store", flat)
    _assert_refused(e, "Store", "standing_loss")


def test_unchanged_cells_unalignable_store_checks_every_cell():
    from services.user_timeseries import _unchanged_cells

    hours = pd.date_range("2030-01-01", periods=3, freq="h")
    old = pd.Series(
        [0.0, 1.5, 0.0, 9.0], index=hours.append(hours[:1])
    )  # duplicate stamp
    new = pd.Series([0.0, 1.5, 0.0], index=hours)
    assert _unchanged_cells(new, old).tolist() == [False, False, False]


def _check(df, stored):
    from services.user_timeseries import _reject_out_of_range_timeseries

    _reject_out_of_range_timeseries(df, "stores", "standing_loss", stored=stored)


def test_flat_upload_bad_value_at_an_unstored_step_is_refused():
    n, hours = _multi_net()
    _store_multi(n, [0.0, 0.0, 0.0, 0.0, 0.0, 0.0])
    more = hours.append(pd.DatetimeIndex(["2030-01-01 05:00"]))
    flat = pd.DataFrame({"st": [0.0, 0.0, 0.0, 1.5]}, index=more)
    with pytest.raises(HTTPException) as e:
        _check(flat, n.stores_t["standing_loss"])
    _assert_refused(e, "Store", "standing_loss")


def test_period_upload_over_a_flat_store_compares_per_cell():
    n, hours = _multi_net()
    stored = pd.DataFrame({"st": [0.0, 1.5, 0.0]}, index=hours)
    idx = pd.MultiIndex.from_product([[2030], hours])
    _check(pd.DataFrame({"st": [0.0, 1.5, 0.0]}, index=idx), stored)  # unchanged legacy
    with pytest.raises(HTTPException) as e:
        _check(pd.DataFrame({"st": [0.0, 2.5, 0.0]}, index=idx), stored)
    _assert_refused(e, "Store", "standing_loss")


def test_unchanged_tolerance_is_tight():
    """1.5005 is not float noise next to a stored 1.5."""
    n = _net()
    stored = pd.DataFrame({"st": [0.0, 1.5, 0.0]}, index=n.snapshots)
    with pytest.raises(HTTPException) as e:
        _check(pd.DataFrame({"st": [0.0, 1.5005, 0.0]}, index=n.snapshots), stored)
    _assert_refused(e, "Store", "standing_loss")
