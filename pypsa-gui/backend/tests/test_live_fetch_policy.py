"""SCU 05 L4 fetch core: the pure rules (security plan §2–§4) and the ledger (§3, §8, GK B (104) B4/B5).

The §11 matrix runs end to end in `test_live_fetch.py`; this file pins the
pieces it cannot reach: the shipped list, the allowlist loader's own checks,
the process facts, the audit key and the append-only ledger.
"""

from __future__ import annotations

import ast
import inspect
import json
import uuid

import pytest

from db.models import LiveFetchOrgHost
from services.library import live_fetch_ledger as ledger
from services.library import live_fetch_policy as policy
from tests._live_fetch_fixture import AUDIT_KEY, PDF, fetcher, live, net, pki, response, rows, server  # noqa: F401

KEY = AUDIT_KEY.encode()


def test_shipped_allowlist_holds_only_fixture_test_hosts():
    allow = policy.load_allowlist()
    assert allow.version and allow.hosts
    assert all(h.host.endswith(".test") for h in allow.hosts.values())


def _write(tmp_path, **entry):
    base = {"id": "a", "host": "a.example.test", "country": "DE", "operator": "A", "prefixes": ["/d/"],
            "templates": {}}
    path = tmp_path / "hosts.json"
    path.write_text(json.dumps({"version": "1", "hosts": [{**base, **entry}]}))
    return path


@pytest.mark.parametrize("entry", [
    {"host": "A.example.test"}, {"host": "a.example.test."}, {"host": "10.0.0.1"}, {"prefixes": []},
    {"prefixes": ["d/"]}, {"prefixes": ["/d"]},
    {"templates": {"t": {"path": "/d/{x}", "params": {"x": {"type": "text"}}}}},
    {"templates": {"t": {"path": "/d/{x}", "params": {}}}},
    {"templates": {"t": {"path": "/d/{x}", "params": {"x": {"type": "regex"}}}}},
    {"templates": {"t": {"path": "/e/{x}", "params": {"x": {"type": "int"}}}}},
], ids=["upper", "trailing-dot", "ip", "no-prefix", "prefix-relative", "prefix-open", "text-in-path",
        "slot-without-param", "unknown-type", "outside-prefix"])
def test_load_allowlist_refuses_a_bad_entry(tmp_path, entry):
    with pytest.raises((ValueError, policy.Refused)):
        policy.load_allowlist(_write(tmp_path, **entry))


def test_load_allowlist_refuses_a_repeated_id(tmp_path):
    path = _write(tmp_path)
    raw = json.loads(path.read_text())
    raw["hosts"].append(dict(raw["hosts"][0], host="b.example.test"))
    path.write_text(json.dumps(raw))
    with pytest.raises(ValueError):
        policy.load_allowlist(path)


def test_switch_refusal_order_and_exact_opt_in():
    on = {policy.OPT_IN_ENV: "1"}
    assert policy.switch_refusal(on, suspended=False, org_enabled=True) is None
    assert policy.switch_refusal({policy.OPT_IN_ENV: "yes"}, suspended=False, org_enabled=True) == policy.KEY_OPT_IN
    assert policy.switch_refusal(on, suspended=True, org_enabled=False) == policy.KEY_SUSPENDED
    assert policy.switch_refusal(on, suspended=False, org_enabled=False) == policy.KEY_ORG
    local = {**on, policy.LOCAL_MODE_ENV: "1"}
    assert policy.switch_refusal(local, suspended=False, org_enabled=False) is None
    assert policy.switch_refusal(local, suspended=True, org_enabled=True) == policy.KEY_SUSPENDED


@pytest.mark.skipif(not hasattr(__import__("os"), "geteuid"), reason="POSIX only")
def test_process_facts_reads_cap_eff(tmp_path, monkeypatch):
    monkeypatch.setattr(policy.sys, "platform", "linux")
    status = tmp_path / "status"
    status.write_text("Name:\tpython\nCapEff:\t0000000001000000\n")
    assert policy.process_facts(str(status)).cap_eff == 1 << policy.CAP_SYS_RESOURCE
    status.write_text("CapEff:\tzz\n")
    assert policy.process_facts(str(status)).cap_eff is None
    assert policy.process_facts(str(tmp_path / "missing")).cap_eff is None


@pytest.mark.parametrize("path,expected", [
    ("/a/b/../c", "/a/c"), ("/a/./b", "/a/b"), ("/../a", "/a"), ("/a/b/..", "/a/"), ("/a/", "/a/"),
])
def test_remove_dot_segments(path, expected):
    assert policy.remove_dot_segments(path) == expected


@pytest.mark.parametrize("address", ["93.184.216.34", "2606:2800:220:1:248:1893:25c8:1946", "8.8.8.8"])
def test_global_addresses_allowed(address):
    assert policy.address_allowed(address)
    policy.check_addresses([address])


# --- ledger -------------------------------------------------------------------------


def test_b4_audit_key_sources(tmp_path, monkeypatch):
    assert ledger.audit_key({ledger.AUDIT_KEY_ENV: AUDIT_KEY}) == KEY
    keyfile = tmp_path / "audit.key"
    keyfile.write_text("f" * 40 + "\n")
    assert ledger.audit_key({ledger.AUDIT_KEY_FILE_ENV: str(keyfile)}) == b"f" * 40
    assert ledger.audit_key({ledger.AUDIT_KEY_FILE_ENV: str(tmp_path / "missing")}) is None
    monkeypatch.setenv("PYPSAGUI_APP_DATA_DIR", str(tmp_path / "data"))
    assert ledger.audit_key({}) is None  # a server never makes one
    assert not (tmp_path / "data" / ledger.AUDIT_KEY_FILE).exists()


