# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""A scenario solved before a solve rule that reaches it reads out of date in the scenario comparison, and
has no cost in the ranking."""

# ruff: noqa: F811 -- imported shared fixtures.
from __future__ import annotations

import copy
import json
import threading
from types import SimpleNamespace

import pytest

from project_templates import eh_templates as T
from services import study_chain
from services.reports.chapters import _because_words
from services.solver import solve_rules
from services.solver_service import SolverConfig
from services.study import option_ranking as OR
from services.study_chain import bundle_chain as BC
from services.study_chain import record as R
from tests.test_scenario_bundle_chain import (  # noqa: F401
    _comparison,
    _dc17_three_units,
    _run,
    _solve_stub,
    made,
)
from tests.test_template_marker import baseline, dc_marker, eh_base  # noqa: F401


def _new_rule(monkeypatch, touches):
    """The app learns a rule the scenarios were not solved by."""
    monkeypatch.setitem(solve_rules.RULES, "later_rule", (1, touches))


def _planning(state):
    return next(s for s in state["stages"] if s["stage"] == "planning")


def _state(made, slot):
    return BC.comparison_state(made.dirs[slot - 1], made.names[slot - 1])


def _run_with_a_floor(made, run_id):
    BC.run_fork(
        made.dirs[2],
        made.names[2],
        run_id,
        threading.Event(),
        solve=_solve_stub([]),
        read_keys=BC.B.SCENARIO_READ_KEYS,
    )


def test_a_scenario_from_before_a_rule_is_out_of_date_and_not_ranked(made, monkeypatch):
    _run(made)
    assert all(f["cost"] is not None for f in _comparison(made))
    _new_rule(monkeypatch, lambda _n, _cfg: True)
    _run(made, slots=(1, 2), run_id="r2")

    old = _planning(_state(made, 3))
    assert (old["status"], old["stale_because"]) == ("out_of_date", ["solve_rules"])
    out = OR.rank_lifecycle_cost(_comparison(made))
    assert [(r["option_id"], r["rank"], r["cost"] is None) for r in out["rows"]] == [
        ("future-1", 1, False),
        ("future-2", 2, False),
        ("future-3", None, True),
    ]
    _run(made, slots=(3,), run_id="r3")
    assert _planning(_state(made, 3))["freshness"] == "fresh"


def test_a_rule_that_does_not_reach_the_scenario_leaves_it_current(made, monkeypatch):
    _run(made, slots=(1,))
    _new_rule(monkeypatch, lambda _n, _cfg: False)
    assert _planning(_state(made, 1))["freshness"] == "fresh"


def test_a_record_from_before_any_rule_was_kept_is_judged_too(made, monkeypatch):
    """What the released app wrote: a planning record without the rules."""
    _run(made, slots=(1,))
    records = study_chain.stored_records(made.dirs[0])
    # No rule reaches this project: the record is the one the released app writes.
    assert "solve_rules" not in records["planning"]["inputs"]
    rows = R.evaluate(
        {"planning": records["planning"]}, [], solve_rules={"later_rule": 1}
    )
    assert "solve_rules" in _planning({"stages": rows})["stale_because"]
    rows = R.evaluate({"planning": records["planning"]}, [], solve_rules={})
    assert "solve_rules" not in _planning({"stages": rows})["stale_because"]


def test_a_rule_that_changes_again_makes_the_result_out_of_date_again(
    made, monkeypatch
):
    _new_rule(monkeypatch, lambda _n, _cfg: True)
    _run(made, slots=(1,))
    assert _planning(_state(made, 1))["freshness"] == "fresh"
    monkeypatch.setitem(solve_rules.RULES, "later_rule", (2, lambda _n, _cfg: True))
    assert _planning(_state(made, 1))["stale_because"] == ["solve_rules"]
    _run(made, slots=(1,), run_id="r2")
    assert _planning(_state(made, 1))["freshness"] == "fresh"


def test_a_skipped_planning_stage_has_no_solve_a_rule_could_make_old():
    record = R.build_record(
        "planning",
        status=R.SKIPPED,
        ledger=[],
        records={},
        reason="nothing to size",
        network_fingerprint="n",
    )
    rows = R.evaluate(
        {"planning": record},
        [],
        network_fingerprint="n",
        solve_rules={"later_rule": 1},
    )
    assert "solve_rules" not in _planning({"stages": rows})["stale_because"]


def test_a_mix_without_the_asset_a_rule_is_about_is_settled_by_a_new_run(
    made, monkeypatch
):
    """The rule reaches the project but not the solved copy; a new run still settles it."""
    real = BC.B.apply_overrides

    def leaves_it_out(n, overrides, **kw):
        n.meta["left_out"] = True
        return real(n, overrides, **kw)

    monkeypatch.setattr(BC.B, "apply_overrides", leaves_it_out)
    _run(made, slots=(1,))
    _new_rule(monkeypatch, lambda n, _cfg: "left_out" not in n.meta)
    assert _planning(_state(made, 1))["stale_because"] == ["solve_rules"]
    _run(made, slots=(1,), run_id="r2")
    assert _planning(_state(made, 1))["freshness"] == "fresh"


def test_a_rule_that_needs_a_project_without_a_margin_is_settled_by_a_new_run(
    made, monkeypatch
):
    _run(made, slots=(1,))
    _new_rule(monkeypatch, lambda _n, cfg: not (cfg and cfg.reserve_margin))
    assert _planning(_state(made, 1))["stale_because"] == ["solve_rules"]
    _run(made, slots=(1,), run_id="r2")
    assert _planning(_state(made, 1))["freshness"] == "fresh"


def test_a_project_changed_so_that_a_rule_reaches_it_only_now_is_not_current(
    made, monkeypatch
):
    from services import ic_sensitivity as ics

    _new_rule(monkeypatch, lambda n, _cfg: bool((n.loads.p_set > 1e6).any()))
    _run(made, slots=(1,))
    assert _planning(_state(made, 1))["freshness"] == "fresh"
    ctx = ics._load_saved(str(made.dirs[0]), made.names[0])
    ctx.network.loads["p_set"] = 2e6
    probe = study_chain.context_probe(ctx)
    assert probe.solve_rules["later_rule"] == 1
    planning = _planning(BC.comparison_state(made.dirs[0], made.names[0], probe))
    assert planning["status"] == "out_of_date"
    assert "solve_rules" in planning["stale_because"]


def test_an_open_scenario_is_judged_by_the_rules_too(made, monkeypatch):
    from services import ic_sensitivity as ics

    _run(made, slots=(1,))
    ctx = ics._load_saved(str(made.dirs[0]), made.names[0])
    _new_rule(monkeypatch, lambda _n, _cfg: True)
    probe = study_chain.context_probe(ctx)
    assert probe.solve_rules["later_rule"] == 1
    state = BC.comparison_state(made.dirs[0], made.names[0], probe)
    assert _planning(state)["stale_because"] == ["solve_rules"]


@pytest.mark.parametrize("opened", [False, True])
def test_a_rule_about_the_reserve_margin_reaches_a_scenario_with_a_firm_floor(
    made, monkeypatch, opened
):
    """The project asks for no reserve margin; the scenario's planning stage adds one from its firm floor."""
    from services import ic_sensitivity as ics

    def state():
        ctx = ics._load_saved(str(made.dirs[2]), made.names[2])
        assert not ctx.solver_state["solver_config"].reserve_margin
        probe = study_chain.context_probe(ctx) if opened else None
        return _planning(BC.comparison_state(made.dirs[2], made.names[2], probe))

    _dc17_three_units(monkeypatch)
    _run_with_a_floor(made, "r1")
    assert study_chain.stored_records(made.dirs[2])["ram"]["constraints_out"]
    assert state()["freshness"] == "fresh"
    _new_rule(monkeypatch, lambda _n, cfg: bool(cfg.reserve_margin))
    assert state()["stale_because"] == ["solve_rules"]
    _run_with_a_floor(made, "r2")
    assert state()["freshness"] == "fresh"


