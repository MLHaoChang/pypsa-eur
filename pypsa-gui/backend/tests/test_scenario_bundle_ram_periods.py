"""The bundle's RAM stage on a staged network (gridspine-coherence 04): what
its record and file keep of every investment period, and how a record made
before that reads."""

# ruff: noqa: F811 -- imported shared fixtures.
from __future__ import annotations

import json
import pathlib
import threading
from types import SimpleNamespace

import pandas as pd
import pytest

from services import project_meta, study_chain
from services.adequacy import ram_exchange as X
from services.reports import chapters as C
from services.study_chain import availability as AV
from services.study_chain import bundle as B
from services.study_chain import bundle_chain as BC
from services.study_chain import ram_stage as RS
from services.study_chain import record as R
from tests.test_adequacy_rbd_periods import (
    PERIODS,
    _flat_import,
    _unsupplied,
    _without_load,
    flat,
    staged,
)
from tests.test_scenario_bundle_chain import made  # noqa: F401
from tests.test_template_marker import (  # noqa: F401
    baseline,
    dc_marker,
    eh_base,
)


def run_ram(made, monkeypatch, n, target):
    """The RAM stage alone, on ``n``, in the first fork's folder."""
    monkeypatch.setattr(BC, "_fork_network", lambda r, notes=True: (n, None))
    r = BC.StageRun(
        fork_dir=made.dirs[0],
        fork_name=made.names[0],
        run_id="r1",
        ctx=None,
        network_fingerprint="fp",
        ledger_keys=[],
        overrides={B.AVAILABILITY_TARGET: target},
        stop_event=threading.Event(),
    )
    BC._run_ram(r)
    return study_chain.stored_records(made.dirs[0])["ram"], r


def test_the_record_and_the_file_keep_every_period(made, monkeypatch):
    rec, _ = run_ram(made, monkeypatch, staged(), 0.99)
    assert rec["status"] == R.DONE
    assert rec["by_period"]["period"] == 2035
    assert [p["period"] for p in rec["by_period"]["periods"]] == list(PERIODS)
    stored = json.loads((made.dirs[0] / BC.RAM_FILE).read_text())
    assert stored["check"]["period"] == 2035
    assert stored["by_period"] == rec["by_period"]
    assert not stored["check"]["meets_target"]


def test_a_period_that_refuses_the_floor_skips_the_stage_by_name(made, monkeypatch):
    rec, r = run_ram(made, monkeypatch, staged(), 0.999)
    assert rec["status"] == R.SKIPPED and not rec["constraints_out"]
    assert rec["reason"] == (
        "No firm floor is held: in 2030, every unit in the diagram would have "
        "to be assumed out to meet the goal."
    )
    assert [p["period"] for p in rec["by_period"]["periods"]] == list(PERIODS)
    # Planning repeats the reason and holds no floor.
    assert BC._ram_rows(r) == ([], rec["reason"])


def test_missing_outage_data_is_named_with_its_period(made, monkeypatch):
    n = staged()
    n.generators.loc["grid_supply", "carrier"] = "unknown"
    n.generators.loc["grid_supply", "outage_rate_value"] = float("nan")
    rec, _ = run_ram(made, monkeypatch, n, 0.99)
    assert "in 2030 (no outage data for grid_supply)" in rec["reason"]


def test_periods_without_a_diagram_skip_the_stage_by_name(made, monkeypatch):
    rec, _ = run_ram(made, monkeypatch, _unsupplied(staged(), 2030, 2035), 0.99)
    assert rec["reason"] == (
        "No firm floor is held: there is no reliability diagram for 2030 and 2035."
    )
    got = rec["by_period"]["periods"]
    assert [p["period"] for p in got] == list(PERIODS)
    assert got[0]["availability"] > 0.99 and "reason" not in got[0]
    for p in got[1:]:
        assert p["availability"] is None and p["reason"] == AV.NO_DIAGRAM_REASON
    # E4-62: a period that misses the goal is said, though another has no diagram.
    rec, _ = run_ram(made, monkeypatch, _unsupplied(staged(), 2030, 2035), 0.99999)
    assert rec["reason"] == (
        "No firm floor is held: there is no reliability diagram for 2030 and 2035. The "
        "availability goal is missed in 2027 and not judged in 2030 and 2035."
    )


