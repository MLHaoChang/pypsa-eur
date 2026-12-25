"""DC 32: the chain feedback driver's round log and planning records (`services/study_chain/feedback_store.py`),
GK B (110) F1-F4 and GK A (64) F11."""

from __future__ import annotations

import json
import threading

import pytest

from services import project_meta, study_chain
from services.study import option_ranking
from services.study_chain import feedback as F
from services.study_chain import feedback_store as S
from services.study_chain import record as R

NET = "net-fp-1"


def _meta(d):
    return json.loads((d / "metadata.json").read_text())


def _plan(cost=100.0, cuts=None):
    return {
        "status": "converged",
        "verdict": "converged",
        "cost_eur": cost,
        "sizes": {"gt1": 10.0},
        "cuts": cuts or {},
        "run_id": "inner",
    }


def _ok(**kw):
    return {"ok": True, "evaluated": 1, "source": "fake", **kw}


def _driver(checks, plans=None, **kw):
    plans = plans or [
        _plan(100.0, {"pst_rhs_mva": 5.0}),
        _plan(103.0, {"pst_rhs_mva": 5.0}),
    ]
    return lambda on_round: F.run_feedback(
        lambda s: plans[min(s["round"], len(plans)) - 1],
        checks,
        derate_targets={"gt1"},
        on_round=on_round,
        **kw,
    )


RAM = ("ram", lambda p, s: _ok(firm={"value": 12.0, "k": 1}, derates={"gt1": 0.97}))
DISPATCH = ("dispatch", lambda p, s: _ok())


def test_a_converged_run_writes_its_last_round_as_the_planning_record(tmp_path):
    out = S.run_and_persist(
        tmp_path, "run-1", _driver([RAM, DISPATCH]), network_fingerprint=NET
    )
    assert out["status"] == "converged" and out["saved"] == [1, 2]
    stored = _meta(tmp_path)[study_chain.META_KEY]
    log = stored["feedback"]
    assert (
        log["run_id"] == "run-1"
        and log["status"] == "converged"
        and log["verdict"] == "converged in round 2"
    )
    assert [r["round"] for r in log["rounds"]] == [1, 2]
    rec = stored["records"]["planning"]
    assert rec["artefacts"] == [
        {
            "kind": "run",
            "id": "feedback#run-1/r2",
            "label": "chain feedback round 2: converged",
        }
    ]
    assert log["record"] == R.record_fingerprint(rec)
    assert all("record" not in r for r in log["rounds"])
    rows = {(r["key"], r.get("target")): r for r in rec["constraints_out"]}
    assert rows[("pst_rhs_mva", None)] == {
        "key": "pst_rhs_mva",
        "direction": "upper",
        "value": 5.0,
        "source": "round 1 planning (inner)",
        "run": "feedback#run-1/r2",
    }
    assert (
        rows[("firm_cover_mw", None)]["value"] == 12.0
        and rows[("firm_cover_mw", None)]["k"] == 1
    )
    assert rows[("firm_cover_mw", None)]["source"] == "round 1 ram: fake"
    assert (
        rows[("derate", "gt1")]["value"] == 0.97
        and rows[("derate", "gt1")]["direction"] == "derate"
    )


def test_the_plan_pins_that_the_site_has_no_load_to_study(tmp_path, monkeypatch):
    from services import site_facts

    network, asked = object(), []

    def has(project_dir, n):
        asked.append(n)
        return False

    monkeypatch.setattr(site_facts, "project_has_data_centre", has)
    S.run_and_persist(
        tmp_path,
        "run-1",
        _driver([RAM, DISPATCH]),
        network_fingerprint=NET,
        network=network,
    )
    rec = _meta(tmp_path)[study_chain.META_KEY]["records"]["planning"]
    assert rec["inputs"]["upstream"]["load"] == R.NOT_APPLICABLE
    assert network in asked


