"""DC study chain 35: `study_chain_gate`, through the chat loop's dispatch.

The tool reads one stage's gate on the active project. Its refusals each carry
an `error_kind`: unknown stage, a project that is not a data-centre template,
an unreadable record, and a project the acting user cannot open.
"""

from __future__ import annotations

import json

import pytest

from services import chat_tools, project_meta, study_chain
from services.study_chain import NetworkProbe
from services.study_chain import record as R
from tests import test_viewer_role_gate as gate

TOOL = "study_chain_gate"

as_user = gate.as_user
baseline = gate.baseline
helpers_state = gate.helpers_state
world = gate.world


@pytest.fixture
def dc(world, monkeypatch):
    (world["path"] / "eh_template.json").write_text(
        json.dumps({"id": "eh_datacenter", "ledger": []})
    )
    monkeypatch.setattr(
        study_chain, "network_probe", lambda name, key: NetworkProbe("net-a", None)
    )
    return world


def _dispatch(world, user, stage):
    from harness.loop import dispatch_tool_call
    from harness.session import ChatSession
    from services.pypsa_service import PyPSAService

    binding = PyPSAService.bind_request_context(world["ctx"])
    chat_tools.set_acting_user(user)
    try:
        frames = list(
            dispatch_tool_call(
                ChatSession(),
                {"id": "gate", "name": TOOL, "input": {"stage": stage}},
                [],
            )
        )
    finally:
        PyPSAService.reset_request_context(binding)
    errors = [d for e, d in frames if e == "tool_error"]
    results = [d for e, d in frames if e == "tool_result"]
    return errors, results


def _result(world, stage, user=None):
    errors, results = _dispatch(world, user or world["viewer"], stage)
    assert not errors, errors
    out = results[-1].get("result", results[-1])
    return json.loads(out) if isinstance(out, str) else out


def _kind(world, stage, user=None):
    errors, _ = _dispatch(world, user or world["viewer"], stage)
    assert errors, "expected a refusal"
    return errors[0].get("error_kind")


def test_the_schema_enum_is_the_record_stages():
    from harness.catalogue_tools.study_chain_gate import STAGE_ENUM, TOOLS

    assert STAGE_ENUM == list(R.STAGES)
    schema = TOOLS[0]["input_schema"]
    assert schema["properties"]["stage"]["enum"] == list(R.STAGES)
    assert schema["required"] == ["stage"]


def test_a_member_reads_a_stage_that_has_not_run(dc):
    out = _result(dc, "inputs")
    assert out["passed"] is False and out["status"] == R.NOT_RUN
    rules = {r["rule"]: r for r in out["rules"]}
    assert rules["dc.chain.template"]["verdict"] == "pass"
    assert rules["dc.chain.inputs.record"]["verdict"] == "fail"
    assert all(r["basis"] for r in out["rules"])


def test_each_call_reads_the_records_afresh(dc):
    assert _result(dc, "inputs")["passed"] is False
    study_chain.record_stage(dc["path"], "inputs")
    out = _result(dc, "inputs")
    assert (
        out["passed"] is True
        and out["status"] == R.DONE
        and out["freshness"] == R.FRESH
    )


def test_dynamics_skipped_reads_as_not_run_yet_with_its_reason(dc):
    for stage in R.STAGES[:6]:
        kw = {"network_fingerprint": "net-a"} if stage in R.READS_NETWORK else {}
        study_chain.record_stage(dc["path"], stage, **kw)
    study_chain.record_stage(
        dc["path"], "dynamics", status=R.SKIPPED, reason="external studies not run yet"
    )
    out = _result(dc, "dynamics")
    assert out["passed"] is True and out["status"] == R.SKIPPED
    assert out["skip_reason"] == "external studies not run yet"


def test_an_unreadable_record_is_refused_never_not_run(dc):
    project_meta.update_key(
        dc["path"],
        study_chain.META_KEY,
        lambda _: {
            "schema_version": 1,
            "records": {"inputs": {"stage": "inputs", "status": "bogus"}},
        },
    )
    assert _kind(dc, "inputs") == "study_chain_unreadable"


def test_an_unreadable_marker_is_refused(dc):
    (dc["path"] / "eh_template.json").write_text("not json")
    assert _kind(dc, "inputs") == "study_chain_unreadable"


def test_a_non_dc_project_is_refused(world):
    (world["path"] / "eh_template.json").write_text(json.dumps({"id": "eh_site"}))
    assert _kind(world, "inputs") == "not_a_dc_project"


def test_a_project_without_a_marker_is_refused(world):
    (world["path"] / "eh_template.json").unlink(missing_ok=True)
    assert _kind(world, "inputs") == "not_a_dc_project"


def test_an_unknown_stage_is_refused(dc):
    assert _kind(dc, "stage_nine") == "unknown_study_chain_stage"


def test_a_user_without_access_is_refused(dc, _auth_db):
    stranger = gate._member(dc["session_local"], gate._org_of(dc))
    assert _kind(dc, "inputs", user=stranger) == "project_access_denied"


def test_the_staged_template_is_served(dc):
    (dc["path"] / "eh_template.json").write_text(
        json.dumps({"id": "eh_datacenter_staged", "ledger": []})
    )
    rules = {r["rule"]: r for r in _result(dc, "inputs")["rules"]}
    assert rules["dc.chain.template"]["verdict"] == "pass"


@pytest.mark.parametrize("status,kind", [(404, "project_not_found"), (403, None)])
def test_a_missing_project_is_named_and_other_refusals_pass_through(
    monkeypatch, status, kind
):
    from fastapi import HTTPException

    from services.chat_dispatchers import study_chain_gate as D

    def refuse():
        raise HTTPException(status, detail="nope")

    monkeypatch.setattr(chat_tools, "_report_project", refuse)
    with pytest.raises(HTTPException) as exc:
        D.study_chain_gate("inputs")
    assert exc.value.status_code == status
    detail = exc.value.detail
    assert (detail.get("error_kind") if isinstance(detail, dict) else None) == kind


def test_a_held_mutation_lock_never_blocks_the_real_probe(world):
    """GK B (82): the gate runs the real network probe while another thread
    holds the project's mutation lock; it answers at once, and a record it
    cannot compare reads not_evaluated, never a pass from a write in flight."""
    import threading
    import time

    (world["path"] / "eh_template.json").write_text(
        json.dumps({"id": "eh_datacenter", "ledger": []})
    )
    ctx = world["ctx"]
    study_chain.record_stage(world["path"], "inputs")
    study_chain.record_stage(
        world["path"], "load", network_fingerprint="pinned-before-the-write"
    )
    held, release = threading.Event(), threading.Event()

    def writer():
        with ctx.mutation_lock:
            held.set()
            release.wait(10)

    t = threading.Thread(target=writer)
    t.start()
    try:
        assert held.wait(5)
        start = time.monotonic()
        out = _result(world, "load")
        assert time.monotonic() - start < 2.0
        record = {r["rule"]: r for r in out["rules"]}["dc.chain.load.record"]
        assert record["verdict"] in ("fail", "not_evaluated")
        assert out["passed"] is False
    finally:
        release.set()
        t.join(10)
