import assignments as a

ROW = {k: "x" for k in a.NEEDED} | {"acceptance": ["y"], "files": ["f.py"], "depends": [], "task": 0, "state": "OFFERED"}


def test_a_gap_is_named_and_an_empty_dependency_is_no_gap():
    assert a.missing([ROW]) == []
    assert a.missing([ROW | {"reviewers": ""}]) == ["x: no reviewers"]
    assert a.missing([{k: v for k, v in ROW.items() if k != "base"}]) == ["x: no base"]


def test_the_board_shows_every_field():
    text = a.board([ROW | {"id": "CX-040-r1", "team": "CODEX-B"}])
    assert "## CODEX-B" in text and "CX-040-r1" in text and "`f.py`" in text and "Depends on:** nothing" in text
