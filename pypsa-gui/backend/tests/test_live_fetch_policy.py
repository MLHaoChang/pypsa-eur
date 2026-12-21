"""SCU 05 L4 fetch core: the pure rules (security plan §2–§4) and the ledger (§3, §8, GK B (104) B4/B5).

PR4b of the GK B (104) slice plan: the §3/§4 rows of the §11 matrix as case
tables over the pure functions, the switch reads, the B1 process gate, the B4
audit key and the append-only ledger. PR4b1 imports `URL_CASES` and
`DNS_CASES` for its end-to-end matrix (audit rows, zero resolve/dial) with the
wire code; PR4b2 adds the budgets (§10).
"""

from __future__ import annotations

import ast
import dataclasses
import logging
import inspect
import json
import uuid

import idna
import pytest

from sqlalchemy import select

from db.models import LiveFetchAudit, LiveFetchOrgHost
from services.library import live_fetch_ledger as ledger
from services.library import live_fetch_policy as policy
from services.library.live_fetch_policy import Refused

AUDIT_KEY = "k" * 40
KEY = AUDIT_KEY.encode()
REG, TSO = "tariffs.fixture.test", "data.tso.fixture.test"
PUBLIC_V4, PUBLIC_V6 = "93.184.216.34", "2606:2800:220:1:248:1893:25c8:1946"

# --- the §3/§4 case tables (GK B (104)): PR4b drives the pure functions over
# them; PR4b1's end-to-end matrix imports the same tables and adds the audit
# row and zero-resolve / zero-dial assertions.

_LOOKALIKE = "https://d\u0430ta.tso.fixture.test/files/a.pdf"  # Cyrillic a
URL_CASES = [
    ("T-URL-01", "https://evil.test/files/a.pdf", policy.HOST_NOT_ALLOWED),
    ("T-URL-02", f"http://{TSO}/files/a.pdf", policy.URL_REFUSED),
    ("T-URL-03", "https://127.0.0.1/files/a.pdf", policy.URL_REFUSED),
    ("T-URL-04", "https://[::1]/files/a.pdf", policy.URL_REFUSED),
    ("T-URL-05", "https://2130706433/files/a.pdf", policy.URL_REFUSED),
    ("T-URL-06", "https://0177.0.0.1/files/a.pdf", policy.URL_REFUSED),
    ("T-URL-07-hex", "https://0x7f.0.0.1/files/a.pdf", policy.URL_REFUSED),
    ("T-URL-07-short", "https://127.1/files/a.pdf", policy.URL_REFUSED),
    ("T-URL-08", f"https://{TSO}:8443/files/a.pdf", policy.URL_REFUSED),
    ("T-URL-09", f"https://user:pw@{TSO}/files/a.pdf", policy.URL_REFUSED),
    ("T-URL-10-unicode", _LOOKALIKE, policy.URL_REFUSED),
    (
        "T-URL-10-punycode",
        "https://"
        + idna.encode("d\u0430ta", uts46=True).decode()
        + ".tso.fixture.test/files/a",
        policy.HOST_NOT_ALLOWED,
    ),
    ("T-URL-11", f"https://www.{TSO}/files/a.pdf", policy.HOST_NOT_ALLOWED),
    ("T-URL-12", f"https://{TSO}/admin/a.pdf", policy.URL_REFUSED),
    ("T-URL-12-dots", f"https://{TSO}/files/../admin/a.pdf", policy.URL_REFUSED),
    ("T-URL-14", f"https://{TSO}/files%2f..%2fadmin", policy.URL_REFUSED),
    ("T-URL-15-encoded", f"https://{TSO}/files/a%5Cb.pdf", policy.URL_REFUSED),
    ("T-URL-15-backslash", f"https://{TSO}/files\\..\\admin", policy.URL_REFUSED),
    ("T-URL-16", f"https://{TSO}/files/%2e%2e/admin", policy.URL_REFUSED),
    ("T-URL-17", f"https://{TSO}/files/%252f", policy.URL_REFUSED),
    ("T-URL-length", f"https://{TSO}/files/" + "a" * 2048, policy.URL_REFUSED),
    ("T-URL-crlf", f"https://{TSO}/files/a.pdf\r\nX: y", policy.URL_REFUSED),
    ("T-URL-port-empty", f"https://{TSO}:/files/a.pdf", policy.URL_REFUSED),
    ("T-URL-empty-host", "https:///files/a.pdf", policy.URL_REFUSED),
    ("T-URL-slash-dots", f"https://{TSO}/files//../../admin", policy.URL_REFUSED),
    ("T-URL-empty-segment", f"https://{TSO}/files//a.pdf", policy.URL_REFUSED),
    ("T-URL-dot-segment", f"https://{TSO}/files/./a.pdf", policy.URL_REFUSED),
    ("T-URL-nul", f"https://{TSO}/files/a%00.pdf", policy.URL_REFUSED),
    ("T-URL-semicolon", f"https://{TSO}/files/a;x=1.pdf", policy.URL_REFUSED),
    (
        "T-URL-overlong-dot",
        f"https://{TSO}/files/%C0%AE%C0%AE/admin",
        policy.URL_REFUSED,
    ),
    ("T-URL-idna-fails", f"https://a..{TSO}/files/a.pdf", policy.URL_REFUSED),
]

