"""
DC 40c PR2: the study basis is the one source of the point-of-connection ramp limit (owner decision DC40C-RAMP (a)).

The Connection limits inline field writes the basis's ``poc_ramp`` override. The scorecard, the load-smoothing
screen and the intent-comparison sizing all read it. With no ``connection_ramp`` ledger row, the limit is the PQ
profile's ramp: one MW/min for every connection, labelled assumed. GK A (60) R1–R6, each pinned by literal values
and never by a parity check against a shared helper (GK A (57) 1).
"""
from __future__ import annotations

import json
import math
import pathlib
import sys
from types import SimpleNamespace

import pytest

from services import study_chain
from services.adequacy import grid_limits as L
from services.adequacy import grid_readiness as G
from services.adequacy import site_peak as SP
from services.solver import load_smoothing_view as V
from services.study_chain import basis as B

BACKEND = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "project_templates"))
import eh_templates as T  # noqa: E402

CE = "/api/campus-electrical"
PQ_LABEL = "assumed (PQ profile generic_assumed): not scaled to this connection"


@pytest.fixture
def hub(client, tmp_projects_dir, project_storage_dir):
    """A data-centre project made by the create-from-template route (its connection ramp row: 4 MW/min)."""
    r = client.post("/api/projects/from_template/eh_datacenter", params={"name": "ramp_hub"},
                    json={"dc_load": {}})
    assert r.status_code == 200, r.text
    name = r.json().get("name", "ramp_hub")
    return name, project_storage_dir(name)


def _ramp(client, name) -> dict:
    r = client.get(f"{CE}/{name}/grid-readiness")
    assert r.status_code == 200, r.text
    return next(x for x in r.json()["rows"] if x["id"] == "ramp_rate")


def _project(tmp_path, tid, *, drop_ramp_row=False, connection_mw=None):
    d = tmp_path / tid
    d.mkdir()
    n = T.BUILDERS[tid]()
    T.write_sidecars(d, tid)
    if drop_ramp_row:
        meta = json.loads((d / "eh_template.json").read_text())
        meta["ledger"] = [r for r in meta["ledger"] if r.get("item") != "connection_ramp"]
        (d / "eh_template.json").write_text(json.dumps(meta))
    if connection_mw is not None:
        for link in SP.import_links(n):
            n.links.at[link, "p_nom"] = connection_mw
    return d, n


def _row(d, n) -> dict:
    return next(r for r in G.grid_readiness(d, n, "eu_rfg_dcc_ce")["rows"] if r["id"] == "ramp_rate")


def _set_row(d, **fields):
    meta = json.loads((d / "eh_template.json").read_text())
    for r in meta["ledger"]:
        if r.get("item") == "connection_ramp":
            r.update(fields)
    (d / "eh_template.json").write_text(json.dumps(meta))


# ── R1: a bad ledger row is refused by name; only an absent row falls back ──


@pytest.mark.parametrize("fields, words", [
    ({"unit": "MW/s"}, "the template's connection ramp row must be in MW/min"),
    ({"value": float("nan")}, "the template's connection ramp row must be a finite number above 0"),
    ({"value": 0}, "the template's connection ramp row must be a finite number above 0"),
    ({"value": -4.0}, "the template's connection ramp row must be a finite number above 0"),
    ({"value": "4"}, "the template's connection ramp row must be a finite number above 0"),
    ({"value": True}, "the template's connection ramp row must be a finite number above 0"),
])
def test_a_bad_connection_ramp_row_is_refused_by_name(fields, words):
    row = {"item": "connection_ramp", "value": 4.0, "unit": "MW/min", "note": "n", **fields}
    with pytest.raises(B.BasisError, match=f"^{words}$"):
        B._poc_ramp({"ledger": [row]})


def test_a_bad_row_reads_could_not_be_read_on_the_scorecard(tmp_path):
    d, n = _project(tmp_path, "eh_datacenter")
    _set_row(d, unit="MW/s")
    row = _row(d, n)
    assert row["limit"] is None and row["verdict"] == "unknown" and row["assumed"] is True
    assert row["source"] == ("the ramp limit could not be read (the template's connection ramp row must be in "
                             "MW/min, so the default study basis cannot be built)")
    assert row["note"].startswith("The ramp limit could not be read (the template's connection ramp row must be "
                                  "in MW/min, so the default study basis cannot be built)")
    assert "profile on this project" in row["note"]


