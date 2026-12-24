"""SCU 05 L4 fetch core: the security plan §11 matrix against a local TLS fixture server.

One test (or one parametrize id) per §11 row, each asserting its audit row and,
where the row says "before connecting", that nothing was resolved or dialled.
T-PARSE-* are PR4's (#2886); T-INJ-*, T-AUD-03 and the Guided text of T-OFF-01
are PR4c's; T-BUD-* are PR4b2's (GK B (104) B0).
"""

from __future__ import annotations

import gzip
import logging
import random
import socket
import ssl
import threading
import time
import tracemalloc
import zlib

import certifi
import h11
import pytest

from services.library import live_fetch as lf
from services.library import live_fetch_ledger as ledger
from services.library import live_fetch_policy as policy
from services.library.live_fetch_policy import Refused
from tests import _live_fetch_fixture as _fx
from tests._live_fetch_fixture import (
    PDF,
    PROXY,
    PUBLIC_V4,
    PUBLIC_V6,
    fetcher,
    page_target,
    redirect,
    response,
    rows,
)
from tests.test_live_fetch_policy import DNS_CASES, REG, TSO, URL_CASES

# The fixtures, bound by name so pytest finds them in this module.
pki, server, net, live = _fx.pki, _fx.server, _fx.net, _fx.live

# The §3/§4 case tables are PR4b's (GK B (104)): this matrix drives them end to
# end, adding the audit row and the zero-resolve / zero-dial assertions.
PAGE = ("fixture-regulator", "grid-tariff", {"year": 2026, "grid": "lv"})


def _page(server, reply=None):
    server.route(REG, page_target(), reply if reply is not None else response())


def _refused(call, reason, key=None):
    with pytest.raises(Refused) as info:
        call()
    assert info.value.reason == reason, info.value
    if key is not None:
        assert info.value.key == key
    return info.value


# --- §2 switches (T-OFF, B1, B4, B6) ------------------------------------------------


@pytest.mark.parametrize(
    "value",
    [None, "true", "0"],
    ids=["T-OFF-01-unset", "T-OFF-01-true", "T-OFF-01-zero"],
)
def test_off_01_deployment_opt_in(live, net, server, value):
    env = {k: v for k, v in live["env"].items() if k != policy.OPT_IN_ENV}
    if value is not None:
        env[policy.OPT_IN_ENV] = value
    _refused(
        lambda: fetcher(live, net, env=env).fetch_page(*PAGE),
        policy.DISABLED,
        policy.KEY_OPT_IN,
    )
    assert net.resolved == [] and net.dialled == []
    assert rows(live, switch_key=policy.KEY_OPT_IN, decision="refused")


def test_off_02_org_setting_default(live, net, server):
    ledger.set_org_enabled(live["org"], False, live["sessions"])
    _refused(
        lambda: fetcher(live, net).fetch_page(*PAGE), policy.DISABLED, policy.KEY_ORG
    )
    assert net.resolved == [] and net.dialled == []
    assert rows(live, switch_key=policy.KEY_ORG, detail="off at K1")


def test_off_05_deployment_kill_switch_at_runtime_k1(live, net, server):
    ledger.set_suspended(True, None, live["sessions"])
    _refused(
        lambda: fetcher(live, net).fetch_page(*PAGE),
        policy.DISABLED,
        policy.KEY_SUSPENDED,
    )
    assert net.resolved == [] and net.dialled == []
    assert rows(live, switch_key=policy.KEY_SUSPENDED, detail="off at K1")


@pytest.mark.parametrize(
    "facts,key",
    [
        (policy.ProcessFacts("linux", 0, 0), policy.KEY_ROOT),
        (
            policy.ProcessFacts("linux", 1000, 1 << policy.CAP_SYS_RESOURCE),
            policy.KEY_CAPABILITY,
        ),
        (
            policy.ProcessFacts("linux", 1000, 1 << policy.CAP_SYS_ADMIN),
            policy.KEY_CAPABILITY,
        ),
        (policy.ProcessFacts("linux", 1000, None), policy.KEY_CAPABILITY),
        (policy.ProcessFacts("win32", None, None), policy.KEY_PLATFORM),
    ],
    ids=[
        "B1-root",
        "B1-cap-sys-resource",
        "B1-cap-sys-admin",
        "B1-status-unreadable",
        "B1-platform",
    ],
)
def test_b1_k1_refuses_a_process_rlimits_do_not_bind(live, net, server, facts, key):
    _refused(
        lambda: fetcher(live, net, facts=facts).fetch_page(*PAGE), policy.DISABLED, key
    )
    assert net.resolved == [] and rows(live, switch_key=key)


def test_b1_k1_allows_an_unprivileged_process(live, net, server):
    _page(server)
    facts = policy.ProcessFacts(
        "linux", 1000, (1 << 20) | (1 << 25), 1000, 1 << 20, 1 << 25
    )  # other capabilities only
    assert fetcher(live, net, facts=facts).fetch_page(*PAGE).body == PDF


@pytest.mark.parametrize(
    "env_change",
    [
        {ledger.AUDIT_KEY_ENV: ""},
        {ledger.AUDIT_KEY_ENV: "s" * 40},
        {ledger.AUDIT_KEY_ENV: "short"},
    ],
    ids=["B4-missing", "B4-equals-secret-key", "B4-too-short"],
)
def test_b4_k1_refuses_without_an_audit_key(live, net, server, env_change):
    env = {**live["env"], **env_change}
    _refused(
        lambda: fetcher(live, net, env=env).fetch_page(*PAGE),
        policy.DISABLED,
        policy.KEY_AUDIT_KEY,
    )
    found = rows(live, switch_key=policy.KEY_AUDIT_KEY)
    assert found and found[0].url is None and net.resolved == []


def test_off_07_k2_switch_off_between_validation_and_resolve(
    live, net, server, monkeypatch
):
    original = policy.validate_url

    def validate_then_flip(*a):
        valid = original(*a)
        ledger.set_org_enabled(live["org"], False, live["sessions"])
        return valid

    monkeypatch.setattr(policy, "validate_url", validate_then_flip)
    _refused(
        lambda: fetcher(live, net).fetch_page(*PAGE), policy.DISABLED, policy.KEY_ORG
    )
    assert net.resolved == [] and rows(
        live, detail="off at K2", switch_key=policy.KEY_ORG
    )


def test_off_08_k3_switch_off_between_resolve_and_connect(live, net, server):
    resolve = net.resolver

    def resolve_then_flip(host):
        ledger.set_suspended(True, None, live["sessions"])
        return resolve(host)

    net.resolver = resolve_then_flip
    _refused(
        lambda: fetcher(live, net).fetch_page(*PAGE),
        policy.DISABLED,
        policy.KEY_SUSPENDED,
    )
    assert net.dialled == [] and rows(live, detail="off at K3")


def test_off_09_k5_switch_off_between_redirect_hops(live, net, server, monkeypatch):
    _page(server, redirect(f"https://{TSO}/files/b.pdf"))
    original, calls = policy.validate_url, []

    def flip_on_second(*a):
        calls.append(a[0])
        if len(calls) == 2:
            ledger.set_org_enabled(live["org"], False, live["sessions"])
        return original(*a)

    monkeypatch.setattr(policy, "validate_url", flip_on_second)
    _refused(
        lambda: fetcher(live, net).fetch_page(*PAGE), policy.DISABLED, policy.KEY_ORG
    )
    assert net.resolved == [REG] and len(server.requests) == 1
    assert rows(live, detail="off at K5", hop=1)


def test_off_03_k6_org_switch_off_between_page_and_attachment(live, net, server):
    _page(server)
    f = fetcher(live, net)
    f.fetch_page(*PAGE)
    ledger.set_org_enabled(live["org"], False, live["sessions"])
    _refused(
        lambda: f.fetch_attachment(f"https://{TSO}/files/a.pdf"),
        policy.DISABLED,
        policy.KEY_ORG,
    )
    assert net.resolved == [REG] and rows(live, detail="off at K6")


def _two_chunks(live, flip):
    def reply(tls):
        body = PDF + b"y" * 4000
        head = response(body).split(b"\r\n\r\n")[0] + b"\r\n\r\n"
        tls.sendall(head + body[:100])
        time.sleep(0.3)
        flip()
        time.sleep(0.1)
        tls.sendall(body[100:])

    return reply


@pytest.mark.parametrize("which", ["org", "deployment"], ids=["T-OFF-04", "T-OFF-06"])
def test_off_04_06_k4_switch_off_mid_stream_read_fresh(live, net, server, which):
    s = live["sessions"]
    flip = (
        (lambda: ledger.set_org_enabled(live["org"], False, s))
        if which == "org"
        else (lambda: ledger.set_suspended(True, None, s))
    )
    _page(server, _two_chunks(live, flip))
    key = policy.KEY_ORG if which == "org" else policy.KEY_SUSPENDED
    _refused(lambda: fetcher(live, net).fetch_page(*PAGE), policy.DISABLED, key)
    aborted = rows(live, decision="aborted", switch_key=key)
    assert aborted and aborted[0].body_sha256 is None
    assert rows(live, decision="attempt", attempt_id=aborted[0].attempt_id)


def test_local_mode_keys_on_the_explicit_flag_only(live, net, server):
    _page(server)
    ledger.set_org_enabled(live["org"], False, live["sessions"])
    env = {**live["env"], policy.LOCAL_MODE_ENV: "1"}
    assert fetcher(live, net, env=env).fetch_page(*PAGE).body == PDF
    _refused(
        lambda: fetcher(live, net).fetch_page(*PAGE), policy.DISABLED, policy.KEY_ORG
    )


# --- §3 URLs (T-URL) ----------------------------------------------------------------


@pytest.mark.parametrize(
    "url,reason", [c[1:] for c in URL_CASES], ids=[c[0] for c in URL_CASES]
)
def test_url_refused_before_resolving(live, net, server, url, reason):
    _page(server)
    f = fetcher(live, net)
    f.fetch_page(*PAGE)
    _refused(lambda: f.fetch_attachment(url), reason)
    assert net.resolved == [REG] and len(net.dialled) == 1
    row = rows(live, reason=reason, hop=0, decision="refused")
    assert row and "pw" not in (row[0].url or "")


