"""The method and limitations chapters (DC chain 33, PR1): read from the Study chain's stage rows, the
same object ``GET /study-chain`` returns, never re-derived. Each says "not established" when its source
is missing; the parity test compares the report's cells with the route's rows."""

from __future__ import annotations

import json

from services import study_chain
from services.reports import assemble, chapters as C, evidence as E


def _evidence(chain):
    return E.collect_evidence(
        study_report=None, eh_report=None, worksheet=None, study_chain=chain
    )


def _doc(chain):
    return assemble.evidence_only_document(
        _evidence(chain), title="t", report_id="r", figure_pngs={}
    )


def _section(doc, sid):
    return next(s for s in doc.sections if s.section_id == sid)


def _chain(**kw):
    from services.study_chain import record as R

    stages = R.evaluate(kw.get("records", {}), [], attempts=kw.get("attempts"))
    return {"started": bool(kw.get("records")), "problems": [], "stages": stages}


def test_a_missing_chain_is_not_established_in_both_chapters_and_no_chapter_when_not_passed():
    assert (
        _evidence(None)
        .sections.keys()
        .isdisjoint({C.STUDY_METHOD, C.STUDY_LIMITATIONS})
    )
    ev = _evidence({})
    for sid in (C.STUDY_METHOD, C.STUDY_LIMITATIONS):
        assert ev.sections[sid].status == "not_established"
        assert _section(_doc({}), sid).status == "not_established"


def test_a_chain_with_no_run_lists_every_stage_not_run_and_every_one_as_a_limitation():
    ev = _evidence(_chain())
    rows = ev.tables[C.STUDY_METHOD].rows
    assert [r[0] for r in rows][:2] == [
        "Inputs and assumptions",
        "Load and load-side BESS",
    ]
    assert {r[1] for r in rows} == {"Not run yet"}
    assert len(ev.tables[C.STUDY_LIMITATIONS].rows) == 8
    texts = [
        b.text
        for b in _section(_doc(_chain()), C.STUDY_METHOD).blocks
        if hasattr(b, "text")
    ]
    assert "No study stage has run for this project yet." in texts


def test_skipped_failed_and_out_of_date_stages_are_the_limitations_with_their_reasons(
    tmp_path,
):
    (tmp_path / "eh_template.json").write_text(
        json.dumps({"ledger": [{"item": "PUE", "value": 1.3}]})
    )
    study_chain.record_stage(
        tmp_path,
        "inputs",
        assumptions=[
            {"item": "PUE", "provenance": "assumed", "moves_result": True, "value": 1.3}
        ],
    )
    study_chain.record_stage(
        tmp_path, "load", status="skipped", reason="no hourly load given"
    )
    study_chain.mark_attempt(tmp_path, "time_base", "failed", reason="no data")
    chain = study_chain.chain_state(tmp_path)
    ev = _evidence(chain)
    gaps = {r[0]: r for r in ev.tables[C.STUDY_LIMITATIONS].rows if r[1] != "Assumed"}
    assert gaps["Load and load-side BESS"][1:] == [
        "Skipped",
        "Skipped: no hourly load given",
    ]
    assert gaps["Time base"][1] == "Failed"
    assert "Inputs and assumptions" not in gaps  # done: not a gap
    assumed = [r for r in ev.tables[C.STUDY_LIMITATIONS].rows if r[1] == "Assumed"]
    assert assumed == [
        ["Inputs and assumptions", "Assumed", "PUE: 1.3 (moves the result)"]
    ]


def _all_done(freshness="fresh", problems=()):
    chain = _chain()
    chain["problems"] = list(problems)
    for row in chain["stages"]:
        row["status"], row["freshness"] = "done", freshness
    return chain


def test_a_clean_chain_says_only_what_was_recorded():
    pay = C.study_limitations_payload(C.study_stages_payload(_all_done()))
    assert (pay["gaps"], pay["assumed"], pay["uncompared"], pay["problems"]) == (
        [],
        [],
        [],
        False,
    )
    assert C.study_limitations_disclosures(pay) == [
        "Every stage is recorded as done and no assumed value is recorded."
    ]


def test_done_stages_whose_freshness_was_not_compared_are_named_not_called_current():
    lines = C.study_limitations_disclosures(
        C.study_limitations_payload(
            C.study_stages_payload(_all_done(freshness="unknown"))
        )
    )
    assert any(
        l.startswith(
            "Whether these stages are still current could not be compared: Inputs and assumptions"
        )
        for l in lines
    )


def test_a_chain_problem_reaches_the_limitations_so_the_list_is_not_called_complete():
    lines = C.study_limitations_disclosures(
        C.study_limitations_payload(
            C.study_stages_payload(
                _all_done(problems=["the template marker cannot be read"])
            )
        )
    )
    assert (
        "The Study chain reported a problem (see the method chapter), so this list may be incomplete."
        in lines
    )


