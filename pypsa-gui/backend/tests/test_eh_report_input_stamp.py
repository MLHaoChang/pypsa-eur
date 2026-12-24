# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""Template-e2e 52 (GK C1 on #2092): the stored EH report carries the input stamp of
the network it was computed on, and says whether that network is still the open one.

GK A on te 52: B1 the stamp is the live input read in the study's hold, so a study
with no edits since reads current; B2 three-valued, never current by default; B3 the
read never waits and hashes only once a report is in hand."""

from __future__ import annotations

from services.adequacy import eh_report as R
from services.adequacy import front_runner
from services.adequacy.island_config import SIDECAR_NAME as ISLAND
from services.study_chain import _quiet
from services.workflow_tools import vouching_recipes
from tests.test_eh_study_private_context import _record, _run, project  # noqa: F401


def _fresh(report, record, ctx, quiet=None):
    return R.report_freshness(report, record, ctx, quiet or (lambda: _quiet(ctx)))


def test_a_finished_study_with_no_edits_reads_current(project):  # noqa: F811
    n, live, d = project
    report = _run(n, live)
    stamp = report.input_stamp
    assert stamp["recipe"] == R.INPUT_STAMP_RECIPE
    assert stamp["version"] == vouching_recipes()[0].version
    assert stamp["digest"]
    record = _record(d, front_runner.study_basis(d))
    assert _fresh(report, record, live) == {"state": "current", "reason": None}

    # The network edited afterwards: stale, by its digest.
    n.generators.loc[n.generators.index[0], "p_nom"] += 1.0
    live.network_revision += 1
    assert _fresh(report, record, live) == {
        "state": "stale",
        "reason": "network_changed",
    }


def test_a_study_from_before_a_solve_rule_reads_stale(project, monkeypatch):  # noqa: F811
    """The study solves the network too, so a corrected rule makes its figures old without an edit."""
    from services.solver import solve_rules

    monkeypatch.setattr(solve_rules, "RULES", {})
    n, live, d = project
    before = _run(n, live)
    record = _record(d, front_runner.study_basis(d))
    assert "solve_rules" not in before.input_stamp
    monkeypatch.setattr(solve_rules, "RULES", {"r": (1, lambda net, cfg: True)})
    assert _fresh(before, record, live) == {"state": "stale", "reason": "solve_rules"}
    after = _run(n, live)
    assert after.input_stamp["solve_rules"] == {"r": 1}
    assert _fresh(after, record, live) == {"state": "current", "reason": None}
    monkeypatch.setattr(solve_rules, "RULES", {"r": (2, lambda net, cfg: True)})
    assert _fresh(after, record, live)["reason"] == "solve_rules"


def test_a_sidecar_edit_reads_stale(project):  # noqa: F811
    n, live, d = project
    report = _run(n, live)
    record = _record(d, front_runner.study_basis(d))
    (d / ISLAND).write_bytes(b'{"edited": true}')
    assert _fresh(report, record, live) == {
        "state": "stale",
        "reason": "sidecars_changed",
    }


def test_only_the_network_the_study_read_is_stamped(project):  # noqa: F811
    n, live, _d = project
    assert _run(n.copy(), live).input_stamp is None  # not source_ctx's network
    assert _run(n, None).input_stamp is None  # no project context


def test_never_current_by_default(project):  # noqa: F811
    n, live, d = project
    report = _run(n, live)
    record = _record(d, front_runner.study_basis(d))

    def unknown(rep, rec=record, ctx=live, quiet=None):
        out = _fresh(rep, rec, ctx, quiet)
        assert out["state"] == "unknown", out
        return out["reason"]

    stamp = dict(report.input_stamp)
    assert unknown(report.model_copy(update={"input_stamp": None})) == "no_stamp"
    for bad in (
        {**stamp, "version": -1},
        {**stamp, "recipe": "network_fingerprint"},
        {**stamp, "digest": ""},
        {**stamp, "digest": 123},
        {**stamp, "form": "exact"},
        {k: v for k, v in stamp.items() if k != "form"},
        {**stamp, "solve_rules": ["co2_hourly_efficiency"]},
        {**stamp, "solve_rules": "co2_hourly_efficiency"},
        {**stamp, "solve_rules": None},
        "v2:abc",
    ):
        assert (
            unknown(report.model_copy(update={"input_stamp": bad}))
            == "stamp_unreadable"
        )
    assert unknown(report, ctx=None) == "no_project"
    # A write in flight: never hashed mid-write, never current.
    _drop_cached_fingerprint(live)
    assert unknown(report, quiet=lambda: None) == "network_busy"
    # No record, or a record from before the sidecar basis.
    assert unknown(report, rec=None) == "no_sidecar_basis"
    assert unknown(report, rec=_record(d, None)) == "no_sidecar_basis"
    # A project with no directory: a later save may add sidecars (GK A (51) #4).
    assert unknown(report, rec=_record(None, None)) == "no_sidecar_basis"


def test_inputs_that_cannot_be_hashed_read_unknown(project, monkeypatch):  # noqa: F811
    from services.provenance_graph import runs

    n, live, d = project
    report = _run(n, live)
    monkeypatch.setattr(runs, "settled_input_fingerprint", lambda *a, **k: (True, None))
    out = _fresh(report, _record(d, front_runner.study_basis(d)), live)
    assert out == {"state": "unknown", "reason": "inputs_unreadable"}


def _drop_cached_fingerprint(ctx):
    """A fingerprint cached for this state would answer without hashing; drop it so
    the in-flight path is the one read."""
    from services.provenance_graph import runs

    with runs._cache_lock:
        runs._cache.clear()
    ctx.network_revision += 1


def test_the_payload_reads_freshness_only_with_a_report_in_hand():
    calls = []

    def freshness(report, record):
        calls.append(report)
        return {"state": "unknown", "reason": "no_stamp"}

    assert R.eh_reference_design_http_payload({}, None, freshness=freshness) == (
        None,
        204,
    )
    assert calls == []  # B3: no report, no network read


def test_the_payload_and_export_carry_the_stamp_and_its_freshness(project):  # noqa: F811
    n, live, d = project
    store: dict = {}
    report = _run(n, live, store=store)
    record = _record(d, front_runner.study_basis(d))
    body, status = R.eh_reference_design_http_payload(
        store, record, freshness=lambda rep, rec: _fresh(rep, rec, live)
    )
    assert status == 200
    assert body["input_stamp"] == report.input_stamp
    assert body["inputs_freshness"] == {"state": "current", "reason": None}
    body, _ = R.eh_reference_design_http_payload(store, record)
    assert "inputs_freshness" not in body  # only when asked for


def _stored_report(ctx):
    """A report stamped with the open project's current inputs, in its store."""
    from models.energy_hub import ReferenceDesignReport

    report = ReferenceDesignReport(
        archetype="strong_grid",
        pack_hash="a",
        assumptions_hash="b",
        input_stamp=R.input_stamp(ctx),
    )
    R.store_eh_report(ctx.solver_state, report)
    return report