def test_url_13_trailing_dot_and_upper_case_accepted(live, net, server):
    _page(server)
    server.route(TSO, "/files/a.pdf", response())
    f = fetcher(live, net)
    f.fetch_page(*PAGE)
    doc = f.fetch_attachment("https://DATA.TSO.Fixture.Test./files/a.pdf")
    assert doc.body == PDF and doc.url == f"https://{TSO}/files/a.pdf"
    assert server.requests[-1][0] == TSO and rows(live, host=TSO, decision="allowed")


@pytest.mark.parametrize(
    "params",
    [
        {"year": "2026", "grid": "lv"},
        {"year": True, "grid": "lv"},
        {"year": 1999, "grid": "lv"},
        {"year": 2026, "grid": "../lv"},
        {"year": 2026, "grid": "lv", "from": "2026-13-01"},
        {"year": 2026, "grid": "lv", "q": "x" * 65},
        {"year": 2026},
        {"year": 2026, "grid": "lv", "extra": 1},
    ],
    ids=[
        "T-URL-18-text-in-int",
        "T-URL-18-bool",
        "T-URL-18-range",
        "T-URL-18-path-in-enum",
        "T-URL-18-date",
        "T-URL-18-text-long",
        "T-URL-18-missing",
        "T-URL-18-unknown",
    ],
)
def test_url_18_param_failing_its_type_never_sent(live, net, server, params):
    _refused(
        lambda: fetcher(live, net).fetch_page(
            "fixture-regulator", "grid-tariff", params
        ),
        policy.URL_REFUSED,
    )
    assert net.resolved == [] and rows(
        live, reason=policy.URL_REFUSED, template_id="grid-tariff"
    )


def test_url_18_unknown_host_or_template(live, net, server):
    _refused(
        lambda: fetcher(live, net).fetch_page("nope", "grid-tariff", {}),
        policy.HOST_NOT_ALLOWED,
    )
    _refused(
        lambda: fetcher(live, net).fetch_page("fixture-regulator", "nope", {}),
        policy.URL_REFUSED,
    )
    assert net.resolved == []


def test_url_19_reserved_characters_escaped_in_their_slot(live, net, server):
    target = page_target() + "?q=a%2Fb%3Fc%23d%26e%3Df&from=2026-01-01"
    server.route(REG, target, response())
    params = {"year": 2026, "grid": "lv", "q": "a/b?c#d&e=f", "from": "2026-01-01"}
    fetcher(live, net).fetch_page("fixture-regulator", "grid-tariff", params)
    assert server.requests[-1][1] == target


def test_country_template_and_unenabled_host(live, net, server):
    server.route(REG, "/docs/DE/index.html", response(b"<html></html>", "text/html"))
    assert (
        fetcher(live, net)
        .fetch_page("fixture-regulator", "country-page", {"country": "DE"})
        .body
    )
    _refused(
        lambda: fetcher(live, net).fetch_page(
            "fixture-regulator", "country-page", {"country": "de"}
        ),
        policy.URL_REFUSED,
    )
    ledger.save_org_hosts(
        live["ctx"], ["fixture-tso"], live["allow"], b"k" * 40, live["sessions"]
    )
    _refused(lambda: fetcher(live, net).fetch_page(*PAGE), policy.HOST_NOT_ALLOWED)


# --- §4 DNS (T-DNS, B7) -------------------------------------------------------------


@pytest.mark.parametrize(
    "answer", [c[1] for c in DNS_CASES], ids=[c[0] for c in DNS_CASES]
)
def test_dns_refuses_any_non_global_answer_without_a_socket(live, net, server, answer):
    net.answers[REG] = answer
    _refused(lambda: fetcher(live, net).fetch_page(*PAGE), policy.ADDRESS_REFUSED)
    assert net.dialled == [] and rows(
        live, reason=policy.ADDRESS_REFUSED, decision="refused"
    )


def test_dns_02_rebinding_socket_goes_to_the_pinned_ip(live, net, server):
    _page(server)
    net.answers[REG] = [[PUBLIC_V4], ["127.0.0.1"]]
    doc = fetcher(live, net).fetch_page(*PAGE)
    assert net.resolved == [REG] and [d[:2] for d in net.dialled] == [(PUBLIC_V4, 443)]
    assert (
        rows(live, decision="allowed", attempt_id=doc.attempt_id)[0].pinned_ip
        == PUBLIC_V4
    )


def test_b7_redirect_to_a_host_resolving_private_refused_at_that_hop(live, net, server):
    _page(server, redirect(f"https://{TSO}/files/a.pdf"))
    net.answers[TSO] = ["10.1.2.3"]
    _refused(lambda: fetcher(live, net).fetch_page(*PAGE), policy.ADDRESS_REFUSED)
    assert (
        net.resolved == [REG, TSO]
        and len(net.dialled) == 1
        and rows(live, hop=1, decision="refused")
    )


# --- §5 redirects (T-RED) -----------------------------------------------------------


def test_red_01_off_list_at_hop_1(live, net, server):
    _page(server, redirect("https://evil.test/files/a.pdf"))
    _refused(lambda: fetcher(live, net).fetch_page(*PAGE), lf.REDIRECT)
    assert (
        len(server.requests) == 1
        and net.resolved == [REG]
        and rows(live, hop=1, reason=lf.REDIRECT)
    )


def test_red_02_off_list_at_hop_2_hop_1_audited(live, net, server):
    _page(server, redirect(f"https://{TSO}/files/b.pdf"))
    server.route(TSO, "/files/b.pdf", redirect("https://evil.test/x"))
    _refused(lambda: fetcher(live, net).fetch_page(*PAGE), lf.REDIRECT)
    assert len(server.requests) == 2 and rows(
        live, hop=1, decision="allowed", detail="redirect"
    )
    assert rows(live, hop=2, reason=lf.REDIRECT)


def test_red_03_off_list_at_hop_3(live, net, server):
    _page(server, redirect("/tariffs/b"))
    server.route(REG, "/tariffs/b", redirect(f"https://{TSO}/files/c"))
    server.route(TSO, "/files/c", redirect(f"https://{TSO}:8443/files/d"))
    _refused(lambda: fetcher(live, net).fetch_page(*PAGE), lf.REDIRECT)
    assert len(server.requests) == 3 and rows(live, hop=3, reason=lf.REDIRECT)


def test_red_04_redirect_to_http(live, net, server):
    _page(server, redirect(f"http://{REG}/tariffs/b", "301 Moved Permanently"))
    _refused(lambda: fetcher(live, net).fetch_page(*PAGE), lf.REDIRECT)
    assert len(server.requests) == 1


def test_red_05_fourth_hop_refused_and_three_followed(live, net, server):
    _page(server, redirect("/tariffs/1", "307 Temporary Redirect"))
    for i in (1, 2):
        server.route(
            REG,
            f"/tariffs/{i}",
            redirect(f"/tariffs/{i + 1}", "308 Permanent Redirect"),
        )
    server.route(REG, "/tariffs/3", redirect("/tariffs/4", "303 See Other"))
    _refused(lambda: fetcher(live, net).fetch_page(*PAGE), lf.REDIRECT)
    assert len(server.requests) == 4 and rows(live, hop=4, reason=lf.REDIRECT)
    server.route(REG, "/tariffs/3", response())
    assert fetcher(live, net).fetch_page(*PAGE).hops == 3


def test_red_06_redirect_loop(live, net, server):
    _page(server, redirect("/tariffs/b"))
    server.route(REG, "/tariffs/b", redirect(page_target()))
    exc = _refused(lambda: fetcher(live, net).fetch_page(*PAGE), lf.REDIRECT)
    assert "loop" in exc.detail and len(server.requests) == 2


def test_red_other_status_is_not_followed(live, net, server):
    _page(
        server, response(b"", None, "300 Multiple Choices", ("Location: /tariffs/b",))
    )
    _refused(lambda: fetcher(live, net).fetch_page(*PAGE), lf.UPSTREAM)


# --- §7 TLS and proxy (T-TLS, T-PROXY) -----------------------------------------------


@pytest.mark.parametrize(
    "cert", ["self", "wrong", "expired"], ids=["T-TLS-01", "T-TLS-02", "W2-expired"]
)
def test_tls_refused(live, net, server, cert):
    _page(server)
    server.cert = cert
    _refused(lambda: fetcher(live, net).fetch_page(*PAGE), lf.TLS_FAILED)
    assert rows(live, reason=lf.TLS_FAILED) and server.requests == []


def test_tls_without_the_ca_file_refused(live, net, server):
    _page(server)
    env = {k: v for k, v in live["env"].items() if k != lf.CA_FILE_ENV}
    _refused(lambda: fetcher(live, net, env=env).fetch_page(*PAGE), lf.TLS_FAILED)


def test_proxy_01_ambient_proxy_ignored(live, net, server, monkeypatch):
    _page(server)
    ambient = {
        "HTTPS_PROXY": "http://proxy.internal:3128",
        "HTTP_PROXY": "http://proxy.internal:3128",
        "NO_PROXY": "*",
        "SSL_CERT_FILE": "/nonexistent",
    }
    for k, v in ambient.items():
        monkeypatch.setenv(k, v)
    fetcher(live, net, env={**live["env"], **ambient}).fetch_page(*PAGE)
    assert [d[:2] for d in net.dialled] == [(PUBLIC_V4, 443)] and server.connects == []


def test_proxy_mode_tunnels_connect_host(live, net, server):
    _page(server)
    env = {**live["env"], lf.PROXY_ENV: "http://proxy.internal:3128"}
    doc = fetcher(live, net, env=env).fetch_page(*PAGE)
    assert (
        server.connects == [f"CONNECT {REG}:443 HTTP/1.1".encode()]
        and net.dialled[0][:2] == PROXY
    )
    row = rows(live, attempt_id=doc.attempt_id, decision="allowed")[0]
    assert (row.egress_mode, row.pinned_ip, row.proxy) == (
        "proxy",
        None,
        "http://proxy.internal:3128",
    )


@pytest.mark.parametrize(
    "proxy",
    [
        "http://down.internal:3128",
        "https://proxy.internal:3128",
        "http://u:p@proxy.internal:3128",
    ],
    ids=["T-PROXY-02", "T-PROXY-02-scheme", "T-PROXY-02-userinfo"],
)
def test_proxy_02_unreachable_fails_closed(live, net, server, proxy):
    _page(server)
    _refused(
        lambda: fetcher(live, net, env={**live["env"], lf.PROXY_ENV: proxy}).fetch_page(
            *PAGE
        ),
        lf.UPSTREAM,
    )
    assert all(d[0] not in (PUBLIC_V4, PUBLIC_V6) for d in net.dialled)
    assert rows(live, egress_mode="proxy", reason=lf.UPSTREAM)