def test_round_one_holds_no_ram_rows_yet(tmp_path):
    S.start(tmp_path, "run-1")
    out = F.run_feedback(
        lambda s: _plan(),
        [RAM],
        derate_targets={"gt1"},
        max_rounds=1,
        on_round=lambda row: S.save_round(tmp_path, "run-1", row),
    )
    assert out["saved"] == [1]
    assert S.constraints_out(S.read(tmp_path)["rounds"][0], "run-1") == []


def test_only_the_planning_record_is_written(tmp_path):
    S.run_and_persist(
        tmp_path, "run-1", _driver([RAM, DISPATCH]), network_fingerprint=NET
    )
    assert set(_meta(tmp_path)[study_chain.META_KEY]["records"]) == {"planning"}


# ── F1: identity ────────────────────────────────────────────────────────────


def test_a_later_run_takes_over_and_the_old_runs_late_round_writes_nothing(tmp_path):
    old_rounds = []
    S.start(tmp_path, "old")
    F.run_feedback(
        lambda s: _plan(),
        [DISPATCH],
        max_rounds=1,
        on_round=lambda row: old_rounds.append(row),
    )
    S.start(tmp_path, "new")
    before = (tmp_path / "metadata.json").read_bytes()
    with pytest.raises(S.FeedbackSuperseded, match="no longer the current run"):
        S.save_round(tmp_path, "old", old_rounds[0])
    with pytest.raises(S.FeedbackSuperseded):
        S.finish(tmp_path, "old", "converged", "converged")
    assert (tmp_path / "metadata.json").read_bytes() == before


def test_a_superseded_round_ends_the_old_run_failed_and_unsaved(tmp_path):
    S.start(tmp_path, "old")

    def on_round(row):
        S.start(
            tmp_path, "new"
        )  # the takeover lands while the old round is being saved
        S.save_round(tmp_path, "old", row)

    out = F.run_feedback(lambda s: _plan(), [DISPATCH], on_round=on_round)
    assert (
        out["status"] == "failed"
        and "FeedbackSuperseded" in out["verdict"]
        and out["saved"] == []
    )
    stored = _meta(tmp_path)[study_chain.META_KEY]
    assert stored["feedback"]["run_id"] == "new" and stored["feedback"]["rounds"] == []
    assert "planning" not in stored["records"]


def test_an_ended_run_writes_nothing_more(tmp_path):
    S.start(tmp_path, "r")
    S.finish(tmp_path, "r", "aborted", "stopped before round 1")
    with pytest.raises(S.FeedbackSuperseded, match="has ended"):
        S.finish(tmp_path, "r", "converged", "x")


def test_a_round_is_written_once(tmp_path):
    S.start(tmp_path, "r")
    rows = []
    F.run_feedback(lambda s: _plan(), [DISPATCH], on_round=rows.append)
    S.save_round(tmp_path, "r", rows[0])
    with pytest.raises(S.FeedbackSuperseded, match="already written"):
        S.save_round(tmp_path, "r", rows[0])
    assert len(_meta(tmp_path)[study_chain.META_KEY]["feedback"]["rounds"]) == 1


@pytest.mark.parametrize("bad", ["", "  ", None])
def test_a_run_needs_its_id(tmp_path, bad):
    with pytest.raises(ValueError, match="needs its id"):
        S.start(tmp_path, bad)


# ── F2: inert ───────────────────────────────────────────────────────────────


def test_the_log_and_record_touch_only_the_study_chain_entry(tmp_path):
    project_meta.update_key(tmp_path, "network_revision", lambda v: 7)
    project_meta.update_key(tmp_path, "other", lambda v: {"kept": True})
    (tmp_path / "network.nc").write_bytes(b"net")
    before = _meta(tmp_path)
    S.run_and_persist(
        tmp_path, "run-1", _driver([RAM, DISPATCH]), network_fingerprint=NET
    )
    after = _meta(tmp_path)
    assert {k: v for k, v in after.items() if k != study_chain.META_KEY} == before
    assert (tmp_path / "network.nc").read_bytes() == b"net"
    assert {p.name for p in tmp_path.iterdir() if not p.name.startswith(".")} == {
        "metadata.json",
        "network.nc",
    }


