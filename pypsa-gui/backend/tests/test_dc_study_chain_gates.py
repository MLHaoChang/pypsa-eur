"""DC study chain 35: the gate of each `dc-study-chain` step.

Each step's rules are `run_profiles.DC_CHAIN_GATES[stage]`, read by the
`chain.*` facts in `run_gates` from the stage records (`services.study_chain`).
A stale record is not done, an unreadable one is not "not run", and a read
is never cached past one gate.
"""

from __future__ import annotations

import json
import threading
from types import SimpleNamespace

import pytest

from services import project_meta, run_gates, run_profiles, study_chain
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
PROBE: dict = {}  # what the network probe reads; set per test


@pytest.fixture
def proj(tmp_path, monkeypatch):
    (tmp_path / "eh_template.json").write_text(
        json.dumps({"id": "eh_datacenter", "ledger": LEDGER})
    )
    (tmp_path / "metadata.json").write_text(
        json.dumps({"name": "p", "parent_project": None})
    )
    PROBE["value"] = NET
    monkeypatch.setattr(study_chain, "network_probe", lambda name, key: PROBE["value"])
    return tmp_path


def _env(proj):
    project = SimpleNamespace(name="p", org_id="org", id="pid")
    return run_gates.Env(task={}, ctx=None, project=project, project_dir=proj)


def _gate(proj, stage):
    results = run_gates.evaluate(run_profiles.DC_CHAIN_GATES[stage], _env(proj))
    return {r["rule"]: r for r in results}


def _record(proj, stage, **kw):
    if stage in R.READS_NETWORK and kw.get("status", R.DONE) == R.DONE:
        kw.setdefault("network_fingerprint", NET.fingerprint)
    return study_chain.record_stage(proj, stage, **kw)


def _run_through(proj, last):
    for stage in R.STAGES[: R.STAGES.index(last) + 1]:
        keys = {"inputs": [IT], "load": [PUE]}.get(stage, [])
        _record(proj, stage, ledger_keys=keys)


def _edit_ledger(proj, item, value):
    marker = json.loads((proj / "eh_template.json").read_text())
    for row in marker["ledger"]:
        if row["item"] == item:
            row["value"] = value
    (proj / "eh_template.json").write_text(json.dumps(marker))


def test_every_stage_has_a_gate_whose_facts_exist():
    assert list(run_profiles.DC_CHAIN_GATES) == list(R.STAGES)
    for stage, rules in run_profiles.DC_CHAIN_GATES.items():
        ids = [r["id"] for r in rules]
        assert f"dc.chain.{stage}.record" in ids
        assert (f"dc.chain.{stage}.upstream" in ids) == bool(R.UPSTREAM[stage])
        for rule in rules:
            assert run_gates.fact_for(rule["fact"]) is not None, rule["id"]
            assert rule["severity"] == "block" and rule["basis"]
    assert "dc.chain.template" in [
        r["id"] for r in run_profiles.DC_CHAIN_GATES["inputs"]
    ]


def test_a_fresh_project_fails_every_record_rule_as_not_run(proj):
    gate = _gate(proj, "inputs")
    assert gate["dc.chain.template"]["verdict"] == "pass"
    assert gate["dc.chain.inputs.record"]["verdict"] == "fail"
    assert gate["dc.chain.inputs.record"]["facts"][0]["value"] == R.NOT_RUN


def test_a_current_record_passes_and_its_upstream_settled(proj):
    _run_through(proj, "planning")
    gate = _gate(proj, "planning")
    assert {r: g["verdict"] for r, g in gate.items()} == {
        "dc.chain.planning.upstream": "pass",
        "dc.chain.planning.record": "pass",
    }


