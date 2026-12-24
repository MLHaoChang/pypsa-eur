"""LG-22: the audit row and the two switches around the ENTSO-E day-ahead fetch.

A refusal makes no request and leaves a row; every path after the attempt row
writes its closing row; no row holds the token; both switches are read fresh
at the check point and each stops only its own channel; a member cannot toggle
the org switch and only a super-admin can suspend.
"""

from __future__ import annotations

import contextlib
import uuid

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

import main
from db.models import LiveFetchAudit, LiveFetchSettings, Organization
from services import market_prices as M
from services import market_prices_egress as E
from services.library import live_fetch_admin as live_admin
from services.library import live_fetch_ledger as ledger
import tests.test_tenancy_api as _tenancy_tests
from tests.test_market_prices import TOKEN, Replay, _fixture
from tests.test_tenancy_api import _add_membership, _create_org, _create_user, _login

auth_env, auth_session_local = (
    _tenancy_tests.auth_env,
    _tenancy_tests.auth_session_local,
)

KEY = "k" * 40


@pytest.fixture(autouse=True)
def _audit_key(monkeypatch):
    monkeypatch.setenv(ledger.AUDIT_KEY_ENV, KEY)
    monkeypatch.setenv("SECRET_KEY", "s" * 40)


def _org(session_local, **flags) -> uuid.UUID:
    org = _create_org(session_local)
    if flags:
        _set_org(session_local, org.id, **flags)
    return org.id


def _set_org(session_local, org_id, **flags) -> None:
    with session_local() as db:
        row = db.get(Organization, org_id)
        for k, v in flags.items():
            setattr(row, k, v)
        db.commit()


def _set_settings(session_local, **flags) -> None:
    with session_local() as db:
        row = db.get(LiveFetchSettings, 1)
        if row is None:
            row = LiveFetchSettings(id=1, suspended=False, updated_at=ledger._now())
            db.add(row)
        for k, v in flags.items():
            setattr(row, k, v)
        db.commit()


def _rows(session_local, org_id=None) -> list[LiveFetchAudit]:
    with session_local() as db:
        q = select(LiveFetchAudit).order_by(LiveFetchAudit.created_at)
        if org_id is not None:
            q = q.where(LiveFetchAudit.org_id == org_id)
        return list(db.scalars(q).all())


def _guard(session_local, org_id) -> E.Guard:
    ctx = ledger.Context(org_id, uuid.uuid4())
    return E.Guard(ctx, sessions=session_local)


def _fetch(session_local, org_id, replay, *, guard=None, token=TOKEN):
    guard = guard or _guard(session_local, org_id)
    with M.egress_guard(guard.run):
        return M.fetch_day_ahead("DE-LU", 2024, token=token, transport=replay.transport)


def _decisions(rows):
    return [r.decision for r in rows]


# --- (a) a refusal makes no request and leaves a row ---------------------------


def test_an_org_switch_off_makes_no_request_and_leaves_a_refused_row(
    auth_session_local, auth_env
):
    org = _org(auth_session_local, market_prices_fetch_enabled=False)
    replay = Replay(body=_fixture())
    with pytest.raises(M.MarketPriceError) as e:
        _fetch(auth_session_local, org, replay)
    assert e.value.kind == "switched_off" and replay.requests == []
    rows = _rows(auth_session_local, org)
    assert _decisions(rows) == ["attempt", "refused"]
    refused = rows[1]
    assert refused.reason == E.REASON_ORG_OFF and refused.switch_key == E.KEY_ORG
    assert refused.attempt_id == rows[0].attempt_id
    assert {r.channel for r in rows} == {"entsoe"}


def test_the_deployment_switch_makes_no_request_and_leaves_a_refused_row(
    auth_session_local, auth_env
):
    org = _org(auth_session_local)
    _set_settings(auth_session_local, market_prices_suspended=True)
    replay = Replay(body=_fixture())
    with pytest.raises(M.MarketPriceError) as e:
        _fetch(auth_session_local, org, replay)
    assert e.value.kind == "switched_off" and replay.requests == []
    refused = _rows(auth_session_local, org)[-1]
    assert (refused.decision, refused.reason, refused.switch_key) == (
        "refused",
        E.REASON_SUSPENDED,
        E.KEY_SUSPENDED,
    )