DNS_CASES = [
    ("T-DNS-01", [PUBLIC_V4, "10.0.0.1", PUBLIC_V6]),
    ("T-DNS-03-v4", ["169.254.169.254"]),
    ("T-DNS-03-v6", ["fd00:ec2::254"]),
    ("T-DNS-03-alibaba", ["100.100.100.200"]),
    ("T-DNS-04-v4", ["127.0.0.1"]),
    ("T-DNS-04-v6", [PUBLIC_V4, "::1"]),
    ("T-DNS-05", ["100.64.1.1"]),
    ("T-DNS-06", ["::ffff:127.0.0.1"]),
    ("T-DNS-07", ["2002:7f00:1::"]),
    ("T-DNS-08", ["2001:0:4136:e378:8000:63bf:3fff:fdd2"]),
    ("T-DNS-09", ["64:ff9b::a9fe:a9fe"]),
    ("T-DNS-nat64-local", ["64:ff9b:1::1"]),
    ("T-DNS-compat", ["::7f00:1"]),
    ("T-DNS-multicast", ["224.0.0.1"]),
    ("T-DNS-doc", ["192.0.2.1"]),
    ("T-DNS-unspecified", ["0.0.0.0"]),
    ("T-DNS-scoped", ["fe80::1%eth0"]),
    ("T-DNS-scoped-global", [f"{PUBLIC_V6}%eth0"]),
    ("T-DNS-private-v6", ["fc00::1"]),
    ("T-DNS-garbage", ["not-an-ip"]),
    ("T-DNS-empty", []),
]

ALLOW = policy.load_allowlist()
ALL = frozenset(ALLOW.hosts)
PAGE = ("fixture-regulator", "grid-tariff")


@pytest.mark.parametrize(
    "url,reason", [c[1:] for c in URL_CASES], ids=[c[0] for c in URL_CASES]
)
def test_url_case_table_refused(url, reason):
    with pytest.raises(Refused) as info:
        policy.validate_url(url, ALLOW, ALL)
    assert info.value.reason == reason, info.value.detail


@pytest.mark.parametrize(
    "answer", [c[1] for c in DNS_CASES], ids=[c[0] for c in DNS_CASES]
)
def test_dns_case_table_refused(answer):
    with pytest.raises(Refused) as info:
        policy.check_addresses(answer)
    assert info.value.reason == policy.ADDRESS_REFUSED


def test_url_13_trailing_dot_and_upper_case_accepted():
    valid = policy.validate_url(
        "https://DATA.TSO.Fixture.Test./files/a.pdf?x=1#frag", ALLOW, ALL
    )
    assert (valid.url, valid.target, valid.host.id) == (
        f"https://{TSO}/files/a.pdf?x=1",
        "/files/a.pdf?x=1",
        "fixture-tso",
    )
    assert (
        policy.validate_url(f"https://{TSO}:443/files", ALLOW, ALL).target == "/files"
    )


def test_url_host_not_enabled_for_the_org_refused():
    with pytest.raises(Refused) as info:
        policy.validate_url(
            f"https://{TSO}/files/a.pdf", ALLOW, frozenset({"fixture-regulator"})
        )
    assert info.value.reason == policy.HOST_NOT_ALLOWED


@pytest.mark.parametrize(
    "params",
    [
        {"year": "2026", "grid": "lv"},
        {"year": True, "grid": "lv"},
        {"year": 1999, "grid": "lv"},
        {"year": 2026, "grid": "../lv"},
        {"year": 2026, "grid": "lv", "from": "2026-13-01"},
        {"year": 2026, "grid": "lv", "from": "20260101"},
        {"year": 2026, "grid": "lv", "q": "x" * 65},
        {"year": 2026, "grid": "lv", "q": "a\nb"},
        {"year": 2026, "grid": "lv", "q": ""},
        {"year": 2026, "grid": "lv", "q": "free text"},
        {"year": 2026},
        {"year": 2026, "grid": "lv", "extra": 1},
    ],
    ids=[
        "T-URL-18-text-in-int",
        "T-URL-18-bool",
        "T-URL-18-range",
        "T-URL-18-path-in-enum",
        "T-URL-18-date",
        "T-URL-18-date-form",
        "T-URL-18-text-long",
        "T-URL-18-text-control",
        "T-URL-18-text-empty",
        "T-URL-18-text-not-in-enum",
        "T-URL-18-missing",
        "T-URL-18-unknown",
    ],
)
def test_url_18_param_failing_its_type_refused(params):
    with pytest.raises(Refused) as info:
        policy.build_url(ALLOW.hosts[PAGE[0]], PAGE[1], params)
    assert info.value.reason == policy.URL_REFUSED


def test_url_18_unknown_template_and_country_type():
    host = ALLOW.hosts[PAGE[0]]
    for template, params in (
        ("nope", {}),
        ("country-page", {"country": "de"}),
        ("country-page", {"country": 1}),
    ):
        with pytest.raises(Refused):
            policy.build_url(host, template, params)
    assert policy.build_url(host, "country-page", {"country": "DE"}).endswith(
        "/docs/DE/index.html"
    )


def test_url_19_reserved_characters_escaped_in_their_slot():
    url = policy.build_url(
        ALLOW.hosts[PAGE[0]],
        PAGE[1],
        {"year": 2026, "grid": "lv", "q": "a/b?c#d&e=f", "from": "2026-01-01"},
    )
    assert (
        url
        == f"https://{REG}/tariffs/2026/lv.pdf?q=a%2Fb%3Fc%23d%26e%3Df&from=2026-01-01"
    )
    assert policy.validate_url(url, ALLOW, ALL).target.endswith(
        "?q=a%2Fb%3Fc%23d%26e%3Df&from=2026-01-01"
    )
    assert policy.build_url(
        ALLOW.hosts[PAGE[0]], PAGE[1], {"year": 2100, "grid": "hv"}
    ).endswith("/2100/hv.pdf")


