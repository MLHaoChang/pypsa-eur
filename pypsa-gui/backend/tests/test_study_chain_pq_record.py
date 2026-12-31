# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa: F811 -- imported shared fixtures.
"""DC chain 46c: the power-quality check record. It is not a stage: it is
stored beside the stage records, never pinned by one, and reads current only
while the live check's fingerprint equals the one it pinned."""

from __future__ import annotations

import json

import pytest

from services import project_meta, study_chain
from services.study_chain import basis as B
from services.study_chain import pq_record as PR
from services.study_chain import pq_view as P
from services.study_chain import record as R
from tests.test_study_chain_pq_view import (  # noqa: F401 - fixtures
    _dc_network,
    _network,
    project,
    run,
)


def _meta(project_dir):
    return json.loads((project_dir / "metadata.json").read_text())


def _recorded(project_dir, n=None):
    out = P.checked(project_dir, n if n is not None else _network(), None)[0]
    PR.write(project_dir, PR.build_record(out))
    return out


# ── the record ───────────────────────────────────────────────────────────────


def test_the_record_pins_the_verdict_fingerprint_criteria_and_gaps(project):
    out = P.checked(project, _network(), None)[0]
    rec = PR.build_record(out)
    assert rec["verdict"] == out["verdict"]
    assert rec["inputs"] == {"check": out["fingerprint"]}
    assert rec["criteria_judged"] == out["criteria_judged"]
    assert [a["key"] for a in rec["assumptions"]] == [
        g["key"] for g in out["data_gaps"]
    ]
    assert all(
        a["provenance"] == "assumed" and a["moves_result"] is True
        for a in rec["assumptions"]
    )
    assert PR.validate(rec) == rec


def test_it_is_stored_beside_the_stage_records_never_as_one(project):
    _recorded(project)
    stored = _meta(project)[study_chain.META_KEY]
    assert stored["schema_version"] == R.SCHEMA_VERSION
    assert stored["records"] == {}
    assert set(stored[PR.CHECKS_KEY]) == {PR.CHECK}
    assert PR.CHECK not in R.STAGES


def test_recording_leaves_every_stage_and_pin_byte_identical(project):
    """The load stage and a stage downstream of it are recorded first, so a
    check that wrote into the load record or moved a pin would show here."""
    study_chain.record_stage(project, "inputs")
    for stage in ("load", "time_base"):
        study_chain.record_stage(project, stage, network_fingerprint="net-1")
    study_chain.record_stage(project, "report", status=R.SKIPPED, reason="test")
    before = study_chain.chain_state(project)["stages"]
    stored = _meta(project)[study_chain.META_KEY]["records"]
    assert {"load", "time_base"} <= set(stored)
    assert stored["time_base"]["inputs"]["upstream"]["load"]
    _recorded(project)
    assert study_chain.chain_state(project)["stages"] == before
    assert _meta(project)[study_chain.META_KEY]["records"] == stored


def test_a_stage_record_written_later_keeps_the_check_record(project):
    _recorded(project)
    kept = _meta(project)[study_chain.META_KEY][PR.CHECKS_KEY]
    study_chain.record_stage(project, "inputs")
    assert _meta(project)[study_chain.META_KEY][PR.CHECKS_KEY] == kept


def test_a_basis_write_keeps_the_check_record(project):
    _recorded(project)
    kept = _meta(project)[study_chain.META_KEY][PR.CHECKS_KEY]
    study_chain.override_criterion(project, "thd", 1.0, "test: tighter")
    assert _meta(project)[study_chain.META_KEY][PR.CHECKS_KEY] == kept


def test_a_store_that_cannot_be_read_is_not_overwritten(project):
    out = P.checked(project, _network(), None)[0]
    project_meta.update_key(
        project, study_chain.META_KEY, lambda _: {"schema_version": 99}
    )
    with pytest.raises(study_chain.StudyChainStoreError):
        PR.write(project, PR.build_record(out))
    assert _meta(project)[study_chain.META_KEY] == {"schema_version": 99}


def test_a_checks_entry_that_is_not_an_object_is_not_overwritten(project):
    project_meta.update_key(
        project,
        study_chain.META_KEY,
        lambda _: {"schema_version": R.SCHEMA_VERSION, "records": {}, "checks": []},
    )
    out = P.checked(project, _network(), None)[0]
    with pytest.raises(study_chain.StudyChainStoreError):
        PR.write(project, PR.build_record(out))