def test_proxy_02_refused_tunnel_fails_closed(live, net, server):
    _page(server)
    server.proxy_reply = b"HTTP/1.1 403 Forbidden\r\n\r\n"
    _refused(
        lambda: fetcher(
            live, net, env={**live["env"], lf.PROXY_ENV: "http://proxy.internal:3128"}
        ).fetch_page(*PAGE),
        lf.UPSTREAM,
    )
    assert [d[:2] for d in net.dialled] == [PROXY]


def test_proxy_03_private_answer_refused_before_connect(live, net, server):
    net.answers[REG] = ["10.0.0.5"]
    env = {**live["env"], lf.PROXY_ENV: "http://proxy.internal:3128"}
    _refused(
        lambda: fetcher(live, net, env=env).fetch_page(*PAGE), policy.ADDRESS_REFUSED
    )
    assert (
        net.dialled == [] and server.connects == [] and rows(live, egress_mode="proxy")
    )


# --- §6 size, encoding, type and time (T-SIZE, T-TYPE, T-TIME, B3) -----------------------

SMALL = lf.Limits(
    connect_timeout=1,
    read_timeout=1,
    doc_wall=3,
    fetch_wall=6,
    doc_bytes=1000,
    header_bytes=2048,
    header_fields=20,
)


def test_size_01_content_length_over_the_cap_refused_before_reading(live, net, server):
    _page(server, response(PDF + b"x" * 5000))
    _refused(lambda: fetcher(live, net, limits=SMALL).fetch_page(*PAGE), lf.TOO_LARGE)
    assert rows(live, reason=lf.TOO_LARGE, decision="refused", bytes_read=None)


def test_size_02_no_length_body_over_the_cap_cut(live, net, server):
    _page(server, response(PDF + b"x" * 5000, length=False))
    _refused(lambda: fetcher(live, net, limits=SMALL).fetch_page(*PAGE), lf.TOO_LARGE)
    assert rows(live, reason=lf.TOO_LARGE, decision="cut")


def test_size_03_gzip_bomb_cut_at_the_decoded_cap(live, net, server):
    bomb = gzip.compress(PDF + b"\0" * 2_000_000)
    _page(server, response(bomb, headers=("Content-Encoding: gzip",)))
    assert len(bomb) < 5000  # one read: only max_length keeps 2 MB out of memory
    limits = lf.Limits(doc_bytes=5000)
    tracemalloc.start()
    try:
        _refused(
            lambda: fetcher(live, net, limits=limits).fetch_page(*PAGE), lf.TOO_LARGE
        )
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert peak < 1_000_000
    assert rows(live, reason=lf.TOO_LARGE, decision="cut")


def test_size_03_gzip_under_the_cap_decoded(live, net, server):
    _page(server, response(gzip.compress(PDF), headers=("Content-Encoding: gzip",)))
    assert fetcher(live, net, limits=SMALL).fetch_page(*PAGE).body == PDF


@pytest.mark.parametrize(
    "headers",
    [("X-Big: " + "a" * 3000,), tuple(f"X-{i}: v" for i in range(25))],
    ids=["T-SIZE-04-bytes", "T-SIZE-04-fields"],
)
def test_size_04_headers_over_the_cap(live, net, server, headers):
    _page(server, response(headers=headers))
    _refused(lambda: fetcher(live, net, limits=SMALL).fetch_page(*PAGE), lf.TOO_LARGE)
    assert rows(live, reason=lf.TOO_LARGE)


def test_size_05_sixth_attachment_refused(live, net, server):
    _page(server)
    server.route(TSO, "/files/a.pdf", response())
    f = fetcher(live, net)
    f.fetch_page(*PAGE)
    for _ in range(5):
        f.fetch_attachment(f"https://{TSO}/files/a.pdf")
    exc = _refused(
        lambda: f.fetch_attachment(f"https://{TSO}/files/a.pdf"), lf.TOO_LARGE
    )
    assert exc.detail == "attachment limit" and len(server.requests) == 6


def test_size_fetch_byte_cap_spans_attachments(live, net, server):
    _page(server)
    server.route(TSO, "/files/a.pdf", response())
    f = fetcher(live, net, limits=lf.Limits(fetch_bytes=len(PDF) * 2 + 10))
    f.fetch_page(*PAGE)
    f.fetch_attachment(f"https://{TSO}/files/a.pdf")
    _refused(lambda: f.fetch_attachment(f"https://{TSO}/files/a.pdf"), lf.TOO_LARGE)


@pytest.mark.parametrize(
    "headers",
    [
        ("Content-Encoding: br",),
        ("Content-Encoding: deflate",),
        ("Content-Encoding: gzip, gzip",),
        ("Content-Encoding: gzip", "Content-Encoding: gzip"),
        ("Content-Encoding: zstd",),
    ],
    ids=[
        "T-SIZE-06",
        "T-SIZE-07",
        "T-SIZE-08-stacked",
        "T-SIZE-08-two-headers",
        "T-SIZE-06-zstd",
    ],
)
def test_size_06_08_encoding_refused(live, net, server, headers):
    _page(server, response(gzip.compress(PDF), headers=headers))
    _refused(lambda: fetcher(live, net).fetch_page(*PAGE), lf.ENCODING)
    assert rows(live, reason=lf.ENCODING)


def test_size_08_concatenated_gzip_members_refused(live, net, server):
    _page(
        server,
        response(
            gzip.compress(PDF) + gzip.compress(b"x"),
            headers=("Content-Encoding: gzip",),
        ),
    )
    f, out = fetcher(live, net), []

    def run():
        try:
            f.fetch_page(*PAGE)
        except Refused as refusal:
            out.append(refusal)

    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    worker.join(10)  # a decode loop that spins fails here, not at the job timeout
    assert not worker.is_alive(), "decode loop did not stop on a second member"
    assert [(r.reason, r.detail) for r in out] == [(lf.ENCODING, "stacked gzip")]


@pytest.mark.parametrize(
    "body,ctype",
    [
        (b"<html>hi</html>", "application/pdf"),
        (PDF, "text/html"),
        (b"{}", "image/png"),
        (PDF, None),
        (b"a,b\n", lf.XLSX),
        (b"<html>", "application/json"),
        (b"<html>", "text/csv"),
    ],
    ids=[
        "T-TYPE-01",
        "T-TYPE-pdf-as-html",
        "T-TYPE-not-allowed",
        "T-TYPE-missing",
        "T-TYPE-xlsx",
        "T-TYPE-json",
        "T-TYPE-csv",
    ],
)
def test_type_01_declared_type_and_bytes_must_agree(live, net, server, body, ctype):
    _page(server, response(body, ctype))
    _refused(lambda: fetcher(live, net).fetch_page(*PAGE), lf.CONTENT_TYPE)
    assert rows(live, reason=lf.CONTENT_TYPE)


@pytest.mark.parametrize(
    "body,ctype",
    [
        (b"a,b\n1,2\n", "text/csv"),
        (b' {"a": 1}', "application/json"),
        (b"PK\x03\x04rest", lf.XLSX),
        (b"\xef\xbb\xbf<!doctype html>", "text/html; charset=utf-8"),
    ],
)
def test_type_allowed_types_accepted(live, net, server, body, ctype):
    _page(server, response(body, ctype))
    assert fetcher(live, net).fetch_page(*PAGE).body == body


def test_time_01_slow_connect(live, net, server):
    def slow(address, port, timeout):
        assert timeout <= 1
        raise TimeoutError

    net.on_dial = slow
    _refused(lambda: fetcher(live, net).fetch_page(*PAGE), lf.TIMEOUT)
    assert rows(live, reason=lf.TIMEOUT)


def test_time_02_slow_drip_under_read_timeout_over_wall_clock(live, net, server):
    body = PDF + b"x" * 300  # about 50 s of dripping, far over the bound below

    def drip(tls):
        tls.sendall(response(body).split(b"\r\n\r\n")[0] + b"\r\n\r\n")
        for byte in body:
            tls.sendall(bytes([byte]))
            time.sleep(0.1)

    _page(server, drip)
    started = time.monotonic()
    _refused(
        lambda: fetcher(
            live, net, limits=lf.Limits(read_timeout=1, doc_wall=1.0)
        ).fetch_page(*PAGE),
        lf.TIMEOUT,
    )
    assert time.monotonic() - started < 10 and rows(live, reason=lf.TIMEOUT)


def test_time_03_redirect_chain_over_the_document_wall(live, net, server):
    def slow_redirect(location):
        def reply(tls):
            time.sleep(0.5)
            tls.sendall(redirect(location))

        return reply

    _page(server, slow_redirect("/tariffs/1"))
    server.route(REG, "/tariffs/1", slow_redirect("/tariffs/2"))
    server.route(REG, "/tariffs/2", slow_redirect("/tariffs/3"))
    _refused(
        lambda: fetcher(
            live, net, limits=lf.Limits(read_timeout=1, doc_wall=1.2)
        ).fetch_page(*PAGE),
        lf.TIMEOUT,
    )
    assert len(server.requests) <= 3


def test_b3_chunked_and_unframed_bodies_accepted(live, net, server):
    chunked = b"HTTP/1.1 200 OK\r\nContent-Type: application/pdf\r\nTransfer-Encoding: chunked\r\n\r\n"
    chunked += (
        b"".join(b"%x\r\n%s\r\n" % (len(p), p) for p in (PDF[:50], PDF[50:]))
        + b"0\r\n\r\n"
    )
    _page(server, chunked)
    assert fetcher(live, net).fetch_page(*PAGE).body == PDF
    _page(server, response(length=False))
    assert fetcher(live, net).fetch_page(*PAGE).body == PDF


@pytest.mark.parametrize(
    "raw",
    [
        response(headers=("Transfer-Encoding: chunked",)),
        response(headers=(f"Content-Length: {len(PDF)}",)),
        response(headers=(f"Content-Length: {len(PDF) + 1}",)),
        b"HTTP/1.1 100 Continue\r\n\r\n" + response(),
        b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: h2c\r\nConnection: Upgrade\r\n\r\n",
        b"HTTP/1.1 500 Oops\r\nContent-Length: 0\r\n\r\n",
        b"garbage\r\n\r\n",
    ],
    ids=[
        "B3-length-and-chunked",
        "B3-two-lengths-equal",
        "B3-two-lengths-differ",
        "B3-1xx",
        "B3-upgrade",
        "B3-status",
        "B3-malformed",
    ],
)
def test_b3_ambiguous_or_informational_responses_refused(live, net, server, raw):
    _page(server, raw)
    _refused(lambda: fetcher(live, net).fetch_page(*PAGE), lf.UPSTREAM)