def test_a_good_row_is_the_basis_value_and_an_absent_one_the_pq_profiles():
    row = {"item": "connection_ramp", "value": 4, "unit": "MW/min", "note": "offer"}
    assert B._poc_ramp({"ledger": [row]}) == {
        "value": 4.0, "unit": "MW/min", "pass_rule": "<=", "source": "user_choice", "note": "offer"}
    assert B._poc_ramp({"ledger": [{**row, "note": ""}]})["note"] == "the template's connection ramp row"
    got = B._poc_ramp({"ledger": [{"item": "oscillation", "value": 1, "unit": "%"}]})
    assert got["value"] == 30.0 and got["source"] == "user_choice" and got["unit"] == "MW/min"
    assert B._poc_ramp({}) == got


# ── R2: the PQ-profile fallback, one MW/min at every connection size ──


@pytest.mark.parametrize("connection_mw", [50.0, 400.0])
def test_no_ledger_row_reads_the_pq_profiles_ramp_at_any_connection_size(tmp_path, connection_mw):
    d, n = _project(tmp_path, "eh_datacenter", drop_ramp_row=True, connection_mw=connection_mw)
    row = _row(d, n)
    # the 10 % placeholder gave 5 and 40 MW/min here; the PQ profile gives 30 at both
    assert row["limit"] == 30.0
    assert row["source"] == PQ_LABEL
    assert row["assumed"] is True
    assert row["setting"]["default"] == {"value": 30.0, "source": "assumed", "origin": "pq_profile"}
    assert row["setting"]["user"] is None


# ── R3: an unreadable basis is named in every reader; only islanded is None ──


def _corrupt_basis(d):
    from services import project_meta

    project_meta.update_key(d, study_chain.META_KEY,
                            lambda stored: {**(stored or {}), "schema_version": study_chain.R.SCHEMA_VERSION,
                                            "records": (stored or {}).get("records", {}),
                                            study_chain.BASIS_KEY: {"schema_version": 999}})


UNREADABLE = "the ramp limit could not be read (the stored study basis is invalid: a study basis has schema version 1)"


def test_an_unreadable_basis_is_named_on_the_scorecard_and_by_connection_ramp(client, hub):
    name, d = hub
    _corrupt_basis(d)
    row = _ramp(client, name)
    assert row["limit"] is None and row["verdict"] == "unknown"
    assert row["source"] == UNREADABLE
    with pytest.raises(G.RampUnreadable, match=r"^the ramp limit could not be read \(the stored study basis"):
        G.connection_ramp(SimpleNamespace(name=name, storage_path=str(d), project_kind=None, org_id=None, id=None))


def _open(monkeypatch, seen):
    import routers.campus_electrical as R

    monkeypatch.setattr(R, "_smoothing_ctx", lambda proj: SimpleNamespace(network="net"))
    monkeypatch.setattr(study_chain, "_quiet", lambda ctx: 0)
    monkeypatch.setattr(V, "state_view",
                        lambda d, n, ramp, *, timezone: seen.append(ramp) or {"state": "current"})


def test_an_unreadable_basis_is_named_by_the_smoothing_screen(client, hub, monkeypatch):
    name, d = hub
    seen = []
    _open(monkeypatch, seen)
    _corrupt_basis(d)
    r = client.get(f"{CE}/{name}/dc-load/smoothing")
    assert r.status_code == 409
    assert r.json()["detail"] == {"error_kind": "ramp_limit_unreadable", "message": UNREADABLE, "field": None}
    assert seen == []


def test_an_unreadable_basis_is_named_in_the_sizing_note(client, hub):
    name, d = hub
    _corrupt_basis(d)
    r = client.get(f"/api/projects/{name}/intent-comparison/defaults")
    assert r.status_code == 200, r.text
    assert r.json()["ramp_mw_per_min"] == {
        "value": None, "source": None,
        "reason": "The ramp limit could not be read (the stored study basis is invalid: a study basis has "
                  "schema version 1)."}


def test_an_islanded_project_has_no_ramp_and_excludes_the_row(client, tmp_projects_dir, project_storage_dir):
    r = client.post("/api/projects/from_template/eh_microgrid", params={"name": "ramp_island"})
    assert r.status_code == 200, r.text
    name = r.json().get("name", "ramp_island")
    d = project_storage_dir(name)
    out = client.get(f"{CE}/{name}/grid-readiness").json()
    assert "ramp_rate" not in [x["id"] for x in out["rows"]]
    assert "ramp_rate" in [x["id"] for x in out["excluded"]]
    assert G.connection_ramp(SimpleNamespace(name=name, storage_path=str(d), project_kind=None, org_id=None,
                                             id=None)) is None


# ── R4: every registered template carries a valid ramp row; the scorecard reads it ──


