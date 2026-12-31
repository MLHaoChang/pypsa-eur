# SPDX-License-Identifier: MIT
"""Exercise Library read endpoints and the real app access checks."""

from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import UUID, uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
import pypsa

from db.models import Project
from db.session import get_db
from deps import require_user
from routers import library_shelves
from services import project_registry
from services.library import shelves, project_fit
from tests import test_viewer_role_gate as gate

as_user = gate.as_user


@pytest.fixture
def scenario(_auth_db, seeded_identity, second_identity, monkeypatch, tmp_path):
    _, sessions = _auth_db
    orgs = [
        UUID(str(identity["org_id"])) for identity in (seeded_identity, second_identity)
    ]
    users = [
        UUID(str(identity["user_id"]))
        for identity in (seeded_identity, second_identity)
    ]
    project_ids = [uuid4(), uuid4()]
    now = datetime.now(UTC)
    with sessions() as db:
        for idx, pid in enumerate(project_ids):
            db.add(
                Project(
                    id=pid,
                    org_id=orgs[idx],
                    name=f"Example {idx}",
                    created_by=users[idx],
                    storage_path=f"site-{idx}",
                    created_at=now,
                    updated_at=now,
                )
            )
        db.commit()

    def project_dir(row):
        return tmp_path / row.storage_path

    monkeypatch.setattr(project_registry, "project_dir", project_dir)
    for idx in range(2):
        target = tmp_path / f"site-{idx}"
        target.mkdir()
        net = pypsa.Network()
        net.add("Bus", "Example grid", v_nom=33.0, carrier="AC")
        net.export_to_netcdf(target / "network.nc")

    def db_dependency():
        with sessions() as db:
            yield db

    def app_for(uid):
        app = FastAPI()
        app.include_router(library_shelves.router, prefix="/api/library/shelves")
        app.dependency_overrides[get_db] = db_dependency
        app.dependency_overrides[require_user] = lambda: SimpleNamespace(
            id=uid, is_super_admin=False
        )
        return TestClient(app)

    entries = [
        [
            shelves.Entry(
                f"item:example:{idx}:{seq}",
                "equipment",
                "Transformer",
                f"Example transformer {idx}-{seq:02}",
                voltages_kv=(33,),
                figures=(shelves.Figure("Example figure", float("nan")),),
            )
            for seq in range(52)
        ]
        for idx in range(2)
    ]
    entries[0][-1] = shelves.Entry(
        "item:example:0:51",
        "equipment",
        "Transformer",
        "Example unreadable",
        mark="missing",
        unreadable=True,
    )
    load_calls = []

    def load(_db, org_id):
        load_calls.append(org_id)
        return entries[orgs.index(org_id)]

    monkeypatch.setattr(shelves, "load", load)
    monkeypatch.setattr(library_shelves, "monotonic", lambda: 100)
    library_shelves._CACHE.clear()
    yield app_for(users[0]), app_for(users[1]), orgs, project_ids, load_calls, tmp_path
    library_shelves._CACHE.clear()


def test_shelves_search_and_fit_share_scope_and_pagination(scenario):
    first, second, orgs, project_ids, load_calls, tmp_path = scenario
    url = "/api/library/shelves"
    initial_bytes = (tmp_path / "site-0/network.nc").read_bytes()
    payload = first.get(url, params={"org_id": str(orgs[1])}).json()
    assert payload["total"] == 52 and payload["left_out"] == 2
    assert len(payload["entries"]) == 50 and payload["unreadable"] == 1
    assert payload["counts"]["equipment"]["total"] == 52
    assert payload["entries"][0]["figures"][0]["value"] is None
    entry = payload["entries"][0]
    assert ":0:" in entry["id"]
    assert second.get(url).json()["entries"][0]["id"].startswith("item:example:1:")
    assert (
        first.get(url + "/search", params={"q": entry["name"]}).json()["hits"][0][
            "entry"
        ]
        == entry
    )
    search = first.get(url + "/search", params={"q": "Transformer"}).json()
    assert (search["total"], search["left_out"], len(search["hits"])) == (52, 2, 50)
    assert all(":0:" in hit["entry"]["id"] for hit in search["hits"])
    other_search = second.get(url + "/search", params={"q": "Transformer"}).json()
    assert (other_search["total"], other_search["left_out"]) == (52, 2)
    assert all(":1:" in hit["entry"]["id"] for hit in other_search["hits"])
    assert first.get(url + "/search").json() == {
        "hits": [],
        "total": 0,
        "left_out": 0,
    }
    assert first.get(url + "/search", params={"q": "x" * 201}).status_code == 422

    tail = first.get(url, params={"page": 2}).json()
    first_fit = first.get(url + f"/fit/{project_ids[0]}").json()
    assert (first_fit["total"], first_fit["left_out"], len(first_fit["names"])) == (
        52,
        2,
        50,
    )
    fit = first.get(url + f"/fit/{project_ids[0]}", params={"page": 2}).json()
    assert set(fit["fits"]) == {entry["id"] for entry in tail["entries"]}
    assert set(fit["fits"].values()) == {"yes", "unknown"}
    assert fit["why"]
    assert (fit["total"], fit["left_out"]) == (52, 0)
    assert fit["names"] == {row["id"]: row["name"] for row in tail["entries"]}
    other_fit = second.get(url + f"/fit/{project_ids[1]}", params={"page": 2}).json()
    assert (other_fit["total"], other_fit["left_out"]) == (52, 0)
    assert all(":1:" in identifier for identifier in other_fit["names"])
    assert load_calls == [orgs[0], orgs[1]]
    assert (tmp_path / "site-0/network.nc").read_bytes() == initial_bytes


