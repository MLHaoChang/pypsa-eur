"""The study chain's read route, its save and bundle round trips, and
Guided/Expert parity (DC chain 01).

Expert reads `GET /api/projects/{name}/study-chain`; Guided reads the project
flow, whose readiness section carries one `study_chain` row per stage. Both
derive from `services.study_chain.chain_state` with the same network probe,
pinned equal here.
"""

from __future__ import annotations

import json
import sys
import threading
import time

import pytest

from services import flow_service, project_meta, study_chain
from services.study_chain import record as R
from tests import test_viewer_role_gate as gate

baseline, helpers_state, world, as_user = (
    gate.baseline,
    gate.helpers_state,
    gate.world,
    gate.as_user,
)

LEDGER = [{"item": "PUE", "value": 1.3, "source": "template"}]
PUE = R.ledger_key(LEDGER[0])


@pytest.fixture
def key_of(project_row):
    """Name → the registry key the project's resident context is under."""
    from services import project_registry

    return lambda name: project_registry.registry_key(project_row(name))


@pytest.fixture
def ctx_of(key_of):
    from services.pypsa_service import PyPSAService

    return lambda name: PyPSAService.get_context(key_of(name))


@pytest.fixture
def net_of(key_of):
    """Name → the fingerprint a stage of that project pins (the route's probe)."""

    def _net(name):
        fp = study_chain.network_probe(name, key_of(name)).fingerprint
        assert fp, "the open project's network has no fingerprint"
        return fp

    return _net


def _seed(d, net):
    (d / "eh_template.json").write_text(
        json.dumps({"template": "eh_datacenter", "ledger": LEDGER})
    )
    study_chain.record_stage(
        d,
        "inputs",
        ledger_keys=[PUE],
        artefacts=[{"kind": "table", "id": "gaps-1"}],
        assumptions=[{"item": "PUE", "provenance": "library", "moves_result": True}],
    )
    study_chain.record_stage(
        d,
        "load",
        network_fingerprint=net,
        artefacts=[{"kind": "series", "id": "load-1"}],
    )
    study_chain.record_stage(d, "ram", status="skipped", reason="no failure data")
    study_chain.record_stage(
        d,
        "planning",
        network_fingerprint=net,
        constraints_out=[
            {"key": "gfm_mva_min", "direction": "floor", "value": 4, "source": "rbd"}
        ],
    )


def _chain(client, name):
    r = client.get(f"/api/projects/{name}/study-chain")
    assert r.status_code == 200, r.text
    return r.json()


def _st(body):
    return {s["stage"]: (s["status"], s["freshness"]) for s in body["stages"]}


def test_route_reads_every_stage(
    client, api_project, project_storage_dir, net_of, key_of, ctx_of
):
    name = api_project("chain_read")
    assert _chain(client, name)["started"] is False
    _seed(project_storage_dir(name), net_of(name))
    body = _chain(client, name)
    assert body["started"] is True and body["readable"] is True
    assert body["network"] == {"compared": True, "note": None}
    assert [s["stage"] for s in body["stages"]] == list(R.STAGES)
    st = _st(body)
    assert st["inputs"] == st["load"] == ("done", "fresh")
    assert st["ram"] == ("skipped", "fresh")
    # planning ran before time_base: out of date, its record still returned.
    assert st["planning"] == ("out_of_date", "stale")
    plan = next(s for s in body["stages"] if s["stage"] == "planning")
    assert plan["record"]["constraints_out"][0]["key"] == "gfm_mva_min"


def test_a_network_edit_marks_the_readers_out_of_date(
    client, api_project, project_storage_dir, net_of, key_of, ctx_of
):
    name = api_project("chain_net")
    _seed(project_storage_dir(name), net_of(name))
    ctx = ctx_of(name)
    with ctx.mutation_lock:
        ctx.network.add("Bus", "chain_extra_bus", v_nom=11.0)
        ctx.network_revision = int(ctx.network_revision or 0) + 1
    st = _st(_chain(client, name))
    assert st["inputs"] == ("done", "fresh")
    assert st["load"] == ("out_of_date", "stale")


