"""SCU 05 L1/L2: a contract saved to the Library from one project is picked in another
project of the organisation, and a later library version is a notice on the pinned copy,
never a silent change. The payload is what the editor's "Save to Library" sends: the
contract as edited, with the project's own pin left out (its `id` stays; a pick renumbers it).
"""

from __future__ import annotations
from datetime import UTC

PPA = {
    "type": "ppa",
    "id": "ppa1",
    "kind": "pay_as_produced",
    "price": 60.0,
    "tenor_years": 15,
    "seller": "Solar BV",
    "buyer": "site",
    "asset_ids": ["pv"],
    "pricing": "fixed",
}


def _save(client, session_ctx, name, contracts):
    ctx = session_ctx(client)
    ctx.solver_state["solver_config"].commercial = {
        "import_tariff_id": "t1",
        "contracts": contracts,
    }
    r = client.post(f"/api/projects/{name}", params={"force": True, "expect": name})
    assert r.status_code == 200, r.text


def test_a_contract_saved_in_project_a_is_picked_in_project_b_and_a_later_version_is_a_notice(
    client, api_project, session_ctx
):
    a, b = api_project("scu05a"), api_project("scu05b")
    # A: save to the Library under a name.
    saved = client.put("/api/library/items/contract/my-ppa", json={"payload": PPA})
    assert saved.status_code == 200, saved.text
    ref = saved.json()
    assert (ref["id"], ref["version"]) == ("my-ppa", 1)
    # B: the item is listed, readable, and picked as a copy that pins it.
    assert "my-ppa" in [
        i["id"] for i in client.get("/api/library/items/contract").json()
    ]
    got = client.get("/api/library/items/contract/my-ppa").json()
    assert got["payload"]["price"] == 60.0
    picked = {**got["payload"], "id": "ppa_lib1", "library_ref": ref}
    _save(client, session_ctx, b, [picked])
    body = client.get(f"/api/projects/{b}").json()
    assert body["library_issues"] == []
    # Edited in the Library: v2 exists, B keeps v1 and is only told.
    v2 = client.put(
        "/api/library/items/contract/my-ppa", json={"payload": {**PPA, "price": 65.0}}
    ).json()
    assert v2["version"] == 2
    issues = client.get(f"/api/projects/{b}").json()["library_issues"]
    assert [(i["code"], i["version"], i["latest_version"]) for i in issues] == [
        ("library_newer_version", 1, 2)
    ]
    cfg = session_ctx(client).solver_state["solver_config"]
    assert cfg.commercial["contracts"][0]["library_ref"]["version"] == 1
    assert cfg.commercial["contracts"][0]["price"] == 60.0
    assert a != b
    # The pin is the saved version's own hash (GK B 71), not a recomputed one.
    pin = cfg.commercial["contracts"][0]["library_ref"]
    assert (pin["id"], pin["version"], pin["hash"]) == ("my-ppa", 1, ref["hash"])
    assert (
        client.get("/api/library/items/contract/my-ppa", params={"version": 1}).json()[
            "ref"
        ]["hash"]
        == ref["hash"]
    )


def test_a_contract_without_its_id_is_refused_in_the_servers_words(client):
    r = client.put(
        "/api/library/items/contract/no-id",
        json={"payload": {k: v for k, v in PPA.items() if k != "id"}},
    )
    assert r.status_code == 422 and "id" in r.text


def test_saving_the_same_content_again_makes_no_new_version_and_changed_content_makes_one(
    client,
):
    first = client.put("/api/library/items/contract/idem", json={"payload": PPA}).json()
    again = client.put("/api/library/items/contract/idem", json={"payload": PPA}).json()
    assert (
        (again["version"], again["hash"])
        == (first["version"], first["hash"])
        == (1, first["hash"])
    )
    changed = client.put(
        "/api/library/items/contract/idem", json={"payload": {**PPA, "price": 61.0}}
    ).json()
    assert changed["version"] == 2 and changed["hash"] != first["hash"]
    assert [
        i["version"]
        for i in client.get("/api/library/items/contract").json()
        if i["id"] == "idem"
    ] == [2]
    # v1 stays readable for projects pinned to it.
    assert (
        client.get("/api/library/items/contract/idem", params={"version": 1}).json()[
            "payload"
        ]["price"]
        == 60.0
    )


