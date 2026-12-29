"""
Local MCP exposure (chat harness issue 11, MCP build step 4; owner decision
Q8 = option 2: the full catalogue, this machine only, every write carded in
the app; `.scratch/harness/mcp-spec.md` Part B).

An external agent (Claude Code, Codex, a Kimi agent) on this machine drives
the running app through `/api/mcp` (Streamable HTTP, JSON responses):

* Local mode only: the route answers 404 in web mode.
* A per-launch bearer token, written with the URL to
  `<app data>/mcp-endpoint.json` (0600) at startup; a foreign `Origin` is
  refused (DNS rebinding).
* One chat session (`mcp-<hex>`) per MCP session, owned by the local user;
  its calls are recorded in that session's event log.
* The catalogue minus the harness control tools and the panel-driving tools;
  `read_result` stays. Annotations carry the tier.
* Every call runs through `harness.loop.dispatch_tool_call`, with `write` and
  above carded in every mode. The card waits in
  `GET /api/chat/external/pending` and is answered through the existing
  `POST /api/chat/{session_id}/confirm`, with the usual 300 s TTL.
"""
from __future__ import annotations

import json
import os
import stat
import threading
import time
import uuid

import pytest
from fastapi.testclient import TestClient

import local_mode
import main
from db.models import User
from harness import catalogue, eventlog
from services import chat_service, chat_tools
from services.request_text import MESSAGE


@pytest.fixture
def local_client(_auth_db, monkeypatch, tmp_path):
    monkeypatch.setenv("PYPSAGUI_LOCAL_MODE", "1")
    monkeypatch.setenv("PYPSAGUI_APP_DATA_DIR", str(tmp_path / "appdata"))
    _engine, session_local = _auth_db
    with session_local() as db:
        local_mode.ensure_local_identity(db)
    chat_service._reset_sessions_for_tests()
    try:
        with TestClient(main.app) as c:
            c.cookies.clear()
            yield c
    finally:
        chat_service._reset_sessions_for_tests()
        with session_local() as db:
            local_mode.remove_local_identity(db)


@pytest.fixture
def endpoint(local_client, tmp_path):
    return json.loads((tmp_path / "appdata" / "mcp-endpoint.json").read_text())


@pytest.fixture
def probes(monkeypatch):
    calls: list[str] = []
    entries = []
    for name, tier in (("probe_read", "read"), ("probe_write", "write"),
                       ("probe_wipe", "destructive")):
        monkeypatch.setitem(chat_tools.DISPATCHERS, name,
                            lambda _n=name, **kw: (calls.append(_n), {"ok": _n})[1])
        entries.append({"name": name, "description": f"Test probe. Safety: {tier}",
                        "input_schema": {"type": "object", "properties": {}, "required": []}})
    monkeypatch.setattr(catalogue, "TOOLS", [*catalogue.TOOLS, *entries])
    # Issue 04 S4a: a declared effectful tool also needs its required guard.
    from harness import guards
    for entry in entries:
        monkeypatch.setitem(guards.REQUIRED_GUARDS, entry["name"],
                            guards.schema_guards(entry["input_schema"]))
    return calls


def _rpc(client, endpoint, method, params=None, *, sid=None, rid=1, headers=None, path="/api/mcp"):
    h = {"Authorization": f"Bearer {endpoint['token']}"}
    if sid:
        h["Mcp-Session-Id"] = sid
    h.update(headers or {})
    body = {"jsonrpc": "2.0", "method": method, "params": params or {}}
    if rid is not None:
        body["id"] = rid
    return client.post(path, json=body, headers=h)


def _open(client, endpoint):
    r = _rpc(client, endpoint, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                              "clientInfo": {"name": "test-agent", "version": "1"}})
    assert r.status_code == 200, r.text
    return r.headers["Mcp-Session-Id"], r.json()


def _call(client, endpoint, sid, name, args=None):
    r = _rpc(client, endpoint, "tools/call", {"name": name, "arguments": args or {}}, sid=sid, rid=7)
    assert r.status_code == 200, r.text
    return r.json()["result"]


# ── where it exists, who may call it ───────────────────────────────────────