def test_a_project_that_is_not_open_reads_unknown(
    client, api_project, project_storage_dir, monkeypatch, net_of, key_of, ctx_of
):
    name = api_project("chain_closed")
    _seed(project_storage_dir(name), net_of(name))
    from services.pypsa_service import PyPSAService

    monkeypatch.setattr(PyPSAService, "get_context", classmethod(lambda cls, key: None))
    body = _chain(client, name)
    assert body["network"] == {"compared": False, "note": study_chain.NOT_OPEN}
    st = _st(body)
    assert st["inputs"] == ("done", "fresh")
    assert st["load"] == ("done", "unknown")


def test_a_context_bound_to_no_project_is_not_compared(
    client, api_project, project_storage_dir, monkeypatch, net_of, key_of, ctx_of
):
    name = api_project("chain_unbound")
    _seed(project_storage_dir(name), net_of(name))
    monkeypatch.setattr(ctx_of(name), "loaded_project", None)
    assert _chain(client, name)["network"]["note"] == study_chain.NOT_OPEN


def test_a_context_bound_to_another_name_is_not_compared(
    client, api_project, project_storage_dir, monkeypatch, net_of, key_of, ctx_of
):
    name = api_project("chain_alias")
    _seed(project_storage_dir(name), net_of(name))
    ctx = ctx_of(name)
    monkeypatch.setattr(ctx, "loaded_project", name + "_x")
    assert _chain(client, name)["network"]["note"] == study_chain.NOT_OPEN


def test_a_held_mutation_lock_does_not_stop_the_comparison(
    client, api_project, project_storage_dir, net_of, key_of, ctx_of
):
    """D1: the probe takes no lock, so a poll during an edit neither waits nor
    makes the edit wait on a hash."""
    name = api_project("chain_held")
    _seed(project_storage_dir(name), net_of(name))
    ctx = ctx_of(name)
    held, release = threading.Event(), threading.Event()

    def hold():
        with ctx.mutation_lock:
            held.set()
            release.wait(10)

    t = threading.Thread(target=hold, daemon=True)
    t.start()
    try:
        assert held.wait(5)
        started = time.monotonic()
        body = _chain(client, name)
        assert time.monotonic() - started < 1
    finally:
        release.set()
        t.join(10)
    assert body["network"] == {"compared": True, "note": None}
    assert _st(body)["load"] == ("done", "fresh")


def test_a_network_that_moves_during_both_reads_reads_busy(
    client, api_project, project_storage_dir, monkeypatch, net_of, key_of, ctx_of
):
    from services.provenance_graph import runs

    name = api_project("chain_busy")
    _seed(project_storage_dir(name), net_of(name))
    real = runs._cached_fingerprint
    calls = []

    def moving(c, stamp, *, exact):
        calls.append(1)
        fp = real(c, stamp, exact=exact)
        c.network_revision = int(c.network_revision or 0) + 1
        return fp

    monkeypatch.setattr(runs, "_cached_fingerprint", moving)
    body = _chain(client, name)
    assert len(calls) == 2
    assert body["network"] == {"compared": False, "note": study_chain.BUSY}
    assert _st(body)["load"] == ("done", "unknown")


def test_a_network_that_moves_once_is_read_again(
    client, api_project, project_storage_dir, monkeypatch, net_of, key_of, ctx_of
):
    from services.provenance_graph import runs

    name = api_project("chain_moved")
    _seed(project_storage_dir(name), net_of(name))
    real = runs._cached_fingerprint
    calls = []

    def moves_once(c, stamp, *, exact):
        fp = real(c, stamp, exact=exact)
        if not calls:
            c.network_revision = int(c.network_revision or 0) + 1
        calls.append(1)
        return fp

    monkeypatch.setattr(runs, "_cached_fingerprint", moves_once)
    body = _chain(client, name)
    assert len(calls) == 2
    assert body["network"]["compared"] is True


