"""
Report variants (business-case 19): the dispatcher for list_report_variants.

Schema and route: `harness/catalogue_tools/report_variants.py`. A thin wrapper
over `GET /api/projects/{name}/report-variants`, called in-process for the
active project.
"""

from __future__ import annotations


def list_report_variants() -> dict:
    """The newest study's rankable-option counts and whether its compare is stale."""
    from routers.report_jobs import report_variants as _h
    from services.chat_tools import _report_project, _route

    return _route(_h, project=_report_project())


DISPATCHERS = {
    "list_report_variants": list_report_variants,
}
