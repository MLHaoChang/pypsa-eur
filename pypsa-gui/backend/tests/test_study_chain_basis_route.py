"""The study basis's write routes (DC chain 40b, S2): PUT a criterion
override and PUT the system boundary. Each refusal stores nothing."""

from __future__ import annotations

import json
import shutil
import pathlib

import pytest

from services.study_chain import basis as B
from tests import test_viewer_role_gate as gate

baseline, helpers_state, world, as_user = (
    gate.baseline,
    gate.helpers_state,
    gate.world,
    gate.as_user,
)

TEMPLATES = pathlib.Path(__file__).resolve().parents[1] / "project_templates"


def _criterion_url(name, cid):
    return f"/api/projects/{name}/study-chain/basis/criteria/{cid}"


def _boundary_url(name):
    return f"/api/projects/{name}/study-chain/basis/boundary"


def _project(api_project, project_storage_dir, name):
    n = api_project(name)
    d = project_storage_dir(n)
    for f in ("eh_template.json", "solver_config.json"):
        shutil.copy(TEMPLATES / "eh_datacenter" / f, d / f)
    return n, d


def _meta(d) -> bytes:
    return (d / "metadata.json").read_bytes()


def _basis(client, name):
    return client.get(f"/api/projects/{name}/study-chain").json()["basis"]


def test_an_override_is_stored_with_why_and_answered_as_get_reads_it(
    client, api_project, project_storage_dir
):
    name, _ = _project(api_project, project_storage_dir, "basis_put")
    r = client.put(
        _criterion_url(name, "thd"), json={"value": 2.0, "note": "the DSO's"}
    )
    assert r.status_code == 200
    assert r.json()["basis"]["criteria"]["thd"]["value"] == 2.0
    assert r.json() == _basis(client, name)
    got = _basis(client, name)
    assert got["default"] is False
    assert got["basis"]["criteria"]["thd"]["source"] == "user_choice"


@pytest.mark.parametrize("cid", sorted(B.SETTINGS_CRITERIA))
def test_a_settings_criterion_is_a_422_naming_it_and_writes_nothing(
    client, api_project, project_storage_dir, cid
):
    name, d = _project(api_project, project_storage_dir, f"basis_set_{cid}")
    before = _meta(d)
    r = client.put(_criterion_url(name, cid), json={"value": 1.0, "note": "x"})
    assert r.status_code == 422
    msg = r.json()["detail"]["message"]
    assert cid in msg and B.SETTINGS_CRITERIA[cid] in msg
    assert _meta(d) == before


def test_a_criterion_the_set_grid_code_states_is_a_422_naming_its_field(
    client, api_project, project_storage_dir
):
    """DC-COH-D3: the EU profile states the continuous frequency range; with it
    set, PUT and DELETE of the band are refused and nothing is stored. The
    voltage band it states per kV level stays the basis's own."""
    from services import campus_electrical_service as ce
    from services import grid_code_setting as gcs

    name, d = _project(api_project, project_storage_dir, "basis_held")
    (d / ce.SUBDIR).mkdir(parents=True, exist_ok=True)
    (d / ce.SUBDIR / gcs.GRID_CODE_FILE).write_text(
        json.dumps({"profile": "eu_rfg_dcc_ce"})
    )
    view = client.get(f"/api/projects/{name}/study-chain").json()
    held = view["basis"]["held_by_grid_code"]
    assert "frequency_band" in held and "voltage_band" not in held
    assert view["basis"]["grid_code_notes"] == {
        "voltage_band": "not set by the grid code (it states several bands)"
    }
    before = _meta(d)
    for r in (
        client.put(
            _criterion_url(name, "frequency_band"),
            json={"value": [49.5, 50.5], "note": "x"},
        ),
        client.delete(_criterion_url(name, "frequency_band")),
    ):
        assert r.status_code == 422
        assert r.json()["detail"]["message"] == (
            f"criterion frequency_band is set by the grid code {held['frequency_band']} "
            "(its continuous frequency range); change the grid code, not the study basis"
        )
    assert _meta(d) == before
    r = client.put(
        _criterion_url(name, "voltage_band"), json={"value": [0.92, 1.08], "note": "x"}
    )
    assert r.status_code == 200 and r.json()["basis"]["criteria"]["voltage_band"][
        "value"
    ] == [0.92, 1.08]


@pytest.mark.parametrize(
    "cid, body, needle",
    [
        ("client_limit", {"value": 1.0, "note": "x"}, "unknown criterion id"),
        ("thd", {"value": 1.0, "note": ""}, "an override says why"),
        ("thd", {"value": -1.0, "note": "x"}, "outside"),
        ("thd", {"value": [1.0, 2.0], "note": "x"}, "a band needs"),
    ],
)
def test_a_bad_override_is_a_422_and_writes_nothing(
    client, api_project, project_storage_dir, cid, body, needle
):
    name, d = _project(api_project, project_storage_dir, "basis_bad")
    before = _meta(d)
    r = client.put(_criterion_url(name, cid), json=body)
    assert r.status_code == 422 and needle in r.json()["detail"]["message"]
    assert _meta(d) == before


