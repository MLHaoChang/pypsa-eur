"""Live lookup admin routes (SCU 05 L4 PR4c2; security plan §2, §8, §10).

Mounted under `/api/admin/live-fetch` with the admin router's local-mode
refusal; CSRF comes from the app's middleware. Each route acts on the actor's
own org (their one membership, `OrgMembership` is unique per user), so no
route takes an org id. The deployment kill switch is super-admin only. No
chat tool reaches these routes (`services/not_via_chat.d/`).
"""

from __future__ import annotations

import os
import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    StringConstraints,
)
from sqlalchemy.orm import Session as DBSession

from db.models import User
from db.session import get_db
from deps import require_user
from services.library import live_fetch_admin as admin
from services.library import live_fetch_budget as budget
from services.library import live_fetch_ledger as ledger
from services.library import live_fetch_policy as policy
from services.tenancy_service import get_user_membership, is_org_admin

router = APIRouter()

MAX_HOST_IDS = 200


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class EnabledBody(_Strict):
    enabled: StrictBool


class SuspendedBody(_Strict):
    suspended: StrictBool


class HostsBody(_Strict):
    host_ids: list[Annotated[str, StringConstraints(min_length=1, max_length=64)]] = (
        Field(max_length=MAX_HOST_IDS)
    )
    revision: Annotated[str, StringConstraints(max_length=64)]


class CapsBody(_Strict):
    # null: the deployment's cap. Lower only, never above it (422).
    max_requests: StrictInt | None
    max_bytes: StrictInt | None
    revision: Annotated[str, StringConstraints(max_length=64)]


def _refuse(status: int, detail: dict):
    raise HTTPException(status_code=status, detail=detail)


def _org_admin(db: DBSession, actor: User) -> ledger.Context:
    """The actor's own org, as an org admin (or a super-admin who belongs to it)."""
    if not is_org_admin(db, actor):
        _refuse(
            403,
            {
                "error_kind": "live_fetch_admin_only",
                "message": "Only an org admin can change live lookup.",
            },
        )
    membership = get_user_membership(db, actor.id)
    if membership is None:
        _refuse(
            409,
            {
                "error_kind": "live_fetch_no_org",
                "message": "You do not belong to an organization.",
            },
        )
    ctx = ledger.Context(membership.org_id, actor.id)
    db.rollback()  # end the read; the service writes in its own transaction
    return ctx


def _env():
    return os.environ


def _result(res: admin.Result) -> dict:
    return {"ok": True, "audit_failed": res.audit_failed}


def _write(call):
    try:
        return _result(call())
    except admin.Moved:
        _refuse(
            409,
            {
                "error_kind": "live_fetch_settings_moved",
                "message": "These settings changed since you opened them. Reload and try again.",
            },
        )
    except policy.Refused:
        _refuse(
            422,
            {
                "error_kind": "live_fetch_host_not_allowed",
                "message": "A host is not on the shipped list.",
            },
        )
    except ValueError as exc:
        _refuse(422, {"error_kind": "live_fetch_cap_invalid", "message": str(exc)})
    except admin.NoOrg:
        _refuse(
            409,
            {
                "error_kind": "live_fetch_no_org",
                "message": "Your organization no longer exists.",
            },
        )
    except admin.NotSaved:
        _refuse(
            503,
            {
                "error_kind": "live_fetch_setting_not_saved",
                "message": "Live lookup could not be switched off. Try again, or ask your operator to suspend it.",
            },
        )
    except ledger.AuditFailed:
        _refuse(
            503,
            {
                "error_kind": "live_fetch_audit_failed",
                "message": "The change could not be audited, so nothing was changed.",
            },
        )


@router.get("")
def get_state(
    actor: User = Depends(require_user), db: DBSession = Depends(get_db)
) -> dict:
    ctx = _org_admin(db, actor)
    state = admin.state(
        ctx.org_id, policy.load_allowlist(), budget.Caps.from_env(_env()), _env()
    )
    state["can_suspend"] = bool(actor.is_super_admin)
    return state


@router.put("/enabled")
def put_enabled(
    body: EnabledBody,
    actor: User = Depends(require_user),
    db: DBSession = Depends(get_db),
) -> dict:
    ctx = _org_admin(db, actor)
    return _write(lambda: admin.set_org_enabled(ctx, body.enabled, _env()))


@router.put("/suspended")
def put_suspended(
    body: SuspendedBody,
    actor: User = Depends(require_user),
    db: DBSession = Depends(get_db),
) -> dict:
    if not actor.is_super_admin:
        _refuse(
            403,
            {
                "error_kind": "live_fetch_super_admin_only",
                "message": "Only a super-admin can suspend live lookup for every organization.",
            },
        )
    membership = get_user_membership(db, actor.id)
    ctx = ledger.Context(membership.org_id if membership else None, actor.id)
    db.rollback()
    return _write(lambda: admin.set_suspended(ctx, body.suspended, _env()))


@router.put("/hosts")
def put_hosts(
    body: HostsBody,
    actor: User = Depends(require_user),
    db: DBSession = Depends(get_db),
) -> dict:
    ctx = _org_admin(db, actor)
    return _write(
        lambda: admin.save_hosts(
            ctx, body.host_ids, body.revision, policy.load_allowlist(), _env()
        )
    )


@router.put("/caps")
def put_caps(
    body: CapsBody, actor: User = Depends(require_user), db: DBSession = Depends(get_db)
) -> dict:
    ctx = _org_admin(db, actor)
    return _write(
        lambda: admin.set_caps(
            ctx,
            body.max_requests,
            body.max_bytes,
            body.revision,
            budget.Caps.from_env(_env()),
            _env(),
        )
    )


@router.get("/audit")
def get_audit(
    limit: int = Query(50, ge=1, le=200),
    before: datetime | None = None,
    before_id: uuid.UUID | None = None,
    actor: User = Depends(require_user),
    db: DBSession = Depends(get_db),
) -> dict:
    ctx = _org_admin(db, actor)
    if before_id is not None and before is None:
        _refuse(
            422,
            {
                "error_kind": "live_fetch_audit_cursor_invalid",
                "message": "before_id needs before: page with both from the last row.",
            },
        )
    return {"rows": admin.audit_page(ctx.org_id, limit, before, before_id)}