def test_the_skip_reasons_list_the_years_in_words():
    assert RS._no_floor_in(
        {
            2030: f"{X.FLEET_ALL_OUT} (no outage data for g1)",
            2035: X.FLEET_ALL_OUT,
        }
    ) == (
        "No firm floor is held: in 2030 (no outage data for g1) and 2035, every "
        "unit in the diagram would have to be assumed out to meet the goal."
    )


def test_no_load_in_any_period_lists_them_and_reads_as_current(made, monkeypatch):
    n = staged()
    n.loads_t.p_set["it_load"] = 0.0
    rec, _ = run_ram(made, monkeypatch, n, 0.99)
    assert rec["reason"] == BC.RAM_NO_DIAGRAM
    assert [(p["period"], p["reason"]) for p in rec["by_period"]["periods"]] == [
        (p, AV.NO_LOAD_REASON) for p in PERIODS
    ]


def test_a_refused_flat_network_lists_no_periods(made, monkeypatch):
    n = flat()
    n.loads["p_set"] = 0.0
    n.loads_t.p_set = n.loads_t.p_set * 0.0
    rec, _ = run_ram(made, monkeypatch, n, 0.99)
    assert rec["reason"] == BC.RAM_NO_DIAGRAM and "by_period" not in rec


def _probe(made):
    ctx = _still(staged())
    return ctx, study_chain.NetworkProbe("fp", None, frozenset({"fp"}), True)


def test_a_stored_record_of_all_periods_at_once_hands_on_no_rows(made, monkeypatch):
    run_ram(made, monkeypatch, staged(), 0.99)
    _, probe = _probe(made)
    study_chain.record_stage(made.dirs[0], "inputs")
    run_ram(made, monkeypatch, staged(), 0.99)
    assert study_chain.ram_exchange(made.dirs[0], probe)["state"] == R.FRESH

    def old_form(stored):
        del stored["records"]["ram"]["by_period"]
        return stored

    project_meta.update_key(made.dirs[0], study_chain.META_KEY, old_form)
    got = study_chain.ram_exchange(made.dirs[0], probe)
    assert got["state"] == R.STALE and got["rows"] == []
    assert got["because"] == [R.ALL_PERIODS_CODE]
    state = study_chain.chain_state(made.dirs[0], probe)
    assert state["network"]["staged"] is True and state["network"]["compared"]


def _still(n):
    """A project whose network holds still."""
    return SimpleNamespace(
        network=n,
        write_epoch=SimpleNamespace(value=0),
        mutation_lock=threading.RLock(),
    )


def test_the_live_and_the_saved_network_say_they_are_staged(monkeypatch):
    from services.provenance_graph import runs

    monkeypatch.setattr(
        runs, "settled_digest_set", lambda ctx, quiet: (True, ("fp", frozenset()))
    )
    monkeypatch.setattr(
        runs, "input_digest_set", lambda ctx, exact: ("fp", frozenset())
    )
    ctx = _still(staged())
    assert study_chain.context_probe(ctx).staged is True
    for settled, fp in ((False, "fp"), (True, None)):
        monkeypatch.setattr(
            runs,
            "settled_digest_set",
            lambda ctx, quiet, got=(settled, (fp, frozenset())): got,
        )
        probe = study_chain.context_probe(ctx)
        assert probe.fingerprint is None and probe.staged is True
        assert probe.note == (
            study_chain.NO_FINGERPRINT if settled else study_chain.BUSY
        )
    seen = {}
    monkeypatch.setattr(
        study_chain, "chain_state", lambda d, probe: seen.update(probe=probe)
    )
    monkeypatch.setattr(
        "services.ic_sensitivity._load_saved", lambda directory, name: ctx
    )
    BC.comparison_state("d", "f")
    assert seen["probe"].staged is True