def test_a_note_only_change_on_a_cited_code_is_a_422(
    client, api_project, project_storage_dir
):
    name, d = _project(api_project, project_storage_dir, "basis_code")
    crit = _basis(client, name)["basis"]["criteria"]
    cid = next(c for c, v in crit.items() if v["source"] == B.CODE)
    before = _meta(d)
    r = client.put(
        _criterion_url(name, cid), json={"value": crit[cid]["value"], "note": "x"}
    )
    assert r.status_code == 422 and cid in r.json()["detail"]["message"]
    assert _meta(d) == before


def test_an_unreadable_solver_config_is_a_409_and_writes_nothing(
    client, api_project, project_storage_dir
):
    name, d = _project(api_project, project_storage_dir, "basis_badcfg")
    boundary = {**_basis(client, name)["basis"]["boundary"], "note": "x"}
    (d / "solver_config.json").write_text("{not json")
    before = _meta(d)
    for r in (
        client.put(_criterion_url(name, "thd"), json={"value": 2.0, "note": "x"}),
        client.put(_boundary_url(name), json=boundary),
        client.delete(_criterion_url(name, "thd")),
    ):
        assert r.status_code == 409, r.text
        assert "solver settings" in r.json()["detail"]["message"]
    assert _meta(d) == before


def test_a_busy_store_is_a_409_and_writes_nothing(
    client, api_project, project_storage_dir, monkeypatch
):
    from services import study_chain

    name, d = _project(api_project, project_storage_dir, "basis_busy")
    before = _meta(d)

    def busy(*a, **k):
        raise TimeoutError("metadata busy")

    monkeypatch.setattr(study_chain.project_meta, "update_key", busy)
    r = client.put(_criterion_url(name, "thd"), json={"value": 2.0, "note": "x"})
    assert r.status_code == 409
    assert _meta(d) == before


BOUNDARY = {
    "poc": None,
    "assets_in": ["everything"],
    "assets_out": [],
    "grid_role": "both",
    "note": "x",
}


def _three_writes(client, name):
    """The three basis writes, each well formed, so only a gate refuses."""
    return (
        client.put(_criterion_url(name, "thd"), json={"value": 2.0, "note": "x"}),
        client.put(_boundary_url(name), json=BOUNDARY),
        client.delete(_criterion_url(name, "thd")),
    )


def test_a_harness_run_refuses_every_write(
    client, api_project, project_storage_dir, project_row, no_store
):
    """A real harness hold on the project's uuid (the gate's key) refuses
    PUT criterion, PUT boundary and DELETE; a settings criterion too, so the
    gate runs before the early 422."""
    from services import harness_locks

    name, d = _project(api_project, project_storage_dir, "basis_harness")
    before = _meta(d)
    uuid = str(project_row(name).id)
    harness_locks.hold(uuid, "task")
    try:
        for r in (
            *_three_writes(client, name),
            client.put(_criterion_url(name, "co2"), json={"value": 1.0, "note": "x"}),
        ):
            assert r.status_code == 409
            assert r.json()["detail"]["error_kind"] == "project_locked"
    finally:
        harness_locks.release(uuid, "task")
    assert _meta(d) == before


def test_a_viewer_cannot_write_the_basis(world, as_user, no_store):
    viewer = as_user(world["viewer"])
    before = (world["path"] / "metadata.json").read_bytes()
    co2 = viewer.put(
        _criterion_url(world["project"], "co2"), json={"value": 1.0, "note": "x"}
    )
    for r in (*_three_writes(viewer, world["project"]), co2):
        assert r.status_code == 403 and gate._kind(r) == gate.KIND, r.text
    assert (world["path"] / "metadata.json").read_bytes() == before


def test_another_editors_lock_refuses_every_write(world, as_user, no_store):
    name = world["project"]
    editor = as_user(world["editor"])
    assert editor.post(f"/api/projects/{name}/lock").status_code == 200
    other = gate._member(world["session_local"], gate._org_of(world))
    gate._grant(world["session_local"], name, other, "editor", by=world["editor"])
    before = (world["path"] / "metadata.json").read_bytes()
    for r in _three_writes(as_user(other), name):
        assert r.status_code == 409
        assert r.json()["detail"]["error_kind"] == "project_locked"
    assert (world["path"] / "metadata.json").read_bytes() == before