# ── F3: readers ─────────────────────────────────────────────────────────────


def test_a_feedback_planning_record_never_reads_as_a_bundle_forks_result(tmp_path):
    S.run_and_persist(
        tmp_path, "run-1", _driver([RAM, DISPATCH]), network_fingerprint=NET
    )
    rec = _meta(tmp_path)[study_chain.META_KEY]["records"]["planning"]
    state = {
        "stages": [
            {"stage": "planning", "status": "done", "freshness": "fresh", "record": rec}
        ]
    }
    fig = option_ranking.bundle_figures(
        [
            {
                "option_id": "o",
                "label": "O",
                "state": state,
                "result": {
                    "artefact_id": "scenario_bundle_result.json#b1",
                    "lifecycle_cost": {"total": 1.0},
                },
            }
        ]
    )[0]
    assert fig["cost"] is None and "table cannot be read" in fig["reason"]


def test_the_ram_exchange_still_reads_the_ram_stages_own_record(tmp_path):
    S.run_and_persist(
        tmp_path, "run-1", _driver([RAM, DISPATCH]), network_fingerprint=NET
    )
    records = study_chain.stored_records(tmp_path)
    assert "ram" not in records and "dispatch" not in records


# ── F4: nothing in flight ───────────────────────────────────────────────────


def test_a_stop_keeps_the_finished_rounds_and_reads_stopped(tmp_path):
    stop = threading.Event()

    def dispatch(p, s):
        if s["round"] == 2:
            stop.set()
        return _ok(cuts={"p_floor_mw": float(s["round"])})

    checks = [("dispatch", dispatch)]
    out = S.run_and_persist(
        tmp_path,
        "r",
        _driver(checks + [DISPATCH], stop_event=stop),
        network_fingerprint=NET,
    )
    assert out["status"] == "aborted"
    log = _meta(tmp_path)[study_chain.META_KEY]["feedback"]
    assert log["status"] == "stopped" and [r["round"] for r in log["rounds"]] == [1]
    assert "planning" not in _meta(tmp_path)[study_chain.META_KEY]["records"]


def test_a_raise_mid_round_keeps_the_finished_rounds_reads_failed_and_raises(tmp_path):
    def dispatch(p, s):
        if s["round"] == 2:
            raise RuntimeError("solver crashed")
        return _ok(cuts={"p_floor_mw": 1.0})

    with pytest.raises(RuntimeError, match="solver crashed"):
        S.run_and_persist(
            tmp_path, "r", _driver([("dispatch", dispatch)]), network_fingerprint=NET
        )
    log = _meta(tmp_path)[study_chain.META_KEY]["feedback"]
    assert (
        log["status"] == "failed" and "RuntimeError: solver crashed" in log["verdict"]
    )
    assert [r["round"] for r in log["rounds"]] == [1]


@pytest.mark.parametrize(
    "status, logged",
    [
        ("converged", "converged"),
        ("not_converged", "not_converged"),
        ("failed", "failed"),
        ("aborted", "stopped"),
    ],
)
def test_the_log_words_each_final_status_and_never_done(tmp_path, status, logged):
    S.start(tmp_path, "r")
    S.save_round(tmp_path, "r", {"round": 1})
    assert (
        S.finish(tmp_path, "r", status, "v", network_fingerprint=NET)["status"]
        == logged
    )
    assert (
        S.read(tmp_path)["status"] == logged
        and logged in S.LOG_STATUSES
        and "done" not in S.LOG_STATUSES
    )


def test_an_unknown_final_status_is_refused(tmp_path):
    S.start(tmp_path, "r")
    with pytest.raises(ValueError, match="a feedback run ends"):
        S.finish(tmp_path, "r", "done", "v")


