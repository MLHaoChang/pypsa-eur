"""DC COH 05a: workload and ambient patch keys, and the DC inputs read route.

PUT /api/campus-electrical/{name}/dc-load takes ``utilisation`` (workload kind),
``workload_mix`` and the three ambient fields; GET returns the inputs with
their source and unit.
"""

from __future__ import annotations

import pytest

from tests.test_dc_load_update import _make, _marker

TEMPLATES = ["eh_datacenter", "eh_datacenter_staged"]


def _create(client, tid, name, body=None):
    """A second (or later) project in a test that already staged ``tid``."""
    r = client.post(
        f"/api/projects/from_template/{tid}",
        params={"name": name},
        json={"dc_load": body or {}},
    )
    assert r.status_code == 200, r.text
    return r.json().get("name", name)


def _put(client, name, body):
    return client.put(f"/api/campus-electrical/{name}/dc-load", json=body)


def _inputs(client, name):
    r = client.get(f"/api/campus-electrical/{name}/dc-load")
    assert r.status_code == 200, r.text
    return {row["key"]: row for row in r.json()["inputs"]}


@pytest.mark.parametrize("tid", TEMPLATES)
def test_each_new_key_round_trips(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx, tid
):
    name = _make(client, tmp_path, monkeypatch, tid, "dc_wl_rt")
    session_ctx(client)
    body = {
        "utilisation": "inference",
        "workload_mix": {},
        "ambient_annual_mean_c": 18.5,
        "ambient_seasonal_amplitude_k": 7.0,
        "ambient_diurnal_amplitude_k": 4.0,
    }
    r = _put(client, name, body)
    assert r.status_code == 200, r.text
    spec = _marker(client, name)["spec"]
    assert spec["utilisation"] == "inference"
    assert spec["ambient_annual_mean_c"] == 18.5
    assert spec["ambient_seasonal_amplitude_k"] == 7.0
    assert spec["ambient_diurnal_amplitude_k"] == 4.0
    assert spec["ambient_source"] == "entered"
    got = _inputs(client, name)
    assert got["utilisation"]["value"] == "inference"
    assert got["utilisation"]["source"] == "user"
    for k in ("ambient_annual_mean_c", "ambient_seasonal_amplitude_k"):
        assert got[k]["source"] == "user"


@pytest.mark.parametrize("tid", TEMPLATES)
def test_read_route_names_source_and_unit(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx, tid
):
    name = _make(client, tmp_path, monkeypatch, tid, "dc_wl_read")
    session_ctx(client)
    got = _inputs(client, name)
    assert got["critical_share"]["unit"] == "fraction"
    assert got["critical_share"]["display_unit"] == "%"
    # None follows the IT load: the % is its share at the design PUE (E6-04).
    assert got["critical_share"]["value"] is None
    assert got["critical_share"]["display_value"] == pytest.approx(103 / 1.3)
    assert got["critical_share"]["source"] == "template default"
    assert got["phases"]["unit"] == "MW"
    assert got["pue_at_design"]["source"] == "template default"
    assert got["ambient_annual_mean_c"]["unit"] == "°C"
    assert got["ambient_annual_mean_c"]["source"] == "template default"
    assert got["utilisation"]["source"] == "template default"
    r = _put(client, name, {"critical_share": 0.85})
    assert r.status_code == 200, r.text
    got = _inputs(client, name)
    assert got["critical_share"]["source"] == "user"
    assert got["pue_at_design"]["source"] == "template default"


@pytest.mark.parametrize(
    "body,label",
    [
        ({"utilisation": "bogus"}, "Workload: "),
        ({"workload_mix": "x"}, "Workload mix: "),
        ({"ambient_annual_mean_c": "warm"}, "Ambient mean: "),
        ({"ambient_seasonal_amplitude_k": -1}, "Ambient seasonal swing: "),
        ({"ambient_diurnal_amplitude_k": float("inf")}, "Ambient daily swing: "),
    ],
)
def test_a_bad_value_is_refused_by_label(
    client,
    tmp_path,
    monkeypatch,
    tmp_projects_dir,
    project_row,
    session_ctx,
    body,
    label,
):
    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_wl_bad")
    session_ctx(client)
    before = _marker(client, name)["spec"]
    r = client.put(
        f"/api/campus-electrical/{name}/dc-load",
        content=_json(body),
        headers={"content-type": "application/json"},
    )
    assert r.status_code == 422, r.text
    detail = r.json()["detail"]
    assert detail["message"].startswith(label)
    assert "dc_load." not in detail["message"].split(": ")[0]
    assert _marker(client, name)["spec"] == before


def _json(body):
    import json

    return json.dumps(body, allow_nan=True)


