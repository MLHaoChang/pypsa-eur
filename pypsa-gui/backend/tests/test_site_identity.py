"""
D06 native target lifecycle identity, through the real routes. A placement or
footprint key (`<Class>:<name>`) binds to one component INSTANCE: the uid that
`services.component_identity` keeps in the network's own meta. The uid moves
with the network through rename, delete, undo, Save-As, scenario copy and
replace, so a stale key never aliases a same-name component, whatever a
sidecar hook did.
"""

from __future__ import annotations

import json

import pytest

from services import site_service as ss

FOOT = {"width_m": 4.0, "depth_m": 2.0}
PLACE = {"x": 5.0, "y": 5.0, "heading": 90}
SITE = {
    "id": "campus",
    "name": "Campus",
    "buses": ["B1"],
    "origin": {"lng": 11.58, "lat": 48.14},
    "boundary": [[11.579, 48.139], [11.581, 48.139], [11.581, 48.141]],
    "placements": {"Generator:gas": PLACE},
}
DOC = {"version": 1, "sites": [SITE], "asset_footprints": {"Generator:gas": FOOT}}
KEY = "Generator:gas"


@pytest.fixture
def placed(client, api_project, project_storage_dir):
    name = api_project("ident")
    assert client.put(f"/api/projects/{name}/sites", json=DOC).status_code == 200
    return name, project_storage_dir(name)


def _sites(client, name):
    r = client.get(f"/api/projects/{name}/sites")
    assert r.status_code == 200, r.text
    return r.json()


def _bound(doc, key=KEY):
    return key in doc["sites"][0]["placements"] and key in doc.get(
        "asset_footprints", {}
    )


def _placed(doc, key=KEY):
    return key in doc["sites"][0]["placements"]


def _absent(doc, key=KEY):
    return key not in doc["sites"][0]["placements"] and key not in doc.get(
        "asset_footprints", {}
    )


def _delete_and_recreate(client):
    assert client.delete("/api/network/generators/gas").status_code in (200, 204)
    r = client.post(
        "/api/network/generators", json={"name": "gas", "bus": "B1", "carrier": "gas"}
    )
    assert r.status_code in (200, 201), r.text


def test_a_put_binds_each_key_to_the_component_instance(client, placed):
    name, project = placed
    doc = _sites(client, name)
    assert _bound(doc) and "unbound_keys" not in doc
    assert isinstance(ss.read_sites(project)["bindings"][KEY], str)


def test_delete_then_same_name_recreate_inherits_nothing(client, placed):
    name, _project = placed
    _delete_and_recreate(client)
    doc = _sites(client, name)
    assert _absent(doc)
    assert doc["unbound_keys"] == [KEY]


def test_a_failed_delete_hook_still_leaves_nothing_to_inherit(
    client, placed, monkeypatch
):
    name, project = placed

    def fail(*_a, **_k):
        raise OSError("disk full")

    monkeypatch.setattr(ss, "write_sites", fail)
    _delete_and_recreate(client)
    monkeypatch.undo()
    assert KEY in ss.read_sites(project)["asset_footprints"]  # the hook did fail
    assert _absent(_sites(client, name))


def test_rename_follows_and_undo_of_the_rename_brings_the_old_key_back(client, placed):
    name, _project = placed
    r = client.put("/api/network/generators/gas", json={"name": "gas2", "bus": "B1"})
    assert r.status_code == 200, r.text
    doc = _sites(client, name)
    assert _bound(doc, "Generator:gas2") and _absent(doc)
    assert client.post("/api/network/undo").status_code == 200
    doc = _sites(client, name)
    assert _bound(doc) and _absent(doc, "Generator:gas2")


def test_undo_of_a_delete_rebinds_the_restored_component(client, placed):
    name, _project = placed
    assert client.delete("/api/network/generators/gas").status_code in (200, 204)
    assert _absent(_sites(client, name))
    assert client.post("/api/network/undo").status_code == 200
    # The delete hook drops the footprint as before; the placement was kept, hidden, and comes back.
    assert _placed(_sites(client, name))


