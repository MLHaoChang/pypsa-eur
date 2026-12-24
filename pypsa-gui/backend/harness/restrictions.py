"""Saved personal restrictions, separate from project data and model context."""
import uuid

from fastapi import HTTPException
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from db.models import ChatRestriction
from harness import named_projects
from services import project_acl, project_registry, project_write_gate
from services.pypsa_service import PyPSAService

MODES = frozenset({'standard', 'confirm_changes', 'read_only'})
_STRICTNESS = ('standard', 'confirm_changes', 'read_only')
INITIAL_REVISION = uuid.UUID(int=0)


def _unavailable():
    return HTTPException(503, {'error_kind': 'restriction_unavailable',
                               'message': 'Saved chat restrictions are unavailable. No tool was admitted.'})


def read(db, owner, project):
    """Missing rules preserve server floors; unreadable rules never default."""
    try:
        row = db.get(ChatRestriction, (owner, project))
        if row is None:
            return {'mode': 'standard', 'revision': str(INITIAL_REVISION)}
        if (row.mode not in MODES or not isinstance(row.revision, uuid.UUID)
                or row.revision == INITIAL_REVISION):
            raise _unavailable()
        return {'mode': row.mode, 'revision': str(row.revision)}
    except (SQLAlchemyError, ValueError, TypeError):
        raise _unavailable() from None


def current_project(db, user, expected):
    """Authenticate the exact current binding; the body cannot rebind it."""
    project = project_registry.resolve_project(db, user, expected)
    if str(project.id) != PyPSAService.get_active_context().project_uuid:
        raise HTTPException(409, 'Project binding changed. Refresh access before saving restrictions.')
    return project


def save(db, user, project, revision, mode):
    """Atomic current-revision save; standard is a tombstone, never deletion."""
    if mode not in MODES:
        raise HTTPException(422, 'Unknown restriction mode.')
    previous = read(db, user.id, project.id)
    if previous['revision'] != str(revision):
        raise HTTPException(409, 'Restrictions changed. Refresh access before saving again.')
    next_revision = uuid.uuid4()
    try:
        if revision == INITIAL_REVISION:
            db.add(ChatRestriction(user_id=user.id, project_id=project.id,
                                   revision=next_revision, mode=mode))
        else:
            changed = db.execute(update(ChatRestriction).where(
                ChatRestriction.user_id == user.id, ChatRestriction.project_id == project.id,
                ChatRestriction.revision == revision,
            ).values(revision=next_revision, mode=mode)).rowcount
            if changed != 1:
                db.rollback()
                raise HTTPException(409, 'Restrictions changed. Refresh access before saving again.')
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, 'Restrictions changed. Refresh access before saving again.') from None
    except SQLAlchemyError:
        db.rollback()
        raise _unavailable() from None
    return {'mode': mode, 'revision': str(next_revision)}


def capture(session, tool_name=None, args=None, *, refs=None):
    """Read fresh authoritative owner/project state at ordinary tool admission.

    With a tool and its arguments the projects the call names are read beside
    the open one (`harness.named_projects`): the strictest rule and the lowest
    role of all of them count. `refs` reads what an earlier call reached."""
    from services import chat_tools

    refs = named_projects.changed(tool_name, args) if refs is None else refs
    project_id = PyPSAService.get_active_context().project_uuid
    if not project_id and not refs:
        return None  # Unsaved drafts have no saved-project rules.
    with chat_tools._acting() as (db, user):
        if session.owner_user_id is not None and session.owner_user_id != str(user.id):
            raise HTTPException(403, {'error_kind': 'chat_ownership_changed',
                                      'message': 'This chat belongs to another user. No tool was admitted.'})
        snapshot = _open_project(db, user, project_id) if project_id else {
            'mode': 'standard', 'revision': str(INITIAL_REVISION), 'owner_id': str(user.id),
            'project_id': None, 'project_role': project_acl.EDIT}
        if not refs:
            return snapshot
        named = [(ref, _reached_projects(db, user, ref)) for ref in refs]
        found = [project for _, projects in named for project in projects]
        view = project_acl.VIEW in [snapshot['project_role'], *(p['project_role'] for p in found)]
        return {**snapshot, 'named': named,
                'mode': max([snapshot['mode'], *(p['mode'] for p in found)], key=_STRICTNESS.index),
                'project_role': project_acl.VIEW if view else snapshot['project_role']}