def test_a_record_stored_without_an_assumptions_list_says_none_recorded_never_none_assumed(
    tmp_path,
):
    (tmp_path / "eh_template.json").write_text(json.dumps({"ledger": []}))
    meta = tmp_path / "metadata.json"
    study_chain.record_stage(tmp_path, "inputs")
    stored = json.loads(meta.read_text())
    del stored[study_chain.META_KEY]["records"]["inputs"]["assumptions"]
    meta.write_text(json.dumps(stored))
    chain = study_chain.chain_state(tmp_path)
    pay = C.study_limitations_payload(C.study_stages_payload(chain))
    assert pay["assumed"] == []
    assert not any(
        "none assumed" in l or "no stage assumed" in l
        for l in C.study_limitations_disclosures(pay)
    )


def test_the_chapters_reach_the_document_after_the_template_assumptions_and_carry_no_category():
    doc = _doc(_chain())
    ids = [s.section_id for s in doc.sections]
    assert ids.index(C.STUDY_METHOD) < ids.index(C.STUDY_LIMITATIONS)
    assert assemble.section_category(C.STUDY_METHOD) is None


def test_the_report_cells_match_the_route(client, api_project, project_storage_dir):
    name = api_project("chapters_parity")
    d = project_storage_dir(name)
    (d / "eh_template.json").write_text(
        json.dumps({"ledger": [{"item": "PUE", "value": 1.3}]})
    )
    study_chain.record_stage(d, "inputs", ledger_keys=["item:PUE"])
    study_chain.record_stage(d, "load", status="skipped", reason="no hourly load given")
    served = client.get(f"/api/projects/{name}/study-chain").json()
    rows = _evidence(served).tables[C.STUDY_METHOD].rows
    words = {
        "done": "Done",
        "skipped": "Skipped",
        "not_run": "Not run yet",
        "out_of_date": "Out of date",
    }
    assert [(r[0], r[1]) for r in rows] == [
        (s["label"], s["state"] or words[s["status"]]) for s in served["stages"]
    ]
    assert rows[2][1] == "Not tracked yet"


def _canon(v):
    return json.dumps(v, sort_keys=True, separators=(",", ":"))


def test_the_chapter_rows_equal_chain_states_on_a_stale_and_a_failed_stage(tmp_path):
    (tmp_path / "eh_template.json").write_text(
        json.dumps({"ledger": [{"item": "PUE", "value": 1.3}]})
    )
    study_chain.record_stage(tmp_path, "inputs", ledger_keys=["item:PUE"])
    study_chain.record_stage(tmp_path, "load", network_fingerprint="fp")
    study_chain.mark_attempt(tmp_path, "time_base", "failed", reason="no data")
    (tmp_path / "eh_template.json").write_text(
        json.dumps({"ledger": [{"item": "PUE", "value": 1.5}]})
    )
    chain = study_chain.chain_state(tmp_path)
    assert {"out_of_date", "failed"} <= {s["status"] for s in chain["stages"]}
    shown = C.study_stages_payload(chain)["stages"]
    assert _canon(
        [(s["stage"], s["label"], s["status"], s["freshness"]) for s in shown]
    ) == _canon(
        [(s["stage"], s["label"], s["status"], s["freshness"]) for s in chain["stages"]]
    )
    assert _canon([s["note"] for s in shown]) == _canon(
        [
            C._stage_note(r, {x["stage"]: x["label"] for x in chain["stages"]})
            for r in chain["stages"]
        ]
    )


def test_an_unreadable_stored_chain_reads_not_available_never_done(tmp_path):
    (tmp_path / "eh_template.json").write_text(json.dumps({"ledger": []}))
    (tmp_path / "metadata.json").write_text("{not json")
    chain = study_chain.chain_state(tmp_path)
    rows = _evidence(chain).tables[C.STUDY_METHOD].rows
    assert {r[1] for r in rows} == {"Not available for this run"}
    assert "Done" not in {
        r[1] for r in _evidence(chain).tables[C.STUDY_LIMITATIONS].rows[0]
    }


def test_assumed_rows_print_only_what_the_record_stored_not_the_file_at_report_time(
    tmp_path,
):
    (tmp_path / "eh_template.json").write_text(
        json.dumps({"ledger": [{"item": "PUE", "value": 1.3}]})
    )
    study_chain.record_stage(
        tmp_path,
        "inputs",
        assumptions=[
            {
                "item": "PUE",
                "provenance": "assumed",
                "moves_result": False,
                "value": 1.3,
            }
        ],
    )
    (tmp_path / "eh_template.json").write_text(
        json.dumps({"ledger": [{"item": "PUE", "value": 9.9}]})
    )
    rows = _evidence(study_chain.chain_state(tmp_path)).tables[C.STUDY_LIMITATIONS].rows
    assert [
        "Inputs and assumptions",
        "Assumed",
        "PUE: 1.3 (does not move the result)",
    ] in rows
    assert not any("9.9" in cell for r in rows for cell in r)