def test_a_flow_poll_of_a_project_without_a_chain_never_probes(
    client, api_project, project_storage_dir, monkeypatch, key_of
):
    """D1: nothing stored, so the flow poll returns before any probe."""
    name = api_project("chain_none")

    def probe(*a, **k):
        raise AssertionError("network_probe called for a project with no chain")

    monkeypatch.setattr(study_chain, "network_probe", probe)
    d = project_storage_dir(name)
    assert flow_service.study_chain_items(d, name=name, cache_key=key_of(name)) == []
    assert client.get(f"/api/projects/{name}/flow").status_code == 200


def test_a_corrupt_metadata_file_is_one_flow_warning(api_project, project_storage_dir):
    """D2: nothing parsed, so no stage rows: only the named warning."""
    d = project_storage_dir(api_project("chain_corrupt"))
    (d / "metadata.json").write_text("{not json")
    rows = flow_service.study_chain_items(d)
    assert [r["code"] for r in rows] == ["study_chain_unreadable"]
    assert "metadata.json cannot be read" in rows[0]["message"]


def test_an_uncomputable_fingerprint_reads_unknown(
    client, api_project, project_storage_dir, monkeypatch, net_of, key_of, ctx_of
):
    from services.provenance_graph import runs

    name = api_project("chain_nofp")
    _seed(project_storage_dir(name), net_of(name))
    monkeypatch.setattr(runs, "_cached_fingerprint", lambda *a, **k: None)
    body = _chain(client, name)
    assert body["network"] == {"compared": False, "note": study_chain.NO_FINGERPRINT}
    assert _st(body)["load"] == ("done", "unknown")


def test_a_malformed_store_is_reported_and_left_alone(
    client, api_project, project_storage_dir, net_of, key_of, ctx_of
):
    name = api_project("chain_bad")
    d = project_storage_dir(name)
    project_meta.update_key(d, "study_chain", lambda _: ["junk"])
    before = (d / "metadata.json").read_text()
    body = _chain(client, name)
    assert body["readable"] is False and len(body["problems"]) == 1
    assert {s["status"] for s in body["stages"]} == {"unreadable"}
    rows = flow_service.study_chain_items(d)
    assert [r["code"] for r in rows] == ["study_chain_unreadable"]
    assert rows[0]["severity"] == "warning" and rows[0]["blocking"] is False
    assert (d / "metadata.json").read_text() == before


def test_route_is_project_scoped(client):
    assert client.get("/api/projects/no_such_project/study-chain").status_code == 404


def test_a_viewer_reads_and_a_non_member_is_refused(world, as_user, other_org_client):
    viewer = as_user(world["viewer"])
    assert (
        viewer.get(f"/api/projects/{world['project']}/study-chain").status_code == 200
    )
    stranger = as_user(gate._member(world["session_local"], gate._org_of(world)))
    assert (
        stranger.get(f"/api/projects/{world['project']}/study-chain").status_code == 404
    )
    assert (
        other_org_client.get(
            f"/api/projects/{world['project']}/study-chain"
        ).status_code
        == 404
    )


# ── B1 / C1: the save path carries the chain ────────────────────────────────


def _stored(d):
    return project_meta.read_key(d, "study_chain")


def test_a_save_keeps_the_chain_byte_unchanged(
    client, api_project, project_storage_dir, net_of, key_of, ctx_of
):
    name = api_project("chain_save")
    d = project_storage_dir(name)
    _seed(d, net_of(name))
    before = json.dumps(_stored(d), sort_keys=True)
    assert client.post(f"/api/projects/{name}").status_code == 200
    assert json.dumps(_stored(d), sort_keys=True) == before
    assert _st(_chain(client, name))["load"] == ("done", "fresh")