def test_an_unreadable_org_refuses_and_makes_no_request(auth_session_local, auth_env):
    replay = Replay(body=_fixture())
    with pytest.raises(M.MarketPriceError) as e:
        _fetch(auth_session_local, uuid.uuid4(), replay)
    assert e.value.kind == "switched_off" and replay.requests == []
    assert _rows(auth_session_local)[-1].reason == E.REASON_UNREADABLE


def test_an_unreadable_deployment_switch_refuses_and_leaves_a_refused_row(
    auth_session_local, auth_env
):
    org = _org(auth_session_local)
    calls = {"n": 0}

    class _SettingsBroken:
        """A real session, except the live_fetch_settings read raises; the org
        read still answers (enabled), so only the deployment read can refuse."""

        def __init__(self):
            self._db = auth_session_local()

        def __enter__(self):
            self._db.__enter__()
            return self

        def __exit__(self, *exc):
            return self._db.__exit__(*exc)

        def scalar(self, stmt, *a, **k):
            if "live_fetch_settings" in str(stmt):
                raise RuntimeError("settings table unreadable")
            return self._db.scalar(stmt, *a, **k)

    def sessions():
        calls["n"] += 1
        return (
            _SettingsBroken() if calls["n"] == 2 else auth_session_local()
        )  # 2: the read

    replay = Replay(body=_fixture())
    guard = E.Guard(ledger.Context(org, None), sessions=sessions)
    with pytest.raises(M.MarketPriceError) as e:
        _fetch(None, org, replay, guard=guard)
    assert e.value.kind == "switched_off" and replay.requests == []
    rows = _rows(auth_session_local, org)
    assert _decisions(rows) == ["attempt", "refused"]
    assert rows[1].reason == E.REASON_UNREADABLE


def test_a_failed_attempt_row_refuses_and_makes_no_request(auth_env):
    def broken():
        raise RuntimeError("database down")

    replay = Replay(body=_fixture())
    guard = E.Guard(ledger.Context(None, None), sessions=broken)
    with pytest.raises(M.MarketPriceError) as e:
        _fetch(None, None, replay, guard=guard)
    assert e.value.kind == "audit_failed" and replay.requests == []


def test_no_guard_means_no_request(auth_env):
    replay = Replay(body=_fixture())
    with pytest.raises(M.MarketPriceError):
        M.fetch_day_ahead("DE-LU", 2024, token=TOKEN, transport=replay.transport)
    assert replay.requests == []


# --- each switch stops only its own channel ------------------------------------


def test_the_live_lookup_keys_do_not_stop_the_fetch(auth_session_local, auth_env):
    # live_fetch_enabled defaults off and `suspended` is the live-lookup kill
    # switch: neither is this channel's key.
    org = _org(auth_session_local, live_fetch_enabled=False)
    _set_settings(auth_session_local, suspended=True)
    replay = Replay(body=_fixture())
    series, _notes = _fetch(auth_session_local, org, replay)
    assert len(series) == 8784 and len(replay.requests) == 1


def test_the_entsoe_keys_do_not_move_the_live_lookup_switches(
    auth_session_local, auth_env
):
    org = _org(
        auth_session_local, live_fetch_enabled=True, market_prices_fetch_enabled=False
    )
    _set_settings(auth_session_local, market_prices_suspended=True)
    sw = ledger.read_switches(org, auth_session_local)
    assert (sw.suspended, sw.org_enabled) == (False, True)


def test_the_org_switch_is_on_by_default(auth_session_local, auth_env):
    org = _org(auth_session_local)
    assert E.read_switches(org, auth_session_local) == E.Switches(False, True)


# --- (b) every path after the attempt row writes its closing row ---------------


def test_a_fetch_writes_attempt_then_allowed_with_zone_year_and_bytes(
    auth_session_local, auth_env
):
    org = _org(auth_session_local)
    body = _fixture()
    _fetch(auth_session_local, org, Replay(body=body))
    rows = _rows(auth_session_local, org)
    assert _decisions(rows) == ["attempt", "allowed"]
    assert rows[0].attempt_id == rows[1].attempt_id
    assert rows[1].bytes_read == len(body)
    for r in rows:
        assert r.channel == "entsoe" and r.host == "web-api.tp.entsoe.eu"
        assert r.template_id == E.TEMPLATE_ID
        assert '"zone": "DE-LU"' in r.params_json and '"year": 2024' in r.params_json


