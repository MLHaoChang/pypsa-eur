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
PQ_TITLE = "Generic assumed limits (placeholder until a real grid code is supplied)"
PQ_LABEL = f"PQ profile “{PQ_TITLE}”: not scaled to this connection"


@pytest.fixture
def hub(client, tmp_projects_dir, project_storage_dir):
    """A data-centre project made by the create-from-template route (its connection ramp row: 4 MW/min)."""
    r = client.post(
        "/api/projects/from_template/eh_datacenter",
        params={"name": "ramp_hub"},
        json={"dc_load": {}},
    )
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
        meta["ledger"] = [
            r for r in meta["ledger"] if r.get("item") != "connection_ramp"
        ]
        (d / "eh_template.json").write_text(json.dumps(meta))
    if connection_mw is not None:
        for link in SP.import_links(n):
            n.links.at[link, "p_nom"] = connection_mw
    return d, n


def _row(d, n) -> dict:
    return next(
        r
        for r in G.grid_readiness(d, n, "eu_rfg_dcc_ce")["rows"]
        if r["id"] == "ramp_rate"
    )


def _set_row(d, **fields):
    meta = json.loads((d / "eh_template.json").read_text())
    for r in meta["ledger"]:
        if r.get("item") == "connection_ramp":
            r.update(fields)
    (d / "eh_template.json").write_text(json.dumps(meta))


# ── R1: a bad ledger row is refused by name; only an absent row falls back ──


@pytest.mark.parametrize(
    "fields, words",
    [
        ({"unit": "MW/s"}, "is in MW/s, not MW/min"),
        ({"unit": None}, "is in no unit, not MW/min"),
        ({"value": float("nan")}, "reads nan, not a number above 0 MW/min"),
        ({"value": 0}, "reads 0, not a number above 0 MW/min"),
        ({"value": -4.0}, "reads -4.0, not a number above 0 MW/min"),
        ({"value": "4"}, "reads 4, not a number above 0 MW/min"),
        ({"value": True}, "reads True, not a number above 0 MW/min"),
    ],
)
def test_a_bad_connection_ramp_row_is_refused_naming_the_template_and_the_row(
    fields, words
):
    """R1 and GK A D5: a row that is there but cannot be read is refused by name, never read as absent."""
    row = {
        "item": "connection_ramp",
        "value": 4.0,
        "unit": "MW/min",
        "note": "n",
        **fields,
    }
    with pytest.raises(B.BasisError) as err:
        B._poc_ramp({"id": "eh_datacenter", "ledger": [row]})
    assert str(err.value) == f"the template eh_datacenter's connection ramp row {words}"
    with pytest.raises(B.BasisError) as err:
        B._poc_ramp({"ledger": [row]})
    assert str(err.value) == f"the template's connection ramp row {words}"


def test_a_bad_row_reads_could_not_be_read_on_the_scorecard(tmp_path):
    d, n = _project(tmp_path, "eh_datacenter")
    _set_row(d, unit="MW/s")
    row = _row(d, n)
    assert (
        row["limit"] is None and row["verdict"] == "unknown" and row["assumed"] is False
    )
    assert row["source"] == (
        "The ramp limit could not be read: the template eh_datacenter's connection ramp row "
        "is in MW/s, not MW/min, so the default study basis cannot be built."
    )
    assert row["note"].startswith(row["source"])


def test_a_good_row_is_the_basis_value_and_an_absent_one_the_pq_profiles():
    row = {"item": "connection_ramp", "value": 4, "unit": "MW/min", "note": "offer"}
    assert B._poc_ramp({"ledger": [row]}) == {
        "value": 4.0,
        "unit": "MW/min",
        "pass_rule": "<=",
        "source": "user_choice",
        "note": "offer",
    }
    assert (
        B._poc_ramp({"ledger": [{**row, "note": ""}]})["note"]
        == "the template's connection ramp row"
    )
    got = B._poc_ramp({"ledger": [{"item": "oscillation", "value": 1, "unit": "%"}]})
    assert (
        got["value"] == 30.0
        and got["source"] == "user_choice"
        and got["unit"] == "MW/min"
    )
    assert B._poc_ramp({}) == got


# ── R2: the PQ-profile fallback, one MW/min at every connection size ──


@pytest.mark.parametrize("connection_mw", [50.0, 400.0])
def test_no_ledger_row_reads_the_pq_profiles_ramp_at_any_connection_size(
    tmp_path, connection_mw
):
    d, n = _project(
        tmp_path, "eh_datacenter", drop_ramp_row=True, connection_mw=connection_mw
    )
    row = _row(d, n)
    # the 10 % placeholder gave 5 and 40 MW/min here; the PQ profile gives 30 at both
    assert row["limit"] == 30.0
    assert row["source"] == PQ_LABEL
    assert row["assumed"] is True
    assert row["setting"]["default"] == {
        "value": 30.0,
        "source": "assumed",
        "origin": "pq_profile",
        "title": PQ_TITLE,
    }
    assert row["setting"]["user"] is None


