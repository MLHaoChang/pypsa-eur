"""A compared solve that found no plan with real starts in time is "not compared" in every place that ranks (E1-30):
never the worst, never left out unseen. A plan without a record of its method is not compared at all."""

import threading
from types import SimpleNamespace

import pytest

from harness import solve_validity as V
from services import ic_sensitivity as ics
from services.adequacy import eh_review, front, frontier, levers, redundancy
from services.finance import sensitivity as S
from services.results import baseline as B
from services.solver import process_uc as U
from services.solver import real_starts as RS
from services.solver_service import SolverConfig
from services.study import supply_architectures as SA
from tests.test_process_uc_solve_path import _process_net


def _open(**kw):
    return {"status": "warning", "condition": "time_limit", **kw}


def test_only_a_proof_says_that_no_plan_exists():
    assert "exists" in RS.not_solved_reason("infeasible")
    assert "longer time limit" not in RS.not_solved_reason("infeasible")
    assert "found in time" in RS.not_solved_reason("time_limit")
    assert RS.MORE_TIME in RS.not_solved_reason("time_limit")


@pytest.mark.parametrize(
    "row, is_open",
    [
        (_open(), True),
        ({"status": "time_limit", "point": None}, True),
        ({"status": "warning", "condition": "infeasible"}, False),
        ({"status": "ok", "condition": "time_limit"}, False),  # stopped with a plan
        ({"status": "not_applicable", "condition": None}, False),
    ],
)
def test_what_is_left_open(row, is_open):
    assert RS.left_open(row) is is_open


def _option(sid, cost):
    return {
        "scenario_id": sid,
        "status": "ok",
        "condition": "optimal",
        "meets_target": True,
        "cost_at_target_eur": cost,
    }


def test_redundancy_chooses_none_while_one_is_open():
    good = [_option("base", 2.0), _option("n1", 1.0)]
    assert redundancy.select_redundancy_option({"options": good})["selected_id"] == "n1"
    with pytest.raises(
        redundancy.RedundancyScenarioError, match="“parallel” could not be compared"
    ):
        redundancy.select_redundancy_option(
            {"options": [*good, _open(scenario_id="parallel")]}
        )
    proven = {"scenario_id": "x", "status": "warning", "condition": "infeasible"}
    assert (
        redundancy.select_redundancy_option({"options": [*good, proven]})["selected_id"]
        == "n1"
    )


def test_the_frontier_reads_no_knee_while_a_target_is_open():
    def point(target, ens, cost):
        return {
            "target_permyriad": target,
            "status": "ok",
            "point": {"achieved_ens_mwh": ens, "total_system_cost_eur": cost},
        }

    points = [point(10, 30.0, 100.0), point(5, 20.0, 110.0), point(1, 19.0, 5000.0)]
    assert frontier.knee_index(points, 100.0) == 1
    hole = {"target_permyriad": 3.0, "status": "time_limit", "point": None}
    assert frontier.knee_index([*points[:2], hole, points[2]], 100.0) is None
    assert frontier.left_open_targets([*points, hole]) == [3.0]


def test_the_review_names_no_cheapest_lever_while_one_is_open():
    def ids(options):
        report = {
            "sections": {"levers": {"status": "ok", "payload": {"options": options}}}
        }
        return [f["id"] for f in eh_review.review_report(report)["findings"]]

    levers = [
        {"kind": "import_cap", "value": v, "status": "ok", "cost_at_target_eur": c}
        for v, c in ((1, 5.0), (2, 4.0))
    ]
    assert "levers_best_option" in ids(levers)
    assert "levers_best_option" not in ids([*levers, _open(kind="import_cap", value=3)])


def test_supply_systems_put_a_failed_one_after_the_solved_ones():
    rows = [
        {"architecture_id": "a", "status": "failed", "total_cost_eur_per_year": None},
        {"architecture_id": "b", "status": "ok", "total_cost_eur_per_year": 3.0},
    ]
    assert [r["architecture_id"] for r in SA.ranked(rows)] == ["b", "a"]


def test_solves_ranked_against_each_other_never_mix_methods():
    cfg = SolverConfig()
    assert RS.one_method(cfg).process_uc == U.RANKED and cfg.process_uc == "auto"
    assert front._cfg_for(cfg, "ens_cap", 3.0).process_uc == U.RANKED
    chosen = SolverConfig(process_uc="linearised")
    assert RS.one_method(chosen) is chosen


def _sealed(method=None, why=None, mode="binary", options=None):
    n = _process_net()
    plan = (
        SimpleNamespace(method=method, why=why, priced=False, gap=None)
        if method
        else None
    )
    n.meta[V.APPLIED_KEY] = V.applied_record(
        "highs",
        options or {},
        {"linearized_unit_commitment": mode == "linearised"},
        mode,
        plan=plan,
    )
    return n


