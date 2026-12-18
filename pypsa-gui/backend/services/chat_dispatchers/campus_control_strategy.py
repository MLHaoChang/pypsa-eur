"""
The grid-connected control strategy (DC 12 slice 12b): the dispatchers for
campus_control_strategy, campus_apply_control_strategy and
campus_control_strategy_card. Schemas and routes:
`harness/catalogue_tools/campus_control_strategy.py`.
"""

from __future__ import annotations


def campus_control_strategy(project_id: str) -> dict:
    from services import chat_tools as _ct
    from services import control_strategy as _cst

    with _ct._acting() as (db, user):
        return _cst.proposal(_ct._gridspine_project(db, user, project_id))


def campus_apply_control_strategy(project_id: str) -> dict:
    from harness import edit_card as _ec
    from services import chat_tools as _ct
    from services import control_strategy as _cst
    from services.chat_dispatchers.campus_electrical import _gridspine_project_for_write
    from services.project_write_gate import require_writable

    # The card the user approved must still be this proposal's (its rows and binding), checked
    # again here, right before the write; the rows are recomputed, never taken from the call.
    # The sidecar's lock is held from that check to the write (12b-3).
    approved = _ec.approved_digest()
    with _ct._acting() as (db, user):
        project = _gridspine_project_for_write(db, user, project_id)
        require_writable(db, user, project)
        with _cst.apply_lock(project):
            if approved is not None:
                _ec.require_current(
                    "campus_apply_control_strategy",
                    {"project_id": project_id},
                    {"digest": approved},
                )
            return _cst.apply(project)


def campus_control_strategy_card(project_id: str) -> dict:
    """`GET …/island/control-strategy/card`: the apply card, written nowhere."""
    from routers.campus_electrical import control_strategy_card as _h
    from services import chat_tools as _ct

    return _ct._b2b_fit(_ct._campus_route(_h, project_id))


DISPATCHERS = {
    "campus_control_strategy": campus_control_strategy,
    "campus_apply_control_strategy": campus_apply_control_strategy,
    "campus_control_strategy_card": campus_control_strategy_card,
}