def test_request_carries_no_credentials(live, net, server):
    _page(server)
    fetcher(live, net).fetch_page(*PAGE)
    sent = server.requests[0][2]
    assert (
        sent["user-agent"] == lf.USER_AGENT
        and sent["accept-encoding"] == "gzip, identity"
    )
    assert not {"cookie", "authorization", "referer", "proxy-authorization"} & set(sent)


# --- §8 audit (T-AUD, B5) -----------------------------------------------------------


def test_b5_attempt_row_committed_before_the_socket(live, net, server):
    seen = []
    net.on_dial = lambda *a: seen.append(rows(live, decision="attempt"))
    _page(server)
    doc = fetcher(live, net).fetch_page(*PAGE)
    assert (
        seen[0]
        and seen[0][0].attempt_id == doc.attempt_id
        and seen[0][0].pinned_ip == PUBLIC_V4
    )


def test_b5_raise_at_connect_finds_the_attempt_row(live, net, server):
    def boom(*a):
        raise ConnectionResetError

    net.on_dial = boom
    _refused(lambda: fetcher(live, net).fetch_page(*PAGE), lf.UPSTREAM)
    refused = rows(live, decision="refused")[0]
    assert rows(live, decision="attempt", attempt_id=refused.attempt_id)


def _failing(monkeypatch, decision):
    original = ledger.record

    def record(ctx, d, *a, **kw):
        if d == decision:
            raise ledger.AuditFailed("x")
        return original(ctx, d, *a, **kw)

    monkeypatch.setattr(ledger, "record", record)


def test_aud_01_attempt_write_fails_no_socket(live, net, server, monkeypatch):
    _page(server)
    _failing(monkeypatch, "attempt")
    _refused(lambda: fetcher(live, net).fetch_page(*PAGE), ledger.AUDIT_FAILED)
    assert net.dialled == []


def test_aud_02_outcome_write_fails_result_discarded(live, net, server, monkeypatch):
    _page(server)
    _failing(monkeypatch, "allowed")
    _refused(lambda: fetcher(live, net).fetch_page(*PAGE), ledger.AUDIT_FAILED)
    assert len(net.dialled) == 1


def test_aud_refusal_write_fails_still_refuses(live, net, server, monkeypatch):
    _failing(monkeypatch, "refused")
    ledger.set_suspended(True, None, live["sessions"])
    _refused(lambda: fetcher(live, net).fetch_page(*PAGE), ledger.AUDIT_FAILED)
    assert net.resolved == []


def test_aud_04_signed_query_hashed_in_rows_and_logs(live, net, server, caplog):
    secret = "SIGsecret123"
    target = page_target() + "?q=all"
    server.route(REG, target, redirect(f"https://{TSO}/files/a.pdf?token={secret}"))
    server.route(TSO, f"/files/a.pdf?token={secret}", response())
    with caplog.at_level(logging.INFO, logger=lf.__name__):
        doc = fetcher(live, net).fetch_page(
            "fixture-regulator",
            "grid-tariff",
            {"year": 2026, "grid": "lv", "q": "all"},
        )
        lf.logger.info("fetched %s", f"https://{TSO}/files/a.pdf?token={secret}")
    found = rows(live)
    assert len(found) == 4 and all(secret not in (r.url or "") for r in found)
    assert all("?q=" in r.url for r in found if r.decision != "refused")
    assert doc.url.startswith(f"https://{TSO}/files/a.pdf?q=") and secret not in doc.url
    assert secret not in caplog.text and "?q=" in caplog.text
    assert '"q": "all"' in (
        found[0].params_json or ""
    )  # server-made typed params, plan §8


def test_aud_05_no_body_header_value_or_credential_in_any_row(live, net, server):
    marker = b"%PDF-1.7 BODYMARKER"
    _page(
        server,
        response(marker, headers=("Set-Cookie: sid=COOKIEVAL", "X-Secret: HEADERVAL")),
    )
    fetcher(live, net).fetch_page(*PAGE)
    for row in rows(live):
        text = " ".join(str(getattr(row, c.name)) for c in row.__table__.columns)
        assert not any(
            s in text for s in ("BODYMARKER", "COOKIEVAL", "HEADERVAL", "k" * 40)
        )


# --- PR4b1: the shared tables at a redirect hop (B7), charset, limits, redaction ----------

# A Location header is one line: a case whose raw URL holds CR, LF or a space
# cannot travel in one and is driven at hop 0 only (above). GK B (105) W7.
_HOP1_SKIP = ["T-URL-crlf"]
_HOP1_URLS = [c for c in URL_CASES if c[0] not in _HOP1_SKIP]


def test_w7_hop1_skips_are_only_cases_that_cannot_be_a_header():
    raw = {c[0]: c[1] for c in URL_CASES}
    assert all(i in raw and any(ch in raw[i] for ch in " \r\n") for i in _HOP1_SKIP)
    assert [i for i, u in raw.items() if any(ch in u for ch in " \r\n")] == _HOP1_SKIP


@pytest.mark.parametrize(
    "url,reason", [c[1:] for c in _HOP1_URLS], ids=[c[0] for c in _HOP1_URLS]
)
def test_b7_url_cases_refused_at_a_redirect_hop(live, net, server, url, reason):
    _page(server, redirect(url))
    refusal = _refused(lambda: fetcher(live, net).fetch_page(*PAGE), lf.REDIRECT)
    assert reason in refusal.detail
    assert net.resolved == [REG] and len(net.dialled) == 1 and len(server.requests) == 1
    assert rows(live, hop=0, decision="allowed") and rows(
        live, hop=1, reason=lf.REDIRECT, decision="refused"
    )


@pytest.mark.parametrize(
    "answer", [c[1] for c in DNS_CASES], ids=[c[0] for c in DNS_CASES]
)
def test_b7_dns_cases_refused_at_a_redirect_hop(live, net, server, answer):
    _page(server, redirect(f"https://{TSO}/files/a.pdf"))
    net.answers[TSO] = answer
    _refused(lambda: fetcher(live, net).fetch_page(*PAGE), policy.ADDRESS_REFUSED)
    assert net.resolved == [REG, TSO] and len(net.dialled) == 1
    assert rows(live, hop=1, reason=policy.ADDRESS_REFUSED, decision="refused")
    assert not rows(live, hop=1, decision="attempt")


@pytest.mark.parametrize(
    "ctype,charset",
    [
        ("text/html", None),
        ("text/html; charset=ISO-8859-1", "iso-8859-1"),
        ('text/html;charset="utf-8"', "utf-8"),
        ("text/html; charset=a b", None),
        ("text/html; charset=" + "x" * 41, None),
        ("text/html; charset=", None),
        ("text/html; foo=bar; charset=windows-1252", "windows-1252"),
    ],
)
def test_content_type_charset_passed_on(live, net, server, ctype, charset):
    _page(server, response(b"<html></html>", ctype))
    doc = fetcher(live, net).fetch_page(*PAGE)
    assert doc.content_type == "text/html" and doc.charset == charset
    assert rows(live, decision="allowed")[0].content_type == "text/html"


def test_security_constants_pinned_by_literals():
    assert lf.REDIRECTS == (301, 302, 303, 307, 308)
    assert lf.CONTENT_TYPES == (
        "text/html",
        "application/pdf",
        "text/csv",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "application/json",
    )
    assert lf.USER_AGENT == "PyPSA-Studio-live-fetch/1"
    assert (
        lf.CA_FILE_ENV == "PYPSA_GUI_LIVE_FETCH_CA_FILE"
        and lf.PROXY_ENV == "PYPSA_GUI_LIVE_FETCH_PROXY"
    )
    assert lf.Limits() == lf.Limits(
        connect_timeout=5.0,
        read_timeout=10.0,
        doc_wall=30.0,
        fetch_wall=90.0,
        header_bytes=32768,
        header_fields=100,
        doc_bytes=10485760,
        fetch_bytes=26214400,
        attachments=5,
        redirects=3,
    )


def test_doc_cap_is_within_the_parser_input_cap():
    from services.library import live_parse

    assert lf.Limits().doc_bytes <= min(live_parse.INPUT_MAX.values())
    with pytest.raises(ValueError, match="input cap"):
        lf.Limits.from_env(
            {"PYPSA_GUI_LIVE_FETCH_DOC_BYTES": str(10 * 1024 * 1024 + 1)}
        )
    assert (
        lf.Limits.from_env({"PYPSA_GUI_LIVE_FETCH_DOC_BYTES": "1000"}).doc_bytes == 1000
    )


@pytest.mark.parametrize(
    "name,value",
    [
        ("CONNECT_TIMEOUT", "0"),
        ("READ_TIMEOUT", "-1"),
        ("DOC_WALL", "nan"),
        ("FETCH_WALL", "inf"),
        ("FETCH_BYTES", "0"),
        ("ATTACHMENTS", "-5"),
        ("REDIRECTS", "4"),
        ("HEADER_FIELDS", "x"),
    ],
)
def test_limits_from_env_refuse_bad_values(name, value):
    with pytest.raises(ValueError):
        lf.Limits.from_env({f"PYPSA_GUI_LIVE_FETCH_{name}": value})


def test_k1_is_policy_k1_refusal(live, net, server, monkeypatch):
    seen = {}

    def k1(env, **kw):
        seen.update(kw)
        return "probe_key"

    monkeypatch.setattr(policy, "k1_refusal", k1)
    _refused(lambda: fetcher(live, net).fetch_page(*PAGE), policy.DISABLED, "probe_key")
    assert (
        seen["has_audit_key"] is True
        and seen["org_enabled"] is True
        and seen["suspended"] is False
    )
    assert net.resolved == [] and rows(live, switch_key="probe_key", decision="refused")


_SECRETS = ("pw123", "tok456", "alice")