def test_stale_is_not_done(proj):
    _run_through(proj, "planning")
    _edit_ledger(proj, "PUE", 1.45)  # load reads PUE; planning reads load
    gate = _gate(proj, "planning")
    record = gate["dc.chain.planning.record"]
    assert record["verdict"] == "fail"
    assert record["facts"][0]["value"] == R.OUT_OF_DATE
    assert gate["dc.chain.planning.upstream"]["verdict"] == "fail"
    assert gate["dc.chain.planning.upstream"]["facts"][0]["value"] == [
        "load: out_of_date",
        "time_base: out_of_date",
    ]
    # The stale reason is on the stage row the tool returns.
    row = {r["stage"]: r for r in study_chain.chain_state(proj, NET)["stages"]}[
        "planning"
    ]
    assert row["stale_because"] == [
        "upstream:load:out_of_date",
        "upstream:time_base:out_of_date",
    ]


def test_a_network_change_makes_a_network_reader_stale(proj):
    _run_through(proj, "dispatch")
    PROBE["value"] = NetworkProbe("net-b", None)
    assert _gate(proj, "dispatch")["dc.chain.dispatch.record"]["verdict"] == "fail"


def test_a_record_that_cannot_be_compared_is_no_evidence(proj):
    _run_through(proj, "dispatch")
    PROBE["value"] = NetworkProbe(None, study_chain.NOT_OPEN)
    record = _gate(proj, "dispatch")["dc.chain.dispatch.record"]
    assert record["verdict"] == "not_evaluated"
    assert record["facts"][0]["value"] == R.DONE


def test_dynamics_skipped_with_a_reason_passes(proj):
    _run_through(proj, "dispatch")
    _record(proj, "dynamics", status=R.SKIPPED, reason="external studies not run yet")
    assert _gate(proj, "dynamics")["dc.chain.dynamics.record"]["verdict"] == "pass"
    assert _gate(proj, "report")["dc.chain.report.upstream"]["facts"][0]["value"] == []


def test_dynamics_skipped_without_a_reason_fails(proj):
    _run_through(proj, "dispatch")
    with pytest.raises(R.StageRecordError):
        _record(proj, "dynamics", status=R.SKIPPED)
    # Stored by another writer, it cannot be read, and the rule fails on that.
    project_meta.update_key(
        proj,
        study_chain.META_KEY,
        lambda s: {
            **s,
            "records": {
                **s["records"],
                "dynamics": {"stage": "dynamics", "status": R.SKIPPED},
            },
        },
    )
    record = _gate(proj, "dynamics")["dc.chain.dynamics.record"]
    assert record["verdict"] == "fail" and record["facts"][0]["value"] == R.UNREADABLE


def test_only_dynamics_may_be_skipped(proj):
    _run_through(proj, "inputs")
    _record(proj, "load", status=R.SKIPPED, reason="no load yet")
    assert _gate(proj, "load")["dc.chain.load.record"]["verdict"] == "fail"


def test_a_skipped_stage_other_than_dynamics_does_not_settle_its_readers(proj):
    _run_through(proj, "time_base")
    _record(proj, "ram", status=R.SKIPPED, reason="no failure data yet")
    assert _gate(proj, "ram")["dc.chain.ram.record"]["verdict"] == "fail"
    upstream = _gate(proj, "planning")["dc.chain.planning.upstream"]
    assert upstream["verdict"] == "fail" and upstream["facts"][0]["value"] == [
        "ram: skipped"
    ]


def test_the_records_are_read_once_per_gate(proj, monkeypatch):
    calls = []
    real = study_chain.chain_state
    monkeypatch.setattr(
        study_chain, "chain_state", lambda *a, **k: calls.append(1) or real(*a, **k)
    )
    _gate(proj, "report")
    assert len(calls) == 1


def test_the_chain_serves_both_data_centre_templates(proj):
    assert run_profiles.DC_CHAIN_TEMPLATES == ("eh_datacenter", "eh_datacenter_staged")
    marker = json.loads((proj / "eh_template.json").read_text())
    (proj / "eh_template.json").write_text(
        json.dumps({**marker, "id": "eh_datacenter_staged"})
    )
    assert _gate(proj, "inputs")["dc.chain.template"]["verdict"] == "pass"


def test_an_unreadable_store_is_never_not_run(proj):
    (proj / "metadata.json").write_text(
        json.dumps({"name": "p", "study_chain": "garbage"})
    )
    record = _gate(proj, "inputs")["dc.chain.inputs.record"]
    assert record["verdict"] == "fail"
    assert record["facts"][0]["value"] == R.UNREADABLE != R.NOT_RUN