@pytest.mark.parametrize(
    "replay, reason",
    [
        (lambda: Replay(status=401), "bad_token"),
        (lambda: Replay(status=500), "unavailable"),
        (lambda: Replay(exc=httpx.ConnectError("refused")), "unavailable"),
        (lambda: Replay(exc=httpx.ReadTimeout("slow")), "unavailable"),
    ],
)
def test_a_refused_or_failed_request_closes_with_a_cut_row(
    auth_session_local, auth_env, replay, reason
):
    org = _org(auth_session_local)
    with pytest.raises(M.MarketPriceError):
        _fetch(auth_session_local, org, replay())
    rows = _rows(auth_session_local, org)
    assert _decisions(rows) == ["attempt", "cut"] and rows[1].reason == reason


def test_a_malformed_body_closes_allowed_and_the_route_says_bad_document(
    auth_session_local, auth_env
):
    import routers.market_prices as R

    org = _org(auth_session_local)
    with pytest.raises(M.MarketPriceError) as e:
        _fetch(auth_session_local, org, Replay(body=b"<not-a-document"))
    assert e.value.kind == "bad_document"
    assert _decisions(_rows(auth_session_local, org)) == ["attempt", "allowed"]
    assert R._refusal(e.value).status_code == 502


@pytest.mark.parametrize("exc", [RuntimeError("boom"), KeyboardInterrupt()])
def test_a_raise_inside_the_download_closes_with_an_aborted_row(
    auth_session_local, auth_env, monkeypatch, exc
):
    org = _org(auth_session_local)

    def boom(*_a, **_k):
        raise exc

    monkeypatch.setattr(M, "_download", boom)
    with pytest.raises(type(exc)):
        _fetch(auth_session_local, org, Replay(body=_fixture()))
    rows = _rows(auth_session_local, org)
    assert _decisions(rows) == ["attempt", "aborted"]
    assert rows[1].reason == type(exc).__name__


def test_a_lost_closing_row_does_not_throw_away_the_fetched_year(
    auth_session_local, auth_env
):
    org = _org(auth_session_local)
    calls = {"n": 0}

    def flaky_sessions():
        calls["n"] += 1
        if calls["n"] > 2:  # attempt row ok, switch read ok, closing row fails
            raise RuntimeError("database down")
        return auth_session_local()

    guard = E.Guard(ledger.Context(org, None), sessions=flaky_sessions)
    series, _ = _fetch(None, org, Replay(body=_fixture()), guard=guard)
    assert len(series) == 8784
    assert _decisions(_rows(auth_session_local, org)) == ["attempt"]


# --- (c) no row holds the token ------------------------------------------------


def test_no_row_holds_the_token_on_any_path(auth_session_local, auth_env, monkeypatch):
    org = _org(auth_session_local)
    _fetch(auth_session_local, org, Replay(body=_fixture()))  # allowed
    for replay in (
        Replay(status=401),
        Replay(exc=httpx.ConnectError(f"boom {TOKEN}")),
    ):
        with pytest.raises(M.MarketPriceError):
            _fetch(auth_session_local, org, replay)  # cut

    def boom(*_a, token, **_k):
        raise RuntimeError(f"failed with {token}")

    monkeypatch.setattr(M, "_download", boom)
    with pytest.raises(RuntimeError):
        _fetch(auth_session_local, org, Replay())  # aborted
    monkeypatch.undo()
    _set_org(auth_session_local, org, market_prices_fetch_enabled=False)
    with pytest.raises(M.MarketPriceError):
        _fetch(auth_session_local, org, Replay())  # refused
    rows = _rows(auth_session_local, org)
    assert {"attempt", "allowed", "cut", "aborted", "refused"} <= set(_decisions(rows))
    columns = [c.name for c in LiveFetchAudit.__table__.columns]
    for r in rows:
        for c in columns:
            assert TOKEN not in str(getattr(r, c)), c
        assert "securityToken" not in (r.url or "")
        assert r.url == "https://web-api.tp.entsoe.eu/api"


# --- (d) both switches are read fresh at the check point -----------------------


