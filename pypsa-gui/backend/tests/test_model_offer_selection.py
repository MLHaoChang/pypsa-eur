"""ALT-08 slice 1: pure model of choosing a stable tool offer."""

from __future__ import annotations

import pytest

from harness.toolsets import CONTROL_TOOLS
from tools import count_offer_tokens as cot
from tools import model_offer_selection as mos


SIZES = cot.tool_chars(cot.offer())
NAMES = set(SIZES)


def test_step_keeps_core_then_loaded_order_and_deduplicates_wants():
    policy = mos.Policy(core=("list_projects", "find_capabilities"), ceiling=4)
    offered, loaded = mos.step(
        policy,
        ["read_result"],
        ["get_aggregate_load", "read_result", "get_aggregate_load"],
        [],
    )
    assert offered == [
        "list_projects",
        "find_capabilities",
        "read_result",
        "get_aggregate_load",
    ]
    assert loaded == ["read_result", "get_aggregate_load"]


def test_unknown_names_are_refused_and_unrequested_step_leaves_list_unchanged():
    policy = mos.Policy(core=("list_projects",), ceiling=0, drop=10)
    assert mos.step(policy, ["read_result"], [], []) == (
        ["list_projects", "read_result"],
        ["read_result"],
    )
    with pytest.raises(ValueError, match="unknown tool name"):
        mos.step(policy, [], ["not_a_catalogue_tool"], [])


def test_open_task_tools_stay_above_ceiling_and_drop_many_oldest_unused():
    policy = mos.Policy(core=("list_projects",), ceiling=2, drop=2)
    loaded = ["get_aggregate_load", "read_result", "get_load_shape", "ui_open_panel"]
    offered, remaining = mos.step(
        policy, loaded, ["ui_open_panel"], ["run_simulation", "get_aggregate_load"]
    )
    assert offered == [
        "list_projects",
        "get_aggregate_load",
        "ui_open_panel",
        "run_simulation",
    ]
    assert remaining == ["get_aggregate_load", "ui_open_panel", "run_simulation"]


def test_drop_is_capped_by_the_number_of_unused_loaded_tools():
    policy = mos.Policy(core=("list_projects",), ceiling=0, drop=10)
    offered, loaded = mos.step(policy, ["read_result"], ["ui_open_panel"], [])
    assert offered == ["list_projects", "ui_open_panel"]
    assert loaded == ["ui_open_panel"]


def test_reading_loop_counts_a_newly_wanted_tool_as_an_extra_request():
    turns = [{"wanted": ["get_aggregate_load"]}, {"wanted": ["read_result"]}]
    rows = mos.replay(
        mos.Policy(core=("list_projects",)), turns, SIZES, system=20, turn=10
    )
    assert rows[0]["extra_requests"] == 1
    assert rows[0]["total"] == rows[0]["written"] + rows[0]["read"]
    assert rows[0]["written"] > rows[0]["read"]


def test_replay_passes_base_and_retry_offers_through_cache_model():
    a, b = "list_projects", "read_result"
    rows = mos.replay(
        mos.Policy(core=(a,), ceiling=1),
        [{"wanted": [b]}],
        {a: 100, b: 50},
        system=20,
        turn=10,
    )
    assert rows == [
        {"request": 1, "read": 0, "written": 130, "total": 130, "extra_requests": 1},
        {"request": 2, "read": 100, "written": 90, "total": 190, "extra_requests": 0},
    ]
    assert sum(row["read"] for row in rows) == 100
    assert sum(row["written"] for row in rows) == 220
    assert sum(row["total"] for row in rows) == 320


def test_ranked_offer_does_not_count_its_present_tools_as_missing():
    rows = mos.replay(
        mos.Policy(core=("list_projects",), ceiling=1),
        [{"wanted": ["read_result"]}],
        {"list_projects": 100, "read_result": 50},
        system=20,
        turn=10,
        rank_each_message=True,
    )
    assert len(rows) == 1
    assert rows[0]["extra_requests"] == 0


def test_extra_request_cost_can_make_the_smaller_offer_dearer():
    names = ["get_aggregate_load", "read_result"]
    turns = [{"wanted": [names[index % 2]]} for index in range(10)]
    small = mos.replay(
        mos.Policy(core=(), ceiling=1, drop=1), turns, SIZES, system=10_000
    )
    full = mos.replay(
        mos.Policy(core=tuple(names), ceiling=0), turns, SIZES, system=10_000
    )
    assert sum(row["extra_requests"] for row in small) > 0
    assert sum(row["total"] for row in small) > sum(row["total"] for row in full)


def test_hand_checked_cache_arithmetic():
    rows = cot.conversation(
        [["a", "b"], ["a", "b", "c"]], {"a": 100, "b": 50, "c": 30}, 20, 10
    )
    assert rows[1] == {"request": 2, "read": 150, "written": 70, "total": 220}


def test_three_ten_turn_conversations_use_real_names_and_measured_sizes():
    assert set(SIZES) == {tool["name"] for tool in cot.offer()} <= NAMES
    scenarios = mos.example_conversations()
    assert set(scenarios) == {"reading_results", "building_site", "changing_subject"}
    assert all(len(turns) == 10 for turns in scenarios.values())
    assert all(
        set(names) <= SIZES.keys()
        for turns in scenarios.values()
        for turn in turns
        for names in turn.values()
    )


def test_compare_includes_full_fixed_growth_and_per_message_reranking():
    scenarios = mos.example_conversations()
    rows = mos.compare(scenarios["reading_results"], mos.example_policies())
    assert set(rows) == {"today_full", "fixed_core_growth", "ranked_each_message"}
    assert all(
        "read" in row and "written" in row and "total" in row for row in rows.values()
    )


def test_report_is_one_character_table_with_extra_request_counts():
    text = mos.report()
    assert "characters" in text
    assert "tokens" not in text
    assert text.count("|") >= 10
    assert "extra requests" in text


def test_core_uses_actual_control_tool_names():
    assert set(mos.example_policies()["fixed_core_growth"].core) <= set(CONTROL_TOOLS)


def test_retry_does_not_drop_a_tool_that_the_same_turn_uses():
    first, second = "get_aggregate_load", "read_result"
    turns = [
        {"wanted": [first]},
        {"wanted": [first, second]},
        {"wanted": [first, second]},
    ]
    rows = mos.replay(mos.Policy(core=(), ceiling=1, drop=1), turns, SIZES, system=20)
    assert sum(row["extra_requests"] for row in rows) == 2


def test_ranked_offer_protects_wanted_and_open_task_tools():
    turns = [{"wanted": ["get_aggregate_load"], "open_task": ["read_result"]}]
    rows = mos.replay(
        mos.Policy(core=(), ceiling=1, drop=1),
        turns,
        SIZES,
        system=20,
        rank_each_message=True,
    )
    assert len(rows) == 1 and rows[0]["extra_requests"] == 0
