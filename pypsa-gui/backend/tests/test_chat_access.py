"""Read-only current policy through authenticated HTTP; no provider needed."""
import uuid
from datetime import UTC, datetime, timedelta

import pytest


@pytest.fixture
def peer(_auth_db, seeded_identity):
    from db.models import OrgMembership, User
    from fastapi.testclient import TestClient
    import main
    from tests.conftest import attach_session

    _, session_local = _auth_db
    uid = uuid.uuid4()
    with session_local() as db:
        db.add(User(id=uid, email=f'access-{uid.hex}@example.com', password_hash='unused',
                    status='active', is_super_admin=False, created_at=datetime.now(UTC)))
        db.flush()
        db.add(OrgMembership(user_id=uid, org_id=seeded_identity['org_id'], role='member'))
        db.commit()
    with TestClient(main.app) as browser:
        yield attach_session(browser, session_local, uid), str(uid)


def _replace_lock(session_local, project_id, holder_id, expires_at):
    from db.models import ProjectLock

    project = uuid.UUID(str(project_id))
    holder = holder_id if isinstance(holder_id, uuid.UUID) else uuid.UUID(str(holder_id))
    with session_local() as db:
        row = db.get(ProjectLock, project)
        if row is not None:
            db.delete(row)
            db.commit()
        db.add(ProjectLock(project_id=project, holder_user_id=holder,
                           acquired_at=datetime.now(UTC), expires_at=expires_at))
        db.commit()
    return project, holder


def test_access_requires_authentication(anon_client):
    assert anon_client.get('/api/chat/access').status_code == 401


@pytest.mark.parametrize(('when', 'naive', 'holder', 'state', 'blocked'), [
    ('past', False, 'peer', 'unlocked', False),
    ('past', True, 'peer', 'unlocked', False),
    ('future', True, 'peer', 'other', True),
    ('future', False, 'self', 'yours', False),
])
def test_access_reports_lock_expiry_without_deleting_the_row(
    client, session_ctx, peer, seeded_identity, _auth_db, when, naive, holder, state, blocked,
):
    """A read must not prune an expired lock, and a naive timestamp is still UTC."""
    from db.models import ProjectLock

    assert client.post('/api/projects/Lock Read', params={'force': True, 'rebind': True}).status_code == 200
    _, peer_id = peer
    holder_id = seeded_identity['user_id'] if holder == 'self' else peer_id
    expiry = datetime.now(UTC) + (timedelta(minutes=10) if when == 'future' else -timedelta(minutes=10))
    if naive:
        expiry = expiry.replace(tzinfo=None)
    project, holder_uuid = _replace_lock(_auth_db[1], session_ctx(client).project_uuid, holder_id, expiry)
    observed = client.get('/api/chat/access', params={'project_id': str(project)})
    assert observed.status_code == 200, observed.text
    body = observed.json()
    assert body['project_lock'] == state
    assert ('project_writes_locked' in body['blockers']) is blocked
    with _auth_db[1]() as db:
        row = db.get(ProjectLock, project)
        assert row is not None and row.holder_user_id == holder_uuid


def test_access_reports_actual_confirmation_floors(client, monkeypatch):
    from harness import confirm
    monkeypatch.setattr(confirm, 'AUTO_APPROVE_TIERS', frozenset({'execution'}))
    response = client.get('/api/chat/access', params={'ui_mode': 'expert'})
    assert response.status_code == 200, response.text
    assert response.headers['Cache-Control'] == 'no-store'
    data = response.json()
    assert data['version'] == 1 and data['read_only'] is True
    rules = {row['tier']: row for row in data['confirmation_rules']}
    assert rules['read'] == {'tier': 'read', 'native': 'none', 'external': 'none'}
    assert rules['write'] == {'tier': 'write', 'native': 'none', 'external': 'user'}
    assert rules['execution'] == {'tier': 'execution', 'native': 'policy', 'external': 'user'}
    assert rules['destructive']['native'] == 'user'
    guided = client.get('/api/chat/access', params={'ui_mode': 'guided'}).json()
    assert next(r for r in guided['confirmation_rules'] if r['tier'] == 'write')['native'] == 'user'
    assert data['limits']['output_tokens_per_turn'] == 8192
    assert data['limits']['tool_calls_per_turn'] == 25
    assert data['session'] is None


