"""LG-21 PR-1: open-web research's host list, switches and audit rows.

GK B R3-R8 (the issue file's ## Comments). The switches and rows run on a
SQLite database built by the real migration chain; Postgres is the named
SCU 05 CI gap.
"""

from __future__ import annotations

import copy
import json
import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import sessionmaker

from db.models import LiveFetchAudit
from harness.protocol import LLMEvent, LLMRequest, ProviderError
from harness.providers import research as capability
from harness.providers import research_egress as egress
from harness.send_reservation import SendRefused
from services.library import live_fetch_ledger as ledger

KEY = "k" * 40
ENV = {ledger.AUDIT_KEY_ENV: KEY, "SECRET_KEY": "s" * 40}
LISTED = "www.iea.org"
PAGE_TEXT = "The levelised cost is 42 EUR/MWh. SECRET-PAGE-TEXT"


# ── fixtures ────────────────────────────────────────────────────────────────


@pytest.fixture(scope="module")
def mdb(tmp_path_factory):
    import local_bootstrap
    from alembic import command

    path = tmp_path_factory.mktemp("research-egress") / "m.db"
    url = f"sqlite+pysqlite:///{path.as_posix()}"
    command.upgrade(local_bootstrap._alembic_config(url), "head")
    engine = create_engine(url)
    yield sessionmaker(bind=engine)
    engine.dispose()


def _org(mdb, *, research=False) -> uuid.UUID:
    org = uuid.uuid4()
    with mdb() as db:
        db.execute(
            text(
                "INSERT INTO organizations (id, name, created_at, research_fetch_enabled)"
                " VALUES (:id, :name, :now, :on)"
            ),
            {
                "id": org.hex,
                "name": f"o-{org}",
                "now": datetime.now(UTC).isoformat(sep=" "),
                "on": research,
            },
        )
        db.commit()
    return org


def _project(mdb, org) -> uuid.UUID:
    pid = uuid.uuid4()
    with mdb() as db:
        db.execute(
            text(
                "INSERT INTO projects (id, org_id, name, created_by, storage_path,"
                " created_at, updated_at) VALUES (:id, :org, :name, :by, '/x', :now, :now)"
            ),
            {
                "id": pid.hex,
                "org": org.hex,
                "name": f"p-{pid}",
                "by": uuid.uuid4().hex,
                "now": datetime.now(UTC).isoformat(sep=" "),
            },
        )
        db.commit()
    return pid


def _set(mdb, sql, **params):
    with mdb() as db:
        db.execute(text(sql), params)
        db.commit()


def _suspend(mdb, value):
    with mdb() as db:
        db.execute(text("DELETE FROM live_fetch_settings"))
        db.execute(
            text(
                "INSERT INTO live_fetch_settings (id, suspended, research_suspended,"
                " updated_at) VALUES (1, 0, :v, :now)"
            ),
            {"v": value, "now": datetime.now(UTC).isoformat(sep=" ")},
        )
        db.commit()


@pytest.fixture
def unsuspended(mdb):
    _suspend(mdb, False)
    yield
    _suspend(mdb, False)


def _rows(mdb, org):
    with mdb() as db:
        return list(
            db.scalars(
                select(LiveFetchAudit)
                .where(LiveFetchAudit.org_id == org)
                .order_by(LiveFetchAudit.created_at)
            )
        )


def _hosts():
    return egress.load_hosts()


def _gate(mdb, org, *, env=ENV, cap=2.0):
    task = {"project_id": str(_project(mdb, org)), "owner_id": str(uuid.uuid4())}
    return egress.gate_for(
        task, session_id="run:t", turn_id="rt_1", cap_eur=cap, env=env, sessions=mdb
    )


def fetch_block(url, text_=PAGE_TEXT):
    return {
        "type": "web_fetch_tool_result",
        "tool_use_id": "srv_1",
        "content": {
            "type": "web_fetch_result",
            "url": url,
            "retrieved_at": "2026-12-21T00:00:00Z",
            "content": {
                "type": "document",
                "title": "t",
                "source": {"type": "text", "media_type": "text/plain", "data": text_},
            },
        },
    }