def test_a_workload_patch_moves_the_input_generation(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_wl_fp")
    ctx = session_ctx(client)
    before = getattr(ctx, "input_generation", 0)
    r = _put(client, name, {"ambient_annual_mean_c": 25.0})
    assert r.status_code == 200, r.text
    assert getattr(ctx, "input_generation", 0) > before


def test_a_later_site_move_keeps_a_stated_ambient_field(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_wl_lat")
    session_ctx(client)
    assert _put(client, name, {"ambient_annual_mean_c": 3.0}).status_code == 200
    assert _put(client, name, {"site_latitude": 60.0}).status_code == 200
    spec = _marker(client, name)["spec"]
    assert spec["ambient_annual_mean_c"] == 3.0
    assert "ambient_annual_mean_c" in spec["ambient_entered"]
    assert spec["ambient_source"] == "site_location"
    got = _inputs(client, name)
    assert got["ambient_seasonal_amplitude_k"]["derived_from"] == "site location"


def test_ambient_and_site_latitude_in_one_patch(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_wl_both")
    session_ctx(client)
    r = _put(client, name, {"ambient_annual_mean_c": 4.0, "site_latitude": 62.0})
    assert r.status_code == 200, r.text
    spec = _marker(client, name)["spec"]
    assert spec["ambient_annual_mean_c"] == 4.0
    assert spec["ambient_entered"] == ["ambient_annual_mean_c"]
    assert spec["ambient_source"] == "site_location"
    assert spec["ambient_seasonal_amplitude_k"] != 9.0  # re-drawn from 62°N


def test_an_extreme_ambient_mean_is_refused_by_its_label(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_wl_range")
    session_ctx(client)
    r = _put(client, name, {"ambient_annual_mean_c": 5000})
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["message"].startswith("Ambient mean: ")


@pytest.mark.parametrize("tid", TEMPLATES)
def test_workload_source_is_recorded_at_create(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx, tid
):
    # The preset's own kind, stated: the user's, not the template's.
    stated = _make(
        client,
        tmp_path,
        monkeypatch,
        tid,
        "dc_wl_stated",
        {"utilisation": "ai_training"},
    )
    session_ctx(client)
    assert _inputs(client, stated)["utilisation"]["source"] == "user"
    assert _inputs(client, stated)["workload_mix"]["source"] == "template default"
    # A different kind left out of the body keeps the template's source.
    left = _create(client, tid, "dc_wl_left")
    session_ctx(client)
    assert _inputs(client, left)["utilisation"]["source"] == "template default"


def test_a_preset_change_does_not_make_an_untouched_project_user(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    from project_templates import eh_templates

    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_wl_preset")
    session_ctx(client)
    real = eh_templates.dc_load_preset

    def changed(tid, planning=None):
        return {**real(tid, planning), "utilisation": "inference"}

    monkeypatch.setattr(eh_templates, "dc_load_preset", changed)
    assert _inputs(client, name)["utilisation"]["source"] == "template default"


def test_restating_an_ambient_value_leaves_the_generation_alone(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_wl_same")
    ctx = session_ctx(client)
    now = _marker(client, name)["spec"]["ambient_annual_mean_c"]
    before = getattr(ctx, "input_generation", 0)
    assert _put(client, name, {"ambient_annual_mean_c": now}).status_code == 200
    assert getattr(ctx, "input_generation", 0) == before


def test_a_put_to_a_closed_project_leaves_the_open_one_alone(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    closed = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_wl_closed")
    _create(client, "eh_datacenter", "dc_wl_open")  # now open
    ctx = session_ctx(client)
    assert ctx.loaded_project != closed
    now = _marker(client, closed)["spec"]["ambient_annual_mean_c"]
    gen = getattr(ctx, "input_generation", 0)
    dirty = getattr(ctx, "dirty", None)
    r = _put(client, closed, {"ambient_annual_mean_c": now})
    assert r.status_code == 200, r.text
    assert getattr(ctx, "input_generation", 0) == gen
    assert getattr(ctx, "dirty", None) == dirty


def test_a_bool_is_not_an_ambient_number(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_wl_bool")
    session_ctx(client)
    r = _put(client, name, {"ambient_annual_mean_c": True})
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["message"] == "Ambient mean: enter a number"


def test_user_set_keeps_earlier_patches_and_ignores_other_keys(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_wl_union")
    session_ctx(client)
    assert _put(client, name, {"utilisation": "inference"}).status_code == 200
    assert _marker(client, name)["user_set"] == ["utilisation"]
    assert _put(client, name, {"critical_share": 0.85}).status_code == 200
    assert _marker(client, name)["user_set"] == ["utilisation"]
    assert _put(client, name, {"workload_mix": None}).status_code == 200
    assert _marker(client, name)["user_set"] == ["utilisation", "workload_mix"]
    assert _inputs(client, name)["workload_mix"]["source"] == "user"


def test_an_entered_ambient_field_has_no_derived_from(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_wl_derived")
    session_ctx(client)
    assert _put(client, name, {"site_latitude": 55.0}).status_code == 200
    assert _put(client, name, {"ambient_annual_mean_c": 2.0}).status_code == 200
    got = _inputs(client, name)
    assert "derived_from" not in got["ambient_annual_mean_c"]
    assert got["ambient_seasonal_amplitude_k"]["derived_from"] == "site location"


def test_plant_pue_row_without_and_with_a_network():
    from types import SimpleNamespace

    from services.dc_load_inputs import PLANT, _pue

    spec = SimpleNamespace(cooling=object(), pue_at_design=1.3)
    row = _pue(spec, None, "template default", SimpleNamespace(outputs=None))
    assert row["source"] == PLANT and row["value"] is None
    assert "open the project" in row["value_note"]
    plant = SimpleNamespace(outputs=lambda n: {"periods": {"2030": {"pue": 1.2}}})
    assert _pue(spec, object(), "x", plant)["value"] == {"2030": 1.2}
    empty = SimpleNamespace(outputs=lambda n: None)
    assert _pue(spec, object(), "x", empty)["value"] is None
    off = SimpleNamespace(cooling=None, pue_at_design=1.3)
    row = _pue(off, None, "user", None)
    assert row["source"] == "user" and row["value"] == 1.3