def test_ledger_row_redacts_detail_and_every_text_field(live):
    """Security review of #2901, finding (1): no secret substring in any text column."""
    key = b"k" * 40
    dirty = "see https://alice:pw123@x.test/a?sig=tok456 and alice:pw123@y.test/b"
    attempt = ledger.record(
        live["ctx"],
        "refused",
        key,
        url=f"https://alice:pw123@{TSO}/a?sig=tok456",
        hop=1,
        detail=dirty,
        host=f"alice:pw123@{TSO}",
        template_id="alice@t",
        reason="tok456@r",
        switch_key="alice@k",
        content_type="pw123@text/html",
        allowlist_version="alice@v",
        pinned_ip="alice@1.2.3.4",
        proxy="http://alice:pw123@proxy.test:3128/?tok456",
        sessions=live["sessions"],
    )
    (row,) = ledger.rows_for_attempt(attempt, live["sessions"])
    texts = [getattr(row, c.name) for c in row.__table__.columns]
    texts = [t for t in texts if isinstance(t, str)]
    assert texts and not [t for t in texts for s in _SECRETS if s in t]
    assert row.detail.endswith("y.test/b") and row.host == f"<userinfo>@{TSO}"
    assert (
        ledger._redact_text(None, key) is None
        and ledger._redact_text("plain", key) == "plain"
    )


# --- GK B (105) W1–W8 and the security review's A–I --------------------------------


def test_w1_ambient_ca_proxy_and_netrc_ignored(live, net, server, monkeypatch, pki):
    """SSL_CERT_FILE names the test CA, but only certifi + the CA-file setting count."""
    _page(server)
    for k, v in {
        "SSL_CERT_FILE": str(pki["ca"]),
        "SSL_CERT_DIR": str(pki["ca"].parent),
        "HTTPS_PROXY": "http://proxy.internal:3128",
        "NO_PROXY": "*",
    }.items():
        monkeypatch.setenv(k, v)
    env = {k: v for k, v in live["env"].items() if k != lf.CA_FILE_ENV}
    _refused(lambda: fetcher(live, net, env=env).fetch_page(*PAGE), lf.TLS_FAILED)
    assert [d[:2] for d in net.dialled] == [(PUBLIC_V4, 443)] and server.connects == []
    assert rows(live, reason=lf.TLS_FAILED, decision="refused")


def test_w1_tls_context_pinned_by_literals(live, net, pki):
    ctx = fetcher(live, net)._tls_context()
    assert ctx.check_hostname is True and ctx.verify_mode == ssl.CERT_REQUIRED
    assert ctx.minimum_version == ssl.TLSVersion.TLSv1_2
    only = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    only.load_verify_locations(cafile=certifi.where())
    only.load_verify_locations(cafile=str(pki["ca"]))
    assert ctx.cert_store_stats() == only.cert_store_stats()  # no default paths


def test_a_alpn_is_http11_and_sni_is_the_canonical_host(live, net, server):
    _page(server)
    fetcher(live, net).fetch_page(*PAGE)
    assert server.alpn == ["http/1.1"] and server.requests[-1][0] == REG


def test_w2_server_capped_at_tls11_refused(live, net, server):
    _page(server)
    server.tls_max = ssl.TLSVersion.TLSv1_1
    _refused(lambda: fetcher(live, net).fetch_page(*PAGE), lf.TLS_FAILED)
    assert server.requests == [] and rows(live, reason=lf.TLS_FAILED)


def test_w3_relative_location_get_fresh_connection_no_cookie(live, net, server):
    _page(server, redirect("2027/../lv2.pdf", "301 Moved Permanently"))
    hop1 = response(headers=("Set-Cookie: sid=SECRETCOOKIE",))
    server.route(REG, "/tariffs/2026/lv2.pdf", redirect("/tariffs/x.pdf"))
    server.route(REG, "/tariffs/x.pdf", hop1)
    doc = fetcher(live, net).fetch_page(*PAGE)
    assert doc.hops == 2 and [r[1] for r in server.requests] == [
        page_target(),
        "/tariffs/2026/lv2.pdf",
        "/tariffs/x.pdf",
    ]
    assert server.methods == ["GET"] * 3 and len(net.dialled) == 3
    assert net.resolved == [REG] * 3  # exactly one resolve per hop
    for _host, _target, headers in server.requests:
        assert set(headers) == {
            "host",
            "user-agent",
            "accept-encoding",
            "accept",
            "connection",
        }
    assert not [r for r in rows(live) if "SECRETCOOKIE" in str(vars(r))]


@pytest.mark.parametrize(
    "location",
    [
        "//evil.test/x",
        f"https://{REG}@evil.test/tariffs/a.pdf",
        "https:\\\\evil.test\\tariffs\\a.pdf",
        f"https://{REG}:444/tariffs/a.pdf",
        f"http://{REG}/tariffs/a.pdf",
        "/tariffs/20\t27/lv.pdf",  # urlsplit would drop the tab and allow it
        "/tariffs/2026/lv.pdf?sig=SECRETSIG\x7f",
    ],
    ids=[
        "C-scheme-relative",
        "C-userinfo",
        "C-backslash",
        "C-port",
        "C-http",
        "C-tab",
        "C-del",
    ],
)
def test_c_location_refused_at_that_hop(live, net, server, location):
    _page(server, redirect(location))
    server.route(REG, page_target(2027), response())  # served, if ever followed
    refusal = _refused(lambda: fetcher(live, net).fetch_page(*PAGE), lf.REDIRECT)
    assert len(server.requests) == 1 and net.resolved == [REG] and len(net.dialled) == 1
    row = rows(live, hop=1, reason=lf.REDIRECT, decision="refused")[0]
    assert "SECRETSIG" not in str(vars(row)) and "SECRETSIG" not in str(refusal)


def test_c_two_location_headers_refused(live, net, server):
    two = response(
        b"",
        None,
        "302 Found",
        (f"Location: {page_target(2027)}", f"Location: {page_target(2028)}"),
    )
    _page(server, two)
    _refused(lambda: fetcher(live, net).fetch_page(*PAGE), lf.REDIRECT)
    assert len(server.requests) == 1


def test_d_slow_resolver_bounded_by_the_document_deadline(live, net, server):
    done = threading.Event()

    def slow(host):
        done.wait(30)
        return [PUBLIC_V4]

    limits = lf.Limits(connect_timeout=1, read_timeout=1, doc_wall=0.5, fetch_wall=60)
    f = lf.Fetcher(
        live["ctx"],
        env=live["env"],
        sessions=live["sessions"],
        resolver=slow,
        dialer=net.dial,
        limits=limits,
        facts=policy.ProcessFacts("linux", 1000, 0, 1000, 0, 0),
    )
    started = time.monotonic()
    try:
        _refused(lambda: f.fetch_page(*PAGE), lf.TIMEOUT)
    finally:
        done.set()
    assert time.monotonic() - started < 10 and net.dialled == []
    assert rows(live, reason=lf.TIMEOUT, decision="refused")


def test_d_dial_gets_the_parsed_address(live, net, server):
    _page(server)
    net.answers[REG] = ["2606:2800:0220:0001:0248:1893:25c8:1946"]  # uncompressed text
    seen = []
    net.on_dial = lambda address, port, timeout: seen.append(address)
    assert fetcher(live, net).fetch_page(*PAGE).body == PDF
    assert seen == [PUBLIC_V6]  # str() of the parsed address, not the resolver's text


@pytest.mark.parametrize(
    "proxy",
    [
        "http://bob:s3cretpw@proxy.internal:3128",
        "https://proxy.internal:3128",
        "http://proxy.internal:3128/path",
        "http://proxy.internal:3128/?s3cretpw",
        "http://proxy.internal:99999",
    ],
    ids=["E-userinfo", "E-https", "E-path", "E-query", "E-port"],
)
def test_e_bad_proxy_setting_refused_before_any_resolve(live, net, server, proxy):
    refusal = _refused(
        lambda: fetcher(live, net, env={**live["env"], lf.PROXY_ENV: proxy}).fetch_page(
            *PAGE
        ),
        lf.UPSTREAM,
    )
    assert net.resolved == [] and net.dialled == [] and "s3cretpw" not in str(refusal)
    found = rows(live, reason=lf.UPSTREAM, decision="refused")
    assert found and not [r for r in found if "s3cretpw" in str(vars(r))]
    assert found[0].egress_mode == "proxy"


@pytest.mark.parametrize(
    "reply,reason",
    [
        (b"HTTP/1.1 200 OK\r\n\r\nEXTRA", lf.UPSTREAM),
        (b"HTTP/1.1 200 OK\r\n" + b"X: y\r\n" * 30 + b"\r\n", lf.TOO_LARGE),
        (b"HTTP/1.1 200 OK\r\nX: " + b"a" * 3000 + b"\r\n\r\n", lf.TOO_LARGE),
        (b"HTTP/1.1 2000 OK\r\n\r\n", lf.UPSTREAM),
        (b"HTTP/1.1 407 Proxy Authentication Required\r\n\r\n", lf.UPSTREAM),
        (b"SSH-2.0 200\r\n\r\n", lf.UPSTREAM),
    ],
    ids=[
        "E-bytes-before-tls",
        "E-fields",
        "E-size",
        "E-status-4-digits",
        "E-407",
        "E-not-http",
    ],
)
def test_e_connect_reply_bounded_and_2xx_only(live, net, server, reply, reason):
    _page(server)
    server.proxy_reply = reply
    env = {**live["env"], lf.PROXY_ENV: "http://proxy.internal:3128"}
    _refused(
        lambda: fetcher(live, net, env=env, limits=SMALL).fetch_page(*PAGE), reason
    )
    assert [d[:2] for d in net.dialled] == [PROXY] and server.requests == []
    row = rows(live, reason=reason, decision="refused")[0]
    assert row.egress_mode == "proxy" and row.resolved_ips and row.pinned_ip is None


@pytest.mark.parametrize(
    "headers",
    [
        ("Transfer-Encoding: gzip, chunked",),
        ("Transfer-Encoding: chunked", "Transfer-Encoding: chunked"),
        ("Transfer-Encoding: identity",),
    ],
    ids=["F-te-list", "F-te-twice", "F-te-identity"],
)
def test_f_transfer_coding_other_than_one_chunked_refused(live, net, server, headers):
    _page(server, response(b"5\r\n%PDF-\r\n0\r\n\r\n", headers=headers, length=False))
    _refused(lambda: fetcher(live, net).fetch_page(*PAGE), lf.UPSTREAM)


def test_w5_content_length_over_the_cap_reads_no_body(live, net, server, monkeypatch):
    _page(server, response(PDF + b"x" * 2000))
    monkeypatch.setattr(lf.Fetcher, "_body", lambda *a, **k: pytest.fail("body read"))
    _refused(lambda: fetcher(live, net, limits=SMALL).fetch_page(*PAGE), lf.TOO_LARGE)