def search_block(*urls):
    return {
        "type": "web_search_tool_result",
        "tool_use_id": "srv_2",
        "content": [
            {"type": "web_search_result", "url": u, "title": "r"} for u in urls
        ],
    }


class Inner:
    name = "inner"

    def __init__(self, blocks=None, raises=None, log=None):
        self.requests = []
        self._blocks = (
            blocks if blocks is not None else [fetch_block(f"https://{LISTED}/a")]
        )
        self._raises = raises
        self._log = log

    def stream(self, request):
        if self._log is not None:
            self._log.append("request")
        self.requests.append(copy.deepcopy(request))
        if self._raises is not None:
            raise self._raises
        yield LLMEvent(type="message_done", blocks=list(self._blocks), usage={})


def _request(**over):
    args = {
        "model": "claude-opus-5-5",
        "max_tokens": 100,
        "system_blocks": [],
        "tools": [],
        "tools_stable": True,
        "messages": [{"role": "user", "content": "hi"}],
        "history_stable_anchor": None,
        **over,
    }
    return LLMRequest(**args)


class FlipGate:
    """Returns each key in turn (None passes); records nothing."""

    def __init__(self, *keys, audit=None):
        self._keys = list(keys)
        self.audit = audit

    def check(self):
        return self._keys.pop(0)


class LogAudit:
    def __init__(self, log, fail_attempt=False):
        self.log = log
        self.fail_attempt = fail_attempt

    def attempt(self):
        if self.fail_attempt:
            raise ledger.AuditFailed("x")
        self.log.append("attempt")

    def outcome(self, decision, **fields):
        self.log.append(("outcome", decision, fields))

    def refused(self, key):
        self.log.append(("refused", key))


# ── the host list (R4) ──────────────────────────────────────────────────────


def test_the_shipped_list_loads_and_every_entry_is_canonical():
    hosts = _hosts()
    assert hosts.version and len(hosts.hosts) >= 5
    from services.library.live_fetch_policy import canonical_host

    assert all(canonical_host(h) == h for h in hosts.hosts)


@pytest.mark.parametrize(
    "entry",
    [
        "*.iea.org",
        "WWW.IEA.ORG",
        "www.iea.org.",
        "10.0.0.1",
        "www.iea.org:443",
        "www.iea.org/path",
        "user@www.iea.org",
        "",
        "iea org",
        7,
    ],
)
def test_a_list_with_a_bad_entry_refuses(tmp_path, entry):
    path = tmp_path / "h.json"
    path.write_text(json.dumps({"version": "v", "hosts": ["www.irena.org", entry]}))
    with pytest.raises(egress.HostsRefused):
        egress.load_hosts(path)


@pytest.mark.parametrize(
    "raw",
    [
        "{",
        "[]",
        '{"hosts": ["a.org"]}',
        '{"version": "v", "hosts": []}',
        '{"version": "", "hosts": ["a.org"]}',
    ],
)
def test_a_malformed_or_empty_list_refuses(tmp_path, raw):
    path = tmp_path / "h.json"
    path.write_text(raw)
    with pytest.raises(egress.HostsRefused):
        egress.load_hosts(path)


def test_a_missing_list_refuses(tmp_path):
    with pytest.raises(egress.HostsRefused):
        egress.load_hosts(tmp_path / "none.json")


def test_both_server_tools_carry_exactly_the_list():
    hosts = _hosts()
    tools = capability.server_tools("claude-opus-5-5", capability.SPEC, hosts)
    assert [t["name"] for t in tools] == ["web_search", "web_fetch"]
    for tool in tools:
        assert tool["allowed_domains"] == sorted(hosts.hosts)
        assert "blocked_domains" not in tool


def test_no_server_tools_without_a_list():
    for hosts in (None, egress.Hosts("v", frozenset())):
        with pytest.raises(ValueError):
            capability.server_tools("claude-opus-5-5", capability.SPEC, hosts)