def test_a_rule_about_the_reserve_margin_leaves_a_scenario_without_a_floor(
    made, monkeypatch
):
    _run(made, slots=(1,))
    assert not study_chain.stored_records(made.dirs[0])["ram"]["constraints_out"]
    _new_rule(monkeypatch, lambda _n, cfg: bool(cfg and cfg.reserve_margin))
    assert _planning(_state(made, 1))["freshness"] == "fresh"


@pytest.mark.parametrize(
    "cfg",
    [
        SolverConfig(),
        SolverConfig(reserve_margin=0.3),
        {"solver_name": "highs"},
        {"solver_name": "highs", "reserve_margin": 0.3},
    ],
    ids=["object", "object with a margin", "dict", "dict with a margin"],
)
def test_asking_with_a_margin_leaves_the_project_s_own_settings_alone(monkeypatch, cfg):
    seen = []
    _new_rule(monkeypatch, lambda _n, c: bool(seen.append(c)) or True)
    before = copy.deepcopy(cfg)
    ctx = SimpleNamespace(network=None, solver_state={"solver_config": cfg})

    assert solve_rules.touching_with_a_margin(ctx)["later_rule"] == 1
    asked = seen[-1]
    assert asked["reserve_margin"] if isinstance(asked, dict) else asked.reserve_margin
    assert ctx.solver_state["solver_config"] is cfg
    assert cfg == before


