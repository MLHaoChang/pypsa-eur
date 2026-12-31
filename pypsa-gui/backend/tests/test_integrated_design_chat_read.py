"""Integrated design, issue 01: the assistant reads the stored result.

``get_integrated_design`` is driven through the real dispatcher (``harness.loop.dispatch_tool_call``) and compared
with what the route serves on the same project.
"""

import json
import pathlib

import pytest

from harness.catalogue_tools import integrated_design as schema
from routers import integrated_design as route
from services.chat_dispatchers import integrated_design as chat
from services.integrated_design import store as S
from services.integrated_design import words
from tests import test_dc_study_chain_read_tools as reads
from tests import test_viewer_role_gate as gate

baseline, helpers_state = gate.baseline, gate.helpers_state
world, as_user = gate.world, gate.as_user
uncut = reads.uncut
TOOL = "get_integrated_design"
PAGE = json.loads(
    (
        pathlib.Path(__file__).parents[2]
        / "frontend/src/pages/results/__fixtures__/integratedDesign.json"
    ).read_text(encoding="utf-8")
)


@pytest.fixture
def shows(monkeypatch):
    """Let the route serve one of the page's examples."""

    def set_(name):
        monkeypatch.setattr(route, "stored_design", lambda proj: PAGE[name])
        return PAGE[name]

    return set_


def test_the_parts_offered_are_the_parts_served():
    assert schema.PART_ENUM == [*chat.PARTS, chat.START_CHECK]


def test_the_start_check_is_that_of_the_page(world, monkeypatch):
    said = {"ready": False, "saved": True, "reasons": [{"input": "Currency year"}], "more": 0}  # fmt: skip
    asked = []
    monkeypatch.setattr(route.run, "can_run", lambda name, project_key, **_: asked.append(project_key) or said)  # fmt: skip
    got = reads._result(world, TOOL, {"part": chat.START_CHECK})
    assert got == {"part": chat.START_CHECK, **said}
    (key,) = asked
    assert key.endswith(world["project"])


@pytest.mark.parametrize("name", list(PAGE))
def test_the_parts_together_are_the_answer_of_the_page(world, shows, name):
    page, whole = shows(name), {}
    for part in chat.PARTS:
        got = reads._result(world, TOOL, {"part": part})
        assert got.pop("part") == part
        answer = got.pop("answer")
        # Each part says itself whether the result still describes the project.
        assert got == {k: v for k, v in page.items() if k != "answer"}
        if page["answer"] is None:
            assert answer is None
            continue
        assert not whole.keys() & answer.keys()
        whole |= answer
    assert (whole or None) == page["answer"]


@pytest.mark.parametrize("name", list(PAGE))
def test_the_summary_fits_the_chat_without_being_cut(world, shows, name):
    from harness.results import _RESULT_CONTENT_CAP

    shows(name)
    got = reads._result(world, TOOL)
    assert got["part"] == "summary"
    assert len(json.dumps(got, ensure_ascii=False)) < _RESULT_CONTENT_CAP


def test_a_project_without_a_design_says_so(world):
    got = reads._result(world, TOOL)
    assert (got["state"], got["text"], got["answer"]) == (
        S.NONE,
        words.STATE_WORDS[S.NONE],
        None,
    )


def test_a_viewer_reads_what_the_route_serves_and_nothing_is_written(world, as_user):
    before = gate._state(world)
    got = reads._result(world, TOOL, user=world["viewer"])
    served = as_user(world["viewer"]).get(
        f"/api/projects/{world['project']}/integrated-design"
    )
    assert got == served.json() | {"part": "summary"}
    assert gate._state(world) == before


def test_someone_who_may_not_open_the_project_gets_nothing(world, shows):
    shows("reached")
    member = gate._member(world["session_local"], gate._org_of(world))
    err = reads._refusal(world, TOOL, user=member)
    assert "answer" not in err and "upgrades" not in json.dumps(err)


@pytest.mark.parametrize("part", ["all", "", 1, ["summary"]])
def test_a_part_that_does_not_exist_is_refused(world, part):
    err = json.dumps(reads._refusal(world, TOOL, {"part": part}))
    assert "summary" in err
