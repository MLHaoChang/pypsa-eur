# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""A study step that the site does not need reads "Does not apply", in every place that shows the steps (issue 78)."""

from __future__ import annotations

import json
import threading

import pytest

from services import flow_service, run_gates, run_profiles, study_chain
from services.reports import chapters
from services.study_chain import data_gaps, marking
from services.study_chain import record as R
from tests.test_study_chain_every_site import SITES, _call, site  # noqa: F401 - a fixture

WHY = "The project has no data-centre load."
CENTRE = pytest.mark.parametrize("site", ["eh_datacenter"], indirect=True)
OTHER = pytest.mark.parametrize("site", ["eh_microgrid"], indirect=True)


def _answer(told):
    """The tool's own answer, out of the frame the model reads it in."""
    return json.JSONDecoder().raw_decode(told[told.index("{") :])[0]


LEDGER = [{"key": "a", "item": "A", "value": 1}]
EDITED = [{"key": "a", "item": "A", "value": 2}]


def _record(stage, records=(), absent=(), **kw):
    reads = stage in R.READS_NETWORK and kw.get("status", R.DONE) == R.DONE
    return R.build_record(
        stage,
        **{
            "status": R.DONE,
            "network_fingerprint": "n" if reads else None,
            "ledger": LEDGER,
        }
        | kw,
        all_rows=stage == "inputs",
        records=dict(records),
        absent=absent,
    )


def _all(absent=(), load=False):
    """A record of every stage, each made after the ones before it; one of the load only when asked for."""
    made = {}
    for stage in R.STAGES:
        if stage != "load" or load:
            made[stage] = _record(stage, made, absent)
    return made


def _rows(records, applies=None, ledger=LEDGER, **kw):
    rows = R.evaluate(records, ledger, network_fingerprint="n", applies=applies, **kw)
    return {r["stage"]: r for r in rows}


# ── the rules of the chain ───────────────────────────────────────────────────


def test_a_chain_without_the_load_is_whole():
    rows = _rows(_all(["load"]), {"load": R.ABSENT})
    load = rows.pop("load")
    assert load["status"] == R.NOT_APPLICABLE and load["record"] is None
    assert {(r["status"], r["freshness"]) for r in rows.values()} == {("done", "fresh")}


def test_a_record_from_before_the_app_could_tell_says_so(tmp_path):
    """It reads out of date as it did, and waits for no step that the site does not have."""
    rows = _rows(_all(), {"load": R.ABSENT})
    assert "upstream:load:not_run" in rows["planning"]["stale_because"]
    row = {r["stage"]: r for r in marking.shown(tmp_path, list(rows.values()))}["planning"]  # fmt: skip
    assert row["status"] == R.OUT_OF_DATE
    assert "upstream:load:not_applicable" in row["stale_because"]
    assert "load" not in map(R.waits_on, row["stale_because"])
    words = chapters._because_words("upstream:load:not_applicable", R.STAGE_LABELS)
    assert words.endswith("“Load and load-side BESS” does not apply here")


def test_a_load_added_later_opens_the_step_and_dates_the_ones_after_it():
    rows = _rows(_all(["load"]), {})
    assert rows["load"]["status"] == R.NOT_RUN and "applies" not in rows["load"]
    after = {s for s in R.STAGES if "load" in R.UPSTREAM[s]}
    assert after
    for stage in after:
        assert rows[stage]["status"] == R.OUT_OF_DATE
        assert "upstream:load:not_run" in rows[stage]["stale_because"]
    # its own record, once made, is not what those stages were recorded with
    records = _all(["load"])
    records["load"] = _record("load", records)
    assert "upstream:load:changed" in _rows(records, {})["time_base"]["stale_because"]


def test_a_network_that_cannot_be_read_now_dates_nothing():
    rows = _rows(_all(["load"]), {"load": R.UNREAD})
    assert rows["load"]["status"] == R.NOT_RUN
    for stage in ("time_base", "planning", "dynamics", "report"):
        assert (rows[stage]["status"], rows[stage]["freshness"]) == ("done", "unknown")
    assert (rows["ram"]["status"], rows["ram"]["freshness"]) == ("done", "fresh")


