"""DC 32 (`.scratch/dc-template-study-chain/issues/32-chain-feedback-driver.md`): the chain feedback driver's
outer loop, `services/study_chain/feedback.py`, on fake plans and checks. Conditions are GK A (64)'s plan GO
F1-F12 and GK B (110)'s F9."""

from __future__ import annotations

import threading

import pytest

from services.study_chain import feedback as F

TARGETS = {"gt1", "gt2"}


def _plan(cost=100.0, status="converged", cuts=None, **kw):
    return {
        "status": status,
        "verdict": status,
        "cost_eur": cost,
        "sizes": {"gt1": 10.0},
        "cuts": cuts or {},
        "run_id": "r",
        **kw,
    }


def _ok(**kw):
    return {"ok": True, "evaluated": 1, "source": "fake", **kw}


def _fail(**kw):
    return {"ok": False, "evaluated": 1, "source": "fake", **kw}


class Script:
    """Round k's plan is `plans[k-1]` and check `name` answers `answers[name][k-1]` (the last one repeats)."""

    def __init__(self, plans, **answers):
        self.plans, self.answers, self.states = plans, answers, []

    def plan(self, state):
        self.states.append(state)
        return self.plans[min(state["round"], len(self.plans)) - 1]

    def checks(self):
        def make(name):
            seq = self.answers[name]
            return lambda p, s: seq[min(s["round"], len(seq)) - 1]

        return [(name, make(name)) for name in self.answers]


def run(script, **kw):
    kw.setdefault("derate_targets", TARGETS)
    return F.run_feedback(script.plan, script.checks(), **kw)


# ── convergence ─────────────────────────────────────────────────────────────


def test_a_firm_floor_from_ram_re_plans_once_then_converges():
    s = Script(
        [_plan(100.0), _plan(104.0)],
        ram=[_ok(firm={"value": 12.0, "k": 1}), _ok(firm={"value": 12.0, "k": 1})],
        dispatch=[_ok(), _ok()],
    )
    out = run(s)
    assert out["status"] == "converged" and len(out["rounds"]) == 2
    assert s.states[1]["firm"] == {"value": 12.0, "k": 1}
    assert (
        out["rounds"][0]["added"]["firm_cover_mw"]["to"] == 12.0
        and out["rounds"][1]["added"] == {}
    )
    assert out["sources"]["firm"] == "round 1 ram: fake"
    assert out["warnings"] == [] and "cost_drop" not in out["rounds"][1]


def test_all_checks_passing_with_nothing_added_converges_in_round_one():
    out = run(Script([_plan()], ram=[_ok()], dispatch=[_ok()]))
    assert out["status"] == "converged" and out["verdict"] == "converged in round 1"


def test_a_failing_check_that_tightens_nothing_stops_not_converged():
    out = run(Script([_plan()], ram=[_ok()], dispatch=[_fail()]))
    assert out["status"] == "not_converged" and "dispatch fails" in out["verdict"]
    assert len(out["rounds"]) == 1


def test_a_dispatch_cut_is_carried_into_the_next_plan():
    s = Script(
        [_plan(), _plan(101.0)], dispatch=[_fail(cuts={"p_floor_mw": 30.0}), _ok()]
    )
    out = run(s)
    assert s.states[1]["cuts"] == {"p_floor_mw": 30.0}
    assert out["status"] == "converged"
    assert out["sources"]["cuts"]["p_floor_mw"] == "round 1 dispatch: fake"


# ── F1: inner cuts carry over, never loosened ───────────────────────────────