@pytest.mark.parametrize(('ui_mode', 'restriction', 'expected'), [
    ('guided', 'standard', 'none'), ('guided', 'confirm_changes', 'user'),
    ('guided', 'read_only', 'blocked'), ('expert', 'standard', None),
])
def test_guided_names_the_tools_that_skip_its_write_card(client, session_ctx, monkeypatch,
                                                          ui_mode, restriction, expected):
    from harness import access
    assert client.post('/api/projects/Access', params={'force': True, 'rebind': True}).status_code == 200
    ctx = session_ctx(client)
    monkeypatch.setattr(access.restrictions, 'read',
                        lambda *_: {'mode': restriction, 'revision': str(uuid.uuid4())})
    response = client.get('/api/chat/access', params={'project_id': ctx.project_uuid, 'ui_mode': ui_mode})
    assert response.status_code == 200, response.text
    uncarded = response.json()['guided_uncarded']
    # SC-07 S1: site_scene_cancel discards the caller's own preview, uncarded as in Expert.
    assert uncarded == ([] if expected is None else
                        [{'tool': 'preview_project_changes', 'native': expected},
                         {'tool': 'site_scene_cancel', 'native': expected}])


def test_no_guided_uncarded_tool_is_an_edit():
    # The view reports these as Expert gates them; loop.py would still card an edit.
    from harness import confirm, edit_card
    assert not [name for name in confirm.GUIDED_UNCARDED if edit_card.is_edit(name)]


def test_access_is_bound_to_authorized_current_project(client, other_org_client, session_ctx):
    assert client.post('/api/projects/Access', params={'force': True, 'rebind': True}).status_code == 200
    ctx = session_ctx(client)
    original_id = ctx.project_uuid
    response = client.get('/api/chat/access', params={'project_id': ctx.project_uuid})
    assert response.status_code == 200, response.text
    assert response.json()['scope'] == {'project_id': ctx.project_uuid, 'project_name': 'Access'}
    assert other_org_client.get('/api/chat/access', params={'project_id': ctx.project_uuid}).status_code == 404
    assert client.post('/api/projects/Other', params={'force': True, 'rebind': True}).status_code == 200
    assert client.get('/api/chat/access', params={'project_id': original_id}).status_code == 409


def test_fresh_lock_and_revocation_cannot_be_replaced_by_an_old_snapshot(client, peer, session_ctx):
    browser, peer_id = peer
    assert client.post('/api/projects/Access', params={'force': True, 'rebind': True}).status_code == 200
    pid = session_ctx(client).project_uuid
    assert client.put('/api/projects/Access/members', json={'user_ids': [peer_id]}).status_code == 200
    assert browser.post(f'/api/projects/{pid}/activate').status_code == 200
    assert client.delete(f'/api/projects/{pid}/lock').status_code == 200
    assert browser.post(f'/api/projects/{pid}/lock').status_code == 200
    observed = client.get('/api/chat/access', params={'project_id': pid})
    assert observed.status_code == 200, observed.text
    assert observed.json()['project_lock'] == 'other'
    assert 'project_writes_locked' in observed.json()['blockers']
    assert peer_id not in observed.text and '@example.com' not in observed.text
    assert client.put('/api/projects/Access/members', json={'user_ids': []}).status_code == 409
    assert browser.delete(f'/api/projects/{pid}/lock').status_code == 200
    assert client.get('/api/chat/access').json()['project_lock'] == 'unlocked'
    assert client.put('/api/projects/Access/members', json={'user_ids': []}).status_code == 200
    assert browser.get('/api/chat/access', params={'project_id': pid}).status_code == 404