def test_the_guard_runs_under_the_lock_and_its_refusal_writes_nothing(project):
    out = P.checked(project, _network(), None)[0]

    def moved(stored):
        raise PR.InputsMoved("moved")

    with pytest.raises(PR.InputsMoved):
        PR.write(project, PR.build_record(out), guard=moved)
    assert PR.read(project) == (None, None)


@pytest.mark.parametrize(
    "bad",
    [
        {},
        {"verdict": "maybe"},
        "a string",
    ],
)
def test_validate_refuses_a_record_of_the_wrong_shape(project, bad):
    out = P.checked(project, _network(), None)[0]
    rec = PR.build_record(out)
    raw = bad if not isinstance(bad, dict) or not bad else dict(rec, **bad)
    with pytest.raises(PR.CheckRecordError):
        PR.validate(raw)


@pytest.mark.parametrize(
    "drop", ["verdict", "inputs", "criteria_judged", "assumptions", "recorded_at"]
)
def test_validate_refuses_a_record_missing_a_field(project, drop):
    rec = PR.build_record(P.checked(project, _network(), None)[0])
    with pytest.raises(PR.CheckRecordError):
        PR.validate({k: v for k, v in rec.items() if k != drop})


def test_validate_refuses_a_blank_fingerprint(project):
    rec = PR.build_record(P.checked(project, _network(), None)[0])
    with pytest.raises(PR.CheckRecordError):
        PR.validate(dict(rec, inputs={"check": ""}))


# ── its state ────────────────────────────────────────────────────────────────


def test_no_record_reads_none(project):
    assert P.build(project, _network(), None)["record_state"] == PR.NONE
    assert P.build(project, _network(), None)["recorded"] is False


def test_a_fresh_record_reads_current_and_recorded(project):
    _recorded(project)
    out = P.build(project, _network(), None)
    assert out["record_state"] == PR.CURRENT and out["recorded"] is True


def test_a_spectrum_saved_on_the_network_reads_stale(project):
    _recorded(project, _dc_network())
    out = P.build(project, _dc_network(it="5: 3"), None)
    assert out["record_state"] == PR.STALE and out["recorded"] is False


def test_a_tightened_basis_limit_reads_stale(project):
    _recorded(project)
    study_chain.override_criterion(project, "thd", 0.5, "test: tighter")
    assert P.build(project, _network(), None)["record_state"] == PR.STALE


def test_a_moved_window_input_reads_stale(project):
    _recorded(project)
    assert P.build(project, _network(), "Europe/Berlin")["record_state"] == PR.STALE


def test_a_record_of_the_wrong_shape_reads_stale(project):
    _recorded(project)
    project_meta.update_key(
        project,
        study_chain.META_KEY,
        lambda s: {**s, "checks": {PR.CHECK: {"verdict": "pass"}}},
    )
    assert P.build(project, _network(), None)["record_state"] == PR.STALE


def test_an_unreadable_store_reads_none(project):
    _recorded(project)
    project_meta.update_key(project, study_chain.META_KEY, lambda _: "not an object")
    got = PR.read(project)
    assert got[0] is None and got[1] != PR.SHAPE_PROBLEM
    assert PR.state(got, "any") == PR.NONE


@pytest.mark.parametrize(
    "stored, live, want",
    [
        (None, "a", PR.NONE),
        (None, None, PR.NONE),
        ("bad", "a", PR.STALE),
        ("bad", None, PR.STALE),
        ("a", None, PR.UNKNOWN),
        ("a", "a", PR.CURRENT),
        ("a", "b", PR.STALE),
    ],
)
def test_state_is_four_valued_and_never_current_without_a_live_fingerprint(
    project, stored, live, want
):
    rec = PR.build_record(P.checked(project, _network(), None)[0])
    record = None if stored is None else dict(rec, inputs={"check": stored})
    problem = PR.SHAPE_PROBLEM if stored == "bad" else None
    assert PR.state((None if problem else record, problem), live) == want


def test_the_answer_keys_are_pinned(project):
    assert set(P.build(project, _network(), None)) == P.KEYS
    assert {"record_state", "recorded"} <= P.KEYS


# ── data gaps ────────────────────────────────────────────────────────────────


