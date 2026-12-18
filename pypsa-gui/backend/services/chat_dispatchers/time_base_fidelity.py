"""
Time-base fidelity (DC study chain 12): the dispatcher for get_time_base_fidelity.

Schema and route: `harness/catalogue_tools/time_base_fidelity.py`. A thin wrapper over
`GET /api/projects/{name}/time-base-fidelity`, called in-process for the active project. The curves and traces
the route returns for the view are left out of the tool's result.
"""

from __future__ import annotations

_VIEW_ONLY = ("duration_curves", "member_traces")


def get_time_base_fidelity() -> dict:
    """The score, the per-metric errors and the stress cases of the active project's time base."""
    from routers.time_base_fidelity import get_time_base_fidelity as _h
    from services.chat_tools import _report_project, _route

    out = _route(_h, proj=_report_project())
    return {k: v for k, v in out.items() if k not in _VIEW_ONLY}


DISPATCHERS = {
    "get_time_base_fidelity": get_time_base_fidelity,
}