def test_a_variant_that_fell_back_is_known_by_its_record():
    assert RS.fell_back(_sealed(RS.RELAXED, "time_limit", "linearised")) == "time_limit"
    assert RS.fell_back(_sealed(RS.REAL)) is None
    assert (
        RS.fell_back(_sealed(mode="linearised")) is None
    )  # the relaxed method was chosen
    assert RS.fell_back(_process_net()) is None


def test_a_plan_is_exact_by_its_record_not_by_the_setting():
    auto = SolverConfig()
    assert RS.is_exact(_sealed(RS.REAL), auto)
    assert not RS.is_exact(_sealed(RS.RELAXED, "time_limit", "linearised"), auto)
    assert not RS.is_exact(_process_net(), auto)  # no record: it may have fallen back
    assert RS.is_exact(_process_net(), SolverConfig(process_uc="binary"))


@pytest.mark.parametrize("record", [None, {"v": "damaged"}])
def test_a_plan_without_a_readable_record_is_not_compared(record):
    n = _process_net()
    n.meta.pop(V.APPLIED_KEY, None)
    if record is not None:
        n.meta[V.APPLIED_KEY] = record
    with pytest.raises(RS.MethodUnknown, match="run the simulation again"):
        RS.with_the_plans_method(n, SolverConfig())
    chosen = SolverConfig(process_uc="linearised")
    assert RS.with_the_plans_method(n, chosen) is chosen
    with pytest.raises(B.BaselineRefused) as refused:
        B.solve_baseline(
            n,
            SolverConfig(),
            B.BaselinePlan((), (), ()),
            solve=lambda *a, **k: pytest.fail("solved"),
        )
    assert refused.value.code == "plan_method_unknown"


@pytest.mark.parametrize(
    "condition, says",
    [("time_limit", "found in time"), ("infeasible", "exists for it")],
)
def test_the_investment_case_names_the_reason_and_the_way_out(condition, says):
    n = _sealed(RS.REAL)
    with pytest.raises(B.BaselineRefused) as refused:
        B.solve_baseline(
            n,
            SolverConfig(),
            B.BaselinePlan((), (), ()),
            solve=lambda *a, **k: ("warning", condition),
        )
    assert refused.value.code == f"baseline_not_established:{condition}"
    assert (
        says in refused.value.detail
        and "for the plan and this comparison together" in refused.value.detail
    )
    assert (RS.MORE_TIME in refused.value.detail) is (condition == "time_limit")


def _step(monkeypatch, n, solve):
    state = {"solver_config": SolverConfig(finance={"wacc_nominal": 0.08})}
    ctx = SimpleNamespace(network=n, solver_state=state)
    monkeypatch.setattr(ics, "_load_saved", lambda storage, name: ctx)
    monkeypatch.setattr(ics, "_saved_key", lambda ctx, digest: ("h", {}, "f"))
    base = {"fingerprint": "f", "assumptions_hash": "h"}
    with pytest.raises(S.StepRefused) as refused:
        ics.evaluate(
            "/x", "P", base, "discount_rate:low", threading.Event(), solve=solve
        )
    return refused.value


def test_a_sensitivity_step_asks_for_the_plans_method_and_says_why_it_failed(
    monkeypatch,
):
    asked = []
    got = _step(
        monkeypatch,
        _sealed(RS.REAL),
        lambda cfg, *a, **k: asked.append(cfg.process_uc) or ("warning", "time_limit"),
    )
    assert asked == [U.REAL_ONLY]
    assert (
        got.code == "not_solved"
        and "found in time" in got.reason
        and RS.MORE_TIME in got.reason
    )


def test_a_sensitivity_of_a_plan_without_a_record_solves_nothing(monkeypatch):
    got = _step(monkeypatch, _process_net(), lambda *a, **k: pytest.fail("solved"))
    assert (
        got.code == "plan_method_unknown" and "run the simulation again" in got.reason
    )