def test_the_route_serves_inputs_freshness(client, install_network):
    import threading

    from services.provenance_graph import runs
    from services.pypsa_service import PyPSAService
    from tests.test_energy_hub_study import _ens_bind_network

    n = install_network(_ens_bind_network())
    ctx = PyPSAService.get_active_context()
    report = _stored_report(ctx)
    assert report.input_stamp["form"] == "plain"
    body = client.get("/api/results/eh_reference_design").json()
    assert body["input_stamp"] == report.input_stamp
    # The digest matches; with no study record there is no sidecar basis.
    assert body["inputs_freshness"] == {
        "state": "unknown",
        "reason": "no_sidecar_basis",
    }

    # A write in flight (the lock held elsewhere): never hashed, never current.
    _drop_cached_fingerprint(ctx)
    held, release = threading.Event(), threading.Event()

    def hold():
        with ctx.mutation_lock:
            held.set()
            release.wait(10)

    t = threading.Thread(target=hold)
    t.start()
    try:
        assert held.wait(10)
        body = client.get("/api/results/eh_reference_design").json()
        assert body["inputs_freshness"] == {
            "state": "unknown",
            "reason": "network_busy",
        }
    finally:
        release.set()
        t.join()

    try:
        n.generators.loc[n.generators.index[0], "p_nom"] += 1.0
        ctx.network_revision += 1
        body = client.get("/api/results/eh_reference_design").json()
        assert body["inputs_freshness"] == {
            "state": "stale",
            "reason": "network_changed",
        }
    finally:
        with runs._cache_lock:
            runs._cache.clear()