# ── R3: an unreadable basis is named in every reader; only islanded is None ──


def _corrupt_basis(d):
    from services import project_meta

    project_meta.update_key(
        d,
        study_chain.META_KEY,
        lambda stored: {
            **(stored or {}),
            "schema_version": study_chain.R.SCHEMA_VERSION,
            "records": (stored or {}).get("records", {}),
            study_chain.BASIS_KEY: {"schema_version": 999},
        },
    )


UNREADABLE = (
    "The ramp limit could not be read: the stored study basis is invalid: a study basis has schema "
    "version 1."
)


def test_an_unreadable_basis_is_named_on_the_scorecard_and_by_connection_ramp(
    client, hub
):
    name, d = hub
    _corrupt_basis(d)
    row = _ramp(client, name)
    assert row["limit"] is None and row["verdict"] == "unknown"
    assert row["source"] == UNREADABLE
    with pytest.raises(G.RampUnreadable) as err:
        G.connection_ramp(
            SimpleNamespace(
                name=name, storage_path=str(d), project_kind=None, org_id=None, id=None
            )
        )
    assert str(err.value) == UNREADABLE


def _open(monkeypatch, seen):
    import routers.campus_electrical as R

    monkeypatch.setattr(
        R, "_smoothing_ctx", lambda proj: SimpleNamespace(network="net")
    )
    monkeypatch.setattr(study_chain, "_quiet", lambda ctx: 0)
    monkeypatch.setattr(
        V,
        "state_view",
        lambda d, n, ramp, *, timezone: seen.append(ramp) or {"state": "current"},
    )


def test_an_unreadable_basis_is_named_by_the_smoothing_screen(client, hub, monkeypatch):
    name, d = hub
    seen = []
    _open(monkeypatch, seen)
    _corrupt_basis(d)
    r = client.get(f"{CE}/{name}/dc-load/smoothing")
    assert r.status_code == 200, r.text
    assert r.json() == {"state": "current", "ramp_problem": UNREADABLE}
    assert seen == [
        None
    ]  # the view reads as it does with no ramp: never "current" (ramp_unknown)
    r = client.get(f"{CE}/{name}/dc-load/smoothing/windows/0")
    assert r.status_code == 409
    assert r.json()["detail"] == {
        "error_kind": "ramp_limit_unreadable",
        "message": UNREADABLE,
        "field": None,
    }


def test_an_unreadable_basis_is_named_in_the_sizing_note(client, hub):
    name, d = hub
    _corrupt_basis(d)
    r = client.get(f"/api/projects/{name}/intent-comparison/defaults")
    assert r.status_code == 200, r.text
    assert r.json()["ramp_mw_per_min"] == {
        "value": None,
        "source": None,
        "reason": UNREADABLE,
    }


def test_an_islanded_project_has_no_ramp_and_excludes_the_row(
    client, tmp_projects_dir, project_storage_dir
):
    r = client.post(
        "/api/projects/from_template/eh_microgrid", params={"name": "ramp_island"}
    )
    assert r.status_code == 200, r.text
    name = r.json().get("name", "ramp_island")
    d = project_storage_dir(name)
    out = client.get(f"{CE}/{name}/grid-readiness").json()
    assert "ramp_rate" not in [x["id"] for x in out["rows"]]
    assert "ramp_rate" in [x["id"] for x in out["excluded"]]
    assert (
        G.connection_ramp(
            SimpleNamespace(
                name=name, storage_path=str(d), project_kind=None, org_id=None, id=None
            )
        )
        is None
    )


# ── R4: every registered template carries a valid ramp row; the scorecard reads it ──


# Before this change: the scorecard's ramp limit of each template (MW/min). The last three had no ledger row and
# read the 10 % placeholder; they now carry the same value as a template row, so no number moves.
BEFORE = {
    "eh_datacenter": 4.0,
    "eh_datacenter_staged": 5.5,
    "eh_h2_hub": 20.0,
    "eh_h2_hub_staged": 20.0,
    "eh_microgrid": None,
    "eh_microgrid_staged": None,
    "eh_ammonia_staged": 20.0,
    "eh_concentrator_staged": 3.5,
    "eh_ipp_hybrid": 2.0,
}


def test_every_registered_template_is_in_the_before_table():
    assert set(T.BUILDERS) == set(BEFORE)