@pytest.mark.parametrize("rebind", [False, True], ids=["save-a-copy", "save-as"])
def test_a_copy_to_a_new_name_carries_the_chain(
    client, api_project, project_storage_dir, rebind, net_of, key_of, ctx_of
):
    name = api_project("chain_src")
    d = project_storage_dir(name)
    _seed(d, net_of(name))
    dst = f"chain_copy_{int(rebind)}"
    r = client.post(f"/api/projects/{dst}", params={"force": True, "rebind": rebind})
    assert r.status_code == 200, r.text
    assert _stored(project_storage_dir(dst)) == _stored(d)


def test_save_export_import_save_keeps_the_chain(
    client, api_project, project_storage_dir, net_of, key_of, ctx_of
):
    name = api_project("chain_bundle")
    src = project_storage_dir(name)
    _seed(src, net_of(name))
    before = _chain(client, name)
    assert client.post(f"/api/projects/{name}").status_code == 200
    blob = client.get(f"/api/projects/{name}/bundle").content
    r = client.post(
        "/api/projects/import_bundle?name=chain_bundle_imported",
        files={"file": ("c.pypsaproj.zip", blob, "application/zip")},
    )
    assert r.status_code in (200, 201), r.text
    imported = (
        r.json().get("imported") or r.json().get("name") or "chain_bundle_imported"
    )
    assert _stored(project_storage_dir(imported)) == _stored(src)
    info = next(p for p in client.get("/api/projects/").json() if p["name"] == imported)
    assert client.post(f"/api/projects/{info['id']}/activate").status_code == 200
    assert client.post(f"/api/projects/{imported}").status_code == 200
    assert _stored(project_storage_dir(imported)) == _stored(src)
    after = _chain(client, imported)
    assert _st(after) == _st(before)
    assert [s["record"] for s in after["stages"]] == [
        s["record"] for s in before["stages"]
    ]


def test_a_record_written_mid_save_survives_the_save(
    client, api_project, project_storage_dir, monkeypatch, net_of, key_of, ctx_of
):
    """B2 / C1: the save's metadata read-modify-write holds the metadata lock,
    so `record_stage` landing mid-save waits, and both edits survive."""
    import routers.projects as projects

    name = api_project("chain_race")
    d = project_storage_dir(name)
    net = net_of(name)
    real_read = projects._read_meta
    save_reading, go = threading.Event(), threading.Event()
    paused = {"done": False}

    def slow_read(path):
        meta = real_read(path)
        if not paused["done"] and sys._getframe(1).f_code.co_name == "_write_context":
            paused["done"] = True
            save_reading.set()
            go.wait(10)
        return meta

    monkeypatch.setattr(projects, "_read_meta", slow_read)
    results: dict = {}
    saver = threading.Thread(
        target=lambda: results.setdefault(
            "save", client.post(f"/api/projects/{name}", params={"objective": 123.0})
        ),
        daemon=True,
    )
    writer = threading.Thread(
        target=lambda: results.setdefault(
            "record", study_chain.record_stage(d, "load", network_fingerprint=net)
        ),
        daemon=True,
    )
    saver.start()
    try:
        assert save_reading.wait(10), "the save never reached its metadata read"
        writer.start()
        time.sleep(0.5)
        assert writer.is_alive(), "record_stage did not wait for the save's lock"
    finally:
        go.set()
        saver.join(30)
        writer.join(30)
    assert results["save"].status_code == 200, results["save"].text
    meta = real_read(d)
    assert meta["objective"] == 123.0
    assert set(meta["study_chain"]["records"]) == {"load"}


# ── Guided / Expert parity ──────────────────────────────────────────────────


def _expert_view(body):
    return [
        (s["stage"], s["status"], s["freshness"], s["stale_because"])
        for s in body["stages"]
    ]