def test_every_research_request_body_names_only_listed_domains():
    """R4 / acceptance 1: the body the wire sends carries the list on both tools."""
    from harness.providers import anthropic as anthropic_wire
    from tests.test_harness_research import _Client

    client = _Client()
    hosts = _hosts()
    provider = capability.ResearchProvider(
        anthropic_wire.AnthropicProvider(client),
        capability.SPEC,
        hosts=hosts,
        gate=FlipGate(None, None, audit=LogAudit([])),
    )
    list(provider.stream(_request()))
    list(provider.stream(_request()))
    assert len(client.sent) == 2
    for body in client.sent:
        server = [
            t for t in body["tools"] if t.get("name") in ("web_search", "web_fetch")
        ]
        assert len(server) == 2
        assert all(t["allowed_domains"] == sorted(hosts.hosts) for t in server)


@pytest.mark.parametrize(
    "url, host",
    [
        ("https://www.iea.org/x?q=1", "www.iea.org"),
        ("HTTPS://WWW.IEA.ORG./x", "www.iea.org"),
        ("http://www.iea.org", "www.iea.org"),
        ("ftp://www.iea.org/x", None),
        ("https://10.0.0.1/x", None),
        ("not a url", None),
        (None, None),
        ("https:///nohost", None),
    ],
)
def test_host_of(url, host):
    assert egress.host_of(url) == host


def test_the_filter_keeps_listed_hosts_and_drops_subdomains_and_others():
    hosts = _hosts()
    blocks = [
        {"type": "text", "text": "x"},
        fetch_block(f"https://{LISTED}/a"),
        fetch_block("https://data.www.iea.org/b"),  # a subdomain of a listed host
        fetch_block("https://evil.example/c"),
        fetch_block("garbage"),
        search_block(
            f"https://{LISTED}/s", "https://sub.www.iea.org/s", "https://x.example/s"
        ),
    ]
    kept, seen, dropped = capability.on_list(blocks, hosts)
    assert seen == {LISTED}
    assert dropped == {
        "data.www.iea.org",
        "evil.example",
        "sub.www.iea.org",
        "x.example",
        "(unreadable)",
    }
    assert [b["type"] for b in kept] == [
        "text",
        "web_fetch_tool_result",
        "web_search_tool_result",
    ]
    assert [i["url"] for i in kept[2]["content"]] == [f"https://{LISTED}/s"]
    assert [s.url for s in capability.fetched_sources(kept)] == [f"https://{LISTED}/a"]


def test_an_off_list_page_never_becomes_a_source_or_reaches_a_later_send():
    """R4: the final URL decides; dropped pages are not kept, not fenced, and
    their search results never come back in the next request."""
    log = []
    inner = Inner(
        blocks=[
            fetch_block(f"https://{LISTED}/ok", "LISTED-PAGE"),
            fetch_block("https://sub.www.iea.org/x", "OFF-LIST-PAGE"),
            search_block("https://evil.example/s"),
        ]
    )
    provider = capability.ResearchProvider(
        inner,
        capability.SPEC,
        hosts=_hosts(),
        gate=FlipGate(None, None, audit=LogAudit(log)),
    )
    events = list(provider.stream(_request()))
    assert [f.url for f in provider.fetched] == [f"https://{LISTED}/ok"]
    done = events[-1]
    assert "OFF-LIST-PAGE" not in json.dumps(done.blocks)
    assert "evil.example" not in json.dumps(done.blocks)
    # The next send follows a client tool result and carries the raw blocks.
    raw = [
        {"type": "server_tool_use", "id": "srv_1", "name": "web_fetch", "input": {}},
        fetch_block("https://sub.www.iea.org/x", "OFF-LIST-PAGE"),
        search_block("https://evil.example/s", f"https://{LISTED}/s"),
        {"type": "tool_use", "id": "c1", "name": "record_source", "input": {}},
    ]
    later = _request(
        messages=[
            {"role": "user", "content": "hi"},
            {"role": "assistant", "content": raw},
            {
                "role": "user",
                "content": [
                    {"type": "tool_result", "tool_use_id": "c1", "content": "ok"}
                ],
            },
        ]
    )
    list(provider.stream(later))
    sent = json.dumps(inner.requests[-1].messages)
    assert "OFF-LIST-PAGE" not in sent and "evil.example" not in sent
    assert "LISTED-PAGE" in sent and f"https://{LISTED}/s" in sent
    outcome = [e for e in log if isinstance(e, tuple) and e[0] == "outcome"][0]
    assert outcome[2]["off_list"] == {"sub.www.iea.org", "evil.example"}
    assert outcome[2]["hosts"] == {LISTED}
    assert (outcome[2]["fetch_count"], outcome[2]["search_count"]) == (2, 1)