@pytest.mark.parametrize("tid", sorted(T.BUILDERS))
def test_every_registered_template_has_a_connection_ramp_row(tmp_path, tid):
    rows = [
        r for r in T.template_meta(tid)["ledger"] if r.get("item") == "connection_ramp"
    ]
    assert len(rows) == 1
    row = rows[0]
    assert row["unit"] == "MW/min" and math.isfinite(row["value"]) and row["value"] > 0
    d, n = _project(tmp_path, tid)
    assert row["value"] == round(
        0.10 * sum(float(n.links.at[l, "p_nom"]) for l in SP.import_links(n)), 6
    )
    ramp = [
        r
        for r in G.grid_readiness(d, n, "eu_rfg_dcc_ce")["rows"]
        if r["id"] == "ramp_rate"
    ]
    assert (ramp[0]["limit"] if ramp else None) == BEFORE[tid]
    if ramp:
        assert ramp[0]["source"].startswith("Template assumption: 10% of the ")


# ── R5 (b): a ramp the sidecar saved before the basis held it is named, never dropped and never written on read ──


def _legacy(d, value=7.5):
    (d / L.SIDECAR_NAME).write_text(
        json.dumps(
            {
                "connection_ramp": {
                    "value": value,
                    "source": "datasheet",
                    "note": "offer letter, table 2",
                    "set_by": "a@example.com",
                    "set_at": "2026-11-01T00:00:00+00:00",
                    "default": {"value": 4.0, "source": "assumed"},
                }
            }
        )
    )


LEGACY = (
    "The ramp limit could not be read: a limit of 7.5 MW/min was saved in Connection limits before the study "
    "basis held it. Save it again there."
)
LEGACY_FLOW = "a limit of 7.5 MW/min was saved before the study basis held it. Save it again in Connection limits."


def test_a_stored_sidecar_ramp_is_named_in_every_reader_and_nothing_is_written(
    client, hub, monkeypatch
):
    """GK A D1/D2: the scorecard, the smoothing screen, the sizing note, connection_ramp and the chat card all
    say it; the field is prefilled with it; no read writes the basis or the sidecar."""
    name, d = hub
    _legacy(d)
    before = (d / L.SIDECAR_NAME).read_bytes(), (d / "metadata.json").read_bytes()
    row = _ramp(client, name)
    assert (row["limit"], row["source"]) == (None, LEGACY)
    assert (
        row["setting"]["user"]["value"] == 7.5
        and row["setting"]["user"]["source"] == "datasheet"
    )
    seen = []
    _open(monkeypatch, seen)
    assert client.get(f"{CE}/{name}/dc-load/smoothing").json() == {
        "state": "current",
        "ramp_problem": LEGACY,
    }
    assert client.get(f"{CE}/{name}/dc-load/smoothing/export.csv").json()["detail"] == {
        "error_kind": "ramp_limit_unreadable",
        "message": LEGACY,
        "field": None,
    }
    r = client.get(f"/api/projects/{name}/intent-comparison/defaults")
    assert r.json()["ramp_mw_per_min"] == {
        "value": None,
        "source": None,
        "reason": LEGACY,
    }
    with pytest.raises(G.RampUnreadable) as err:
        G.connection_ramp(
            SimpleNamespace(
                name=name, storage_path=str(d), project_kind=None, org_id=None, id=None
            )
        )
    assert str(err.value) == LEGACY
    from harness import campus_cards

    own, now = campus_cards._limit_state(
        SimpleNamespace(
            name=name, storage_path=str(d), project_kind=None, org_id=None, id=None
        ),
        "connection_ramp",
    )
    assert own["value"] == 7.5 and now["value"] == 7.5
    assert (
        (d / L.SIDECAR_NAME).read_bytes(),
        (d / "metadata.json").read_bytes(),
    ) == before
    assert "poc_ramp" not in study_chain.study_basis(d)["overridden"]


def test_one_save_moves_a_stored_sidecar_ramp_into_the_basis(client, hub, monkeypatch):
    name, d = hub
    _legacy(d)
    r = client.put(
        f"{CE}/{name}/grid-readiness/limits/connection_ramp",
        json={"value": 7.5, "source": "datasheet", "note": "offer letter, table 2"},
    )
    assert r.status_code == 200, r.text
    crit = study_chain.study_basis(d)["basis"]["criteria"]["poc_ramp"]
    assert (crit["value"], crit["note"]) == (7.5, "offer letter, table 2")
    assert (
        json.loads((d / L.SIDECAR_NAME).read_text())["connection_ramp"]["value"] is None
    )
    row = _ramp(client, name)
    assert (row["limit"], row["source"]) == (
        7.5,
        "Your value (datasheet): offer letter, table 2",
    )
    # GK A D1/P6: after the Save every reader takes 7.5, not only the scorecard.
    project = SimpleNamespace(
        name=name, storage_path=str(d), project_kind=None, org_id=None, id=None
    )
    assert G.connection_ramp(project) == 7.5
    seen = []
    _open(monkeypatch, seen)
    assert client.get(f"{CE}/{name}/dc-load/smoothing").json() == {"state": "current"}
    assert seen == [7.5]
    r = client.get(f"/api/projects/{name}/intent-comparison/defaults")
    assert r.status_code == 200, r.text
    assert r.json()["ramp_mw_per_min"]["value"] == 7.5
    tpl = L.with_user_limits(
        {
            "ledger": [
                {
                    "item": "connection_ramp",
                    "value": 4.0,
                    "unit": "MW/min",
                    "source": "assumed",
                }
            ]
        },
        d,
    )
    assert tpl["ledger"][0]["value"] == 7.5 and "problem" not in tpl["ledger"][0]


