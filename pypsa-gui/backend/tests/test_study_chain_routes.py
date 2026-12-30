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
from tests.held_lock import held_elsewhere, held_never_waited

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


@pytest.mark.parametrize(
    "reason",
    ["half \ud800", "a long note " * 2_000, "a long note " * 300_000],
    ids=["half", "long", "several MB"],
)
def test_the_page_names_a_note_that_no_answer_can_carry(
    client, api_project, project_storage_dir, reason
):
    name = api_project("chain_note")
    d = project_storage_dir(name)
    study_chain.mark_attempt(d, "ram", "failed", reason="no data")
    path = d / "metadata.json"
    meta = json.loads(path.read_text())
    meta["study_chain"]["attempts"]["ram"]["reason"] = reason
    path.write_text(json.dumps(meta))
    body = _chain(client, name)
    (row,) = (s for s in body["stages"] if s["stage"] == "ram")
    assert row["status"] == R.UNREADABLE
    assert "the stored attempt does not fit the attempt schema" in json.dumps(row)
    assert "a long note" not in json.dumps(body) and "half" not in json.dumps(row)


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
    """D1 / READ-EPOCH-1: a poll during an edit takes no lock and does not
    wait; it compares against the committed state's cached fingerprint."""
    name = api_project("chain_held")
    _seed(project_storage_dir(name), net_of(name))
    net_of(name)  # the committed state's fingerprint, cached before the edit
    ctx = ctx_of(name)
    with held_never_waited(ctx):
        body = _chain(client, name)
    assert body["network"] == {"compared": True, "note": None}
    assert _st(body)["load"] == ("done", "fresh")


@pytest.fixture(params=["one-recipe", "two-recipes"])
def recipes(request, monkeypatch):
    """GK B R6: a probe test that hooks the input hash runs on the single-recipe read and again with a second
    recipe vouching, where the probe hashes through `runs.input_digest_set` instead (`_probe_hook`). Both start
    from the newest shipped recipe alone, so each count holds whatever the shipped list holds."""
    from services import workflow_tools

    monkeypatch.setattr(
        workflow_tools, "INPUT_RECIPES", workflow_tools.INPUT_RECIPES[:1]
    )
    if request.param == "two-recipes":
        from tests.test_input_recipes import newer_recipe

        newer_recipe(monkeypatch)
    return request.param


def _probe_hook(monkeypatch, recipes, wrap):
    """Hook the hash the probe reads through: `runs.input_fingerprint` with one recipe,
    `runs.input_digest_set` with two. `wrap(real, c, exact)` runs in its place. Returns the real one."""
    from services import workflow_tools
    from services.provenance_graph import runs

    seam = "input_fingerprint" if recipes == "one-recipe" else "input_digest_set"
    real = getattr(runs, seam)

    def hooked(c, *, exact=False):
        found = wrap(real, c, exact)
        if seam == "input_digest_set" and found[0] is not None:
            # The variant hashes under both recipes: it cannot pass on the single-recipe read.
            assert len(workflow_tools.vouching_recipes()) == len(found[1]) == 2
        return found

    runs._clear_cache_for_tests()
    monkeypatch.setattr(runs, seam, hooked)
    return seam, real


def _hash_with(monkeypatch, during, recipes="one-recipe"):
    """Every input hash of the probe runs ``during(ctx)`` first; the cache
    starts empty, so the probe hashes."""
    calls = []

    def hashing(real, c, exact):
        calls.append(1)
        during(c, len(calls))
        return real(c, exact=exact)

    _probe_hook(monkeypatch, recipes, hashing)
    return calls


def test_a_network_that_moves_during_both_reads_reads_busy(
    client,
    api_project,
    project_storage_dir,
    monkeypatch,
    net_of,
    key_of,
    ctx_of,
    recipes,
):
    name = api_project("chain_busy")
    _seed(project_storage_dir(name), net_of(name))

    def move(c, n):
        c.network_revision = int(c.network_revision or 0) + 1

    calls = _hash_with(monkeypatch, move, recipes)
    body = _chain(client, name)
    assert len(calls) == 2
    assert body["network"] == {"compared": False, "note": study_chain.BUSY}
    assert _st(body)["load"] == ("done", "unknown")


