"""Plan a batch of scenario runs without touching projects or the solver."""

from itertools import permutations

import pytest

from services.scenario_runs.plan import Scenario, group_findings, outcome, plan, words


def scenario(id_, state="no_result", *, parent=None, items=(), seconds=None):
    return Scenario(id_, id_.replace("_", " ").title(), parent, state, items, seconds)


def item(code, message, *, entity=None, blocking=False, hash_=None):
    return {
        "code": code,
        "severity": "error" if blocking else "warning",
        "message": message,
        "blocking": blocking,
        "entity": entity,
        "hash": hash_ or code,
    }


def never_unusual(finding):
    return False


def test_findings_group_by_code_entity_and_message_counting_each_scenario_once():
    common = item("price", "Fuel price above the usual range", entity="gas")
    different_message = item("price", "Fuel price below the usual range", entity="gas")
    different_entity = item(
        "price", "Fuel price above the usual range", entity="diesel"
    )
    refusal = item("supply", "No connection", blocking=True)
    scenarios = [
        scenario("b", items=[common, refusal]),
        scenario("a", items=[common, common, different_message, different_entity]),
    ]

    groups = group_findings(scenarios)

    assert [
        (group.code, group.entity, group.message, group.scenario_ids, group.blocking)
        for group in groups
    ] == [
        ("supply", None, "No connection", ("b",), True),
        ("price", "gas", "Fuel price above the usual range", ("a", "b"), False),
        ("price", "diesel", "Fuel price above the usual range", ("a",), False),
        ("price", "gas", "Fuel price below the usual range", ("a",), False),
    ]
    assert group_findings(reversed(scenarios)) == groups


def test_findings_rank_blocking_then_coverage_then_code():
    one = item("alpha", "One")
    many = item("zulu", "Many")
    blocking_one = item("beta", "Must fix", blocking=True)
    blocking_many = item("yankee", "Must fix", blocking=True)
    other = item("delta", "Other")
    scenarios = [
        scenario("a", items=[many, blocking_many, one, other]),
        scenario("b", items=[many, blocking_many, blocking_one]),
    ]

    assert [g.code for g in group_findings(scenarios)] == [
        "yankee",
        "beta",
        "zulu",
        "alpha",
        "delta",
    ]


def test_one_blocked_parent_does_not_hold_its_children_or_other_scenarios():
    refusal = item("no_grid", "No grid connection", blocking=True)
    child_warning = item("fuel", "Review fuel price")
    scenarios = [
        scenario("child", parent="parent", items=[child_warning], seconds=30),
        scenario("parent", items=[refusal], seconds=9000),
        scenario("independent", seconds=20),
    ]

    result = plan(scenarios, at_once=2, unusual=never_unusual)

    assert result.start == ("independent", "child")
    assert result.blocked == {"parent": (refusal,)}
    assert result.estimate_s == 30


def test_up_to_date_is_skipped_calculating_is_not_restarted_and_failed_can_retry():
    scenarios = [
        scenario("stale", "out_of_date", seconds=100),
        scenario("running", "calculating", seconds=9000),
        scenario("current", "up_to_date", seconds=9000),
        scenario("failed", "failed", seconds=40),
        scenario("fresh", "no_result"),
    ]

    result = plan(scenarios, at_once=3, unusual=never_unusual)

    assert result.start == ("failed", "fresh", "stale")
    assert result.skipped_up_to_date == ("current",)
    assert result.already_running == ("running",)
    assert result.estimate_s == 100


def test_one_confirmation_holds_all_starts_until_every_reported_hash_is_confirmed():
    first = item("price", "Review price", entity="gas", hash_="price-a")
    second = item("price", "Review price", entity="gas", hash_="price-b")
    unrelated = item("efficiency", "Efficiency changed", hash_="not-unusual")
    scenarios = [
        scenario("a", items=[first, unrelated], seconds=90),
        scenario("b", items=[second], seconds=75),
        scenario("c", seconds=60),
    ]

    def unusual(finding):
        return finding["code"] == "price"

    pending = plan(scenarios, at_once=2, unusual=unusual)
    partially_confirmed = plan(
        scenarios,
        at_once=2,
        unusual=unusual,
        confirmed=frozenset({"price-a", "old-hash"}),
    )
    ready = plan(
        scenarios,
        at_once=2,
        unusual=unusual,
        confirmed=frozenset({"price-a", "price-b"}),
    )

    assert pending.start == partially_confirmed.start == ()
    assert pending.estimate_s is partially_confirmed.estimate_s is None
    assert len(pending.to_confirm) == len(partially_confirmed.to_confirm) == 1
    assert pending.to_confirm[0].scenario_ids == ("a", "b")
    assert pending.to_confirm[0].hashes == ("price-a", "price-b")
    assert partially_confirmed.to_confirm[0].scenario_ids == ("b",)
    assert partially_confirmed.to_confirm[0].hashes == ("price-b",)
    assert ready.start == ("a", "b", "c")
    assert ready.to_confirm == ()
    assert ready.estimate_s == 135