def test_shipped_allowlist_holds_only_fixture_test_hosts():
    allow = policy.load_allowlist()
    assert allow.version and allow.hosts
    assert all(h.host.endswith(".test") for h in allow.hosts.values())


_SHIPPED_PROFILE = json.loads(policy.HOSTS_FILE.read_text())["hosts"][0]["profile"]


def test_the_base_entry_loads_with_its_profile(tmp_path):
    """The bad-entry cases below each fail for their own reason, not the base's."""
    host = policy.load_allowlist(_write(tmp_path)).hosts["a"]
    assert host.profile.tariff_id == _SHIPPED_PROFILE["tariff_id"]


def _write(tmp_path, **entry):
    base = {
        "id": "a",
        "host": "a.example.test",
        "country": "DE",
        "operator": "A",
        "prefixes": ["/d/"],
        "templates": {},
        "profile": _SHIPPED_PROFILE,
    }
    path = tmp_path / "hosts.json"
    path.write_text(json.dumps({"version": "1", "hosts": [{**base, **entry}]}))
    return path


@pytest.mark.parametrize(
    "entry",
    [
        {"host": "A.example.test"},
        {"host": "a.example.test."},
        {"host": "10.0.0.1"},
        {"prefixes": []},
        {"prefixes": ["d/"]},
        {"prefixes": ["/d"]},
        {"templates": {"t": {"path": "/d/{x}", "params": {"x": {"type": "text"}}}}},
        {
            "templates": {
                "t": {
                    "path": "/d/a",
                    "query": ["x"],
                    "params": {"x": {"type": "text", "optional": True}},
                }
            }
        },
        {"templates": {"t": {"path": "/d/{x}", "params": {}}}},
        {"templates": {"t": {"path": "/d/{x}", "params": {"x": {"type": "regex"}}}}},
        {"templates": {"t": {"path": "/e/{x}", "params": {"x": {"type": "int"}}}}},
        {"profile": None},
        {"profile": {**_SHIPPED_PROFILE, "timezone": "Mars/Base"}},
    ],
    ids=[
        "upper",
        "trailing-dot",
        "ip",
        "no-prefix",
        "prefix-relative",
        "prefix-open",
        "text-in-path",
        "text-in-query",
        "slot-without-param",
        "unknown-type",
        "outside-prefix",
        "profile-missing",
        "profile-invalid",
    ],
)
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
    assert (
        policy.switch_refusal(
            {policy.OPT_IN_ENV: "yes"}, suspended=False, org_enabled=True
        )
        == policy.KEY_OPT_IN
    )
    assert (
        policy.switch_refusal(on, suspended=True, org_enabled=False)
        == policy.KEY_SUSPENDED
    )
    assert (
        policy.switch_refusal(on, suspended=False, org_enabled=False) == policy.KEY_ORG
    )
    local = {**on, policy.LOCAL_MODE_ENV: "1"}
    assert policy.switch_refusal(local, suspended=False, org_enabled=False) is None
    assert (
        policy.switch_refusal(local, suspended=True, org_enabled=True)
        == policy.KEY_SUSPENDED
    )


@pytest.mark.skipif(not hasattr(__import__("os"), "geteuid"), reason="POSIX only")
def test_process_facts_reads_cap_eff(tmp_path, monkeypatch):
    monkeypatch.setattr(policy.sys, "platform", "linux")
    status = tmp_path / "status"
    status.write_text("Name:\tpython\nCapEff:\t0000000001000000\n")
    assert policy.process_facts(str(status)).cap_eff == 1 << policy.CAP_SYS_RESOURCE
    status.write_text("CapEff:\tzz\n")
    assert policy.process_facts(str(status)).cap_eff is None
    assert policy.process_facts(str(tmp_path / "missing")).cap_eff is None


@pytest.mark.parametrize(
    "address", ["93.184.216.34", "2606:2800:220:1:248:1893:25c8:1946", "8.8.8.8"]
)
def test_global_addresses_allowed(address):
    assert policy.address_allowed(address)
    policy.check_addresses([address])


# --- ledger -------------------------------------------------------------------------


def test_b4_audit_key_sources(tmp_path, monkeypatch):
    assert ledger.audit_key({ledger.AUDIT_KEY_ENV: AUDIT_KEY}) == KEY
    keyfile = tmp_path / "audit.key"
    keyfile.write_text("f" * 40 + "\n")
    assert ledger.audit_key({ledger.AUDIT_KEY_FILE_ENV: str(keyfile)}) == b"f" * 40
    assert (
        ledger.audit_key({ledger.AUDIT_KEY_FILE_ENV: str(tmp_path / "missing")}) is None
    )
    monkeypatch.setenv("PYPSAGUI_APP_DATA_DIR", str(tmp_path / "data"))
    assert ledger.audit_key({}) is None  # a server never makes one
    assert not (tmp_path / "data" / ledger.AUDIT_KEY_FILE).exists()