def test_a_stored_sidecar_ramp_equal_to_the_template_is_still_named(client, hub):
    name, d = hub
    _legacy(
        d, value=4.0
    )  # the template's own 4 MW/min: the user's datasheet source is not dropped either
    row = _ramp(client, name)
    assert row["limit"] is None and row["source"].startswith(
        "The ramp limit could not be read: a limit of 4 MW/min"
    )


# ── D3: the Connection field stales exactly the stages that judge poc_ramp ──


def _stale(d) -> dict:
    return {
        st["stage"]: (st.get("stale_because") or [])
        for st in study_chain.chain_state(d)["stages"]
    }


@pytest.mark.parametrize("change", ["set", "clear"])
def test_setting_or_clearing_the_ramp_stales_only_its_judges(client, hub, change):
    name, d = hub
    url = f"{CE}/{name}/grid-readiness/limits/connection_ramp"
    if change == "clear":
        assert (
            client.put(
                url, json={"value": 6.0, "source": "datasheet", "note": "x"}
            ).status_code
            == 200
        )
    judges = [s for s, ids in B.STAGE_CRITERIA.items() if "poc_ramp" in ids]
    assert {"dynamics", "load"} <= set(
        judges
    ) and "ram" not in judges  # report judges every criterion
    for stage in ("load", "dynamics", "ram"):
        study_chain.record_stage(
            d,
            stage,
            network_fingerprint="net-a",
            criteria=list(B.STAGE_CRITERIA[stage]),
        )
    r = (
        client.put(url, json={"value": 9.0, "source": "code", "note": "y"})
        if change == "set"
        else client.delete(url)
    )
    assert r.status_code == 200, r.text
    stale = _stale(d)
    # GK A D3/P5: exactly the two stages that judge poc_ramp, and not ram.
    assert "basis:poc_ramp" in stale["load"] and "basis:poc_ramp" in stale["dynamics"]
    assert "basis:poc_ramp" not in stale["ram"]
    assert all(
        "basis:poc_ramp" not in why for s, why in stale.items() if s not in judges
    )


# ── R6: one source; each reader's body pinned by a literal ──


def test_the_basis_ramp_is_the_scorecards_the_smoothing_screens_and_the_sizings(
    client, hub, monkeypatch
):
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
    assert r.json()["ramp_mw_per_min"] == {
        "value": 12.5,
        "source": "Your assumption: connection offer",
        "kind": "assumed",
    }


def test_the_inline_field_writes_the_basis_and_its_reset_puts_it_back(client, hub):
    name, d = hub
    r = client.put(
        f"{CE}/{name}/grid-readiness/limits/connection_ramp",
        json={"value": 6.0, "source": "datasheet", "note": ""},
    )
    assert r.status_code == 200, r.text
    assert r.json()["value"] == 6.0
    crit = study_chain.study_basis(d)["basis"]["criteria"]["poc_ramp"]
    assert (crit["value"], crit["note"], crit["source"]) == (
        6.0,
        "set in Connection limits; no note given",
        "user_choice",
    )
    assert (
        json.loads((d / L.SIDECAR_NAME).read_text())["connection_ramp"]["value"] is None
    )
    row = _ramp(client, name)
    assert (row["limit"], row["source"]) == (6.0, "Your value (datasheet)")
    assert (
        row["setting"]["user"]["value"] == 6.0
        and row["setting"]["user"]["source"] == "datasheet"
    )
    assert row["setting"]["default"] == {
        "value": 4.0,
        "source": "assumed",
        "origin": "template",
    }
    r = client.delete(f"{CE}/{name}/grid-readiness/limits/connection_ramp")
    assert r.status_code == 200 and r.json() == {
        "item": "connection_ramp",
        "cleared": True,
    }
    assert study_chain.study_basis(d)["overridden"] == []
    assert _ramp(client, name)["limit"] == 4.0
    assert not (d / L.SIDECAR_NAME).exists()


def test_an_expert_reset_leaves_no_user_ramp_behind(client, hub):
    name, d = hub
    assert (
        client.put(
            f"{CE}/{name}/grid-readiness/limits/connection_ramp",
            json={"value": 6.0, "source": "measured", "note": "logged"},
        ).status_code
        == 200
    )
    study_chain.reset_criterion(d, "poc_ramp")
    row = _ramp(client, name)
    assert row["limit"] == 4.0 and row["source"].startswith(
        "Template assumption: 10% of the 40 MW"
    )
    assert row["setting"]["user"] is None


