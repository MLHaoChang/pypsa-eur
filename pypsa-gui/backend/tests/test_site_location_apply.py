# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""DC COH 06: confirming the one site location fills the unset bus coordinates."""

# ruff: noqa: F811 -- imported pytest fixtures
from __future__ import annotations

import pytest

from tests.conftest import build_network

pytestmark = pytest.mark.unlocated


def _confirm(client, name, lat=52.52, lng=13.4):
    rev = client.get(f"/api/projects/{name}/site-anchor").json()["revision"]
    return client.put(
        f"/api/projects/{name}/site-anchor",
        json={
            "anchor": {"lat": lat, "lng": lng, "source": "manual", "confirmed": True},
            "expected_revision": rev,
        },
    )


def _open(client, install_network, name="Loc"):
    net = build_network()
    for b in ("B2", "B3"):
        net.add("Bus", b)
    net.buses.loc["B1", ["x", "y"]] = [8.5, 47.1]  # the user placed this one
    install_network(net, name=name)
    r = client.post(f"/api/projects/{name}", params={"force": True, "rebind": True})
    assert r.status_code == 200, r.text
    r = client.get(f"/api/projects/{name}")  # open it: the network is resident
    assert r.status_code == 200, r.text
    return name


def _coords(client) -> dict:
    rows = client.get("/api/network/buses").json()
    return {b["name"]: (b["x"], b["y"]) for b in rows}


def test_confirming_the_anchor_places_only_the_unset_buses(
    client, install_network, tmp_projects_dir
):
    name = _open(client, install_network)
    assert _coords(client) == {"B1": (8.5, 47.1), "B2": (0.0, 0.0), "B3": (0.0, 0.0)}
    assert _confirm(client, name).status_code == 200
    assert _coords(client) == {
        "B1": (8.5, 47.1),
        "B2": (13.4, 52.52),
        "B3": (13.4, 52.52),
    }


def test_a_draft_anchor_places_nothing(client, install_network, tmp_projects_dir):
    name = _open(client, install_network)
    rev = client.get(f"/api/projects/{name}/site-anchor").json()["revision"]
    r = client.put(
        f"/api/projects/{name}/site-anchor",
        json={
            "anchor": {
                "lat": 52.52,
                "lng": 13.4,
                "source": "manual",
                "confirmed": False,
            },
            "expected_revision": rev,
        },
    )
    assert r.status_code == 200
    assert _coords(client)["B2"] == (0.0, 0.0)


def _blockers(client, name):
    body = client.get(f"/api/projects/{name}/flow").json()
    return [
        i
        for sec in body["sections"]
        for i in sec.get("items", [])
        if i["code"] == "site_location_missing"
    ]


def test_the_blocker_names_the_input_and_clears_with_the_buses_placed(
    client, install_network, tmp_projects_dir
):
    install_network(build_network(), name="Unloc")
    r = client.post("/api/projects/Unloc", params={"force": True, "rebind": True})
    assert r.status_code == 200, r.text
    assert client.get("/api/projects/Unloc").status_code == 200
    [item] = _blockers(client, "Unloc")
    assert item["target"]["field"] == "site_anchor"
    assert item["target"]["component"] is None
    assert _confirm(client, "Unloc").status_code == 200
    # Blocker and the Topology check ("Bus has no location") agree: both clear.
    assert _blockers(client, "Unloc") == []
    assert all(
        b["x"] == 13.4 and b["y"] == 52.52
        for b in client.get("/api/network/buses").json()
    )


# ── GK B (97) conditions C1–C8 ───────────────────────────────────────────────


def _put(client, name, *, lat=52.52, lng=13.4, confirmed=True):
    rev = client.get(f"/api/projects/{name}/site-anchor").json()["revision"]
    return client.put(
        f"/api/projects/{name}/site-anchor",
        json={
            "anchor": {
                "lat": lat,
                "lng": lng,
                "source": "manual",
                "confirmed": confirmed,
            },
            "expected_revision": rev,
        },
    )