def test_the_inner_loops_cuts_carry_into_the_next_round_and_are_not_added():
    s = Script(
        [_plan(cuts={"pst_rhs_mva": 5.0}), _plan(cuts={"pst_rhs_mva": 5.0})],
        ram=[_ok(firm={"value": 1.0}), _ok(cuts={"pst_rhs_mva": 9.0})],
    )
    out = run(s)
    assert s.states[1]["cuts"] == {"pst_rhs_mva": 5.0}
    first, second = out["rounds"]
    assert (
        first["carried"] == {"pst_rhs_mva": 5.0} and "pst_rhs_mva" not in first["added"]
    )
    # Round 2's check proposes a looser upper cut (9 > 5): the held cut stays, nothing is added, it settles.
    assert second["carried"] == {} and second["added"] == {}
    assert out["cuts"] == {"pst_rhs_mva": 5.0} and out["status"] == "converged"
    assert out["sources"]["cuts"]["pst_rhs_mva"] == "round 1 planning (r)"


@pytest.mark.parametrize(
    "key, held, looser, tighter",
    [("p_floor_mw", 10.0, 5.0, 15.0), ("import_cap_mw", 50.0, 60.0, 40.0)],
)
def test_a_cut_never_loosens_in_either_direction(key, held, looser, tighter):
    s = Script(
        [_plan()] * 3,
        dispatch=[
            _fail(cuts={key: held}),
            _fail(cuts={key: looser}),
            _fail(cuts={key: tighter}),
        ],
    )
    out = run(s, max_rounds=2)
    assert out["cuts"] == {key: held} and out["status"] == "not_converged"
    out = run(
        Script(
            [_plan()] * 3,
            dispatch=[_fail(cuts={key: held}), _fail(cuts={key: tighter}), _ok()],
        )
    )
    assert out["cuts"] == {key: tighter}


# ── F2: the inner status ────────────────────────────────────────────────────


def test_a_failed_plan_fails_the_run_and_keeps_the_finished_rounds():
    out = run(
        Script(
            [_plan(), _plan(status="failed")],
            dispatch=[_fail(cuts={"p_floor_mw": 1.0}), _ok()],
        )
    )
    assert out["status"] == "failed" and "round 2 plan failed" in out["verdict"]
    assert [r["round"] for r in out["rounds"]] == [1]


def test_an_aborted_plan_aborts_the_run():
    out = run(
        Script(
            [_plan(), _plan(status="aborted")],
            dispatch=[_fail(cuts={"p_floor_mw": 1.0}), _ok()],
        )
    )
    assert out["status"] == "aborted" and [r["round"] for r in out["rounds"]] == [1]


@pytest.mark.parametrize("inner", ["not_converged", "unresolved"])
def test_an_unsettled_plan_never_reads_converged(inner):
    out = run(Script([_plan(status=inner)], ram=[_ok()], dispatch=[_ok()]))
    assert out["status"] == "not_converged" and f"plan reads {inner}" in out["verdict"]
    assert out["rounds"][0]["plan"]["settled"] is False


def test_a_settled_plan_is_marked_settled():
    out = run(Script([_plan()], dispatch=[_ok()]))
    assert out["rounds"][0]["plan"]["settled"] is True


@pytest.mark.parametrize(
    "bad", [{"status": "weird", "cost_eur": 1.0}, {"cost_eur": 1.0}]
)
def test_a_plan_with_an_unknown_status_fails(bad):
    out = F.run_feedback(lambda s: bad, [("dispatch", lambda p, s: _ok())])
    assert out["status"] == "failed" and "returned status" in out["verdict"]


@pytest.mark.parametrize("cost", [None, float("nan"), float("inf"), "12"])
def test_a_plan_without_a_finite_cost_fails(cost):
    out = run(Script([_plan(cost=cost)], dispatch=[_ok()]))
    assert out["status"] == "failed" and "no finite cost" in out["verdict"]


# ── F3 / GK B F9: converged means judged ────────────────────────────────────


@pytest.mark.parametrize(
    "answer, words",
    [
        (
            {"ok": True, "evaluated": 1, "skipped": "no reliability diagram"},
            "ram skipped: no reliability diagram",
        ),
        (
            {"ok": True, "evaluated": 2, "not_evaluated": ["torsional"]},
            "ram could not evaluate torsional",
        ),
        ({"ok": True, "evaluated": 0}, "ram compared nothing"),
        ({"ok": True}, "ram compared nothing"),
    ],
)
def test_a_check_that_did_not_judge_blocks_converged(answer, words):
    out = run(Script([_plan()], ram=[answer], dispatch=[_ok()]))
    assert out["status"] == "not_converged" and words in out["verdict"]