# ── the switches at each send (R5) ──────────────────────────────────────────


def test_refusal_order_and_each_key(mdb, unsuspended):
    on, off = _org(mdb, research=True), _org(mdb, research=False)
    assert egress.refusal(on, ENV, mdb) is None
    assert egress.refusal(off, ENV, mdb) == egress.ORG_DISABLED
    assert egress.refusal(None, ENV, mdb) == egress.ORG_UNRESOLVED
    assert egress.refusal(uuid.uuid4(), ENV, mdb) == egress.ORG_UNRESOLVED
    env_off = {**ENV, egress.OFF_ENV: "1"}
    assert egress.refusal(on, env_off, mdb) == egress.DEPLOYMENT_OFF
    _suspend(mdb, True)
    assert egress.refusal(on, ENV, mdb) == egress.DEPLOYMENT_SUSPENDED
    # Both orders: env before suspend, suspend before org.
    assert egress.refusal(on, env_off, mdb) == egress.DEPLOYMENT_OFF
    assert egress.refusal(off, ENV, mdb) == egress.DEPLOYMENT_SUSPENDED
    assert egress.refusal(None, ENV, mdb) == egress.DEPLOYMENT_SUSPENDED


@pytest.mark.parametrize("value", ["0", "", "no", "off", "false"])
def test_the_env_switch_is_off_only_when_set(mdb, unsuspended, value):
    on = _org(mdb, research=True)
    assert egress.refusal(on, {**ENV, egress.OFF_ENV: value}, mdb) is None


def test_no_settings_row_reads_not_suspended(mdb):
    _set(mdb, "DELETE FROM live_fetch_settings")
    assert egress.refusal(_org(mdb, research=True), ENV, mdb) is None


def test_an_unreadable_switch_refuses():
    def broken():
        raise RuntimeError("db down")

    assert egress.refusal(uuid.uuid4(), ENV, broken) == egress.SWITCH_UNREADABLE


def test_org_of_reads_the_project(mdb):
    org = _org(mdb)
    assert egress.org_of(str(_project(mdb, org)), mdb) == org
    assert egress.org_of(str(uuid.uuid4()), mdb) is None
    assert egress.org_of("not-a-uuid", mdb) is None
    assert egress.org_of(None, mdb) is None


def test_a_refused_send_makes_no_request(mdb, unsuspended):
    org = _org(mdb, research=False)
    gate, hosts = _gate(mdb, org)
    inner = Inner()
    provider = capability.ResearchProvider(
        inner, capability.SPEC, hosts=hosts, gate=gate
    )
    with pytest.raises(SendRefused) as exc:
        list(provider.stream(_request()))
    assert exc.value.reason == egress.REFUSED
    assert (provider.refused, provider.switch_key) == (
        egress.REFUSED,
        egress.ORG_DISABLED,
    )
    assert inner.requests == []
    rows = _rows(mdb, org)
    assert [(r.decision, r.reason, r.switch_key) for r in rows] == [
        ("refused", egress.REFUSED, egress.ORG_DISABLED)
    ]


