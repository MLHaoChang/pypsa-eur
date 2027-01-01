"""SITE-EXAMPLE-1: a new template project starts with an example site."""

from __future__ import annotations

import json

import pandas.testing as pdt
import pytest

from project_templates.example_sites import NO_SITE
from routers import projects as P
from services import example_site

IDS = sorted(example_site.SITES)


def test_every_catalogue_template_has_a_site_or_a_reason():
    assert set(P._TEMPLATE_DEFAULT_NAMES) == set(example_site.SITES) | set(NO_SITE)


def _create(client, tid, name):
    r = client.post(f"/api/projects/from_template/{tid}", params={"name": name})
    assert r.status_code == 200, r.text
    return r.json().get("name", name)


def _values(client):
    """Everything but the coordinates."""
    out = {}
    for kind in (
        "buses",
        "generators",
        "loads",
        "links",
        "lines",
        "storage_units",
        "stores",
        "transformers",
    ):
        rows = client.get(f"/api/network/{kind}").json()
        out[kind] = [{k: v for k, v in r.items() if k not in ("x", "y")} for r in rows]
    return out


def _buses(client):
    return {
        r["name"]: (r["x"], r["y"]) for r in client.get("/api/network/buses").json()
    }


def _anchor(client, name):
    return client.get(f"/api/projects/{name}/site-anchor").json()


def _confirm(client, name, lat, lng):
    r = client.put(
        f"/api/projects/{name}/site-anchor",
        json={
            "anchor": {"lat": lat, "lng": lng, "source": "manual", "confirmed": True},
            "expected_revision": _anchor(client, name)["revision"],
        },
    )
    assert r.status_code == 200, r.text
    return r.json()