def test_an_unjudged_check_that_still_tightens_runs_another_round():
    s = Script(
        [_plan(), _plan()],
        ram=[{"ok": True, "evaluated": 0, "firm": {"value": 3.0}}, _ok()],
    )
    out = run(s)
    assert len(out["rounds"]) == 2 and out["status"] == "converged"


def test_no_checks_is_refused():
    with pytest.raises(F.FeedbackRefusal, match="at least one check"):
        F.run_feedback(lambda s: _plan(), [])


# ── F4: external cuts ───────────────────────────────────────────────────────


def _ext(**kw):
    return {
        "key": "gfm_mva_min",
        "direction": "floor",
        "value": 20.0,
        "source": "external tool result, pack-1, case-3",
        **kw,
    }


def test_an_external_cut_seeds_round_one_and_keeps_its_source():
    s = Script([_plan(), _plan()], ram=[_ok(firm={"value": 1.0}), _ok()])
    out = run(s, external_cuts=[_ext()])
    assert s.states[0]["cuts"] == {"gfm_mva_min": 20.0} and s.states[1]["cuts"] == {
        "gfm_mva_min": 20.0
    }
    assert (
        out["sources"]["cuts"]["gfm_mva_min"] == "external tool result, pack-1, case-3"
    )
    assert out["refused"] == []


@pytest.mark.parametrize(
    "row, words",
    [
        ("not a row", "must be an object"),
        (_ext(key="not_a_cut"), "unknown sizing cut"),
        (_ext(direction="upper"), "is a floor cut, not upper"),
        (_ext(key="import_cap_mw", direction="floor"), "is an upper cut, not floor"),
        (_ext(value=float("nan")), "needs a finite number"),
        (_ext(value=float("inf")), "needs a finite number"),
        (_ext(value="20"), "needs a finite number"),
        (_ext(value=True), "needs a finite number"),
        (_ext(source=None), "needs its source"),
        (_ext(source="  "), "needs its source"),
    ],
)
def test_a_bad_external_row_is_refused_by_name_never_raised_nor_dropped(row, words):
    out = run(
        Script([_plan()], dispatch=[_ok()]), external_cuts=[row, _ext(key="p_floor_mw")]
    )
    assert len(out["refused"]) == 1 and words in out["refused"][0]["reason"]
    assert out["refused"][0]["row"] == 0
    assert out["cuts"] == {"p_floor_mw": 20.0}


def test_two_external_rows_on_one_key_keep_the_tighter_and_an_equal_keeps_the_earlier_source():
    cuts, sources, refused = F.accept_external(
        [
            _ext(value=10.0, source="a"),
            _ext(value=20.0, source="b"),
            _ext(value=20.0, source="c"),
            _ext(value=15.0, source="d"),
        ]
    )
    assert (
        cuts == {"gfm_mva_min": 20.0}
        and sources == {"gfm_mva_min": "b"}
        and refused == []
    )


# ── F5: firm floor and derates ──────────────────────────────────────────────


def test_the_firm_floor_merges_by_max_and_an_equal_keeps_the_earlier_source():
    s = Script(
        [_plan()] * 4,
        ram=[
            _ok(firm={"value": 10.0, "k": 1, "source": "x"}),
            _ok(firm={"value": 8.0, "k": 1}),
            _ok(firm={"value": 10.0, "k": 2}),
            _ok(firm={"value": 10.0}),
        ],
    )
    out = run(s)
    assert (
        out["firm"] == {"value": 10.0, "k": 1}
        and out["sources"]["firm"] == "round 1 ram: fake"
    )
    assert out["status"] == "converged" and len(out["rounds"]) == 2


