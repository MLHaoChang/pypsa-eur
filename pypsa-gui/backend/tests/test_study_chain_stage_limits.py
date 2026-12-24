# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""DC chain 40c: the stage runners read their limits from the study basis
(``study_chain.stage_limits`` over ``basis.limits_for``) and pin exactly what
they read (``record_stage(judged=...)``), so a changed criterion marks the
stages that judged it out of date, and only those.

GK B (103) plan conditions: C1 one read, C2 pin equals judged, C3 freshness,
C4 planning settings check, C5 invalid stored basis, C6 old records."""

# ruff: noqa: F811 -- imported shared fixtures.
from __future__ import annotations

import json
import threading

import pytest

from services import project_meta, study_chain
from services.study_chain import basis as SB
from services.study_chain import bundle as B
from services.study_chain import bundle_chain as BC
from tests.test_scenario_bundle_chain import (  # noqa: F401
    _dc17_three_units,
    _solve_stub,
    _stage,
    made,
)
from tests.test_template_marker import baseline, eh_base  # noqa: F401

#: The solver-settings field that holds each settings criterion (DC 40b).
SETTING_OF = {
    "availability": lambda v: {"target_lole_h": v},
    "co2": lambda v: {"co2_limit_t_per_yr": v},
    "cost_basis": lambda v: {"finance": {"currency": "EUR", "currency_year": v}},
}


def _set_setting(d, cid, value):
    """Set criterion ``cid`` where it lives: the project's solver settings."""
    path = d / "solver_config.json"
    cfg = json.loads(path.read_text()) if path.exists() else {}
    path.write_text(json.dumps({**cfg, **SETTING_OF[cid](value)}))


def _capture(cfgs):
    def solve(cfg, n, lock, stop_event, q, state_update, uc_check):
        cfgs.append(cfg)
        return ("ok", "optimal")

    return solve


def _fork(made, slot=1, solve=None, run_id="r1"):
    BC.run_fork(
        made.dirs[slot - 1],
        made.names[slot - 1],
        run_id,
        threading.Event(),
        solve=solve or _solve_stub([]),
        read_keys=BC.B.SCENARIO_READ_KEYS,
    )


def _pins(d, stage):
    return study_chain.stored_records(d)[stage]["inputs"].get("basis", {})


def _fps(limits):
    return {cid: SB.criterion_fingerprint(c) for cid, c in limits.items()}


def _store_bad_basis(d, cid, **fields):
    """A stored basis on disk that fails ``basis.validate`` at ``cid``."""
    good = study_chain.study_basis(d)["basis"]
    bad = json.loads(json.dumps(good))
    bad["criteria"][cid].update(fields)
    project_meta.update_key(
        d,
        study_chain.META_KEY,
        lambda cur: {
            **(cur or {}),
            "schema_version": 1,
            "records": (cur or {}).get("records", {}),
            "basis": bad,
        },
    )


# ── C1 one read, and the override test per stage ──────────────────────────


def test_stage_limits_are_limits_for_over_the_study_basis(made):
    d = made.dirs[0]
    for stage in ("ram", "planning"):
        assert study_chain.stage_limits(d, stage) == SB.limits_for(
            stage, study_chain.study_basis(d)["basis"]
        )


def test_ram_target_follows_the_goal_through_the_basis(made, monkeypatch):
    """Ram: a changed Goal LOLE changes the RAM stage's target and its pin."""
    _dc17_three_units(monkeypatch)
    d = made.dirs[0]
    out = {}
    for lole in (8.76, 87.6):
        _set_setting(d, "availability", lole)
        _fork(made)
        stored = json.loads((d / BC.RAM_FILE).read_text())
        out[lole] = (stored["target_availability"], _pins(d, "ram"))
        assert out[lole][1] == _fps(study_chain.stage_limits(d, "ram"))
    assert out[8.76][0] == pytest.approx(0.999)
    assert out[87.6][0] == pytest.approx(0.99)
    assert out[8.76][1] != out[87.6][1]


def test_planning_solves_under_the_basis_co2_cap(made):
    """Planning: a changed CO2 cap reaches the solve, and the pin follows."""
    d = made.dirs[0]
    seen = {}
    for cap in (1000.0, 2000.0):
        _set_setting(d, "co2", cap)
        cfgs = []
        _fork(made, solve=_capture(cfgs))
        seen[cap] = (cfgs[0].co2_limit_t_per_yr, _pins(d, "planning")["co2"])
        limits = study_chain.stage_limits(d, "planning")
        assert limits["co2"]["value"] == cap
        assert seen[cap][1] == SB.criterion_fingerprint(limits["co2"])
    assert seen[1000.0][0] == 1000.0 and seen[2000.0][0] == 2000.0
    assert seen[1000.0][1] != seen[2000.0][1]