def test_a_basis_the_inline_field_cannot_write_is_refused_and_nothing_is_stored(
    client, hub
):
    name, d = hub
    _corrupt_basis(d)
    before = (d / "metadata.json").read_bytes()
    r = client.put(
        f"{CE}/{name}/grid-readiness/limits/connection_ramp",
        json={"value": 6.0, "source": "datasheet", "note": "x"},
    )
    assert r.status_code == 422
    assert r.json()["detail"]["error_kind"] == "ramp_limit_unwritable"
    assert r.json()["detail"]["message"].startswith(
        "the ramp limit could not be saved to the study basis ("
    )
    assert (d / "metadata.json").read_bytes() == before
    assert not (d / L.SIDECAR_NAME).exists()


@pytest.mark.parametrize("editor", ["connection", "study_basis"])
def test_the_scorecard_and_expert_study_basis_show_the_same_ramp(client, hub, editor):
    """UX 3: whichever editor writes the ramp, the scorecard row and the basis Expert shows
    read the same value, and the basis names it as overridden."""
    name, _ = hub
    if editor == "connection":
        r = client.put(
            f"{CE}/{name}/grid-readiness/limits/connection_ramp",
            json={"value": 7.5, "source": "datasheet", "note": "offer letter"},
        )
    else:
        r = client.put(
            f"/api/projects/{name}/study-chain/basis/criteria/poc_ramp",
            json={"value": 7.5, "note": "offer letter"},
        )
    assert r.status_code == 200, r.text
    basis = client.get(f"/api/projects/{name}/study-chain").json()["basis"]
    assert basis["basis"]["criteria"]["poc_ramp"]["value"] == 7.5
    assert "poc_ramp" in basis["overridden"]
    assert _ramp(client, name)["limit"] == 7.5


@pytest.mark.parametrize("before", [None, 6.0])
def test_a_failed_sidecar_write_puts_the_basis_back(hub, monkeypatch, before):
    """No torn write: when the sidecar cannot be written after the basis took the ramp,
    the basis goes back to what it held (its override, or none)."""
    _, d = hub
    if before is not None:
        L.set_limit(
            d, "connection_ramp", value=before, source="datasheet", note="earlier"
        )

    def fail(*_a, **_k):
        raise OSError("disk full")

    monkeypatch.setattr(L, "_write", fail)
    with pytest.raises(L.LimitError):
        L.set_limit(d, "connection_ramp", value=9.0, source="datasheet", note="new")
    view = study_chain.study_basis(d)
    if before is None:
        assert "poc_ramp" not in view["overridden"]
    else:
        assert view["basis"]["criteria"]["poc_ramp"]["value"] == 6.0
        assert view["basis"]["criteria"]["poc_ramp"]["note"] == "earlier"


def test_the_flow_carries_the_legacy_refusal_not_the_template_row(hub):
    """GK A P2 (R5 (b)/R3): a ramp the sidecar saved before the basis held it is no limit in the
    flow either: the row has no value, stays to check, and says why."""
    _, d = hub
    _legacy(d)
    row = {
        "item": "connection_ramp",
        "value": 4.0,
        "unit": "MW/min",
        "source": "datasheet",
    }
    out = L.with_user_limits({"ledger": [row]}, d)
    assert out["ledger"] == [
        {**row, "value": None, "source": "assumed", "problem": LEGACY_FLOW}
    ]
    from services import flow_service as F

    msgs = [i["message"] for i in F._assumed_items(out) if LEGACY_FLOW in i["message"]]
    # UX (#2889): the exact item, one colon, one name for the place.
    assert msgs == [
        "Connection ramp: a limit of 7.5 MW/min was saved before the study basis held it. "
        "Save it again in Connection limits."
    ]


# ── Mutant kills: the paths the mutation run found untested ──


@pytest.mark.parametrize("envelope", [None, {"max": {"max_dp_dt_mw_per_s": 0.1}}])
def test_the_ramp_rows_note_names_the_unreadable_limit_and_a_missing_envelope_only_when_missing(
    monkeypatch, envelope
):
    why = "The ramp limit could not be read: the stored study basis is invalid."
    monkeypatch.setattr(G, "_ramp_limit", lambda inp: (None, why, True))
    monkeypatch.setattr(G, "_no_envelope", lambda inp: "no envelope words")
    row = G._ramp_row(SimpleNamespace(link="L", envelope=envelope))
    assert row["note"] == (why if envelope is not None else f"{why}; no envelope words")


def test_a_limit_with_no_envelope_notes_only_the_missing_envelope(monkeypatch):
    monkeypatch.setattr(G, "_ramp_limit", lambda inp: (4.0, "the template", False))
    monkeypatch.setattr(G, "_no_envelope", lambda inp: "no envelope words")
    assert (
        G._ramp_row(SimpleNamespace(link="L", envelope=None))["note"]
        == "no envelope words"
    )