def test_a_firm_floor_without_a_finite_value_is_refused():
    with pytest.raises(F.FeedbackRefusal, match="firm floor needs a finite value"):
        run(Script([_plan()], ram=[_ok(firm={"value": float("nan")})]))


def test_derates_merge_by_min_per_target():
    s = Script(
        [_plan()] * 4,
        ram=[
            _ok(derates={"gt1": 0.9, "gt2": 0.95}),
            _ok(derates={"gt1": 0.95}, firm={"value": 1.0}),
            _ok(derates={"gt1": 0.9, "gt2": 0.8}),
            _ok(),
        ],
    )
    out = run(s)
    assert out["derates"] == {"gt1": 0.9, "gt2": 0.8}
    assert out["sources"]["derates"] == {
        "gt1": "round 1 ram: fake",
        "gt2": "round 3 ram: fake",
    }
    assert s.states[1]["derates"] == {"gt1": 0.9, "gt2": 0.95}
    assert list(out["rounds"][2]["added"]) == ["derate:gt2"]


@pytest.mark.parametrize(
    "derates, targets, words",
    [
        ({"gt9": 0.5}, TARGETS, "unknown derate target gt9"),
        ({"gt1": 0.5}, None, "unknown derate target gt1"),
        ({"gt1": 1.5}, TARGETS, "must be from 0 to 1"),
        ({"gt1": -0.1}, TARGETS, "must be from 0 to 1"),
        ({"gt1": float("nan")}, TARGETS, "must be from 0 to 1"),
    ],
)
def test_an_unknown_or_out_of_range_derate_is_refused_by_name(derates, targets, words):
    out = run(Script([_plan()], ram=[_ok(derates=derates)]), derate_targets=targets)
    assert out["derates"] == {} and words in out["refused"][0]["reason"]
    assert out["refused"][0]["check"] == "ram" and out["refused"][0]["round"] == 1


# ── F7: the cost-drop flag ──────────────────────────────────────────────────


def _two_rounds(second_cost):
    return run(
        Script(
            [_plan(1_000_000.0), _plan(second_cost)],
            dispatch=[_fail(cuts={"p_floor_mw": 1.0}), _ok()],
        )
    )


def test_a_cost_drop_beyond_the_tolerance_is_flagged_not_failed():
    out = _two_rounds(1_000_000.0 * (1 - 1e-6) - 0.01)
    assert out["status"] == "converged"
    drop = out["rounds"][1]["cost_drop"]
    to = 1_000_000.0 * (1 - 1e-6) - 0.01
    assert drop == {
        "from": 1_000_000.0,
        "to": to,
        "pct": pytest.approx(100.0 * (to - 1e6) / 1e6),
    }
    assert drop["pct"] == pytest.approx(-1.01e-4)
    assert len(out["warnings"]) == 1 and "round 2: plan cost fell" in out["warnings"][0]


@pytest.mark.parametrize(
    "second", [1_000_000.0 * (1 - 1e-6) + 0.01, 1_000_000.0, 1_100_000.0]
)
def test_no_flag_within_the_tolerance_or_on_a_rise(second):
    out = _two_rounds(second)
    assert "cost_drop" not in out["rounds"][1] and out["warnings"] == []
    assert out["rounds"][1]["cost_change"] == pytest.approx((second - 1e6) / 1e6)


@pytest.mark.parametrize(
    "first, second, open_round",
    [
        ("not_converged", "converged", 1),
        ("converged", "not_converged", 2),
        ("unresolved", "unresolved", 1),
    ],
)
def test_a_cost_is_not_compared_when_a_round_has_not_settled(first, second, open_round):
    """Its cost can be a reduced year's and the other round's the full year's."""
    plans = [{**_plan(1e6), "status": first}, {**_plan(9e5), "status": second}]
    s = Script(plans, dispatch=[_fail(cuts={"p_floor_mw": 1.0}), _ok()])
    out = run(s)
    row = out["rounds"][1]
    assert "cost_change" not in row and "cost_drop" not in row
    assert out["warnings"] == []
    assert row["cost_note"] == (
        f"The cost is not compared with round 1: the plan of round {open_round} did not settle, so the two costs "
        "can cover different hours."
    )