@pytest.mark.parametrize("flag", ["PYPSAGUI_DEV", "PYPSAGUI_LOCAL_MODE"])
def test_b4_dev_or_local_flag_makes_a_per_install_key_apart_from_secret_key(
    tmp_path, monkeypatch, flag
):
    from services import secret_key

    monkeypatch.setenv("PYPSAGUI_APP_DATA_DIR", str(tmp_path))
    key = ledger.audit_key({flag: "1"})
    assert key and (tmp_path / ledger.AUDIT_KEY_FILE).exists()
    assert ledger.audit_key({flag: "1"}) == key
    assert key != secret_key.load_or_create(tmp_path / secret_key.KEY_FILE).encode()
    assert ledger.audit_key({flag: "1", "SECRET_KEY": key.decode()}) is None


@pytest.mark.parametrize(
    "url,expected",
    [
        ("https://h.test/a?x=1#f", "https://h.test/a?q="),
        ("https://h.test/a#f", "https://h.test/a"),
        ("https://u:p@h.test/a", "https://<userinfo>@h.test/a"),
        ("not a url?x=1", "not a url?q="),
        ("user:pw@host/path?x=1", "<userinfo>@host/path?q="),
        ("https:user:pw@host/x?x=1", "<userinfo>@host/x?q="),
        ("http://[bad/a?x", "http://[bad/a?q="),
    ],
)
def test_redact_url(url, expected):
    out = ledger.redact_url(url, KEY)
    assert (
        out.startswith(expected)
        and "x=1" not in out
        and "p@" not in out
        and "pw" not in out
    )


def test_redact_url_is_keyed_and_stable():
    assert ledger.redact_url("https://h/a?x", KEY) == ledger.redact_url(
        "https://h/a?x", KEY
    )
    assert ledger.redact_url("https://h/a?x", KEY) != ledger.redact_url(
        "https://h/a?x", b"z" * 40
    )
    assert ledger.redact_url("https://h/a?x", KEY) != ledger.redact_url(
        "https://h/a?y", KEY
    )


def test_b5_ledger_has_no_update_or_delete_path_for_audit_rows():
    tree = ast.parse(inspect.getsource(ledger))
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = getattr(node.func, "attr", getattr(node.func, "id", ""))
            assert name not in ("merge", "update", "bulk_update_mappings"), ast.unparse(
                node
            )
            if name in ("delete", "_sql_delete"):
                assert ast.unparse(node.args[0]) == "LiveFetchOrgHost", ast.unparse(
                    node
                )
    public = {
        n
        for n, v in vars(ledger).items()
        if inspect.isfunction(v)
        and not n.startswith("_")
        and v.__module__ == ledger.__name__
    }
    assert public == {
        "audit_key",
        "redact_url",
        "read_switches",
        "set_suspended",
        "set_org_enabled",
        "save_org_hosts",
        "load_org_hosts",
        "record",
        "changed_row",  # builds one row to add (PR4c2); never updates or deletes
        "rows_for_attempt",
    }


def test_record_refuses_an_unknown_decision_and_reports_a_failed_write():
    ctx = ledger.Context(None, None)
    with pytest.raises(ValueError):
        ledger.record(ctx, "updated", KEY)

    def broken():
        raise RuntimeError("db down")

    with pytest.raises(ledger.AuditFailed):
        ledger.record(ctx, "attempt", KEY, sessions=broken)
    with pytest.raises(ledger.AuditFailed):  # a bad param or field fails closed, typed
        ledger.record(ctx, "attempt", KEY, params={"x": object()}, sessions=broken)
    with pytest.raises(ledger.AuditFailed):
        ledger.record(ctx, "attempt", KEY, no_such_column=1, sessions=broken)


def test_b4_audit_key_must_differ_from_the_settings_secret_key(monkeypatch):
    import settings

    class _S:
        secret_key = "z" * 40

    monkeypatch.setattr(settings, "get_settings", lambda: _S())
    assert ledger.audit_key({ledger.AUDIT_KEY_ENV: "z" * 40}) is None
    assert ledger.audit_key({ledger.AUDIT_KEY_ENV: AUDIT_KEY}) == KEY


@pytest.mark.parametrize(
    "facts,key",
    [
        (policy.ProcessFacts("linux", 1000, 0, cap_prm=0, cap_amb=0), None),
        (
            policy.ProcessFacts(
                "linux", 1000, (1 << 20) | (1 << 25), cap_prm=1 << 20, cap_amb=1 << 25
            ),
            None,
        ),
        (policy.ProcessFacts("darwin", 501, None), None),
        (policy.ProcessFacts("linux", 0, 0), policy.KEY_ROOT),
        (policy.ProcessFacts("darwin", 0, None), policy.KEY_ROOT),
        (policy.ProcessFacts("linux", None, 0), policy.KEY_ROOT),
        (
            policy.ProcessFacts("linux", 1000, 1 << policy.CAP_SYS_RESOURCE),
            policy.KEY_CAPABILITY,
        ),
        (
            policy.ProcessFacts("linux", 1000, 1 << policy.CAP_SYS_ADMIN),
            policy.KEY_CAPABILITY,
        ),
        (policy.ProcessFacts("linux", 1000, None), policy.KEY_CAPABILITY),
        (policy.ProcessFacts("win32", 1000, 0), policy.KEY_PLATFORM),
        (
            policy.ProcessFacts("linux", 1000, 0, 1000, 1 << 21, 0),
            policy.KEY_CAPABILITY,
        ),
        (
            policy.ProcessFacts("linux", 1000, 0, 1000, 0, 1 << 24),
            policy.KEY_CAPABILITY,
        ),
        (policy.ProcessFacts("linux", 1000, 0, 1000, None, 0), policy.KEY_CAPABILITY),
        (policy.ProcessFacts("linux", 1000, 0, 1000, 0, None), policy.KEY_CAPABILITY),
    ],
    ids=[
        "B1-plain",
        "B1-other-caps",
        "B1-macos",
        "B1-root",
        "B1-macos-root",
        "B1-no-euid",
        "B1-cap-sys-resource",
        "B1-cap-sys-admin",
        "B1-status-unreadable",
        "B1-platform",
        "B1-cap-prm-sys-admin",
        "B1-cap-amb-sys-resource",
        "B1-cap-prm-unreadable",
        "B1-cap-amb-unreadable",
    ],
)
def test_b1_process_refusal(facts, key):
    assert policy.process_refusal(facts) == key