def test_w5_chunked_body_over_the_cap_cut_by_the_counter(live, net, server):
    big = PDF + b"x" * 2000
    chunked = b"".join(
        b"%x\r\n%s\r\n" % (len(big[i : i + 100]), big[i : i + 100])
        for i in range(0, len(big), 100)
    )
    _page(
        server,
        response(
            chunked + b"0\r\n\r\n",
            headers=("Transfer-Encoding: chunked",),
            length=False,
        ),
    )
    _refused(lambda: fetcher(live, net, limits=SMALL).fetch_page(*PAGE), lf.TOO_LARGE)
    assert rows(live, reason=lf.TOO_LARGE, decision="cut")


def test_w5_content_length_shorter_than_the_body_never_reads_past_it(live, net, server):
    raw = response(PDF).replace(
        f"Content-Length: {len(PDF)}".encode(), b"Content-Length: 20"
    )
    _page(server, raw)
    assert fetcher(live, net).fetch_page(*PAGE).body == PDF[:20]


def test_w5_per_fetch_wall_clock_spans_attachments(live, net, server):
    _page(server)
    server.route(TSO, "/files/a.pdf", response())
    offset = [0.0]
    f = fetcher(live, net, clock=lambda: time.monotonic() + offset[0])
    f.fetch_page(*PAGE)
    offset[0] = 7.0  # past the 6 s fetch wall, inside a fresh document wall
    _refused(lambda: f.fetch_attachment(f"https://{TSO}/files/a.pdf"), lf.TIMEOUT)
    assert len(net.dialled) == 1


def test_w5_slots_bound_concurrent_requests(live, net, server, monkeypatch):
    _page(server)
    slots = threading.BoundedSemaphore(1)
    slots.acquire()  # another fetch holds the only slot
    monkeypatch.setattr(lf, "_SLOTS", slots)
    limits = lf.Limits(connect_timeout=1, read_timeout=1, doc_wall=2, fetch_wall=6)
    _refused(lambda: fetcher(live, net, limits=limits).fetch_page(*PAGE), lf.TIMEOUT)
    assert net.dialled == [] and rows(live, decision="attempt")
    slots.release()
    assert fetcher(live, net).fetch_page(*PAGE).body == PDF


def test_g_gigabyte_gzip_bomb_cut_with_bounded_memory(live, net, server):
    enc = zlib.compressobj(9, zlib.DEFLATED, 16 + zlib.MAX_WBITS)
    zeros = b"\0" * (1 << 20)
    bomb = enc.compress(PDF) + b"".join(enc.compress(zeros) for _ in range(1024))
    bomb += enc.flush()
    assert len(bomb) < 2 * (1 << 20)  # ~1 MB on the wire, 1 GiB decoded
    _page(server, response(bomb, headers=("Content-Encoding: gzip",)))
    limits = lf.Limits(doc_bytes=4 * (1 << 20))
    tracemalloc.start()
    try:
        _refused(
            lambda: fetcher(live, net, limits=limits).fetch_page(*PAGE), lf.TOO_LARGE
        )
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert peak < 64 * (1 << 20)
    assert rows(live, reason=lf.TOO_LARGE, decision="cut")


def test_w6_ledger_redaction_covers_every_row_kind(live):
    key = b"k" * 40
    for decision in ledger.DECISIONS:
        attempt = ledger.record(
            live["ctx"],
            decision,
            key,
            url=f"https://alice:pw123@{TSO}/a?sig=tok456",
            detail="at https://alice:pw123@x.test/a?sig=tok456",
            host=f"alice:pw123@{TSO}",
            proxy="http://alice:pw123@proxy.test:3128/?tok456",
            egress_mode="proxy",
            sessions=live["sessions"],
        )
        (row,) = ledger.rows_for_attempt(attempt, live["sessions"])
        texts = [v for v in vars(row).values() if isinstance(v, str)]
        assert not [t for t in texts for s in _SECRETS if s in t], decision
        assert "@" not in row.proxy.replace("<userinfo>@", "")
        assert row.host == f"<userinfo>@{TSO}"


# --- PR4b1: mutation-run gaps and the resolver-thread cap (security D) -------


def test_size_03_raw_gzip_bytes_counted_against_the_cap(live, net, server):
    body = b"%PDF-" + random.Random(0).randbytes(4000)  # gzip only grows it
    packed = gzip.compress(body)
    limits = lf.Limits(doc_bytes=len(body) + 8)
    assert len(body) < limits.doc_bytes < len(packed)
    _page(server, response(packed, headers=("Content-Encoding: gzip",), length=False))
    _refused(lambda: fetcher(live, net, limits=limits).fetch_page(*PAGE), lf.TOO_LARGE)
    assert rows(live, reason=lf.TOO_LARGE, decision="cut")


def test_w5_content_length_equal_to_the_cap_allowed(live, net, server):
    _page(server)
    limits = lf.Limits(doc_bytes=len(PDF))
    assert fetcher(live, net, limits=limits).fetch_page(*PAGE).body == PDF


@pytest.mark.parametrize(
    "declared,body,ok",
    [
        ("text/csv", b"a,b\n1,2\n", True),
        ("text/csv", b"%PDF-1.7 a,b", False),
        ("text/csv", b"PK\x03\x04a,b", False),
        ("text/csv", b"a,b\x00\n", False),
        ("text/csv", b"<html>", False),
        ("text/html", b"\xef\xbb\xbf <html>", True),
        ("text/html", b"<html>\x00", False),
        ("application/json", b'{"a": 1}', True),
        ("application/json", b"[1]", True),
        ("application/json", b"a,b", False),
        ("application/json", b"[\x00]", False),
        ("application/pdf", b"%PDF-1.7", True),
        ("application/pdf", b"<html>", False),
        (lf.XLSX, b"PK\x03\x04", True),
        (lf.XLSX, b"%PDF-1.7", False),
    ],
)
def test_sniff_declared_type_and_first_bytes(declared, body, ok):
    assert lf.sniff_ok(declared, body) is ok


def test_resolve_keeps_each_answer_once_in_order(monkeypatch):
    infos = [
        (0, 0, 0, "", ("192.0.2.1", 443)),
        (0, 0, 0, "", ("2001:db8::1", 443, 0, 0)),
        (0, 0, 0, "", ("192.0.2.1", 443)),
    ]
    monkeypatch.setattr(lf.socket, "getaddrinfo", lambda *a, **k: infos)
    assert lf.resolve("x.test") == ["192.0.2.1", "2001:db8::1"]


def test_d_outstanding_resolver_threads_capped(live, net, server, monkeypatch):
    _page(server)
    monkeypatch.setattr(lf, "_RESOLVERS", threading.BoundedSemaphore(1))
    gate = threading.Event()

    def stuck(host):
        gate.wait(60)
        return [PUBLIC_V4]

    facts = policy.ProcessFacts("linux", 1000, 0, 1000, 0, 0)

    def make(resolver, doc_wall):
        return lf.Fetcher(
            live["ctx"],
            env=live["env"],
            sessions=live["sessions"],
            resolver=resolver,
            dialer=net.dial,
            limits=lf.Limits(doc_wall=doc_wall),
            facts=facts,
        )

    try:
        first = _refused(lambda: make(stuck, 2).fetch_page(*PAGE), lf.TIMEOUT)
        assert first.detail == "resolve"  # its thread is still blocked
        called = []
        started = time.monotonic()
        full = _refused(
            lambda: make(lambda h: called.append(h) or [PUBLIC_V4], 30).fetch_page(
                *PAGE
            ),
            lf.TIMEOUT,
        )
        assert time.monotonic() - started < 10 and called == []  # not its 30 s wall
        assert full.detail == "too many resolves outstanding" and net.dialled == []
    finally:
        gate.set()
    for _ in range(500):  # the stuck thread returns and frees its place
        if lf._RESOLVERS.acquire(blocking=False):
            lf._RESOLVERS.release()
            break
        time.sleep(0.02)
    assert fetcher(live, net).fetch_page(*PAGE).body == PDF


@pytest.mark.parametrize("raw", ["0", "-1", "4.5", "x", "٤"])
def test_concurrency_setting_must_be_a_positive_whole_number(live, net, raw):
    env = dict(live["env"], PYPSA_GUI_LIVE_FETCH_CONCURRENCY=raw)
    with pytest.raises(ValueError, match="CONCURRENCY"):
        lf.Fetcher(live["ctx"], env=env, sessions=live["sessions"], dialer=net.dial)


def test_concurrency_default_and_resolver_cap_pinned_by_literals():
    assert lf.concurrency({}) == 4 and lf.concurrency({lf.CONCURRENCY_ENV: "2"}) == 2
    assert lf._RESOLVERS._initial_value == 8


@pytest.mark.parametrize(
    "headers",
    [
        [(b"Transfer-Encoding", b"gzip, chunked")],
        [(b"Transfer-Encoding", b"identity")],
        [(b"Transfer-Encoding", b"chunked"), (b"Transfer-Encoding", b"chunked")],
    ],
)
def test_f_pinned_h11_refuses_other_transfer_codings(headers):
    """Why `_response`'s own Transfer-Encoding check is defence in depth (h11 0.16)."""
    conn = h11.Connection(h11.CLIENT)
    conn.send(h11.Request(method="GET", target="/", headers=[("Host", "a.test")]))
    conn.send(h11.EndOfMessage())
    head = b"".join(k + b": " + v + b"\r\n" for k, v in headers)
    conn.receive_data(b"HTTP/1.1 200 OK\r\n" + head + b"\r\n")
    with pytest.raises(h11.RemoteProtocolError):
        conn.next_event()


# --- GK B (105) NOT OK @8248723c: every attempt keeps its outcome row ---------


class _ResetOnSend(ssl.SSLSocket):
    def sendall(self, data, flags=0):
        raise ConnectionResetError("reset after the handshake")


def test_gk105_1_reset_after_the_handshake_writes_the_outcome_row(
    live, net, server, monkeypatch
):
    _page(server)
    made = lf.Fetcher._tls_context

    def context(self):
        ctx = made(self)
        ctx.sslsocket_class = _ResetOnSend
        return ctx

    monkeypatch.setattr(lf.Fetcher, "_tls_context", context)
    refusal = _refused(lambda: fetcher(live, net).fetch_page(*PAGE), lf.UPSTREAM)
    assert refusal.detail == "connection reset or closed"
    (attempt,) = rows(live, decision="attempt")
    assert rows(live, decision="refused", attempt_id=attempt.attempt_id)


