"""SCU 05 L3: a pinned Library item with a later version is listed with what changed
(read-only); the project's pin, copy and values stay as they are."""

from __future__ import annotations

from services.library.updates import diff_payloads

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


def test_diff_lists_changed_added_and_removed_keys_but_not_the_projects_own():
    old = {
        "id": "a",
        "library_ref": {"v": 1},
        "price": 60.0,
        "tenor_years": 15,
        "gone": 1,
    }
    new = {"id": "b", "price": 65.0, "tenor_years": 15, "added": "x"}
    assert diff_payloads(old, new) == [
        {
            "key": "added",
            "old": None,
            "new": "x",
            "present_old": False,
            "present_new": True,
        },
        {
            "key": "gone",
            "old": 1,
            "new": None,
            "present_old": True,
            "present_new": False,
        },
        {
            "key": "price",
            "old": 60.0,
            "new": 65.0,
            "present_old": True,
            "present_new": True,
        },
    ]
    assert diff_payloads({"price": 1}, {"price": 1}) == []


def _pin(client, session_ctx, name, contract):
    ctx = session_ctx(client)
    ctx.solver_state["solver_config"].commercial = {
        "import_tariff_id": "t1",
        "contracts": [contract],
    }
    r = client.post(f"/api/projects/{name}", params={"force": True, "expect": name})
    assert r.status_code == 200, r.text


def test_a_later_library_version_is_listed_with_its_changes_and_moves_nothing(
    client, api_project, session_ctx
):
    b = api_project("scu05upd")
    ref = client.put("/api/library/items/contract/my-ppa", json={"payload": PPA}).json()
    got = client.get("/api/library/items/contract/my-ppa").json()["payload"]
    _pin(client, session_ctx, b, {**got, "id": "ppa_lib1", "library_ref": ref})
    assert client.get("/api/simulation/commercial/library_updates").json() == []
    # A later version that differs only in the project-owned `id` changes no field: nothing to offer.
    same = client.put(
        "/api/library/items/contract/my-ppa", json={"payload": {**PPA, "id": "ppa9"}}
    ).json()
    assert same["version"] == 2
    assert client.get("/api/simulation/commercial/library_updates").json() == []
    v3 = client.put(
        "/api/library/items/contract/my-ppa", json={"payload": {**PPA, "price": 65.0}}
    ).json()
    out = client.get("/api/simulation/commercial/library_updates").json()
    assert len(out) == 1
    e = out[0]
    assert (e["slot"], e["contract_id"]) == ("contract", "ppa_lib1")
    assert e["pinned"]["version"] == 1 and e["latest"] == {**v3}
    assert [(c["key"], c["old"], c["new"]) for c in e["changes"]] == [
        ("price", 60.0, 65.0)
    ]
    cfg = session_ctx(client).solver_state["solver_config"]
    pin = cfg.commercial["contracts"][0]["library_ref"]
    assert (pin["version"], pin["hash"]) == (1, ref["hash"])


def test_a_common_item_and_an_unpinned_project_list_nothing(client, api_project):
    api_project("scu05none")
    assert client.get("/api/simulation/commercial/library_updates").json() == []


TARIFF = {
    "id": "nl-tou",
    "name": "NL TOU",
    "jurisdiction": "NL",
    "valid_from": "2030-01-01",
    "items": [
        {
            "id": "energy",
            "kind": "energy",
            "unit": "per_kwh",
            "periods": [{"name": "day", "rate": 0.20}],
        }
    ],
}
AGREEMENT = {"kind": "firm", "import_cap_mw": 70.0, "available_from": "2030-01-01"}


def test_a_pinned_tariff_and_connection_agreement_each_list_their_changes(
    client, api_project, session_ctx
):
    b = api_project("scu05tc")
    t = client.put("/api/library/items/tariff/nl", json={"payload": TARIFF}).json()
    a = client.put(
        "/api/library/items/connection_agreement/firm", json={"payload": AGREEMENT}
    ).json()
    ctx = session_ctx(client)
    ctx.solver_state["solver_config"].commercial = {
        "import_tariff_ref": t,
        "connection": {**AGREEMENT, "library_ref": a},
    }
    assert (
        client.post(
            f"/api/projects/{b}", params={"force": True, "expect": b}
        ).status_code
        == 200
    )
    assert client.get("/api/simulation/commercial/library_updates").json() == []
    client.put(
        "/api/library/items/tariff/nl",
        json={"payload": {**TARIFF, "name": "NL TOU 2031"}},
    )
    client.put(
        "/api/library/items/connection_agreement/firm",
        json={"payload": {**AGREEMENT, "import_cap_mw": 80.0}},
    )
    out = {
        e["slot"]: e
        for e in client.get("/api/simulation/commercial/library_updates").json()
    }
    assert set(out) == {"tariff", "connection"}
    assert [(c["key"], c["old"], c["new"]) for c in out["tariff"]["changes"]] == [
        ("name", "NL TOU", "NL TOU 2031")
    ]
    assert out["tariff"]["contract_id"] is None
    assert [(c["key"], c["new"]) for c in out["connection"]["changes"]] == [
        ("import_cap_mw", 80.0)
    ]
    assert (
        out["connection"]["pinned"]["version"] == 1
        and out["connection"]["latest"]["version"] == 2
    )


def test_a_pin_the_library_cannot_read_is_left_out_not_an_error(
    client, api_project, session_ctx
):
    b = api_project("scu05gone")
    ref = client.put("/api/library/items/contract/gone", json={"payload": PPA}).json()
    ctx = session_ctx(client)
    ctx.solver_state["solver_config"].commercial = {
        "contracts": [
            {**PPA, "library_ref": {**ref, "hash": "0" * 64}},
            "not a contract",
            {"library_ref": "x"},
            PPA,
        ],
        "connection": AGREEMENT,
    }
    assert (
        client.post(
            f"/api/projects/{b}", params={"force": True, "expect": b}
        ).status_code
        == 200
    )
    client.put(
        "/api/library/items/contract/gone", json={"payload": {**PPA, "price": 70.0}}
    )
    assert client.get("/api/simulation/commercial/library_updates").json() == []