def test_settled_rounds_carry_no_cost_note():
    assert all("cost_note" not in r for r in _two_rounds(999_000.0)["rounds"])


def test_the_first_round_has_no_cost_change():
    out = run(Script([_plan()], dispatch=[_ok()]))
    assert "cost_change" not in out["rounds"][0] and "cost_drop" not in out["rounds"][0]


# ── F8: budget and stop ─────────────────────────────────────────────────────


def _moving():
    return Script(
        [_plan()] * 9,
        dispatch=[_fail(cuts={"p_floor_mw": float(k)}) for k in range(1, 10)],
    )


@pytest.mark.parametrize("rounds", [1, 4, 8])
def test_the_round_budget_ends_not_converged_with_the_pending_cuts_named(rounds):
    out = run(_moving(), max_rounds=rounds)
    assert out["status"] == "not_converged" and len(out["rounds"]) == rounds
    assert (
        f"not converged in {rounds} rounds" in out["verdict"]
        and "p_floor_mw" in out["verdict"]
    )


@pytest.mark.parametrize("bad", [0, 9, -1, 2.0, "4", True, None])
def test_a_round_budget_outside_one_to_eight_is_refused_by_name(bad):
    with pytest.raises(F.FeedbackRefusal, match="max_rounds"):
        run(_moving(), max_rounds=bad)


@pytest.mark.parametrize("bad", [0, -1.0, float("nan"), float("inf"), "10", True])
def test_a_bad_seconds_budget_is_refused(bad):
    with pytest.raises(F.FeedbackRefusal, match="budget_s"):
        run(_moving(), budget_s=bad)


def test_the_seconds_budget_is_checked_before_each_round():
    ticks = iter([0.0, 0.0, 5.0, 9.99, 9.99, 15.0, 10.0, 10.0, 10.0])
    out = run(_moving(), budget_s=10.0, clock=lambda: next(ticks))
    assert out["status"] == "not_converged" and len(out["rounds"]) == 2
    assert "10 s budget ended after round 2" in out["verdict"]


def test_a_seconds_budget_never_skips_round_one():
    ticks = iter([0.0, 100.0, 100.0, 100.0, 100.0, 100.0])
    out = run(_moving(), budget_s=1.0, clock=lambda: next(ticks))
    assert len(out["rounds"]) == 1


def test_a_stop_before_round_two_keeps_round_one():
    stop = threading.Event()
    saved = []

    def on_round(row):
        saved.append(row["round"])
        stop.set()

    out = run(_moving(), stop_event=stop, on_round=on_round)
    assert out["status"] == "aborted" and out["verdict"] == "stopped before round 2"
    assert (
        saved == [1]
        and out["saved"] == [1]
        and [r["round"] for r in out["rounds"]] == [1]
    )


def test_a_stop_between_checks_never_passes_the_round_in_flight():
    stop = threading.Event()
    saved = []

    def ram(p, s):
        stop.set()
        return _ok()

    out = F.run_feedback(
        lambda s: _plan(),
        [("ram", ram), ("dispatch", lambda p, s: _ok())],
        stop_event=stop,
        on_round=lambda row: saved.append(row["round"]),
    )
    assert out["status"] == "aborted" and "before the dispatch check" in out["verdict"]
    assert saved == [] and out["rounds"] == []


def test_a_stop_during_the_plan_is_an_abort():
    stop = threading.Event()

    def plan(state):
        stop.set()
        return _plan(status="failed")

    out = F.run_feedback(plan, [("dispatch", lambda p, s: _ok())], stop_event=stop)
    assert out["status"] == "aborted" and out["rounds"] == []


# ── F11: on_round failure ───────────────────────────────────────────────────