@pytest.mark.parametrize("flag", ["PYPSAGUI_DEV", "PYPSAGUI_LOCAL_MODE"])
def test_b4_dev_or_local_flag_makes_a_per_install_key_apart_from_secret_key(tmp_path, monkeypatch, flag):
    from services import secret_key

    monkeypatch.setenv("PYPSAGUI_APP_DATA_DIR", str(tmp_path))
    key = ledger.audit_key({flag: "1"})
    assert key and (tmp_path / ledger.AUDIT_KEY_FILE).exists()
    assert ledger.audit_key({flag: "1"}) == key
    assert key != secret_key.load_or_create(tmp_path / secret_key.KEY_FILE).encode()
    assert ledger.audit_key({flag: "1", "SECRET_KEY": key.decode()}) is None


@pytest.mark.parametrize("url,expected", [
    ("https://h.test/a?x=1#f", "https://h.test/a?q="), ("https://h.test/a#f", "https://h.test/a"),
    ("https://u:p@h.test/a", "https://<userinfo>@h.test/a"), ("not a url?x=1", "not a url?q="),
    ("http://[bad/a?x", "http://[bad/a?q="),
])
def test_redact_url(url, expected):
    out = ledger.redact_url(url, KEY)
    assert out.startswith(expected) and "x=1" not in out and "p@" not in out


def test_redact_url_is_keyed_and_stable():
    assert ledger.redact_url("https://h/a?x", KEY) == ledger.redact_url("https://h/a?x", KEY)
    assert ledger.redact_url("https://h/a?x", KEY) != ledger.redact_url("https://h/a?x", b"z" * 40)
    assert ledger.redact_url("https://h/a?x", KEY) != ledger.redact_url("https://h/a?y", KEY)


def test_b5_ledger_has_no_update_or_delete_path_for_audit_rows():
    tree = ast.parse(inspect.getsource(ledger))
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = getattr(node.func, "attr", getattr(node.func, "id", ""))
            assert name not in ("merge", "update", "bulk_update_mappings"), ast.unparse(node)
            if name in ("delete", "_sql_delete"):
                assert ast.unparse(node.args[0]) == "LiveFetchOrgHost", ast.unparse(node)
    public = {n for n, v in vars(ledger).items() if inspect.isfunction(v) and not n.startswith("_")
              and v.__module__ == ledger.__name__}
    assert public == {"audit_key", "redact_url", "read_switches", "set_suspended", "set_org_enabled",
                      "save_org_hosts", "load_org_hosts", "record", "rows_for_attempt"}


def test_record_refuses_an_unknown_decision_and_reports_a_failed_write():
    ctx = ledger.Context(None, None)
    with pytest.raises(ValueError):
        ledger.record(ctx, "updated", KEY)

    def broken():
        raise RuntimeError("db down")

    with pytest.raises(ledger.AuditFailed):
        ledger.record(ctx, "attempt", KEY, sessions=broken)


def test_allow_01_unknown_host_id_refused_at_save(live):
    with pytest.raises(policy.Refused) as info:
        ledger.save_org_hosts(live["ctx"], ["fixture-tso", "evil"], live["allow"], KEY, live["sessions"])
    assert info.value.reason == policy.HOST_NOT_ALLOWED
    assert rows(live, reason=policy.HOST_NOT_ALLOWED, allowlist_version=live["allow"].version)
    assert ledger.load_org_hosts(live["ctx"], live["allow"], KEY, live["sessions"]) == set(live["allow"].hosts)


def test_allow_02_stored_id_the_list_no_longer_has_refused_at_load_and_use(live, net, server):
    with live["sessions"]() as db:
        db.add(LiveFetchOrgHost(org_id=live["org"], host_id="retired-host"))
        db.commit()
    for _ in range(2):
        with pytest.raises(policy.Refused):
            ledger.load_org_hosts(live["ctx"], live["allow"], KEY, live["sessions"])
    with pytest.raises(policy.Refused):
        fetcher(live, net).fetch_page("fixture-regulator", "grid-tariff", {"year": 2026, "grid": "lv"})
    assert len(rows(live, reason=policy.HOST_NOT_ALLOWED)) == 3 and net.resolved == []
    with live["sessions"]() as db:
        assert db.get(LiveFetchOrgHost, (live["org"], "retired-host")) is not None  # never dropped


def test_rows_for_attempt_and_kill_switch_writes(live, net, server):
    server.route("tariffs.fixture.test", "/tariffs/2026/lv.pdf", response())
    doc = fetcher(live, net).fetch_page("fixture-regulator", "grid-tariff", {"year": 2026, "grid": "lv"})
    found = ledger.rows_for_attempt(doc.attempt_id, live["sessions"])
    assert [r.decision for r in found] == ["attempt", "allowed"] and found[1].body_sha256 == doc.sha256
    actor = uuid.uuid4()
    ledger.set_suspended(True, actor, live["sessions"])
    assert ledger.read_switches(live["org"], live["sessions"]).suspended
    ledger.set_suspended(False, actor, live["sessions"])
    assert ledger.read_switches(live["org"], live["sessions"]) == ledger.Switches(False, True)
    assert ledger.read_switches(None, live["sessions"]).org_enabled is False
    with pytest.raises(LookupError):
        ledger.set_org_enabled(uuid.uuid4(), True, live["sessions"])