@pytest.mark.parametrize("cid", ["thd", "frequency_band"])
def test_delete_of_a_criterion_at_its_default_is_a_200_that_writes_nothing(
    client, api_project, project_storage_dir, cid
):
    name, d = _project(api_project, project_storage_dir, f"basis_noop_{cid}")
    client.put(_criterion_url(name, "pst"), json={"value": 0.5, "note": "x"})
    before = _meta(d)
    r = client.delete(_criterion_url(name, cid))
    assert r.status_code == 200 and r.json() == _basis(client, name)
    assert _meta(d) == before


def test_a_boundary_without_why_is_a_422_before_the_store(
    client, api_project, project_storage_dir, no_store
):
    name, d = _project(api_project, project_storage_dir, "basis_nowhy")
    before = _meta(d)
    for note in ("", "  "):
        r = client.put(_boundary_url(name), json={**BOUNDARY, "note": note})
        assert r.status_code == 422 and "says why" in r.json()["detail"]["message"]
    assert _meta(d) == before


def test_echoing_get_never_stores_the_derived_fields(
    client, api_project, project_storage_dir
):
    """C7 for `overridden` and `defaults`: a client that echoes GET's block
    into both PUTs stores neither, and GET answers them unchanged."""
    name, d = _project(api_project, project_storage_dir, "basis_derived")
    client.put(_criterion_url(name, "thd"), json={"value": 2.0, "note": "x"})
    got = _basis(client, name)
    derived = {"overridden": got["overridden"], "defaults": got["defaults"]}
    r = client.put(
        _boundary_url(name), json={**got["basis"]["boundary"], "note": "y", **derived}
    )
    assert r.status_code == 200, r.text
    r = client.put(
        _criterion_url(name, "pst"), json={"value": 0.5, "note": "z", **derived}
    )
    assert r.status_code == 200, r.text
    stored = json.loads((d / "metadata.json").read_text())["study_chain"]
    text = json.dumps(stored)
    assert '"overridden"' not in text and '"defaults"' not in text
    after = _basis(client, name)
    assert after["overridden"] == ["pst", "thd"]
    assert after["defaults"]["thd"] == got["defaults"]["thd"]


def test_get_then_put_the_boundary_echoes_it(client, api_project, project_storage_dir):
    """C7: the boundary GET returns PUTs back unchanged, and a changed one is
    stored; the criteria stay as they were."""
    name, _ = _project(api_project, project_storage_dir, "basis_echo")
    got = _basis(client, name)
    r = client.put(_boundary_url(name), json=got["basis"]["boundary"])
    assert r.status_code == 422 and "says why" in r.json()["detail"]["message"]
    echo = {**got["basis"]["boundary"], "note": "checked against the diagram"}
    r = client.put(_boundary_url(name), json=echo)
    assert r.status_code == 200, r.text
    assert r.json()["basis"] == {**got["basis"], "boundary": echo}
    role = next(r for r in B.GRID_ROLES if r != got["basis"]["boundary"]["grid_role"])
    changed = {**got["basis"]["boundary"], "grid_role": role, "note": "an island study"}
    r = client.put(_boundary_url(name), json=changed)
    assert r.status_code == 200, r.text
    assert r.json()["basis"]["boundary"]["grid_role"] == role
    assert _basis(client, name)["basis"]["boundary"] == changed
    assert r.json()["basis"]["criteria"] == got["basis"]["criteria"]


def test_a_boundary_echo_cannot_store_a_setting(
    client, api_project, project_storage_dir
):
    """The boundary route takes only the boundary; the settings' four stay
    read live after it."""
    name, d = _project(api_project, project_storage_dir, "basis_echo_set")
    got = _basis(client, name)
    body = {
        **got["basis"]["boundary"],
        "note": "x",
        "criteria": {"co2": {"value": 1.0}},
    }
    assert client.put(_boundary_url(name), json=body).status_code == 200
    config = json.loads((d / "solver_config.json").read_text())
    (d / "solver_config.json").write_text(
        json.dumps({**config, "co2_limit_t_per_yr": 9000})
    )
    assert _basis(client, name)["basis"]["criteria"]["co2"]["value"] == 9000.0


@pytest.fixture
def no_store(monkeypatch):
    """C5: a refused write never reaches the store."""
    from services import study_chain

    def refuse(*a, **k):
        raise AssertionError("a refused write reached the store")

    monkeypatch.setattr(study_chain.project_meta, "update_key", refuse)


@pytest.mark.parametrize("cid", sorted(B.SETTINGS_CRITERIA) + ["client_limit"])
def test_an_early_422_never_reaches_the_store_or_echoes_the_value(
    client, api_project, project_storage_dir, no_store, cid
):
    name, d = _project(api_project, project_storage_dir, f"basis_early_{cid}")
    before = _meta(d)
    r = client.put(_criterion_url(name, cid), json={"value": 123.456, "note": "x"})
    assert r.status_code == 422
    assert set(r.json()["detail"]) == {"message"}
    assert "123.456" not in r.text
    assert _meta(d) == before