@pytest.mark.parametrize(
    "detail, words",
    [
        (
            {"message": "The grid code file is missing."},
            "The ramp limit could not be read: The grid code file is missing.",
        ),
        (
            "raw",
            "The ramp limit could not be read: the project's grid code cannot be read.",
        ),
    ],
)
def test_a_grid_code_that_cannot_be_read_is_named_by_connection_ramp(
    monkeypatch, detail, words
):
    from fastapi import HTTPException

    def refuse(*_a):
        raise HTTPException(status_code=409, detail=detail)

    monkeypatch.setattr(G, "_project_inputs", refuse)
    with pytest.raises(G.RampUnreadable) as err:
        G.connection_ramp(
            SimpleNamespace(
                name="p",
                storage_path="/nowhere",
                project_kind=None,
                org_id=None,
                id=None,
            )
        )
    assert str(err.value) == words


@pytest.mark.parametrize(
    "item, entry",
    [
        ("connection_ramp", {"value": -1, "source": "datasheet", "note": ""}),
        ("connection_ramp", {"value": "x", "source": "datasheet", "note": ""}),
        ("oscillation", {"source": "datasheet", "note": ""}),
    ],
)
def test_a_sidecar_entry_with_a_bad_value_is_dropped(tmp_path, item, entry):
    (tmp_path / L.SIDECAR_NAME).write_text(json.dumps({item: entry}))
    assert L.load_limits(tmp_path) == {}


def test_a_ramp_entry_with_no_value_is_kept_for_its_source_and_note(tmp_path):
    entry = {"value": None, "source": "datasheet", "note": "n"}
    (tmp_path / L.SIDECAR_NAME).write_text(json.dumps({"connection_ramp": entry}))
    assert L.load_limits(tmp_path) == {"connection_ramp": entry}


def test_a_basis_that_cannot_be_read_refuses_the_save_and_the_reset(hub, monkeypatch):
    _, d = hub
    from services import project_meta

    def busy(*_a, **_k):
        raise project_meta.MetadataBusy("busy")

    monkeypatch.setattr(study_chain, "stored_basis", busy)
    with pytest.raises(L.LimitError) as err:
        L.set_limit(d, "connection_ramp", value=5.0, source="datasheet", note="")
    assert err.value.kind == "ramp_limit_unwritable"
    monkeypatch.undo()

    def bad(*_a, **_k):
        raise B.BasisError("bad")

    monkeypatch.setattr(study_chain, "reset_criterion", bad)
    with pytest.raises(L.LimitError) as err:
        L.clear_limit(d, "connection_ramp")
    assert err.value.kind == "ramp_limit_unwritable"
    assert not (d / L.SIDECAR_NAME).exists()


def test_clear_says_whether_a_limit_was_set(client, hub):
    name, d = hub
    assert L.clear_limit(d, "oscillation") is False
    L.set_limit(d, "oscillation", value=2.0, source="datasheet", note="")
    assert L.clear_limit(d, "oscillation") is True
    assert L.clear_limit(d, "connection_ramp") is False
    r = client.put(
        f"/api/projects/{name}/study-chain/basis/criteria/poc_ramp",
        json={"value": 7.5, "note": "expert"},
    )
    assert r.status_code == 200, r.text
    assert L.clear_limit(d, "connection_ramp") is True


def test_the_user_ramp_keeps_the_sidecars_other_fields_and_moves_the_flow_key(hub):
    _, d = hub
    tpl = {
        "ledger": [
            {
                "item": "connection_ramp",
                "value": 4.0,
                "unit": "MW/min",
                "source": "assumed",
            }
        ]
    }
    assert L.with_user_limits(tpl, d) is tpl
    L.set_limit(d, "connection_ramp", value=6.0, source="datasheet", note="")
    entry = L.current_limits(d)[0]["connection_ramp"]
    assert entry["set_at"] and entry["default"]["value"] == 4.0
    first = L.with_user_limits(tpl, d)["user_limits_hash"]
    assert first.endswith(":6.0")
    study_chain.override_criterion(d, "poc_ramp", 8.0, "expert")
    second = L.with_user_limits(tpl, d)["user_limits_hash"]
    assert second.endswith(":8.0") and second != first


def _inp(crit, problem=None):
    return SimpleNamespace(
        ramp_problem=problem,
        basis_view={"basis": {"criteria": {"poc_ramp": crit}}},
        user_limits={},
        template_marking=lambda item: None,
    )


def test_a_ramp_that_cannot_be_read_is_unknown_not_assumed():
    """UX (#2889): no Assumed chip beside "Limit: not known"."""
    assert G._ramp_limit(_inp({}, problem="the stored study basis is invalid")) == (
        None,
        "The ramp limit could not be read: the stored study basis is invalid.",
        False,
    )
    assert G._ramp_limit(_inp({"value": 0.0}))[2] is False