@pytest.mark.parametrize(
    ("known_voltage", "expected"), [(None, "unknown"), (110, "unknown"), (33, "yes")]
)
def test_fit_considers_unrated_buses_without_inventing_a_voltage(
    scenario, known_voltage, expected
):
    first, _, _, project_ids, _, tmp_path = scenario
    net = pypsa.Network()
    net.add("Bus", "Unrated map bus", carrier="AC")
    assert net.buses.loc["Unrated map bus", "v_nom"] == 1.0
    if known_voltage is not None:
        net.add("Bus", "Rated bus", carrier="DC", v_nom=known_voltage)
    net.export_to_netcdf(tmp_path / "site-0" / "network.nc")

    response = first.get(f"/api/library/shelves/fit/{project_ids[0]}")
    assert response.status_code == 200
    assert set(response.json()["fits"].values()) == {expected}


def test_fit_authorizes_before_read_and_does_not_identify_rejected_projects(
    scenario, monkeypatch
):
    first, _, _, project_ids, load_calls, _ = scenario

    def not_reached(_network):
        pytest.fail("A rejected request must not read the network")

    monkeypatch.setattr(project_fit, "of_network", not_reached)
    url = "/api/library/shelves/fit/"
    responses = [
        first.get(url + str(key)) for key in (project_ids[1], uuid4(), "x" * 250)
    ]
    assert [response.status_code for response in responses] == [404, 404, 404]
    assert len({response.content for response in responses}) == 1
    assert not load_calls


def test_missing_campus_assets_have_an_explicit_error(scenario, monkeypatch):
    first, *_ = scenario

    def unavailable(*_args, **_kwargs):
        raise RuntimeError("Campus asset types are unavailable in this build")

    monkeypatch.setattr(shelves, "load", unavailable)
    response = first.get("/api/library/shelves")
    assert response.status_code == 503
    assert "Campus asset types" in response.json()["detail"]


def test_invalid_source_metadata_does_not_stop_other_search_results(monkeypatch):
    key = uuid4()
    broken = shelves.Entry(
        "broken", "equipment", "Transformer", "Example broken", source=13
    )
    working = shelves.Entry("working", "equipment", "Transformer", "Example working")
    monkeypatch.setattr(shelves, "load", lambda _db, _org: [broken, working])
    try:
        entries = library_shelves._entries(None, key)
        hits = shelves.search(entries, "Example working")
        assert [hit.entry.id for hit in hits] == ["working"]
        assert entries[0].unreadable
        assert entries[0].mark == "missing"
    finally:
        library_shelves._CACHE.pop(key, None)


def test_read_exception_returns_same_safe_503(scenario, monkeypatch):
    first, _, _, project_ids, *_ = scenario

    def failed_read(_path):
        raise KeyError("Synthetic reader failure")

    monkeypatch.setattr(pypsa, "Network", failed_read)
    response = first.get(f"/api/library/shelves/fit/{project_ids[0]}")
    assert response.status_code == 503, response.text
    assert response.json() == {"detail": "The project voltages could not be read."}


def test_project_voltage_cache_uses_file_identity_and_expires(scenario, monkeypatch):
    import os

    first, _, _, project_ids, _, tmp_path = scenario
    clock = [100]
    monkeypatch.setattr(library_shelves, "monotonic", lambda: clock[0])
    reads = []
    summarise = project_fit.of_network

    def measured(network):
        reads.append(None)
        return summarise(network)

    monkeypatch.setattr(project_fit, "of_network", measured)
    url = f"/api/library/shelves/fit/{project_ids[0]}"
    assert set(first.get(url).json()["fits"].values()) == {"yes"}
    assert first.get(url, params={"page": 2}).status_code == 200
    assert len(reads) == 1

    path = tmp_path / "site-0/network.nc"
    stamp = path.stat()
    net = pypsa.Network()
    net.add("Bus", "Replacement", carrier="AC", v_nom=110)
    net.export_to_netcdf(path)
    os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns + 1_000_000_000))
    assert set(first.get(url).json()["fits"].values()) == {"no"}
    assert len(reads) == 2

    clock[0] += 60
    assert first.get(url).status_code == 200
    assert len(reads) == 3