def test_a_put_carries_hidden_entries_forward_for_undo(client, placed):
    name, project = placed
    assert client.delete("/api/network/generators/gas").status_code in (200, 204)
    doc = _sites(client, name)  # the client never sees the stale key ...
    assert client.put(f"/api/projects/{name}/sites", json=doc).status_code == 200
    assert client.post("/api/network/undo").status_code == 200
    assert _placed(
        _sites(client, name)
    )  # ... and a save of what it sees does not drop it


def test_replacing_the_network_unbinds_same_named_components(
    client, placed, install_network
):
    from tests.conftest import build_network

    name, _project = placed
    install_network(build_network())  # a foreign network that also has a "gas" ...
    _save(client, name)  # ... saved over the project
    doc = _sites(client, name)
    assert _absent(doc) and doc["unbound_keys"] == [KEY]


def _save(client, name):
    r = client.post(f"/api/projects/{name}", params={"force": True, "rebind": True})
    assert r.status_code == 200, r.text


def test_save_as_keeps_the_binding_in_the_copy_only(client, placed):
    name, _project = placed
    _save(client, name)  # the uid minted by the PUT reaches the source's network
    assert (
        client.post("/api/projects/copy", params={"rebind": "true"}).status_code == 200
    )
    assert _bound(_sites(client, "copy"))
    _delete_and_recreate(client)
    _save(client, "copy")
    assert _absent(_sites(client, "copy"))
    assert client.get(f"/api/projects/{name}").status_code == 200
    assert _bound(_sites(client, name))  # the source's component was never touched


def test_a_put_in_a_copy_leaves_the_source_untouched(
    client, placed, project_storage_dir
):
    name, project = placed
    _save(client, name)
    before = (project / ss.SITES_FILE).read_bytes()
    assert (
        client.post("/api/projects/copy", params={"rebind": "true"}).status_code == 200
    )
    moved = _sites(client, "copy")
    moved["sites"][0]["placements"][KEY] = {"x": 99.0, "y": 0.0, "heading": 0}
    moved["sites"][0]["placements"]["Generator:solar"] = PLACE
    assert client.put("/api/projects/copy/sites", json=moved).status_code == 200
    assert (project / ss.SITES_FILE).read_bytes() == before
    assert (
        ss.read_sites(project_storage_dir("copy"))["bindings"][KEY]
        == ss.read_sites(project)["bindings"][KEY]
    )


def test_scenario_copy_keeps_the_binding(client, placed):
    name, _project = placed
    _save(client, name)  # a branch copies the project as saved
    r = client.post(
        f"/api/projects/{name}/scenarios", json={"name": "child", "description": "x"}
    )
    assert r.status_code in (200, 201), r.text
    assert client.get("/api/projects/child").status_code == 200
    assert _bound(_sites(client, "child"))


def test_a_legacy_document_reads_by_name_until_the_first_put_binds_it(
    client, api_project, project_storage_dir
):
    name = api_project("legacy")
    project = project_storage_dir(name)
    ss.write_sites(project, {**DOC, "sites": [dict(SITE)]})  # pre-D06: no bindings
    doc = _sites(client, name)
    assert _bound(doc) and "bindings" not in ss.read_sites(
        project
    )  # a read keeps name semantics, writes nothing
    assert client.put(f"/api/projects/{name}/sites", json=doc).status_code == 200
    assert KEY in ss.read_sites(project)["bindings"]
    _delete_and_recreate(client)
    assert _absent(_sites(client, name))


def test_a_get_never_writes(client, placed, monkeypatch):
    """A read neither mints a uid nor writes the file. Minting is watched where the requests run (the test
    thread's `get_network()` is not the requests' network): a minting call fails the request."""
    from services import component_identity as ci
    from services import dirty_state

    from services.site_scene import store

    name, project = placed  # bound, so the read resolves a uid to a name
    digest = store.legacy_site_digest(ss.read_sites(project), "campus")
    assert (
        client.post(
            f"/api/projects/{name}/sites/campus/scene/adopt",
            json={"expected_digest": digest},
        ).status_code
        == 200
    )  # a scene to read
    dirty_state.clear()
    before = (project / ss.SITES_FILE).read_bytes()

    def no_mint(*_a, **_k):
        raise AssertionError("a read minted a uid")

    monkeypatch.setattr(ci, "uid_for", no_mint)
    monkeypatch.setattr(ci, "_root", no_mint)
    assert _sites(client, name)["sites"]
    assert client.get(f"/api/projects/{name}/sites/campus/scene").status_code == 200
    assert (project / ss.SITES_FILE).read_bytes() == before
    assert not dirty_state.is_dirty()


