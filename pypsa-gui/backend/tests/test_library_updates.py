"""SCU 05 L3: a pinned Library item with a later version is listed with what changed
(read-only); the project's pin, copy and values stay as they are."""

from __future__ import annotations

from services.library.updates import diff_payloads

PPA = {"type": "ppa", "id": "ppa1", "kind": "pay_as_produced", "price": 60.0,
       "tenor_years": 15, "seller": "Solar BV", "buyer": "site", "asset_ids": ["pv"],
       "pricing": "fixed"}


def test_diff_lists_changed_added_and_removed_keys_but_not_the_projects_own():
    old = {"id": "a", "library_ref": {"v": 1}, "price": 60.0, "tenor_years": 15, "gone": 1}
    new = {"id": "b", "price": 65.0, "tenor_years": 15, "added": "x"}
    assert diff_payloads(old, new) == [
        {"key": "added", "old": None, "new": "x", "present_old": False, "present_new": True},
        {"key": "gone", "old": 1, "new": None, "present_old": True, "present_new": False},
        {"key": "price", "old": 60.0, "new": 65.0, "present_old": True, "present_new": True},
    ]
    assert diff_payloads({"price": 1}, {"price": 1}) == []


def _pin(client, session_ctx, name, contract):
    ctx = session_ctx(client)
    ctx.solver_state["solver_config"].commercial = {"import_tariff_id": "t1",
                                                    "contracts": [contract]}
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
    # An edit that changes no field is not a change: nothing to offer.
    same = client.put("/api/library/items/contract/my-ppa", json={"payload": PPA}).json()
    assert client.get("/api/simulation/commercial/library_updates").json() == []
    v3 = client.put("/api/library/items/contract/my-ppa",
                    json={"payload": {**PPA, "price": 65.0}}).json()
    out = client.get("/api/simulation/commercial/library_updates").json()
    assert len(out) == 1
    e = out[0]
    assert (e["slot"], e["contract_id"]) == ("contract", "ppa_lib1")
    assert e["pinned"]["version"] == 1 and e["latest"] == {**v3}
    assert [(c["key"], c["old"], c["new"]) for c in e["changes"]] == [("price", 60.0, 65.0)]
    cfg = session_ctx(client).solver_state["solver_config"]
    pin = cfg.commercial["contracts"][0]["library_ref"]
    assert (pin["version"], pin["hash"]) == (1, ref["hash"])
    assert same["version"] >= 1


def test_a_common_item_and_an_unpinned_project_list_nothing(client, api_project):
    api_project("scu05none")
    assert client.get("/api/simulation/commercial/library_updates").json() == []
