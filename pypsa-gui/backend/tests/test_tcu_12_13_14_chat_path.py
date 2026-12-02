# ruff: noqa: F811 -- imported pytest fixtures are used as arguments.
"""TCU 12-13 on the chat path: the assistant's refusals are typed frames, and nothing changes."""

import json
import uuid

from harness.loop import dispatch_tool_call
from harness.session import ChatSession
from services import project_registry
from tests.test_bulk_part_rederive import _network
from tests.test_owned_cost_writers import _bundle_of
from tests.test_workflow_tools import baseline, helpers_state  # noqa: F401


def _run(tool, args):
    frames, collector = [], []
    for event, data in dispatch_tool_call(
        ChatSession(), {"id": uuid.uuid4().hex, "name": tool, "input": args}, collector
    ):
        frames.append((event, data))
    return frames


def _errors(frames):
    return [d for e, d in frames if e == "tool_error"]


def test_the_assistant_setting_a_bad_rate_gets_a_typed_frame_and_stores_nothing(
    baseline,
):
    from routers.simulation import _state

    before = json.dumps(vars(_state["solver_config"]), sort_keys=True, default=str)
    frames = _run("update_solver_config", {"partial": {"discount_rate": -2}})
    errs = _errors(frames)
    assert errs, frames
    assert errs[0]["error_kind"] == "invalid_discount_rate"
    assert "-2" in str(errs[0]["message"])
    assert (
        json.dumps(vars(_state["solver_config"]), sort_keys=True, default=str) == before
    )


def test_the_assistant_opening_a_null_rate_project_is_refused_typed(
    client, install_network, project_row, session_ctx
):
    _bundle_of(client, install_network, _network(), name="tcu12_chat_bad")
    open_net = install_network(_network(), name="tcu12_chat_open")
    (
        project_registry.project_dir(project_row("tcu12_chat_bad"))
        / "solver_config.json"
    ).write_text('{"discount_rate": null}')
    frames = _run("load_project", {"name": "tcu12_chat_bad"})
    errs = _errors(frames)
    assert errs, frames
    assert errs[0]["error_kind"] == "invalid_solver_config_rate"
    assert session_ctx(client).network is open_net