def test_a_network_that_moves_once_is_read_again(
    client,
    api_project,
    project_storage_dir,
    monkeypatch,
    net_of,
    key_of,
    ctx_of,
    recipes,
):
    name = api_project("chain_moved")
    _seed(project_storage_dir(name), net_of(name))

    def move_once(c, n):
        if n == 1:
            c.network_revision = int(c.network_revision or 0) + 1

    calls = _hash_with(monkeypatch, move_once, recipes)
    body = _chain(client, name)
    assert len(calls) == 2
    assert body["network"]["compared"] is True


def test_a_gated_write_that_runs_during_the_hash_is_not_kept(
    client,
    api_project,
    project_storage_dir,
    monkeypatch,
    net_of,
    key_of,
    ctx_of,
    recipes,
):
    """READ-EPOCH-1: a gated write that begins and ends during the hash moves
    the epoch, so that hash is dropped and read again."""
    name = api_project("chain_epoch_move")
    _seed(project_storage_dir(name), net_of(name))

    def gated_write(c, n):
        if n == 1:
            c.write_epoch.begin()
            c.write_epoch.end()

    calls = _hash_with(monkeypatch, gated_write, recipes)
    body = _chain(client, name)
    assert len(calls) == 2
    assert body["network"]["compared"] is True


def _bus_edit(ctx):
    """Change one bus's v_nom in place; returns the undo."""
    n = ctx.network
    bus = n.buses.index[0]
    before = n.buses.at[bus, "v_nom"]
    n.buses.loc[bus, "v_nom"] = before * 2 + 1

    def revert():
        n.buses.loc[bus, "v_nom"] = before

    return revert


def test_a_write_in_flight_under_the_lock_is_never_read(
    client, api_project, project_storage_dir, net_of, key_of, ctx_of
):
    """READ-EPOCH-1: under the mutation lock (a REST edit, this thread
    included) the probe reads the committed fingerprint or busy, never the
    edit; after the rollback it reads the committed one."""
    from services.provenance_graph import runs

    name = api_project("chain_inflight_lock")
    committed = net_of(name)
    ctx = ctx_of(name)
    with ctx.mutation_lock:
        revert = _bus_edit(ctx)
        assert study_chain.network_probe(name, key_of(name)).fingerprint == committed
        runs._clear_cache_for_tests()
        assert study_chain.network_probe(
            name, key_of(name)
        ) == study_chain.NetworkProbe(None, study_chain.BUSY)
        revert()
    assert study_chain.network_probe(name, key_of(name)).fingerprint == committed


def test_a_write_in_flight_under_the_epoch_is_never_read(
    client, api_project, project_storage_dir, net_of, key_of, ctx_of
):
    """READ-EPOCH-1: while a gated write holds the epoch odd (on another
    thread) the probe reads the committed fingerprint or busy, never the
    edit, and does not wait; after the rollback it reads the committed one."""
    from services.provenance_graph import runs

    name = api_project("chain_inflight_epoch")
    committed = net_of(name)
    ctx = ctx_of(name)
    began, done = threading.Event(), threading.Event()
    gave_up = threading.Event()
    reverts = []

    def writer():
        ctx.write_epoch.begin()
        reverts.append(_bus_edit(ctx))
        began.set()
        if not done.wait(60):
            gave_up.set()
        reverts[0]()
        ctx.write_epoch.end()

    t = threading.Thread(target=writer, daemon=True)
    t.start()
    try:
        assert began.wait(5)
        assert study_chain.network_probe(name, key_of(name)).fingerprint == committed
        runs._clear_cache_for_tests()
        probe = study_chain.network_probe(name, key_of(name))
        assert not gave_up.is_set(), "the probe waited for the write to end"
        assert probe == study_chain.NetworkProbe(None, study_chain.BUSY)
    finally:
        done.set()
        t.join(10)
    assert study_chain.network_probe(name, key_of(name)).fingerprint == committed


def test_the_probe_never_blocks_a_writer(
    client,
    api_project,
    project_storage_dir,
    monkeypatch,
    net_of,
    key_of,
    ctx_of,
    recipes,
):
    """A writer that arrives during the hash takes the lock at once; the
    hash it overlapped is not kept."""
    name = api_project("chain_writer_first")
    net_of(name)
    ctx = ctx_of(name)
    waited = []

    def writer_arrives(c, n):
        if n == 1:
            got, release = threading.Event(), threading.Event()

            def write():
                started = time.monotonic()
                with c.mutation_lock:
                    waited.append(time.monotonic() - started)
                    got.set()
                    release.wait(10)

            t = threading.Thread(target=write, daemon=True)
            t.start()
            assert got.wait(5)
            writer_arrives.release, writer_arrives.thread = release, t

    calls = _hash_with(monkeypatch, writer_arrives, recipes)
    try:
        probe = study_chain.network_probe(name, key_of(name))
    finally:
        writer_arrives.release.set()
        writer_arrives.thread.join(10)
    assert waited and waited[0] < 1
    assert len(calls) == 1
    assert probe == study_chain.NetworkProbe(None, study_chain.BUSY)
    assert ctx.mutation_lock.acquire(blocking=False)
    ctx.mutation_lock.release()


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
    # Plain words on the card; the developer reason stays in the details field.
    assert rows[0]["message"] == (
        "Study chain: part of the stored study cannot be read. "
        "Run the affected steps again."
    )
    assert "metadata.json cannot be read" in rows[0]["_value"]