def _guided_view(items):
    rows = [i for i in items if i["code"] != "study_chain_unreadable"]
    out = []
    for i in rows:
        status, freshness, because = i["_value"].split("|")
        out.append(
            (
                i["code"].removeprefix("study_chain_"),
                status,
                None if freshness == "None" else freshness,
                because.split(",") if because else [],
            )
        )
    return out


def test_guided_flow_rows_and_expert_route_read_the_same_record(
    client, api_project, project_storage_dir, net_of, key_of, ctx_of
):
    name = api_project("chain_parity")
    d = project_storage_dir(name)
    key = key_of(name)
    assert flow_service.study_chain_items(d, name=name, cache_key=key) == []
    _seed(d, net_of(name))

    def both():
        return (
            _expert_view(_chain(client, name)),
            _guided_view(flow_service.study_chain_items(d, name=name, cache_key=key)),
        )

    expert, guided = both()
    assert guided == expert
    rows = {
        i["code"]: i
        for i in flow_service.study_chain_items(d, name=name, cache_key=key)
    }
    assert (
        rows["study_chain_ram"]["message"]
        == "Study step 4, Reliability (RAM): skipped: no failure data."
    )
    assert "results are kept" in rows["study_chain_planning"]["message"]
    assert rows["study_chain_planning"]["severity"] == "warning"
    assert rows["study_chain_inputs"]["severity"] == "info"
    assert {i["blocking"] for i in rows.values()} == {False}
    assert {i["target"]["section"] for i in rows.values()} == {"readiness"}
    # A ledger edit and a failed attempt move both views alike.
    (d / "eh_template.json").write_text(
        json.dumps(
            {"template": "eh_datacenter", "ledger": [dict(LEDGER[0], value=1.5)]}
        )
    )
    study_chain.mark_attempt(d, "ram", "failed", reason="no data")
    expert, guided = both()
    assert guided == expert
    assert expert[0][1] == "out_of_date"
    assert expert[3][1] == "failed"


def test_project_flow_carries_the_stage_rows(
    client, api_project, project_storage_dir, net_of, key_of, ctx_of
):
    """The rows reach the Guided flow payload itself, with the route's probe."""
    name = api_project("chain_flow")
    _seed(project_storage_dir(name), net_of(name))
    r = client.get(f"/api/projects/{name}/flow")
    assert r.status_code == 200, r.text
    items = [
        i
        for s in r.json()["sections"]
        for i in s["items"]
        if i["source"] == "study_chain"
    ]
    assert [i["code"] for i in items] == [f"study_chain_{s}" for s in R.STAGES]
    by = {i["code"]: i["message"] for i in items}
    assert "Not yet checked" not in by["study_chain_load"]


def _busy_metadata(monkeypatch):
    import contextlib

    @contextlib.contextmanager
    def busy(*a, **k):
        raise TimeoutError("project metadata busy")
        yield  # pragma: no cover

    monkeypatch.setattr(project_meta, "locked", busy)


@pytest.mark.parametrize(
    "call",
    [
        lambda c, n: c.patch(
            f"/api/projects/{n}/settings", json={"derive_lengths_from_geometry": True}
        ),
        lambda c, n: c.put(
            f"/api/projects/{n}/profiles/weather",
            json={"source": "synthetic", "year": 2019},
        ),
        lambda c, n: c.delete(f"/api/projects/{n}/profiles/weather"),
        lambda c, n: c.post(f"/api/projects/{n}"),
    ],
    ids=["settings", "weather_put", "weather_delete", "save"],
)
def test_a_busy_metadata_lock_is_a_named_409(client, api_project, monkeypatch, call):
    """D3: the lock's timeout is a named answer, never a 500."""
    name = api_project("chain_meta_busy")
    _busy_metadata(monkeypatch)
    r = call(client, name)
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["error_kind"] == "project_metadata_busy"


