"""The study-chain store on the project meta (DC chain 01).

`services.study_chain.record_stage` / `mark_attempt` write
`metadata.json["study_chain"]` through `services.project_meta`; `chain_state`
reads it against the template ledger in `eh_template.json` and a network
probe. Spec: `.scratch/dc-template-study-chain/spec.md` §2.2.
"""

from __future__ import annotations

import json
from dataclasses import replace
import threading
import time

import pytest

from services import project_meta, study_chain
from services.study_chain import NetworkProbe
from services.study_chain import record as R

NET = NetworkProbe("net-a", None)
LEDGER = [
    {
        "item": "IT load",
        "value": 10,
        "unit": "MW",
        "source": "assumed",
        "field": "p_set",
    },
    {"item": "PUE", "value": 1.3, "source": "template"},
]
IT, PUE = (R.ledger_key(r) for r in LEDGER)


@pytest.fixture
def proj(tmp_path):
    (tmp_path / "eh_template.json").write_text(
        json.dumps({"template": "eh_datacenter", "ledger": LEDGER})
    )
    (tmp_path / "metadata.json").write_text(
        json.dumps({"name": "p", "parent_project": None})
    )
    return tmp_path


def _edit_ledger(proj, item, value):
    marker = json.loads((proj / "eh_template.json").read_text())
    for row in marker["ledger"]:
        if row["item"] == item:
            row["value"] = value
    (proj / "eh_template.json").write_text(json.dumps(marker))


def _state(proj, probe=NET):
    return {r["stage"]: r for r in study_chain.chain_state(proj, probe)["stages"]}


def _status(proj, probe=NET):
    return {s: r["status"] for s, r in _state(proj, probe).items()}


def _record(proj, stage, **kw):
    if stage in R.READS_NETWORK and kw.get("status", "done") == "done":
        kw.setdefault("network_fingerprint", NET.fingerprint)
    return study_chain.record_stage(proj, stage, **kw)


def _run_all(proj):
    _record(
        proj, "inputs", ledger_keys=[IT], artefacts=[{"kind": "table", "id": "gaps-1"}]
    )
    _record(
        proj, "load", ledger_keys=[PUE], artefacts=[{"kind": "series", "id": "load-1"}]
    )
    for stage in R.STAGES[2:]:
        _record(proj, stage, artefacts=[{"kind": "run", "id": f"{stage}-1"}])


def test_an_empty_project_has_not_started(proj):
    state = study_chain.chain_state(proj)
    assert state["started"] is False and state["readable"] is True
    assert state["problems"] == []
    assert state["network"] == {"compared": False, "note": study_chain.NOT_OPEN}
    assert {r["status"] for r in state["stages"]} == {"not_run"}


def test_a_ledger_edit_on_disk_marks_downstream_out_of_date_and_keeps_artefacts(proj):
    _run_all(proj)
    assert set(_status(proj).values()) == {"done"}
    before = (proj / "metadata.json").read_text()
    _edit_ledger(proj, "PUE", 1.45)
    st = _status(proj)
    assert st["inputs"] == st["ram"] == "done"
    assert {
        st[s]
        for s in ("load", "time_base", "planning", "dispatch", "dynamics", "report")
    } == {"out_of_date"}
    # The read writes nothing: the stored records, artefacts included, stay.
    assert (proj / "metadata.json").read_text() == before
    assert _state(proj)["load"]["record"]["artefacts"] == [
        {"kind": "series", "id": "load-1"}
    ]
    # Running the stage again settles it.
    _record(proj, "load", ledger_keys=[PUE])
    assert _status(proj)["load"] == "done"
    assert _status(proj)["time_base"] == "out_of_date"


def test_a_network_change_marks_network_readers(proj):
    _run_all(proj)
    st = _status(proj, NetworkProbe("net-b", None))
    assert st["inputs"] == "done"
    assert {st[s] for s in R.STAGES if s != "inputs"} == {"out_of_date"}
    unknown = study_chain.chain_state(proj, NetworkProbe(None, study_chain.BUSY))
    assert unknown["network"] == {"compared": False, "note": study_chain.BUSY}
    assert {r["freshness"] for r in unknown["stages"][1:]} == {"unknown"}
    assert {r["status"] for r in unknown["stages"]} == {"done"}


def test_a_failed_rerun_keeps_the_last_record(proj):
    """B5: the record is written only on success; an attempt sits beside it."""
    _run_all(proj)
    rec = study_chain.stored_records(proj)["load"]
    study_chain.mark_attempt(proj, "load", "running")
    assert _status(proj)["load"] == "running"
    study_chain.mark_attempt(proj, "load", "failed", reason="solver error")
    row = _state(proj)["load"]
    assert row["status"] == "failed"
    assert row["record"] == rec
    assert row["attempt"]["reason"] == "solver error"
    assert _status(proj)["time_base"] == "out_of_date"
    _record(proj, "load", ledger_keys=[PUE])
    stored = project_meta.read_key(proj, "study_chain")
    assert "attempts" not in stored
    assert _status(proj)["load"] == "done"