# Before this change: the scorecard's ramp limit of each template (MW/min). The last three had no ledger row and
# read the 10 % placeholder; they now carry the same value as a template row, so no number moves.
BEFORE = {"eh_datacenter": 4.0, "eh_datacenter_staged": 5.5, "eh_h2_hub": 20.0, "eh_h2_hub_staged": 20.0,
          "eh_microgrid": None, "eh_microgrid_staged": None,
          "eh_ammonia_staged": 20.0, "eh_concentrator_staged": 3.5, "eh_ipp_hybrid": 2.0}


def test_every_registered_template_is_in_the_before_table():
    assert set(T.BUILDERS) == set(BEFORE)


@pytest.mark.parametrize("tid", sorted(T.BUILDERS))
def test_every_registered_template_has_a_connection_ramp_row(tmp_path, tid):
    rows = [r for r in T.template_meta(tid)["ledger"] if r.get("item") == "connection_ramp"]
    assert len(rows) == 1
    row = rows[0]
    assert row["unit"] == "MW/min" and math.isfinite(row["value"]) and row["value"] > 0
    d, n = _project(tmp_path, tid)
    assert row["value"] == round(0.10 * sum(float(n.links.at[l, "p_nom"]) for l in SP.import_links(n)), 6)
    ramp = [r for r in G.grid_readiness(d, n, "eu_rfg_dcc_ce")["rows"] if r["id"] == "ramp_rate"]
    assert (ramp[0]["limit"] if ramp else None) == BEFORE[tid]
    if ramp:
        assert ramp[0]["source"].startswith("Template assumption: 10% of the ")


# ── R5: a ramp the sidecar saved before the basis held it is carried over, never dropped ──


def _legacy(d, value=7.5):
    (d / L.SIDECAR_NAME).write_text(json.dumps({"connection_ramp": {
        "value": value, "source": "datasheet", "note": "offer letter, table 2", "set_by": "a@example.com",
        "set_at": "2026-11-01T00:00:00+00:00", "default": {"value": 4.0, "source": "assumed"}}}))


def test_a_stored_sidecar_ramp_is_carried_into_the_basis(client, hub):
    name, d = hub
    _legacy(d)
    row = _ramp(client, name)
    assert row["limit"] == 7.5
    assert row["source"] == "Your value (datasheet): offer letter, table 2"
    view = study_chain.study_basis(d)
    assert view["basis"]["criteria"]["poc_ramp"]["value"] == 7.5
    assert view["basis"]["criteria"]["poc_ramp"]["note"] == "offer letter, table 2"
    assert "poc_ramp" in view["overridden"]
    stored = json.loads((d / L.SIDECAR_NAME).read_text())["connection_ramp"]
    assert stored["value"] is None and stored["source"] == "datasheet" and stored["set_by"] == "a@example.com"
    # once carried over, a second read writes nothing
    before = (d / L.SIDECAR_NAME).read_bytes(), (d / "metadata.json").read_bytes()
    assert _ramp(client, name)["limit"] == 7.5
    assert ((d / L.SIDECAR_NAME).read_bytes(), (d / "metadata.json").read_bytes()) == before


def test_a_sidecar_ramp_that_disagrees_with_the_basis_is_refused_by_name(client, hub):
    name, d = hub
    study_chain.override_criterion(d, "poc_ramp", 9.0, "Expert table")
    _legacy(d)
    before = (d / L.SIDECAR_NAME).read_bytes(), (d / "metadata.json").read_bytes()
    row = _ramp(client, name)
    assert row["limit"] is None
    assert row["source"] == ("the ramp limit could not be read (the Connection limits hold 7.5 MW/min and the "
                             "study basis 9 MW/min; set the ramp limit once in Connection)")
    assert ((d / L.SIDECAR_NAME).read_bytes(), (d / "metadata.json").read_bytes()) == before
    # saving it once in Connection settles it
    r = client.put(f"{CE}/{name}/grid-readiness/limits/connection_ramp",
                   json={"value": 8.0, "source": "code", "note": "connection offer"})
    assert r.status_code == 200, r.text
    assert _ramp(client, name)["limit"] == 8.0


def test_a_sidecar_ramp_equal_to_the_basis_only_loses_its_copy(client, hub):
    name, d = hub
    study_chain.override_criterion(d, "poc_ramp", 7.5, "Expert table")
    _legacy(d)
    assert _ramp(client, name)["limit"] == 7.5
    assert json.loads((d / L.SIDECAR_NAME).read_text())["connection_ramp"]["value"] is None
    assert study_chain.study_basis(d)["basis"]["criteria"]["poc_ramp"]["note"] == "Expert table"


def test_a_sidecar_ramp_equal_to_the_template_row_keeps_the_users_source(client, hub):
    name, d = hub
    _legacy(d, value=4.0)  # the template's own 4 MW/min, confirmed from a datasheet
    row = _ramp(client, name)
    assert (row["limit"], row["source"]) == (4.0, "Your value (datasheet): offer letter, table 2")
    assert "poc_ramp" in study_chain.study_basis(d)["overridden"]