def test_a_switch_flipped_between_two_sends_stops_the_second(mdb, unsuspended):
    org = _org(mdb, research=True)
    gate, hosts = _gate(mdb, org)
    inner = Inner()
    provider = capability.ResearchProvider(
        inner, capability.SPEC, hosts=hosts, gate=gate
    )
    list(provider.stream(_request()))
    assert len(inner.requests) == 1
    _set(
        mdb,
        "UPDATE organizations SET research_fetch_enabled = 0 WHERE id = :id",
        id=org.hex,
    )
    with pytest.raises(SendRefused):
        list(provider.stream(_request()))
    assert len(inner.requests) == 1
    assert provider.switch_key == egress.ORG_DISABLED
    _set(
        mdb,
        "UPDATE organizations SET research_fetch_enabled = 1 WHERE id = :id",
        id=org.hex,
    )
    _suspend(mdb, True)
    with pytest.raises(SendRefused):
        list(provider.stream(_request()))
    assert (
        len(inner.requests) == 1 and provider.switch_key == egress.DEPLOYMENT_SUSPENDED
    )
    decisions = [(r.decision, r.switch_key) for r in _rows(mdb, org)]
    assert decisions == [
        ("attempt", None),
        ("allowed", None),
        ("refused", egress.ORG_DISABLED),
        ("refused", egress.DEPLOYMENT_SUSPENDED),
    ]


@pytest.mark.parametrize(
    "hosts, gate, key",
    [
        (None, "gate", egress.NO_HOSTS),
        ("empty", "gate", egress.NO_HOSTS),
        ("hosts", None, egress.AUDIT_UNAVAILABLE),
    ],
)
def test_a_provider_without_hosts_or_gate_refuses(hosts, gate, key):
    inner = Inner()
    provider = capability.ResearchProvider(
        inner,
        capability.SPEC,
        hosts={"hosts": _hosts(), "empty": egress.Hosts("v", frozenset()), None: None}[
            hosts
        ],
        gate=FlipGate(None, audit=LogAudit([])) if gate else None,
    )
    with pytest.raises(SendRefused):
        list(provider.stream(_request()))
    assert inner.requests == [] and provider.switch_key == key


def test_gate_for_refuses_without_an_audit_key(mdb, unsuspended):
    org = _org(mdb, research=True)
    gate, _ = _gate(mdb, org, env={"SECRET_KEY": "s" * 40})
    assert gate.audit is None and gate.check() == egress.AUDIT_UNAVAILABLE


def test_gate_for_refuses_without_a_host_list_and_audits_it(mdb, unsuspended, tmp_path):
    org = _org(mdb, research=True)
    task = {"project_id": str(_project(mdb, org)), "owner_id": str(uuid.uuid4())}
    gate, hosts = egress.gate_for(
        task,
        session_id="s",
        turn_id="t",
        cap_eur=2.0,
        env=ENV,
        sessions=mdb,
        hosts_path=tmp_path / "none.json",
    )
    assert hosts is None and gate.check() == egress.NO_HOSTS
    assert [(r.decision, r.switch_key) for r in _rows(mdb, org)] == [
        ("refused", egress.NO_HOSTS)
    ]


# ── the audit (R3, R6) ──────────────────────────────────────────────────────


def test_the_attempt_row_is_written_before_the_request():
    log = []
    inner = Inner(log=log)
    provider = capability.ResearchProvider(
        inner, capability.SPEC, hosts=_hosts(), gate=FlipGate(None, audit=LogAudit(log))
    )
    list(provider.stream(_request()))
    assert (
        log[0] == "attempt"
        and log[1] == "request"
        and log[2][:2] == ("outcome", "allowed")
    )


def test_a_failed_attempt_row_refuses_the_send():
    log = []
    inner = Inner(log=log)
    provider = capability.ResearchProvider(
        inner,
        capability.SPEC,
        hosts=_hosts(),
        gate=FlipGate(None, audit=LogAudit(log, fail_attempt=True)),
    )
    with pytest.raises(SendRefused):
        list(provider.stream(_request()))
    assert inner.requests == [] and log == []
    assert provider.switch_key == egress.AUDIT_UNAVAILABLE