def test_an_uncomputable_fingerprint_reads_unknown(
    client,
    api_project,
    project_storage_dir,
    monkeypatch,
    net_of,
    key_of,
    ctx_of,
    recipes,
):
    name = api_project("chain_nofp")
    _seed(project_storage_dir(name), net_of(name))
    calls = []

    def unreadable(real, c, exact):
        calls.append(1)
        return None if recipes == "one-recipe" else (None, frozenset())

    _probe_hook(monkeypatch, recipes, unreadable)
    body = _chain(client, name)
    assert body["network"] == {"compared": False, "note": study_chain.NO_FINGERPRINT}
    assert _st(body)["load"] == ("done", "unknown")
    assert calls  # the hook steered the probe's read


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
    for msg in by.values():
        assert "; " not in msg and "ledger" not in msg


def test_stage_words_have_no_semicolon_chain():
    from services.flow_service import _STAGE_WORDS

    assert "kept. Run it again." in _STAGE_WORDS["out_of_date"][1]
    assert all(";" not in w for _, w in _STAGE_WORDS.values())


def _busy_metadata(monkeypatch):
    import contextlib

    @contextlib.contextmanager
    def busy(*a, **k):
        raise project_meta.MetadataBusy("project metadata busy")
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


@pytest.mark.parametrize(
    "call, target",
    [
        (
            lambda c, n: c.patch(
                f"/api/projects/{n}/settings",
                json={"derive_lengths_from_geometry": True},
            ),
            ("routers.projects", "_read_meta"),
        ),
        (
            lambda c, n: c.put(
                f"/api/projects/{n}/profiles/weather",
                json={"source": "synthetic", "year": 2019},
            ),
            ("services.profile_gen.weather_prefs", "_read"),
        ),
        (
            lambda c, n: c.delete(f"/api/projects/{n}/profiles/weather"),
            ("services.profile_gen.weather_prefs", "_read"),
        ),
    ],
    ids=["settings", "weather_put", "weather_delete"],
)
def test_a_timeout_inside_the_locked_block_is_not_metadata_busy(
    client, api_project, monkeypatch, call, target
):
    """GK B 3: only the lock's own timeout is project_metadata_busy."""
    import importlib

    name = api_project("chain_body_timeout")

    def slow(*a, **k):
        raise TimeoutError("something else timed out")

    monkeypatch.setattr(importlib.import_module(target[0]), target[1], slow)
    try:
        r = call(client, name)
    except TimeoutError:
        return  # passed on as it is
    assert r.status_code == 500, r.text
    assert "project_metadata_busy" not in r.text


def test_rename_writes_the_childs_parent_pointer_under_the_lock(
    client, api_project, project_storage_dir, monkeypatch
):
    """GK B 4: a rename's sync of a child's parent pointer holds that child's
    metadata lock."""
    name = api_project("chain_rename_parent")
    child = name + "_child"
    r = client.post(
        f"/api/projects/{name}/scenarios", json={"name": child, "description": "x"}
    )
    assert r.status_code in (200, 201), r.text
    written = _writes_inside_the_meta_lock(monkeypatch)
    r = client.post(f"/api/projects/{name}/rename", json={"new_name": name + "_2"})
    assert r.status_code == 200, r.text
    assert project_storage_dir(child).resolve() in written
    assert (
        project_meta.read_meta(project_storage_dir(child))["parent_project"]
        == name + "_2"
    )


