"""DC chain 06b: GET/PUT .../dc-load/hires-settings and POST .../dc-load/hires-run (GK B (98) plan amendments)."""

# ruff: noqa: F811
from __future__ import annotations

import json
import threading
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from db.models import Project
from models.load_smoothing import SmoothingSettings
from services import dc_hires_settings as DS
from services import project_registry
from services.solver import load_smoothing_run as RUN
from services.template_marker import own_path
from tests.test_campus_electrical_router import hub  # noqa: F401
from tests.test_load_smoothing_store import HS, RAMP, _network, _spec
from tests.test_viewer_role_gate import as_user, baseline, world  # noqa: F401

API = "/api/campus-electrical/Router Hub/dc-load"
SETTINGS = f"{API}/hires-settings"
RUN_URL = f"{API}/hires-run"


@pytest.fixture
def project(hub, _auth_db):
    """The hub's directory with a DC marker carrying the load spec."""
    _engine, session_local = _auth_db
    with session_local() as db:
        row = db.query(Project).filter(Project.name == "Router Hub").one()
        path = project_registry.project_dir(row)
    path.mkdir(parents=True, exist_ok=True)
    own_path(path).write_text(
        json.dumps({"id": "dc", "dc_load": {"spec": _spec().model_dump(mode="json")}})
    )
    return path


@pytest.fixture
def ready(project, monkeypatch):
    """Every POST precondition met: open (a load-side unit), a ramp, no study running."""
    import routers.campus_electrical as R
    from services import study_chain
    from services.adequacy import grid_readiness as G

    ctx = SimpleNamespace(network=_network())
    monkeypatch.setattr(R, "_smoothing_ctx", lambda proj: ctx)
    monkeypatch.setattr(study_chain, "_quiet", lambda c: 0)
    monkeypatch.setattr(G, "connection_ramp", lambda row: RAMP)
    return project, ctx


def _settings(load=None, smoothing=None):
    return {
        "load": load or HS.model_dump(mode="json"),
        "smoothing": smoothing or {},
    }


def _put(client, base, **kw):
    return client.put(SETTINGS, json={"base": base, **_settings(**kw)})


def _marker(path) -> dict:
    return json.loads(own_path(path).read_text())


def _kind(r):
    return r.json()["detail"]["error_kind"]


# ── settings ────────────────────────────────────────────────────────────────


def test_unset_settings_read_as_the_assumed_defaults_with_bounds_and_workload(
    client, project
):
    out = client.get(SETTINGS).json()
    assert out["revision"] == DS.NO_REVISION
    assert (
        out["assumed"] is True
        and out["stored_invalid"] is False
        and out["stored"] is None
    )
    assert out["load"]["seed"] == 1 and out["load"]["resolution_s"] == 0.1
    assert out["smoothing"] == SmoothingSettings().model_dump(mode="json")
    assert (
        out["defaults"]["load"]["resolution_s"] == 0.1
        and "seed" not in out["defaults"]["load"]
    )
    assert out["defaults"]["smoothing"] == SmoothingSettings().model_dump(mode="json")
    assert out["bounds"]["load"]["resolution_s"] == {
        "minimum": 0.02,
        "maximum": 1.0,
        "nullable": False,
    }
    assert out["bounds"]["smoothing"]["filter"]["enum"] == ["lowpass", "band"]
    assert out["workload"] == {"utilisation": "ai_training", "workload_mix": None}


def test_a_save_round_trips_and_moves_the_revision(client, project):
    r = _put(client, DS.NO_REVISION, smoothing={"recovery_s": 120.0})
    assert r.status_code == 200, r.text
    out = client.get(SETTINGS).json()
    assert out == r.json()
    assert out["load"] == HS.model_dump(mode="json")
    assert out["stored_invalid"] is False and out["stored"] is None
    assert out["smoothing"]["recovery_s"] == 120.0 and out["assumed"] is False
    assert out["revision"] not in (DS.NO_REVISION, None)
    assert _marker(project)["dc_hires"]["load"]["seed"] == HS.seed
    assert _marker(project)["dc_load"]["spec"]  # the rest of the marker is kept


def test_a_save_against_a_stale_revision_is_409_and_changes_nothing(client, project):
    first = _put(client, DS.NO_REVISION).json()["revision"]
    _put(client, first, smoothing={"recovery_s": 100.0})
    before = _marker(project)
    r = _put(client, first, smoothing={"recovery_s": 50.0})
    assert r.status_code == 409 and _kind(r) == "dc_hires_settings_changed"
    assert r.json()["detail"]["field"] == "base"
    assert _marker(project) == before