def test_a_malformed_binding_is_refused(client, placed):
    name, _project = placed
    for bad in (
        {KEY: 7},
        {KEY: "not-a-uuid"},
        {"Carrier:gas": "0f8fad5b-d9cb-469f-a165-70867728950e"},
        {
            KEY: "0f8fad5b-d9cb-469f-a165-70867728950e",
            "Bus:B1": "0f8fad5b-d9cb-469f-a165-70867728950e",
        },
        {
            KEY: "0f8fad5b-d9cb-469f-a165-70867728950e",
            "Bus:B1": "0F8FAD5B-D9CB-469F-A165-70867728950E",
        },
        {
            KEY: "0f8fad5b-d9cb-469f-a165-70867728950e",
            "Bus:B1": "0f8fad5bd9cb469fa16570867728950e",
        },
    ):
        r = client.put(f"/api/projects/{name}/sites", json={**DOC, "bindings": bad})
        assert r.status_code == 422 and "bindings" in r.text, bad
    # Well-formed but unknown (an undo can bring it back): accepted, and reads unbound.
    r = client.put(
        f"/api/projects/{name}/sites",
        json={**DOC, "bindings": {KEY: "0f8fad5b-d9cb-469f-a165-70867728950e"}},
    )
    assert r.status_code == 200 and _sites(client, name)["unbound_keys"] == [KEY]


def test_an_edit_keeps_the_binding(client, placed):
    """An edit removes and re-adds the row under its name: still the same instance."""
    name, project = placed
    uid = ss.read_sites(project)["bindings"][KEY]
    r = client.put(
        "/api/network/generators/gas", json={"name": "gas", "bus": "B1", "p_nom": 42.0}
    )
    assert r.status_code == 200, r.text
    doc = _sites(client, name)
    assert _bound(doc) and "unbound_keys" not in doc
    assert ss.read_sites(project)["bindings"][KEY] == uid


def test_a_removal_that_skips_the_purge_still_leaves_nothing_to_inherit(
    client, api_project, monkeypatch
):
    """The vintage orphan cleanup removes rows without `purge_component_side_data`."""
    from services.pypsa_service import PyPSAService

    name, key = api_project("vint"), "Generator:gas@2030"
    r = client.post(
        "/api/network/generators",
        json={"name": "gas@2030", "bus": "B1", "carrier": "gas"},
    )
    assert r.status_code in (200, 201), r.text
    doc = {
        **DOC,
        "sites": [{**SITE, "placements": {key: PLACE}}],
        "asset_footprints": {key: FOOT},
    }
    assert client.put(f"/api/projects/{name}/sites", json=doc).status_code == 200
    assert _bound(_sites(client, name), key)
    # The row a vintage expansion left behind (its transient mark is request-scoped).
    monkeypatch.setattr(
        PyPSAService,
        "get_transient_rows",
        classmethod(lambda cls, c: {"gas@2030"} if c == "Generator" else set()),
    )
    r = client.post("/api/network/vintage_bounds/_cleanup_orphans")
    assert r.status_code == 200 and "gas@2030" in r.text, r.text
    r = client.post(
        "/api/network/generators",
        json={"name": "gas@2030", "bus": "B1", "carrier": "gas"},
    )
    assert r.status_code in (200, 201), r.text
    after = _sites(client, name)
    assert _absent(after, key) and after["unbound_keys"] == [key]