def test_the_recorded_gaps_join_the_projects_data_gaps(project):
    from services.study_chain import data_gaps

    assert not [
        r for r in data_gaps.project_rows(project) if r["key"].startswith("check:pq")
    ]
    out = _recorded(project)
    rows = [
        r for r in data_gaps.project_rows(project) if r["key"].startswith("check:pq")
    ]
    assert {r["key"] for r in rows} == {f"check:{g['key']}" for g in out["data_gaps"]}
    assert all(r["stage"] == "load" and r["provenance"] == "assumed" for r in rows)
    # the record's state is not compared here (no network): never counted as measured
    assert all(r["moves_result"] is None for r in rows)


def test_an_unreadable_check_record_is_a_named_data_gap_row(project):
    from services.study_chain import data_gaps

    _recorded(project)
    project_meta.update_key(
        project,
        study_chain.META_KEY,
        lambda s: {**s, "checks": {PR.CHECK: {"verdict": "pass"}}},
    )
    rows = data_gaps.project_rows(project)
    assert not [r for r in rows if r["key"].startswith("check:")]
    bad = [r for r in rows if r["key"] == "unreadable:power-quality check record"]
    assert len(bad) == 1 and bad[0]["stage"] == "load" and bad[0]["unreadable"]


def test_the_default_basis_still_judges_after_a_record(project):
    _recorded(project)
    assert B.validate(study_chain.study_basis(project)["basis"])


# ── the POST route ───────────────────────────────────────────────────────────

from routers.study_chain import PQ_INPUTS_MOVED, PQ_STORE_UNREADABLE  # noqa: E402
from tests.test_study_chain_pq_view import _open  # noqa: E402


def _post(client, api_project):
    return client.post(
        f"/api/projects/{api_project('pq_record')}/study-chain/power-quality/record"
    )


@pytest.fixture
def canned(project, monkeypatch):
    """The route's check is the test project's real check; each write is
    kept with its directory, through the real writer."""
    out = P.checked(project, _network(), None)
    monkeypatch.setattr(P, "checked", lambda d, n, tz: out)
    writes = []
    real = PR.write

    def spy(d, rec, *, guard=None):
        writes.append(d)
        return real(d, rec, guard=guard)

    monkeypatch.setattr(PR, "write", spy)
    return out[0], writes


def test_the_route_records_the_check_and_answers_it_current(
    client, api_project, monkeypatch, canned
):
    out, writes = canned
    _open(monkeypatch)
    r = _post(client, api_project)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["record_state"] == PR.CURRENT and body["recorded"] is True
    assert set(body) == P.KEYS and "criteria_judged" not in body
    rec, problem = PR.read(writes[0])
    assert problem is None and rec["inputs"]["check"] == out["fingerprint"]


def test_a_network_epoch_that_moved_before_the_write_is_409_and_nothing_stored(
    client, api_project, monkeypatch, canned
):
    _, writes = canned
    _open(monkeypatch)
    # _quiet_read before and after the check; the guard's own read sees it move
    epochs = iter([0, 0, 0])
    monkeypatch.setattr(study_chain, "_quiet", lambda ctx: next(epochs, 2))
    r = _post(client, api_project)
    assert r.status_code == 409
    assert r.json()["detail"] == PQ_INPUTS_MOVED
    assert PR.read(writes[0]) == (None, None)


def test_a_write_in_flight_at_the_guard_is_409(
    client, api_project, monkeypatch, canned
):
    _, writes = canned
    _open(monkeypatch)
    epochs = iter([0, 0])
    monkeypatch.setattr(study_chain, "_quiet", lambda ctx: next(epochs, None))
    r = _post(client, api_project)
    assert (
        r.status_code == 409 and r.json()["detail"]["error_kind"] == "pq_inputs_moved"
    )
    assert PR.read(writes[0]) == (None, None)


def test_an_input_moved_with_no_epoch_change_is_409(
    client, api_project, monkeypatch, canned
):
    """A REST edit moves no epoch: the guard's recomputed fingerprint catches
    a spectrum saved, a setting changed or a window regenerated mid-check."""
    out, writes = canned
    moved = (dict(out, fingerprint="moved"), "current")
    calls = iter([(out, "current")])
    monkeypatch.setattr(P, "checked", lambda d, n, tz: next(calls, moved))
    _open(monkeypatch)
    r = _post(client, api_project)
    assert r.status_code == 409 and r.json()["detail"] == PQ_INPUTS_MOVED
    assert PR.read(writes[0]) == (None, None)


