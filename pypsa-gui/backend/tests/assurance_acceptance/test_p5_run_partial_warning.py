"""AA-25: a partly converged run's key results carry a required warning slot.

`run-metrics/1` refuses a run whose AC power flow converged at only some
snapshots (A1.6/A1.7, test_p1_run_convergence). The run manifest records one
convergence source, the AC power flow after LOPF, as two counts. A run that
also seals the `ac_pf_convergence` section naming the snapshots that did not
converge is checked as `run-metrics/2`: the record of `/1` plus AA-13's
required warning slot (`ac_pf_convergence`). The answer's receipt is policy "5"
with that slot first and `request_complete` false, whatever metrics the answer
shows. A fully converged run keeps `run-metrics/1`, byte for byte; a partly
converged run without a matching section stays refused.
"""

# ruff: noqa: F811 -- imported shared fixtures.

import json

import pytest

from harness import assurance_shapes
from services import run_evidence
from tests.assurance_acceptance import test_p1_run_as_of as as_of
from tests.assurance_acceptance import test_p1_run_sections as sections
from tests.assurance_acceptance.support import approval, public_text
from tests.assurance_acceptance.test_p1_run_convergence import (
    counts,
    refused_read,
)

LABELS = [f"2026-01-01T{h:02d}:00:00" for h in range(8)]
EXCLUDED = [LABELS[2], LABELS[5], LABELS[6]]
WARNING = {
    "metric": "ac_pf_convergence",
    "disposition": "warning",
    "reason": "partly_converged (5 of 8 snapshots converged)",
    "valid_snapshots": 5,
    "requested_snapshots": 8,
    "excluded_indices": EXCLUDED,
}


def publish(baseline, extra, convergence=None, *, kind="ac_pf"):
    _ctx, project_id, root = baseline
    extra_sections = {} if convergence is None else {"ac_pf_convergence": convergence}
    run_evidence.publish_run(
        root,
        project_id,
        run_id="run-old",
        kind=kind,
        status="completed",
        started_at="2026-10-02T10:00:00+00:00",
        finished_at=as_of.FINISHED,
        mode="ac_pf",
        fingerprint="fp-1",
        metrics={"objective": {"value": 1250.5, "unit": "EUR"}, **extra},
        sections={"summary": sections.SUMMARY, **extra_sections},
        error=None,
    )


def section(excluded=EXCLUDED, converged=5, total=8):
    return {"converged": converged, "total": total, "excluded": list(excluded)}


def read(harness, metric="objective", value=1250.5, unit="EUR"):
    frames = as_of.read_run(harness, as_of.run_draft(value, metric, unit))
    return frames, approval(frames)


def evidence(harness, approved):
    (evidence_id,) = approved["receipt"]["evidence_ids"]
    return harness.client.get(f"/api/chat/evidence/{evidence_id}").json()


@pytest.mark.parametrize(
    ("metric", "value", "unit"),
    [
        ("objective", 1250.5, "EUR"),
        ("ac_pf_converged_count", 5, "snapshots"),
        ("ac_pf_total_snapshots", 8, "snapshots"),
    ],
)
def test_a_partly_converged_run_keeps_its_warning_whatever_metric_is_shown(
    baseline, harness, metric, value, unit
):
    publish(baseline, counts(5, 8), section())
    frames, approved = read(harness, metric, value, unit)
    receipt = approved["receipt"]
    assert receipt["policy_version"] == "5"
    assert receipt["result_slots"][0] == WARNING
    assert all(s["disposition"] != "warning" for s in receipt["result_slots"][1:])
    assert receipt["request_complete"] is False
    assert (
        "ac_pf_convergence: partly_converged (5 of 8 snapshots converged)"
        in receipt["limitations"]
    )
    assurance_shapes.RECEIPTS["5"].model_validate(receipt)
    record = evidence(harness, approved)
    assert record["adapter_version"] == "run-metrics/2"
    # Hidden like AA-13's: the receipt shows the slot, validity its line.
    assert "required_warnings" not in record
    assert record["validity"]["warnings"][-1] == (
        "ac_pf_convergence: partly_converged (5 of 8 snapshots converged)"
    )
    assert assurance_shapes.evidence_model(record).model_validate(record)
    assert public_text(frames)