def test_a_running_log_reads_running(tmp_path):
    S.start(tmp_path, "r", settings={"max_rounds": 4})
    log = S.read(tmp_path)
    assert (
        log["status"] == "running"
        and log["rounds"] == []
        and log["settings"] == {"max_rounds": 4}
    )


def test_an_unreadable_store_is_never_overwritten(tmp_path):
    project_meta.update_key(
        tmp_path, study_chain.META_KEY, lambda v: {"schema_version": -1}
    )
    with pytest.raises(study_chain.StudyChainStoreError, match="schema version"):
        S.start(tmp_path, "r")
    assert _meta(tmp_path)[study_chain.META_KEY] == {"schema_version": -1}
    assert S.read(tmp_path) is None


# ── defaults the rows fall back to ──────────────────────────────────────────


def test_a_row_without_held_writes_an_empty_record(tmp_path):
    S.start(tmp_path, "r")
    S.save_round(tmp_path, "r", {"round": 1})
    S.finish(tmp_path, "r", "converged", "v", network_fingerprint=NET)
    rec = _meta(tmp_path)[study_chain.META_KEY]["records"]["planning"]
    assert rec["constraints_out"] == []
    assert rec["artefacts"][0]["label"] == "chain feedback round 1: converged"


def test_a_converged_end_needs_a_round(tmp_path):
    S.start(tmp_path, "r")
    with pytest.raises(ValueError, match="has no round to converge on"):
        S.finish(tmp_path, "r", "converged", "v")
    assert S.read(tmp_path)["status"] == "running"


def test_values_without_a_source_say_so_and_sources_are_kept():
    row = {
        "round": 2,
        "held": {
            "cuts": {"p_floor_mw": {"value": 1.0}},
            "firm": {"value": 3.0},
            "derates": {
                "gt1": {"value": 0.9},
                "gt2": {"value": 0.8, "source": "ram x"},
            },
        },
    }
    rows = {
        (r["key"], r.get("target")): r["source"] for r in S.constraints_out(row, "run")
    }
    assert rows == {
        ("p_floor_mw", None): "no source given",
        ("firm_cover_mw", None): "no source given",
        ("derate", "gt1"): "no source given",
        ("derate", "gt2"): "ram x",
    }


def test_start_and_finish_stamp_the_given_time_or_now(tmp_path):
    log = S.start(tmp_path, "r", now="2026-01-01T00:00:00+00:00")
    S.save_round(tmp_path, "r", {"round": 1})
    assert (
        log["started_at"] == "2026-01-01T00:00:00+00:00"
        and S.read(tmp_path)["started_at"] == log["started_at"]
    )
    assert (
        S.finish(
            tmp_path,
            "r",
            "converged",
            "v",
            network_fingerprint=NET,
            now="2026-01-01T01:00:00+00:00",
        )["ended_at"]
        == "2026-01-01T01:00:00+00:00"
    )
    S.start(tmp_path, "s")
    assert (
        S.read(tmp_path)["started_at"].startswith("20")
        and S.read(tmp_path)["started_at"] != log["started_at"]
    )
    assert S.finish(tmp_path, "s", "failed", "v")["ended_at"].startswith("20")


def test_a_round_with_no_run_started_writes_nothing(tmp_path):
    with pytest.raises(S.FeedbackSuperseded, match="no longer the current run"):
        S.save_round(tmp_path, "r", {"round": 1})
    with pytest.raises(S.FeedbackSuperseded, match="no longer the current run"):
        S.finish(tmp_path, "r", "converged", "v")
    assert not (tmp_path / "metadata.json").exists() or S.read(tmp_path) is None


def test_a_stored_log_without_its_rounds_list_takes_its_first_round(tmp_path):
    project_meta.update_key(
        tmp_path,
        study_chain.META_KEY,
        lambda v: {
            "schema_version": R.SCHEMA_VERSION,
            "records": {},
            "feedback": {"run_id": "r", "status": "running"},
        },
    )
    S.save_round(tmp_path, "r", {"round": 1})
    S.save_round(tmp_path, "r", {"round": 2, "plan": {"settled": True}})
    assert [r["round"] for r in S.read(tmp_path)["rounds"]] == [1, 2]