def test_owned_session_read_never_consumes_a_decision_or_creates_a_missing_session(client, other_org_client, seeded_identity):
    from harness import session as sessions

    sid = 'access-' + uuid.uuid4().hex
    assert client.get('/api/chat/access', params={'session_id': sid}).status_code == 404
    assert sessions.get_session(sid) is None
    sess = sessions.get_or_create_session(sid, owner_user_id=str(seeded_identity['user_id']))
    pending = sess.issue_confirmation(tool_name='delete_project', args={'name': 'private-marker'}, safety_tier='destructive')
    try:
        response = client.get('/api/chat/access', params={'session_id': sid})
        assert response.status_code == 200, response.text
        assert response.json()['session']['output_tokens_used'] is None
        assert pending.token not in response.text and 'private-marker' not in response.text
        assert pending.token in sess.pending_confirmations and not sess.confirmation_decisions
        foreign = other_org_client.get('/api/chat/access', params={'session_id': sid})
        missing = other_org_client.get('/api/chat/access', params={'session_id': 'not-present'})
        assert (foreign.status_code, foreign.json()) == (missing.status_code, missing.json())
        assert pending.token in sess.pending_confirmations
    finally:
        sessions.drop_session(sid)


@pytest.mark.parametrize(('mode', 'requested', 'effective'), [
    ('disabled', False, False), ('disabled', True, False), ('shadow', True, False),
    ('pilot', False, False), ('pilot', True, True), ('strict', False, True), ('strict', True, True),
])
def test_check_selection_reports_server_floor_without_changing_it(client, monkeypatch, mode, requested, effective):
    monkeypatch.setenv('PYPSA_GUI_ANSWER_ASSURANCE_MODE', mode)
    monkeypatch.setenv('OPENAI_API_KEY', 'private-secret-marker')
    response = client.get('/api/chat/access', params={'checked': requested, 'auto_approve': 'all'})
    assert response.status_code == 200, response.text
    assert response.json()['checking']['effective_for_selection'] is effective
    assert ('requested_checks_unavailable' in response.json()['blockers']) == (requested and mode not in {'pilot', 'strict'})
    assert next(r for r in response.json()['confirmation_rules'] if r['tier'] == 'destructive')['external'] == 'user'
    assert 'private-secret-marker' not in response.text


def test_owned_session_limits_refresh_without_a_provider(client, seeded_identity):
    from harness import budget, session as sessions

    sid = 'access-limits-' + uuid.uuid4().hex
    sess = sessions.get_or_create_session(sid, owner_user_id=str(seeded_identity['user_id']))
    try:
        sess.turns_started = budget.MAX_TURNS_PER_SESSION
        first = client.get('/api/chat/access', params={'session_id': sid}).json()
        assert 'session_unreported_usage_turn_limit' in first['blockers']
        sess.usage_reported = True
        sess.usage_acc['output_tokens'] = budget.MAX_OUTPUT_TOKENS_PER_SESSION
        second = client.get('/api/chat/access', params={'session_id': sid}).json()
        assert second['session']['output_tokens_used'] == 200000
        assert 'session_output_budget_exhausted' in second['blockers']
        assert 'session_unreported_usage_turn_limit' not in second['blockers']
    finally:
        sessions.drop_session(sid)


def test_invalid_server_policy_is_visible_even_without_check_opt_in(client, monkeypatch):
    monkeypatch.setenv('PYPSA_GUI_ANSWER_ASSURANCE_MODE', 'invalid-mode')
    response = client.get('/api/chat/access')
    assert response.status_code == 200, response.text
    assert response.json()['checking']['server_mode'] == 'unavailable'
    assert 'chat_policy_unavailable' in response.json()['blockers']


def test_busy_chat_state_refuses_access_read_without_waiting_for_the_turn(client, seeded_identity):
    from concurrent.futures import ThreadPoolExecutor
    from harness import session as sessions

    sid = 'access-busy-' + uuid.uuid4().hex
    sess = sessions.get_or_create_session(sid, owner_user_id=str(seeded_identity['user_id']))
    try:
        with ThreadPoolExecutor(max_workers=1) as worker:
            sess._lock.acquire()
            response = worker.submit(client.get, '/api/chat/access', params={'session_id': sid})
            try:
                # The lock is held until the answer or this limit, so a read that waits fails.
                assert response.result(timeout=20).status_code == 409
            finally:
                sess._lock.release()
        assert client.get('/api/chat/access', params={'session_id': sid}).status_code == 200
    finally:
        sessions.drop_session(sid)


@pytest.mark.parametrize('params', [{'ui_mode': 'admin'}, {'checked': 'approve-all'}, {'session_id': ''}, {'project_id': 'x' * 121}])
def test_malformed_selectors_cannot_grant_access(client, params):
    assert client.get('/api/chat/access', params=params).status_code == 422