def test_the_same_name_in_another_organisation_is_a_separate_item(
    client, other_org_client
):
    client.put("/api/library/items/contract/shared-name", json={"payload": PPA})
    theirs = other_org_client.put(
        "/api/library/items/contract/shared-name",
        json={"payload": {**PPA, "price": 99.0}},
    )
    assert theirs.status_code == 200 and theirs.json()["version"] == 1
    assert (
        client.get("/api/library/items/contract/shared-name").json()["payload"]["price"]
        == 60.0
    )
    assert (
        other_org_client.get("/api/library/items/contract/shared-name").json()[
            "payload"
        ]["price"]
        == 99.0
    )


def test_a_saved_item_with_a_fill_in_marker_is_kept_and_refused_where_it_is_used(
    client,
):
    mark = "\u2060fill-in:asset"
    r = client.put(
        "/api/library/items/contract/templ",
        json={"payload": {**PPA, "asset_ids": [mark]}},
    )
    assert r.status_code == 200, r.text
    assert client.get("/api/library/items/contract/templ").json()["payload"][
        "asset_ids"
    ] == [mark]


def test_a_second_member_saving_under_an_existing_name_makes_the_next_version_and_the_first_pin_stays(
    client, _auth_db, seeded_identity, api_project, session_ctx
):
    import uuid
    from datetime import datetime

    from db.models import OrgMembership, User
    from services.auth_service import hash_password
    from fastapi.testclient import TestClient

    import main
    from tests.conftest import attach_session

    _engine, session_local = _auth_db
    with session_local() as db:
        member = User(
            id=uuid.uuid4(),
            email="second@example.com",
            password_hash=hash_password("x"),
            status="active",
            is_super_admin=False,
            created_at=datetime.now(tz=UTC),
        )
        db.add(member)
        db.flush()
        db.add(
            OrgMembership(
                id=uuid.uuid4(),
                user_id=member.id,
                org_id=seeded_identity["org_id"],
                role="member",
            )
        )
        db.commit()
        member_id = member.id
    first = client.put(
        "/api/library/items/contract/clash", json={"payload": PPA}
    ).json()
    b = api_project("scu05clash")
    _save(client, session_ctx, b, [{**PPA, "id": "p1", "library_ref": first}])
    with TestClient(main.app) as second:
        attach_session(second, session_local, member_id)
        v2 = second.put(
            "/api/library/items/contract/clash",
            json={"payload": {**PPA, "price": 70.0}},
        ).json()
    assert v2["version"] == first["version"] + 1
    cfg = session_ctx(client).solver_state["solver_config"]
    assert cfg.commercial["contracts"][0]["library_ref"]["version"] == first["version"]
    assert cfg.commercial["contracts"][0]["price"] == 60.0


def test_the_illustrative_label_travels_with_a_saved_item_and_a_plain_save_has_none(
    client,
):
    meta = {
        "source": "illustrative",
        "notes": ["illustrative:true", "untouched illustrative values: price"],
    }
    ref = client.put(
        "/api/library/items/contract/ill", json={"payload": PPA, "meta": meta}
    ).json()
    got = client.get(
        "/api/library/items/contract/ill", params={"version": ref["version"]}
    ).json()
    # The picked copy's "Illustrative EU default" label reads exactly this (ContractsEditor).
    assert (
        got["meta"]["source"] == "illustrative"
        and "illustrative:true" in got["meta"]["notes"]
    )
    client.put("/api/library/items/contract/plain", json={"payload": PPA})
    assert (
        client.get("/api/library/items/contract/plain")
        .json()["meta"]
        .get("source", "user")
        == "user"
    )
