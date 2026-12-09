"""
Study harness 53: the stored investment-case report carries the input
fingerprint of the network it was built on, read under the lock the case
build holds (`routers.results._ic_build_case`), kept by the runner from its
per-call `BUILD_STATS` (`investment_case_runner.start_investment_case`).
"""

from __future__ import annotations

import threading
from types import SimpleNamespace

import pytest

from models.finance import InvestmentCaseReport
from services.finance.case import FinanceRefused
from services.finance.investment_case_runner import BUILD_STATS
from tests.fixtures.investment_case.sam import sam_case as S
from tests.test_investment_case_runner import _run


def _recording(build, fp="fp-built"):
    """`build` that writes `fp` into the runner's stats, as the route's build does."""

    def case_fn():
        BUILD_STATS.get()["network_fingerprint"] = fp
        return build()

    return case_fn


# ── the runner keeps what the build read ─────────────────────────────────────


def test_a_done_report_stores_the_fingerprint_its_build_read():
    case = S.to_finance_case("s2")
    record, stored = _run(_recording(lambda: case))
    assert record["status"] == "done", record
    assert InvestmentCaseReport.model_validate(stored).network_fingerprint == "fp-built"


def test_a_refused_build_stores_the_fingerprint_it_read():
    def refuse():
        raise FinanceRefused("missing_inputs", "no capex")

    record, stored = _run(_recording(refuse))
    assert record["status"] == "refused", record
    assert stored["network_fingerprint"] == "fp-built"


def test_a_refusal_before_the_read_stores_none():
    def refuse():
        raise FinanceRefused("missing_inputs", "no capex")

    record, stored = _run(refuse)
    assert record["status"] == "refused" and "network_fingerprint" not in stored


@pytest.mark.parametrize("unread", [None, "", 7])
def test_a_build_that_read_no_fingerprint_stores_none(unread):
    case = S.to_finance_case("s2")
    record, stored = _run(_recording(lambda: case, fp=unread))
    assert record["status"] == "done", record
    assert "network_fingerprint" not in stored


def test_a_build_that_does_not_say_stores_none():
    case = S.to_finance_case("s2")
    _, stored = _run(lambda: case)
    assert "network_fingerprint" not in stored


def test_an_unread_fingerprint_leaves_the_stored_bytes_as_before():
    """GK A (47) G5: no key when None, so a report stored before this change
    validates and dumps back to the same bytes; a read one round-trips."""
    import json

    from services.finance.report import refused_finance_report

    stored = refused_finance_report("x", assumptions_hash="h" * 16).model_dump(
        mode="json"
    )
    assert "network_fingerprint" not in stored
    again = InvestmentCaseReport.model_validate(stored)
    assert again.network_fingerprint is None
    assert json.dumps(again.model_dump(mode="json")) == json.dumps(stored)
    assert "network_fingerprint" not in again.model_dump_json()
    read = refused_finance_report(
        "x", assumptions_hash="h" * 16, network_fingerprint="fp"
    )
    assert (
        InvestmentCaseReport.model_validate(
            read.model_dump(mode="json")
        ).network_fingerprint
        == "fp"
    )


# ── the route's build reads it under the case build's lock ───────────────────


@pytest.fixture
def build_on(monkeypatch):
    """`_ic_build_case` on fakes, with one network lock and an active context
    whose network is `n`; `reads` holds (fingerprinted ctx, lock held) per read."""
    from routers import results
    from services.provenance_graph import runs
    from services.pypsa_service import PyPSAService
    from services.results import baseline as B
    from services.results import finance_case

    lock = threading.Lock()
    n = object()
    ctx = SimpleNamespace(network=n)
    reads: list = []

    def fingerprint(c, *, exact=False):
        reads.append((c, lock.locked()))
        return "fp-live"

    monkeypatch.setattr(runs, "input_fingerprint", fingerprint)
    monkeypatch.setattr(
        finance_case,
        "baseline_plan",
        lambda n, cfg, owner=None: B.BaselinePlan(removed=(), kept=(), flags=()),
    )
    monkeypatch.setattr(
        finance_case, "build_finance_case", lambda *a, **k: SimpleNamespace(flags=())
    )
    monkeypatch.setattr(
        "models.finance.FinanceInputs.model_validate", classmethod(lambda cls, raw: raw)
    )
    monkeypatch.setattr(PyPSAService, "get_lock", staticmethod(lambda: lock))
    monkeypatch.setattr(PyPSAService, "get_active_context", staticmethod(lambda: ctx))

    def make(net=n, **kw):
        return results._ic_build_case(
            net,
            SimpleNamespace(finance={}),
            owner=None,
            lost_load=None,
            project_dir="/nowhere",
            **kw,
        )

    return make, ctx, reads


def _stats(build) -> dict:
    stats: dict = {}
    token = BUILD_STATS.set(stats)
    try:
        build()
    finally:
        BUILD_STATS.reset(token)
    return stats


def test_the_build_reads_the_active_networks_fingerprint_under_its_lock(build_on):
    make, ctx, reads = build_on
    assert _stats(make())["network_fingerprint"] == "fp-live"
    assert reads == [(ctx, True)]


def test_a_build_on_another_network_reads_none(build_on):
    """A sensitivity copy (business-case 20) is not the active network."""
    make, _, reads = build_on
    stats = _stats(make(net=object(), lock=threading.Lock(), result_df=lambda *a: None))
    assert "network_fingerprint" not in stats and reads == []


def test_a_build_outside_the_runner_reads_nothing_into_no_stats(build_on):
    make, _, reads = build_on
    assert BUILD_STATS.get() is None
    assert make()().flags == ()
    assert reads == []  # nobody keeps it: no walk under the lock


def test_a_network_swapped_after_the_request_reads_none(build_on):
    """The identity is checked under the build's lock, not only on the request:
    a context whose network was replaced since does not lend its fingerprint."""
    make, ctx, reads = build_on
    build = make()
    ctx.network = object()
    assert "network_fingerprint" not in _stats(build) and reads == []
