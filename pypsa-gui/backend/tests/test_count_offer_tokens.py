"""ALT-08 slice 1: the tool that measures a chat request, and its cache model."""

from __future__ import annotations

from harness.catalogue import TOOLS
from tools import count_offer_tokens as cot

SIZES = {"a": 100, "b": 50, "c": 30}


def test_an_unchanged_list_is_read_from_cache_after_the_first_request():
    rows = cot.conversation([["a", "b"]] * 3, SIZES, system=20, turn=10)
    assert rows[0] == {"request": 1, "read": 0, "written": 180, "total": 180}
    assert rows[1] == {"request": 2, "read": 180, "written": 10, "total": 190}
    assert rows[2] == {"request": 3, "read": 190, "written": 10, "total": 200}


def test_a_tool_added_at_the_end_keeps_only_the_tools_before_it_cached():
    # The system text and the history stand after the tools, so both are written again.
    rows = cot.conversation([["a", "b"], ["a", "b", "c"]], SIZES, system=20, turn=10)
    assert rows[1] == {"request": 2, "read": 150, "written": 70, "total": 220}


def test_a_changed_first_tool_leaves_nothing_cached():
    rows = cot.conversation([["a", "b"], ["c", "b"]], SIZES, system=20, turn=10)
    assert rows[1]["read"] == 0 and rows[1]["written"] == rows[1]["total"] == 120


def test_every_tool_of_the_request_is_sized_as_it_is_sent():
    tools = cot.offer()
    sizes = cot.tool_chars(tools)
    assert set(sizes) == {t["name"] for t in tools} <= {t["name"] for t in TOOLS}
    assert all(size > len(name) for name, size in sizes.items())
    assert sum(count for _, count, _ in cot.families(sizes)) == len(tools)
    assert sum(size for _, _, size in cot.families(sizes)) == sum(sizes.values())


def test_the_report_needs_no_key_and_says_what_it_counted():
    text = cot.report(tokens=False, model="unused")
    assert f"{len(cot.offer())} tool declarations" in text
    assert "(characters)" in text and "tokens" not in text


def test_the_token_count_is_refused_without_a_key(monkeypatch, capsys):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert cot.main(["--tokens"]) == 2
    assert "needs ANTHROPIC_API_KEY" in capsys.readouterr().err