def test_a_put_a_rename_and_a_delete_take_the_network_lock_before_the_scene_mutex(
    client, placed, monkeypatch
):
    """
    One lock order everywhere, network then scene: the delete and rename hooks
    take the scene mutex under the network lock, so a PUT /sites that took them
    the other way round could deadlock against them. Asserted on the order, not
    raced, so a regression fails instead of hanging the suite.
    """
    from services.pypsa_service import PyPSAService
    from services.site_scene import store as scene_store

    name, project = placed
    taken: list[bool] = []
    real = scene_store.project_lock

    def recording(project_dir):
        lock = real(project_dir)
        if project_dir.resolve() == project.resolve():
            taken.append(PyPSAService.get_lock()._is_owned())
        return lock

    # Every write that changes the bindings holds the scene mutex (the rename's included).
    binding_writes: list[bool] = []
    write = ss.write_sites

    def recording_write(pdir, doc):
        if doc.get("bindings") != ss.read_sites(pdir).get("bindings"):
            binding_writes.append(real(pdir)._is_owned())
        return write(pdir, doc)

    monkeypatch.setattr(scene_store, "project_lock", recording)
    monkeypatch.setattr(ss, "write_sites", recording_write)
    assert client.put(f"/api/projects/{name}/sites", json=DOC).status_code == 200
    r = client.put("/api/network/generators/gas", json={"name": "gas2", "bus": "B1"})
    assert r.status_code == 200, r.text
    assert client.delete("/api/network/generators/gas2").status_code in (200, 204)
    assert len(taken) >= 3 and all(taken), taken
    assert len(binding_writes) >= 1 and all(binding_writes), binding_writes


def test_a_binding_never_saved_is_lost_not_re_attached_by_name(client, placed):
    name, _project = placed  # the PUT minted the uid; the network was never saved
    assert client.get(f"/api/projects/{name}").status_code == 200
    doc = _sites(client, name)
    assert _absent(doc) and doc["unbound_keys"] == [KEY]
    stored = ss.read_sites(_project)  # kept, for an explicit re-bind (SC-02)
    assert KEY in stored["sites"][0]["placements"] and KEY in stored["bindings"]


def test_a_saved_delete_and_recreate_stays_unbound_after_reload(client, placed):
    name, _project = placed
    _delete_and_recreate(client)
    _save(client, name)
    assert client.get(f"/api/projects/{name}").status_code == 200
    assert _absent(_sites(client, name))


def test_a_key_naming_no_component_is_never_taken_by_a_later_one(client, placed):
    name, _project = placed
    doc = {
        **DOC,
        "sites": [
            {**SITE, "placements": {**SITE["placements"], "Generator:later": PLACE}}
        ],
    }
    assert client.put(f"/api/projects/{name}/sites", json=doc).status_code == 200
    r = client.post(
        "/api/network/generators", json={"name": "later", "bus": "B1", "carrier": "gas"}
    )
    assert r.status_code in (200, 201), r.text
    doc = _sites(client, name)
    assert "Generator:later" not in doc["sites"][0]["placements"] and doc[
        "unbound_keys"
    ] == ["Generator:later"]


def test_a_scene_site_whose_delete_hook_failed_flags_the_same_name_recreation(
    client, placed, monkeypatch
):
    from services.site_scene import store

    name, project = placed
    digest = store.legacy_site_digest(ss.read_sites(project), "campus")
    assert (
        client.post(
            f"/api/projects/{name}/sites/campus/scene/adopt",
            json={"expected_digest": digest},
        ).status_code
        == 200
    )

    def boom(*_a, **_k):
        raise OSError("disk full")

    monkeypatch.setattr(store, "_commit", boom)
    _delete_and_recreate(client)
    monkeypatch.undo()
    scene = client.get(f"/api/projects/{name}/sites/campus/scene").json()
    assert (
        KEY in scene["site"]["placements"]
    )  # the scene write failed, so the old key is still there ...
    assert scene["unbound_keys"] == [KEY]  # ... and is never taken for the new "gas"