@pytest.mark.parametrize(
    "exc, decision, reason",
    [
        (
            SendRefused(capability.RESEARCH_BUDGET, "cap"),
            "refused",
            capability.RESEARCH_BUDGET,
        ),
        (ProviderError("overloaded", "x"), "aborted", "provider_error"),
        (RuntimeError("boom"), "aborted", "RuntimeError"),
    ],
)
def test_every_path_after_the_attempt_writes_an_outcome(exc, decision, reason):
    log = []
    provider = capability.ResearchProvider(
        Inner(raises=exc),
        capability.SPEC,
        hosts=_hosts(),
        gate=FlipGate(None, audit=LogAudit(log)),
    )
    with pytest.raises(type(exc)):
        list(provider.stream(_request()))
    assert log[0] == "attempt"
    assert log[-1][:2] == ("outcome", decision)
    assert log[-1][2]["reason"] == reason
    assert provider.cap_reached is (reason == capability.RESEARCH_BUDGET)


def test_a_consumer_that_stops_early_writes_a_cut_outcome():
    log = []
    provider = capability.ResearchProvider(
        Inner(),
        capability.SPEC,
        hosts=_hosts(),
        gate=FlipGate(None, audit=LogAudit(log)),
    )
    stream = provider.stream(_request())
    next(stream)
    stream.close()
    assert log[-1][:2] == ("outcome", "cut")


def test_attempt_and_outcome_rows_share_attempt_id_and_channel(mdb, unsuspended):
    org = _org(mdb, research=True)
    gate, hosts = _gate(mdb, org, cap=2.0)
    provider = capability.ResearchProvider(
        Inner(), capability.SPEC, hosts=hosts, gate=gate
    )
    list(provider.stream(_request()))
    attempt, outcome = _rows(mdb, org)
    assert (attempt.decision, outcome.decision) == ("attempt", "allowed")
    assert attempt.attempt_id == outcome.attempt_id
    for row in (attempt, outcome):
        assert row.channel == egress.CHANNEL == "research"
        assert row.template_id == egress.VENDOR
        assert row.egress_mode == "vendor"
        assert row.allowlist_version == hosts.version
        assert row.org_id == org and row.turn_id == "rt_1"
    params = json.loads(outcome.params_json)
    assert params == {
        "cap_eur": 2.0,
        "hosts": [LISTED],
        "host_total": 1,
        "off_list_hosts": [],
        "off_list_total": 0,
        "fetch_count": 1,
        "search_count": 0,
    }


def test_fifty_long_hosts_fit_the_row_with_true_totals(mdb, unsuspended):
    """R3: capped lists, true totals, never the ledger's truncated fallback."""
    org = _org(mdb, research=True)
    gate, _ = _gate(mdb, org)

    def long(i):
        return (f"h{i:02d}-" + "a" * 60 + "." + "b" * 60 + "." + "c" * 60 + ".example")[
            :253
        ]

    gate.audit.attempt()
    gate.audit.outcome(
        "allowed",
        hosts={long(i) for i in range(50)},
        off_list={"x" + long(i) for i in range(50)},
        fetch_count=7,
        search_count=9,
    )
    row = _rows(mdb, org)[-1]
    assert len(row.params_json) <= 2000
    params = json.loads(row.params_json)
    assert "truncated" not in params
    assert (params["host_total"], params["off_list_total"]) == (50, 50)
    assert len(params["hosts"]) == egress.LIST_CAP
    assert all(
        len(h) <= egress.HOST_CHARS for h in params["hosts"] + params["off_list_hosts"]
    )
    assert (params["fetch_count"], params["search_count"]) == (7, 9)


def test_no_row_holds_a_url_query_page_text_or_key(mdb, unsuspended):
    """R6, over every column of every research row."""
    org = _org(mdb, research=True)
    gate, hosts = _gate(mdb, org)
    inner = Inner(
        blocks=[
            fetch_block(f"https://{LISTED}/path?token=QUERYSECRET", PAGE_TEXT),
            fetch_block("https://evil.example/p?x=QUERYSECRET2", PAGE_TEXT),
        ]
    )
    provider = capability.ResearchProvider(
        inner, capability.SPEC, hosts=hosts, gate=gate
    )
    list(provider.stream(_request()))
    _set(
        mdb,
        "UPDATE organizations SET research_fetch_enabled = 0 WHERE id = :id",
        id=org.hex,
    )
    with pytest.raises(SendRefused):
        list(provider.stream(_request()))
    rows = _rows(mdb, org)
    assert len(rows) == 3
    for row in rows:
        for column in LiveFetchAudit.__table__.columns:
            value = str(getattr(row, column.key) or "")
            for secret in (
                "https://",
                "http://",
                "QUERYSECRET",
                "SECRET-PAGE-TEXT",
                "/path",
                KEY,
            ):
                assert secret not in value, (column.key, secret)