def test_a_plan_under_one_margin_for_every_period_reads_out_of_date():
    """E4-61: only a plan built in stages, and only through its firm floor."""
    from tests.test_rbd_stages import _site

    rule = "floor_margin_per_period"
    staged = SimpleNamespace(network=_site({2030: 20.0, 2035: 20.0}), solver_state={})
    assert solve_rules.touching_with_a_margin(staged)[rule] == 1
    assert rule not in solve_rules.touching_in(staged)
    one = SimpleNamespace(network=T.BUILDERS["eh_datacenter"](), solver_state={})
    assert rule not in solve_rules.touching_with_a_margin(one)
    # A network that can't be read counts as one it reaches, and never ends the run.
    unread = SimpleNamespace(network=SimpleNamespace(), solver_state={})
    assert solve_rules.touching_with_a_margin(unread)[rule] == 1
    none = SimpleNamespace(network=None, solver_state={})
    assert rule not in solve_rules.touching_with_a_margin(none)


def test_the_report_says_the_same_as_the_stepper():
    assert _because_words("solve_rules", {}) == (
        "the app now solves this project more accurately"
    )


def _price_co2(made, slot, price=100.0):
    """This fork's own settings, the only place a scenario can hold a CO2 price."""
    path = made.dirs[slot - 1] / "solver_config.json"
    held = json.loads(path.read_text()) if path.exists() else {}
    path.write_text(json.dumps({**held, "co2_price": price}))


@pytest.mark.parametrize("opened", [False, True])
def test_a_kept_cost_from_before_the_total_held_the_co2_price_is_out_of_date(
    made, monkeypatch, opened
):
    """E1-05: the lifecycle cost a scenario keeps left the CO2 price out. Only one with a price."""
    from services import ic_sensitivity as ics

    def state(slot):
        ctx = ics._load_saved(str(made.dirs[slot - 1]), made.names[slot - 1])
        probe = study_chain.context_probe(ctx) if opened else None
        return _planning(
            BC.comparison_state(made.dirs[slot - 1], made.names[slot - 1], probe)
        )

    _price_co2(made, 1)
    with monkeypatch.context() as before:  # the app as it was: no such rule
        before.setattr(solve_rules, "COST_RULES", {})
        _run(made, slots=(1, 2))
    assert state(1)["stale_because"] == ["solve_rules"]
    assert state(2)["freshness"] == "fresh"  # no price: its cost was whole
    _run(made, slots=(1,), run_id="r2")
    assert state(1)["freshness"] == "fresh"


def test_the_kept_cost_rule_leaves_the_plan_and_its_results_current(made):
    """Results work the cost out when they are read, so no solve is old because of it."""
    from services import ic_sensitivity as ics

    _price_co2(made, 1)
    ctx = ics._load_saved(str(made.dirs[0]), made.names[0])
    cfg = ctx.solver_state["solver_config"]
    assert cfg.co2_price == 100.0
    assert solve_rules.cost_touching(ctx.network, cfg) == {"co2_in_total": 1}
    assert "co2_in_total" not in solve_rules.touching(ctx.network, cfg)
    assert "co2_in_total" not in solve_rules.outdated(ctx.network, cfg)


def test_the_kept_cost_rule_is_asked_of_the_planning_stage_only():
    ram = R.build_record(
        "ram", status=R.DONE, ledger=[], records={}, network_fingerprint="n"
    )
    planning = R.build_record(
        "planning",
        status=R.DONE,
        ledger=[],
        records={"ram": ram},
        network_fingerprint="n",
    )
    rows = R.evaluate(
        {"ram": ram, "planning": planning},
        [],
        network_fingerprint="n",
        solve_rules=dict.fromkeys(solve_rules.COST_RULES, 1),
    )
    because = {s["stage"]: s["stale_because"] for s in rows}
    assert "solve_rules" in because["planning"]
    assert "solve_rules" not in because["ram"]
