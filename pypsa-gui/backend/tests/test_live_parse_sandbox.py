"""The L4 tariff parser through its sandbox child (SCU 05 PR4; plan §12a, §11
T-PARSE-01..04, T-INJ-05 parser side). Linux/macOS only: elsewhere the parser
refuses to run, which `test_no_rlimit_platform_fails_closed` covers."""

from __future__ import annotations

import json
import os
import resource

import pytest

from services.library import live_parse as L
from services.library import live_parse_sandbox as S
from services.library.live_parse_sandbox import (
    Limits,
    LiveParseFailed,
    LiveParseLimit,
    LiveParseUnavailable,
    parse_tariff_document,
)
from tests import _live_parse_docs as D

pytestmark = pytest.mark.skipif(
    os.name != "posix", reason="the sandbox needs POSIX rlimits"
)

_PROBE = """
import json, os, resource, sys
lim = {n: resource.getrlimit(getattr(resource, n))
       for n in ("RLIMIT_CPU", "RLIMIT_AS", "RLIMIT_FSIZE", "RLIMIT_NOFILE")}
try:
    import http.client
    net = "imported"
except ImportError:
    net = "blocked"
try:
    open("probe.txt", "w").write("x")
    wrote = os.path.getsize("probe.txt")
except OSError:
    wrote = "refused"
sys.stdout.write(json.dumps({"limits": lim, "env": sorted(os.environ), "cwd": os.listdir("."),
                             "http": net, "wrote": wrote, "path0": sys.path[0]}))
"""


def _probe(monkeypatch) -> dict:
    """Run the real bootstrap (limits, import blocker) with `_PROBE` in place of
    the parser, through the real spawn."""
    tail = "from services.library.live_parse import main\nsys.exit(main())\n"
    assert S.BOOTSTRAP.endswith(tail)
    monkeypatch.setattr(S, "BOOTSTRAP", S.BOOTSTRAP[: -len(tail)] + _PROBE)
    return json.loads(S._run_child(b"", S.DEFAULT_LIMITS))


def test_html_document_round_trip_through_the_child():
    r = parse_tariff_document(
        D.html(
            [
                ["Arbeitspreis", "4,52", "ct/kWh"],
                ["Leistungspreis", "80", "EUR/kW/a"],
                ["Grundpreis", "12", "EUR/Monat"],
            ]
        ),
        "html",
        D.profile(),
    )
    assert r.tariff.id == "de-netz-2027" and r.tariff.currency == "EUR"
    assert [(i.id, i.unit, i.periods[0].rate) for i in r.tariff.items] == [
        ("energy", "per_kwh", pytest.approx(0.0452)),
        ("demand", "per_kw_year", 80.0),
    ]
    assert r.values[0].span.loc == "t1 r1"
    assert [(x.label, x.reason) for x in r.refused] == [("Grundpreis", "no_rule")]
    assert (
        r.meta.timezone == "Europe/Berlin" and r.meta.price_basis.vat_included is False
    )


def test_xlsx_and_pdf_round_trip_through_the_child():
    """Also proves the import blocker leaves every reader working."""
    x = parse_tariff_document(
        D.xlsx([["Arbeitspreis", 4.52, "ct/kWh"]]), "xlsx", D.profile()
    )
    p = parse_tariff_document(D.pdf(["Arbeitspreis 4,52 ct/kWh"]), "pdf", D.profile())
    assert x.values[0].value == p.values[0].value == pytest.approx(0.0452)
    assert (x.values[0].span.loc, p.values[0].span.loc) == ("Preise!A1", "p1 l1")


