"""DC 04b: the ambient is fixed at create; a site-latitude patch re-derives it."""

from __future__ import annotations

import numpy as np
import pytest

from tests.test_dc_load_update import _loads, _make, _marker


# ── 04b: the ambient is fixed at create; a re-derive follows a moved site ──────


def test_rederiving_the_ambient_follows_a_site_moved_to_a_hotter_zone(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    name = _make(
        client,
        tmp_path,
        monkeypatch,
        "eh_datacenter",
        "dc_amb",
        {"site_latitude": 52.0},
    )
    ctx = session_ctx(client)
    before = _loads(ctx)
    old = _marker(client, name)
    assert old["ambient"]["source"] == "site_location"
    # Moving the anchor alone changes nothing stored (fixed at create).
    r = client.put(
        f"/api/campus-electrical/{name}/dc-load", json={"site_latitude": 24.7}
    )
    assert r.status_code == 200, r.text
    new = _marker(client, name)
    assert new["spec"]["site_latitude"] == 24.7
    assert new["spec"]["ambient_annual_mean_c"] == 27.0
    assert new["ambient"]["peak_pue"] > old["ambient"]["peak_pue"]
    assert new["ambient"]["peak_facility_mw"] > old["ambient"]["peak_facility_mw"]
    assert new["ambient"]["source"] == "site_location"
    assert _loads(ctx).sum(axis=1).max() > before.sum(axis=1).max()
    assert r.json()["series_changed"] is True


def test_rederiving_keeps_an_entered_ambient_field(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    name = _make(
        client,
        tmp_path,
        monkeypatch,
        "eh_datacenter",
        "dc_amb_e",
        {"site_latitude": 52.0, "ambient_annual_mean_c": 12.0},
    )
    r = client.put(
        f"/api/campus-electrical/{name}/dc-load", json={"site_latitude": 24.7}
    )
    assert r.status_code == 200, r.text
    spec = _marker(client, name)["spec"]
    assert spec["ambient_annual_mean_c"] == 12.0
    assert spec["ambient_seasonal_amplitude_k"] == 10.0
    assert spec["ambient_entered"] == ["ambient_annual_mean_c"]


def test_a_bad_site_latitude_is_refused_and_changes_nothing(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_amb_x")
    ctx = session_ctx(client)
    before = _loads(ctx)
    r = client.put(
        f"/api/campus-electrical/{name}/dc-load", json={"site_latitude": "hot"}
    )
    assert r.status_code == 422
    assert r.json()["detail"]["field"] == "dc_load.site_latitude"
    assert r.json()["detail"]["message"].startswith("Site latitude:")
    assert _loads(ctx).equals(before)


def test_undo_restores_the_ambient_rederive(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    name = _make(
        client,
        tmp_path,
        monkeypatch,
        "eh_datacenter",
        "dc_amb_u",
        {"site_latitude": 52.0},
    )
    ctx = session_ctx(client)
    before = _loads(ctx)
    client.put(f"/api/campus-electrical/{name}/dc-load", json={"site_latitude": 24.7})
    assert not _loads(ctx).equals(before)
    assert client.post("/api/network/undo").status_code == 200
    ctx = session_ctx(client)
    assert np.allclose(_loads(ctx).to_numpy(), before.to_numpy())


_AMB = (
    "ambient_annual_mean_c",
    "ambient_seasonal_amplitude_k",
    "ambient_diurnal_amplitude_k",
)
_ENTERED_SETS = [
    {},
    {"ambient_annual_mean_c": 12.0},
    {
        "ambient_annual_mean_c": 12.0,
        "ambient_seasonal_amplitude_k": 8.0,
        "ambient_diurnal_amplitude_k": 4.0,
    },
]


@pytest.mark.parametrize("stated", _ENTERED_SETS)
def test_a_rederive_gives_the_spec_a_fresh_create_would(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx, stated
):
    from project_templates import eh_templates as T

    name = _make(
        client,
        tmp_path,
        monkeypatch,
        "eh_datacenter",
        f"dc_par{len(stated)}",
        {"site_latitude": 52.0, **stated},
    )
    r = client.put(
        f"/api/campus-electrical/{name}/dc-load", json={"site_latitude": -30.0}
    )
    assert r.status_code == 200, r.text
    got = _marker(client, name)["spec"]
    fresh = T.dc_load_spec("eh_datacenter", {"site_latitude": -30.0, **stated})
    for k in (
        *_AMB,
        "ambient_peak_day",
        "site_latitude",
        "ambient_source",
        "ambient_entered",
    ):
        assert got[k] == getattr(fresh, k), k


def test_with_every_ambient_field_entered_a_same_hemisphere_move_changes_nothing(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    stated = dict(zip(_AMB, (12.0, 8.0, 4.0)))
    name = _make(
        client,
        tmp_path,
        monkeypatch,
        "eh_datacenter",
        "dc_all",
        {"site_latitude": 52.0, **stated},
    )
    ctx = session_ctx(client)
    before = _loads(ctx)
    r = client.put(
        f"/api/campus-electrical/{name}/dc-load", json={"site_latitude": 24.7}
    )
    assert r.status_code == 200, r.text
    assert r.json()["series_changed"] is False
    spec = _marker(client, name)["spec"]
    assert spec["ambient_source"] == "entered"
    assert {k: spec[k] for k in _AMB} == stated
    assert _loads(ctx).equals(before)


def test_a_hemisphere_flip_moves_the_peak_day_and_rewrites_the_series(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    name = _make(
        client,
        tmp_path,
        monkeypatch,
        "eh_datacenter",
        "dc_flip",
        {"site_latitude": 50.0},
    )
    ctx = session_ctx(client)
    before = _loads(ctx)
    assert _marker(client, name)["spec"]["ambient_peak_day"] == 200
    r = client.put(
        f"/api/campus-electrical/{name}/dc-load", json={"site_latitude": -30.0}
    )
    assert r.status_code == 200, r.text
    assert _marker(client, name)["spec"]["ambient_peak_day"] == 17
    assert r.json()["series_changed"] is True
    assert not _loads(ctx).equals(before)


def test_a_default_ambient_becomes_site_location_on_the_first_latitude(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    from project_templates import eh_templates as T

    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_def")
    before = _marker(client, name)["spec"]
    assert before["ambient_source"] == "default"
    r = client.put(
        f"/api/campus-electrical/{name}/dc-load", json={"site_latitude": 24.7}
    )
    assert r.status_code == 200, r.text
    got = _marker(client, name)["spec"]
    fresh = T.dc_load_spec("eh_datacenter", {"site_latitude": 24.7})
    assert got["ambient_source"] == "site_location"
    assert got["ambient_entered"] == before["ambient_entered"] == []
    for k in (
        *_AMB,
        "ambient_peak_day",
        "site_latitude",
        "ambient_source",
        "ambient_entered",
    ):
        assert got[k] == getattr(fresh, k), k


def test_confirming_the_site_anchor_rederives_the_ambient(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    """DC COH 06: the one site location also moves the ambient, keeping any
    ambient field the user entered."""
    name = _make(
        client,
        tmp_path,
        monkeypatch,
        "eh_datacenter",
        "dc_amb_a",
        {"site_latitude": 52.0, "ambient_annual_mean_c": 12.0},
    )
    old = _marker(client, name)["ambient"]["peak_pue"]
    rev = client.get(f"/api/projects/{name}/site-anchor").json()["revision"]
    r = client.put(
        f"/api/projects/{name}/site-anchor",
        json={
            "anchor": {"lat": 24.7, "lng": 46.7, "source": "manual", "confirmed": True},
            "expected_revision": rev,
        },
    )
    assert r.status_code == 200, r.text
    spec = _marker(client, name)["spec"]
    assert spec["site_latitude"] == 24.7
    assert spec["ambient_annual_mean_c"] == 12.0  # entered: kept
    assert _marker(client, name)["ambient"]["peak_pue"] != old


def _confirm_at(client, name, lat, lng):
    rev = client.get(f"/api/projects/{name}/site-anchor").json()["revision"]
    return client.put(
        f"/api/projects/{name}/site-anchor",
        json={
            "anchor": {"lat": lat, "lng": lng, "source": "manual", "confirmed": True},
            "expected_revision": rev,
        },
    )


def test_confirming_the_anchor_skips_the_ambient_when_the_series_were_hand_edited(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    name = _make(
        client,
        tmp_path,
        monkeypatch,
        "eh_datacenter",
        "dc_amb_h",
        {"site_latitude": 52.0},
    )
    ctx = session_ctx(client)
    ctx.network.loads_t.p_set["it_load"] = ctx.network.loads_t.p_set["it_load"] * 0.5
    r = _confirm_at(client, name, 24.7, 46.7)
    assert r.status_code == 200, r.text
    assert r.json()["site_location"]["ambient"] == "skipped"
    assert "edited by hand" in r.json()["site_location"]["ambient_reason"]
    assert _marker(client, name)["spec"]["site_latitude"] == 52.0


def test_confirming_the_anchor_skips_the_ambient_while_a_study_runs(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    from fastapi import HTTPException

    from services.pypsa_service import PyPSAService

    name = _make(
        client,
        tmp_path,
        monkeypatch,
        "eh_datacenter",
        "dc_amb_s",
        {"site_latitude": 52.0},
    )

    def busy(*a, **k):
        raise HTTPException(409, {"error_kind": "study_running"})

    monkeypatch.setattr(
        PyPSAService,
        "refuse_if_study_running",
        classmethod(lambda cls, *a, **k: busy()),
    )
    r = _confirm_at(client, name, 24.7, 46.7)
    assert r.status_code == 200, r.text
    assert r.json()["site_location"]["ambient"] == "skipped"
    assert _marker(client, name)["spec"]["site_latitude"] == 52.0


def test_confirming_the_anchor_reports_the_ambient_updated_with_literal_values(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    name = _make(
        client,
        tmp_path,
        monkeypatch,
        "eh_datacenter",
        "dc_amb_u",
        {"site_latitude": 52.0},
    )
    r = _confirm_at(client, name, 24.7, 46.7)
    assert r.json()["site_location"]["ambient"] == "updated"
    spec = _marker(client, name)["spec"]
    assert spec["site_latitude"] == 24.7 and spec["ambient_annual_mean_c"] == 27.0


def _unset_the_buses(ctx):
    """As a project made before example sites: no bus has a place yet."""
    ctx.network.buses[["x", "y"]] = 0.0


def test_one_undo_restores_the_example_buses_and_the_ambient(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    """SITE-EXAMPLE-1: moving the example site with the confirmed location is
    part of the same undo step as the ambient."""
    name = _make(
        client,
        tmp_path,
        monkeypatch,
        "eh_datacenter",
        "dc_amb_example",
        {"site_latitude": 52.0},
    )
    ctx = session_ctx(client)
    before = _loads(ctx)
    places = ctx.network.buses[["x", "y"]].copy()
    r = _confirm_at(client, name, 24.7, 46.7)
    out = r.json()["site_location"]
    assert out["example"]["moved"] and out["ambient"] == "updated"
    assert not ctx.network.buses[["x", "y"]].equals(places)
    assert client.post("/api/network/undo").status_code == 200
    ctx = session_ctx(client)
    assert ctx.network.buses[["x", "y"]].equals(places)
    np.testing.assert_allclose(_loads(ctx).to_numpy(), before.to_numpy())


def test_one_undo_restores_both_the_buses_and_the_ambient(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    """GK B B1: a confirm on a data-centre project is one undo step, covering
    the bus fill and the ambient re-derive together."""
    name = _make(
        client,
        tmp_path,
        monkeypatch,
        "eh_datacenter",
        "dc_amb_undo",
        {"site_latitude": 52.0},
    )
    ctx = session_ctx(client)
    _unset_the_buses(ctx)
    before = _loads(ctx)
    r = _confirm_at(client, name, 24.7, 46.7)
    out = r.json()["site_location"]
    assert out["buses"] == "placed" and out["ambient"] == "updated"
    assert not _loads(ctx).equals(before)
    assert client.post("/api/network/undo").status_code == 200
    ctx = session_ctx(client)  # an undo re-keys the project's context
    assert np.allclose(_loads(ctx).to_numpy(), before.to_numpy())
    buses = client.get("/api/network/buses").json()
    assert all((b["x"], b["y"]) == (0.0, 0.0) for b in buses)


def test_buses_fill_and_the_ambient_is_unchanged_keeps_the_fill_as_one_undo_step(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    """GK B N1: the re-derive finds nothing to change, so it must not drop the
    undo step the bus fill took."""
    name = _make(
        client,
        tmp_path,
        monkeypatch,
        "eh_datacenter",
        "dc_amb_same",
        {"site_latitude": 52.0},
    )
    _unset_the_buses(session_ctx(client))
    r = _confirm_at(client, name, 52.0, 13.4)
    assert r.json()["site_location"]["buses"] == "placed"
    assert r.json()["site_location"]["ambient"] == "unchanged"
    assert all(
        (b["x"], b["y"]) == (13.4, 52.0)
        for b in client.get("/api/network/buses").json()
    )
    assert client.post("/api/network/undo").status_code == 200
    assert all(
        (b["x"], b["y"]) == (0.0, 0.0) for b in client.get("/api/network/buses").json()
    )


def test_a_failed_rederive_after_the_fill_keeps_the_fill_undoable(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    from services import dc_load_update

    name = _make(
        client,
        tmp_path,
        monkeypatch,
        "eh_datacenter",
        "dc_amb_boom",
        {"site_latitude": 52.0},
    )

    def boom(*_a, **_k):
        raise RuntimeError("no")

    monkeypatch.setattr(dc_load_update, "update_dc_load", boom)
    _unset_the_buses(session_ctx(client))
    r = _confirm_at(client, name, 24.7, 46.7)
    assert r.json()["site_location"]["buses"] == "placed"
    assert r.json()["site_location"]["ambient"] == "failed"
    assert client.post("/api/network/undo").status_code == 200
    assert all(
        (b["x"], b["y"]) == (0.0, 0.0) for b in client.get("/api/network/buses").json()
    )


def test_confirming_the_anchor_skips_the_ambient_while_the_registry_context_runs_a_study(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    from fastapi import HTTPException

    from services.pypsa_service import PyPSAService

    name = _make(
        client,
        tmp_path,
        monkeypatch,
        "eh_datacenter",
        "dc_amb_r",
        {"site_latitude": 52.0},
    )
    own = session_ctx(client)
    monkeypatch.setattr(PyPSAService, "get_context", classmethod(lambda cls, key: own))

    def refuse(cls, action="x", *, ctx=None, **k):
        if ctx is own:
            raise HTTPException(409, "A study is running in this project.")

    monkeypatch.setattr(PyPSAService, "refuse_if_study_running", classmethod(refuse))
    r = _confirm_at(client, name, 24.7, 46.7)
    assert r.status_code == 200, r.text
    out = r.json()["site_location"]
    assert out["ambient"] == "skipped"
    assert out["ambient_reason"] == "a study is running on this project."
    assert _marker(client, name)["spec"]["site_latitude"] == 52.0