def test_without_the_new_argument_evidence_has_no_study_chapter_and_the_same_hash():
    kw = dict(study_report=None, eh_report=None, worksheet=None)
    plain, none = E.collect_evidence(**kw), E.collect_evidence(**kw, study_chain=None)
    assert E.evidence_hash(plain) == E.evidence_hash(none)
    assert not any("study_" in k for k in {**plain.sections, **plain.tables})


def test_an_out_of_date_stage_names_its_cause_and_what_it_waits_on(tmp_path):
    (tmp_path / "eh_template.json").write_text(
        json.dumps({"ledger": [{"item": "PUE", "value": 1.3}]})
    )
    study_chain.record_stage(tmp_path, "inputs", ledger_keys=["item:PUE"])
    study_chain.record_stage(tmp_path, "load", network_fingerprint="fp")
    (tmp_path / "eh_template.json").write_text(
        json.dumps({"ledger": [{"item": "PUE", "value": 1.5}]})
    )
    notes = {
        s["stage"]: s["note"]
        for s in C.study_stages_payload(study_chain.chain_state(tmp_path))["stages"]
    }
    assert notes["inputs"] == "Out of date: an assumption it read has changed."
    assert notes["load"] == "Out of date. Waiting on: Inputs and assumptions."


def test_the_status_words_cover_every_chain_status():
    from services.study_chain import record as R

    assert set(C.STAGE_STATUS_WORDS) == set(R.STATUSES)


def test_an_unrecognised_status_reads_not_available_and_is_a_limitation():
    chain = _chain()
    for row in chain["stages"]:
        row["status"] = "done"
    chain["stages"][1]["status"] = "from_the_future"
    ev = _evidence(chain)
    method = {r[0]: r[1] for r in ev.tables[C.STUDY_METHOD].rows}
    assert method["Load and load-side BESS"] == "Not available for this run"
    assert ev.tables[C.STUDY_LIMITATIONS].rows == [
        ["Load and load-side BESS", "Not available for this run", "Not established"]
    ]


def test_the_words_of_an_out_of_date_stage_are_out_of_date_not_done(tmp_path):
    (tmp_path / "eh_template.json").write_text(
        json.dumps({"ledger": [{"item": "PUE", "value": 1.3}]})
    )
    study_chain.record_stage(tmp_path, "inputs", ledger_keys=["item:PUE"])
    (tmp_path / "eh_template.json").write_text(
        json.dumps({"ledger": [{"item": "PUE", "value": 1.5}]})
    )
    ev = _evidence(study_chain.chain_state(tmp_path))
    assert ev.tables[C.STUDY_METHOD].rows[0][:2] == [
        "Inputs and assumptions",
        "Out of date",
    ]
    assert ev.tables[C.STUDY_LIMITATIONS].rows[0][:2] == [
        "Inputs and assumptions",
        "Out of date",
    ]


def test_the_evidence_hash_ignores_the_chapters_and_so_every_probe_state(tmp_path):
    """Open, not open and BUSY probes read one unchanged project differently (freshness, network cause);
    the hash, and a report saved before the chapters existed, stay what they were."""
    kw = dict(
        study_report=None,
        eh_report=None,
        worksheet=None,
        template_ledger={"ledger": []},
    )
    base = E.evidence_hash(E.collect_evidence(**kw))
    for freshness in ("fresh", "unknown"):
        assert (
            E.evidence_hash(E.collect_evidence(**kw, study_chain=_all_done(freshness)))
            == base
        )
    assert E.evidence_hash(E.collect_evidence(**kw, study_chain={})) == base
    open_, busy = _all_done("fresh"), _all_done("unknown")
    busy["stages"][1]["status"] = "out_of_date"
    assert E.evidence_hash(
        E.collect_evidence(**kw, study_chain=busy)
    ) == E.evidence_hash(E.collect_evidence(**kw, study_chain=open_))


def test_the_route_states_an_unreadable_chain_and_lets_a_bug_surface(
    client, api_project, project_storage_dir, monkeypatch
):
    from tests.test_report_chapters import _post

    name = api_project("chain_unread")
    (project_storage_dir(name) / "eh_template.json").write_text(
        json.dumps({"ledger": [{"item": "PUE", "value": 1}]})
    )

    def _raise(exc):
        def boom(*a, **k):
            raise exc

        return boom

    monkeypatch.setattr(study_chain, "chain_state", _raise(OSError("disk")))
    by_id = {s["section_id"]: s for s in _post(client, name)["document"]["sections"]}
    assert by_id[C.STUDY_METHOD]["status"] == "not_established"
    assert by_id[C.STUDY_LIMITATIONS]["status"] == "not_established"
    monkeypatch.setattr(study_chain, "chain_state", _raise(TypeError("bug")))
    try:
        r = client.post(
            f"/api/projects/{name}/reports",
            json={"mode": "evidence_only", "title": "t"},
        )
        assert r.status_code >= 500
    except TypeError:
        pass