def test_the_writer_refuses_a_failed_status(proj):
    with pytest.raises(R.StageRecordError, match="record's status"):
        study_chain.record_stage(proj, "inputs", status="failed", reason="x")
    with pytest.raises(R.StageRecordError, match="attempt's status"):
        study_chain.mark_attempt(proj, "inputs", "done")
    with pytest.raises(R.StageRecordError, match="stage must be"):
        study_chain.mark_attempt(proj, "nope", "running")
    assert "study_chain" not in project_meta.read_meta(proj)


def test_a_network_reader_must_pin_the_network(proj):
    with pytest.raises(R.StageRecordError, match="network fingerprint"):
        study_chain.record_stage(proj, "planning")


def test_the_writer_keeps_every_other_meta_key(proj):
    _record(proj, "inputs")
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
        _record(proj, "inputs")
    assert (proj / "metadata.json").read_text() == "{not json"
    (proj / "metadata.json").write_text("[1, 2]")
    with pytest.raises(project_meta.ProjectMetaError):
        _record(proj, "inputs")


def test_a_bad_record_reads_unreadable_and_writers_keep_it(proj):
    project_meta.update_key(
        proj,
        "study_chain",
        lambda _: {
            "schema_version": 1,
            "records": {"ram": {"stage": "ram", "status": "bogus"}},
        },
    )
    state = study_chain.chain_state(proj, NET)
    assert state["started"] is True and state["readable"] is True
    rows = {r["stage"]: r for r in state["stages"]}
    assert rows["ram"]["status"] == "unreadable"
    assert state["problems"] and state["problems"][0].startswith("ram: ")
    _record(proj, "inputs")
    stored = project_meta.read_key(proj, "study_chain")["records"]
    assert stored["ram"] == {"stage": "ram", "status": "bogus"}
    assert set(study_chain.stored_records(proj)) == {"inputs"}


def test_an_invalid_write_changes_nothing(proj):
    before = (proj / "metadata.json").read_text()
    with pytest.raises(R.StageRecordError):
        _record(proj, "inputs", artefacts=[{"kind": "blob", "id": "x"}])
    assert (proj / "metadata.json").read_text() == before


@pytest.mark.parametrize(
    "stored",
    [
        [],
        "x",
        3,
        {"records": {}},
        {"schema_version": 2, "records": {}},
        {"schema_version": 1, "records": []},
        {"schema_version": 1, "attempts": "x"},
    ],
)
def test_a_malformed_store_is_reported_never_repaired(proj, stored):
    """B3/C6: every stage unreadable plus one named problem; the read writes
    nothing and a stage write refuses to overwrite it."""
    project_meta.update_key(proj, "study_chain", lambda _: stored)
    before = (proj / "metadata.json").read_text()
    state = study_chain.chain_state(proj, NET)
    assert state["started"] is True and state["readable"] is False
    assert len(state["problems"]) == 1
    assert {r["status"] for r in state["stages"]} == {"unreadable"}
    assert {r["problem"] for r in state["stages"]} == set(state["problems"])
    with pytest.raises(study_chain.StudyChainStoreError, match="not overwritten"):
        _record(proj, "inputs")
    with pytest.raises(study_chain.StudyChainStoreError):
        study_chain.mark_attempt(proj, "inputs", "running")
    assert (proj / "metadata.json").read_text() == before


def test_read_meta_tolerates_missing_and_corrupt(tmp_path):
    assert project_meta.read_meta(tmp_path) == {}
    (tmp_path / "metadata.json").write_text("{bad")
    assert project_meta.read_meta(tmp_path) == {}
    (tmp_path / "metadata.json").write_text("[1]")
    assert project_meta.read_meta(tmp_path) == {}
    assert project_meta.read_key(tmp_path, "x", 5) == 5


def test_a_second_writer_waits_for_the_lock_and_no_key_is_lost(proj):
    """B2: a whole-file writer holding `project_meta.locked` (as the save
    does) makes `record_stage` wait; both edits land."""
    started, done = threading.Event(), threading.Event()

    def writer():
        started.set()
        _record(proj, "inputs")
        done.set()

    with project_meta.locked(proj):
        meta = project_meta.read_meta(proj)
        t = threading.Thread(target=writer, daemon=True)
        t.start()
        assert started.wait(5)
        time.sleep(0.3)
        assert not done.is_set(), "record_stage did not wait for the lock"
        meta["objective"] = 123.0
        (proj / "metadata.json").write_text(json.dumps(meta))
    t.join(10)
    assert done.is_set()
    meta = project_meta.read_meta(proj)
    assert meta["objective"] == 123.0
    assert set(meta["study_chain"]["records"]) == {"inputs"}