@pytest.mark.parametrize("tid", IDS)
def test_only_places_change(tid, client, tmp_projects_dir, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(example_site, "SITES", {})
        _create(client, tid, "bare")
        before = _values(client)
        cfg = client.get("/api/simulation/solver_config").json()
    name = _create(client, tid, "placed")
    assert _values(client) == before
    assert client.get("/api/simulation/solver_config").json() == cfg
    rec = example_site.record(tid)
    assert _buses(client) == {b: tuple(p) for b, p in rec["buses"].items()}
    anchor = _anchor(client, name)["anchor"]
    assert anchor["source"] == "example" and "timezone" not in anchor
    (site,) = client.get(f"/api/projects/{name}/sites").json()["sites"]
    assert site == rec["site"]


def test_eh_site_and_a_blank_project_get_nothing(client, tmp_projects_dir):
    assert example_site.apply(tmp_projects_dir, "eh_site") is False
    assert not (tmp_projects_dir / "site_anchor.json").exists()


def test_a_damaged_entry_leaves_the_project_as_the_template_made_it(
    client, tmp_projects_dir, monkeypatch
):
    place, size, _ = example_site.SITES["eh_datacenter"]
    monkeypatch.setitem(
        example_site.SITES, "eh_datacenter", (place, size, {"grid": (0, 0)})
    )
    name = _create(client, "eh_datacenter", "damaged")
    assert set(_buses(client).values()) == {(0.0, 0.0)}
    assert _anchor(client, name)["anchor"] is None


def test_a_client_cannot_send_the_example_source(client, tmp_projects_dir):
    name = _create(client, "eh_datacenter", "dc")
    r = client.put(
        f"/api/projects/{name}/site-anchor",
        json={
            "anchor": {"lat": 1, "lng": 2, "source": "example", "confirmed": True},
            "expected_revision": 1,
        },
    )
    assert r.status_code == 422, r.text


def test_setting_the_location_moves_the_untouched_parts_by_metres(
    client, tmp_projects_dir
):
    name = _create(client, "eh_datacenter", "dc")
    values = _values(client)
    old = _buses(client)
    row = next(
        r for r in client.get("/api/network/buses").json() if r["name"] == "it_bus"
    )
    r = client.put("/api/network/buses/it_bus", json={**row, "x": 8.6, "y": 50.1})
    assert r.status_code == 200, r.text
    out = _confirm(client, name, 36.0, 27.0)
    moved = out["site_location"]["example"]
    assert moved["stayed"] == ["it_bus"] and moved["site"] == "moved"
    assert sorted(moved["moved"]) == ["dc_mv", "grid"]
    now = _buses(client)
    assert now["it_bus"] == (8.6, 50.1)

    def east(a, b, lat):
        return example_site._metres(a[0], a[1], [b[0], lat])[0]

    assert east(now["grid"], now["dc_mv"], 36.0) == pytest.approx(
        east(old["grid"], old["dc_mv"], 50.0938), abs=0.1
    )
    (site,) = client.get(f"/api/projects/{name}/sites").json()["sites"]
    assert site["origin"] == {"lng": 27.0, "lat": 36.0}
    assert _anchor(client, name)["example"]["moved"] is True
    after = _values(client)
    assert (
        after["links"] == values["links"]
        and after["generators"] == values["generators"]
    )


def test_confirming_the_same_place_moves_nothing_and_ends_the_example(
    client, tmp_projects_dir
):
    name = _create(client, "eh_datacenter", "dc")
    before = _buses(client)
    out = _confirm(client, name, 50.0938, 8.5853)
    assert out["site_location"]["example"]["moved"] == []
    assert out["site_location"]["example"]["stayed"] == []
    assert out["anchor"]["source"] == "manual" and _buses(client) == before
    assert out["site_location"]["example"]["site"] == "none"
    assert "example" not in _anchor(client, name)


def test_a_redrawn_boundary_stays(client, tmp_projects_dir):
    name = _create(client, "eh_datacenter", "dc")
    doc = client.get(f"/api/projects/{name}/sites").json()
    doc["sites"][0]["boundary"][0] = [8.5, 50.0]
    assert client.put(f"/api/projects/{name}/sites", json=doc).status_code == 200
    out = _confirm(client, name, 36.0, 27.0)
    assert out["site_location"]["example"]["site"] == "stays"
    assert client.get(f"/api/projects/{name}/sites").json()["sites"] == doc["sites"]


def test_a_closed_project_keeps_the_record_and_moves_on_the_next_confirm(
    client, tmp_projects_dir
):
    name = _create(client, "eh_datacenter", "dc")
    _create(client, "eh_microgrid", "other")
    out = _confirm(client, name, 36.0, 27.0)
    assert out["site_location"]["example"] == {"state": "not_loaded"}
    assert _anchor(client, name)["example"]["place"] == "Frankfurt-Griesheim"
    assert client.get(f"/api/projects/{name}").status_code == 200
    out = _confirm(client, name, 36.0, 27.0)
    assert len(out["site_location"]["example"]["moved"]) == 3


@pytest.mark.parametrize("tid", IDS)
def test_the_saved_network_is_the_same_but_for_the_bus_places(
    tid, client, tmp_projects_dir, monkeypatch
):
    """Every static and time-series value, not only what the tables list."""
    import pypsa

    made = {}
    apply = example_site.apply

    def both(project_dir, template_id):
        made["before"] = pypsa.Network(str(project_dir / "network.nc"))
        apply(project_dir, template_id)
        made["after"] = pypsa.Network(str(project_dir / "network.nc"))

    monkeypatch.setattr(example_site, "apply", both)
    _create(client, tid, "same")
    before, after = made["before"], made["after"]
    assert set(example_site.AWAY.get(tid, ())) <= set(after.generators.index)
    pdt.assert_index_equal(before.snapshots, after.snapshots)
    pdt.assert_frame_equal(before.snapshot_weightings, after.snapshot_weightings)
    assert before.meta == after.meta
    for c in before.components:
        a, b = c.static, after.components[c.name].static
        drop = ["x", "y"] if c.name == "Bus" else []
        pdt.assert_frame_equal(a.drop(columns=drop), b.drop(columns=drop))
        for attr, frame in c.dynamic.items():
            pdt.assert_frame_equal(frame, after.components[c.name].dynamic[attr])


def test_undo_then_confirm_moves_the_buses_again(client, tmp_projects_dir):
    name = _create(client, "eh_datacenter", "dc")
    start = _buses(client)
    _confirm(client, name, 36.0, 27.0)
    moved = _buses(client)
    assert client.post("/api/network/undo").status_code == 200
    assert _buses(client) == start
    out = _confirm(client, name, 36.0, 27.0)["site_location"]["example"]
    assert len(out["moved"]) == 3 and out["site"] == "none"
    assert _buses(client) == moved
    assert "example" not in _confirm(client, name, 36.0, 27.0)["site_location"]


def test_a_renamed_bus_moves_too(client, tmp_projects_dir):
    name = _create(client, "eh_datacenter", "dc")
    r = client.post("/api/network/buses/it_bus/rename", json={"new_name": "hall"})
    assert r.status_code == 200, r.text
    out = _confirm(client, name, 36.0, 27.0)["site_location"]["example"]
    assert sorted(out["moved"]) == ["dc_mv", "grid", "hall"] and out["stayed"] == []


@pytest.mark.parametrize(
    "bad",
    ["../../victim", "..", "", "a/b"],
)
def test_a_record_from_the_files_never_reaches_outside_the_project(
    bad, client, tmp_projects_dir, monkeypatch
):
    made, apply = [], example_site.apply
    monkeypatch.setattr(
        example_site, "apply", lambda d, t: made.append(d) or apply(d, t)
    )
    name = _create(client, "eh_datacenter", "dc")
    (project_dir,) = made
    victim = project_dir.parent / "victim"
    victim.mkdir(exist_ok=True)
    (victim / "keep.txt").write_text("keep")
    anchor_file = project_dir / "site_anchor.json"
    doc = json.loads(anchor_file.read_text())
    doc["example"]["site"] = {"id": bad}
    anchor_file.write_text(json.dumps(doc))
    sites_file = project_dir / "sites.json"
    sites = json.loads(sites_file.read_text())
    sites["sites"][0]["id"] = bad
    sites_file.write_text(json.dumps(sites))
    out = _confirm(client, name, 36.0, 27.0)["site_location"]
    assert out["example"]["site"] == "none"
    assert (victim / "keep.txt").exists() and project_dir.exists()


@pytest.mark.parametrize(
    "block",
    [
        {"template": "eh_datacenter", "place": "\ud800", "centre": [1e200, 0]},
        {"template": "eh_datacenter", "place": {"a": 1}, "buses": {"grid": [1e200, 0]}},
        {"template": "eh_datacenter", "site": {"boundary": [[1e999, 0]] * 4}},
        {"template": "eh_site"},
        {"template": ["eh_datacenter"]},
        ["eh_datacenter"],
    ],
)
def test_only_the_template_id_is_read_from_the_files(
    block, client, tmp_projects_dir, monkeypatch
):
    made, apply = [], example_site.apply
    monkeypatch.setattr(
        example_site, "apply", lambda d, t: made.append(d) or apply(d, t)
    )
    name = _create(client, "eh_datacenter", "dc")
    anchor_file = made[0] / "site_anchor.json"
    doc = json.loads(anchor_file.read_text())
    assert doc["example"] == {"template": "eh_datacenter"}
    doc["example"] = block
    anchor_file.write_text(json.dumps(doc))
    shown = _anchor(client, name).get("example")
    known = isinstance(block, dict) and block["template"] == "eh_datacenter"
    assert shown == (
        example_site.shown({"template": "eh_datacenter"}) if known else None
    )
    out = _confirm(client, name, 36.0, 27.0)["site_location"]
    assert out.get("example", {}).get("state") != "failed"


def test_a_longitude_stays_within_range():
    assert example_site._offset(179.9999, 0.0, 100, 0)[0] < -179.99


@pytest.mark.parametrize("tid", IDS)
def test_only_the_examples_large_fields_are_marked_away_from_the_plot(tid):
    site = example_site.record(tid)["site"]
    units = site.get("away", {}).get("units", [])
    assert "Generator:rooftop_pv" not in units
    if units:
        assert site["away"]["boundary"] == site["boundary"]