def test_the_org_switch_is_read_fresh_between_two_fetches(auth_session_local, auth_env):
    org = _org(auth_session_local)
    guard = _guard(auth_session_local, org)
    replay = Replay(body=_fixture())
    _fetch(auth_session_local, org, replay, guard=guard)
    _set_org(auth_session_local, org, market_prices_fetch_enabled=False)
    with pytest.raises(M.MarketPriceError):
        _fetch(auth_session_local, org, replay, guard=guard)
    assert len(replay.requests) == 1
    _set_org(auth_session_local, org, market_prices_fetch_enabled=True)
    _fetch(auth_session_local, org, replay, guard=guard)
    assert len(replay.requests) == 2


def test_the_deployment_switch_is_read_fresh_between_two_fetches(
    auth_session_local, auth_env
):
    org = _org(auth_session_local)
    guard = _guard(auth_session_local, org)
    replay = Replay(body=_fixture())
    _fetch(auth_session_local, org, replay, guard=guard)
    _set_settings(auth_session_local, market_prices_suspended=True)
    with pytest.raises(M.MarketPriceError):
        _fetch(auth_session_local, org, replay, guard=guard)
    _set_settings(auth_session_local, market_prices_suspended=False)
    _fetch(auth_session_local, org, replay, guard=guard)
    assert len(replay.requests) == 2


def test_the_deployment_switch_is_read_before_the_org_switch(
    auth_session_local, auth_env
):
    org = _org(auth_session_local, market_prices_fetch_enabled=False)
    _set_settings(auth_session_local, market_prices_suspended=True)
    with pytest.raises(M.MarketPriceError):
        _fetch(auth_session_local, org, Replay())
    assert _rows(auth_session_local, org)[-1].reason == E.REASON_SUSPENDED


def test_the_attempt_row_is_written_before_the_request(auth_session_local, auth_env):
    org = _org(auth_session_local)
    seen = {}

    def download():
        seen["rows"] = _decisions(_rows(auth_session_local, org))
        return _fixture()

    _guard(auth_session_local, org).run("DE-LU", 2024, download)
    assert seen["rows"] == ["attempt"]


def test_the_attempt_row_is_written_before_the_switches_are_read(
    auth_session_local, auth_env, monkeypatch
):
    org = _org(auth_session_local)
    seen = {}
    real = E.read_switches

    def spy(org_id, sessions=None):
        seen["rows"] = _decisions(_rows(auth_session_local, org))
        return real(org_id, sessions)

    monkeypatch.setattr(E, "read_switches", spy)
    _fetch(auth_session_local, org, Replay(body=_fixture()))
    assert seen["rows"] == ["attempt"]


# --- the route: a refusal reaches the user and nothing leaves ------------------


def test_the_fetch_route_refuses_when_the_org_switch_is_off(
    _auth_db, seeded_identity, tmp_path, monkeypatch
):
    import routers.market_prices as R
    from db.models import User
    from fastapi import HTTPException
    from services import app_secrets
    from tests.test_market_prices_routes import _project

    _engine, session_local = _auth_db
    app_secrets.set_secret(M.TOKEN_NAME, TOKEN)
    sent = []
    monkeypatch.setattr(M, "_download", lambda *a, **k: sent.append(a) or b"")
    org_id = seeded_identity["org_id"]
    _set_org(session_local, org_id, market_prices_fetch_enabled=False)
    try:
        with session_local() as db, pytest.raises(HTTPException) as e:
            R.post_day_ahead(
                body=R.DayAheadIn(zone="DE-LU", year=2024),
                project=_project(tmp_path, org_id),
                db=db,
                user=db.get(User, seeded_identity["user_id"]),
            )
        assert e.value.status_code == 403
        assert e.value.detail["kind"] == "switched_off" and sent == []
        assert _decisions(_rows(session_local, org_id))[-2:] == ["attempt", "refused"]
    finally:
        _set_org(session_local, org_id, market_prices_fetch_enabled=True)
        app_secrets.clear_secret(M.TOKEN_NAME)


# --- (e) who may toggle the switches -------------------------------------------


@contextlib.contextmanager
def _as(session_local, *, role=None, org=None, super_admin=False):
    user = _create_user(session_local, is_super_admin=super_admin)
    if role is not None:
        org = org or _create_org(session_local)
        _add_membership(session_local, user_id=user.id, org_id=org.id, role=role)
    with TestClient(main.app) as client:
        _login(client, email=user.email)
        client.user_id, client.org = user.id, org
        yield client