def test_gk105_1_proxy_closed_on_accept_writes_the_outcome_row(
    live, net, server, monkeypatch
):
    _page(server)

    def closed(address, port, timeout):
        mine, theirs = socket.socketpair()
        theirs.close()  # the proxy hangs up as it accepts: CONNECT gets EPIPE
        return mine

    monkeypatch.setattr(net, "dial", closed)
    env = {**live["env"], lf.PROXY_ENV: "http://proxy.internal:3128"}
    refusal = _refused(
        lambda: fetcher(live, net, env=env).fetch_page(*PAGE),
        lf.UPSTREAM,
    )
    assert refusal.detail == "connection reset or closed"
    (attempt,) = rows(live, decision="attempt")
    (row,) = rows(live, decision="refused", attempt_id=attempt.attempt_id)
    assert row.egress_mode == "proxy"


@pytest.mark.parametrize(
    "exc,reason,decision",
    [
        (TimeoutError(), lf.TIMEOUT, "refused"),
        (ssl.SSLError(), lf.TLS_FAILED, "refused"),
        (BrokenPipeError(), lf.UPSTREAM, "refused"),
        (RuntimeError("bug"), lf.UPSTREAM, "aborted"),
    ],
)
def test_gk105_1_any_error_in_the_exchange_is_a_refusal_with_a_row(
    live, net, server, monkeypatch, exc, reason, decision
):
    _page(server)

    def boom(*a, **k):
        raise exc

    monkeypatch.setattr(lf.Fetcher, "_exchange", boom)
    refusal = _refused(lambda: fetcher(live, net).fetch_page(*PAGE), reason)
    assert refusal.decision == decision
    (attempt,) = rows(live, decision="attempt")
    assert rows(live, decision=decision, attempt_id=attempt.attempt_id)


def test_gk105_2_malformed_location_refused_at_that_hop(live, net, server):
    _page(server, redirect("https://[abc/"))
    refusal = _refused(lambda: fetcher(live, net).fetch_page(*PAGE), lf.REDIRECT)
    assert refusal.detail == f"{policy.URL_REFUSED}: Location is not a URL"
    assert rows(live, hop=1, reason=lf.REDIRECT, decision="refused")
    assert len(server.requests) == 1 and len(net.dialled) == 1


def test_gk105_3_unreadable_switch_mid_stream_refuses_with_the_key(
    live, net, server, monkeypatch
):
    read = ledger.read_switches

    def broken():
        def fail(*a, **k):
            raise OSError("database unavailable")

        monkeypatch.setattr(ledger, "read_switches", fail)

    _page(server, _two_chunks(live, broken))
    try:
        refusal = _refused(
            lambda: fetcher(live, net).fetch_page(*PAGE),
            policy.DISABLED,
            policy.KEY_SUSPENDED,
        )
    finally:
        monkeypatch.setattr(ledger, "read_switches", read)
    assert (
        refusal.decision == "aborted" and refusal.detail == "switches unreadable at K4"
    )
    (row,) = rows(live, decision="aborted", switch_key=policy.KEY_SUSPENDED)
    assert row.body_sha256 is None


def test_gk105_4_second_fetch_page_keeps_the_fetch_wall_clock(live, net, server):
    _page(server)
    offset = [0.0]
    f = fetcher(live, net, clock=lambda: time.monotonic() + offset[0])
    f.fetch_page(*PAGE)
    offset[0] = 7.0  # past the 6 s fetch wall
    _refused(lambda: f.fetch_page(*PAGE), lf.TIMEOUT)
    assert len(net.dialled) == 1


def test_gk105_lf_only_head_cut_at_its_own_end(live, net, server):
    body = b"%PDF-1.7\nContent-Length: 9\n\n"  # body text that looks like a header
    head = f"HTTP/1.1 200 OK\nContent-Type: application/pdf\nContent-Length: {len(body)}\n\n"
    _page(server, head.encode() + body)
    assert fetcher(live, net).fetch_page(*PAGE).body == body


# --- W8: mutants.py survivors at d7fbdc94 ---


def test_w8_concurrency_of_one_accepted():
    assert lf.concurrency({lf.CONCURRENCY_ENV: "1"}) == 1


def test_w8_only_the_charset_parameter_sets_the_charset():
    assert lf._content_type(b"text/html; foo=utf-8") == ("text/html", None)


@pytest.mark.parametrize(
    "proxy,target",
    [
        ("http://proxy.internal", ("proxy.internal", 3128)),
        ("http://proxy.internal/", ("proxy.internal", 3128)),
        ("http://:3128", None),
        ("http://proxy.internal:3128/#frag", None),
    ],
    ids=["default-port", "default-port-slash", "no-hostname", "fragment"],
)
def test_w8_proxy_target_default_port_and_refusals(proxy, target):
    assert lf._proxy_target(proxy) == target


def test_w8_injected_allowlist_is_the_one_used(live, net, server):
    from dataclasses import replace

    _page(server)
    allow = replace(live["allow"], version="w8-injected")
    fetcher(live, net, allowlist=allow).fetch_page(*PAGE)
    assert rows(live, decision="allowed")[0].allowlist_version == "w8-injected"


def test_w8_limits_default_to_the_environment(live):
    env = {**live["env"], "PYPSA_GUI_LIVE_FETCH_DOC_BYTES": "1234"}
    f = lf.Fetcher(live["ctx"], env=env, sessions=live["sessions"])
    assert f.limits == lf.Limits(doc_bytes=1234)


def test_w8_process_facts_default_to_the_running_process(
    live, net, server, monkeypatch
):
    monkeypatch.setattr(
        policy, "process_facts", lambda: policy.ProcessFacts("linux", 0, 0)
    )
    f = lf.Fetcher(
        live["ctx"],
        env=live["env"],
        sessions=live["sessions"],
        resolver=net.resolver,
        dialer=net.dial,
    )
    _refused(lambda: f.fetch_page(*PAGE), policy.DISABLED, policy.KEY_ROOT)
    assert net.resolved == []


def test_w8_blank_proxy_setting_is_direct_mode(live, net, server):
    _page(server)
    doc = fetcher(live, net, env={**live["env"], lf.PROXY_ENV: "  "}).fetch_page(*PAGE)
    row = rows(live, attempt_id=doc.attempt_id, decision="allowed")[0]
    assert (row.egress_mode, row.proxy, row.pinned_ip) == ("direct", None, PUBLIC_V4)
    assert [d[:2] for d in net.dialled] == [(PUBLIC_V4, 443)]


def test_w8_process_refusal_is_made_at_k1(live, net, server):
    facts = policy.ProcessFacts("linux", 0, 0)
    refusal = _refused(
        lambda: fetcher(live, net, facts=facts).fetch_page(*PAGE),
        policy.DISABLED,
        policy.KEY_ROOT,
    )
    assert refusal.detail == "off at K1"
    assert rows(live, switch_key=policy.KEY_ROOT, detail="off at K1")


def test_w8_refusal_log_line_names_the_switch_key_or_nothing(live, net, server, caplog):
    with caplog.at_level(logging.INFO, logger=lf.__name__):
        _refused(
            lambda: fetcher(live, net).fetch_page("nope", "grid-tariff", {}),
            policy.HOST_NOT_ALLOWED,
        )
        ledger.set_org_enabled(live["org"], False, live["sessions"])
        _refused(lambda: fetcher(live, net).fetch_page(*PAGE), policy.DISABLED)
    lines = [
        r.getMessage()
        for r in caplog.records
        if r.getMessage().startswith("live fetch refused")
    ]
    assert lines == [
        f"live fetch refused at hop 0: {policy.HOST_NOT_ALLOWED} ",
        f"live fetch refused at hop 0: {policy.DISABLED} {policy.KEY_ORG}",
    ]


def test_w8_refusal_row_hashes_the_query_with_the_audit_key(live, net, server):
    _page(server)
    url = f"https://{TSO}/files/a.pdf?token=w8secret"
    f = fetcher(live, net)
    f.fetch_page(*PAGE)
    _refused(lambda: f.fetch_attachment(url), lf.UPSTREAM)
    expected = ledger.redact_url(url, _fx.AUDIT_KEY.encode())
    (attempt,) = rows(live, decision="attempt", hop=0, url=expected)
    (refused,) = rows(live, decision="refused", attempt_id=attempt.attempt_id)
    assert refused.url == expected and "?q=" in expected


def test_w8_wall_clock_spent_exactly_at_the_deadline(live, net):
    f = fetcher(live, net, clock=lambda: 5.0)
    assert f._left(5.5) == 0.5
    assert _refused(lambda: f._left(5.0), lf.TIMEOUT).detail == "wall clock"


def test_w8_known_host_not_enabled_refused_by_fetch_page(live, net, server):
    ledger.save_org_hosts(
        live["ctx"], ["fixture-tso"], live["allow"], b"k" * 40, live["sessions"]
    )
    refusal = _refused(
        lambda: fetcher(live, net).fetch_page(*PAGE), policy.HOST_NOT_ALLOWED
    )
    assert refusal.detail == "host id is not enabled" and net.resolved == []
    assert rows(live, reason=policy.HOST_NOT_ALLOWED, template_id=PAGE[1])


def test_w8_enabled_id_missing_from_the_allowlist_refused(
    live, net, server, monkeypatch
):
    """Defence in depth: `load_org_hosts` already refuses ids the list lacks."""
    load = ledger.load_org_hosts
    monkeypatch.setattr(
        ledger, "load_org_hosts", lambda *a: load(*a) | frozenset({"ghost"})
    )
    refusal = _refused(
        lambda: fetcher(live, net).fetch_page("ghost", "grid-tariff", {}),
        policy.HOST_NOT_ALLOWED,
    )
    assert refusal.detail == "host id is not enabled" and net.resolved == []


def test_w8_attachment_before_a_page_is_a_programming_error(live, net, server):
    with pytest.raises(RuntimeError, match="needs a page fetched first"):
        fetcher(live, net).fetch_attachment(f"https://{TSO}/files/a.pdf")
    assert net.resolved == [] and rows(live) == []


def test_w8_template_id_only_on_the_first_hop(live, net, server):
    _page(server, redirect(f"https://{TSO}/files/a.pdf"))
    server.route(TSO, "/files/a.pdf", response())
    fetcher(live, net).fetch_page(*PAGE)
    attempts = rows(live, decision="attempt")
    assert [(r.hop, r.template_id) for r in attempts] == [(0, PAGE[1]), (1, None)]