def test_a_grid_code_ramp_with_no_cite_is_named_by_the_profiles_title_not_its_id():
    value, src, assumed = G._ramp_limit(_inp({"value": 5.0, "source": B.CODE}))
    assert (value, src, assumed) == (5.0, G._pq_title(), False)
    assert src != B.PQ_PROFILE


# ── GK A P1: a basis ramp of 0 is refused at write, and the read guard still names one ──


@pytest.mark.parametrize("value", [0, -1.0])
def test_a_basis_ramp_at_or_below_zero_is_refused_at_write(client, hub, value):
    name, d = hub
    r = client.put(
        f"/api/projects/{name}/study-chain/basis/criteria/poc_ramp",
        json={"value": value, "note": "none"},
    )
    assert r.status_code == 422, r.text
    assert "poc_ramp" not in study_chain.study_basis(d)["overridden"]
    with pytest.raises(B.BasisError, match="must be above 0"):
        B.override(study_chain.study_basis(d)["basis"], "poc_ramp", 0.0, "none", {})


def test_the_read_guard_names_a_ramp_of_zero_as_unreadable():
    assert G._ramp_limit(_inp({"value": 0.0})) == (
        None,
        "The ramp limit could not be read: the study basis's ramp limit is not above 0 MW/min.",
        False,
    )


def test_a_grid_code_ramp_reads_its_cite():
    assert G._ramp_limit(
        _inp({"value": 5.0, "source": B.CODE, "cite": "SAGC (May 2026) §4"})
    ) == (
        5.0,
        "SAGC (May 2026) §4",
        False,
    )


def test_a_stored_ramp_that_is_neither_the_templates_nor_the_users_reads_the_basis_note():
    inp = _inp({"value": 5.0, "source": "user_choice", "note": "a study note"})
    inp.template_marking = lambda item: {"value": 4.0, "source": "assumed"}
    assert G._ramp_limit(inp) == (5.0, "Study basis: a study note", True)


def test_user_limits_takes_the_basis_ramp_only_when_overridden(hub):
    _, d = hub
    view = study_chain.study_basis(d)
    assert "connection_ramp" not in L.user_limits(d, view)
    study_chain.override_criterion(d, "poc_ramp", 6.5, "offer")
    view = study_chain.study_basis(d)
    assert L.user_limits(d, view)["connection_ramp"]["value"] == 6.5


# ── GK A P3: the rollback ──


def test_a_rollback_with_no_basis_stored_before_leaves_none_stored(hub, monkeypatch):
    _, d = hub
    assert study_chain.stored_basis(d) is None

    def fail(*_a, **_k):
        raise OSError("disk full")

    monkeypatch.setattr(L, "_write", fail)
    with pytest.raises(L.LimitError) as err:
        L.set_limit(d, "connection_ramp", value=9.0, source="datasheet", note="new")
    assert (
        err.value.kind == "ramp_limit_unwritable"
        and "nothing was saved" in err.value.message
    )
    assert study_chain.stored_basis(d) is None
    assert study_chain.study_basis(d)["default"] is True


def test_a_failed_rollback_is_named_not_a_500(hub, monkeypatch):
    _, d = hub

    def fail(*_a, **_k):
        raise OSError("disk full")

    def busy(*_a, **_k):
        raise study_chain.StudyChainStoreError("busy")

    monkeypatch.setattr(L, "_write", fail)
    monkeypatch.setattr(study_chain, "restore_basis", busy)
    with pytest.raises(L.LimitError) as err:
        L.set_limit(d, "connection_ramp", value=9.0, source="datasheet", note="new")
    assert err.value.kind == "ramp_limit_unwritable"
    assert "could not be put back" in err.value.message


def test_a_rollback_never_clobbers_an_edit_made_since(hub):
    _, d = hub
    wrote = study_chain.override_criterion(d, "poc_ramp", 9.0, "this save")["criteria"][
        "poc_ramp"
    ]
    study_chain.override_criterion(d, "poc_ramp", 11.0, "an expert edit since")
    assert study_chain.restore_basis(d, None, "poc_ramp", wrote) is False
    assert study_chain.study_basis(d)["basis"]["criteria"]["poc_ramp"]["value"] == 11.0
    wrote = study_chain.study_basis(d)["basis"]["criteria"]["poc_ramp"]
    assert study_chain.restore_basis(d, None, "poc_ramp", wrote) is True
    assert study_chain.stored_basis(d) is None


# ── GK A P4: the chat's grid-readiness notes say why the ramp is not checked ──