def test_a_basis_change_between_the_read_and_the_carry_over_is_never_overwritten(client, hub, monkeypatch):
    """GK A rule 132: the compare runs inside the metadata write, so an override saved after the sidecar was
    read is found there and refused, never overwritten by the old sidecar value."""
    name, d = hub
    _legacy(d)
    real = L.load_limits

    def read_then_override(project_dir):
        out = real(project_dir)
        study_chain.override_criterion(d, "poc_ramp", 9.0, "Expert table")  # lands between read and write
        monkeypatch.setattr(L, "load_limits", real)
        return out

    monkeypatch.setattr(L, "load_limits", read_then_override)
    with pytest.raises(L.RampConflict, match="hold 7.5 MW/min and the study basis 9 MW/min"):
        L.carry_over_ramp(d)
    assert study_chain.study_basis(d)["basis"]["criteria"]["poc_ramp"]["value"] == 9.0
    assert json.loads((d / L.SIDECAR_NAME).read_text())["connection_ramp"]["value"] == 7.5


# ── R6: one source; each reader's body pinned by a literal ──


def test_the_basis_ramp_is_the_scorecards_the_smoothing_screens_and_the_sizings(client, hub, monkeypatch):
    name, d = hub
    study_chain.override_criterion(d, "poc_ramp", 12.5, "connection offer")
    row = _ramp(client, name)
    assert row["limit"] == 12.5
    assert row["source"] == "Your assumption: connection offer"
    seen = []
    _open(monkeypatch, seen)
    assert client.get(f"{CE}/{name}/dc-load/smoothing").json() == {"state": "current"}
    assert seen == [12.5]
    r = client.get(f"/api/projects/{name}/intent-comparison/defaults")
    assert r.status_code == 200, r.text
    assert r.json()["ramp_mw_per_min"] == {"value": 12.5, "source": "Your assumption: connection offer",
                                           "kind": "assumed"}


def test_the_inline_field_writes_the_basis_and_its_reset_puts_it_back(client, hub):
    name, d = hub
    r = client.put(f"{CE}/{name}/grid-readiness/limits/connection_ramp",
                   json={"value": 6.0, "source": "datasheet", "note": ""})
    assert r.status_code == 200, r.text
    assert r.json()["value"] == 6.0
    crit = study_chain.study_basis(d)["basis"]["criteria"]["poc_ramp"]
    assert (crit["value"], crit["note"], crit["source"]) == (6.0, "set in Connection limits", "user_choice")
    assert json.loads((d / L.SIDECAR_NAME).read_text())["connection_ramp"]["value"] is None
    row = _ramp(client, name)
    assert (row["limit"], row["source"]) == (6.0, "Your value (datasheet)")
    assert row["setting"]["user"]["value"] == 6.0 and row["setting"]["user"]["source"] == "datasheet"
    assert row["setting"]["default"] == {"value": 4.0, "source": "assumed", "origin": "template"}
    r = client.delete(f"{CE}/{name}/grid-readiness/limits/connection_ramp")
    assert r.status_code == 200 and r.json() == {"item": "connection_ramp", "cleared": True}
    assert study_chain.study_basis(d)["overridden"] == []
    assert _ramp(client, name)["limit"] == 4.0
    assert not (d / L.SIDECAR_NAME).exists()


def test_an_expert_reset_leaves_no_user_ramp_behind(client, hub):
    name, d = hub
    assert client.put(f"{CE}/{name}/grid-readiness/limits/connection_ramp",
                      json={"value": 6.0, "source": "measured", "note": "logged"}).status_code == 200
    study_chain.reset_criterion(d, "poc_ramp")
    row = _ramp(client, name)
    assert row["limit"] == 4.0 and row["source"].startswith("Template assumption: 10% of the 40 MW")
    assert row["setting"]["user"] is None


def test_a_basis_the_inline_field_cannot_write_is_refused_and_nothing_is_stored(client, hub):
    name, d = hub
    _corrupt_basis(d)
    before = (d / "metadata.json").read_bytes()
    r = client.put(f"{CE}/{name}/grid-readiness/limits/connection_ramp",
                   json={"value": 6.0, "source": "datasheet", "note": "x"})
    assert r.status_code == 422
    assert r.json()["detail"]["error_kind"] == "ramp_limit_unwritable"
    assert r.json()["detail"]["message"].startswith("the ramp limit could not be saved to the study basis (")
    assert (d / "metadata.json").read_bytes() == before
    assert not (d / L.SIDECAR_NAME).exists()
