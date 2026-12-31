"""An edit leaves the asset where it was in its tables, so "out of date" clears (engine check E7-03;
gridspine-coherence issue 29).

The edit route updates by remove and add, which moved the asset to the end of its table and its profile to the
end of the profile table. The input fingerprint reads the tables in order."""

from __future__ import annotations

import pytest

from tests.test_dc_one_run_feeds_checks import _dispatch_solve, _new


def _ok(r):
    assert r.status_code == 200, r.text[:300]
    return r.json()


def _put(client, table, asset, **fields):
    row = next(
        x for x in _ok(client.get(f"/api/network/{table}")) if x["name"] == asset
    )
    _ok(client.put(f"/api/network/{table}/{asset}", json={**row, **fields}))
    return row


def _tables(n, attr):
    return list(getattr(n, attr).index), {
        k: list(v.columns) for k, v in getattr(n, f"{attr}_t").items()
    }


@pytest.fixture
def microgrid(client):
    name = "Edited microgrid"
    _new(client, "eh_microgrid", name)
    return name


@pytest.mark.parametrize(
    "table, name",
    [
        ("loads", "residential"),
        ("generators", "pv_plant"),
        ("storage_units", "island_battery"),
    ],
)
def test_an_unchanged_value_sent_through_the_edit_route_changes_no_input(
    client, session_ctx, microgrid, table, name
):
    from services.workflow_tools import _network_input_fingerprint

    ctx = session_ctx(client)
    before, order = (
        _network_input_fingerprint(ctx, exact=True),
        _tables(ctx.network, table),
    )
    values = {k: v.copy() for k, v in getattr(ctx.network, f"{table}_t").items()}
    assert order[0][-1] != name, "the test needs an asset that is not last"
    _put(client, table, name)
    ctx = session_ctx(client)
    assert _tables(ctx.network, table) == order
    for key, frame in values.items():
        assert getattr(ctx.network, f"{table}_t")[key].equals(frame), key
    assert _network_input_fingerprint(ctx, exact=True) == before


def test_a_renamed_asset_keeps_its_place(client, session_ctx, microgrid):
    rows, columns = _tables(session_ctx(client).network, "loads")
    _put(client, "loads", "residential", name="homes")
    swap = lambda names: ["homes" if x == "residential" else x for x in names]  # noqa: E731
    got = _tables(session_ctx(client).network, "loads")
    assert got == (swap(rows), {k: swap(v) for k, v in columns.items()})


def _freshness(client, name):
    return next(
        x
        for x in _ok(client.get(f"/api/projects/{name}/flow"))["sections"]
        if x["section"] == "results"
    )["freshness"]


@pytest.mark.live_solve
@pytest.mark.parametrize(
    "tid, table, asset, field, factor",
    [
        ("eh_microgrid", "loads", "residential", "p_set", 1.1),
        ("eh_microgrid", "generators", "pv_plant", "p_nom", 1.1),
        ("eh_datacenter", "loads", "it_load", "p_set", 1.1),
        ("eh_ipp_hybrid", "generators", "wind_farm", "p_nom", 1.1),
    ],
)
def test_a_new_solve_after_an_edit_clears_out_of_date(
    client, tid, table, asset, field, factor
):
    name = f"Edited {tid} {asset}"
    _new(client, tid, name)
    _dispatch_solve(client, name)
    assert _freshness(client, name) == "fresh"
    row = _put(client, table, asset)
    _put(client, table, asset, **{field: float(row[field]) * factor + 1.0})
    assert _freshness(client, name) == "stale"
    _dispatch_solve(client, name)
    assert _freshness(client, name) == "fresh"
    # Undone, the inputs are the ones of the first solve again, not of the last.
    _put(client, table, asset, **{field: row[field]})
    assert _freshness(client, name) == "stale"
    _dispatch_solve(client, name)
    assert _freshness(client, name) == "fresh"


@pytest.mark.live_solve
def test_an_undone_edit_reads_current(client):
    name = "Undone edit"
    _new(client, "eh_microgrid", name)
    _dispatch_solve(client, name)
    row = _put(client, "loads", "residential", p_set=7.0)
    assert _freshness(client, name) == "stale"
    _put(client, "loads", "residential", p_set=row["p_set"])
    _ok(client.post(f"/api/projects/{name}", params={"force": True, "rebind": True}))
    assert _freshness(client, name) == "fresh"