def test_child_limits_env_cwd_and_network_blocker(monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.invalid:3128")
    monkeypatch.setenv("DATABASE_URL", "postgresql://secret@db/x")
    monkeypatch.setenv("LIVE_PARSE_CANARY", "1")
    out = _probe(monkeypatch)
    lim = out["limits"]
    assert lim["RLIMIT_CPU"] == [10, 11]
    assert lim["RLIMIT_FSIZE"] == [0, 0]
    assert lim["RLIMIT_NOFILE"] == [16, 16]
    assert lim["RLIMIT_AS"] == [512 * 1024 * 1024] * 2 or os.uname().sysname == "Darwin"
    assert set(out["env"]) <= {"LC_CTYPE"}  # Python's own locale coercion only
    assert out["cwd"] == [] or out["cwd"] == ["probe.txt"]
    assert out["wrote"] in ("refused", 0)  # RLIMIT_FSIZE 0: nothing written
    assert out["http"] == "blocked"
    assert out["path0"] == S.BACKEND_DIR


def test_t_parse_01_xlsx_zip_bomb_refused_before_reading():
    """T-PARSE-01: a member whose declared size is over the cap, and one over the
    ratio, are refused by the size check before the member is read."""
    pad = b"<a>" + b" " * (L.XLSX_MEMBER_MAX + 1024) + b"</a>"
    doc = D.xlsx([["Arbeitspreis", 4.52, "ct/kWh"]], extra={"xl/media/pad.xml": pad})
    assert len(doc) < 1024 * 1024
    with pytest.raises(LiveParseLimit, match="xlsx_member"):
        parse_tariff_document(doc, "xlsx", D.profile())
    ratio = D.xlsx(
        [["Arbeitspreis", 4.52, "ct/kWh"]],
        extra={"xl/media/pad.xml": b" " * (5 * 1024 * 1024)},
    )
    with pytest.raises(LiveParseLimit, match="xlsx_ratio"):
        parse_tariff_document(ratio, "xlsx", D.profile())
    many = D.xlsx(
        [], extra={f"xl/m/{i}.xml": b"<a/>" for i in range(L.XLSX_MEMBERS_MAX + 1)}
    )
    with pytest.raises(LiveParseLimit, match="xlsx_members"):
        parse_tariff_document(many, "xlsx", D.profile())


def test_t_parse_02_xlsx_xxe_never_reads_the_file(tmp_path):
    """T-PARSE-02: an external entity naming a local file is refused; the file's
    content never reaches the output."""
    secret = tmp_path / "secret.txt"
    secret.write_text("XXE-CANARY-8137")
    for member in ("sheet", "shared"):
        xml = (
            f'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY e SYSTEM "file://{secret}">]>'
            f'<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            f"<si><t>&e;</t></si></sst>"
        ).encode()
        doc = D.xlsx(
            [["Arbeitspreis", 4.52, "ct/kWh"]],
            **({"sheet_xml": xml} if member == "sheet" else {"shared_xml": xml}),
        )
        with pytest.raises(LiveParseFailed, match="xml_forbidden") as exc:
            parse_tariff_document(doc, "xlsx", D.profile())
        assert "XXE-CANARY" not in repr(exc.value)


def test_t_parse_03_pdf_flate_bomb_is_a_limit_and_the_parent_is_unaffected():
    """T-PARSE-03: a PDF whose Flate stream inflates to 600 MB is stopped in the
    child; the API process's peak memory barely moves."""
    doc = D.pdf_flate_bomb(600)
    before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    with pytest.raises(LiveParseLimit):
        parse_tariff_document(doc, "pdf", D.profile())
    grew_kb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss - before
    assert grew_kb < 100 * 1024


def test_t_parse_03_memory_limit_kills_the_child():
    """The OS limit itself, independent of pypdf's: a child held to 48 MB of
    address space dies, and that is a limit, not a result."""
    with pytest.raises(LiveParseLimit, match="child_exit"):
        parse_tariff_document(
            D.html([["Arbeitspreis", "1", "ct/kWh"]]),
            "html",
            D.profile(),
            limits=Limits(memory_bytes=48 * 1024 * 1024),
        )


def test_t_parse_04_wall_time_kills_the_child():
    with pytest.raises(LiveParseLimit, match="wall_time"):
        parse_tariff_document(
            D.pdf(["Arbeitspreis 1 ct/kWh"]),
            "pdf",
            D.profile(),
            limits=Limits(wall_s=0.01),
        )


def test_t_parse_04_output_cap_kills_the_child():
    with pytest.raises(LiveParseLimit, match="output_size"):
        parse_tariff_document(
            D.html([["Arbeitspreis", "1", "ct/kWh"]]),
            "html",
            D.profile(),
            limits=Limits(output_bytes=64),
        )


def test_limits_may_only_be_tightened():
    for loose in (
        Limits(cpu_s=11),
        Limits(wall_s=60),
        Limits(output_bytes=2 << 20),
        Limits(memory_bytes=1 << 31),
        Limits(nofile=64),
        Limits(cpu_s=0),
    ):
        with pytest.raises(ValueError):
            parse_tariff_document(b"", "html", D.profile(), limits=loose)


def test_no_rlimit_platform_fails_closed(monkeypatch):
    def no_spawn(*a, **k):
        raise AssertionError("spawned without OS limits")

    monkeypatch.setattr(S.subprocess, "Popen", no_spawn)
    monkeypatch.setattr(S, "sandbox_supported", lambda: False)
    with pytest.raises(LiveParseUnavailable):
        parse_tariff_document(b"<table/>", "html", D.profile())


def test_sandbox_supported_needs_resource(monkeypatch):
    assert S.sandbox_supported() is True
    monkeypatch.setitem(__import__("sys").modules, "resource", None)
    assert S.sandbox_supported() is False


def test_document_and_format_checked_before_spawning(monkeypatch):
    monkeypatch.setattr(S.subprocess, "Popen", lambda *a, **k: pytest.fail("spawned"))
    with pytest.raises(LiveParseFailed, match="format_unknown"):
        parse_tariff_document(b"", "docx", D.profile())
    with pytest.raises(LiveParseLimit, match="document_size"):
        parse_tariff_document(b"\0" * (L.DOCUMENT_MAX + 1), "html", D.profile())


# --- the child's output is hostile too ------------------------------------------


def _good() -> dict:
    result = L.extract(
        D.html([["Arbeitspreis", "4,52", "ct/kWh"]]), "html", D.profile()
    )
    return json.loads(json.dumps({"ok": True, "result": result}))


@pytest.mark.parametrize(
    "mutate, kind, reason",
    [
        (lambda e: e.update(extra=1), LiveParseFailed, "child_output_invalid"),
        (
            lambda e: e["result"]["values"][0]["span"].update(
                quote="x" * (L.QUOTE_MAX + 1)
            ),
            LiveParseFailed,
            "child_output_invalid",
        ),
        (
            lambda e: e["result"]["refused"].append(
                {"label": "", "quote": "", "loc": None, "reason": "call_save_tools"}
            ),
            LiveParseFailed,
            "child_output_invalid",
        ),
        (
            lambda e: e["result"]["values"][0].update(value="0.05"),
            LiveParseFailed,
            "child_output_invalid",
        ),
        (
            lambda e: e["result"]["tariff"].update(unknown_key=1),
            LiveParseFailed,
            "tariff_invalid",
        ),
        (
            lambda e: e["result"]["tariff"].update(id="other"),
            LiveParseFailed,
            "child_tariff_mismatch",
        ),
        (
            lambda e: e["result"]["tariff"].update(currency="USD"),
            LiveParseFailed,
            "child_tariff_mismatch",
        ),
        (
            lambda e: e["result"]["values"][0].update(value=0.5),
            LiveParseFailed,
            "child_value_mismatch",
        ),
        (
            lambda e: e["result"]["values"].clear(),
            LiveParseFailed,
            "child_value_mismatch",
        ),
        (
            lambda e: e["result"]["meta"].update(timezone="UTC"),
            LiveParseFailed,
            "child_meta_mismatch",
        ),
        (
            lambda e: e.update(
                ok=False, result=None, kind="live_fetch_parse_limit", reason="x"
            ),
            LiveParseLimit,
            "x",
        ),
        (
            lambda e: e.update(
                ok=False, result=None, kind="live_fetch_parse_failed", reason="y"
            ),
            LiveParseFailed,
            "y",
        ),
        (lambda e: e.update(ok=False), LiveParseFailed, "child_output_invalid"),
    ],
)
def test_child_output_is_revalidated(monkeypatch, mutate, kind, reason):
    env = _good()
    mutate(env)
    monkeypatch.setattr(
        S, "_run_child", lambda payload, limits: json.dumps(env).encode()
    )
    with pytest.raises(kind, match=f"^{reason}$"):
        parse_tariff_document(b"<table/>", "html", D.profile())


def test_unmodified_child_output_is_accepted(monkeypatch):
    env = _good()
    monkeypatch.setattr(
        S, "_run_child", lambda payload, limits: json.dumps(env).encode()
    )
    assert (
        parse_tariff_document(b"<table/>", "html", D.profile()).values[0].item_id
        == "energy"
    )


def test_non_json_child_output_is_refused(monkeypatch):
    monkeypatch.setattr(S, "_run_child", lambda payload, limits: b"\xff not json")
    with pytest.raises(LiveParseFailed, match="child_output_invalid"):
        parse_tariff_document(b"<table/>", "html", D.profile())