def _changed(session_local, org_id=None, key=None):
    return [
        r
        for r in _rows(session_local, org_id)
        if r.decision == "changed" and (key is None or r.switch_key == key)
    ]


@pytest.mark.parametrize("role", ["member", "viewer"])
def test_a_member_or_viewer_cannot_toggle_the_org_switch(
    auth_session_local, auth_env, role
):
    with _as(auth_session_local, role=role) as c:
        r = c.put("/api/market-prices/org-switch", json={"enabled": False})
        assert r.status_code == 403
        with auth_session_local() as db:
            assert db.get(Organization, c.org.id).market_prices_fetch_enabled is True


def test_an_org_admin_toggles_the_org_switch_and_it_is_audited(
    auth_session_local, auth_env
):
    with _as(auth_session_local, role="admin") as c:
        assert (
            c.put("/api/market-prices/org-switch", json={"enabled": False}).status_code
            == 200
        )
        assert E.read_switches(c.org.id, auth_session_local).org_enabled is False
        assert c.put(
            "/api/market-prices/org-switch", json={"enabled": True}
        ).json() == {"ok": True, "audit_failed": False}
        rows = _changed(auth_session_local, c.org.id, E.KEY_ORG)
        assert [r.detail for r in rows] == ["true -> false", "false -> true"]
        assert {r.channel for r in rows} == {"entsoe"}
        assert {r.user_id for r in rows} == {c.user_id}


def test_an_org_admin_of_one_org_leaves_another_org_s_switch_alone(
    auth_session_local, auth_env
):
    other = _org(auth_session_local)
    with _as(auth_session_local, role="admin") as c:
        c.put("/api/market-prices/org-switch", json={"enabled": False})
        assert E.read_switches(c.org.id, auth_session_local).org_enabled is False
        assert E.read_switches(other, auth_session_local).org_enabled is True
    assert _changed(auth_session_local, other) == []


@pytest.mark.parametrize(
    "exc, status",
    [
        (live_admin.NotSaved("x"), 503),  # a switch-off that could not be saved
        (ledger.AuditFailed("x"), 503),  # a switch-on that could not be audited
        (live_admin.NoOrg(), 409),  # the org vanished mid-request
    ],
)
@pytest.mark.parametrize(
    "path, body, setter",
    [
        ("/api/market-prices/org-switch", {"enabled": False}, "set_org_enabled"),
        ("/api/market-prices/suspended", {"suspended": True}, "set_suspended"),
    ],
)
def test_a_switch_write_that_fails_answers_in_words(
    auth_session_local, auth_env, monkeypatch, exc, status, path, body, setter
):
    def boom(*_a, **_k):
        raise exc

    monkeypatch.setattr(E, setter, boom)
    with _as(auth_session_local, role="admin", super_admin=True) as c:
        r = c.put(path, json=body)
        assert r.status_code == status and isinstance(r.json()["detail"], str)


def test_the_org_switch_rejects_a_non_boolean(auth_session_local, auth_env):
    with _as(auth_session_local, role="admin") as c:
        r = c.put("/api/market-prices/org-switch", json={"enabled": "no"})
        assert r.status_code in (400, 422)


def test_an_org_admin_cannot_suspend_for_every_org(auth_session_local, auth_env):
    with _as(auth_session_local, role="admin") as c:
        r = c.put("/api/market-prices/suspended", json={"suspended": True})
        assert r.status_code == 403
        assert E.read_switches(c.org.id, auth_session_local).suspended is False


def test_a_super_admin_suspends_and_resumes_and_it_is_audited(
    auth_session_local, auth_env
):
    with _as(auth_session_local, super_admin=True) as c:
        org = _org(auth_session_local)
        assert (
            c.put("/api/market-prices/suspended", json={"suspended": True}).status_code
            == 200
        )
        assert E.read_switches(org, auth_session_local).suspended is True
        c.put("/api/market-prices/suspended", json={"suspended": False})
        assert E.read_switches(org, auth_session_local).suspended is False
        rows = _changed(auth_session_local, None, E.KEY_SUSPENDED)
        assert [r.detail for r in rows][-2:] == ["false -> true", "true -> false"]
        assert {r.channel for r in rows} == {"entsoe"}