@pytest.mark.parametrize(
    "body, field",
    [
        ({"base": "none", **_settings(load={"resolution_s": 0.1})}, "load.seed"),
        (
            {"base": "none", **_settings(load={**HS.model_dump(), "bogus": 1})},
            "load.bogus",
        ),
        (
            {"base": "none", **_settings(smoothing={"recovery_s": 0})},
            "smoothing.recovery_s",
        ),
        ({"base": "none", **_settings(load={"seed": True})}, "load.seed"),
        (_settings(), "base"),
        ({"base": "none", "extra": 1, **_settings()}, "extra"),
    ],
)
def test_an_invalid_body_is_422_naming_the_field_and_writes_nothing(
    client, project, body, field
):
    before = _marker(project)
    r = client.put(SETTINGS, json=body)
    assert r.status_code == 422 and _kind(r) == "dc_hires_settings_invalid", r.text
    assert r.json()["detail"]["field"] == field
    assert _marker(project) == before


def _stated_bounds():
    from models.dc_hires_spec import HiresLoadSettings

    out = []
    for group, model in (("load", HiresLoadSettings), ("smoothing", SmoothingSettings)):
        for name, row in DS._bounds(model).items():
            out += [
                (group, name, k, row[k])
                for k in ("minimum", "exclusiveMinimum", "maximum", "exclusiveMaximum")
                if k in row
            ]
    return out


@pytest.mark.parametrize("group, name, key, bound", _stated_bounds())
def test_just_outside_every_stated_bound_is_422_on_that_field(
    client, project, group, name, key, bound
):
    """GK B (#2750): every bound GET states, minimums and exclusive bounds and the smoothing fields among them,
    is one the save enforces, by name."""
    base = {"load": HS.model_dump(), "smoothing": SmoothingSettings().model_dump()}
    whole = isinstance(base[group][name], int) and not isinstance(
        base[group][name], bool
    )
    step = 1 if whole else max(abs(bound) * 1e-3, 1e-6)
    outside = {
        "minimum": bound - step,
        "exclusiveMinimum": bound,
        "maximum": bound + step,
        "exclusiveMaximum": bound,
    }[key]
    before = _marker(project)
    r = _put(client, DS.NO_REVISION, **{group: {**base[group], name: outside}})
    assert r.status_code == 422 and r.json()["detail"]["field"] == f"{group}.{name}", (
        r.text
    )
    assert _marker(project) == before


@pytest.mark.parametrize("name", ["resolution_s", "n_windows", "aux_share"])
def test_each_side_of_a_stated_bound_is_what_the_save_enforces(client, project, name):
    """The bounds GET states are the model's: just outside each is a 422 on that field, the bound itself saves."""
    b = client.get(SETTINGS).json()["bounds"]["load"][name]
    ok = {**HS.model_dump(), name: b["maximum"]}
    if name == "resolution_s":
        ok["window_s"] = 600.0
    assert _put(client, DS.NO_REVISION, load=ok).status_code == 200
    bad = {**ok, name: b["maximum"] * 2}
    r = _put(client, client.get(SETTINGS).json()["revision"], load=bad)
    assert r.status_code == 422 and r.json()["detail"]["field"] == f"load.{name}"


def test_a_project_without_a_marker_is_refused_by_name(client, project):
    own_path(project).unlink()
    r = _put(client, DS.NO_REVISION)
    assert r.status_code == 409 and _kind(r) == "dc_load_spec_missing"


# ── access ──────────────────────────────────────────────────────────────────


def test_a_locked_project_refuses_both_writes_with_423_and_writes_nothing(
    client, ready, monkeypatch
):
    from routers import projects

    path, _ = ready

    def locked(*a, **k):
        raise HTTPException(status_code=423, detail="locked by someone else")

    monkeypatch.setattr(projects, "_check_project_lock", locked)
    before = _marker(path)
    assert _put(client, DS.NO_REVISION).status_code == 423
    assert client.post(RUN_URL).status_code == 423
    assert _marker(path) == before and not (path / "dc_hires").exists()


