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


def test_a_defaulted_field_the_user_never_touched_reads_as_the_pinned_value_not_as_kept(
    client, install_network, session_ctx
):
    """A Library payload leaves defaults out; the saved contract keeps them. The listed
    `old` is the pinned version's effective value, equal to what the project stores."""
    from tests.fixtures.investment_case.edge_15min import build_edge_15min

    install_network(build_edge_15min(), name="scu05def")
    ppa = {**PPA, "asset_ids": ["pv"]}
    ref = client.put("/api/library/items/contract/dflt", json={"payload": ppa}).json()
    got = client.get("/api/library/items/contract/dflt").json()["payload"]
    assert "indexation_pct_per_year" not in got  # left out of the Library payload
    r = client.put(
        "/api/simulation/solver_config",
        json={
            "commercial": {
                "poc_link": "import",
                "contracts": [{**got, "id": "ppa_lib1", "library_ref": ref}],
            }
        },
    )
    assert r.status_code == 200, r.text
    stored = (
        session_ctx(client).solver_state["solver_config"].commercial["contracts"][0]
    )
    assert "indexation_pct_per_year" in stored  # kept by the save
    client.put(
        "/api/library/items/contract/dflt",
        json={"payload": {**ppa, "indexation_pct_per_year": 2.0}},
    )
    (entry,) = client.get("/api/simulation/commercial/library_updates").json()
    (change,) = entry["changes"]
    assert change["key"] == "indexation_pct_per_year"
    assert change["old"] == stored["indexation_pct_per_year"]
    assert change["new"] == 2.0


def test_a_pin_newer_or_equal_to_the_librarys_latest_lists_nothing_and_the_copy_is_read(
    monkeypatch,
):
    from models.commercial import LibraryItemRef
    from services.library import items as I
    from services.library import updates as U

    ref = lambda v: LibraryItemRef(kind="contract", id="x", version=v, hash=str(v) * 64)  # noqa: E731
    seen = {}
    payloads = {
        1: {**PPA, "price": 1.0},
        2: {**PPA, "price": 2.0},
        3: {**PPA, "price": 3.0},
    }

    def fake_resolve(db, org, r, root=None, project_dir=None):
        seen[r.version] = project_dir
        return payloads[r.version]

    monkeypatch.setattr(I, "resolve", fake_resolve)
    for latest, pinned, listed in ((2, 3, False), (2, 2, False), (3, 2, True)):
        monkeypatch.setattr(I, "latest_ref", lambda db, org, k, n, v=latest: ref(v))
        out = U._one(None, None, ref(pinned).model_dump(mode="json"), "/proj")
        assert (out is not None) is listed, (latest, pinned)
    assert seen[2] == "/proj"  # the pinned payload is read through the project's copy
    assert seen[3] is None  # the latest only from the Library


def test_a_missing_latest_and_a_common_item_list_nothing_even_when_the_library_has_a_later_version(
    monkeypatch,
):
    from models.commercial import LibraryItemRef
    from services.library import common
    from services.library import items as I
    from services.library import updates as U

    kind, name = next(iter(common._items()))
    ref = lambda k, n, v: LibraryItemRef(kind=k, id=n, version=v, hash=str(v) * 64)  # noqa: E731
    monkeypatch.setattr(
        I, "resolve", lambda db, org, r, **k: {**PPA, "price": float(r.version)}
    )
    monkeypatch.setattr(I, "latest_ref", lambda *a: None)
    assert (
        U._one(None, None, ref("contract", "x", 1).model_dump(mode="json"), "/p")
        is None
    )
    monkeypatch.setattr(I, "latest_ref", lambda *a: ref(kind, name, 5))
    assert U._one(None, None, ref(kind, name, 1).model_dump(mode="json"), "/p") is None


def test_a_latest_version_that_changes_the_contract_type_is_listed_with_the_type_change(
    monkeypatch,
):
    from models.commercial import LibraryItemRef
    from services.library import items as I
    from services.library import updates as U

    ref = lambda v: LibraryItemRef(kind="contract", id="x", version=v, hash=str(v) * 64)  # noqa: E731
    cfd = {
        "type": "cfd",
        "id": "x",
        "strike": 70.0,
        "tenor_years": 10,
        "asset_ids": ["pv"],
        "counterparty": "gov",
        "reference": "monthly_capture",
    }
    monkeypatch.setattr(I, "latest_ref", lambda *a: ref(2))
    monkeypatch.setattr(
        I, "resolve", lambda db, org, r, **k: PPA if r.version == 1 else cfd
    )
    out = U._one(None, None, ref(1).model_dump(mode="json"), None)
    assert out is not None
    type_change = next(c for c in out["changes"] if c["key"] == "type")
    assert (type_change["old"], type_change["new"]) == ("ppa", "cfd")


def test_a_malformed_pin_and_an_unreadable_payload_are_left_out_and_logged(
    monkeypatch, caplog
):
    from models.commercial import LibraryItemRef
    from services.library import items as I
    from services.library import updates as U

    assert U._one(None, None, {"kind": "contract", "id": "x"}, None) is None
    ref = lambda v: LibraryItemRef(kind="contract", id="x", version=v, hash=str(v) * 64)  # noqa: E731
    monkeypatch.setattr(I, "latest_ref", lambda *a: ref(2))
    monkeypatch.setattr(
        I, "resolve", lambda *a, **k: (_ for _ in ()).throw(OSError("gone"))
    )
    with caplog.at_level("WARNING"):
        assert U._one(None, None, ref(1).model_dump(mode="json"), None) is None
    rec = [r for r in caplog.records if "left out" in r.getMessage()]
    assert rec and rec[0].exc_info
