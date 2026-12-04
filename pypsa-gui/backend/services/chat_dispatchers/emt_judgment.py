"""
EMT pack judgment dispatchers (GC-30b). Schemas and routes:
`harness/catalogue_tools/emt_judgment.py`.

Both call the route handler as the acting user (`_campus_route`), so the
route's own access and edit-lock checks apply.
"""

from __future__ import annotations


def _ct():
    from services import chat_tools

    return chat_tools


def _campus_route(*args, **kwargs):
    return _ct()._campus_route(*args, **kwargs)


def campus_get_emt_judgment(project_id: str) -> dict:
    """`GET …/judgment`: the latest run's stored pack judgment."""
    from routers.campus_electrical import get_pack_judgment as _h

    return _campus_route(_h, project_id)


def campus_rejudge_emt_pack(project_id: str, bundle: str) -> dict:
    """`POST …/psse/{bundle}/emt/judge`: judge the bundle's pack again."""
    from routers.campus_electrical import judge_pack as _h

    return _campus_route(_h, project_id, bundle=bundle)


DISPATCHERS = {
    "campus_get_emt_judgment": campus_get_emt_judgment,
    "campus_rejudge_emt_pack": campus_rejudge_emt_pack,
}