def test_a_busy_lock_times_out(proj):
    with project_meta.locked(proj):
        t = threading.Thread(
            target=lambda: pytest.raises(
                TimeoutError,
                project_meta.update_key,
                proj,
                "k",
                lambda v: 1,
                timeout=0.2,
            )
        )
        t.start()
        t.join(5)
    assert "k" not in project_meta.read_meta(proj)


def test_a_corrupt_metadata_file_is_a_named_problem(proj):
    """Readers name it, as writers refuse it (never "not started")."""
    (proj / "metadata.json").write_text("{not json")
    state = study_chain.chain_state(proj, NET)
    assert state["started"] is True and state["readable"] is False
    assert state["problems"] == ["metadata.json cannot be read"]
    (proj / "metadata.json").write_text("[1]")
    assert study_chain.chain_state(proj, NET)["problems"] == [
        "metadata.json is not a JSON object"
    ]


def test_the_writer_keeps_store_keys_it_does_not_know(proj):
    project_meta.update_key(
        proj,
        "study_chain",
        lambda _: {"schema_version": 1, "records": {}, "later_key": {"x": 1}},
    )
    _record(proj, "inputs")
    stored = project_meta.read_key(proj, "study_chain")
    assert stored["later_key"] == {"x": 1}
    assert set(stored["records"]) == {"inputs"}


def test_attempts_are_dropped_from_the_store_once_cleared(proj):
    study_chain.mark_attempt(proj, "inputs", "running")
    assert "attempts" in project_meta.read_key(proj, "study_chain")
    _record(proj, "inputs")
    assert "attempts" not in project_meta.read_key(proj, "study_chain")


def _pause_record_inside_its_lock(monkeypatch):
    """`record_stage` stops after it read metadata.json under the lock, until
    ``go`` is set; ``inside`` says it got there."""
    real = project_meta.atomic_write_text
    inside, go = threading.Event(), threading.Event()

    def paused(path, text):
        inside.set()
        go.wait(10)
        return real(path, text)

    monkeypatch.setattr(project_meta, "atomic_write_text", paused)
    return inside, go


def test_a_weather_choice_racing_a_record_keeps_both_keys(proj, monkeypatch):
    """D4 / H5: the weather-choice writer takes the metadata lock, so a
    `record_stage` mid-write does not drop it, nor it the record."""
    from services.profile_gen import weather_prefs

    inside, go = _pause_record_inside_its_lock(monkeypatch)
    recorder = threading.Thread(target=_record, args=(proj, "inputs"), daemon=True)
    chooser = threading.Thread(
        target=weather_prefs.save_choice, args=(proj, "synthetic", 2019), daemon=True
    )
    recorder.start()
    try:
        assert inside.wait(5), "record_stage never reached its write"
        chooser.start()
        time.sleep(0.3)
        assert chooser.is_alive(), "the weather choice did not wait for the lock"
    finally:
        go.set()
        recorder.join(10)
        chooser.join(10)
    meta = project_meta.read_meta(proj)
    assert meta[weather_prefs.META_KEY] == {"source": "synthetic", "year": 2019}
    assert set(meta["study_chain"]["records"]) == {"inputs"}


@pytest.mark.parametrize(
    "marker", ["{not json", "[1]", json.dumps({"template": "t", "ledger": "x"})]
)
def test_an_unreadable_template_marker_is_a_problem_and_reads_unknown(proj, marker):
    """B4: never a false "out of date". The ledger compares read unknown, the
    marker is a named problem, and a stage that would pin a ledger row is
    refused rather than pin a missing one."""
    _run_all(proj)
    (proj / "eh_template.json").write_text(marker)
    state = study_chain.chain_state(proj, NET)
    assert state["readable"] is True
    assert len(state["problems"]) == 1 and "template marker" in state["problems"][0]
    assert state["ledger"] == {"compared": False, "note": state["problems"][0]}
    st = {r["stage"]: (r["status"], r["freshness"]) for r in state["stages"]}
    assert st["inputs"] == st["load"] == ("done", "unknown")
    assert all(f != "stale" for _, f in st.values())
    with pytest.raises(study_chain.StudyChainStoreError, match="nothing recorded"):
        _record(proj, "load", ledger_keys=[PUE])
    _record(proj, "ram")  # pins no ledger row: still recorded


def test_a_project_without_a_marker_compares_an_empty_ledger(proj):
    (proj / "eh_template.json").unlink()
    _record(proj, "inputs")
    state = study_chain.chain_state(proj, NET)
    assert state["ledger"] == {"compared": True, "note": None}
    assert state["problems"] == []


