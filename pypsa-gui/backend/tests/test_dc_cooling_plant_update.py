"""DC 13 S2a (GK A S2-1): the cooling plant changes after creation through
``update_dc_load``. ``cooling`` null turns the plant off, an object replaces
the block whole (left-out fields assumed), ``phases[i].cooling`` the same for
a phase; a failed update leaves the network exactly as it was."""

from __future__ import annotations

import json

import pytest

from project_templates import eh_templates as T
from services import dc_cooling_plant as P
from tests.test_dc_cooling_plant import (
    SINGLE,
    STORED,
    _assert_same_network,
    _build,
    _spec,
)

CHANGED = {"type": "dry", "storage_mwh_th": 10.0}

#: (create body, patch, the spec the patched network must equal)
CASES = {
    "off_to_on": ({}, {"cooling": STORED}, {"cooling": STORED}),
    "on_to_off": ({"cooling": STORED}, {"cooling": None}, {}),
    "change": ({"cooling": STORED}, {"cooling": CHANGED}, {"cooling": CHANGED}),
    # Storage only: both series stay as they were, the plant still moves.
    "storage_only": (
        {"cooling": STORED},
        {"cooling": {**STORED, "storage_mwh_th": 35.0}},
        {"cooling": {**STORED, "storage_mwh_th": 35.0}},
    ),
}


def _project(client, tmp_path, monkeypatch, project_row, name, body):
    from routers.campus_electrical import _eh_templates
    from services import project_registry
    from tests.test_dc_load_update import _make

    made = _make(client, tmp_path, monkeypatch, SINGLE, name, body)
    return project_registry.project_dir(project_row(made)), _eh_templates()


def _stored(d) -> dict:
    return json.loads((d / "eh_template.json").read_text())["dc_load"]


@pytest.mark.parametrize("case", list(CASES))
def test_a_plant_change_is_applied(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx, case
):
    from services.dc_load_update import update_dc_load

    body, patch, want = CASES[case]
    d, tpl = _project(client, tmp_path, monkeypatch, project_row, f"dc13u_{case}", body)
    n = _build(_spec(**body))
    out = update_dc_load(d, tpl, patch, n)
    assert out["series_changed"] is True
    _assert_same_network(n, _build(_spec(**want)))
    assert out["spec"].get("cooling") == want.get("cooling")
    if case == "storage_only":
        assert n.stores.at[P.STORE, "e_nom"] == 35.0


@pytest.mark.parametrize("case", list(CASES))
def test_a_failed_plant_change_leaves_the_network_as_it_was(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx, case
):
    from services.adequacy import dc_backup
    from services.dc_load_update import update_dc_load

    body, patch, _ = CASES[case]
    d, tpl = _project(client, tmp_path, monkeypatch, project_row, f"dc13f_{case}", body)
    n, before = _build(_spec(**body)), _build(_spec(**body))
    stored = _stored(d)

    def broken(*a, **k):
        raise OSError("disk full")

    # Called after the plant is written: the network must come back whole.
    monkeypatch.setattr(dc_backup, "_write_meta", broken)
    with pytest.raises(OSError):
        update_dc_load(d, tpl, patch, n)
    _assert_same_network(n, before)
    assert _stored(d) == stored