@pytest.mark.parametrize(
    "refusal",
    [
        P.NotADataCentre("gone"),
        P.SettingsUnreadable("bad"),
        P.BasisUnreadable("bad"),
        P.pq_check.PqCheckError("refused"),
    ],
)
def test_a_check_that_no_longer_runs_at_the_guard_is_409(
    client, api_project, monkeypatch, canned, refusal
):
    out, writes = canned
    calls = iter([(out, "current")])

    def then_refused(d, n, tz):
        got = next(calls, None)
        if got is None:
            raise refusal
        return got

    monkeypatch.setattr(P, "checked", then_refused)
    _open(monkeypatch)
    r = _post(client, api_project)
    assert r.status_code == 409 and r.json()["detail"] == PQ_INPUTS_MOVED


def test_an_unreadable_store_is_409_in_fixed_words_and_kept(
    client, api_project, monkeypatch, canned
):
    _open(monkeypatch)
    real = PR.write

    def store_breaks_first(d, rec, *, guard=None):
        project_meta.update_key(
            d, study_chain.META_KEY, lambda _: {"schema_version": 99}
        )
        return real(d, rec, guard=guard)

    monkeypatch.setattr(PR, "write", store_breaks_first)
    r = _post(client, api_project)
    assert r.status_code == 409 and r.json()["detail"] == PQ_STORE_UNREADABLE


def test_a_write_in_flight_is_network_busy_and_nothing_stored(
    client, api_project, monkeypatch, canned
):
    _, writes = canned
    _open(monkeypatch)
    monkeypatch.setattr(study_chain, "_quiet", lambda ctx: None)
    r = _post(client, api_project)
    assert r.status_code == 409 and r.json()["detail"]["error_kind"] == "network_busy"
    assert writes == []


def test_the_record_route_on_a_closed_project_is_409(client, api_project, monkeypatch):
    monkeypatch.setattr(study_chain, "_resident", lambda name, key: None)
    r = _post(client, api_project)
    assert r.status_code == 409
    assert r.json()["detail"]["error_kind"] == "project_not_open"


def test_the_record_route_refuses_a_non_dc_project_by_kind(
    client, api_project, monkeypatch
):
    _open(monkeypatch)

    def boom(*a):
        raise P.NotADataCentre("x")

    monkeypatch.setattr(P, "checked", boom)
    r = _post(client, api_project)
    assert r.status_code == 409 and r.json()["detail"]["error_kind"] == "pq_not_dc"


def test_a_held_harness_refuses_the_record(client, api_project, monkeypatch, canned):
    from services import harness_locks

    name = api_project("pq_record")
    _open(monkeypatch)
    monkeypatch.setattr(harness_locks, "refuses", lambda uuid: True)
    r = client.post(f"/api/projects/{name}/study-chain/power-quality/record")
    assert r.status_code == 409 and r.json()["detail"]["error_kind"] == "project_locked"
    assert canned[1] == []


def test_another_org_cannot_record(api_project, other_org_client):
    name = api_project("pq_record")
    url = f"/api/projects/{name}/study-chain/power-quality/record"
    assert other_org_client.post(url).status_code == 404


# ── survivors of the first mutant run ────────────────────────────────────────


def _store(project_dir, value):
    project_meta.update_key(project_dir, study_chain.META_KEY, lambda _: value)


def test_a_check_record_under_a_store_of_another_schema_is_not_read(project):
    rec = PR.build_record(P.checked(project, _network(), None)[0])
    _store(project, {"schema_version": 99, "checks": {PR.CHECK: rec}})
    got = PR.read(project)
    assert got[0] is None and got[1] and got[1] != PR.SHAPE_PROBLEM


def test_checks_that_are_not_an_object_read_as_the_shape_problem(project):
    _store(project, {"schema_version": R.SCHEMA_VERSION, "records": {}, "checks": []})
    assert PR.read(project) == (None, PR.SHAPE_PROBLEM)


def test_checks_without_this_check_read_as_no_record(project):
    _store(project, {"schema_version": R.SCHEMA_VERSION, "records": {}, "checks": {}})
    assert PR.read(project) == (None, None)