def test_a_scene_entry_left_by_a_failed_rename_keeps_its_binding_through_a_put(
    client, placed, monkeypatch
):
    from services.site_scene import store

    name, project = placed
    digest = store.legacy_site_digest(ss.read_sites(project), "campus")
    assert (
        client.post(
            f"/api/projects/{name}/sites/campus/scene/adopt",
            json={"expected_digest": digest},
        ).status_code
        == 200
    )

    def boom(*_a, **_k):
        raise OSError("disk full")

    old = ss.read_sites(project)["bindings"][KEY]
    monkeypatch.setattr(store, "_commit", boom)
    assert (
        client.put(
            "/api/network/generators/gas", json={"name": "gas2", "bus": "B1"}
        ).status_code
        == 200
    )
    monkeypatch.undo()
    r = client.post(
        "/api/network/generators", json={"name": "gas", "bus": "B1", "carrier": "gas"}
    )
    assert r.status_code in (200, 201), r.text
    doc = _sites(client, name)
    assert doc["bindings"][KEY] == old  # still the renamed instance, not the new "gas"
    assert KEY in doc["unbound_keys"]
    assert client.put(f"/api/projects/{name}/sites", json=doc).status_code == 200
    scene = client.get(f"/api/projects/{name}/sites/campus/scene").json()
    assert KEY in scene["unbound_keys"]  # the new "gas" never takes the old entry


# ── what else touches n.meta (GK B plan conditions 2 and 3) ─────────────────


def _small():
    import pypsa

    n = pypsa.Network()
    n.set_snapshots(range(2))
    n.add("Bus", "B1")
    n.add("Generator", "gas", bus="B1", p_nom=10, marginal_cost=1)
    n.add("Load", "L1", bus="B1", p_set=5)
    return n


def test_identity_never_changes_the_input_fingerprint():
    from types import SimpleNamespace

    from services import component_identity as ci
    from services import workflow_tools as wt
    from services.solver_service import SolverConfig

    ctx = SimpleNamespace(
        network=_small(), solver_state={"solver_config": SolverConfig()}, user_ts={}
    )
    before = [
        wt._network_input_fingerprint(ctx),
        wt._network_input_fingerprint(ctx, exact=True),
    ]
    ci.uid_for(ctx.network, "Generator", "gas")
    ci.uid_for(ctx.network, "Bus", "B1")
    ci.rename(ctx.network, "Generator", "gas", "gas2")  # the meta side of a rename
    ci.drop(ctx.network, "Bus", "B1")  # the meta side of a delete
    assert [
        wt._network_input_fingerprint(ctx),
        wt._network_input_fingerprint(ctx, exact=True),
    ] == before


def test_identity_survives_the_meta_writers_a_solve_and_a_reload(tmp_path):
    import pypsa

    from services import component_identity as ci
    from services import vintage_service
    from services.asset_schema import provenance

    n = _small()
    uid = ci.uid_for(n, "Generator", "gas")
    provenance.record(n, "Generator", "gas", "p_nom", status="customised")
    vintage_service.set_bounds_for_asset(
        n, "Generator", "gas", {2030: {"p_nom_min": 0.0, "p_nom_max": 20.0}}
    )
    n.optimize(solver_name="highs")
    n.export_to_netcdf(str(tmp_path / "n.nc"))
    m = pypsa.Network(str(tmp_path / "n.nc"))
    assert ci.name_of(m, "Generator", uid) == "gas"


def test_clustering_unbinds_every_former_placement(install_network):
    from routers.clustering import ClusterRequest, apply_clustering
    from services import component_identity as ci
    from services import site_bindings
    from services.pypsa_service import PyPSAService
    from tests.test_clustering_meta_carry import _two_zone_network

    live = install_network(_two_zone_network())
    bindings = {
        "Generator:G0": ci.uid_for(live, "Generator", "G0"),
        "Bus:B0": ci.uid_for(live, "Bus", "B0"),
    }
    apply_clustering(ClusterRequest(mode="region"))
    clustered = PyPSAService.get_network()
    assert "G0" in clustered.generators.index  # the name survives clustering ...
    doc = {
        "version": 1,
        "bindings": bindings,
        "sites": [{**SITE, "placements": {"Generator:G0": PLACE, "Bus:B0": PLACE}}],
    }
    view = site_bindings.project_view(doc, clustered, set(), set())
    assert view["sites"][0]["placements"] == {}  # ... the instance does not
    assert view["unbound_keys"] == ["Bus:B0", "Generator:G0"]