def test_rename_logs_a_name_sync_the_busy_lock_skipped(
    client, api_project, monkeypatch, caplog
):
    """D3: a rename whose metadata lock stays busy still renames (the DB is
    authoritative) and says which pointer it left unsynced."""
    name = api_project("chain_rename_busy")
    _busy_metadata(monkeypatch)
    with caplog.at_level("WARNING", logger="routers.projects"):
        r = client.post(f"/api/projects/{name}/rename", json={"new_name": name + "_2"})
    assert r.status_code == 200, r.text
    assert any("name pointer" in m and "not synced" in m for m in caplog.messages)


def test_a_settings_patch_racing_a_record_keeps_both_keys(
    client, api_project, project_storage_dir, monkeypatch, net_of
):
    """D4 / H6: the settings PATCH takes the metadata lock, so a
    `record_stage` mid-write does not drop it, nor it the record."""
    from services import project_settings

    name = api_project("chain_settings_race")
    d = project_storage_dir(name)
    net = net_of(name)
    real = project_meta.atomic_write_text
    inside, go = threading.Event(), threading.Event()

    def paused(path, text):
        inside.set()
        go.wait(10)
        return real(path, text)

    monkeypatch.setattr(project_meta, "atomic_write_text", paused)
    results: dict = {}
    recorder = threading.Thread(
        target=lambda: study_chain.record_stage(d, "load", network_fingerprint=net),
        daemon=True,
    )
    patcher = threading.Thread(
        target=lambda: results.setdefault(
            "patch",
            client.patch(
                f"/api/projects/{name}/settings",
                json={"derive_lengths_from_geometry": True},
            ),
        ),
        daemon=True,
    )
    recorder.start()
    try:
        assert inside.wait(5), "record_stage never reached its write"
        patcher.start()
        time.sleep(0.5)
        assert patcher.is_alive(), "the settings PATCH did not wait for the lock"
    finally:
        go.set()
        recorder.join(30)
        patcher.join(30)
    assert results["patch"].status_code == 200, results["patch"].text
    meta = project_meta.read_meta(d)
    assert meta[project_settings.SETTINGS_KEY]["derive_lengths_from_geometry"] is True
    assert set(meta["study_chain"]["records"]) == {"load"}


def _writes_inside_the_meta_lock(monkeypatch):
    """Every `_write_meta` of the routes must run inside `project_meta.locked`
    of the same folder; returns the folders written."""
    import contextlib
    import pathlib

    import routers.projects as projects

    held: list = []
    written: list = []
    real_locked, real_write = project_meta.locked, projects._write_meta

    @contextlib.contextmanager
    def locked(d, *a, **k):
        with real_locked(d, *a, **k):
            held.append(pathlib.Path(d).resolve())
            try:
                yield
            finally:
                held.pop()

    def write(d, meta):
        d = pathlib.Path(d).resolve()
        assert d in held, f"metadata.json of {d} written outside its lock"
        written.append(d)
        return real_write(d, meta)

    monkeypatch.setattr(project_meta, "locked", locked)
    monkeypatch.setattr(projects, "_write_meta", write)
    return written


def test_rename_writes_metadata_under_the_lock(
    client, api_project, project_storage_dir, monkeypatch
):
    """B2 / B5: the rename's name sync holds the metadata lock."""
    name = api_project("chain_rename_lock")
    written = _writes_inside_the_meta_lock(monkeypatch)
    r = client.post(f"/api/projects/{name}/rename", json={"new_name": name + "_2"})
    assert r.status_code == 200, r.text
    assert project_storage_dir(name + "_2").resolve() in written


def test_a_scenario_child_writes_metadata_under_the_lock(
    client, api_project, project_storage_dir, monkeypatch
):
    """B2 / B5: the scenario child's metadata write holds the metadata lock."""
    name = api_project("chain_child_lock")
    written = _writes_inside_the_meta_lock(monkeypatch)
    child = name + "_child"
    r = client.post(
        f"/api/projects/{name}/scenarios", json={"name": child, "description": "x"}
    )
    assert r.status_code in (200, 201), r.text
    assert project_storage_dir(child).resolve() in written