def test_a_round_that_cannot_be_saved_fails_the_run_and_is_not_counted_saved():
    calls = []

    def on_round(row):
        calls.append(row["round"])
        if row["round"] == 2:
            raise OSError("disk full")

    out = run(_moving(), on_round=on_round)
    assert (
        out["status"] == "failed"
        and "round 2 could not be saved (OSError: disk full)" in out["verdict"]
    )
    assert out["saved"] == [1] and calls == [1, 2]


def test_checks_the_plan_could_not_run_qualify_a_converged_verdict():
    out = run(
        Script(
            [_plan()],
            dispatch=[_ok(not_run=["campus_flow", "gfm_tuning"])],
            ram=[_ok()],
        )
    )
    assert out["status"] == "converged"
    assert (
        out["verdict"]
        == "converged in round 1 (checks not run: campus_flow, gfm_tuning)"
    )


# ── the round row and its defaults (mutant survivors pinned) ────────────────


def test_a_round_row_holds_exactly_what_the_round_did():
    s = Script(
        [
            _plan(cost=100.0, cuts={"pst_rhs_mva": 5.0}),
            _plan(cost=101.0, cuts={"pst_rhs_mva": 5.0}),
        ],
        ram=[
            _ok(firm={"value": 10.0, "k": 2}, derates={"gt1": 0.9}),
            _ok(firm={"value": 12.0}),
        ],
        dispatch=[_ok(), _ok()],
    )
    out = run(s, max_rounds=2)
    first, second = out["rounds"]
    assert (
        first["cuts_in"] == {}
        and first["firm_in"] is None
        and first["derates_in"] == {}
    )
    assert first["plan"] == {
        "status": "converged",
        "verdict": "converged",
        "cost_eur": 100.0,
        "sizes": {"gt1": 10.0},
        "run_id": "r",
        "settled": True,
        "library_in_cost": True,
    }
    assert second["cuts_in"] == {"pst_rhs_mva": 5.0} and second["firm_in"] == {
        "value": 10.0,
        "k": 2,
    }
    assert second["derates_in"] == {"gt1": 0.9}
    # The firm floor rises 10 → 12 (max); the added row names where it came from, and the rise drops the old k.
    assert second["added"] == {
        "firm_cover_mw": {"from": 10.0, "to": 12.0, "source": "round 2 ram: fake"}
    }
    assert out["firm"] == {"value": 12.0}
    assert second["held"]["cuts"] == {
        "pst_rhs_mva": {"value": 5.0, "source": "round 1 planning (r)"}
    }
    assert second["checks"]["ram"] == {
        "ok": True,
        "evaluated": 1,
        "skipped": None,
        "not_evaluated": [],
        "not_run": [],
        "cuts": {},
        "firm": {"value": 12.0},
        "derates": {},
        "source": "fake",
    }


def test_a_plan_and_a_check_without_their_optional_fields_read_their_defaults():
    plan = {"status": "converged", "cost_eur": 1.0, "cuts": None, "sizes": None}
    out = F.run_feedback(
        lambda s: plan,
        [
            (
                "x",
                lambda p, s: {"ok": False, "evaluated": 1, "cuts": {"p_floor_mw": 1.0}},
            )
        ],
        max_rounds=1,
    )
    row = out["rounds"][0]
    assert (
        row["plan"]["sizes"] == {}
        and row["plan"]["run_id"] is None
        and row["plan"]["verdict"] is None
    )
    assert out["sources"]["cuts"] == {"p_floor_mw": "round 1 x: no source given"}
    out = F.run_feedback(
        lambda s: {**plan, "cuts": {"p_floor_mw": 2.0}}, [("x", lambda p, s: _ok())]
    )
    assert out["sources"]["cuts"] == {"p_floor_mw": "round 1 planning (no run id)"}


def test_a_failed_or_unsettled_plan_without_a_verdict_says_so():
    out = F.run_feedback(lambda s: {"status": "failed"}, [("x", lambda p, s: _ok())])
    assert out["verdict"] == "failed: round 1 plan failed (no reason given)"
    out = F.run_feedback(
        lambda s: {"status": "unresolved", "cost_eur": 1.0}, [("x", lambda p, s: _ok())]
    )
    assert (
        out["verdict"] == "not converged: round 1's plan reads unresolved (no verdict)"
    )