def test_write_refuses_a_record_of_the_wrong_shape(project):
    with pytest.raises(PR.CheckRecordError):
        PR.write(project, {"verdict": "pass"})
    assert PR.read(project) == (None, None)


def test_merge_rows_without_a_check_record_has_no_check_rows():
    from services.study_chain import data_gaps

    assert not [
        r
        for r in data_gaps.merge_rows()
        if r["key"].startswith(("check:", "unreadable:power"))
    ]


def test_a_recorded_spectrum_gap_keeps_its_load_field_in_the_data_gaps(project):
    from services.study_chain import data_gaps

    _recorded(project, _dc_network())
    row = next(
        r
        for r in data_gaps.project_rows(project)
        if r["key"] == "check:pq:spectrum:cooling_drives"
    )
    assert row["fix"] == {
        "card": PR.CHECK,
        "section": "loads",
        "component": "Load",
        "entity": "cooling",
        "field": "harmonic_spectrum",
    }


def test_validate_refuses_a_fix_that_is_not_an_object_of_strings(project):
    rec = PR.build_record(P.checked(project, _dc_network(), None)[0])
    bad = dict(rec, assumptions=[dict(rec["assumptions"][0], fix={"entity": 3})])
    with pytest.raises(PR.CheckRecordError):
        PR.validate(bad)


def test_the_check_runs_again_under_the_metadata_lock_without_deadlock(project):
    """The route's guard recomputes the check while ``write`` holds the
    metadata lock: every read it makes is lock-free."""
    out = P.checked(project, _network(), None)[0]
    seen = []

    def guard(stored):
        seen.append(P.checked(project, _network(), None)[0]["fingerprint"])

    PR.write(project, PR.build_record(out), guard=guard)
    assert seen == [out["fingerprint"]]
    assert PR.read(project)[0]["inputs"]["check"] == out["fingerprint"]


def test_a_metadata_file_that_cannot_be_read_is_a_problem_never_no_record(project):
    (project / "metadata.json").write_text("{not json")
    got = PR.read(project)
    assert got[0] is None and got[1] and got[1] != PR.SHAPE_PROBLEM


def test_validate_refuses_a_fix_that_is_a_list(project):
    rec = PR.build_record(P.checked(project, _dc_network(), None)[0])
    bad = dict(rec, assumptions=[dict(rec["assumptions"][0], fix=["loads"])])
    with pytest.raises(PR.CheckRecordError):
        PR.validate(bad)


@pytest.mark.parametrize(
    "raised, detail",
    [
        (TimeoutError("busy"), project_meta.busy_detail()),
        (study_chain.StudyChainStoreError("unreadable"), PQ_STORE_UNREADABLE),
    ],
)
def test_a_lock_or_store_failure_in_the_recompute_keeps_its_own_409(
    client, api_project, monkeypatch, canned, raised, detail
):
    """Only the check's refusals mean the inputs moved; a busy lock or an
    unreadable store at the guard's recompute answers as itself."""
    out, writes = canned
    calls = iter([(out, "current")])

    def then_fails(d, n, tz):
        got = next(calls, None)
        if got is None:
            raise raised
        return got

    monkeypatch.setattr(P, "checked", then_fails)
    _open(monkeypatch)
    r = _post(client, api_project)
    assert r.status_code == 409 and r.json()["detail"] == detail
    assert PR.read(writes[0]) == (None, None)


def test_a_bug_in_the_recompute_is_not_read_as_moved_inputs(
    client, api_project, monkeypatch, canned
):
    out, _ = canned
    calls = iter([(out, "current")])

    def then_breaks(d, n, tz):
        got = next(calls, None)
        if got is None:
            raise KeyError("a bug")
        return got

    monkeypatch.setattr(P, "checked", then_breaks)
    _open(monkeypatch)
    with pytest.raises(KeyError):
        _post(client, api_project)


def test_a_context_replaced_during_the_check_writes_nothing(
    client, api_project, monkeypatch, canned
):
    _, writes = canned
    _open(monkeypatch)
    looks = []
    # Published while the read ran: false for the two looks of the read itself.
    monkeypatch.setattr(
        study_chain, "superseded", lambda ctx, since: looks.append(1) or len(looks) > 2
    )
    r = _post(client, api_project)
    assert r.status_code == 409
    assert r.json()["detail"] == PQ_INPUTS_MOVED
    assert PR.read(writes[0]) == (None, None)
