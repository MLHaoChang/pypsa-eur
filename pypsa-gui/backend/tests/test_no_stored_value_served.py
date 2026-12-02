"""AA 24: no stored computed value is served without recalculation.

Nothing caches validation results, checked facts or rendered answers today:
every reuse of a stored record keeps the raw source and recalculates under the
current code. These tests tamper the stored computed fields (and the metric
definitions) and assert the reuse paths recalculate and refuse. A cache that
returned stored facts would pass the tampered record through and fail here. If
one is ever added, key it on (scope, source fingerprint, definition hash) and
keep a test that a definition change forces a fresh calculation.
"""

# ruff: noqa: F811 -- imported shared fixtures.
import copy

import pytest
from fastapi import HTTPException

from harness import calculations
from services import assurance_records
from tests.test_answer_assurance import checked  # noqa: F401
from tests.test_assurance_metrics import solved  # noqa: F401
from tests.test_definition_hash import PROFILE, _remember
from tests.test_workflow_tools import baseline  # noqa: F401


@pytest.fixture
def snapshot(solved, checked):
    owner = assurance_records.actor_id()
    source = assurance_records.capture_dispatch(owner, "G1")
    record = _remember(source, list(calculations.PROFILES[PROFILE][:2]))
    assert record["request_scope"]["retain"]
    return owner, record


def _tampered(owner, record, field):
    """Resave the record with one stored computed value altered (re-sealed)."""
    forged = copy.deepcopy(record)
    value = forged[field]
    if isinstance(value, list) and value:
        value[0] = {**value[0], "value": "9999"} if isinstance(value[0], dict) else "x"
    else:
        forged[field] = {**value, "forged": 1}
    assurance_records.discard(owner, forged["evidence_id"])
    assurance_records.save(forged, forged["evidence_id"])
    return forged


def test_the_untampered_record_is_served(snapshot):
    owner, record = snapshot
    assert (
        assurance_records.evidence(owner, record["evidence_id"])["facts"]
        == (record["facts"])
    )


@pytest.mark.parametrize("field", ["facts", "slots"])
def test_evidence_recalculates_and_refuses_a_forged_stored_value(snapshot, field):
    owner, record = snapshot
    _tampered(owner, record, field)
    with pytest.raises(HTTPException):
        assurance_records.evidence(owner, record["evidence_id"])


@pytest.mark.parametrize("key", ["unit", "formula_id"])
def test_a_definition_change_refuses_the_old_evidence(snapshot, monkeypatch, key):
    owner, record = snapshot
    metric = record["request_scope"]["metrics"][0]
    monkeypatch.setitem(
        calculations.DEFINITIONS,
        metric,
        {**calculations.DEFINITIONS[metric], key: "changed"},
    )
    with pytest.raises(HTTPException):
        assurance_records.evidence(owner, record["evidence_id"])


def test_evidence_recalculates_every_time(snapshot, monkeypatch):
    owner, record = snapshot
    calls = []
    real = calculations.scoped_calculate
    monkeypatch.setattr(
        calculations, "scoped_calculate", lambda *a: calls.append(1) or real(*a)
    )
    assurance_records.evidence(owner, record["evidence_id"])
    assurance_records.evidence(owner, record["evidence_id"])
    assert len(calls) == 2


def test_a_follow_up_naming_an_evidence_id_recalculates(solved, snapshot):
    owner, record = snapshot
    scope = {**record["request_scope"], "evidence_id": record["evidence_id"]}
    assert assurance_records.capture_scoped(owner, scope)["facts"] == record["facts"]
    _tampered(owner, record, "facts")
    with pytest.raises(HTTPException):
        assurance_records.capture_scoped(owner, scope)


def test_a_comparison_reads_its_baseline_through_recalculation(snapshot):
    owner, record = snapshot
    scope = {
        "profile": "comparison-stub/1",
        "comparison_evidence_id": record["evidence_id"],
    }
    # Intact: evidence() serves it, so the failure is the later basis check.
    with pytest.raises(ValueError, match="incompatible_comparison_basis"):
        calculations._comparison({}, scope, owner)
    _tampered(owner, record, "facts")
    with pytest.raises(HTTPException):
        calculations._comparison({}, scope, owner)


def test_remember_recalculates_from_raw_not_from_the_stored_facts(
    solved, checked, monkeypatch
):
    owner = assurance_records.actor_id()
    source = assurance_records.capture_dispatch(owner, "G1")
    real = calculations.scoped_calculate
    marker = []

    def spy(raw, scope):
        marker.append(raw)
        return real(raw, scope)

    monkeypatch.setattr(calculations, "scoped_calculate", spy)
    n = len(marker)
    snapshot = _remember(source, list(calculations.PROFILES[PROFILE][:2]))
    assert len(marker) > n
    assert marker[-1] == snapshot["raw"]
    # A forged source is refused before a snapshot is saved from it.
    forged = _tampered(owner, source, "facts")
    with pytest.raises(HTTPException):
        _remember(forged, list(calculations.PROFILES[PROFILE][:2]))