@pytest.mark.parametrize("staged_network", [True, False])
def test_the_report_says_an_old_record_is_out_of_date(staged_network):
    rec = {"run_id": "r1", "artefact_id": "a", "check": {}, "floor": {}}
    src = {"record": rec, **({"staged": True} if staged_network else {})}
    said = any(line.startswith("Out of date:") for line in C.ram_record_lines(src))
    assert said is staged_network
    new = {**rec, "by_period": {"periods": [{}], "not_derated": ["g8", "g9"]}}
    lines = C.ram_record_lines({**src, "record": new})
    assert not any(line.startswith("Out of date:") for line in lines)
    assert (
        "No derate, because in service only in periods without critical load: g8, g9."
        in lines
    )


@pytest.mark.parametrize("by_period", [{}, {"periods": None}, {"periods": []}, 3])
def test_a_malformed_period_list_is_out_of_date(by_period):
    rec = {"run_id": "r1", "check": {}, "floor": {}, "by_period": by_period}
    lines = C.ram_record_lines({"record": rec, "staged": True})
    assert any(line.startswith("Out of date:") for line in lines)


def test_a_record_of_a_project_that_is_not_open_says_it_was_not_checked():
    rec = {"run_id": "r1", "artefact_id": "a", "check": {}, "floor": {}}
    lines = C.ram_record_lines({"record": rec, "staged": None})
    assert any(
        line.startswith("Not checked: the project is not open") for line in lines
    )
    new = {**rec, "by_period": {"periods": [{}]}}
    for src in ({"record": rec}, {"record": new, "staged": None}):
        assert not any("Not checked" in line for line in C.ram_record_lines(src))


@pytest.mark.parametrize(
    ("chain", "staged_network"),
    [
        ({}, None),
        ({"network": {"compared": False, "note": study_chain.NOT_OPEN}}, None),
        ({"network": {"compared": False, "note": study_chain.BUSY}}, False),
        ({"network": {"compared": False, "staged": True}}, True),
        ({"network": {"compared": True, "note": None}}, False),
    ],
)
def test_the_report_knows_when_the_network_was_not_read(chain, staged_network):
    from routers import reports

    assert reports._staged(chain) is staged_network


def test_the_report_words_name_the_cause():
    assert C._because_words(R.ALL_PERIODS_CODE, {}) == (
        "its availability was not worked out for each investment period"
    )


# ── records written before availability counted the connection schedule ─────

UPDATED = (
    "an app update corrected the availability, which left out the connection schedule"
)


@pytest.mark.parametrize("target", [0.5, 0.999999999])
def test_a_ram_record_counts_the_schedule_of_a_flat_network(made, monkeypatch, target):
    """E8-12: done or skipped, the record is marked, and one from before the
    schedule was counted hands on no rows and says why."""
    probe = study_chain.NetworkProbe("fp", None, frozenset({"fp"}), scheduled=True)
    rec, _ = run_ram(made, monkeypatch, _flat_import(1.0), target)
    study_chain.record_stage(made.dirs[0], "inputs")
    rec, _ = run_ram(made, monkeypatch, _flat_import(1.0), target)
    assert rec["status"] == (R.DONE if target == 0.5 else R.SKIPPED)
    assert rec[R.SCHEDULE_KEY] is True and "by_period" not in rec
    if rec["status"] == R.DONE:
        stored = json.loads((made.dirs[0] / BC.RAM_FILE).read_text())
        assert stored[R.SCHEDULE_KEY] is True
    assert study_chain.ram_exchange(made.dirs[0], probe)["state"] == R.FRESH

    def old_form(stored):
        del stored["records"]["ram"][R.SCHEDULE_KEY]
        return stored

    project_meta.update_key(made.dirs[0], study_chain.META_KEY, old_form)
    got = study_chain.ram_exchange(made.dirs[0], probe)
    assert got["state"] == R.STALE and got["rows"] == []
    assert got["because"] == [R.SCHEDULE_CODE]
    state = study_chain.chain_state(made.dirs[0], probe)
    assert state["network"]["scheduled"] is True