@pytest.mark.parametrize("fact", [R.ABSENT, R.UNREAD])
def test_changed_inputs_reach_the_steps_past_the_one_that_does_not_apply(fact):
    records, applies = _all(["load"]), {"load": fact}
    rows = _rows(records, applies, ledger=EDITED)
    assert rows["time_base"]["stale_because"] == ["upstream:inputs:out_of_date"]
    rows = _rows({k: r for k, r in records.items() if k != "inputs"}, applies)
    assert rows["time_base"]["stale_because"] == ["upstream:inputs:not_run"]
    # made again on the changed rows: the step after it still holds the old ones
    records["inputs"] = _record("inputs", ledger=EDITED)
    rows = _rows(records, applies, ledger=EDITED)
    assert rows["inputs"]["status"] == R.DONE
    assert rows["time_base"]["stale_because"] == ["upstream:inputs:changed"]


def test_a_record_names_no_step_past_one_that_every_site_has():
    made = _record("dispatch", _all())
    made["inputs"]["upstream"]["inputs"] = "x"
    with pytest.raises(R.StageRecordError):
        R.validate(made)


def test_not_known_is_not_absent():
    rows = _rows(_all(["load"]), {"load": R.UNDECIDED})
    assert rows["load"]["status"] == R.NOT_RUN
    assert rows["time_base"]["status"] == R.OUT_OF_DATE


@pytest.mark.parametrize("load", [False, True], ids=["no record", "a record"])
@pytest.mark.parametrize("fact", [R.ABSENT, R.UNREAD, R.UNDECIDED])
@pytest.mark.parametrize(
    "ledger", [LEDGER, EDITED, None], ids=["same", "edited", "unread"]
)
def test_records_made_before_the_state_read_as_they_did(load, fact, ledger):
    records = _all(load=load)
    before = _rows(records, ledger=ledger)
    after = _rows(records, {"load": fact}, ledger=ledger)
    before.pop("load"), after.pop("load")
    assert after == before


def test_a_record_of_the_load_does_not_speak_where_it_does_not_apply():
    for stored in (_record("load"), {"stage": "load", "status": "x"}, 5):
        row = _rows({"load": stored}, {"load": R.ABSENT})["load"]
        assert (row["status"], row["record"], row["problem"]) == (
            R.NOT_APPLICABLE, None, None,
        )  # fmt: skip


def test_it_is_never_stored():
    with pytest.raises(R.StageRecordError):
        _record("load", status=R.NOT_APPLICABLE)


def test_only_an_open_stage_waits_for_the_check():
    """A stage that is done, or open for another reason, is not open because the app can't check now."""
    for status in R.STATUSES:
        for fact in (None, R.ABSENT, R.UNDECIDED, R.UNREAD):
            row = {"status": status} | ({"applies": fact} if fact else {})
            assert R.unread(row) is (status == R.NOT_RUN and fact == R.UNREAD)
    # recorded while the app could tell: the record speaks, not the doubt
    row = _rows(_all(load=True), {"load": R.UNDECIDED})["load"]
    assert row["status"] == R.DONE
    assert marking.covers(row) not in marking.APPLIES.values()


def test_a_step_that_could_not_be_compared_stays_so():
    """The load is known to be absent, but the ledger or the network cannot be read."""
    records, applies = _all(["load"]), {"load": R.ABSENT}
    rows = {r["stage"]: r for r in R.evaluate(records, LEDGER, applies=applies)}
    for stage in R.READS_NETWORK - {"load"}:
        assert (rows[stage]["status"], rows[stage]["freshness"]) == ("done", "unknown")


def test_a_damaged_store_says_so_and_not_that_it_does_not_apply():
    rows = _rows({}, {"load": R.ABSENT}, store_problem="broken")
    assert {r["status"] for r in rows.values()} == {R.UNREADABLE}


# ── one fact for every reader ────────────────────────────────────────────────