# ── the research turn (R5, R7) ──────────────────────────────────────────────

from tests.test_assistant_tasks_study_brief import baseline, helpers_state, session  # noqa: E402,F401
from tests.test_harness_envelope import BLOCK  # noqa: E402
from tests.test_harness_envelope import granted, profile  # noqa: E402,F401
from tests.test_harness_research import _turn  # noqa: E402
from tests.test_harness_run_skeleton import site, start  # noqa: E402,F401
from tests.test_harness_runner import detached, task_path  # noqa: E402,F401


@pytest.fixture
def research_run(granted, profile, mdb, monkeypatch, unsuspended):  # noqa: F811
    """A granted run whose research envelope is on, with its gate on `mdb`."""
    profile({**BLOCK, "research": {"allowed": True, "cost_cap_eur": 2.0}})
    task, path, _ = granted(
        envelope={**BLOCK, "research": {"allowed": True, "cost_cap_eur": 2.0}}
    )
    real = egress.gate_for

    def bind(org):
        project = _project(mdb, org)
        monkeypatch.setattr(
            egress,
            "gate_for",
            lambda t, **kw: real(
                {**t, "project_id": str(project)}, **{**kw, "env": ENV, "sessions": mdb}
            ),
        )

    return task, path, bind


def test_an_org_with_research_off_never_sends_and_the_run_goes_on(research_run, mdb):
    """R7: the eh_site-style grant alone no longer turns research on."""
    task, path, bind = research_run
    org = _org(mdb, research=False)
    bind(org)
    inner = Inner()
    out = _turn(path, task, base_provider=inner)
    assert out == {"status": "switched_off", "rows": [], "waiting": None}
    assert inner.requests == []
    step = json.loads(path.read_text())["run"]["research"]["steps"][-1]
    assert step == {
        "stage": "inputs",
        "status": "switched_off",
        "gaps": ["import_tariff"],
        "kind": "research_switched_off",
        "switch_key": "org_disabled",
    }
    assert [(r.decision, r.switch_key) for r in _rows(mdb, org)] == [
        ("refused", "org_disabled")
    ]


def test_an_org_with_research_on_sends_with_attempt_and_outcome_rows(research_run, mdb):
    task, path, bind = research_run
    org = _org(mdb, research=True)
    bind(org)
    inner = Inner()
    out = _turn(path, task, base_provider=inner)
    assert out["status"] != "switched_off" and inner.requests
    decisions = [r.decision for r in _rows(mdb, org)]
    assert decisions[0] == "attempt" and decisions.count("attempt") == len(
        inner.requests
    )
    assert all(r.channel == "research" for r in _rows(mdb, org))


def test_a_mid_turn_flip_notes_the_switch_key(research_run, mdb, monkeypatch):
    task, path, bind = research_run
    org = _org(mdb, research=True)
    bind(org)

    class FlipInner(Inner):
        def stream(self, request):
            yield from super().stream(request)
            _set(
                mdb,
                "UPDATE organizations SET research_fetch_enabled = 0 WHERE id = :id",
                id=org.hex,
            )

    inner = FlipInner(
        blocks=[{"type": "tool_use", "id": "c1", "name": "get_component", "input": {}}]
    )
    out = _turn(path, task, base_provider=inner)
    assert len(inner.requests) == 1  # the flip stopped the second send
    assert out["status"] == "switched_off"
    step = json.loads(path.read_text())["run"]["research"]["steps"][-1]
    assert (step["status"], step["kind"], step["switch_key"]) == (
        "switched_off",
        "research_switched_off",
        "org_disabled",
    )
    assert [r.decision for r in _rows(mdb, org)] == ["attempt", "allowed", "refused"]