@pytest.mark.parametrize(
    "solved, fails",
    [
        (_sealed(RS.RELAXED, "time_limit", "linearised"), True),
        (_sealed(RS.REAL), False),
    ],
)
def test_a_variant_that_fell_back_fails_and_its_fork_goes(monkeypatch, solved, fails):
    """The one path of the tornado, the supply systems and the design map."""
    from services import project_registry, project_write_gate, validation_service
    from services.adequacy import campaign
    from services.solve_queue import solve_queue
    from services.study import findings as F
    from services.study import tornado_runner as T

    row, gone = SimpleNamespace(name="fork", id="fork"), []
    monkeypatch.setattr(campaign, "check", lambda *a, **k: None)
    monkeypatch.setattr(campaign, "record", lambda *a, **k: None)
    monkeypatch.setattr(validation_service, "validate_for_run", lambda net, cfg: [])
    monkeypatch.setattr(project_write_gate, "check_requester", lambda *a: None)
    monkeypatch.setattr(project_registry, "registry_key", lambda row: "k")
    monkeypatch.setattr(project_registry, "project_dir", lambda row: "/x")
    monkeypatch.setattr(T.study_forks, "create_variant_fork", lambda *a, **k: row)
    monkeypatch.setattr(
        T.study_forks, "delete_fork", lambda db, row, **k: gone.append(row.name)
    )
    monkeypatch.setattr(
        solve_queue,
        "enqueue_unique",
        lambda *a, **k: (SimpleNamespace(status="completed"), True),
    )
    monkeypatch.setattr(T, "_wait_variant", lambda job, stop: None)
    monkeypatch.setattr(T.R, "fork_network_from_disk", lambda row: (solved, "hash"))
    ctx = SimpleNamespace(solver_state_lock=threading.Lock())
    record = {"variants": [], "solves_charged": 0}
    run = T.ForkSolver(
        None, "u", SimpleNamespace(id="base"), "s", threading.Event(), record, ctx
    )
    if fails:
        with pytest.raises(F.VariantFailed) as failed:
            run(None, SolverConfig(), "v")
        assert (failed.value.code, failed.value.condition) == (
            "no_real_starts",
            "time_limit",
        )
    else:
        assert run(None, SolverConfig(), "v") is solved
    assert gone == ["fork"]


def test_ranked_options_are_solved_to_a_coarser_gap_than_a_plan():
    n = _process_net()
    plan, site, ranked = (
        SolverConfig(process_uc=m) for m in ("auto", U.REAL_ONLY, U.RANKED)
    )
    assert (
        U.plan_gap(n, plan) == U.plan_gap(n, site) == 1e-4
        and U.plan_gap(n, ranked) == 1e-3
    )
    assert (
        U.plan_time_limit(n, plan)
        == U.plan_time_limit(n, site)
        == 3600
        > U.plan_time_limit(n, ranked)
    )
    assert all(U.planning_uc_mode(n, c) == "binary" for c in (plan, site, ranked))
    own = SolverConfig(process_uc=U.RANKED, mip_gap=0.02, mip_time_limit_s=60)
    assert (U.plan_gap(n, own), U.plan_time_limit(n, own)) == (0.02, 60)
    asked = RS.with_the_plans_method(_sealed(RS.REAL), SolverConfig(), ranked=True)
    assert asked.process_uc == U.RANKED


def _gap(option, gap=1e-3):
    return {**option, "reached_gap": gap}


def test_a_difference_within_the_gaps_decides_nothing():
    a, b = _gap(_option("base", 100.0)), _gap(_option("n1", 100.15))
    assert RS.too_close(a, b) and not RS.too_close(a, _gap(_option("n1", 100.3)))
    assert not RS.too_close(
        _option("base", 100.0), _option("n1", 100.0)
    )  # exact costs: a tie is a tie
    assert redundancy.select_redundancy_option({"options": [a, b]})[
        "undecided_with"
    ] == ["n1"]
    assert "undecided_with" not in redundancy.select_redundancy_option(
        {"options": [a, _gap(_option("n1", 100.3))]}
    )
    assert levers._distinct_costs([a, b]) == [100.0]
    assert levers._distinct_costs([_option("base", 100.0), _option("n1", 100.15)]) == [
        100.0,
        100.15,
    ]


def test_the_review_calls_close_levers_undecided():
    options = [
        _gap(
            {"kind": "import_cap", "value": v, "status": "ok", "cost_at_target_eur": c}
        )
        for v, c in ((1, 100.1), (2, 100.0))
    ]
    report = {"sections": {"levers": {"status": "ok", "payload": {"options": options}}}}
    ids = [f["id"] for f in eh_review.review_report(report)["findings"]]
    assert "levers_undecided" in ids and "levers_best_option" not in ids


def test_close_supply_systems_are_named():
    rows = [
        _gap({"architecture_id": k, "status": "ok", "total_cost_eur_per_year": c})
        for k, c in (("a", 100.0), ("b", 100.1), ("c", 150.0))
    ]
    assert SA.best_of(rows) == "a" and SA.undecided_with(rows) == ["b"]
    assert SA.undecided_with([]) == []


def test_no_knee_where_the_step_is_within_the_gaps():
    def point(target, ens, cost, gap):
        row = {
            "target_permyriad": target,
            "status": "ok",
            "point": {"achieved_ens_mwh": ens, "total_system_cost_eur": cost},
        }
        return _gap(row, gap) if gap else row

    def points(gap):
        return [
            point(10, 30.0, 10000.0, gap),
            point(5, 20.0, 10995.0, gap),
            point(1, 19.0, 20000.0, gap),
        ]

    assert frontier.knee_index(points(None), 100.0) == 1
    assert (
        frontier.knee_index(points(1e-3), 100.0) is None
    )  # 995 for 1,000 saved, known to about 21
    assert "between 10 ‱ and 5 ‱" in frontier.open_knee_step(points(1e-3), 100.0)
    assert frontier.knee_index(points(1e-4), 100.0) == 1
    assert frontier.open_knee_step(points(1e-4), 100.0) is None