@pytest.mark.parametrize("site", SITES, indirect=True)
def test_every_reader_says_the_same_of_the_load(site):  # noqa: F811
    from services import site_facts

    has = site_facts.project_has_data_centre(site["folder"], site["ctx"].network)
    study_chain.record_stage(site["folder"], "inputs")
    said = site["client"].get(f"/api/projects/{site['name']}/study-chain").json()
    load = next(s for s in said["stages"] if s["stage"] == "load")
    err, _, gate = _call(site, "study_chain_gate", {"stage": "load"})
    assert err is None
    gate = _answer(gate)
    r = site["client"].get(f"/api/projects/{site['name']}/flow").json()
    items = {i["code"]: i for s in r["sections"] for i in s["items"]}
    item = items["study_chain_load"]
    # what a done stage covers stays on its own page, not in the list of open items
    inputs = next(s for s in said["stages"] if s["stage"] == "inputs")
    assert inputs["covers"] not in items["study_chain_inputs"]["message"]
    payload = chapters.study_stages_payload(said)
    noted = payload["stages"][1]
    limits = chapters.study_limitations_payload(payload)
    told = chapters.study_recommendations_payload(payload, limits, [])
    open_here = {x["stage"] for x in said["cannot_be_finished_here"]}
    label = R.STAGE_LABELS["load"]
    if has is False:
        assert (load["status"], load["state"]) == ("not_applicable", "Does not apply")
        assert load["covers"] == gate["covers"] == noted["note"] == WHY
        assert gate["passed"] and gate["status"] == "not_applicable"
        assert item["message"].endswith(f"{label}: does not apply. {WHY}")
        assert label not in open_here
        assert label not in {g["stage"] for g in limits["gaps"]}
        assert f"{label}: Does not apply. {WHY}" in told["findings"]
        assert not any(label in a for a in told["actions"] + told["open_items"])
    else:
        assert load["status"] == "not_run" and not gate["passed"]
        assert label in open_here and label in {g["stage"] for g in limits["gaps"]}
        unsure = has is None
        assert (load["covers"] == marking.APPLIES[R.UNDECIDED]) is unsure
        assert ("can't tell" in item["message"]) is unsure
        assert load.get("applies") == (R.UNDECIDED if unsure else None)
    done = next((f for f in told["findings"] if f.startswith("Recorded as done")), "")
    assert label not in done


def test_both_kinds_of_site_are_among_the_templates():
    """The test above has a case of each side."""
    from services import site_facts

    ships = {s: site_facts.ships_data_centre({"id": s}) for s in SITES if s}
    assert set(ships.values()) == {True, False}


@OTHER
def test_a_busy_project_does_not_turn_the_steps_after_it_out_of_date(site):  # noqa: F811
    network = site["ctx"].network
    probe = study_chain.context_probe(site["ctx"])
    study_chain.record_stage(site["folder"], "inputs")
    study_chain.record_stage(
        site["folder"], "time_base", network_fingerprint=probe.fingerprint, network=network
    )  # fmt: skip

    def read():
        r = site["client"].get(f"/api/projects/{site['name']}/study-chain")
        return {s["stage"]: s for s in r.json()["stages"]}

    assert read()["time_base"]["status"] == "done"
    begun, go = threading.Event(), threading.Event()

    def edit():
        with site["ctx"].mutation_lock:
            begun.set()
            go.wait(30)

    held = threading.Thread(target=edit)
    held.start()
    assert begun.wait(10)
    try:
        busy = read()
    finally:
        go.set()
        held.join()
    assert busy["load"]["covers"] == marking.APPLIES[R.UNREAD]
    assert (busy["time_base"]["status"], busy["time_base"]["freshness"]) == (
        "done", "unknown",
    )  # fmt: skip
    assert read()["load"]["status"] == "not_applicable"


@OTHER
def test_the_gate_finds_no_evidence_unread(site, monkeypatch):  # noqa: F811
    study_chain.record_stage(site["folder"], "inputs")
    monkeypatch.setattr(
        study_chain, "network_probe", lambda *a: study_chain.NetworkProbe()
    )
    for stage, rule in (("load", "record"), ("time_base", "upstream")):
        _, _, gate = _call(site, "study_chain_gate", {"stage": stage})
        rules = {r["rule"]: r for r in _answer(gate)["rules"]}
        assert rules[f"dc.chain.{stage}.{rule}"]["verdict"] == "not_evaluated"
    # a step that is open for a reason of its own is a failure, whatever cannot be read
    _, _, gate = _call(site, "study_chain_gate", {"stage": "planning"})
    rules = {r["rule"]: r for r in _answer(gate)["rules"]}
    assert rules["dc.chain.planning.upstream"]["verdict"] == "fail"