def _open_project(db, user, project_id):
    try:
        project = current_project(db, user, project_id)
    except HTTPException as exc:
        if exc.status_code == 409:
            # current_project's only 409 is the binding check above.
            # The save route keeps current_project's string detail (issue 21).
            raise HTTPException(409, {'error_kind': 'project_binding_changed',
                                      'message': 'The open project changed since this chat started. No tool was admitted.'}) from exc
        if exc.status_code != 404:
            raise
        # No access is not an unreadable store (issue 17); still 404, so a
        # project's existence never leaks across the access boundary.
        raise HTTPException(404, {'error_kind': 'project_access_denied',
                                  'message': 'You do not have access to this project. No tool was admitted.'}) from exc
    # The caller's project role, read fresh at every admission and again at
    # execution (require_current), so an editor demoted to viewer mid-turn
    # is refused at the next write (project-viewer-role 01, GK B R3).
    role = project_acl.project_role(db, user, project)
    return {**read(db, user.id, project.id), 'owner_id': str(user.id), 'project_id': str(project.id),
            'project_role': role}


def _reached_projects(db, user, ref):
    """Id, role and rule of every project `ref` (`named_projects.changed`) reaches.

    One without access is left out, like one that does not exist: the tool's
    own 404 stands, as on the web (`project_write_gate`)."""
    from routers import solve_queue

    kind, value = ref
    try:
        projects = (project_write_gate._path_projects(db, user, value) if kind == 'project'
                    else solve_queue.job_projects(db, user, value or None))
        return [{'project_id': str(project.id), 'project_role': role, **read(db, user.id, project.id)}
                for project in projects
                if (role := project_acl.project_role(db, user, project)) is not None]
    except SQLAlchemyError:
        raise _unavailable() from None


def role_admits(snapshot, tier):
    """Whether the snapshot's project role admits a tool of `tier`.

    The one rule for a viewer: the chat offers a tool exactly when dispatch
    would admit it (project-viewer-role 01, GK B3 V5). No snapshot (an
    unsaved draft) has no role to judge.
    """
    return snapshot is None or snapshot.get('project_role') == project_acl.EDIT or tier == 'read'


def view_only(snapshot):
    """True when the snapshot's caller may view the project but not change it."""
    return not role_admits(snapshot, 'write')


def _require_role(snapshot, tier):
    # A viewer's write is refused whatever personal rule is saved: a saved
    # 'standard' rule never loosens the role (project-viewer-role 01).
    if not role_admits(snapshot, tier):
        # Unnamed on purpose: a tool refusal goes to the model provider, and the
        # owner's email must not (the HTTP 403 and the GUI banner may name it).
        raise project_write_gate.refusal()


def require_allowed(snapshot, tier):
    _require_role(snapshot, tier)
    if snapshot is not None and snapshot['mode'] == 'read_only' and tier != 'read':
        raise HTTPException(403, {'error_kind': 'user_restriction',
                                  'message': 'Your saved project rule blocks non-read tools. Change it in Access and approvals to request this action.'})


def require_current(snapshot, session):
    """A later rule (even a change-and-restore) needs fresh tool admission.

    The projects the call names are in the snapshot, so the same ones are read."""
    fresh = capture(session, refs=tuple(ref for ref, _ in (snapshot or {}).get('named', ())))
    if fresh != snapshot:
        # Edit rights lost since admission refuse with the role's own kind,
        # not a generic revocation (project-viewer-role 01, GK B R3). An
        # unchanged role is never re-judged here: a viewer's read was admitted.
        if (snapshot or {}).get('project_role') == project_acl.EDIT:
            _require_role(fresh, 'write')
        raise HTTPException(409, {'error_kind': 'confirmation_revoked',
                                  'message': 'Your project restrictions changed. Request and review the action again.'})