def test_a_marker_that_is_a_folder_cannot_be_read(proj):
    """GK B 2: only a missing marker is absent; one that is there but is not
    a file is unreadable, never an empty ledger (a false stale)."""
    _run_all(proj)
    (proj / "eh_template.json").unlink()
    (proj / "eh_template.json").mkdir()
    state = study_chain.chain_state(proj, NET)
    assert state["problems"] == ["the template marker cannot be read"]
    assert all(r["freshness"] != "stale" for r in state["stages"])


def test_a_project_folder_that_cannot_be_looked_into_reads_unreadable(
    proj, monkeypatch
):
    from services import template_marker

    _run_all(proj)

    def denied(*a, **k):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(template_marker, "resolve", denied)
    state = study_chain.chain_state(proj, NET)
    assert state["problems"] == ["the template marker cannot be read"]
    assert state["ledger"]["compared"] is False


# ── DC chain 17: what planning reads from the RAM stage (GK A R3, R4) ─────

RAM_ROWS = [
    {
        "key": R.FIRM_FLOOR,
        "direction": "floor",
        "value": 30.0,
        "source": "RAM run ram#1",
        "run": "ram#1",
    },
    {
        "key": R.DERATE,
        "direction": "derate",
        "target": "g",
        "value": 0.9,
        "source": "RAM run ram#1",
        "run": "ram#1",
    },
]


def test_dc17_planning_reads_ram_rows_only_from_a_fresh_record(proj):
    none = study_chain.ram_exchange(proj, NET)
    assert (none["state"], none["rows"]) == (study_chain.RAM_NONE, [])
    _record(proj, "inputs", ledger_keys=[IT])
    _record(proj, "ram", constraints_out=RAM_ROWS)
    fresh = study_chain.ram_exchange(proj, NET)
    assert (fresh["state"], fresh["rows"], fresh["run"]) == ("fresh", RAM_ROWS, "ram#1")
    stale = study_chain.ram_exchange(proj, NetworkProbe("net-b", None))
    assert (stale["state"], stale["rows"]) == ("stale", [])
    assert stale["because"]
    unknown = study_chain.ram_exchange(proj, NetworkProbe(None, study_chain.BUSY))
    assert (unknown["state"], unknown["rows"]) == ("unknown", [])
    assert fresh["record_fingerprint"] == stale["record_fingerprint"]


def test_a_floor_from_one_diagram_is_out_of_date_on_a_staged_plan(proj):
    """E4-57: made before each period had its own diagram. One period: as it was."""
    _record(proj, "inputs", ledger_keys=[IT])
    periods = {"periods": [{"period": 2030, "availability": 0.99}]}
    _record(proj, "ram", constraints_out=RAM_ROWS, by_period=periods)
    staged = replace(NET, staged=True)
    read = study_chain.ram_exchange(proj, staged)
    assert (read["state"], read["rows"], read["because"]) == (
        "stale",
        [],
        ["solve_rules"],
    )
    assert study_chain.ram_exchange(proj, NET)["state"] == "fresh"
    by = [
        {"period": 2030, "value": 30.0, "k": 1},
        {"period": 2035, "value": 20.0, "k": 1},
    ]
    floor = {**RAM_ROWS[0], "by_period": by}
    _record(proj, "ram", constraints_out=[floor], by_period=periods)
    assert study_chain.ram_exchange(proj, staged)["state"] == "fresh"
    # Derates alone hold no floor of the old kind.
    _record(proj, "ram", constraints_out=RAM_ROWS[1:], by_period=periods)
    assert study_chain.ram_exchange(proj, staged)["state"] == "fresh"


def test_dc17_a_ram_rerun_makes_a_planning_study_stale(proj):
    from services import study_state

    _record(proj, "inputs", ledger_keys=[IT])
    _record(proj, "ram", constraints_out=RAM_ROWS)
    read = study_chain.ram_exchange(proj, NET)
    study = {
        "status": "done",
        "network_revision": 0,
        "project_dir": str(proj),
        "ram": {k: v for k, v in read.items() if k != "rows"},
    }
    assert study_state._ram_record_changed(study) is False
    _record(proj, "ram", constraints_out=RAM_ROWS[:1])
    assert study_state._ram_record_changed(study) is True
    assert study_state._ram_record_changed({"project_dir": str(proj)}) is False


def test_dc17_an_unreadable_store_reads_unknown_not_unchanged(proj, monkeypatch):
    from services import study_state

    study = {"project_dir": str(proj), "ram": {"record_fingerprint": "fp"}}
    meta = json.loads((proj / "metadata.json").read_text())
    meta[study_chain.META_KEY] = "not a store"
    (proj / "metadata.json").write_text(json.dumps(meta))
    assert study_state._ram_record_changed(study) is None

    def broken(d, key):
        raise OSError("unreadable")

    monkeypatch.setattr(project_meta, "read_key_checked", broken)
    assert study_state._ram_record_changed(study) is None
