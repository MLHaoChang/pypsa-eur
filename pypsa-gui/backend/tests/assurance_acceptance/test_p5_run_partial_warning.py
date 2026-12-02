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

import hashlib
import json
from datetime import datetime, timedelta, UTC

import pytest

from harness import assurance_shapes
from services import run_evidence
from tests.assurance_acceptance import test_p1_run_as_of as as_of
from tests.assurance_acceptance import test_p1_run_sections as sections
from tests.assurance_acceptance.support import (
    approval,
    public_text,
    text_turn,
    tool_turn,
)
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


def publish(baseline, extra, convergence=None, *, kind="ac_pf", run_id="run-old"):
    _ctx, project_id, root = baseline
    extra_sections = {} if convergence is None else {"ac_pf_convergence": convergence}
    run_evidence.publish_run(
        root,
        project_id,
        run_id=run_id,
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


def test_one_answer_citing_every_metric_keeps_the_warning_first(baseline, harness):
    publish(baseline, counts(5, 8), section())
    shown = [
        ("objective", 1250.5, "EUR"),
        ("ac_pf_converged_count", 5, "snapshots"),
        ("ac_pf_total_snapshots", 8, "snapshots"),
    ]
    draft = json.dumps(
        {
            "schema_version": 1,
            "blocks": [
                {
                    "id": f"run-{metric}",
                    "kind": "observed",
                    "entity_id": "run-old",
                    "metric": metric,
                    "value": value,
                    "unit": unit,
                    "source": {"tool_use_id": "read-run", "path": f"/{metric}"},
                }
                for metric, value, unit in shown
            ],
        }
    )
    approved = approval(as_of.read_run(harness, draft))
    receipt = approved["receipt"]
    assert len(receipt["checked_block_ids"]) == 3
    assert receipt["policy_version"] == "5"
    assert receipt["result_slots"] == [WARNING]
    assert receipt["request_complete"] is False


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
    path = (
        baseline[2] / "run_evidence" / "run-old" / "sections" / "ac_pf_convergence.json"
    )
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


def state(rows, converged=5, total=8):
    return {
        "ac_pf_converged_count": converged,
        "ac_pf_total_snapshots": total,
        "ac_pf_convergence_list": rows,
    }


def test_the_foreground_publish_seals_the_excluded_snapshots():
    rows = [{"snapshot": label, "ok": label not in EXCLUDED} for label in LABELS]
    seal = run_evidence.ac_pf_convergence_section
    assert seal(state(rows), LABELS) == section()
    full = [{"snapshot": label, "ok": True} for label in LABELS]
    assert seal(state(full, 8), LABELS) is None
    assert seal(state(rows[:7]), LABELS) is None


def test_rows_from_another_flow_are_not_sealed():
    """GK B (79) 1: the counts and rows come from one read of one flow."""
    rows = [{"snapshot": label, "ok": label not in EXCLUDED} for label in LABELS]
    seal = run_evidence.ac_pf_convergence_section
    # Same n, a different k: three rows left out but the counts say two.
    assert seal(state(rows, converged=6), LABELS) is None
    other = [{**r, "ok": True} if r["snapshot"] == EXCLUDED[0] else r for r in rows]
    assert seal(state(other), LABELS) is None
    # A label that is not one of the run's snapshots.
    assert seal(state(rows), [x for x in LABELS if x != EXCLUDED[1]]) is None


@pytest.mark.parametrize("ok", [None, 0, "false"])
def test_a_row_not_known_to_converge_is_not_sealed(ok):
    """Unknown is not "did not converge" (AA-12): such a run stays refused."""
    rows = [{"snapshot": label, "ok": label not in EXCLUDED} for label in LABELS]
    rows[LABELS.index(EXCLUDED[0])]["ok"] = ok
    assert run_evidence.ac_pf_convergence_section(state(rows), LABELS) is None


def test_a_follow_up_read_keeps_the_warning_and_the_first_evidence(baseline, harness):
    publish(baseline, counts(5, 8), section())
    _frames, first = read(harness)
    _frames, again = read(harness, "ac_pf_total_snapshots", 8, "snapshots")
    for approved in (first, again):
        assert approved["receipt"]["policy_version"] == "5"
        assert approved["receipt"]["result_slots"][0] == WARNING
        assert approved["receipt"]["request_complete"] is False
    (evidence_id,) = first["receipt"]["evidence_ids"]
    response = harness.client.get(f"/api/chat/evidence/{evidence_id}")
    assert response.status_code == 200
    assert response.json()["adapter_version"] == "run-metrics/2"
    answer = harness.client.get(f"/api/chat/answers/{first['answer_id']}")
    assert answer.status_code == 200, answer.text


def test_a_forged_section_resealed_without_the_key_is_refused(
    baseline, harness, monkeypatch
):
    """GK B (79) 5: the MAC binds the section through its digest."""
    publish(baseline, counts(5, 8), section())
    root = baseline[2] / "run_evidence" / "run-old"
    blob = json.dumps(section(EXCLUDED[:2] + [LABELS[7]]), sort_keys=True).encode()
    (root / "sections" / "ac_pf_convergence.json").write_bytes(blob)
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    manifest["sections"]["ac_pf_convergence"] = {
        "sha256": hashlib.sha256(blob).hexdigest(),
        "bytes": len(blob),
    }
    (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    assert run_evidence.checked_run_metrics("run-old")[1:] == (None, None, "unverified")
    refused_read(harness, monkeypatch, "this run is unverified")


def labels(count):
    start = datetime(2030, 1, 1, tzinfo=UTC)
    return [(start + timedelta(hours=h)).isoformat() for h in range(count)]


def test_the_cap_is_the_widest_labels_one_section_holds():
    cap = run_evidence.EXCLUDED_LABELS_PER_SECTION
    widest = labels(cap)
    assert {len(x) for x in widest} == {run_evidence.LABEL_WIDTH}
    data = {"converged": 10**12, "excluded": widest, "total": 10**12}
    assert len(run_evidence._json_bytes(data)) <= run_evidence.MAX_SECTION_BYTES
    data["excluded"] = labels(cap + 1)
    assert len(run_evidence._json_bytes(data)) > run_evidence.MAX_SECTION_BYTES


def test_a_run_at_the_cap_is_checked_and_its_records_save(baseline, harness):
    cap = run_evidence.EXCLUDED_LABELS_PER_SECTION
    total = cap + 1
    publish(baseline, counts(1, total), section(labels(cap), 1, total))
    _frames, approved = read(harness)
    receipt = approved["receipt"]
    assert receipt["policy_version"] == "5"
    assert receipt["result_slots"][0]["excluded_indices"] == labels(cap)
    assert (
        harness.client.get(f"/api/chat/answers/{approved['answer_id']}").status_code
        == 200
    )
    assert evidence(harness, approved)["adapter_version"] == "run-metrics/2"


def test_a_run_over_the_cap_is_refused_never_truncated(baseline, harness, monkeypatch):
    cap = run_evidence.EXCLUDED_LABELS_PER_SECTION
    total = cap + 2
    # Not sealed with its labels: the section would pass MAX_SECTION_BYTES.
    rows = [{"snapshot": x, "ok": i == 0} for i, x in enumerate(labels(total))]
    assert (
        run_evidence.ac_pf_convergence_section(state(rows, 1, total), labels(total))
        is None
    )
    publish(baseline, counts(1, total))
    calls = as_of.wrap_handler(monkeypatch)
    frames = as_of.read_run(harness)
    assert not calls
    result = as_of.run_result(frames)
    assert result["error_kind"] == "too_many_excluded_snapshots"
    assert str(cap) in result["message"]
    assert not approval(frames)["receipt"]["evidence_ids"]
    # The other checked reads still name it partly converged.
    assert run_evidence.checked_run_manifest("run-old")[1:] == (
        None,
        f"partly_converged (1 of {total} snapshots converged)",
    )


def test_run_metrics_2_is_the_run_metrics_1_shape_under_its_own_id():
    one, two = (
        assurance_shapes.EVIDENCE[v].model_json_schema()
        for v in ("run-metrics/1", "run-metrics/2")
    )
    assert two["properties"]["adapter_version"]["const"] == "run-metrics/2"
    for schema in (one, two):
        del schema["properties"]["adapter_version"], schema["title"]
    assert one == two


# sha256 of the snapshot's `run-metrics/1` entry (sort_keys JSON) on master
# 9623fae, before AA-25: the contract change is additive only (GK B (79) 3).
RUN_METRICS_1_SHA256 = (
    "6b005f9e8f4e94756dcb58bf4381c143cbbdf383ad1b38672d1c440056e70df0"
)


def test_the_snapshot_keeps_run_metrics_1_byte_equal_and_adds_run_metrics_2():
    from harness.assurance_contracts import SNAPSHOT

    identity = json.loads(SNAPSHOT.read_text(encoding="utf-8"))["evidence_identity"]
    one = json.dumps(identity["run-metrics/1"], sort_keys=True).encode()
    assert hashlib.sha256(one).hexdigest() == RUN_METRICS_1_SHA256
    # The /2 entry is the /1 entry under its own adapter id, nothing more.
    assert (
        json.dumps(identity["run-metrics/2"], sort_keys=True)
        .replace("run-metrics/2", "run-metrics/1")
        .replace("run_metrics_v2", "run_metrics_v1")
        == one.decode()
    )


# Each clause of the label guard has its own killing case (review-gk.md).
@pytest.mark.parametrize(
    ("converged", "total", "excluded", "kept"),
    [
        (5, 8, EXCLUDED, True),
        (0, 3, LABELS[:3], True),  # nothing converged is still partly converged
        (5.0, 8, EXCLUDED, False),
        (5, 8.0, EXCLUDED, False),
        (5, 8, tuple(EXCLUDED), False),
        (8, 8, [], False),
        (-1, 2, LABELS[:3], False),
        (5, 8, EXCLUDED[:2] + [""], False),
        (5, 8, EXCLUDED[:2] + ["x" * run_evidence.LABEL_WIDTH], True),
        (5, 8, EXCLUDED[:2] + ["x" * (run_evidence.LABEL_WIDTH + 1)], False),
    ],
    ids=[
        "valid",
        "none_converged",
        "float_converged",
        "float_total",
        "tuple",
        "fully_converged",
        "negative",
        "empty_label",
        "widest_label",
        "too_wide",
    ],
)
def test_each_clause_of_the_label_guard(converged, total, excluded, kept):
    result = run_evidence._valid_excluded(converged, total, excluded)
    assert (result is not None) is kept
    if kept:
        assert result == list(excluded)


def test_the_label_guard_holds_at_most_the_cap():
    cap = run_evidence.EXCLUDED_LABELS_PER_SECTION
    assert run_evidence._valid_excluded(0, cap, labels(cap)) == labels(cap)
    assert run_evidence._valid_excluded(0, cap + 1, labels(cap + 1)) is None


@pytest.mark.parametrize(
    "rows",
    [
        "not a list",
        [["2026-01-01T00:00:00", True]]
        + [{"snapshot": x, "ok": True} for x in LABELS[1:]],
    ],
    ids=["rows_not_list", "row_not_dict"],
)
def test_malformed_rows_are_not_sealed(rows):
    assert run_evidence.ac_pf_convergence_section(state(rows, 7, 8), LABELS) is None


@pytest.mark.parametrize(
    "convergence",
    [["not", "a", "dict"], {"converged": 5.0, "total": 8, "excluded": EXCLUDED}],
    ids=["not_a_dict", "float_counts"],
)
def test_a_malformed_section_stays_refused(baseline, harness, monkeypatch, convergence):
    publish(baseline, counts(5, 8), convergence)
    refused_read(
        harness,
        monkeypatch,
        "this run is partly converged (5 of 8 snapshots converged)",
    )


def test_a_converged_run_reads_no_labels(baseline):
    publish(baseline, counts(8, 8), section())
    _project, manifest, excluded, status = run_evidence.checked_run_metrics("run-old")
    assert manifest is not None and excluded is None and status == "completed"


def test_a_flow_where_no_snapshot_converged_is_sealed_whole():
    rows = [{"snapshot": label, "ok": False} for label in LABELS]
    assert run_evidence.ac_pf_convergence_section(state(rows, 0, 8), LABELS) == section(
        LABELS, 0, 8
    )


def test_multi_period_labels_are_the_timesteps():
    import pandas as pd

    steps = pd.date_range("2030-01-01", periods=2, freq="h")
    index = pd.MultiIndex.from_product([[2030], steps])

    class Ctx:
        network = type("N", (), {"snapshots": index})()

    assert run_evidence._snapshot_labels(Ctx()) == [s.isoformat() for s in steps]
    flat = type("C", (), {"network": type("N", (), {"snapshots": steps})()})()
    assert run_evidence._snapshot_labels(flat) == [s.isoformat() for s in steps]


def test_a_section_that_is_not_an_object_stays_refused(baseline, harness, monkeypatch):
    publish(baseline, counts(5, 8), 5)
    refused_read(
        harness,
        monkeypatch,
        "this run is partly converged (5 of 8 snapshots converged)",
    )


def read_two_runs(harness):
    """One turn reads run-old then run-new and cites a metric of each."""
    draft = json.dumps(
        {
            "schema_version": 1,
            "blocks": [
                {
                    "id": f"{call}-objective",
                    "kind": "observed",
                    "entity_id": run_id,
                    "metric": "objective",
                    "value": 1250.5,
                    "unit": "EUR",
                    "source": {"tool_use_id": call, "path": "/objective"},
                }
                for call, run_id in (("read-a", "run-old"), ("read-b", "run-new"))
            ],
        }
    )
    frames = harness.run(
        [
            tool_turn("get_run_evidence", {"run_id": "run-old"}, call_id="read-a"),
            tool_turn("get_run_evidence", {"run_id": "run-new"}, call_id="read-b"),
            text_turn(draft),
            text_turn(draft),
        ]
    )
    return approval(frames)["receipt"]


def test_a_partial_run_read_before_a_converged_one_keeps_its_warning(baseline, harness):
    """GK B (80): every captured run's warnings, not the last record's."""
    publish(baseline, counts(5, 8), section())
    publish(baseline, counts(8, 8), run_id="run-new")
    receipt = read_two_runs(harness)
    assert len(receipt["evidence_ids"]) == 2
    assert receipt["policy_version"] == "5"
    assert receipt["result_slots"] == [WARNING]
    assert receipt["request_complete"] is False


def test_two_partial_runs_keep_both_warnings(baseline, harness):
    publish(baseline, counts(5, 8), section())
    other = [LABELS[0], LABELS[3]]
    publish(baseline, counts(6, 8), section(other, 6, 8), run_id="run-new")
    receipt = read_two_runs(harness)
    second = {
        **WARNING,
        "reason": "partly_converged (6 of 8 snapshots converged)",
        "valid_snapshots": 6,
        "excluded_indices": other,
    }
    assert receipt["policy_version"] == "5"
    assert receipt["result_slots"] == [WARNING, second]
    assert receipt["request_complete"] is False
