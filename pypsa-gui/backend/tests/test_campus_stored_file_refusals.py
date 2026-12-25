# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""A stored campus file, asset library or grid-code profile that cannot be read
(a project bundle's files are not checked at import) never gives a server
error: a read answers without it, an action refuses it with a short text."""

import re

import pytest
import yaml
from fastapi import HTTPException

import main
from db.models import User
from harness import campus_cards, edit_card_campus
from services import campus_electrical_service as ce
from services import campus_grid_code_service as gc
from services import campus_island_cuts as cuts
from services import campus_island_tuning as tuning
from services import control_strategy, project_registry
from services.grid_compliance import tracker
from services.solver import island
from tests.test_campus_electrical_service import hub_network

UNREADABLE = {
    "brackets": "a: " + "[" * 1000 + "]" * 1000,
    "digits": "a: " + "9" * 5000,
    "self": "a: &a [*a]",
    "date": "a: 2030-02-31",
    "syntax": "a: [",
    "bool": "a: !!bool x",
    "int": "a: !!int ''",
    "timestamp": "a: !!timestamp x",
    "20,000 brackets": "a: " + "[" * 20_000 + "]" * 20_000,
    "surrogate": 'a: {"b\\ud800": 1}',
}
#: Stored files that are no UTF-8 text.
NO_TEXT = {"bytes": b"a: \xff\xfe\xe9", "utf-16": "campus: {}".encode("utf-16")}
STORED = {**UNREADABLE, **NO_TEXT}
ODD = {
    **STORED,
    "list": "[1, 2]",
    "no campus": "a: 1",
    "campus list": "campus: [1]",
}
BASE = "/api/campus-electrical/{name}"
IDS = {"document_id": "0" * 64, "profile_id": "mine", "index": "0"}


def raw(text) -> bytes:
    return text if isinstance(text, bytes) else text.encode()


@pytest.fixture
def hub(client, _auth_db, seeded_identity):
    """A project with a campus file, and that folder."""
    _engine, session_local = _auth_db
    with session_local() as db:
        row = project_registry.create_root(
            db, db.get(User, seeded_identity["user_id"]), "Hub"
        )
        hub_network().export_to_netcdf(
            str(project_registry.ensure_project_dir(row) / "network.nc")
        )
        ce.draft(row)
        gc.new_draft(row, "mine", "Mine")
        yield row, ce.campus_dir(row)


def reads(client):
    """``{path: (status, length)}`` of every GET of the campus routes."""
    out = {}
    for path, ops in main.app.openapi()["paths"].items():
        if path.startswith(BASE) and "get" in ops:
            url = re.sub(
                r"\{(\w+)\}",
                lambda m: "Hub" if m[1] == "name" else IDS.get(m[1], "x"),
                path,
            )
            r = client.get(url)
            out[path] = (r.status_code, len(r.text))
    return out


def assert_no_server_error(answers):
    assert len(answers) > 25
    assert {
        p: a for p, a in answers.items() if a[0] >= 500 or a[0] >= 400 and a[1] > 1500
    } == {}


def test_every_read_answers_with_an_odd_stored_file(client, hub):
    row, d = hub
    ce.run(row, {"k": 1})
    good = (d / ce.CAMPUS_FILE).read_text()
    assert client.get("/api/campus-electrical/Hub").json()["stale"] is False
    for name, text in ODD.items():
        (d / ce.CAMPUS_FILE).write_bytes(raw(text))
        assert_no_server_error(reads(client))
        state = client.get("/api/campus-electrical/Hub").json()
        assert state["campus_yaml"] == raw(text).decode(errors="replace"), (
            name
        )  # shown, so the user can correct it
        assert state["stale"] is True, name
    (d / ce.CAMPUS_FILE).write_text(good)
    for name in ("digits", "syntax", "list", *NO_TEXT):
        (d / ce.LIBRARY_FILE).write_bytes(raw(ODD[name]))
        assert_no_server_error(reads(client))


@pytest.mark.parametrize("text", [*STORED.values(), "[1, 2]"], ids=[*STORED, "list"])
def test_a_stored_grid_code_that_cannot_be_read_is_refused(client, hub, text):
    row, _ = hub
    for f in (gc._drafts(row) / "mine.yaml", gc.codes_dir(row) / "mine.yaml"):
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(raw(text))
    assert_no_server_error(reads(client))
    for method, path in [
        ("get", "drafts/mine"),
        ("get", "published/mine"),
        ("post", "drafts/mine/publish"),
    ]:
        r = client.request(
            method,
            f"/api/campus-electrical/Hub/grid-codes/{path}",
            json={} if method == "post" else None,
        )
        assert r.status_code == 422, path
        assert "grid-code profile mine " in r.json()["detail"]
        assert len(r.text) < 1000
    r = client.post(
        "/api/campus-electrical/Hub/grid-codes/drafts/mine/confirm", json={"limit": "x"}
    )
    assert r.status_code == 422
    assert "grid-code profile mine " in r.json()["detail"]


@pytest.mark.parametrize("text", ODD.values(), ids=ODD)
def test_draft_again_replaces_a_stored_file_that_cannot_be_read(client, hub, text):
    _row, d = hub
    good = (d / ce.CAMPUS_FILE).read_text()
    (d / ce.CAMPUS_FILE).write_bytes(raw(text))
    r = client.post("/api/campus-electrical/Hub/draft", json={"overwrite": True})
    assert r.status_code == 200, r.text
    assert (d / ce.CAMPUS_FILE).read_text() == good


@pytest.mark.parametrize(
    "action",
    [lambda row: ce.run(row, {"k": 1}), cuts.refresh_ratings],
    ids=["run", "refresh"],
)
@pytest.mark.parametrize("text", STORED.values(), ids=STORED)
def test_an_action_refuses_a_stored_file_that_cannot_be_read(hub, action, text):
    row, d = hub
    (d / ce.CAMPUS_FILE).write_bytes(raw(text))
    with pytest.raises(HTTPException) as exc:
        action(row)
    assert exc.value.status_code == 422
    assert "the campus file cannot be read" in exc.value.detail
    assert len(exc.value.detail) < 1000


@pytest.mark.parametrize("text", STORED.values(), ids=STORED)
def test_the_frequency_of_a_stored_file_that_cannot_be_read_is_refused(hub, text):
    row, d = hub
    (d / ce.CAMPUS_FILE).write_bytes(raw(text))
    with pytest.raises(island.IslandRefusal, match="so its f_hz cannot be read") as exc:
        island.campus_f_hz(project_registry.project_dir(row))
    assert len(str(exc.value)) < 1000


@pytest.mark.parametrize("text", UNREADABLE.values(), ids=UNREADABLE)
def test_a_save_over_http_refuses_a_text_that_cannot_be_read(client, hub, text):
    for path in ("campus", "library", "grid-codes/drafts/mine"):
        r = client.put(f"/api/campus-electrical/Hub/{path}", json={"yaml": text})
        assert r.status_code == 422, path
        assert len(r.text) < 1500


def test_a_bus_name_that_cannot_be_written_is_refused_over_http(client, hub):
    _row, d = hub
    text = 'campus:\n  buses: {"b\\ud800": {}}\n  pcc: {bus: PCC}\n  units: {L: {}}\n'
    r = client.put("/api/campus-electrical/Hub/campus", json={"yaml": text})
    assert r.status_code == 422
    assert (
        "line 2: a text holds a character that cannot be written" in r.json()["detail"]
    )


@pytest.mark.parametrize("text", STORED.values(), ids=STORED)
def test_the_other_readers_of_a_stored_file_do_not_fail(hub, text):
    row, d = hub
    (d / ce.CAMPUS_FILE).write_bytes(raw(text))
    # A card shows the text it could read, with a mark for each other byte.
    shown = {"a": "\ufffd" * 3} if text == NO_TEXT["bytes"] else {}
    assert campus_cards._load(campus_cards.campus_text(row)) == shown
    assert edit_card_campus._stored_campus(row) is None
    assert tuning.card_readback(row, [{}]) == [None]
    with pytest.raises(tracker.GridComplianceError) as exc:
        tracker._model_set(raw(text), "network")
    assert tracker.UNREADABLE in str(exc.value.__dict__)


@pytest.mark.parametrize("text", STORED.values(), ids=STORED)
def test_an_upload_is_refused_when_the_stored_campus_cannot_be_read(client, hub, text):
    _row, d = hub
    (d / ce.CAMPUS_FILE).write_bytes(raw(text))
    for path, name, content, data, kind in [
        (
            "background-harmonics",
            "m.csv",
            "order,u_h_pct_p95\n5,1.0\n",
            {"source": "survey", "measured_on": "2026-01-01"},
            "campus_background_no_campus",
        ),
        (
            "contingency-list",
            "tso.csv",
            "contingency_id,element\nC1,L1\n",
            {},
            "campus_contingency_list_no_campus",
        ),
    ]:
        r = client.put(
            f"/api/campus-electrical/Hub/{path}",
            files={"file": (name, content)},
            data=data,
        )
        assert r.status_code == 422, path
        assert r.json()["detail"]["error_kind"] == kind
        assert len(r.text) < 1000


def nested():
    """A list of lists of lists."""
    v = ["0123456789"] * 10
    for _ in range(2):
        v = [v] * 10
    return v


@pytest.mark.parametrize(
    "wrong",
    [nested(), 10**400, ["assumed"], {"value": 1.0, "source": nested()}],
    ids=["nested", "number", "list", "source"],
)
def test_a_save_over_http_names_the_wrong_field(client, hub, wrong):
    _row, d = hub
    campus = yaml.safe_load((d / ce.CAMPUS_FILE).read_text())
    campus["campus"]["pcc"]["vm_pu"] = wrong
    library = yaml.safe_load(ce.cs.ASSET_LIBRARY_PATH.read_text())
    library["discount_rate"] = wrong
    code = ce.cs.load_grid_code("eu_rfg_dcc_ce")
    code["voltage_bands"][0]["source"] = wrong
    for path, spec, field in [
        ("campus", campus, "vm_pu"),
        ("library", library, "discount_rate"),
        ("grid-codes/drafts/mine", code, "voltage_bands[0]"),
    ]:
        r = client.put(
            f"/api/campus-electrical/Hub/{path}", json={"yaml": yaml.safe_dump(spec)}
        )
        assert r.status_code == 422, (path, r.text[:300])
        assert field in r.json()["detail"]
        assert len(r.text) < 1500


def test_a_long_refusal_is_clipped_where_it_is_wrapped(hub, monkeypatch):
    row, _d = hub

    def refuse(*_a, **_k):
        raise ce.ContractError("start " + "x" * 100_000 + " end")

    texts = [
        control_strategy._unreadable(ce.ContractError("x" * 100_000)).detail["message"],
        control_strategy._rerun_failed(ce.ContractError("x" * 100_000)).detail[
            "message"
        ],
    ]
    monkeypatch.setattr(ce.cs, "units_by_pypsa_name", refuse)
    with pytest.raises(HTTPException) as exc:
        cuts.refresh_ratings(row)
    assert exc.value.detail.startswith("refreshing the ratings: start ")
    texts.append(exc.value.detail)
    monkeypatch.setattr(control_strategy.island_schema, "ffr_sizing", refuse)
    with pytest.raises(HTTPException) as exc:
        control_strategy._new_block(
            "BESS", {"p_mw": 10.0}, {}, {"mode": "gfl_fw"}, 5.0, []
        )
    assert exc.value.detail.startswith("unit BESS: start ")
    texts.append(exc.value.detail)
    assert all(3000 < len(t) < 4200 for t in texts)