# ── C2 pin equals judged ──────────────────────────────────────────────────


def test_each_runner_pins_exactly_its_stage_criteria(made, monkeypatch):
    _dc17_three_units(monkeypatch)
    _set_setting(made.dirs[0], "availability", 8.76)
    _fork(made)
    for stage in ("ram", "planning"):
        assert set(_pins(made.dirs[0], stage)) == set(SB.STAGE_CRITERIA[stage])
    assert "poc_ramp" not in SB.STAGE_CRITERIA["planning"]


def test_a_ram_stage_with_no_target_still_pins_what_it_read(made):
    """Skipped for no target, it read the basis: setting a goal later marks it
    out of date."""
    _fork(made)
    ram = _stage(made.dirs[0], "ram")
    assert ram["status"] == "skipped" and ram["record"]["reason"] == BC.RAM_NO_TARGET
    assert set(_pins(made.dirs[0], "ram")) == {"availability"}
    _set_setting(made.dirs[0], "availability", 8.76)
    ram = _stage(made.dirs[0], "ram")
    assert ram["status"] == "out_of_date"
    assert ram["stale_because"] == ["basis:availability"]


def test_a_forks_own_target_pins_no_basis_availability(made):
    """The third fork overrides the target: ram reads no basis, and planning
    pins every planning criterion but availability."""
    d = made.dirs[2]
    assert B.AVAILABILITY_TARGET in B.read_overrides(d)[0]
    _fork(made, slot=3)
    assert _pins(d, "ram") == {}
    assert set(_pins(d, "planning")) == set(SB.STAGE_CRITERIA["planning"]) - {
        "availability"
    }


def test_record_stage_refuses_criteria_other_than_judged(made):
    d = made.dirs[0]
    judged = study_chain.stage_limits(d, "ram")
    for criteria in (["availability", "co2"], ["co2"]):
        with pytest.raises(study_chain.StudyChainStoreError, match="differ"):
            study_chain.record_stage(
                d, "ram", network_fingerprint="net-a", criteria=criteria, judged=judged
            )
    assert "ram" not in study_chain.stored_records(d)
    rec = study_chain.record_stage(
        d, "ram", network_fingerprint="net-a", criteria=["availability"], judged=judged
    )
    assert set(rec["inputs"]["basis"]) == {"availability"}


# ── a changed criterion stales exactly the stages that judged it ─────────


def test_a_changed_criterion_stales_exactly_its_judges(made, monkeypatch):
    _dc17_three_units(monkeypatch)
    d = made.dirs[0]
    _set_setting(d, "availability", 8.76)
    _fork(made)
    _set_setting(d, "cost_basis", 2024)
    assert _stage(d, "ram")["status"] == "done"
    planning = _stage(d, "planning")
    assert planning["status"] == "out_of_date"
    assert planning["stale_because"] == ["basis:cost_basis"]
    _fork(made)
    _set_setting(d, "availability", 87.6)
    assert _stage(d, "ram")["stale_because"] == ["basis:availability"]
    assert "basis:availability" in _stage(d, "planning")["stale_because"]


# ── C3 freshness: the basis changes between the read and the write ────────


def test_a_basis_written_during_the_solve_refuses_the_planning_record(made):
    d = made.dirs[0]
    _fork(made)
    before = study_chain.stored_records(d)["planning"]
    table = (d / BC.RESULT_FILE).read_bytes()

    def solve(cfg, n, lock, stop_event, q, state_update, uc_check):
        _set_setting(d, "co2", 5000.0)  # a settings save while the solve runs
        return ("ok", "optimal")

    with pytest.raises(BC.StepRefused) as err:
        _fork(made, solve=solve, run_id="r2")
    assert err.value.reason == (
        "the study basis changed during the run (co2): run the stage again; "
        "nothing recorded"
    )
    assert study_chain.stored_records(d)["planning"] == before
    # The kept record still finds its own table (option_ranking reads it by id).
    assert (d / BC.RESULT_FILE).read_bytes() == table
    assert _stage(d, "planning")["attempt"]["reason"] == err.value.reason


