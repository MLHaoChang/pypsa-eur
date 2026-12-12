"""
DC study chain 38 (PR B): the dispatchers of the study basis's write tools.

Each calls the route function (``put_basis_criterion``,
``delete_basis_criterion``, ``put_basis_boundary``) through
``chat_tools._route`` with the active project, so ``_basis_write``'s gates run
unchanged: the project's edit lock, the harness lock and the route's own
refusals. Before that it checks that the card the user approved is still
this call's (``edit_card.require_current``) and the project is writable by
this user (``require_writable``): ``chat_scope.basis_write``. The route's
untyped refusals reach chat with a kind.
Schema: `harness/catalogue_tools/study_chain_basis.py`.
"""

from __future__ import annotations


def set_study_criterion(cid: str = "", value=None, note: str = "") -> dict:
    from routers.study_chain import CriterionOverride, put_basis_criterion
    from services.study_chain.chat_scope import basis_write

    args = {"cid": cid, "value": value, "note": note}
    return basis_write(
        "set_study_criterion",
        args,
        put_basis_criterion,
        cid,
        CriterionOverride(value=value, note=note),
        cid=cid,
    )


def reset_study_criterion(cid: str = "") -> dict:
    from routers.study_chain import delete_basis_criterion
    from services.study_chain.chat_scope import basis_write

    return basis_write(
        "reset_study_criterion", {"cid": cid}, delete_basis_criterion, cid, cid=cid
    )


def set_study_boundary(
    grid_role: str = "",
    assets_in: list | None = None,
    assets_out: list | None = None,
    poc: dict | None = None,
    note: str = "",
) -> dict:
    from routers.study_chain import BoundaryBody, put_basis_boundary
    from services.study_chain.chat_scope import basis_write

    args = {
        "grid_role": grid_role,
        "assets_in": assets_in,
        "assets_out": assets_out,
        "poc": poc,
        "note": note,
    }
    body = BoundaryBody(
        poc=poc,
        assets_in=assets_in or [],
        assets_out=assets_out or [],
        grid_role=grid_role,
        note=note,
    )
    return basis_write("set_study_boundary", args, put_basis_boundary, body)


DISPATCHERS = {
    "set_study_criterion": set_study_criterion,
    "reset_study_criterion": reset_study_criterion,
    "set_study_boundary": set_study_boundary,
}