# ── GK A G2, G3 and GK B Q1, Q2: only a converged run becomes the planning record ──


def _chain(d):
    """Every stage done and fresh on ``NET``, the way a normal chain run leaves it."""
    for stage in R.STAGES:
        kw = {"network_fingerprint": NET} if stage in R.READS_NETWORK else {}
        study_chain.record_stage(d, stage, **kw)


def _status(d) -> dict:
    probe = study_chain.NetworkProbe(NET, None)
    return {
        s["stage"]: (s["status"], s.get("freshness"))
        for s in study_chain.chain_state(d, probe)["stages"]
    }


def _records(d) -> dict:
    return (
        _meta(d).get(study_chain.META_KEY, {}).get("records", {})
        if (d / "metadata.json").exists()
        else {}
    )


GROWING = ("dispatch", lambda p, s: _ok(cuts={"p_floor_mw": float(s["round"])}))
REFUSING = ("ram", lambda p, s: _ok(derates={"gt1": 1.5}))
UNKNOWN = ("ram", lambda p, s: _ok(derates={"nope": 0.5}))


@pytest.mark.parametrize("earlier", [True, False])
@pytest.mark.parametrize(
    "checks, status",
    [
        # Round 1's plan settles and its check tightens a cut; the budget ends not converged.
        ([GROWING], "not_converged"),
        # A refused proposal leaves its check unjudged: never converged (GK A G2).
        ([REFUSING, DISPATCH], "not_converged"),
        ([UNKNOWN, DISPATCH], "not_converged"),
    ],
)
def test_a_run_that_does_not_converge_leaves_the_planning_record_as_it_was(
    tmp_path, earlier, checks, status
):
    if earlier:
        _chain(tmp_path)
    before, states = _records(tmp_path), _status(tmp_path)
    out = S.run_and_persist(
        tmp_path, "run-1", _driver(checks, max_rounds=2), network_fingerprint=NET
    )
    assert out["status"] == status and out["saved"]
    assert out["rounds"][0]["plan"]["settled"]
    assert _records(tmp_path) == before  # byte-equal, or still absent
    assert _status(tmp_path) == states  # every stage exactly as it was
    log = S.read(tmp_path)
    assert log["status"] == status and "record" not in log


def test_a_refused_proposal_is_named_as_why_the_round_did_not_judge(tmp_path):
    out = S.run_and_persist(
        tmp_path, "r", _driver([REFUSING, DISPATCH]), network_fingerprint=NET
    )
    assert (
        "ram could not evaluate its refused proposal (derate of gt1" in out["verdict"]
    )
    assert out["rounds"][0]["checks"]["ram"]["not_evaluated"] == [
        "its refused proposal (derate of gt1 must be from 0 to 1, not 1.5)"
    ]


def test_a_converged_run_stales_the_downstream_records(tmp_path):
    _chain(tmp_path)
    assert _status(tmp_path)["dispatch"] == ("done", "fresh")
    out = S.run_and_persist(
        tmp_path, "r", _driver([RAM, DISPATCH]), network_fingerprint=NET
    )
    states = _status(tmp_path)
    assert out["status"] == "converged" and states["planning"] == ("done", "fresh")
    for stage in ("dispatch", "dynamics", "report"):
        assert states[stage][0] == "out_of_date", (stage, states[stage])
    for stage in ("inputs", "load", "time_base", "ram"):
        assert states[stage] == ("done", "fresh"), stage


