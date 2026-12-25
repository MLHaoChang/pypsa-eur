"""DC 13 S2a (GK A S2-3): GET /api/campus-electrical/{name}/dc-cooling-plant,
the plant's outputs on the project open in the foreground."""

from __future__ import annotations

import json

import pytest

from services import dc_cooling_plant as P
from tests.test_dc_cooling_plant import SINGLE, STORED
from tests.test_dc_load_update import _make


def _get(client, name):
    return client.get(f"/api/campus-electrical/{name}/dc-cooling-plant")


def _no_nan(text: str) -> None:
    # Starlette refuses NaN, but the body is checked as text too.
    for bad in ("NaN", "Infinity"):
        assert bad not in text
    json.loads(text)


def test_plant_on_evaporative_with_storage(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    from services.dc_architecture import COOLING_PLANT_NOTE
    from services.pypsa_service import PyPSAService
    from services.workflow_tools import _record_solve_inputs

    name = _make(client, tmp_path, monkeypatch, SINGLE, "dc13r_on", {"cooling": STORED})
    ctx = session_ctx(client)
    r = _get(client, name)
    assert r.status_code == 200, r.text
    _no_nan(r.text)
    body = r.json()
    assert body["basis"] == "unsolved (storage not dispatched)"
    assert body["run_state"] is None
    assert body["cooling_plant_note"] == COOLING_PLANT_NOTE
    (period,) = body["plant"]["periods"].values()
    assert period["type"] == "evaporative" and period["water_modelled"] is True
    assert period["pue"] > 1.0 and period["water_m3"] > 0
    assert len(body["plant"]["pue_hourly"]) == len(ctx.network.snapshots)

    status, _ = ctx.network.optimize(solver_name="highs", log_to_console=False)
    assert status == "ok"
    # As the app does: the fingerprint reads the project's island settings.
    with PyPSAService.solving_context(ctx):
        _record_solve_inputs(ctx.network, ctx.solver_state["solver_config"])
    body = _get(client, name).json()
    assert body["basis"] == "solved" and body["run_state"] == "fresh"


def test_plant_off_is_null(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    name = _make(client, tmp_path, monkeypatch, SINGLE, "dc13r_off")
    session_ctx(client)
    r = _get(client, name)
    assert r.status_code == 200 and r.json() == {"plant": None}


def test_a_dry_plant_models_no_water(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    name = _make(
        client, tmp_path, monkeypatch, SINGLE, "dc13r_dry", {"cooling": {"type": "dry"}}
    )
    session_ctx(client)
    body = _get(client, name).json()
    (period,) = body["plant"]["periods"].values()
    assert period["type"] == "dry" and period["water_modelled"] is False
    assert body["basis"] == "unsolved"


def test_not_open_is_refused(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    name = _make(
        client, tmp_path, monkeypatch, SINGLE, "dc13r_shut", {"cooling": STORED}
    )
    ctx = session_ctx(client)
    monkeypatch.setattr(ctx, "loaded_project", None)
    r = _get(client, name)
    assert r.status_code == 409
    assert r.json()["detail"]["error_kind"] == "project_not_open"
    assert set(r.json()["detail"]) == {"error_kind", "message", "field"}


def test_hours_without_it_are_null_not_nan(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    name = _make(
        client, tmp_path, monkeypatch, SINGLE, "dc13r_nan", {"cooling": STORED}
    )
    ctx = session_ctx(client)
    p = ctx.network.loads_t.p_set
    p.iloc[:3, p.columns.get_loc(P.IT_LOAD)] = 0.0
    p.iloc[:3, p.columns.get_loc(P.COOLING_LOAD)] = 0.0
    r = _get(client, name)
    assert r.status_code == 200
    _no_nan(r.text)
    assert r.json()["plant"]["pue_hourly"][:3] == [None, None, None]


@pytest.mark.parametrize("method", ["put", "post", "delete"])
def test_the_route_is_read_only(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx, method
):
    name = _make(client, tmp_path, monkeypatch, SINGLE, "dc13r_ro")
    r = getattr(client, method)(f"/api/campus-electrical/{name}/dc-cooling-plant")
    assert r.status_code == 405


def test_a_user_without_access_to_the_project_is_refused(
    client,
    other_org_client,
    tmp_path,
    monkeypatch,
    tmp_projects_dir,
    project_row,
    session_ctx,
):
    name = _make(
        client, tmp_path, monkeypatch, SINGLE, "dc13r_acl", {"cooling": STORED}
    )
    session_ctx(client)
    assert _get(client, name).status_code == 200
    r = _get(other_org_client, name)
    # Another org's project is a 404, never a 403 (it does not exist for them).
    assert r.status_code == 404
    assert "plant" not in r.text