def test_w8_resolver_thread_that_cannot_start_propagates(
    live, net, server, monkeypatch
):
    def start(self):
        raise RuntimeError("can't start new thread")

    free = lf._RESOLVERS._value
    monkeypatch.setattr(threading.Thread, "start", start)
    with pytest.raises(RuntimeError, match="can't start new thread"):
        fetcher(live, net).fetch_page(*PAGE)
    monkeypatch.undo()
    assert lf._RESOLVERS._value == free and net.dialled == []


def test_w8_resolver_error_refused_as_resolve_failed(live, net, server, monkeypatch):
    def fail(host):
        raise socket.gaierror("no such name")

    monkeypatch.setattr(net, "resolver", fail)
    refusal = _refused(lambda: fetcher(live, net).fetch_page(*PAGE), lf.UPSTREAM)
    assert refusal.detail == "resolve failed" and net.dialled == []
    assert rows(live, reason=lf.UPSTREAM, detail="resolve failed")


def test_w8_duration_ms_from_the_clock(live, net, server):
    now = [100.0]

    def reply(tls):
        now[0] += 0.25
        tls.sendall(response())

    _page(server, reply)
    doc = fetcher(live, net, clock=lambda: now[0]).fetch_page(*PAGE)
    (row,) = rows(live, attempt_id=doc.attempt_id, decision="allowed")
    assert row.duration_ms == 250


def test_w8_connect_never_falls_back_to_direct_on_a_bad_proxy(live, net):
    env = {**live["env"], lf.PROXY_ENV: "https://proxy.internal:3128"}
    f = fetcher(live, net, env=env)
    refusal = _refused(lambda: f._connect(REG, None, time.monotonic() + 5), lf.UPSTREAM)
    assert refusal.detail == "proxy setting is not http://host:port"
    assert net.dialled == []


def test_w8_dial_failure_detail_names_proxy_or_direct(live, net, server):
    env = {**live["env"], lf.PROXY_ENV: "http://down.internal:3128"}
    proxy = _refused(lambda: fetcher(live, net, env=env).fetch_page(*PAGE), lf.UPSTREAM)
    assert proxy.detail == "proxy unreachable"

    def refuse(*a):
        raise ConnectionRefusedError("refused")

    net.on_dial = refuse
    direct = _refused(lambda: fetcher(live, net).fetch_page(*PAGE), lf.UPSTREAM)
    assert direct.detail == "connect failed"


_W8_PROXY_ENV = {lf.PROXY_ENV: "http://proxy.internal:3128"}
_W8_QUICK = lf.Limits(
    connect_timeout=1,  # the silent handshake waits this long
    read_timeout=10,
    doc_wall=20,
    fetch_wall=40,
    doc_bytes=1000,
    header_bytes=2048,
    header_fields=20,
)


def test_w8_proxy_reply_over_the_cap_without_an_end_refused(live, net, server):
    _page(server)
    server.proxy_reply = b"HTTP/1.1 200 OK\r\nX: " + b"a" * 5000
    refusal = _refused(
        lambda: fetcher(
            live, net, env={**live["env"], **_W8_PROXY_ENV}, limits=_W8_QUICK
        ).fetch_page(*PAGE),
        lf.TOO_LARGE,
    )
    assert refusal.detail == "proxy response headers" and server.requests == []


def test_w8_proxy_closing_before_a_reply_refused(live, net, server):
    peers = []

    def half_closed(address, port, timeout):
        mine, theirs = socket.socketpair()
        theirs.shutdown(socket.SHUT_WR)  # reads the CONNECT, never answers
        peers.append(theirs)
        return mine

    net.dial = half_closed
    env = {**live["env"], **_W8_PROXY_ENV}
    try:
        refusal = _refused(
            lambda: fetcher(live, net, env=env, limits=_W8_QUICK).fetch_page(*PAGE),
            lf.UPSTREAM,
        )
    finally:
        for p in peers:
            p.close()
    assert refusal.detail == "proxy closed the tunnel"


def _w8_padded(prefix: bytes, size: int) -> bytes:
    return prefix + b"a" * (size - len(prefix))


@pytest.mark.parametrize(
    "reply",
    [
        [_w8_padded(b"HTTP/1.1 200 OK\r\nX: ", 2046) + b"\r\n", b"\r\n"],
        _w8_padded(b"HTTP/1.1 200 OK\r\nX: ", 2048) + b"\r\n\r\n",
        b"HTTP/1.1 200 OK" + b"\r\nX: y" * 20 + b"\r\n\r\n",
    ],
    ids=["read-at-the-byte-cap", "head-at-the-byte-cap", "head-at-the-field-cap"],
)
def test_w8_proxy_reply_at_the_caps_accepted(live, net, server, reply):
    _page(server)
    server.proxy_reply = reply
    env = {**live["env"], **_W8_PROXY_ENV}
    assert fetcher(live, net, env=env, limits=SMALL).fetch_page(*PAGE).body == PDF
    assert len(server.requests) == 1


class _ResetOnRecv(ssl.SSLSocket):
    def recv(self, buflen=1024, flags=0):
        raise ConnectionResetError("reset while reading")


def test_w8_read_error_refused_as_read_failed(live, net, server, monkeypatch):
    _page(server)
    made = lf.Fetcher._tls_context

    def context(self):
        ctx = made(self)
        ctx.sslsocket_class = _ResetOnRecv
        return ctx

    monkeypatch.setattr(lf.Fetcher, "_tls_context", context)
    refusal = _refused(lambda: fetcher(live, net).fetch_page(*PAGE), lf.UPSTREAM)
    assert refusal.detail == "read failed"


def test_w8_incomplete_head_over_the_cap_refused_by_h11(live, net, server):
    _page(server, lambda tls: tls.sendall(b"HTTP/1.1 200 OK\r\nX: " + b"a" * 5000))
    refusal = _refused(
        lambda: fetcher(live, net, limits=SMALL).fetch_page(*PAGE), lf.TOO_LARGE
    )
    assert refusal.detail == "response headers"


def test_w8_tls_handshake_timeout(live, net, server):
    silent = socket.create_server(
        ("127.0.0.1", 0)
    )  # accepts in the backlog, never speaks

    def dial(address, port, timeout):
        return socket.create_connection(silent.getsockname(), timeout=timeout)

    net.dial = dial
    try:
        refusal = _refused(
            lambda: fetcher(live, net, limits=_W8_QUICK).fetch_page(*PAGE), lf.TIMEOUT
        )
    finally:
        silent.close()
    assert refusal.detail == "TLS handshake"


def test_w8_informational_response_refused_as_such(live, net, server):
    _page(server, b"HTTP/1.1 100 Continue\r\n\r\n" + response())
    refusal = _refused(lambda: fetcher(live, net).fetch_page(*PAGE), lf.UPSTREAM)
    assert refusal.detail == "informational or upgrade response"


def _w8_head_of(size: int) -> bytes:
    raw = response(headers=("X-Pad: ",))
    pad = size - raw.index(b"\r\n\r\n")
    return response(headers=("X-Pad: " + "a" * pad,))


def test_w8_response_head_at_the_byte_cap_accepted(live, net, server):
    raw = _w8_head_of(SMALL.header_bytes)
    assert raw.index(b"\r\n\r\n") == SMALL.header_bytes
    _page(server, raw)
    assert fetcher(live, net, limits=SMALL).fetch_page(*PAGE).body == PDF


def test_w8_response_at_the_field_cap_accepted(live, net, server):
    extra = tuple(f"X-{i}: v" for i in range(SMALL.header_fields - 3))
    _page(server, response(headers=extra))  # + Content-Type, -Length, Connection
    assert fetcher(live, net, limits=SMALL).fetch_page(*PAGE).body == PDF


def test_w8_content_length_with_a_valid_chunked_body_refused(live, net, server):
    head = (
        b"HTTP/1.1 200 OK\r\nContent-Type: application/pdf\r\n"
        b"Content-Length: 5\r\nTransfer-Encoding: chunked\r\n\r\n"
    )
    _page(server, head + b"%x\r\n%s\r\n0\r\n\r\n" % (len(PDF), PDF))
    refusal = _refused(lambda: fetcher(live, net).fetch_page(*PAGE), lf.UPSTREAM)
    assert refusal.detail == "ambiguous body framing"


@pytest.mark.parametrize(
    "lines",
    [
        [b"Content-Length: 5", b"Content-Length: 5"],
        [b"Content-Length: 5, 5"],
    ],
)
def test_w8_pinned_h11_folds_equal_content_lengths(lines):
    """Why `_response` never sees two Content-Length values (h11 0.16)."""
    conn = h11.Connection(h11.CLIENT)
    conn.send(h11.Request(method="GET", target="/", headers=[("Host", "a.test")]))
    conn.send(h11.EndOfMessage())
    conn.receive_data(b"HTTP/1.1 200 OK\r\n" + b"\r\n".join(lines) + b"\r\n\r\n")
    event = conn.next_event()
    assert [v for n, v in event.headers if n == b"content-length"] == [b"5"]


def test_w8_pinned_h11_never_makes_a_1xx_response():
    """Why `response.status_code == 101` cannot hold for an `h11.Response`."""
    for status in (100, 101, 199):
        with pytest.raises(h11.LocalProtocolError):
            h11.Response(status_code=status, headers=[])


def test_w8_bad_gzip_refused_as_such(live, net, server):
    _page(server, response(b"not a gzip stream", headers=("Content-Encoding: gzip",)))
    caught = []

    def run():  # a thread: a decode loop that never ends fails here, not hangs
        try:
            fetcher(live, net).fetch_page(*PAGE)
        except Refused as exc:
            caught.append(exc)

    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    worker.join(10)
    assert not worker.is_alive(), "the gzip decode loop did not end"
    (refusal,) = caught
    assert refusal.reason == lf.ENCODING
    assert (refusal.detail, refusal.decision) == ("bad gzip", "cut")


def test_w8_truncated_gzip_refused(live, net, server):
    body = gzip.compress(PDF)[:-8]  # the CRC and size trailer cut off
    _page(server, response(body, headers=("Content-Encoding: gzip",)))
    refusal = _refused(lambda: fetcher(live, net).fetch_page(*PAGE), lf.ENCODING)
    assert (refusal.detail, refusal.decision) == ("truncated or stacked gzip", "cut")