def test_another_org_gets_404_on_every_route(client, project, other_org_client):
    assert other_org_client.get(SETTINGS).status_code == 404
    assert (
        other_org_client.put(SETTINGS, json={"base": "none", **_settings()}).status_code
        == 404
    )
    assert other_org_client.post(RUN_URL).status_code == 404


def test_a_viewer_reads_the_settings_but_cannot_write(world, as_user):
    viewer = as_user(world["viewer"])
    base = f"/api/campus-electrical/{world['project']}/dc-load"
    assert viewer.get(f"{base}/hires-settings").status_code == 200
    assert (
        viewer.put(
            f"{base}/hires-settings", json={"base": "none", **_settings()}
        ).status_code
        == 403
    )
    assert viewer.post(f"{base}/hires-run").status_code == 403


# ── Generate ────────────────────────────────────────────────────────────────


def _study_running(monkeypatch):
    from services.pypsa_service import PyPSAService

    def refuse(*a, **k):
        raise HTTPException(409, detail={"error_kind": "study_running", "message": "x"})

    monkeypatch.setattr(PyPSAService, "refuse_if_study_running", refuse)


def test_the_refusals_come_in_order_and_each_writes_nothing(client, ready, monkeypatch):
    """GK B (98) 7: lock 423, study running, not open, ramp unknown, no scheduled BESS, no spec; each checked
    on disk, not only by status."""
    import routers.campus_electrical as R
    from routers import projects
    from services.adequacy import grid_readiness as G
    from services.pypsa_service import PyPSAService
    from services.solver import bess_roles
    from services.solver import load_smoothing_view as V

    path, ctx = ready
    before = _marker(path)

    def locked(*a, **k):
        raise HTTPException(status_code=423, detail="locked")

    def not_open(proj):
        raise HTTPException(
            409, detail={"error_kind": "project_not_open", "message": "x"}
        )

    monkeypatch.setattr(projects, "_check_project_lock", locked)
    _study_running(monkeypatch)
    monkeypatch.setattr(R, "_smoothing_ctx", not_open)
    monkeypatch.setattr(G, "connection_ramp", lambda row: None)
    ctx.network.storage_units[bess_roles.COLUMN] = ["generation_side"]
    monkeypatch.setattr(V, "project_spec", lambda d: None)
    lifts = [
        lambda: monkeypatch.setattr(
            projects, "_check_project_lock", lambda *a, **k: None
        ),
        lambda: monkeypatch.setattr(
            PyPSAService, "refuse_if_study_running", lambda *a, **k: None
        ),
        lambda: monkeypatch.setattr(R, "_smoothing_ctx", lambda proj: ctx),
        lambda: monkeypatch.setattr(G, "connection_ramp", lambda row: RAMP),
        lambda: ctx.network.storage_units.__setitem__(bess_roles.COLUMN, ["load_side"]),
        lambda: None,
    ]
    seen = []
    for lift in lifts:
        r = client.post(RUN_URL)
        seen.append((r.status_code, "locked" if r.status_code == 423 else _kind(r)))
        assert _marker(path) == before and not (path / "dc_hires").exists(), seen
        lift()
    assert seen == [
        (423, "locked"),
        (409, "study_running"),
        (409, "project_not_open"),
        (409, "smoothing_ramp_unknown"),
        (409, "smoothing_no_scheduled_bess"),
        (409, "dc_load_spec_missing"),
    ]


def test_a_ramp_that_cannot_be_read_refuses_the_run_by_name_and_writes_nothing(
    client, ready, monkeypatch
):
    """DC 40c R3: an unreadable ramp limit is named at Generate, never read as "no ramp"."""
    import routers.campus_electrical as R
    from routers import projects
    from services.adequacy import grid_readiness as G
    from services.pypsa_service import PyPSAService

    path, ctx = ready
    before = _marker(path)
    monkeypatch.setattr(projects, "_check_project_lock", lambda *a, **k: None)
    monkeypatch.setattr(PyPSAService, "refuse_if_study_running", lambda *a, **k: None)
    monkeypatch.setattr(R, "_smoothing_ctx", lambda proj: ctx)

    def unreadable(row):
        raise G.RampUnreadable(
            "the ramp limit could not be read (the stored study basis is invalid)"
        )

    monkeypatch.setattr(G, "connection_ramp", unreadable)
    r = client.post(RUN_URL)
    assert r.status_code == 409
    assert r.json()["detail"] == {
        "error_kind": "ramp_limit_unreadable",
        "field": None,
        "message": "the ramp limit could not be read (the stored study basis is invalid)",
    }
    assert _marker(path) == before and not (path / "dc_hires").exists()