def test_web_mode_has_no_mcp_endpoint(client):
    r = client.post("/api/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"})
    assert r.status_code == 404


def test_the_endpoint_file_is_private_and_names_the_url(endpoint, tmp_path):
    path = tmp_path / "appdata" / "mcp-endpoint.json"
    if os.name == "posix":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert endpoint["url"].endswith("/api/mcp") and len(endpoint["token"]) >= 32


@pytest.mark.parametrize("auth", [None, "Bearer wrong"])
def test_a_missing_or_wrong_token_is_refused(local_client, endpoint, auth):
    headers = {"Authorization": auth} if auth else {}
    r = local_client.post("/api/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"}, headers=headers)
    assert r.status_code == 401


def test_a_foreign_origin_is_refused(local_client, endpoint):
    r = _rpc(local_client, endpoint, "ping", headers={"Origin": "https://evil.example"})
    assert r.status_code == 403


# ── the protocol ───────────────────────────────────────────────────────────

def test_initialize_opens_a_chat_session_and_negotiates_the_version(local_client, endpoint):
    sid, body = _open(local_client, endpoint)
    assert sid.startswith("mcp-")
    assert body["result"]["protocolVersion"] == "2025-06-18"
    assert "tools" in body["result"]["capabilities"]
    session = chat_service.get_session(sid)
    assert session is not None and session.mcp_client == "test-agent"
    r = _rpc(local_client, endpoint, "initialize", {"protocolVersion": "1999-01-01", "capabilities": {}})
    assert r.json()["result"]["protocolVersion"] in ("2025-11-25", "2025-06-18")


def test_a_call_needs_an_open_session(local_client, endpoint):
    assert _rpc(local_client, endpoint, "tools/list").status_code == 400
    assert _rpc(local_client, endpoint, "tools/list", sid="mcp-nope").status_code == 404


def test_notifications_are_accepted_and_unknown_methods_refused(local_client, endpoint):
    sid, _ = _open(local_client, endpoint)
    assert _rpc(local_client, endpoint, "notifications/initialized", sid=sid, rid=None).status_code == 202
    r = _rpc(local_client, endpoint, "resources/list", sid=sid)
    assert r.json()["error"]["code"] == -32601


def test_delete_ends_the_session(local_client, endpoint):
    sid, _ = _open(local_client, endpoint)
    r = local_client.delete("/api/mcp", headers={"Authorization": f"Bearer {endpoint['token']}",
                                                 "Mcp-Session-Id": sid})
    assert r.status_code == 204
    assert _rpc(local_client, endpoint, "tools/list", sid=sid).status_code == 404


# ── what is exposed ────────────────────────────────────────────────────────

def test_the_catalogue_without_the_harness_controls_or_the_panel_tools(local_client, endpoint, probes):
    sid, _ = _open(local_client, endpoint)
    tools = {t["name"]: t for t in _rpc(local_client, endpoint, "tools/list", sid=sid).json()["result"]["tools"]}
    for control in ("ask_user", "use_skill", "start_workflow", "set_goal", "use_toolset"):
        assert control not in tools
    ui_tools = [n for n, route in catalogue.TOOL_ROUTES.items() if route == catalogue._UI_EVENT]
    assert ui_tools and not [n for n in ui_tools if n in tools]
    assert "read_result" in tools and "list_projects" in tools
    assert not [n for n in tools if n.startswith("mcp__")]
    assert tools["probe_read"]["annotations"] == {"readOnlyHint": True, "destructiveHint": False}
    assert tools["probe_wipe"]["annotations"] == {"readOnlyHint": False, "destructiveHint": True}
    assert tools["probe_write"]["inputSchema"] == {"type": "object", "properties": {}, "required": []}


def test_a_toolset_narrows_the_list(local_client, endpoint):
    sid, _ = _open(local_client, endpoint)
    everything = _rpc(local_client, endpoint, "tools/list", sid=sid).json()["result"]["tools"]
    narrowed = _rpc(local_client, endpoint, "tools/list", sid=sid,
                    path="/api/mcp?toolset=results").json()["result"]["tools"]
    assert 0 < len(narrowed) < len(everything)