def test_the_chat_notes_name_an_unreadable_ramp(tmp_path):
    from harness import grid_readiness_calculations as R

    d, n = _project(tmp_path, "eh_datacenter")
    _set_row(d, unit="MW/s")
    row = _row(d, n)
    raw = {
        "version": 1,
        "profile": R.PROFILE,
        "entity_id": "network",
        "index": ["saved scorecard"],
        "grid_code": {"id": "x", "title": "EU RfG"},
        "rows": [row],
        "unsaved_edits": False,
    }
    text = "\n".join(R.notes(raw, str))
    assert row["source"].startswith("The ramp limit could not be read: ")
    assert f"is not checked. {row['source']}" in text
    assert "an input is missing" not in text


# ── Mutant kills from the second run ──


def test_a_failed_sidecar_write_outside_the_basis_is_the_os_error(hub, monkeypatch):
    _, d = hub

    def fail(*_a, **_k):
        raise OSError("disk full")

    monkeypatch.setattr(L, "_write", fail)
    with pytest.raises(OSError):
        L.set_limit(d, "oscillation", value=2.0, source="datasheet", note="")


_TPL_ROWS = [
    {"item": "connection_ramp", "value": 4.0, "unit": "MW/min", "source": "assumed"},
    {"item": "oscillation", "value": 1.0, "unit": "%", "source": "assumed"},
]


def test_with_no_legacy_ramp_the_template_ramp_row_is_untouched(hub):
    _, d = hub
    L.set_limit(d, "oscillation", value=2.0, source="datasheet", note="")
    out = L.with_user_limits({"ledger": list(_TPL_ROWS)}, d)
    assert out["ledger"][0] == _TPL_ROWS[0]
    assert out["ledger"][1]["value"] == 2.0 and "problem" not in out["ledger"][1]


def test_a_legacy_ramp_touches_only_the_ramp_row_and_skips_non_dict_rows(hub):
    _, d = hub
    _legacy(d)
    out = L.with_user_limits({"ledger": ["junk", *_TPL_ROWS]}, d)
    assert out["ledger"][0] == "junk"
    assert out["ledger"][2] == _TPL_ROWS[1]
    assert out["ledger"][1]["problem"] == LEGACY_FLOW


def test_an_unreadable_metadata_file_refuses_the_ramp_save(hub):
    _, d = hub
    (d / "metadata.json").write_text("{not json")
    with pytest.raises(study_chain.StudyChainStoreError):
        study_chain.stored_basis(d)
    with pytest.raises(L.LimitError) as err:
        L.set_limit(d, "connection_ramp", value=5.0, source="datasheet", note="")
    assert err.value.kind == "ramp_limit_unwritable"


# ── GK A Q1/Q2 (#2889) ──


def test_user_limits_reads_the_basis_note_or_none_for_a_cited_override(hub):
    """grid_limits :261: an override with no sidecar entry takes the basis's note; a code-sourced
    one (a cite, no note) reads an empty note, never "None"."""
    _, d = hub
    study_chain.override_criterion(d, "poc_ramp", 6.5, "offer letter")
    entry = L.user_limits(d, study_chain.study_basis(d))["connection_ramp"]
    assert (entry["value"], entry["source"], entry["note"]) == (
        6.5,
        "assumed",
        "offer letter",
    )
    basis = study_chain.study_basis(d)["basis"]
    cited = {
        "value": 6.0,
        "unit": "MW/min",
        "pass_rule": "<=",
        "source": "code",
        "cite": "SAGC (May 2026) §4",
    }
    study_chain.store_basis(
        d, {**basis, "criteria": {**basis["criteria"], "poc_ramp": cited}}
    )
    view = study_chain.study_basis(d)
    assert "poc_ramp" in view["overridden"]
    assert L.user_limits(d, view)["connection_ramp"]["note"] == ""


def test_a_sidecar_entry_without_a_value_keeps_its_own_note(hub):
    _, d = hub
    L.set_limit(d, "connection_ramp", value=6.0, source="datasheet", note="table 2")
    entry = L.user_limits(d, study_chain.study_basis(d))["connection_ramp"]
    assert (entry["value"], entry["source"], entry["note"]) == (
        6.0,
        "datasheet",
        "table 2",
    )


def test_a_ramp_rollback_keeps_an_edit_to_another_criterion(hub, monkeypatch):
    """GK A Q2: the rollback puts back only poc_ramp; an edit to another criterion made meanwhile stays."""
    _, d = hub
    real = L._write

    def edit_then_fail(*_a, **_k):
        study_chain.override_criterion(d, "thd", 4.0, "a concurrent edit")
        raise OSError("disk full")

    monkeypatch.setattr(L, "_write", edit_then_fail)
    with pytest.raises(L.LimitError):
        L.set_limit(d, "connection_ramp", value=9.0, source="datasheet", note="new")
    monkeypatch.setattr(L, "_write", real)
    view = study_chain.study_basis(d)
    assert view["overridden"] == ["thd"]
    assert view["basis"]["criteria"]["thd"]["value"] == 4.0
    assert view["basis"]["criteria"]["poc_ramp"]["value"] == 4.0
