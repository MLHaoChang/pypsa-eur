"""The study-chain store on the project meta (DC chain 01).

`services.study_chain.record_stage` writes `metadata.json["study_chain"]`
through `services.project_meta`; `chain_state` reads it against the template
ledger in `eh_template.json`. Spec: `.scratch/dc-template-study-chain/spec.md` §2.2.
"""
from __future__ import annotations

import json

import pytest

from services import project_meta, study_chain
from services.study_chain import record as R

LEDGER = [
    {"item": "it_load_mw", "value": 10, "unit": "MW", "source": "assumed"},
    {"item": "pue", "value": 1.3, "source": "template"},
]


@pytest.fixture
def proj(tmp_path):
    (tmp_path / "eh_template.json").write_text(json.dumps({"template": "eh_datacenter",
                                                           "ledger": LEDGER}))
    (tmp_path / "metadata.json").write_text(json.dumps({"name": "p", "parent_project": None}))
    return tmp_path


def _edit_ledger(proj, item, value):
    marker = json.loads((proj / "eh_template.json").read_text())
    for row in marker["ledger"]:
        if row["item"] == item:
            row["value"] = value
    (proj / "eh_template.json").write_text(json.dumps(marker))


def _status(proj):
    return {r["stage"]: r["status"] for r in study_chain.chain_state(proj)["stages"]}


def _run_all(proj):
    study_chain.record_stage(proj, "inputs", status="done", ledger_items=["it_load_mw"],
                             artefacts=[{"kind": "table", "id": "gaps-1"}])
    study_chain.record_stage(proj, "load", status="done", ledger_items=["pue"],
                             artefacts=[{"kind": "series", "id": "load-1"}])
    for stage in R.STAGES[2:]:
        study_chain.record_stage(proj, stage, status="done",
                                 artefacts=[{"kind": "run", "id": f"{stage}-1"}])


def test_an_empty_project_has_not_started(proj):
    state = study_chain.chain_state(proj)
    assert state["started"] is False
    assert {r["status"] for r in state["stages"]} == {"not_run"}


def test_a_ledger_edit_on_disk_marks_downstream_out_of_date_and_keeps_artefacts(proj):
    _run_all(proj)
    assert set(_status(proj).values()) == {"done"}
    before = study_chain.stored_records(proj)
    _edit_ledger(proj, "pue", 1.45)
    st = _status(proj)
    assert st["inputs"] == st["ram"] == "done"
    assert {st[s] for s in ("load", "time_base", "planning", "dispatch", "dynamics",
                            "report")} == {"out_of_date"}
    # The stored records, artefacts included, are untouched by the read.
    assert study_chain.stored_records(proj) == before
    rows = {r["stage"]: r for r in study_chain.chain_state(proj)["stages"]}
    assert rows["load"]["record"]["artefacts"] == [{"kind": "series", "id": "load-1"}]
    # Running the stage again settles it.
    study_chain.record_stage(proj, "load", status="done", ledger_items=["pue"])
    assert _status(proj)["load"] == "done"
    assert _status(proj)["time_base"] == "out_of_date"


def test_the_writer_keeps_every_other_meta_key(proj):
    study_chain.record_stage(proj, "inputs", status="done")
    meta = json.loads((proj / "metadata.json").read_text())
    assert meta["name"] == "p" and meta["parent_project"] is None
    assert meta["study_chain"]["schema_version"] == R.SCHEMA_VERSION
    assert set(meta["study_chain"]["records"]) == {"inputs"}


def test_the_writer_creates_missing_meta(tmp_path):
    study_chain.record_stage(tmp_path, "inputs", status="skipped", reason="no data")
    assert _status(tmp_path)["inputs"] == "skipped"


def test_the_writer_refuses_a_corrupt_meta_rather_than_overwrite_it(proj):
    (proj / "metadata.json").write_text("{not json")
    with pytest.raises(project_meta.ProjectMetaError):
        study_chain.record_stage(proj, "inputs", status="done")
    assert (proj / "metadata.json").read_text() == "{not json"
    (proj / "metadata.json").write_text("[1, 2]")
    with pytest.raises(project_meta.ProjectMetaError):
        study_chain.record_stage(proj, "inputs", status="done")


def test_a_bad_record_is_skipped_by_readers_and_kept_by_writers(proj):
    project_meta.update_key(proj, "study_chain", lambda _: {
        "records": {"ram": {"stage": "ram", "status": "bogus"},
                    "load": {"stage": "inputs", "status": "done"}}})
    assert study_chain.stored_records(proj) == {}
    assert study_chain.chain_state(proj)["started"] is False
    study_chain.record_stage(proj, "inputs", status="done")
    stored = project_meta.read_key(proj, "study_chain")["records"]
    assert stored["ram"] == {"stage": "ram", "status": "bogus"}
    assert set(study_chain.stored_records(proj)) == {"inputs"}


def test_an_invalid_write_changes_nothing(proj):
    before = (proj / "metadata.json").read_text()
    with pytest.raises(R.StageRecordError):
        study_chain.record_stage(proj, "inputs", status="done",
                                 artefacts=[{"kind": "blob", "id": "x"}])
    assert (proj / "metadata.json").read_text() == before


@pytest.mark.parametrize("stored", [None, [], {"records": []}, {"records": "x"}, "x"])
def test_a_malformed_store_reads_as_not_started(proj, stored):
    project_meta.update_key(proj, "study_chain", lambda _: stored)
    assert study_chain.chain_state(proj)["started"] is False
    study_chain.record_stage(proj, "inputs", status="done")
    assert _status(proj)["inputs"] == "done"


def test_read_meta_tolerates_missing_and_corrupt(tmp_path):
    assert project_meta.read_meta(tmp_path) == {}
    (tmp_path / "metadata.json").write_text("{bad")
    assert project_meta.read_meta(tmp_path) == {}
    (tmp_path / "metadata.json").write_text("[1]")
    assert project_meta.read_meta(tmp_path) == {}
    assert project_meta.read_key(tmp_path, "x", 5) == 5