def test_a_basis_override_between_read_and_record_is_refused(made):
    """Through the real basis-override write: the record is refused and the
    store is unchanged."""
    d = made.dirs[0]
    judged = study_chain.stage_limits(d, "load")
    study_chain.override_criterion(d, "thd", 2.5, "a tighter THD limit")
    stored = project_meta.read_key(d, study_chain.META_KEY)
    with pytest.raises(study_chain.StudyChainStoreError) as err:
        study_chain.record_stage(d, "load", network_fingerprint="net-a", judged=judged)
    assert str(err.value) == (
        "the study basis changed during the run (thd): run the stage again; "
        "nothing recorded"
    )
    assert project_meta.read_key(d, study_chain.META_KEY) == stored
    rec = study_chain.record_stage(
        d,
        "load",
        network_fingerprint="net-a",
        judged=study_chain.stage_limits(d, "load"),
    )
    assert set(rec["inputs"]["basis"]) == set(SB.STAGE_CRITERIA["load"])


def test_a_goal_saved_while_ram_runs_refuses_the_ram_record(made, monkeypatch):
    """The Goal changes after the RAM stage read its target: the record is
    refused, the earlier record and its table stay as they were, and planning
    never runs on a floor from limits the record would not hold."""
    from services.adequacy import rbd

    d = made.dirs[0]
    _dc17_three_units(monkeypatch)
    _set_setting(d, "availability", 8.76)
    _fork(made)
    before = study_chain.stored_records(d)["ram"]
    table = (d / BC.RAM_FILE).read_bytes()
    built = rbd.template_rbd

    def diagram(n, **kw):
        _set_setting(d, "availability", 87.6)  # a Goal save while RAM runs
        return built(n, **kw)

    monkeypatch.setattr(rbd, "template_rbd", diagram)
    calls = []
    with pytest.raises(BC.StepRefused) as err:
        _fork(made, solve=_solve_stub(calls), run_id="r2")
    assert err.value.reason == (
        "the study basis changed during the run (availability): run the stage "
        "again; nothing recorded"
    )
    assert study_chain.stored_records(d)["ram"] == before
    assert (d / BC.RAM_FILE).read_bytes() == table
    assert calls == []


def test_a_refused_first_record_leaves_no_table(made, monkeypatch):
    """With no earlier table, a refused record leaves none behind."""
    from services.adequacy import rbd

    d = made.dirs[0]
    _dc17_three_units(monkeypatch)
    _set_setting(d, "availability", 8.76)
    built = rbd.template_rbd

    def diagram(n, **kw):
        _set_setting(d, "availability", 87.6)
        return built(n, **kw)

    monkeypatch.setattr(rbd, "template_rbd", diagram)
    with pytest.raises(BC.StepRefused):
        _fork(made)
    assert not (d / BC.RAM_FILE).exists()
    assert "ram" not in study_chain.stored_records(d)


def test_record_stage_refuses_a_criterion_its_stage_does_not_judge(made):
    d = made.dirs[0]
    judged = {
        **study_chain.stage_limits(d, "ram"),
        **study_chain.stage_limits(d, "load"),
    }
    with pytest.raises(study_chain.StudyChainStoreError) as err:
        study_chain.record_stage(d, "ram", network_fingerprint="net-a", judged=judged)
    assert str(err.value) == (
        "the ram stage does not judge poc_ramp, pst, thd, unbalance; nothing recorded"
    )
    assert "ram" not in study_chain.stored_records(d)


# ── C4 the settings the solve runs on against the basis ──────────────────


def test_settings_saved_after_the_fork_loaded_refuse_planning(made, monkeypatch):
    """The fork's settings change after it was loaded (here while the RAM
    stage runs): the solve's settings no longer give the basis's CO2 cap, so
    planning is refused by name before it solves."""
    from services.adequacy import rbd

    d = made.dirs[0]
    _set_setting(d, "availability", 8.76)  # so the RAM stage reaches its diagram

    def diagram(n, **kw):
        _set_setting(d, "co2", 7000.0)
        raise ValueError("no diagram")

    monkeypatch.setattr(rbd, "template_rbd", diagram)
    calls = []
    with pytest.raises(BC.StepRefused) as err:
        _fork(made, solve=_solve_stub(calls))
    assert err.value.reason == (
        "the settings changed after the fork was loaded (co2): run it again"
    )
    assert calls == []
    assert "planning" not in study_chain.stored_records(d)


