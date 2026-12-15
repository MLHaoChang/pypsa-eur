# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""DC COH 06 (TZ-DEP-1): confirming the site location derives the IANA zone."""

# ruff: noqa: F811 -- imported pytest fixtures
from __future__ import annotations

import pytest

from services import site_timezone
from tests.test_site_location_apply import _confirm, _open

pytestmark = pytest.mark.unlocated


def _stored(client, name):
    return client.get(f"/api/projects/{name}/site-anchor").json()["anchor"]


def test_confirm_sets_the_derived_zone_and_a_repeat_is_unchanged(
    client, install_network, tmp_projects_dir, monkeypatch
):
    monkeypatch.setattr(site_timezone, "zone_for", lambda lat, lng: "Europe/Berlin")
    name = _open(client, install_network)
    body = _confirm(client, name).json()
    assert body["site_location"]["timezone"] == "set"
    assert body["anchor"]["timezone"] == "Europe/Berlin"
    assert _stored(client, name)["timezone"] == "Europe/Berlin"
    assert (
        _confirm(client, name).json()["site_location"]["timezone"] == "set"
    )  # new anchor doc
    assert _stored(client, name)["timezone"] == "Europe/Berlin"


def test_a_user_set_zone_is_kept(
    client, install_network, tmp_projects_dir, monkeypatch
):
    monkeypatch.setattr(site_timezone, "zone_for", lambda lat, lng: "Europe/Berlin")
    monkeypatch.setattr(site_timezone, "user_zone", lambda name: "America/Chicago")
    name = _open(client, install_network)
    body = _confirm(client, name).json()
    assert body["site_location"]["timezone"] == "kept"
    assert "timezone" not in _stored(client, name)


def test_a_failed_lookup_still_saves_the_anchor_and_says_so(
    client, install_network, tmp_projects_dir, monkeypatch
):
    def boom(lat, lng):
        raise RuntimeError("no data")

    monkeypatch.setattr(site_timezone, "zone_for", boom)
    name = _open(client, install_network)
    r = _confirm(client, name)
    assert r.status_code == 200
    assert r.json()["site_location"]["timezone"] == "failed"
    assert _stored(client, name)["confirmed"] is True


def test_a_draft_anchor_derives_nothing(
    client, install_network, tmp_projects_dir, monkeypatch
):
    monkeypatch.setattr(site_timezone, "zone_for", lambda lat, lng: "Europe/Berlin")
    name = _open(client, install_network)
    rev = client.get(f"/api/projects/{name}/site-anchor").json()["revision"]
    r = client.put(
        f"/api/projects/{name}/site-anchor",
        json={
            "anchor": {"lat": 1.0, "lng": 2.0, "source": "manual", "confirmed": False},
            "expected_revision": rev,
        },
    )
    assert r.json()["site_location"]["timezone"] == "not_confirmed"


def test_unopened_project_still_derives(
    client, install_network, tmp_projects_dir, monkeypatch
):
    monkeypatch.setattr(site_timezone, "zone_for", lambda lat, lng: "Asia/Tokyo")
    name = _open(client, install_network)
    monkeypatch.setattr(site_timezone, "user_zone", lambda n: None)
    assert (
        _confirm(client, name, lat=35.7, lng=139.7).json()["site_location"]["timezone"]
        == "set"
    )


def test_an_anchor_moved_between_the_steps_gets_no_zone_and_no_set(
    client, install_network, tmp_projects_dir, monkeypatch
):
    name = _open(client, install_network)
    assert _confirm(client, name, lat=52.52, lng=13.4).status_code == 200

    from services.site_scene import anchor

    monkeypatch.setattr(site_timezone, "zone_for", lambda lat, lng: "Europe/Berlin")
    real = anchor.set_timezone

    def move_then_set(project_dir, zone, lat, lng):
        # another writer moves the anchor between the save and the zone write
        rev = anchor.read_anchor(project_dir)["revision"]
        moved = {"lat": 35.7, "lng": 139.7, "source": "manual", "confirmed": True}
        anchor.write_anchor(project_dir, moved, rev)
        return real(project_dir, zone, lat, lng)

    monkeypatch.setattr(anchor, "set_timezone", move_then_set)
    body = _confirm(client, name, lat=48.0, lng=2.3).json()
    assert body["site_location"]["timezone"] == "stale"
    stored = _stored(client, name)
    assert (stored["lat"], stored["lng"]) == (35.7, 139.7)
    assert "timezone" not in stored


def test_the_real_lookup_gives_the_dst_zone():
    pytest.importorskip("timezonefinder")
    assert site_timezone.zone_for(52.52, 13.4) == "Europe/Berlin"
    assert site_timezone.zone_for(40.7, -74.0) == "America/New_York"