def test_a_ramp_changed_during_the_wait_is_the_one_the_run_stores(
    client, ready, monkeypatch
):
    """The first try finds the network busy and the ramp is edited meanwhile."""
    from services import study_chain
    from services.adequacy import grid_readiness as G

    ramp = [RAMP]
    monkeypatch.setattr(G, "connection_ramp", lambda row: ramp[0])
    looks = []

    def quiet(ctx):
        looks.append(1)
        if len(looks) == 1:
            ramp[0] = RAMP + 1
            return None
        return 0

    monkeypatch.setattr(study_chain, "_quiet", quiet)
    stored = []
    monkeypatch.setattr(
        RUN,
        "generate_and_store",
        lambda *a, **k: stored.append(k["ramp_mw_per_min"]) or "digest",
    )
    client.post(RUN_URL)
    assert stored == [RAMP + 1]


def test_a_second_run_while_one_is_running_is_409_and_writes_nothing(client, ready):
    path, _ = ready
    with RUN.single_flight(path):
        r = client.post(RUN_URL)
    assert r.status_code == 409 and _kind(r) == "load_profile_run_in_progress"
    assert "dc_hires" not in _marker(path) and not (path / "dc_hires").exists()


def test_single_flight_refuses_a_concurrent_holder_and_frees_on_exit(tmp_path):
    entered, release = threading.Event(), threading.Event()

    def hold():
        with RUN.single_flight(tmp_path):
            entered.set()
            release.wait(5)

    t = threading.Thread(target=hold)
    t.start()
    entered.wait(5)
    with pytest.raises(RUN.RunInProgress), RUN.single_flight(tmp_path):
        pass
    release.set()
    t.join()
    with RUN.single_flight(tmp_path):
        pass


def _state(client) -> dict:
    return client.get(f"{API}/smoothing").json()


def test_generate_with_nothing_stored_writes_no_settings_and_reads_current(
    client, ready, monkeypatch
):
    """GK B (98) (a) amended: the seed-1 defaults run in memory; the marker stays byte-identical, the run reads
    current, a later save or a change to the defaults reads it stale."""
    path, _ = ready
    before = own_path(path).read_bytes()
    r = client.post(RUN_URL)
    assert r.status_code == 200, r.text
    assert r.json()["view"]["state"] == "current"
    assert own_path(path).read_bytes() == before
    hires = json.loads((path / "dc_hires" / "manifest.json").read_text())
    assert hires["settings"]["seed"] == 1
    out = client.get(SETTINGS).json()
    assert out["assumed"] is True and out["revision"] == DS.NO_REVISION
    with monkeypatch.context() as m:  # the defaults move while nothing is stored
        m.setattr(DS, "ASSUMED_SEED", 2)
        assert _state(client)["state"] == "stale"
    assert _state(client)["state"] == "current"
    r = _put(client, out["revision"], load=out["load"], smoothing={"recovery_s": 60.0})
    assert r.json()["assumed"] is False
    assert _state(client) | {"ramp_as_run": None} == {
        "state": "stale",
        "reason": "inputs_changed",
        "message": "Out of date: the inputs changed after the last run. Run again to see the figures.",
        "ramp_as_run": None,
    }


def test_generate_on_an_inheriting_case_leaves_its_marker_alone_and_follows_its_base(
    client, ready, tmp_path, monkeypatch
):
    """GK B (98): no implicit write detaches a case from its base: the case has no own marker before or after,
    the base's is byte-identical, and a later edit to the base's spec reads the run stale."""
    from services import template_marker

    path, _ = ready
    base = tmp_path / "base"
    base.mkdir()
    base_marker = own_path(base)
    base_marker.write_bytes(own_path(path).read_bytes())
    own_path(path).unlink()
    monkeypatch.setattr(template_marker, "source_path", lambda d: base_marker)
    before = base_marker.read_bytes()
    r = client.post(RUN_URL)
    assert r.status_code == 200 and r.json()["view"]["state"] == "current", r.text
    assert not own_path(path).exists() and base_marker.read_bytes() == before
    meta = json.loads(before)
    meta["dc_load"]["spec"] = _spec(it_mw=41.0).model_dump(mode="json")
    base_marker.write_text(json.dumps(meta))
    assert _state(client)["state"] == "stale"