def test_a_plan_or_check_returning_nothing_is_handled_not_raised():
    out = F.run_feedback(lambda s: None, [("x", lambda p, s: _ok())])
    assert out["status"] == "failed" and "returned status None" in out["verdict"]
    out = F.run_feedback(lambda s: _plan(), [("x", lambda p, s: None)])
    assert (
        out["status"] == "not_converged"
        and "x fails; x compared nothing" in out["verdict"]
    )


def test_checks_given_as_a_generator_run_every_round():
    s = Script([_plan(), _plan()], dispatch=[_fail(cuts={"p_floor_mw": 1.0}), _ok()])
    out = F.run_feedback(s.plan, (c for c in s.checks()))
    assert out["status"] == "converged" and len(out["rounds"]) == 2
    assert set(out["rounds"][1]["checks"]) == {"dispatch"}


def test_no_external_rows_is_none_or_empty():
    assert F.accept_external(None) == ({}, {}, []) == F.accept_external(())


@pytest.mark.parametrize("factor", [0.0, 1.0])
def test_a_derate_of_zero_or_one_is_accepted(factor):
    out = run(Script([_plan()], ram=[_ok(derates={"gt1": factor})]))
    assert out["derates"] == {"gt1": factor} and out["refused"] == []


def test_a_cost_exactly_at_the_threshold_is_not_flagged():
    out = _two_rounds(999_999.0)  # 1e6 * (1 - 1e-6), exactly representable
    assert "cost_drop" not in out["rounds"][1] and out["warnings"] == []


def test_a_stop_during_a_plan_that_settles_still_stops_before_the_checks():
    stop = threading.Event()

    def plan(state):
        stop.set()
        return _plan()

    out = F.run_feedback(plan, [("dispatch", lambda p, s: _ok())], stop_event=stop)
    assert (
        out["status"] == "aborted"
        and out["verdict"] == "stopped during round 1's plan"
        and out["rounds"] == []
    )


def test_a_failed_or_unsettled_plan_quotes_its_own_verdict():
    out = F.run_feedback(
        lambda s: {"status": "failed", "verdict": "solver said no"},
        [("x", lambda p, s: _ok())],
    )
    assert out["verdict"] == "failed: round 1 plan failed (solver said no)"
    out = F.run_feedback(
        lambda s: _plan(status="unresolved", verdict="needs an EMT study"),
        [("x", lambda p, s: _ok())],
    )
    assert (
        out["verdict"]
        == "not converged: round 1's plan reads unresolved (needs an EMT study)"
    )


def test_a_check_that_says_why_it_fails_ends_the_run_with_that_reason():
    """E6-22: a second feed is missing, no cut can help, and the end names it instead of "tightened nothing"."""
    why = "More firm capacity cannot reach the goal."
    out = run(Script([_plan()], ram=[_fail(reason=why)], dispatch=[_ok()]))
    assert out["status"] == "not_converged"
    assert out["verdict"] == f"not converged: ram fails: {why}"
    assert out["rounds"][-1]["checks"]["ram"]["reason"] == why
    assert "reason" not in out["rounds"][-1]["checks"]["dispatch"]
    silent = run(Script([_plan()], ram=[_fail(reason=why)], dispatch=[_fail()]))
    assert "tightened nothing" in silent["verdict"] and why in silent["verdict"]


def test_a_cover_from_an_earlier_round_stays_when_the_supply_is_then_enough():
    """E6-22: the check hands on no cover once the supply is enough, which must not drop the one that made it so."""
    s = Script(
        [_plan(100.0), _plan(104.0)],
        ram=[_fail(firm={"value": 12.0, "k": 1}), _ok(reason="The supply is enough.")],
    )
    out = run(s)
    assert out["status"] == "converged"
    assert s.states[1]["firm"] == out["firm"] == {"value": 12.0, "k": 1}
