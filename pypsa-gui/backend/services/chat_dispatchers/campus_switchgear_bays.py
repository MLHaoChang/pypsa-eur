"""
The rated current of a switchgear bay per voltage (BAY-RATING-1): the dispatchers.

Both call the panel's own route function under the acting user, which checks
the edit lock on a write. Schemas: `harness/catalogue_tools/campus_switchgear_bays.py`.
"""

from __future__ import annotations


def campus_get_switchgear_bays(project_id: str) -> dict:
    """`GET …/switchgear-bays`."""
    from routers.campus_electrical import get_switchgear_bays as _h
    from services.chat_tools import _campus_route

    return _campus_route(_h, project_id)


def campus_set_switchgear_bays(project_id: str, levels: list) -> dict:
    """`PUT …/switchgear-bays`."""
    from routers.campus_electrical import BayRatings
    from routers.campus_electrical import save_switchgear_bays as _h
    from services.chat_tools import _campus_route

    return _campus_route(_h, project_id, BayRatings(levels=levels))


DISPATCHERS = {
    "campus_get_switchgear_bays": campus_get_switchgear_bays,
    "campus_set_switchgear_bays": campus_set_switchgear_bays,
}
