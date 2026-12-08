"""
Every lock-gated chat tool is refused under a foreign lock, through DISPATCHERS.

`test_write_surface_lock_policy` checks the lock-gated NAME set, not that each
named tool's dispatcher is wrapped by `_lock_gated` and reaches
`_check_foreign_lock`. Two mutants survived for `start_campaign` (skip the
wrapper; skip the check). This test calls each gated dispatcher with no
arguments under another user's lock: the wrapper checks before the handler
binds its arguments, so a wrapped dispatcher answers 409 `project_locked` and
an unwrapped one fails differently (TypeError for the missing arguments, or a
different refusal).
Follow-up: .scratch/retro-frag-1/issues/03-tool-fragments-follow-up.md.
"""

import pytest
from fastapi import HTTPException

from services import chat_tools
from services.chat_tools_schema import TOOL_ROUTES
from tests.test_chat_tools_dispatch import (
    _bound_to,
    _hold_foreign_lock,
    _project_row_id,
    _save_and_bind_project,
)

GATED = sorted(chat_tools._lock_gated_tool_names())
ROUTELESS = [n for n in GATED if TOOL_ROUTES.get(n) in (None, [], ["_service_call_"])]


@pytest.fixture
def locked_project(client, install_network, _auth_db, session_ctx, second_identity):
    _engine, session_local = _auth_db
    name = "GatedDispatchTarget"
    _save_and_bind_project(client, install_network, name)
    pid = _project_row_id(session_local, name)
    ctx = session_ctx(client)
    _hold_foreign_lock(session_local, pid, second_identity["user_id"])
    return ctx


def test_the_routeless_set_includes_the_campaign_tools():
    assert {"start_campaign", "end_campaign"} <= set(ROUTELESS)


@pytest.mark.parametrize("tool", GATED)
def test_a_gated_dispatcher_refuses_under_a_foreign_lock(tool, locked_project):
    with _bound_to(locked_project), pytest.raises(HTTPException) as exc:
        chat_tools.DISPATCHERS[tool]()
    detail = exc.value.detail
    assert exc.value.status_code == 409, f"{tool}: {exc.value.status_code} {detail}"
    assert isinstance(detail, dict) and detail.get("error_kind") == "project_locked", (
        f"{tool}: {detail}"
    )