def test_a_network_without_a_schedule_keeps_its_record(made, monkeypatch):
    study_chain.record_stage(made.dirs[0], "inputs")
    rec, _ = run_ram(made, monkeypatch, flat(), 0.5)
    assert R.SCHEDULE_KEY not in rec
    stored = json.loads((made.dirs[0] / BC.RAM_FILE).read_text())
    assert R.SCHEDULE_KEY not in stored
    probe = study_chain.NetworkProbe("fp", None, frozenset({"fp"}))
    assert study_chain.ram_exchange(made.dirs[0], probe)["state"] == R.FRESH
    assert "scheduled" not in study_chain.chain_state(made.dirs[0], probe)["network"]


def test_a_skip_that_read_no_diagram_stays():
    def ram(reason):
        rec = R.build_record(
            "ram", status=R.SKIPPED, reason=reason, ledger=None, records={}
        )
        rows = R.evaluate({"ram": rec}, None, scheduled=True)
        return next(r for r in rows if r["stage"] == "ram")["stale_because"]

    assert R.SCHEDULE_CODE not in ram(R.RAM_NO_TARGET)
    assert R.SCHEDULE_CODE in ram("No firm floor is held: old verdict.")


@pytest.mark.parametrize(
    ("network", "scheduled"),
    [
        (lambda: _flat_import(1.0), True),
        (flat, False),
        (lambda: _flat_import(float("nan")), False),
        (staged, False),  # its records are judged by their periods
    ],
)
def test_the_live_and_the_saved_network_say_they_have_a_schedule(
    monkeypatch, network, scheduled
):
    from services.provenance_graph import runs

    ctx = _still(network())
    for settled, fp in ((True, "fp"), (False, "fp"), (True, None)):
        monkeypatch.setattr(
            runs,
            "settled_digest_set",
            lambda ctx, quiet, got=(settled, (fp, frozenset())): got,
        )
        assert study_chain.context_probe(ctx).scheduled is scheduled
    monkeypatch.setattr(
        runs, "input_digest_set", lambda ctx, exact: ("fp", frozenset())
    )
    seen = {}
    monkeypatch.setattr(
        study_chain, "chain_state", lambda d, probe: seen.update(probe=probe)
    )
    monkeypatch.setattr(
        "services.ic_sensitivity._load_saved", lambda directory, name: ctx
    )
    BC.comparison_state("d", "f")
    assert seen["probe"].scheduled is scheduled


def test_the_report_says_an_old_record_left_out_the_schedule(tmp_path):
    from routers import reports

    assert (
        C._because_words(R.SCHEDULE_CODE, {}) == f"{UPDATED}. Run the RAM stage again"
    )
    rec = {"run_id": "r1", "artefact_id": "a", "check": {}, "floor": {}}
    (tmp_path / BC.RAM_FILE).write_text(json.dumps(rec))
    src = reports._study_record_sources(
        SimpleNamespace(uuid="p"), tmp_path, scheduled=True
    )["ram_record"]
    assert src == {"record": rec, "scheduled": True}
    line = f"Out of date: {UPDATED}. Run the RAM stage again."
    assert line in C.ram_record_lines(src)
    new = {**rec, R.SCHEDULE_KEY: True}
    for other in ({"record": rec}, {**src, "record": new}):
        assert not any("Out of date" in x for x in C.ram_record_lines(other))
    # Not read, so not known; a record that counted the schedule needs no check.
    (said,) = [
        x
        for x in C.ram_record_lines({"record": rec, "staged": None})
        if x.startswith("Not checked")
    ]
    assert "investment periods or a connection schedule" in said
    lines = C.ram_record_lines({"record": new, "staged": None})
    assert not any("Not checked" in x for x in lines)


def test_the_report_source_carries_that_the_network_is_staged(tmp_path):
    from routers import reports

    (tmp_path / BC.RAM_FILE).write_text(json.dumps({"run_id": "r1"}))
    project = SimpleNamespace(uuid="p")
    src = reports._study_record_sources(project, tmp_path, staged=True)
    assert src["ram_record"] == {"record": {"run_id": "r1"}, "staged": True}