def test_c1_another_resident_project_keeps_its_buses_and_the_response_says_so(
    client, install_network, tmp_projects_dir
):
    other = _open(client, install_network, "Other")
    resident = _open(client, install_network, "Resident")
    r = _put(client, other)
    assert r.status_code == 200, r.text
    assert r.json()["site_location"]["buses"] == "not_loaded"
    assert _coords(client) == {"B1": (8.5, 47.1), "B2": (0.0, 0.0), "B3": (0.0, 0.0)}
    assert resident == "Resident"


def test_c2_a_harness_hold_refuses_before_anything_is_written(
    client, install_network, tmp_projects_dir, monkeypatch
):
    from services import harness_locks

    name = _open(client, install_network)
    before = client.get(f"/api/projects/{name}/site-anchor").json()
    monkeypatch.setattr(harness_locks, "refuses", lambda _pid: True)
    r = _put(client, name)
    assert r.status_code == 409 and r.json()["detail"]["error_kind"] == "project_locked"
    monkeypatch.undo()
    assert client.get(f"/api/projects/{name}/site-anchor").json() == before
    assert _coords(client)["B2"] == (0.0, 0.0)


def test_c4_one_undo_restores_every_filled_bus_and_a_noop_pushes_no_step(
    client, install_network, tmp_projects_dir
):
    unset = {"B1": (8.5, 47.1), "B2": (0.0, 0.0), "B3": (0.0, 0.0)}
    name = _open(client, install_network)
    assert _put(client, name).status_code == 200
    assert client.post("/api/network/undo").status_code == 200
    assert _coords(client) == unset  # one undo restores every filled bus
    assert _put(client, name).status_code == 200  # fills again
    r = _put(client, name, lat=10.0, lng=20.0)  # every bus placed now: a no-op
    assert r.json()["site_location"]["buses"] == "unchanged"
    assert client.post("/api/network/undo").status_code == 200
    # Had the no-op pushed a step, this undo would have restored the filled buses.
    assert _coords(client) == unset


def test_c5_filling_moves_the_revision_and_fingerprint_counters_a_noop_does_not(
    client, install_network, tmp_projects_dir, session_ctx
):
    name = _open(client, install_network)
    ctx = session_ctx(client)
    rev0, gen0 = ctx.network_revision, ctx.input_generation
    assert _put(client, name).status_code == 200
    assert (ctx.network_revision, ctx.input_generation) == (rev0 + 1, gen0 + 1)
    assert _put(client, name, lat=10.0, lng=20.0).status_code == 200
    assert (ctx.network_revision, ctx.input_generation) == (rev0 + 1, gen0 + 1)


def test_c7_a_failed_bus_fill_still_saves_the_anchor_and_says_so(
    client, install_network, tmp_projects_dir, monkeypatch
):
    from services import site_location_apply

    from services import site_timezone

    monkeypatch.setattr(site_timezone, "zone_for", lambda lat, lng: "Europe/Berlin")
    name = _open(client, install_network)

    def boom(*_a, **_k):
        raise RuntimeError("no")

    monkeypatch.setattr(site_location_apply, "apply_confirmed_anchor", boom)
    r = _put(client, name)
    assert r.status_code == 200
    assert r.json()["site_location"] == {
        "anchor": "saved",
        "buses": "failed",
        "ambient": "not_applicable",
        "timezone": "set",
    }
    assert r.json()["anchor"]["confirmed"] is True


def test_c9_the_blocker_and_the_buses_both_hold_for_a_draft_anchor(
    client, install_network, tmp_projects_dir
):
    install_network(build_network(), name="Draft")
    assert (
        client.post(
            "/api/projects/Draft", params={"force": True, "rebind": True}
        ).status_code
        == 200
    )
    assert client.get("/api/projects/Draft").status_code == 200
    assert _put(client, "Draft", confirmed=False).status_code == 200
    assert len(_blockers(client, "Draft")) == 1
    assert client.get("/api/network/buses").json()[0]["x"] == 0.0
    assert _put(client, "Draft").status_code == 200
    assert _blockers(client, "Draft") == []
    assert client.get("/api/network/buses").json()[0]["x"] == 13.4