def test_a_fully_converged_run_stays_run_metrics_1(baseline, harness):
    publish(baseline, counts(8, 8))
    _frames, approved = read(harness)
    receipt = approved["receipt"]
    assert approved["verdict"] == "passed"
    assert receipt["policy_version"] == "1"
    assert "result_slots" not in receipt and "request_complete" not in receipt
    record = evidence(harness, approved)
    assert record["adapter_version"] == "run-metrics/1"
    assert "required_warnings" not in record


@pytest.mark.parametrize(
    "convergence",
    [
        None,
        section(EXCLUDED[:2]),
        section(EXCLUDED + [LABELS[7]]),
        section(converged=6),
        section(total=9),
        section([EXCLUDED[0], EXCLUDED[0], EXCLUDED[1]]),
        section([EXCLUDED[0], EXCLUDED[1], 7]),
        {"excluded": EXCLUDED},
        section([]),
    ],
    ids=[
        "no_section",
        "too_few_labels",
        "too_many_labels",
        "converged_mismatch",
        "total_mismatch",
        "repeated_label",
        "non_string_label",
        "no_counts",
        "empty",
    ],
)
def test_a_partly_converged_run_without_a_matching_section_stays_refused(
    baseline, harness, monkeypatch, convergence
):
    publish(baseline, counts(5, 8), convergence)
    refused_read(
        harness,
        monkeypatch,
        "this run is partly converged (5 of 8 snapshots converged)",
    )


def test_a_run_not_known_to_have_converged_stays_refused(
    baseline, harness, monkeypatch
):
    publish(baseline, {}, section())
    refused_read(harness, monkeypatch, "this run is not known to have converged")


def test_the_other_checked_reads_of_a_partly_converged_run_stay_refused(
    baseline, harness, monkeypatch
):
    publish(baseline, counts(5, 8), section())
    assert run_evidence.checked_run_manifest("run-old")[1:] == (
        None,
        "partly_converged (5 of 8 snapshots converged)",
    )
    sections.refused(
        harness,
        monkeypatch,
        {"run_id": "run-old", "section": "summary"},
        "this run is partly converged (5 of 8 snapshots converged)",
    )


def test_a_rewritten_convergence_section_makes_the_run_unavailable(
    baseline, harness, monkeypatch
):
    publish(baseline, counts(5, 8), section())
    _frames, approved = read(harness)
    (evidence_id,) = approved["receipt"]["evidence_ids"]
    path = baseline[2] / "run_evidence" / "run-old" / "sections" / "ac_pf_convergence.json"
    path.write_text(json.dumps(section(LABELS[:3])), encoding="utf-8")
    response = harness.client.get(f"/api/chat/evidence/{evidence_id}")
    assert response.status_code == 409, response.text
    refused_read(harness, monkeypatch, "this run is unverified")


def test_the_warning_survives_a_failed_draft(baseline, harness):
    publish(baseline, counts(5, 8), section())
    frames, approved = read(harness, "objective", 999.0)
    receipt = approved["receipt"]
    assert receipt["policy_version"] == "5"
    assert receipt["result_slots"][0] == WARNING
    assert receipt["request_complete"] is False


def test_the_foreground_publish_seals_the_excluded_snapshots(monkeypatch):
    rows = [{"snapshot": label, "ok": label not in EXCLUDED} for label in LABELS]
    rows[6]["ok"] = None
    assert run_evidence.ac_pf_convergence_section(
        {"ac_pf_converged_count": 5, "ac_pf_total_snapshots": 8,
         "ac_pf_convergence_list": rows}
    ) == section()
    full = [{"snapshot": label, "ok": True} for label in LABELS]
    assert run_evidence.ac_pf_convergence_section(
        {"ac_pf_converged_count": 8, "ac_pf_total_snapshots": 8,
         "ac_pf_convergence_list": full}
    ) is None
    assert run_evidence.ac_pf_convergence_section(
        {"ac_pf_converged_count": 5, "ac_pf_total_snapshots": 8,
         "ac_pf_convergence_list": rows[:7]}
    ) is None


def test_run_metrics_2_is_the_run_metrics_1_shape_under_its_own_id():
    one, two = (
        assurance_shapes.EVIDENCE[v].model_json_schema()
        for v in ("run-metrics/1", "run-metrics/2")
    )
    assert two["properties"]["adapter_version"]["const"] == "run-metrics/2"
    for schema in (one, two):
        del schema["properties"]["adapter_version"], schema["title"]
    assert one == two