@pytest.mark.parametrize("staged_network", [True, False])
def test_a_report_on_an_open_project_reads_whether_it_is_staged(
    monkeypatch, tmp_path, staged_network
):
    """The whole way from the open network to the RAM record's source."""
    from fastapi import HTTPException

    from routers import reports
    from routers import results as results_router
    from services import flow_service
    from services.provenance_graph import runs
    from services.pypsa_service import PyPSAService

    ctx = SimpleNamespace(
        network=staged() if staged_network else flat(),
        loaded_project="p1",
        project_uuid="other",
        write_epoch=SimpleNamespace(value=0),
        solver_state={},
        mutation_lock=threading.RLock(),
    )
    for name in ("get_context", "get_active_context"):
        monkeypatch.setattr(PyPSAService, name, classmethod(lambda cls, *a: ctx))
    monkeypatch.setattr(
        runs, "settled_digest_set", lambda ctx, quiet: (True, ("fp", frozenset()))
    )

    def no_case(**_):
        raise HTTPException(404, "no case")

    monkeypatch.setattr(results_router, "get_investment_case_report", no_case)
    monkeypatch.setattr(results_router, "_state", {})
    monkeypatch.setattr(flow_service, "read_template", lambda d: {"id": "t"})
    monkeypatch.setattr(reports, "_current_eh_report", lambda: None)
    for name in ("_study_load_sources", "_study_time_base_source", "_study_ram_source"):
        monkeypatch.setattr(reports, name, lambda *a: {})
    (tmp_path / BC.RAM_FILE).write_text(json.dumps({"run_id": "r1"}))
    out = reports._current_chapter_sources(
        SimpleNamespace(
            directory=tmp_path, uuid="p1", org_id="o", name="p1", registry_key="p1"
        )
    )
    lines = C.ram_record_lines(out["ram_record"])
    assert any(line.startswith("Out of date:") for line in lines) is staged_network
    assert not any(line.startswith("Not checked:") for line in lines)


def test_the_chain_feedback_judges_the_worst_period():
    from services.study_chain import feedback_template as FT

    t = SimpleNamespace(
        network=_without_load(staged(), 2027), caps={}, target=0.98, run_id="t"
    )
    got = FT.Template.ram(t, {}, {"round": 1})
    assert got["ok"] is False
    # 0.965691 before the gas supply line had a source: 0.0855 h a year instead of 0.1008, so 1.7e-6 more.
    assert got["value"] == pytest.approx(0.965692, abs=1e-6)
    for said in (
        " · worst period 2035 · availability 2027 no critical load in this period, "
        "2030 99.5857%, 2035 96.5692% · firm cover from 2035 · units assumed out "
        "from 2035 · derates from ",
        "genset_new_2035 2035",
        "no derate for genset_1, genset_2, genset_3, genset_4",
    ):
        assert said in got["source"], got["source"]


@pytest.mark.parametrize(
    ("unknown", "cover"),
    [({"genset_1": 2027}, 2027), ({"genset_1": 2027, "genset_new_2035": 2035}, 2035)],
)
def test_the_chain_feedback_names_a_unit_assumed_failed_in_any_period(unknown, cover):
    """The worst period is 2035. First the floor and ``genset_1``'s derate rest
    on 2027 instead; then no one period's diagram names both units."""
    from services.study_chain import feedback_template as FT

    n = staged()
    for name in unknown:
        n.generators.loc[name, "carrier"] = "unknown"
        n.generators.loc[name, "outage_rate_value"] = float("nan")
    t = SimpleNamespace(network=n, caps={}, target=0.9, run_id="t")
    source = FT.Template.ram(t, {}, {"round": 1})["source"]
    assert " · worst period 2035 · " in source
    assert f"firm cover from {cover}" in source
    for name, period in unknown.items():
        assert f"{name} failed in {period} for want of outage data" in source


# ── records written before availability counted a limited branch (E4-07) ────

COUNTED = (
    "an app update corrected how the reliability diagram counts a limited "
    "connection or feeder"
)


def _limited(low=0.5):
    n = flat()
    n.links.loc["grid_import", "p_max_pu"] = low
    return n


