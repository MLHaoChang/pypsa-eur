"""project-io 05 S2: the preview's suggestions are accepted or skipped, and the
accepted ones are applied in the same all-or-nothing import (GK B Q1-Q8)."""

from __future__ import annotations

import json

import pypsa
import pytest

from tests import test_model_import as _mi
from tests.test_model_import import _dir, _files, _kind, _preview

# The import tests' fixtures, shared as module names so pytest finds them here.
fake = _mi.fake
store = _mi.store

SUGGEST = ("m.fake", b"suggest")


def _import(client, *named, sha, accepted=None, raw=None, name="Suggested"):
    data = {"expected_sha256": sha, "name": name}
    if raw is not None:
        data["accepted"] = raw
    elif accepted is not None:
        data["accepted"] = json.dumps(accepted)
    return client.post("/api/model-import/import", files=_files(*named), data=data)


def _ids(body):
    by = {(s["target"], s["parameter"]): s for s in body["suggestions"]}
    return (
        by[("G1", "minimum stable level")],
        by[("G2", "ramp limit")],
        by[("S1", "standing loss")],
    )


def _network(session_local, project_id):
    n = pypsa.Network()
    n.import_from_netcdf(str(_dir(session_local, project_id) / "network.nc"))
    return n


def test_the_preview_gives_each_suggestion_an_id_and_whether_it_applies(
    client, fake, store
):
    body = _preview(client, SUGGEST).json()
    g1, ramp, loss = _ids(body)
    assert g1["applicable"] and loss["applicable"] and not ramp["applicable"]
    assert len({g1["id"], ramp["id"], loss["id"]}) == 3
    assert all(len(s["id"]) == 16 for s in (g1, ramp, loss))
    # The same bytes give the same ids (Q3); the preview applies nothing.
    assert [s["id"] for s in _preview(client, SUGGEST).json()["suggestions"]] == [
        s["id"] for s in body["suggestions"]
    ]
    assert body["applied"] == []
    assert store()[0] == []


def test_an_accepted_suggestion_is_applied_and_recorded(client, _auth_db, fake, store):
    _, session_local = _auth_db
    body = _preview(client, SUGGEST).json()
    g1, ramp, loss = _ids(body)
    skipped_baseline = _import(
        client, SUGGEST, sha=body["sha256"], name="Nothing accepted"
    )
    assert skipped_baseline.status_code == 201, skipped_baseline.text
    r = _import(client, SUGGEST, sha=body["sha256"], accepted=[g1["id"]])
    assert r.status_code == 201, r.text
    n = _network(session_local, r.json()["project_id"])
    base = _network(session_local, skipped_baseline.json()["project_id"])
    # Q7: only the named generator's two values changed.
    assert n.generators.loc["G1", "p_min_pu"] == 0.4 and bool(
        n.generators.loc["G1", "committable"]
    )
    assert not bool(base.generators.loc["G1", "committable"])
    # Q8: Expert's provenance marks the accepted values as the user's choice, with the source.
    from services.asset_schema import provenance

    marked = provenance.get(n, "Generator", "G1")
    assert set(marked) == {"p_min_pu", "committable"}
    assert marked["p_min_pu"]["status"] == "customised"
    assert (
        marked["p_min_pu"]["source"]
        == "Fake Min Stable (suggestion accepted at import)"
    )
    assert provenance.get(base, "Generator", "G1") == {}
    for frame in ("generators", "storage_units", "buses", "lines"):
        mine, theirs = getattr(n, frame), getattr(base, frame)
        if frame == "generators":
            mine, theirs = mine.drop(index="G1"), theirs.drop(index="G1")
        assert mine.equals(theirs), frame
    for frame in ("generators_t", "storage_units_t"):
        mine, theirs = getattr(n, frame), getattr(base, frame)
        assert set(mine) == set(theirs), frame
        for attr in mine:
            assert mine[attr].equals(theirs[attr]), (frame, attr)
    # Q4/Q8: the stored report keeps what was applied, what it replaced, and what was skipped.
    stored = json.loads(
        (_dir(session_local, r.json()["project_id"]) / "import_report.json").read_text()
    )
    (applied,) = stored["report"]["applied"]
    assert applied["suggestion"]["change"]["name"] == "G1"
    assert applied["suggestion"]["source"] == "Fake Min Stable"
    assert applied["before"] == {"p_min_pu": 0.0, "committable": False}
    assert [u["source_item"] for u in applied["resolved_unmapped"]] == [
        "Generator G1 (Min Stable)"
    ]
    assert "Generator G1 (Min Stable)" not in [
        u["source_item"] for u in stored["report"]["unmapped"]
    ]
    assert stored["accepted"] == [g1["id"]]
    assert stored["skipped"] == [loss["id"]]
    assert [s["target"] for s in stored["report"]["suggestions"]] == ["G2", "S1"]
    assert r.json()["applied"][0]["suggestion"]["target"] == "G1"
    assert store()[2] == []