@pytest.mark.parametrize(
    "mode, method, why, asked, gap",
    [
        # SP20 on 0823886e: the gap asked of that solve, never a constant.
        ("binary", RS.REAL, None, 0.05, 0.05),
        ("binary", RS.REAL, None, 1e-3, 1e-3),
        ("binary", RS.REAL, None, None, RS.UNKNOWN_GAP),
        ("binary", RS.REAL, "time_limit", 0.05, RS.UNKNOWN_GAP),
        ("linearised", RS.RELAXED, "time_limit", 0.05, None),
    ],
)
def test_a_plan_without_a_reported_gap_counts_as_the_one_asked_for_only_when_it_finished(
    mode, method, why, asked, gap
):
    options = {} if asked is None else {"mip_rel_gap": asked}
    assert RS.reached_gap(_sealed(method, why, mode, options)) == gap


def test_two_options_inside_the_gap_that_was_asked_are_not_ranked():
    """At a chosen gap of 5 % a cost 3 % lower is not known to be lower; at 0.1 % it is."""

    def row(cost, asked):
        n = _sealed(RS.REAL, None, "binary", {"mip_rel_gap": asked})
        return _gap(_option("x", cost), RS.reached_gap(n))

    assert RS.too_close(row(100.0, 0.05), row(103.0, 0.05))
    assert not RS.too_close(row(100.0, 1e-3), row(103.0, 1e-3))


def test_a_stopped_plan_at_an_unknown_gap_decides_nothing():
    stopped = _gap(_option("base", 100.0), RS.UNKNOWN_GAP)
    assert RS.too_close(stopped, _gap(_option("n1", 150.0)))


def test_the_islands_relaxed_plan_is_a_relaxed_plan_although_binary_was_asked():
    n = _sealed(RS.RELAXED, None, "binary")
    n.meta[V.APPLIED_KEY]["linearized_unit_commitment"] = True
    assert (
        RS.is_relaxed(n)
        and not RS.is_exact(n, SolverConfig())
        and RS.reached_gap(n) is None
    )
    assert RS.with_the_plans_method(n, SolverConfig()).process_uc == U.RELAXED


def test_a_process_unit_beside_another_committable_unit_has_the_time_limit_too():
    n = _process_net()
    n.add("Generator", "genset", bus=n.buses.index[0], p_nom=1.0, committable=True)
    assert not U.may_fall_back(n, SolverConfig())
    assert U.plan_time_limit(n, SolverConfig()) == 3600
    assert U.plan_time_limit(n, SolverConfig(process_uc="binary")) == 0


def test_a_cost_within_the_gaps_takes_no_point_off_the_front():
    from services.adequacy import front

    def points(gap):
        return [
            {
                "status": "ok",
                "point": {
                    "total_eur_per_yr": c,
                    "lp_ens_mwh": 5.0,
                    "co2_t_per_yr": 1.0,
                    "reached_gap": gap,
                },
            }
            for c in (1e6, 1.001e6)
        ]

    for gap, on_front in ((1e-3, True), (1e-5, False), (None, False)):
        front.mark_dominance(pts := points(gap), "lp_ens")
        assert [p["on_front"] for p in pts] == [True, on_front]


def test_a_cell_of_the_design_map_names_the_systems_too_close_to_its_winner():
    from services.study.system_type_map import cell_of

    rows = [
        {"architecture_id": k, "label": k, "status": "ok", "total_cost_eur_per_year": c}
        for k, c in (("a", 100.0), ("b", 100.1))
    ]
    table = {"rows": rows, "best_architecture_id": "a"}
    assert cell_of(0, 0, {**table, "undecided_with": ["b"]})["undecided_with"] == ["b"]
    assert "undecided_with" not in cell_of(0, 0, table)


def test_every_hour_of_a_year_keeps_the_old_method_with_no_limit_of_the_apps(
    monkeypatch,
):
    n = _process_net()
    monkeypatch.setattr(U, "is_year_base", lambda _n: True)
    cfg = SolverConfig()
    assert U.planning_uc_mode(n, cfg) == U.relaxed_uc_mode(n) == "plain"
    assert U.plan_time_limit(n, cfg) == 0 and not U.may_fall_back(n, cfg)


def test_a_plan_the_user_asked_for_never_falls_back():
    assert U.may_fall_back(_process_net(), SolverConfig())
    assert not U.may_fall_back(_process_net(), SolverConfig(process_uc="binary"))