def test_generate_uses_the_stored_settings_and_a_moved_one_reads_stale(client, ready):
    path, _ = ready
    rev = _put(client, DS.NO_REVISION).json()["revision"]
    assert client.post(RUN_URL).json()["view"]["state"] == "current"
    hires = json.loads((path / "dc_hires" / "manifest.json").read_text())
    assert hires["settings"] == HS.model_dump(mode="json")
    rev = _put(client, rev, smoothing={"recovery_s": 120.0}).json()["revision"]
    assert _state(client)["state"] == "stale"
    assert client.post(RUN_URL).json()["view"]["state"] == "current"


def test_a_save_that_lands_mid_run_reads_the_new_run_stale(client, ready, monkeypatch):
    """GK B (98) 3: the run's digests are those of the inputs it read at the start; a PUT between generate and
    store leaves a run made from the old settings, which then reads stale."""
    from services.solver import load_smoothing_store as S

    path, _ = ready
    rev = _put(client, DS.NO_REVISION).json()["revision"]
    real = S.store_run

    def store_after_a_save(*a, **k):
        assert _put(client, rev, smoothing={"recovery_s": 60.0}).status_code == 200
        return real(*a, **k)

    monkeypatch.setattr(S, "store_run", store_after_a_save)
    r = client.post(RUN_URL)
    assert r.status_code == 200 and r.json()["view"]["state"] == "stale"
    assert r.json()["view"]["reason"] == "inputs_changed"


def test_an_engine_refusal_is_422_by_name(client, ready, monkeypatch):
    def boom(*a, **k):
        raise ValueError("no hour to window")

    monkeypatch.setattr(RUN.H, "generate_windows", boom)
    _put(client, DS.NO_REVISION)
    r = client.post(RUN_URL)
    assert r.status_code == 422 and _kind(r) == "load_profile_unbuildable"
    assert (
        "no hour to window" not in r.json()["detail"]["message"]
    )  # a fixed sentence, never the engine's text (UX)


@pytest.mark.parametrize("step", ["smooth_windows"])
def test_a_smoothing_engine_refusal_is_422_by_name_too(
    client, ready, monkeypatch, step
):
    def boom(*a, **k):
        raise ValueError("engine words")

    monkeypatch.setattr(RUN.L, step, boom)
    _put(client, DS.NO_REVISION)
    r = client.post(RUN_URL)
    assert r.status_code == 422 and _kind(r) == "load_profile_unbuildable"


@pytest.mark.parametrize("where", ["store_windows", "store_run"])
def test_a_store_failure_is_its_own_kind_not_unbuildable(
    client, ready, monkeypatch, where
):
    """GK B (#2750): a storage error is ``load_profile_store_failed``, never a bare 500 nor ``unbuildable``; a
    ValueError from a store step is not taken for an engine refusal either."""
    target = RUN.H if where == "store_windows" else RUN.S

    def disk_full(*a, **k):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(target, where, disk_full)
    _put(client, DS.NO_REVISION)
    r = client.post(RUN_URL)
    assert r.status_code == 500 and _kind(r) == "load_profile_store_failed", r.text
    assert "space" not in r.json()["detail"]["message"]
    r = client.post(RUN_URL)  # the run guard was let go
    assert _kind(r) == "load_profile_store_failed"


def test_a_malformed_save_is_422_even_while_a_study_runs(client, project, monkeypatch):
    """GK B (#2750): the body is checked before the study-running refusal."""
    _study_running(monkeypatch)
    r = client.put(
        SETTINGS, json={"base": DS.NO_REVISION, "load": {"seed": -1}, "smoothing": {}}
    )
    assert r.status_code == 422 and _kind(r) == "dc_hires_settings_invalid"
    r = _put(client, DS.NO_REVISION)
    assert r.status_code == 409 and _kind(r) == "study_running"


def test_a_save_naming_none_while_a_block_exists_is_409(client, project):
    _put(client, DS.NO_REVISION)
    before = _marker(project)
    r = _put(client, DS.NO_REVISION, smoothing={"recovery_s": 50.0})
    assert r.status_code == 409 and _kind(r) == "dc_hires_settings_changed"
    assert _marker(project) == before