def test_b1_real_uid_zero_refused_even_with_another_euid():
    assert (
        policy.process_refusal(policy.ProcessFacts("linux", 1000, 0, ruid=0))
        == policy.KEY_ROOT
    )
    assert (
        policy.process_refusal(policy.ProcessFacts("linux", 1000, 0, 1000, 0, 0))
        is None
    )


_PLAIN = policy.ProcessFacts("linux", 1000, 0, 1000, 0, 0)
_ON = {policy.OPT_IN_ENV: "1"}


@pytest.mark.parametrize(
    "env,suspended,org,facts,has_key,expected",
    [
        (_ON, False, True, _PLAIN, True, None),
        ({}, True, False, policy.ProcessFacts("linux", 0, 0), False, policy.KEY_OPT_IN),
        (
            _ON,
            True,
            True,
            policy.ProcessFacts("linux", 0, 0),
            False,
            policy.KEY_SUSPENDED,
        ),
        (_ON, False, False, _PLAIN, False, policy.KEY_ORG),
        (_ON, False, True, policy.ProcessFacts("linux", 0, 0), False, policy.KEY_ROOT),
        (_ON, False, True, _PLAIN, False, policy.KEY_AUDIT_KEY),
    ],
    ids=[
        "K1-all-on",
        "K1-opt-in-first",
        "K1-suspended",
        "K1-org",
        "K1-root",
        "K1-audit-key",
    ],
)
def test_k1_assembles_switches_process_and_audit_key(
    env, suspended, org, facts, has_key, expected
):
    assert (
        policy.k1_refusal(
            env,
            suspended=suspended,
            org_enabled=org,
            facts=facts,
            has_audit_key=has_key,
        )
        == expected
    )


# --- ledger against the test database ---------------------------------------------


@pytest.fixture
def org(_auth_db, seeded_identity):
    _engine, sessions = _auth_db
    org_id = seeded_identity["org_id"]
    ctx = ledger.Context(
        org_id, seeded_identity["user_id"], None, "chat-1", "turn-1", "call-1"
    )
    yield {"ctx": ctx, "sessions": sessions, "org": org_id}
    ledger.set_org_enabled(org_id, False, sessions)


def _rows(org, **where):
    with org["sessions"]() as db:
        found = db.scalars(
            select(LiveFetchAudit)
            .where(LiveFetchAudit.org_id == org["org"])
            .order_by(LiveFetchAudit.created_at)
        ).all()
        db.expunge_all()
    return [r for r in found if all(getattr(r, k) == v for k, v in where.items())]


def test_switches_are_read_fresh_each_time(org):
    s = org["sessions"]
    assert ledger.read_switches(org["org"], s) == ledger.Switches(
        False, False
    )  # T-OFF-02: default off
    ledger.set_org_enabled(org["org"], True, s)
    assert ledger.read_switches(org["org"], s) == ledger.Switches(False, True)
    ledger.set_suspended(True, uuid.uuid4(), s)  # T-OFF-05: runtime, no restart
    assert ledger.read_switches(org["org"], s) == ledger.Switches(True, True)
    ledger.set_suspended(False, None, s)
    ledger.set_org_enabled(org["org"], False, s)
    assert ledger.read_switches(org["org"], s) == ledger.Switches(False, False)
    assert ledger.read_switches(None, s).org_enabled is False
    with pytest.raises(LookupError):
        ledger.set_org_enabled(uuid.uuid4(), True, s)


def test_b5_each_row_is_committed_by_its_own_call(org):
    attempt = ledger.record(
        org["ctx"],
        "attempt",
        KEY,
        hop=0,
        url=f"https://{REG}/a?sig=SECRET",
        resolved_ips=[PUBLIC_V4],
        pinned_ip=PUBLIC_V4,
        sessions=org["sessions"],
    )
    seen = _rows(
        org, attempt_id=attempt
    )  # a fresh session sees it before any socket would open
    assert [r.decision for r in seen] == ["attempt"] and seen[0].pinned_ip == PUBLIC_V4
    ledger.record(
        org["ctx"],
        "allowed",
        KEY,
        attempt_id=attempt,
        hop=0,
        url=f"https://{REG}/a?sig=SECRET",
        status=200,
        body_sha256="0" * 64,
        sessions=org["sessions"],
    )
    rows = ledger.rows_for_attempt(attempt, org["sessions"])
    assert [r.decision for r in rows] == ["attempt", "allowed"]
    assert all(
        r.url == ledger.redact_url(f"https://{REG}/a?sig=SECRET", KEY) for r in rows
    )  # T-AUD-04
    assert all(
        "SECRET" not in " ".join(map(str, vars(r).values()))
        and AUDIT_KEY not in str(vars(r))
        for r in rows
    )  # T-AUD-05
    assert (rows[0].turn_id, rows[0].tool_call_id, rows[0].egress_mode) == (
        "turn-1",
        "call-1",
        "direct",
    )
    big = ledger.record(
        org["ctx"], "refused", KEY, params={"q": "x" * 3000}, sessions=org["sessions"]
    )
    assert (
        ledger.rows_for_attempt(big, org["sessions"])[0].params_json
        == '{"truncated": true}'
    )