def test_parent_precedes_children_through_three_levels_in_every_input_order():
    scenarios = [
        scenario("leaf", parent="middle", seconds=60),
        scenario("middle", parent="root", seconds=120),
        scenario("root", seconds=180),
    ]
    result = plan(scenarios, at_once=2, unusual=never_unusual)
    assert result.start == ("root", "middle", "leaf")
    for permutation in permutations(scenarios):
        assert plan(permutation, at_once=2, unusual=never_unusual) == result


def test_only_selected_projects_are_planned_when_parent_is_outside_the_selection():
    result = plan(
        [scenario("child", parent="not_selected")],
        at_once=1,
        unusual=never_unusual,
    )
    assert result.start == ("child",)


@pytest.mark.parametrize("edges", [[("a", "a")], [("a", "b"), ("b", "c"), ("c", "a")]])
def test_rejects_cycles_even_when_the_nodes_would_not_start(edges):
    scenarios = [scenario(key, "up_to_date", parent=parent) for key, parent in edges]
    with pytest.raises(ValueError, match="cycle"):
        plan(scenarios, at_once=1, unusual=never_unusual)


def test_refuses_duplicate_scenario_ids_to_prevent_double_starts():
    with pytest.raises(ValueError, match="Duplicate scenario ID"):
        plan([scenario("same"), scenario("same")], at_once=1, unusual=never_unusual)


@pytest.mark.parametrize("slots,minutes", [(2, 16), (3, 10)])
def test_longest_first_estimate_against_hand_scheduled_lanes(slots, minutes):
    # Two lanes: (10+4+2, 8+6). Three lanes: (10, 8+2, 6+4).
    scenarios = [scenario(str(i), seconds=60 * i) for i in (10, 8, 6, 4, 2)]
    assert (
        plan(scenarios, at_once=slots, unusual=never_unusual).estimate_s == 60 * minutes
    )


def test_missing_duration_uses_the_median_of_known_starts_only():
    scenarios = [
        scenario("long", seconds=140),
        scenario("short", seconds=120),
        scenario("missing"),
        scenario("current", "up_to_date", seconds=9999),
    ]
    result = plan(scenarios, at_once=2, unusual=never_unusual)
    assert result.estimate_s == 250  # The median is 130: lanes 140 and 130+120.


def test_no_duration_estimate_when_no_start_times_are_known():
    result = plan(
        [scenario("unknown"), scenario("up_to_date", "up_to_date", seconds=60)],
        at_once=2,
        unusual=never_unusual,
    )
    assert result.estimate_s is None
    assert words(result) == "2 scenarios: 1 starts, 1 at once; 1 is up to date"


def test_large_lane_limit_uses_only_the_lanes_that_have_work():
    result = plan([scenario("a", seconds=30)], at_once=10**9, unusual=never_unusual)
    assert result.estimate_s == 30
    assert words(result) == "1 scenario: 1 starts, 1 at once, about 30 seconds"


@pytest.mark.parametrize("slots", [0, -1])
def test_requires_at_least_one_lane_even_for_an_empty_plan(slots):
    with pytest.raises(ValueError, match="at_once"):
        plan([], at_once=slots, unusual=never_unusual)


def test_plan_words_show_starts_lanes_estimate_skips_and_blockers():
    refusal = item("no_grid", "No grid connection", blocking=True)
    scenarios = [
        *(scenario(f"start_{index}", seconds=800) for index in range(9)),
        scenario("cached", "up_to_date"),
        scenario("another_cached", "up_to_date"),
        scenario("blocked", items=[refusal]),
    ]

    assert words(plan(scenarios, at_once=3, unusual=never_unusual)) == (
        "12 scenarios: 9 start, 3 at once, about 40 minutes; "
        "2 are up to date; 1 can't start"
    )


def test_plan_words_explain_an_empty_batch():
    result = plan([], at_once=1, unusual=never_unusual)
    assert result.estimate_s is None
    assert words(result) == "0 scenarios: 0 start"


def test_outcome_counts_each_end_state_independently():
    assert outcome({"p4": "aborted", "p1": "done", "p2": "failed", "p3": "done"}) == {
        "aborted": 1,
        "done": 2,
        "failed": 1,
    }
    assert outcome({}) == {}