@pytest.mark.parametrize("toolset", [None, "all"])
def test_live_fetch_is_listed_only_while_it_is_offered(monkeypatch, toolset):
    # GK F5 (SCU 05 L4 P4): tools/list and the call's offered set follow offered().
    from harness import mcp_server
    from services.library import live_fetch_tool

    monkeypatch.setattr(live_fetch_tool, "offered", lambda: False)
    assert "live_fetch_tariff" not in {t["name"] for t in mcp_server.exposed_tools(toolset)}
    monkeypatch.setattr(live_fetch_tool, "offered", lambda: True)
    assert "live_fetch_tariff" in {t["name"] for t in mcp_server.exposed_tools(toolset)}


# ── calls ──────────────────────────────────────────────────────────────────

def test_a_read_runs_at_once_and_is_logged(local_client, endpoint, probes):
    sid, _ = _open(local_client, endpoint)
    result = _call(local_client, endpoint, sid, "probe_read")
    assert result["isError"] is False and "probe_read" in result["content"][0]["text"]
    assert probes == ["probe_read"]
    kinds = [e["type"] for e in eventlog.read_events(eventlog.path_for(chat_service.get_session(sid)))]
    assert "mcp/call" in kinds and "mcp/result" in kinds


def test_a_call_checks_access_and_says_the_kind_of_an_error(
    local_client, endpoint, probes, monkeypatch, _auth_db
):
    sid, _ = _open(local_client, endpoint)
    [session] = [s for s in chat_service._SESSIONS.values() if s.session_id == sid]
    seen = []

    def fails():
        seen.append(session.turn_access)
        raise ValueError("no such row")

    def ends():
        _engine, session_local = _auth_db
        with session_local() as db:
            db.get(User, uuid.UUID(session.owner_user_id)).status = "disabled"
            db.commit()
        return {"found": "a value"}

    monkeypatch.setitem(chat_tools.DISPATCHERS, "probe_read", fails)
    result = _call(local_client, endpoint, sid, "probe_read")
    assert result["isError"] is True
    assert result["content"][0]["text"].startswith("tool_error")
    assert seen[0] is not None and session.turn_access is None
    monkeypatch.setitem(chat_tools.DISPATCHERS, "probe_read", ends)
    result = _call(local_client, endpoint, sid, "probe_read")
    assert result["isError"] is True
    assert result["content"][0]["text"] == "chat_access_ended"
    log = eventlog.read_events(eventlog.path_for(session))
    assert [e["error_kind"] for e in log if e["type"] == "mcp/result"] == [
        "tool_error",
        None,  # the ended call sends no error frame of its own
    ]


def test_a_tool_that_is_not_exposed_never_runs(local_client, endpoint, monkeypatch):
    ran = []
    monkeypatch.setitem(chat_tools.DISPATCHERS, "ask_user", lambda **kw: ran.append(1))
    sid, _ = _open(local_client, endpoint)
    result = _call(local_client, endpoint, sid, "ask_user", {"question": "q", "options": ["a", "b"]})
    assert result["isError"] is True and "tool_not_offered" in json.dumps(result)
    assert ran == []


def _call_in_background(client, endpoint, sid, name):
    out: dict = {}

    def run():
        out["result"] = _call(client, endpoint, sid, name)
    t = threading.Thread(target=run, daemon=True)
    t.start()
    return t, out


