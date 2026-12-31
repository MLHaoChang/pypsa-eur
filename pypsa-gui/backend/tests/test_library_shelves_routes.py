# SPDX-License-Identifier: MIT
"""Exercise the Library read endpoints on a small app with native access checks."""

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
    assert first.get(url + "/search").json() == {"hits": []}
    assert first.get(url + "/search", params={"q": "x" * 201}).status_code == 422

    tail = first.get(url, params={"page": 2}).json()
    fit = first.get(url + f"/fit/{project_ids[0]}", params={"page": 2}).json()
    assert set(fit["fits"]) == {entry["id"] for entry in tail["entries"]}
    assert set(fit["fits"].values()) == {"yes", "unknown"}
    assert fit["why"]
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