def test_nothing_accepted_applies_nothing(client, _auth_db, fake, store):
    _, session_local = _auth_db
    body = _preview(client, SUGGEST).json()
    for raw in (None, "", "  ", "[]"):
        r = _import(client, SUGGEST, sha=body["sha256"], raw=raw, name=f"None {raw!r}")
        assert r.status_code == 201, r.text
        stored = json.loads(
            (
                _dir(session_local, r.json()["project_id"]) / "import_report.json"
            ).read_text()
        )
        assert stored["report"]["applied"] == [] and stored["accepted"] == []
        assert len(stored["skipped"]) == 2
        assert (
            _network(session_local, r.json()["project_id"]).generators.loc[
                "G1", "p_min_pu"
            ]
            == 0
        )


def test_an_id_the_files_no_longer_make_is_a_409(client, fake, store):
    before = store()
    old = _preview(client, SUGGEST).json()
    g1 = _ids(old)[0]
    # The fixture is edited between preview and import: its suggestion's value changes.
    edited = ("m.fake", b"suggest2")
    sha = _preview(client, edited).json()["sha256"]
    r = _import(client, edited, sha=sha, accepted=[g1["id"]])
    assert r.status_code == 409 and _kind(r) == "import_suggestion_changed"
    assert r.json()["detail"]["message"] == (
        "The suggestions changed after this preview. Preview again to choose again."
    )
    assert store() == before


def test_an_advice_only_id_is_refused_with_its_own_reason(client, fake, store):
    before = store()
    body = _preview(client, SUGGEST).json()
    g1, ramp, _ = _ids(body)
    r = _import(client, SUGGEST, sha=body["sha256"], accepted=[g1["id"], ramp["id"]])
    assert r.status_code == 422 and _kind(r) == "import_suggestion_refused"
    assert "advice only" in r.json()["detail"]["message"]
    assert store() == before


def test_a_value_out_of_the_app_s_range_is_refused(client, fake, store):
    before = store()
    body = _preview(client, SUGGEST).json()
    g1, _, loss = _ids(body)
    r = _import(client, SUGGEST, sha=body["sha256"], accepted=[g1["id"], loss["id"]])
    assert r.status_code == 422 and _kind(r) == "import_suggestion_refused"
    assert (
        "S1" in r.json()["detail"]["message"]
        and "at most 1" in r.json()["detail"]["message"]
    )
    assert store() == before


def test_a_value_the_engine_refuses_at_apply_is_refused_and_nothing_is_made(
    client, fake, store
):
    # 0.4 passes the app's range check, but G1 also has a time-varying p_min_pu,
    # so apply_suggestions refuses (the static value would be ignored).
    before = store()
    shadowed = ("m.fake", b"shadowed")
    body = _preview(client, shadowed).json()
    g1, _, _ = _ids(body)
    r = _import(client, shadowed, sha=body["sha256"], accepted=[g1["id"]])
    assert r.status_code == 422 and _kind(r) == "import_suggestion_refused", r.text
    message = r.json()["detail"]["message"]
    assert "G1" in message and "p_min_pu" in message
    assert store() == before


def test_an_accepted_suggestion_carries_the_assumed_row_it_resolves(
    client, _auth_db, fake, store
):
    _, session_local = _auth_db
    named = ("m.fake", b"suggest3")
    body = _preview(client, named).json()
    g1, _, _ = _ids(body)
    r = _import(client, named, sha=body["sha256"], accepted=[g1["id"]])
    assert r.status_code == 201, r.text
    stored = json.loads(
        (_dir(session_local, r.json()["project_id"]) / "import_report.json").read_text()
    )
    (applied,) = stored["report"]["applied"]
    assert [(a["asset"], a["parameter"]) for a in applied["resolved_assumed"]] == [
        ("Generator G1", "Unit commitment")
    ]
    assert ("Generator G1", "Unit commitment") not in [
        (a["asset"], a["parameter"]) for a in stored["report"]["assumed"]
    ]
    assert ("Line North-South", "Thermal rating") in [
        (a["asset"], a["parameter"]) for a in stored["report"]["assumed"]
    ]


@pytest.mark.parametrize(
    "raw",
    [
        "not json",
        '{"a": 1}',
        "[1]",
        '["short"]',
        '["0123456789abcdef", "0123456789abcdef"]',
        json.dumps(["0123456789abcdef"] * 2),
        json.dumps([f"{i:016x}" for i in range(501)]),
        "[NaN]",
    ],
)
def test_unreadable_choices_are_a_422_never_none_accepted(client, fake, store, raw):
    before = store()
    body = _preview(client, SUGGEST).json()
    r = _import(client, SUGGEST, sha=body["sha256"], raw=raw)
    assert r.status_code == 422 and _kind(r) == "import_suggestions_invalid", r.text
    assert store() == before


def test_a_real_duplicate_is_refused_not_merged(client, fake, store):
    body = _preview(client, SUGGEST).json()
    g1 = _ids(body)[0]
    r = _import(client, SUGGEST, sha=body["sha256"], accepted=[g1["id"], g1["id"]])
    assert r.status_code == 422 and _kind(r) == "import_suggestions_invalid"
    assert "twice" in r.json()["detail"]["message"]


def test_exactly_the_cap_is_read_and_checked_not_refused_as_too_many(
    client, fake, store
):
    body = _preview(client, SUGGEST).json()
    ids = [f"{i:016x}" for i in range(500)]
    r = _import(client, SUGGEST, sha=body["sha256"], accepted=ids)
    # Read as 500 ids, none of which this import makes: a changed preview, not a 422.
    assert r.status_code == 409 and _kind(r) == "import_suggestion_changed"