def test_a_converged_end_is_refused_when_the_last_round_changed_under_it(
    tmp_path, monkeypatch
):
    S.start(tmp_path, "r")
    S.save_round(tmp_path, "r", {"round": 1})
    real = study_chain.record_stage

    def racing(*a, **kw):
        S.save_round(tmp_path, "r", {"round": 2})  # another write lands first
        return real(*a, **kw)

    monkeypatch.setattr(study_chain, "record_stage", racing)
    with pytest.raises(S.FeedbackSuperseded, match="last round changed"):
        S.finish(tmp_path, "r", "converged", "v")
    assert "planning" not in _records(tmp_path)


def test_a_converged_run_logs_the_checks_it_names_as_not_run(tmp_path):
    def dispatch(p, s):
        return _ok(not_run=["campus_flow"])

    S.run_and_persist(
        tmp_path, "r", _driver([("dispatch", dispatch)]), network_fingerprint=NET
    )
    log = S.read(tmp_path)
    assert log["status"] == "converged" and log["not_run"] == ["campus_flow"]


@pytest.mark.parametrize(
    "write, rounds, status",
    [
        (lambda d: S.save_round(d, "r", {"round": 2}), [1, 2], "running"),
        (lambda d: S.finish(d, "r", "not_converged", "v"), [1], "not_converged"),
        (lambda d: S.finish(d, "r", "aborted", "v"), [1], "stopped"),
    ],
)
def test_a_log_write_waits_for_the_project_lock_and_reads_under_it(
    tmp_path, write, rounds, status
):
    """GK B (112): each log-only write is one locked read-modify-write. A round written by another
    holder of the lock survives the write that waited for it."""
    import time

    S.start(tmp_path, "r")
    started, done = threading.Event(), threading.Event()

    def writer():
        started.set()
        write(tmp_path)
        done.set()

    with project_meta.locked(tmp_path):
        t = threading.Thread(target=writer, daemon=True)
        t.start()
        assert started.wait(5)
        time.sleep(0.3)
        assert not done.is_set(), "the log write did not wait for the lock"
        meta = project_meta.read_meta(tmp_path)
        meta[study_chain.META_KEY]["feedback"]["rounds"].append({"round": 1})
        (tmp_path / "metadata.json").write_text(json.dumps(meta))
    t.join(10)
    assert done.is_set()
    log = S.read(tmp_path)
    assert [r["round"] for r in log["rounds"]] == rounds and log["status"] == status


@pytest.mark.parametrize("earlier", [True, False])
def test_a_planning_record_written_mid_run_is_never_overwritten(tmp_path, earlier):
    """GK B (112) 2: a converged finish writes only while planning is still the record the run
    started from; otherwise it writes no record and its verdict says superseded."""
    if earlier:
        _chain(tmp_path)

    def driver(on_round):
        out = _driver([RAM, DISPATCH])(on_round)
        study_chain.record_stage(
            tmp_path,
            "planning",
            network_fingerprint=NET,
            artefacts=[{"kind": "run", "id": "another-writer", "label": "theirs"}],
        )
        return out

    out = S.run_and_persist(tmp_path, "r", driver, network_fingerprint=NET)
    foreign = _records(tmp_path)["planning"]
    assert out["status"] == "converged" and out["verdict"].endswith(S.SUPERSEDED_NOTE)
    assert foreign["artefacts"] == [
        {"kind": "run", "id": "another-writer", "label": "theirs"}
    ]
    log = S.read(tmp_path)
    assert log["status"] == "converged" and log["verdict"] == out["verdict"]
    assert "record" not in log


@pytest.mark.parametrize("earlier", [True, False])
def test_a_converged_run_replaces_the_planning_record_it_started_from(
    tmp_path, earlier
):
    if earlier:
        _chain(tmp_path)
    out = S.run_and_persist(
        tmp_path, "r", _driver([RAM, DISPATCH]), network_fingerprint=NET
    )
    rec = _records(tmp_path)["planning"]
    assert not out["verdict"].endswith(S.SUPERSEDED_NOTE)
    assert rec["artefacts"][0]["id"] == "feedback#r/r2"
    assert S.read(tmp_path)["record"] == R.record_fingerprint(rec)