def test_aud_04_log_filter_hashes_queries(caplog):
    log = logging.getLogger("tests.live_fetch_redact")
    log.addFilter(ledger.RedactQueries(KEY))
    with caplog.at_level(logging.INFO, logger=log.name):
        log.info(
            "fetched %s then %s",
            f"https://{REG}/a?sig=SECRET",
            "https://x.test/b?token=T0KEN#f",
        )
    assert (
        "SECRET" not in caplog.text
        and "T0KEN" not in caplog.text
        and caplog.text.count("?q=") == 2
    )
    caplog.clear()
    with caplog.at_level(logging.INFO, logger=log.name):
        signed = f"https://{REG}/a?sig=" + "SECRET"
        log.info("bad args %s %s", signed)  # mismatched args never raise
        try:
            raise ValueError(signed)
        except ValueError:
            log.exception("failed")
    assert (
        "SECRET" not in caplog.text and caplog.text.count("?q=") == 2
    )  # the args and the traceback


def test_allow_01_unknown_host_id_refused_at_save(org):
    s = org["sessions"]
    ledger.save_org_hosts(org["ctx"], ["fixture-tso"], ALLOW, KEY, s)
    with pytest.raises(Refused) as info:
        ledger.save_org_hosts(org["ctx"], ["fixture-tso", "evil"], ALLOW, KEY, s)
    assert info.value.reason == policy.HOST_NOT_ALLOWED
    assert _rows(
        org,
        reason=policy.HOST_NOT_ALLOWED,
        allowlist_version=ALLOW.version,
        decision="refused",
    )
    assert ledger.load_org_hosts(org["ctx"], ALLOW, KEY, s) == {
        "fixture-tso"
    }  # the old subset stands
    ledger.save_org_hosts(
        org["ctx"], ["fixture-regulator", "fixture-regulator"], ALLOW, KEY, s
    )
    assert ledger.load_org_hosts(org["ctx"], ALLOW, KEY, s) == {"fixture-regulator"}


def test_allow_02_stored_id_the_list_no_longer_has_refused_at_each_load(org):
    with org["sessions"]() as db:
        db.add(LiveFetchOrgHost(org_id=org["org"], host_id="fixture-tso"))
        db.add(LiveFetchOrgHost(org_id=org["org"], host_id="retired-host"))
        db.commit()
    for _ in range(2):
        with pytest.raises(Refused) as info:
            ledger.load_org_hosts(org["ctx"], ALLOW, KEY, org["sessions"])
        assert info.value.reason == policy.HOST_NOT_ALLOWED
    assert len(_rows(org, reason=policy.HOST_NOT_ALLOWED)) == 2
    with org["sessions"]() as db:
        assert (
            db.get(LiveFetchOrgHost, (org["org"], "retired-host")) is not None
        )  # never dropped


# --- boundaries the mutant run asked for (B9) -------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        f"HTTPS://{TSO}/files/a.pdf",
        "https://[::1",
        f"https://{TSO}/files/a\\b.pdf",
        f"https://{TSO}/files/" + "a" * (2049 - len(f"https://{TSO}/files/")),
    ],
    ids=["scheme-upper", "unparsable", "backslash-under-prefix", "length-2049"],
)
def test_url_boundaries_refused(url):
    with pytest.raises(Refused) as info:
        policy.validate_url(url, ALLOW, ALL)
    assert info.value.reason == policy.URL_REFUSED


def test_url_of_exactly_2048_characters_accepted():
    url = f"https://{TSO}/files/" + "a" * (2048 - len(f"https://{TSO}/files/"))
    assert len(url) == 2048 and policy.validate_url(url, ALLOW, ALL).url == url


_TYPED = policy.Host(
    "t",
    "t.fixture.test",
    "DE",
    "T",
    ("/d/",),
    {
        "x": policy.Template(
            "x",
            "/d/{n}",
            ("w", "s"),
            {
                "n": {"type": "int", "min": 0, "max": 5},
                "w": {"type": "date", "optional": True},
                "s": {"type": "enum", "values": ["a"], "optional": True},
            },
        )
    },
)


@pytest.mark.parametrize(
    "params",
    [
        {"n": True},
        {"n": False},
        {"n": 1, "w": 20260101},
        {"n": 1, "w": None},
        {"n": 1, "s": 5},
        {"n": 1, "s": ["a"]},
        {"n": 6},
        {"n": -1},
    ],
    ids=[
        "bool-true",
        "bool-false",
        "date-int",
        "date-none",
        "enum-int",
        "enum-list",
        "over-max",
        "under-min",
    ],
)
def test_typed_params_refuse_the_wrong_python_type(params):
    with pytest.raises(Refused) as info:
        policy.build_url(_TYPED, "x", params)
    assert info.value.reason == policy.URL_REFUSED


def test_no_free_text_type_reaches_a_url_or_params():
    """SCU05-TEXT: a template built around load_allowlist still refuses text."""
    host = policy.Host(
        "t",
        "t.fixture.test",
        "DE",
        "T",
        ("/d/",),
        {"x": policy.Template("x", "/d/a", ("s",), {"s": {"type": "text"}})},
    )
    assert "text" not in policy._PARAM_TYPES
    with pytest.raises(Refused) as info:
        policy.build_url(host, "x", {"s": "anything"})
    assert info.value.reason == policy.URL_REFUSED