def test_the_settings_check_reads_each_judged_settings_criterion(made):
    """The guard compares every judged settings criterion, and only those."""
    d = made.dirs[0]
    r = BC.StageRun(str(d), made.names[0], "r1", None, "fp", [], {}, threading.Event())
    cfg = (
        json.loads((d / "solver_config.json").read_text())
        if (d / "solver_config.json").exists()
        else {}
    )
    judged = study_chain.stage_limits(d, "planning")
    BC._solves_the_basis(r, cfg, judged)  # the same settings: no refusal
    for cid, value in (("availability", 87.6), ("co2", 1.0), ("cost_basis", 2001)):
        with pytest.raises(BC.StepRefused, match=rf"\({cid}\)"):
            BC._solves_the_basis(r, {**cfg, **SETTING_OF[cid](value)}, judged)
    other = {k: v for k, v in judged.items() if k != "co2"}
    BC._solves_the_basis(r, {**cfg, **SETTING_OF["co2"](1.0)}, other)


def test_the_settings_check_skips_criteria_the_settings_do_not_hold(made):
    """A judged criterion outside ``SETTINGS_CRITERIA`` (a load criterion)
    is not compared: the settings give no value for it."""
    d = made.dirs[0]
    r = BC.StageRun(str(d), made.names[0], "r1", None, "fp", [], {}, threading.Event())
    judged = {
        **study_chain.stage_limits(d, "load"),
        **study_chain.stage_limits(d, "planning"),
    }
    BC._solves_the_basis(r, {}, judged)


def test_the_settings_check_refuses_unreadable_settings_by_name(made):
    d = made.dirs[0]
    r = BC.StageRun(str(d), made.names[0], "r1", None, "fp", [], {}, threading.Event())
    judged = study_chain.stage_limits(d, "planning")
    with pytest.raises(BC.StepRefused) as err:
        BC._solves_the_basis(r, {"co2_limit_t_per_yr": "a lot"}, judged)
    assert "co2_limit_t_per_yr" in err.value.reason
    assert err.value.reason.endswith("so the planning stage cannot check its limits")


def test_the_settings_check_refuses_an_unreadable_marker_by_name(made):
    """The marker file holds bad bytes: refused, naming why."""
    from services import template_marker as tm

    d = made.dirs[0]
    judged = study_chain.stage_limits(d, "planning")
    (d / tm.MARKER_FILE).write_text("{not json")
    r = BC.StageRun(str(d), made.names[0], "r1", None, "fp", [], {}, threading.Event())
    with pytest.raises(BC.StepRefused) as err:
        BC._solves_the_basis(r, {}, judged)
    assert err.value.reason.endswith(", so the planning stage cannot check its limits")
    assert err.value.reason != ", so the planning stage cannot check its limits"


# ── C5 an invalid stored basis refuses each stage by name ─────────────────


@pytest.mark.parametrize(
    "slot, stage, cid, fields",
    [
        (1, "ram", "availability", {"unit": "%"}),
        (1, "ram", "availability", {"unit": None}),
        (3, "planning", "co2", {"pass_rule": "within"}),
    ],
)
def test_an_invalid_stored_basis_refuses_the_stage_by_name(
    made, slot, stage, cid, fields
):
    """Slot 3 overrides the RAM target, so ram reads no basis and planning
    is the first stage to read it."""
    d = made.dirs[slot - 1]
    _store_bad_basis(d, cid, **fields)
    with pytest.raises(BC.StepRefused) as err:
        _fork(made, slot=slot)
    assert err.value.reason.startswith("the stored study basis is invalid:")
    assert cid in err.value.reason
    assert err.value.reason.endswith(f"the {stage} stage cannot read its limits")
    assert stage not in study_chain.stored_records(d)
    assert _stage(d, stage)["attempt"]["reason"] == err.value.reason


# ── C6 records written before 40c stay current ───────────────────────────


def test_records_pinned_as_before_40c_stay_current(made, monkeypatch):
    """Ram pinned availability by name and planning pinned nothing: written
    through record_stage as the runners called it before 40c, both read done."""
    _dc17_three_units(monkeypatch)
    d = made.dirs[0]
    _set_setting(d, "availability", 8.76)
    _fork(made)
    recs = study_chain.stored_records(d)
    for stage, criteria in (("ram", ["availability"]), ("planning", [])):
        rec = recs[stage]
        study_chain.record_stage(
            d,
            stage,
            ledger_keys=list(rec["inputs"]["ledger"]),
            network_fingerprint=rec["inputs"]["network"],
            artefacts=rec["artefacts"],
            assumptions=rec["assumptions"],
            constraints_out=rec["constraints_out"],
            criteria=criteria,
        )
    assert _pins(d, "planning") == {}
    for stage in ("ram", "planning"):
        state = _stage(d, stage)
        # No network probe here, so freshness reads unknown; status is the
        # basis verdict: not out of date.
        assert state["status"] == "done" and not state.get("stale_because"), state