def test_a_basis_error_never_echoes_the_value(client, api_project, project_storage_dir):
    name, d = _project(api_project, project_storage_dir, "basis_noecho")
    before = _meta(d)
    r = client.put(_criterion_url(name, "thd"), json={"value": -123.456, "note": "x"})
    assert r.status_code == 422 and "thd" in r.json()["detail"]["message"]
    assert "123.456" not in r.text
    assert _meta(d) == before


def _store_invalid(d):
    meta = json.loads((d / "metadata.json").read_text())
    meta["study_chain"] = {"schema_version": 1, "records": {}, "basis": {"criteria": 3}}
    (d / "metadata.json").write_text(json.dumps(meta))


def test_an_invalid_stored_basis_is_a_409_on_both_writes_and_is_kept(
    client, api_project, project_storage_dir
):
    name, d = _project(api_project, project_storage_dir, "basis_invalid")
    _store_invalid(d)
    before = _meta(d)
    boundary = {**BOUNDARY, "assets_in": []}
    for r in (
        client.put(_criterion_url(name, "thd"), json={"value": 2.0, "note": "x"}),
        client.put(_boundary_url(name), json=boundary),
        client.delete(_criterion_url(name, "thd")),
    ):
        assert r.status_code == 409
        assert "stored study basis is invalid" in r.json()["detail"]["message"]
    assert _meta(d) == before


def test_unbuildable_settings_are_a_409_on_both_writes_and_get_still_reads(
    client, api_project, project_storage_dir
):
    """C3: a CFE share above 1 cannot be built; GET answers 200 with the
    problem, and both writes refuse with 409 and store nothing."""
    name, d = _project(api_project, project_storage_dir, "basis_unbuildable")
    boundary = {**_basis(client, name)["basis"]["boundary"], "note": "x"}
    config = json.loads((d / "solver_config.json").read_text())
    (d / "solver_config.json").write_text(json.dumps({**config, "min_cfe_share": 2}))
    got = client.get(f"/api/projects/{name}/study-chain")
    assert got.status_code == 200
    assert got.json()["basis"]["basis"] is None
    assert "min_cfe_share" in got.json()["basis"]["problem"]
    before = _meta(d)
    for r in (
        client.put(_criterion_url(name, "thd"), json={"value": 2.0, "note": "x"}),
        client.put(_boundary_url(name), json=boundary),
        client.delete(_criterion_url(name, "thd")),
    ):
        assert r.status_code == 409 and "min_cfe_share" in r.json()["detail"]["message"]
    assert _meta(d) == before


def test_delete_puts_a_criterion_back_and_get_agrees(
    client, api_project, project_storage_dir
):
    name, _ = _project(api_project, project_storage_dir, "basis_reset")
    default = _basis(client, name)["basis"]
    r = client.put(
        _criterion_url(name, "frequency_band"),
        json={"value": [49.5, 50.5], "note": "x"},
    )
    assert r.json()["overridden"] == ["frequency_band"]
    assert r.json()["defaults"]["frequency_band"]["source"] == "code"
    r = client.delete(_criterion_url(name, "frequency_band"))
    assert r.status_code == 200, r.text
    assert r.json()["overridden"] == []
    assert _basis(client, name)["basis"]["criteria"] == default["criteria"]


@pytest.mark.parametrize("cid", sorted(B.SETTINGS_CRITERIA) + ["client_limit"])
def test_delete_of_a_settings_or_unknown_criterion_is_an_early_422(
    client, api_project, project_storage_dir, no_store, cid
):
    name, d = _project(api_project, project_storage_dir, f"basis_del_{cid}")
    before = _meta(d)
    r = client.delete(_criterion_url(name, cid))
    assert r.status_code == 422 and set(r.json()["detail"]) == {"message"}
    assert _meta(d) == before


def test_a_harness_run_or_a_viewer_refuses_the_delete(
    client, api_project, project_storage_dir, monkeypatch, world, as_user
):
    from services import harness_locks

    viewer = as_user(world["viewer"])
    assert viewer.delete(_criterion_url(world["project"], "thd")).status_code in (
        403,
        404,
    )
    name, d = _project(api_project, project_storage_dir, "basis_del_harness")
    before = _meta(d)
    monkeypatch.setattr(harness_locks, "refuses", lambda uuid: True)
    r = client.delete(_criterion_url(name, "thd"))
    assert r.status_code == 409 and r.json()["detail"]["error_kind"] == "project_locked"
    assert _meta(d) == before
