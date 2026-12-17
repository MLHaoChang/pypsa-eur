"""
Four-stage BESS requirement (DC chain 19, PR 2): the dispatcher for get_bess_requirement.

Schema and route: `harness/catalogue_tools/bess_requirement.py`. Calls the route function
(`routers.compare.get_bess_requirement`) through `chat_tools._route` on the active project, authorized as the
route's `ProjectAccessDep`; `services/compare/bess_requirement_view.py` adds the summaries and the caps.
"""

from __future__ import annotations


def get_bess_requirement(intent: str | None = None) -> dict:
    """The latest comparison's BESS requirement per intent with its summary, or no_data when none is held."""
    from routers.compare import get_bess_requirement as _h
    from services.chat_tools import _no_data, _route
    from services.compare import bess_requirement_view as V
    from services.study_chain.chat_scope import active_project

    out = _route(_h, intent=intent, project=active_project())
    if out is None:
        return _no_data("bess_requirement", V.NONE_HELD)
    return V.chat_view(out)


DISPATCHERS = {
    "get_bess_requirement": get_bess_requirement,
}