def test_typed_params_accept_their_bounds():
    assert policy.build_url(_TYPED, "x", {"n": 0}).endswith("/d/0")
    assert policy.build_url(_TYPED, "x", {"n": 5, "s": "a"}).endswith("/d/5?s=a")
    assert policy.build_url(
        ALLOW.hosts[PAGE[0]], PAGE[1], {"year": 2000, "grid": "lv"}
    ).endswith("/2000/lv.pdf")


def test_opt_in_true_is_not_one():
    assert (
        policy.switch_refusal(
            {policy.OPT_IN_ENV: "true"}, suspended=False, org_enabled=True
        )
        == policy.KEY_OPT_IN
    )


@pytest.mark.parametrize(
    "address",
    [
        "::ffff:8.8.8.8",
        "::808:808",
        "64:ff9b::808:808",
        "64:ff9b:1::808:808",
        "2002:808:808::",
        "2001:0:808:808::1",
        "100.100.100.200",
    ],
)
def test_wrapped_public_v4_refused(address):
    """The v6 forms that wrap a public v4 are refused for what they are, not for the v4 inside."""
    assert not policy.address_allowed(address)


def test_redact_url_without_a_query_is_unchanged():
    assert ledger.redact_url("https://h.test/a", KEY) == "https://h.test/a"
    assert ledger.redact_url(None, KEY) is None


@pytest.mark.parametrize(
    "url,expected",
    [
        ("https://u:p@[::1?x=1#f", "https://<userinfo>@[::1?q="),
        ("//u:p@h.test/a?x=1#f", "<userinfo>@h.test/a?q="),
    ],
    ids=["unparsable", "no-scheme"],
)
def test_redact_url_fallback_drops_userinfo_and_fragment(url, expected):
    out = ledger.redact_url(url, KEY)
    assert (
        out.startswith(expected)
        and "u:p" not in out
        and "#f" not in out
        and "x=1" not in out
    )


def test_b4_key_precedence_and_minimum_length(tmp_path, monkeypatch):
    keyfile = tmp_path / "audit.key"
    keyfile.write_text("f" * 40)
    assert (
        ledger.audit_key(
            {ledger.AUDIT_KEY_ENV: AUDIT_KEY, ledger.AUDIT_KEY_FILE_ENV: str(keyfile)}
        )
        == KEY
    )
    monkeypatch.setenv("PYPSAGUI_APP_DATA_DIR", str(tmp_path / "data"))
    assert (
        ledger.audit_key({ledger.AUDIT_KEY_ENV: AUDIT_KEY, "PYPSAGUI_DEV": "1"}) == KEY
    )
    assert not (tmp_path / "data" / ledger.AUDIT_KEY_FILE).exists()
    assert ledger.audit_key({ledger.AUDIT_KEY_ENV: "a" * 31}) is None
    assert ledger.audit_key({ledger.AUDIT_KEY_ENV: "a" * 32}) == b"a" * 32


# --- GK B (104) NOT OK @a1a06e80: P1-P7 ------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "https:u:pw@h//x?s=1",
        "https:u:pw@h//a@b//c?s=1",
        "u:pw@h//x",
        "//u:pw@h@i/x",
        "https://u:pw@[::1?s=1",
    ],
)
def test_p1_fallback_never_keeps_userinfo(url):
    out = ledger.redact_url(url, KEY)
    assert "pw" not in out and "u:" not in out and "s=1" not in out


def test_p2_cap_eff_literal_bit_21_is_cap_sys_admin(tmp_path, monkeypatch):
    monkeypatch.setattr(policy.sys, "platform", "linux")
    status = tmp_path / "status"
    status.write_text("CapEff:\t0000000000200000\n")
    facts = policy.process_facts(str(status))
    assert facts.cap_eff == 0x200000
    assert (
        policy.process_refusal(
            policy.ProcessFacts("linux", 1000, facts.cap_eff, 1000, 0, 0)
        )
        == policy.KEY_CAPABILITY
    )


def test_b1_process_facts_reads_cap_prm_and_cap_amb(tmp_path, monkeypatch):
    """Security review of #2901, finding (3): all three sets are read."""
    monkeypatch.setattr(policy.sys, "platform", "linux")
    status = tmp_path / "status"
    status.write_text(
        "CapInh:\t0000000000000000\nCapPrm:\t0000000001000000\n"
        "CapEff:\t0000000000000000\nCapAmb:\t0000000000200000\n"
    )
    facts = policy.process_facts(str(status))
    assert (facts.cap_eff, facts.cap_prm, facts.cap_amb) == (0, 1 << 24, 1 << 21)
    unprivileged = dataclasses.replace(facts, euid=1000, ruid=1000)
    assert policy.process_refusal(unprivileged) == policy.KEY_CAPABILITY
    status.write_text("CapEff:\t0000000000000000\n")
    facts = policy.process_facts(str(status))
    assert (facts.cap_prm, facts.cap_amb) == (None, None)


def test_p3_proxy_userinfo_and_query_redacted_in_the_row(org):
    attempt = ledger.record(
        org["ctx"],
        "attempt",
        KEY,
        proxy="http://u:p@px:3128/?t=1",
        egress_mode="proxy",
        sessions=org["sessions"],
    )
    row = ledger.rows_for_attempt(attempt, org["sessions"])[0]
    assert (
        row.proxy.startswith("http://<userinfo>@px:3128/?q=") and "u:p" not in row.proxy
    )