def test_mounted_fit_routes_use_real_access_before_read(
    scenario, client, other_org_client, as_user, _auth_db, seeded_identity, monkeypatch
):
    _, _, _, project_ids, _, _ = scenario
    _, sessions = _auth_db
    org = seeded_identity["org_id"]
    viewer = gate._member(sessions, org)
    editor = gate._member(sessions, org)
    hidden = gate._member(sessions, org)
    for user, role in ((viewer, "viewer"), (editor, "editor")):
        gate._grant(sessions, project_ids[0], user, role, by=seeded_identity["user_id"])

    project_reads = []
    read = library_shelves._project_voltages

    def measured(project):
        project_reads.append(project.registry_key)
        return read(project)

    monkeypatch.setattr(library_shelves, "_project_voltages", measured)
    url = "/api/library/shelves/fit/"
    for authorised in (client, as_user(viewer), as_user(editor)):
        response = authorised.get(url + str(project_ids[0]))
        assert response.status_code == 200, response.text
        assert set(response.json()["fits"].values()) == {"yes"}

    refused = [
        as_user(hidden).get(url + str(project_ids[0])),
        other_org_client.get(url + str(project_ids[0])),
        client.get(url + str(uuid4())),
    ]
    for response in refused:
        assert response.status_code == 404
        assert response.json() == {"detail": "Project not found."}
    assert len(project_reads) == 3


def test_mounted_shelf_filter_pages_matches_and_preserves_global_counts(
    client, monkeypatch
):
    from collections import OrderedDict

    entries = [
        shelves.Entry(f"{shelf}:{index}", shelf, "Example", f"{shelf} {index}")
        for index in range(55)
        for shelf in ("equipment", "prices")
    ]
    entries.append(
        shelves.Entry(
            "rules:unreadable", "rules", "Example", "Unreadable", unreadable=True
        )
    )
    monkeypatch.setattr(shelves, "load", lambda _db, _org: entries)
    monkeypatch.setattr(library_shelves, "_CACHE", OrderedDict())
    url = "/api/library/shelves"

    all_entries = client.get(url)
    assert all_entries.status_code == 200, all_entries.text
    full = all_entries.json()
    assert (full["total"], full["left_out"], len(full["entries"])) == (111, 61, 50)
    assert [entry["shelf"] for entry in full["entries"][:2]] == ["equipment", "prices"]

    for shelf in ("equipment", "prices"):
        first = client.get(url, params={"shelf": shelf})
        second = client.get(url, params={"shelf": shelf, "page": 2})
        assert first.status_code == second.status_code == 200
        page_one, page_two = first.json(), second.json()
        assert (page_one["page"], page_one["total"], page_one["left_out"]) == (1, 55, 5)
        assert (page_two["page"], page_two["total"], page_two["left_out"]) == (2, 55, 0)
        assert (len(page_one["entries"]), len(page_two["entries"])) == (50, 5)
        assert [entry["id"] for entry in page_one["entries"] + page_two["entries"]] == [
            f"{shelf}:{index}" for index in range(55)
        ]
        assert page_one["counts"] == page_two["counts"] == full["counts"]
        assert (
            page_one["unreadable"] == page_two["unreadable"] == full["unreadable"] == 1
        )

    assert client.get(url, params={"shelf": "unknown"}).status_code == 422


def test_mounted_years_matches_native_catalogue(client):
    import json

    from services.library.reference_catalogue import list_references
    from services.library.years import over_years

    ref = list_references()[0]
    reference_id = (
        f"reference:{ref.reference_id}:{ref.technology}:{ref.projection_year}"
    )
    for entry_id in ("pack:onwind", reference_id):
        response = client.get(f"/api/library/shelves/{entry_id}/years")
        assert response.status_code == 200
        expected = over_years(entry_id)
        assert expected["series"]
        assert response.json() == json.loads(json.dumps(expected, allow_nan=False))


def test_mounted_years_checks_organization_and_refuses_unknown_ids(
    client, other_org_client, monkeypatch, seeded_identity
):
    from collections import OrderedDict

    from fastapi.testclient import TestClient

    from main import app

    private = shelves.Entry("series:ordinary", "series", "Series", "Ordinary series")
    monkeypatch.setattr(library_shelves, "_CACHE", OrderedDict())
    monkeypatch.setattr(
        shelves,
        "load",
        lambda _db, org: [private] if org == seeded_identity["org_id"] else [],
    )
    url = "/api/library/shelves/series:ordinary/years"
    assert TestClient(app).get(url).status_code == 401
    response = client.get(url)
    assert response.status_code == 200
    assert response.json() == {"entry_id": private.id, "series": [], "left_out": []}
    denied = other_org_client.get(url)
    assert denied.status_code == 404
    assert denied.json() == {"detail": "Library entry not found."}
    for identifier in ("outlook:onwind", "not%2Fhere", "x" * 10000):
        response = client.get(f"/api/library/shelves/{identifier}/years")
        assert response.status_code == 404
        assert identifier not in response.text