def test_a_flow_poll_of_an_unreadable_store_never_probes(
    api_project, project_storage_dir, monkeypatch, key_of
):
    """GK A N1: a store that cannot be read is the one warning; the poll
    never probes the network for it."""
    name = api_project("chain_bad_noprobe")
    d = project_storage_dir(name)

    def probe(*a, **k):
        raise AssertionError("network_probe called for an unreadable store")

    monkeypatch.setattr(study_chain, "network_probe", probe)
    (d / "metadata.json").write_text("{not json")
    rows = flow_service.study_chain_items(d, name=name, cache_key=key_of(name))
    assert [r["code"] for r in rows] == ["study_chain_unreadable"]
    (d / "metadata.json").write_text(json.dumps({"study_chain": []}))
    rows = flow_service.study_chain_items(d, name=name, cache_key=key_of(name))
    assert [r["code"] for r in rows] == ["study_chain_unreadable"]


def test_the_pin_reads_under_the_mutation_lock(
    api_project, monkeypatch, net_of, key_of, ctx_of, recipes
):
    """GK A B1: a stage's pin hashes a committed state, under the lock."""
    from services.provenance_graph import runs

    name = api_project("chain_pin_lock")
    ctx = ctx_of(name)
    owned = []
    real = runs.input_fingerprint

    def spy(c, *, exact=False):
        owned.append(c.mutation_lock._is_owned())
        return real(c, exact=exact)

    runs._clear_cache_for_tests()
    monkeypatch.setattr(runs, "input_fingerprint", spy)
    assert study_chain.current_network_fingerprint(name, key_of(name))
    assert owned == [True]
    assert ctx.mutation_lock.acquire(blocking=False)
    ctx.mutation_lock.release()


def test_the_pin_gives_up_on_a_held_lock(api_project, monkeypatch, key_of, ctx_of):
    """GK A B1: behind a long write (a solve) the pin waits a bounded time,
    then pins nothing."""
    import harness.runner

    name = api_project("chain_pin_held")
    ctx = ctx_of(name)
    monkeypatch.setattr(harness.runner, "LOCK_TIMEOUT_SECONDS", 0.2)
    with held_elsewhere(ctx.mutation_lock):
        assert study_chain.current_network_fingerprint(name, key_of(name)) is None


def test_the_pin_refuses_inside_a_gated_write(api_project, key_of, ctx_of):
    """GK A B1: on a gated write's own thread the state may yet be rolled
    back, so nothing is pinned."""
    name = api_project("chain_pin_gated")
    ctx = ctx_of(name)
    ctx.write_epoch.begin()
    try:
        with ctx.mutation_lock:
            assert study_chain.current_network_fingerprint(name, key_of(name)) is None
    finally:
        ctx.write_epoch.end()
    assert study_chain.current_network_fingerprint(name, key_of(name))


def test_the_pin_hashes_afresh_after_an_edit_a_poll_cached_before(
    api_project, net_of, key_of, ctx_of
):
    """GK B 1(a): a REST edit commits before its bump lands; the probe's
    cache still holds the old state, the pin never reads it."""
    from services.provenance_graph import runs

    name = api_project("chain_pin_fresh")
    old = net_of(name)  # a poll caches the old state
    ctx = ctx_of(name)
    with ctx.mutation_lock:
        revert = _bus_edit(ctx)  # committed; the middleware has not bumped yet
    try:
        assert study_chain.network_probe(name, key_of(name)).fingerprint == old
        pin = study_chain.current_network_fingerprint(name, key_of(name))
        assert pin == runs.input_fingerprint(ctx, exact=False) != old
    finally:
        revert()


def test_the_pin_hashes_afresh_after_an_edit_inside_the_probes_hash(
    api_project, monkeypatch, key_of, ctx_of, recipes
):
    """GK B 1(b): an edit that takes and lets go of the lock inside the
    probe's hash (before its bump) may be cached by the probe; the pin hashes
    what the network holds."""
    from services.provenance_graph import runs

    name = api_project("chain_pin_torn")
    ctx = ctx_of(name)
    reverts = []

    def hash_then_edit(real, c, exact):
        fp = real(c, exact=exact)
        if not reverts:
            with c.mutation_lock:  # lands after the read, before any bump
                reverts.append(_bus_edit(c))
        return fp

    seam, real = _probe_hook(monkeypatch, recipes, hash_then_edit)
    try:
        cached = study_chain.network_probe(name, key_of(name)).fingerprint
        assert reverts  # the hook ran inside the probe's hash
        monkeypatch.setattr(runs, seam, real)  # the hook only; the recipes stay
        pin = study_chain.current_network_fingerprint(name, key_of(name))
        assert pin == runs.input_fingerprint(ctx, exact=False) != cached
    finally:
        for r in reverts:
            r()