def test_a_project_of_another_template_fails_the_template_rule(proj):
    marker = json.loads((proj / "eh_template.json").read_text())
    (proj / "eh_template.json").write_text(json.dumps({**marker, "id": "eh_site"}))
    assert _gate(proj, "inputs")["dc.chain.template"]["verdict"] == "fail"


def test_each_gate_reads_the_records_afresh(proj):
    assert _gate(proj, "inputs")["dc.chain.inputs.record"]["verdict"] == "fail"
    _record(proj, "inputs", ledger_keys=[IT])
    assert _gate(proj, "inputs")["dc.chain.inputs.record"]["verdict"] == "pass"


def test_a_held_store_lock_does_not_block_the_gate(proj, monkeypatch):
    """The gate only reads: a writer holding the store's lock never stalls it.

    No wall-clock bound (a loaded runner made `< 1.0 s` flaky): once the writer
    holds the lock, any further lock acquire fails at once, so a gate that
    waited on the lock would raise here instead of timing out slowly."""
    from harness import durable

    _record(proj, "inputs", ledger_keys=[IT])
    held, release = threading.Event(), threading.Event()

    def writer(_stored):
        held.set()
        release.wait(5)
        return _stored

    t = threading.Thread(
        target=lambda: project_meta.update_key(proj, study_chain.META_KEY, writer)
    )
    t.start()
    try:
        assert held.wait(5)
        acquires = []

        def spy(*args, **kwargs):
            acquires.append(args)
            raise AssertionError("the gate tried to take the store lock")

        monkeypatch.setattr(durable, "file_lock", spy)
        verdict = _gate(proj, "inputs")["dc.chain.inputs.record"]["verdict"]
        assert acquires == []
        assert verdict == "pass"
    finally:
        release.set()
        t.join(5)


def test_the_harness_run_profiles_are_unchanged():
    """The chain gates are not run stages: eh_datacenter@1 and its staged
    twin stay byte-equal to master (45a4ff5c)."""
    import hashlib

    for ref, digest in PINNED.items():
        profile = run_profiles.resolve(ref)
        text = json.dumps(profile, sort_keys=True, default=str)
        assert hashlib.sha256(text.encode()).hexdigest() == digest, ref
    assert run_profiles.STAGES == (
        "intake",
        "setup",
        "inputs",
        "input_gate",
        "solve",
        "result_gate",
        "explore",
        "report",
        "handoff",
    )


PINNED = {
    "eh_datacenter@1": "ebb695f63f1c9cb861150fadc2bc5076c038c9b416e0fdd233da5b6400520ea7",
    "eh_datacenter_staged@1": "5a5822dc83610f2ad3c04d4bf6954b83121b455e760c4e01d8174e445a865580",
}


def test_a_skipped_stage_upstream_at_any_depth_fails_the_gate(proj):
    """GK B (82) on #2340: ram skipped, planning and dispatch recorded ->
    dispatch fails and names ram, though ram is not its direct upstream."""
    _run_through(proj, "time_base")
    _record(proj, "ram", status=R.SKIPPED, reason="no failure data yet")
    _record(proj, "planning")
    _record(proj, "dispatch")
    upstream = _gate(proj, "dispatch")["dc.chain.dispatch.upstream"]
    assert upstream["verdict"] == "fail"
    assert upstream["facts"][0]["value"] == ["ram: skipped"]


def test_a_skipped_time_base_fails_dynamics(proj):
    _run_through(proj, "load")
    _record(proj, "time_base", status=R.SKIPPED, reason="not yet")
    for stage in ("ram", "planning", "dispatch"):
        _record(proj, stage)
    _record(proj, "dynamics", status=R.SKIPPED, reason="external studies not run yet")
    upstream = _gate(proj, "dynamics")["dc.chain.dynamics.upstream"]
    assert upstream["verdict"] == "fail" and upstream["facts"][0]["value"] == [
        "time_base: skipped"
    ]