def test_a_run_that_fails_midway_frees_the_lock_for_the_next(
    client, ready, monkeypatch
):
    """GK B (98): the run lock is released in a finally; a failed run leaves the next one free to run."""
    from services.solver import load_smoothing_store as S

    _put(client, DS.NO_REVISION)
    real = S.store_run

    def fail_once(*a, **k):
        monkeypatch.setattr(S, "store_run", real)
        raise OSError("disk said no")

    monkeypatch.setattr(S, "store_run", fail_once)
    assert _kind(client.post(RUN_URL)) == "load_profile_store_failed"
    r = client.post(RUN_URL)
    assert r.status_code == 200 and r.json()["view"]["state"] == "current", r.text


def test_a_stored_block_that_no_longer_validates_is_kept_and_refused(client, ready):
    """Review: Generate never replaces the user's settings with defaults behind their back."""
    path, _ = ready
    meta = _marker(path)
    meta["dc_hires"] = {
        "load": {"seed": 3, "resolution_s": 7},
        "smoothing": {},
        "assumed": False,
    }
    own_path(path).write_text(json.dumps(meta))
    r = client.post(RUN_URL)
    assert r.status_code == 409 and _kind(r) == "dc_hires_settings_stored_invalid"
    assert "in Expert, then generate again" in r.json()["detail"]["message"]
    assert _marker(path) == meta and not (path / "dc_hires").exists()


def test_a_stored_run_whose_state_cannot_be_read_now_is_still_a_200(
    client, ready, monkeypatch
):
    """Review: a busy network after the store answers the digest with view null, never a failure."""
    import routers.campus_electrical as R

    _put(client, DS.NO_REVISION)
    real = R._smoothing_call

    def busy(*a, **k):
        raise HTTPException(409, detail={"error_kind": "network_busy", "message": "x"})

    monkeypatch.setattr(R, "_smoothing_call", busy)
    r = client.post(RUN_URL)
    assert (
        r.status_code == 200
        and r.json()["view"] is None
        and len(r.json()["digest"]) == 64
    )
    monkeypatch.setattr(R, "_smoothing_call", real)
    assert _state(client)["state"] == "current"


def test_a_stored_block_that_no_longer_validates_reads_as_invalid_not_assumed(
    client, project
):
    meta = _marker(project)
    meta["dc_hires"] = {"load": {"seed": 3, "resolution_s": 7}, "smoothing": {}}
    own_path(project).write_text(json.dumps(meta))
    out = client.get(SETTINGS).json()
    assert out["stored_invalid"] is True and out["assumed"] is False
    assert out["load"] is None and out["smoothing"] is None
    assert out["stored"] == {"load": {"seed": 3, "resolution_s": 7}, "smoothing": {}}
    assert out["revision"] != DS.NO_REVISION


@pytest.mark.parametrize("value", ["yes", 1])
def test_a_stored_shaping_toggle_that_is_not_true_or_false_is_refused_by_name(
    client, ready, value
):
    """Issue 77: never coerced on read, never rewritten; the refusal names the setting and its stored value."""
    path, _ = ready
    meta = _marker(path)
    meta["dc_hires"] = {
        "load": HS.model_dump(mode="json"),
        "smoothing": {"torsional_shaping": value},
        "assumed": False,
    }
    own_path(path).write_text(json.dumps(meta))
    before = own_path(path).read_bytes()
    out = client.get(SETTINGS).json()
    assert out["stored_invalid"] is True and out["smoothing"] is None
    assert out["stored"]["smoothing"] == {"torsional_shaping": value}
    r = client.post(RUN_URL)
    assert r.status_code == 409 and _kind(r) == "dc_hires_settings_stored_invalid"
    detail = r.json()["detail"]
    assert detail["field"] == "smoothing.torsional_shaping"
    assert f"smoothing.torsional_shaping is {value!r}" in detail["message"]
    assert own_path(path).read_bytes() == before and not (path / "dc_hires").exists()
    assert DS.project_settings(path) is None  # so no stored run reads current


def test_a_stored_block_without_its_seed_names_the_missing_field(client, ready):
    path, _ = ready
    meta = _marker(path)
    meta["dc_hires"] = {"load": {}, "smoothing": {}}
    own_path(path).write_text(json.dumps(meta))
    detail = client.post(RUN_URL).json()["detail"]
    assert (
        detail["field"] == "load.seed"
        and "load.seed Field required" in detail["message"]
    )