@pytest.mark.parametrize("target", [0.5, 0.999999999])
def test_a_ram_record_counts_a_limited_import(made, monkeypatch, target):
    probe = study_chain.NetworkProbe("fp", None, frozenset({"fp"}), limited=True)
    study_chain.record_stage(made.dirs[0], "inputs")
    rec, _ = run_ram(made, monkeypatch, _limited(), target)
    assert rec["status"] == (R.DONE if target == 0.5 else R.SKIPPED)
    assert rec[R.LIMITS_KEY] is True
    if rec["status"] == R.DONE:
        stored = json.loads((made.dirs[0] / BC.RAM_FILE).read_text())
        assert stored[R.LIMITS_KEY] is True
    assert study_chain.ram_exchange(made.dirs[0], probe)["state"] == R.FRESH

    def old_form(stored):
        del stored["records"]["ram"][R.LIMITS_KEY]
        return stored

    project_meta.update_key(made.dirs[0], study_chain.META_KEY, old_form)
    got = study_chain.ram_exchange(made.dirs[0], probe)
    assert (got["state"], got["rows"]) == (R.STALE, [])
    assert got["because"] == [R.LIMITS_CODE]
    assert study_chain.chain_state(made.dirs[0], probe)["network"]["limited"] is True


@pytest.mark.parametrize("low, said", [((0.5, 1.0), True), ((0.5, 0.5), False)])
def test_the_floors_note_names_the_highest_hour_where_it_differs(
    made, monkeypatch, low, said
):
    """A limit that is the same in every hour counts alike in both."""
    n = flat()
    series = [low[0]] + [low[1]] * (len(n.snapshots) - 1)
    n.links_t.p_max_pu["grid_import"] = pd.Series(series, n.snapshots)
    study_chain.record_stage(made.dirs[0], "inputs")
    run_ram(made, monkeypatch, n, 0.5)
    note = json.loads((made.dirs[0] / BC.RAM_FILE).read_text())["basis_note"]
    assert (
        note.endswith(
            "A connection that is limited in some hours counts here at its highest hour, "
            "because its loss must be covered then too."
        )
        == said
    )


def test_a_network_without_a_limit_keeps_its_record(made, monkeypatch):
    study_chain.record_stage(made.dirs[0], "inputs")
    rec, _ = run_ram(made, monkeypatch, flat(), 0.5)
    assert R.LIMITS_KEY not in rec
    assert R.LIMITS_KEY not in json.loads((made.dirs[0] / BC.RAM_FILE).read_text())
    probe = study_chain.NetworkProbe("fp", None, frozenset({"fp"}))
    assert "limited" not in study_chain.chain_state(made.dirs[0], probe)["network"]


def test_a_skip_that_read_no_diagram_stays_with_a_limit():
    def ram(reason):
        rec = R.build_record(
            "ram", status=R.SKIPPED, reason=reason, ledger=None, records={}
        )
        rows = R.evaluate({"ram": rec}, None, limited=True)
        return next(r for r in rows if r["stage"] == "ram")["stale_because"]

    assert R.LIMITS_CODE not in ram(R.RAM_NO_TARGET)
    assert R.LIMITS_CODE in ram("No firm floor is held: old verdict.")


def _with(comp, name, attr, value, series=False):
    n = flat()
    if comp == "lines":
        n.add("Line", name, bus0="it_bus", bus1="dc_mv", s_nom=100.0, x=0.1)
    if series:
        pu = [1.0] * len(n.snapshots)
        pu[3] = value
        getattr(n, f"{comp}_t")[attr][name] = pu
    else:
        getattr(n, comp).loc[name, attr] = value
    return n


def _scheduled(first, rest, start=flat):
    n = start()
    mw = [first] + [rest] * (len(n.snapshots) - 1)
    n.links_t["eh_energization_mw"] = pd.DataFrame({"grid_import": mw}, n.snapshots)
    return n