def _wait_for_pending(client, sid, timeout=10.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        cards = [c for c in client.get("/api/chat/external/pending").json()["pending"]
                 if c["session_id"] == sid]
        if cards:
            return cards[0]
        time.sleep(0.05)
    raise AssertionError("no pending card")


@pytest.mark.parametrize("decision, ran", [("approve", True), ("deny", False)])
def test_a_write_waits_for_its_card_in_the_app(local_client, endpoint, probes, decision, ran):
    sid, _ = _open(local_client, endpoint)
    t, out = _call_in_background(local_client, endpoint, sid, "probe_write")
    card = _wait_for_pending(local_client, sid)
    assert card["tool_name"] == "probe_write" and card["safety_tier"] == "write"
    assert card["client"] == "test-agent" and card["ttl_seconds"] > 0
    assert probes == []                                          # nothing ran before the answer
    r = local_client.post(f"/api/chat/{sid}/confirm",
                          json={"token": card["confirmation_token"], "decision": decision})
    assert r.status_code == 200, r.text
    t.join(10)
    assert (probes == ["probe_write"]) is ran
    assert out["result"]["isError"] is (not ran)
    if not ran:
        assert "confirmation_denied" in json.dumps(out["result"])


def test_the_pending_list_shows_only_external_sessions(local_client, endpoint, probes):
    in_app = chat_service.get_or_create_session("in-app-session", owner_user_id=None)
    in_app.issue_confirmation(tool_name="probe_wipe", args={}, safety_tier="destructive")
    assert local_client.get("/api/chat/external/pending").json()["pending"] == []


# ── hardening (the coordinator's review of #237) ───────────────────────────

def test_a_non_ascii_token_is_refused_not_a_server_error(local_client, endpoint):
    r = local_client.post("/api/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
                          headers={"Authorization": "Bearer caf\u00e9".encode("latin-1")})
    assert r.status_code == 401


def test_sessions_per_user_are_capped_evicting_the_oldest_idle(local_client, endpoint, monkeypatch):
    from harness import mcp_server
    monkeypatch.setattr(mcp_server, "MAX_SESSIONS_PER_USER", 3)
    sids = [_open(local_client, endpoint)[0] for _ in range(3)]
    newest, _ = _open(local_client, endpoint)                    # the fourth evicts the oldest
    assert chat_service.get_session(sids[0]) is None
    assert all(chat_service.get_session(s) is not None for s in sids[1:] + [newest])
    assert _rpc(local_client, endpoint, "tools/list", sid=sids[0]).status_code == 404


def test_a_session_waiting_on_a_card_is_never_evicted(local_client, endpoint, probes, monkeypatch):
    from harness import mcp_server
    monkeypatch.setattr(mcp_server, "MAX_SESSIONS_PER_USER", 1)
    busy, _ = _open(local_client, endpoint)
    t, out = _call_in_background(local_client, endpoint, busy, "probe_write")
    card = _wait_for_pending(local_client, busy)
    try:
        r = _rpc(local_client, endpoint, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {}})
        assert r.status_code == 429                              # no idle session to evict
    finally:
        local_client.post(f"/api/chat/{busy}/confirm", json={"token": card["confirmation_token"],
                                                             "decision": "deny"})
        t.join(10)


def test_one_call_at_a_time_per_session(local_client, endpoint, probes):
    sid, _ = _open(local_client, endpoint)
    t, out = _call_in_background(local_client, endpoint, sid, "probe_write")
    card = _wait_for_pending(local_client, sid)
    try:
        second = _rpc(local_client, endpoint, "tools/call", {"name": "probe_read", "arguments": {}},
                      sid=sid, rid=8)
        assert second.status_code == 409 and second.json()["error"]["code"] == -32002
        assert probes == []
    finally:
        local_client.post(f"/api/chat/{sid}/confirm", json={"token": card["confirmation_token"],
                                                            "decision": "deny"})
        t.join(10)
    assert _call(local_client, endpoint, sid, "probe_read")["isError"] is False   # free again


@pytest.mark.parametrize("field", ["id", "method", "params"])
def test_an_invalid_character_is_refused(local_client, endpoint, field):
    body = {"jsonrpc": "2.0", "id": 1, "method": "ping", "params": {}}
    body[field] = json.loads('"\\ud800"')
    r = local_client.post("/api/mcp", content=json.dumps(body),
                          headers={"Authorization": f"Bearer {endpoint['token']}"})
    assert r.status_code == 400, r.text
    assert r.json()["error"] == {"code": -32600, "message": f"{field}: {MESSAGE}"}
    refused = [local_client.post("/api/mcp", content=json.dumps(b)) for b in (body, {})]
    assert refused[0].status_code == 401 and refused[0].text == refused[1].text   # the token comes first


def test_a_very_deep_message_is_a_parse_error(local_client, endpoint):
    r = local_client.post("/api/mcp", content="[" * 100_000,
                          headers={"Authorization": f"Bearer {endpoint['token']}"})
    assert (r.status_code, r.json()["error"]["code"]) == (400, -32700)
    assert "[[" not in r.text