@pytest.mark.parametrize(
    "answer",
    ["192.88.99.1", "fec0::1", "3fff::1", "::ffff:8.8.8.8"],
    ids=["P4-6to4-relay", "P4-site-local", "P4-doc-v6", "P5-mapped-public"],
)
def test_p4_p5_named_ranges_refused_with_their_key(answer):
    with pytest.raises(Refused) as info:
        policy.check_addresses([answer])
    assert info.value.reason == policy.ADDRESS_REFUSED


@pytest.mark.parametrize(
    "url,reason",
    [
        (f"https://{TSO}/filesX/a.pdf", policy.URL_REFUSED),
        (f"https://{TSO}/files/a%2fb", policy.URL_REFUSED),
        (f"https://{TSO}/files/%2e/a", policy.URL_REFUSED),
        (f"https://{TSO}:0443/files/a.pdf", policy.URL_REFUSED),
        ("https://0x7f000001/files/a.pdf", policy.URL_REFUSED),
        (f"https://{REG}/tariffsX/x", policy.URL_REFUSED),
    ],
    ids=[
        "P6-prefix-boundary",
        "P6-%2f",
        "P6-%2e",
        "P6-port-0443",
        "P6-hex-v4",
        "P6-tariffsX",
    ],
)
def test_p6_boundaries_with_their_key(url, reason):
    with pytest.raises(Refused) as info:
        policy.validate_url(url, ALLOW, ALL)
    assert info.value.reason == reason


def test_p7_dev_flag_alone_is_not_local_mode():
    env = {policy.OPT_IN_ENV: "1", "PYPSAGUI_DEV": "1"}
    assert (
        policy.switch_refusal(env, suspended=False, org_enabled=False) == policy.KEY_ORG
    )


# --- mutant survivors on a1a06e80 (coordinator, from the previous driver's run) --


@pytest.mark.parametrize("text", ["1::", "2::"])
def test_m_a_reserved_v6_space_refused(text):
    assert policy.address_allowed(text) is False


@pytest.mark.parametrize(
    "url,stem",
    [("nohost/p?x=1#frag", "nohost/p?q="), ("nohost/p#f?x=1", "nohost/p?q=")],
    ids=["fragment-after-query", "fragment-before-query"],
)
def test_m_b_fallback_drops_fragment_from_output_and_hmac(url, stem):
    out = ledger.redact_url(url, KEY)
    assert out.startswith(stem) and "#" not in out and "fr" not in out
    assert out == ledger.redact_url("nohost/p?x=1", KEY)


def _params_row(org, params):
    attempt = ledger.record(
        org["ctx"], "attempt", KEY, params=params, sessions=org["sessions"]
    )
    return ledger.rows_for_attempt(attempt, org["sessions"])[0].params_json


def test_m_c_params_json_verbatim_up_to_2000_then_truncated(org):
    assert _params_row(org, {"b": 1, "a": "x"}) == '{"a": "x", "b": 1}'
    pad = 2000 - len(json.dumps({"a": ""}))
    at_cap = json.dumps({"a": "x" * pad})
    assert len(at_cap) == 2000 and _params_row(org, {"a": "x" * pad}) == at_cap
    assert _params_row(org, {"a": "x" * (pad + 1)}) == json.dumps({"truncated": True})


def test_m_d_root_prefix_maps_a_bare_host_to_target_slash():
    host = policy.Host("r", "r.fixture.test", "DE", "R", ("/",), {})
    allow = policy.Allowlist("t", {"r": host})
    valid = policy.validate_url("https://r.fixture.test", allow, frozenset({"r"}))
    assert valid.target == "/" and valid.url == "https://r.fixture.test/"


def test_m_e_preset_exc_text_is_redacted():
    rec = logging.LogRecord("t", logging.ERROR, __file__, 1, "failed", (), None)
    rec.exc_text = f"ValueError: https://{REG}/a?sig=SECRET"
    ledger.RedactQueries(KEY).filter(rec)
    assert "SECRET" not in rec.exc_text and "?q=" in rec.exc_text


# --- B9 survivors on b00bb0fe (mutants.py, both modules) -----------------------


@pytest.mark.parametrize("text", ["64:ff9b::808:808", "::808:808"])
def test_b9_v6_wrapper_of_a_public_v4_refused(text):
    # Both are `is_global` but also `is_reserved` (0000::/8) on CPython 3.12, so the
    # wrapper rule is a second layer here; this pins the refusal whichever layer holds.
    assert policy.address_allowed(text) is False


def test_b9_bracketed_host_is_an_ip_literal():
    assert policy._is_ip_literal("[::1]") is True


@pytest.mark.parametrize(
    "url,detail",
    [
        (f"https://u:p@{REG}/tariffs/a", "URL has userinfo"),
        ("https://[::1]/tariffs/a", "host is an IP literal"),
    ],
    ids=["userinfo", "bracketed"],
)
def test_b9_userinfo_and_bracketed_host_refused_by_their_own_rule(url, detail):
    with pytest.raises(Refused) as info:
        policy.validate_url(url, ALLOW, ALL)
    assert (info.value.reason, info.value.detail) == (policy.URL_REFUSED, detail)


def test_b9_fallback_keeps_the_scheme_with_empty_userinfo():
    out = ledger.redact_url("x://@[::1?a=1", KEY)
    assert out.startswith("x://<userinfo>@[::1?q=") and "a=1" not in out