@pytest.mark.parametrize(
    ("network", "limited"),
    [
        (flat, False),
        (_limited, True),
        # A schedule that changes within a period, and one that does not.
        (lambda: _scheduled(10.0, 40.0), True),
        (lambda: _scheduled(0.0, 40.0), True),
        (lambda: _scheduled(10.0, 10.0), False),
        (lambda: _scheduled(10.0, 40.0, staged), True),
        (lambda: _with("links", "grid_import", "p_max_pu", 0.9, series=True), True),
        (lambda: _with("links", "site_transformer", "p_max_pu", 0.9), True),
        (lambda: _with("lines", "tie", "s_max_pu", 0.7), True),
        (lambda: _with("lines", "tie", "s_max_pu", 0.7, series=True), True),
        (lambda: _with("lines", "tie", "s_max_pu", 1.0), False),
        (staged, False),
    ],
)
def test_the_live_and_the_saved_network_say_they_have_a_limit(
    monkeypatch, network, limited
):
    from services.provenance_graph import runs

    ctx = _still(network())
    monkeypatch.setattr(
        runs, "settled_digest_set", lambda ctx, quiet: (True, ("fp", frozenset()))
    )
    assert study_chain.context_probe(ctx).limited is limited
    monkeypatch.setattr(
        runs, "input_digest_set", lambda ctx, exact: ("fp", frozenset())
    )
    seen = {}
    monkeypatch.setattr(
        study_chain, "chain_state", lambda d, probe: seen.update(probe=probe)
    )
    monkeypatch.setattr(
        "services.ic_sensitivity._load_saved", lambda directory, name: ctx
    )
    BC.comparison_state("d", "f")
    assert seen["probe"].limited is limited


def test_the_report_says_an_old_record_left_out_the_limit(tmp_path):
    from routers import reports

    assert C._because_words(R.LIMITS_CODE, {}) == f"{COUNTED}. Run the RAM stage again"
    rec = {"run_id": "r1", "artefact_id": "a", "check": {}, "floor": {}}
    (tmp_path / BC.RAM_FILE).write_text(json.dumps(rec))
    src = reports._study_record_sources(
        SimpleNamespace(uuid="p"), tmp_path, limited=True
    )["ram_record"]
    assert src == {"record": rec, "limited": True}
    line = f"Out of date: {COUNTED}. Run the RAM stage again."
    assert line in C.ram_record_lines(src)
    for other in (
        {"record": rec},
        {**src, "record": {**rec, R.LIMITS_KEY: True}},
    ):
        assert not any("Out of date" in x for x in C.ram_record_lines(other))


def test_an_old_mix_figure_with_a_limit_is_not_shown(monkeypatch):
    from services.study import option_ranking as OR
    from services.study_chain import mix as M

    monkeypatch.setattr(
        OR,
        "bundle_figures",
        lambda forks: [{"cost": 1.0, "reason": None} for _ in forks],
    )

    def shown(fig, **net):
        fork = {
            "state": {"network": net},
            "result": {"figures": {"availability": fig}},
        }
        return OR.mix_figures([fork])[0]["availability"]

    was = {"value": 0.99, "meets_target": True}
    now = M._availability(_limited(), 0.98)
    assert now[R.LIMITS_KEY] is True
    assert R.LIMITS_KEY not in M._availability(flat(), 0.98)
    assert shown(was, limited=True) == {"value": None, "reason": M.LIMITS_FIGURE}
    assert shown(now, limited=True)["value"] == now["value"]
    assert shown(was)["value"] == 0.99
    # A figure without a value keeps its own reason.
    none = {"value": None, "reason": "no diagram"}
    assert shown(none, limited=True)["reason"] == "no diagram"
    for state in (None, {}, {"network": None}):
        fork = {"state": state, "result": {"figures": {"availability": was}}}
        assert OR.mix_figures([fork])[0]["availability"]["value"] == 0.99


@pytest.mark.parametrize("code", [R.LIMITS_CODE, R.SCHEDULE_CODE, R.ALL_PERIODS_CODE])
def test_the_page_and_the_report_say_the_same(code):
    page = (
        pathlib.Path(__file__).parents[2]
        / "frontend/src/components/studyChain/stageChain.tsx"
    ).read_text(encoding="utf-8")
    assert f"if (code === '{code}') return '{C._because_words(code, {})}'" in page