@OTHER
def test_the_chat_names_the_cause_as_the_page_does(site):  # noqa: F811
    """A record from before the app could tell names the load as open; no reader waits for it."""
    study_chain.record_stage(site["folder"], "inputs")
    study_chain.record_stage(
        site["folder"],
        "time_base",
        network_fingerprint=study_chain.context_probe(site["ctx"]).fingerprint,
        network=site["ctx"].network,
    )
    path = site["folder"] / "metadata.json"
    held = json.loads(path.read_text())
    made = held[study_chain.META_KEY]["records"]["time_base"]
    made["inputs"]["upstream"]["load"] = R.NOT_RUN
    path.write_text(json.dumps(held))
    said = site["client"].get(f"/api/projects/{site['name']}/study-chain").json()
    page = next(s for s in said["stages"] if s["stage"] == "time_base")
    _, _, gate = _call(site, "study_chain_gate", {"stage": "time_base"})
    assert "upstream:load:not_applicable" in page["stale_because"]
    assert _answer(gate)["stale_because"] == page["stale_because"]


@OTHER
def test_a_damaged_network_is_not_a_site_without_the_load(site, monkeypatch):  # noqa: F811
    from services import site_facts

    def broken(*a):
        raise KeyError("x")

    monkeypatch.setattr(site_facts, "project_has_data_centre", broken)
    assert study_chain.applies(site["folder"], site["ctx"].network) == {
        "load": R.UNREAD
    }


@CENTRE
def test_a_site_with_the_load_needs_no_open_network_to_say_so(site):  # noqa: F811
    marker = site["folder"] / "eh_template.json"
    marker.write_text(
        json.dumps(json.loads(marker.read_text()) | {"dc_load": {"spec": {}}})
    )
    assert study_chain.applies(site["folder"], None) == {}
    row = study_chain.chain_state(site["folder"])["stages"][1]
    assert row["status"] == "not_run" and "applies" not in row


@OTHER
def test_the_playback_cites_a_plan_made_without_the_load(site):  # noqa: F811
    from services import emt_playback

    ctx = site["ctx"]
    fp = study_chain.context_probe(ctx).fingerprint
    for stage in ("inputs", "time_base", "ram", "planning"):
        reads = {"network_fingerprint": fp} if stage in R.READS_NETWORK else {}
        study_chain.record_stage(site["folder"], stage, network=ctx.network, **reads)
    said = emt_playback._chain_record(site["folder"], ctx)
    assert said["stage"] == "planning" and "later" not in said
    meta = site["folder"] / "metadata.json"
    stored = json.loads(meta.read_text())
    del stored[study_chain.META_KEY]["records"]["inputs"]
    meta.write_text(json.dumps(stored))
    said = emt_playback._chain_record(site["folder"], ctx)
    assert said.get("stage") != "planning" and "planning" in said["later"]


def test_the_report_asks_for_nothing_while_it_cannot_be_checked():
    row = _rows({}, {"load": R.UNREAD})["load"]
    for where, state in ((marking.HERE, marking.UNREAD_NOW), ("x", marking.UNTRACKED)):
        mark = {"where": where, "line": None}
        assert marking.state(row, mark) == state
        stage = {
            "stage": "load", "label": "L", "status": row["status"], "state": state,
            "note": marking.covers(row), "freshness": None,
        }  # fmt: skip
        payload = {"stages": [stage]}
        limits = {"gaps": [], "assumed": []}
        told = chapters.study_recommendations_payload(payload, limits, [])
        assert not told["actions"]


def test_the_playback_and_the_open_assumptions_pass_over_it():
    rows = list(_rows(_all(["load"], load=False), {"load": R.ABSENT}).values())
    assert not [
        g for g in data_gaps._record_rows({"stages": rows}) if g["stage"] == "load"
    ]


def test_settled_is_the_one_rule():
    settled = {s for s in R.STATUSES if R.settled(s)}
    assert settled == {R.DONE, R.SKIPPED, R.NOT_APPLICABLE}
    for status in R.STATUSES:
        for stage in R.STAGES:
            may = status != R.SKIPPED or stage in run_gates.CHAIN_SKIPPABLE
            row = {"stage": stage, "status": status}
            assert run_gates._chain_settled(row) is (status in settled and may)
    for stage, rules in run_profiles.DC_CHAIN_GATES.items():
        takes = next(r for r in rules if r["id"].endswith(".record"))
        assert (R.NOT_APPLICABLE in str(takes)) is (stage in R.MAY_NOT_APPLY)
    assert R.NOT_APPLICABLE in flow_service._STAGE_WORDS
    assert set(chapters.STAGE_STATUS_WORDS) == set(R.STATUSES)