def test_the_same_plant_block_changes_nothing(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    from services.dc_load_update import update_dc_load

    body = {"cooling": STORED}
    d, tpl = _project(client, tmp_path, monkeypatch, project_row, "dc13_same", body)
    n = _build(_spec(**body))
    assert (
        update_dc_load(d, tpl, {"cooling": dict(STORED)}, n)["series_changed"] is False
    )
    _assert_same_network(n, _build(_spec(**body)))


def test_a_plant_change_needs_the_project_open(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    from services.dc_load_update import DcLoadUpdateError, update_dc_load

    d, tpl = _project(client, tmp_path, monkeypatch, project_row, "dc13_closed", {})
    stored = _stored(d)
    with pytest.raises(DcLoadUpdateError) as exc:
        update_dc_load(d, tpl, {"cooling": STORED}, None)
    assert exc.value.kind == "project_not_open"
    assert "cooling plant" in str(exc.value)
    assert _stored(d) == stored


def test_left_out_fields_read_as_assumed_after_a_replace(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    from services.dc_load_update import update_dc_load

    body = {
        "cooling": {"type": "evaporative", "storage_mwh_th": 20.0, "cop_design": 6.0}
    }
    d, tpl = _project(client, tmp_path, monkeypatch, project_row, "dc13_assumed", body)
    n = _build(_spec(**body))
    out = update_dc_load(d, tpl, {"cooling": {"type": "evaporative"}}, n)
    # Replaced whole: the stored block holds only what the patch stated.
    assert out["spec"]["cooling"] == {"type": "evaporative"}
    rows = {r["item"]: r for r in _stored(d)["ledger"]}
    for label in ("chiller COP at design", "chilled-water storage (MWh thermal)"):
        row = rows[f"cooling plant: {label}"]
        assert row["source"] == "assumed" and "(assumed)" in row["value"]
    assert rows["cooling plant: cooling type"]["source"] == "entered"
    assumed = n.meta[P.META_KEY]["assumed"]["ALL"]
    assert (
        "cop_design" in assumed
        and "storage_mwh_th" in assumed
        and "type" not in assumed
    )
    assert P.STORE not in n.stores.index


def _with_phase_override(override: dict) -> dict:
    preset = T.dc_load_preset(SINGLE)
    phases = [{**p, "cooling": override} for p in preset["phases"]]
    return {"phases": phases, "cooling": {}}


def test_a_spec_change_conflicting_with_a_phase_override_is_refused_by_name(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    from services.dc_load_update import DcLoadUpdateError, update_dc_load

    body = _with_phase_override({"cop_design": 3.0})
    d, tpl = _project(client, tmp_path, monkeypatch, project_row, "dc13_conflict", body)
    n, before = _build(_spec(**body)), _build(_spec(**body))
    stored = _stored(d)
    with pytest.raises(DcLoadUpdateError) as exc:
        update_dc_load(d, tpl, {"cooling": {"cop_min": 4.0}}, n)
    assert exc.value.field == "dc_load.cooling.cop_min"
    assert exc.value.kind == "dc_load_invalid"
    _assert_same_network(n, before)
    assert _stored(d) == stored


def test_a_phase_override_is_replaced_and_removed(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    from services.dc_load_update import update_dc_load

    body = _with_phase_override({"cop_design": 3.0, "cop_min": 1.5})
    d, tpl = _project(client, tmp_path, monkeypatch, project_row, "dc13_phase", body)
    n = _build(_spec(**body))
    it = _spec(**body).phases[0].it_mw
    out = update_dc_load(
        d, tpl, {"phases": [{"it_mw": it, "cooling": {"cop_design": 4.0}}]}, n
    )
    assert out["spec"]["phases"][0]["cooling"] == {"cop_design": 4.0}
    _assert_same_network(n, _build(_spec(**_with_phase_override({"cop_design": 4.0}))))
    out = update_dc_load(d, tpl, {"phases": [{"it_mw": it, "cooling": None}]}, n)
    assert "cooling" not in out["spec"]["phases"][0]
    _assert_same_network(n, _build(_spec(cooling={})))


def test_turning_the_plant_off_takes_the_phase_overrides_with_it(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    from services.dc_load_update import DcLoadUpdateError, update_dc_load

    body = _with_phase_override({"cop_design": 3.0, "cop_min": 1.5})
    d, tpl = _project(client, tmp_path, monkeypatch, project_row, "dc13_off", body)
    n = _build(_spec(**body))
    it = _spec(**body).phases[0].it_mw
    with pytest.raises(DcLoadUpdateError) as exc:
        update_dc_load(
            d,
            tpl,
            {"cooling": None, "phases": [{"it_mw": it, "cooling": {"cop_min": 1.0}}]},
            n,
        )
    assert exc.value.field == "dc_load.phases[0].cooling"
    out = update_dc_load(d, tpl, {"cooling": None}, n)
    assert "cooling" not in out["spec"] and "cooling" not in out["spec"]["phases"][0]
    _assert_same_network(n, _build(_spec()))


@pytest.mark.parametrize(
    "patch, field",
    [
        ({"cooling": 3}, "dc_load.cooling"),
        ({"cooling": {"cop_min": -1}}, "dc_load.cooling.cop_min"),
        ({"cooling": {"colour": "blue"}}, "dc_load.cooling.colour"),
    ],
)
def test_a_bad_plant_patch_is_refused_by_name(
    client,
    tmp_path,
    monkeypatch,
    tmp_projects_dir,
    project_row,
    session_ctx,
    patch,
    field,
):
    from services.dc_load_update import DcLoadUpdateError, update_dc_load

    d, tpl = _project(
        client, tmp_path, monkeypatch, project_row, "dc13_bad", {"cooling": STORED}
    )
    n = _build(_spec(cooling=STORED))
    with pytest.raises(DcLoadUpdateError) as exc:
        update_dc_load(d, tpl, patch, n)
    assert exc.value.field == field


def test_the_put_route_turns_the_plant_on_in_one_undo_step(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    from tests.test_dc_load_update import _make

    name = _make(client, tmp_path, monkeypatch, SINGLE, "dc13_put")
    ctx = session_ctx(client)
    depth = len(ctx.undo.stack)
    r = client.put(f"/api/campus-electrical/{name}/dc-load", json={"cooling": STORED})
    assert r.status_code == 200, r.text
    assert r.json()["series_changed"] is True
    assert P.STORE in ctx.network.stores.index
    assert len(ctx.undo.stack) == depth + 1
