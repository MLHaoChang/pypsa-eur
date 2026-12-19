"""DC chain 33 PR5: the stored BESS requirement rows (load chapter) and the study-chain RAM stage record (RBD
chapter), display-only and printed as stored."""

from __future__ import annotations

import json
import logging
from types import SimpleNamespace

import pytest

from services.reports import assemble, chapters as C, evidence as E
from services.reports.docx_writer import tokenize_inline
from tests.test_report_ram import CURRENT as RAM_CURRENT
from tests.test_report_study_inputs_load import VIEW

KW = dict(
    study_report=None, eh_report=None, worksheet=None, template_ledger={"ledger": []}
)
#: Computed on master (before this change) for KW alone.
MASTER_HASH = "f5ed59858366d0f01f01e9af9a660f2305ebfe9566aa4efc201bc00c63b609aa"
LONG = 0.1234567890123456789


def _table(**over):
    t = {
        "schema": 1,
        "notes": ["role-less split stores are not modelled"],
        "groups": {
            "load_side": {
                "units": ["bess1"],
                "quantities": {
                    "power_mw": {
                        "label": "Power",
                        "unit": "MW",
                        "status": "sized",
                        "value": LONG,
                        "binding_stage": 2,
                        "reason": None,
                        "held": 3.5,
                        "shortfall": 1.25,
                    },
                    "strings": {
                        "label": "Strings",
                        "unit": "strings",
                        "status": "not_sized",
                        "value": None,
                        "binding_stage": None,
                        "reason": "no driver",
                        "held": None,
                        "shortfall": None,
                    },
                },
                "availability": {
                    "label": "Backup availability",
                    "value_pct": 99.99,
                    "target_pct": 99.9,
                    "strings": 4,
                    "indicative": True,
                    "verdict_note": "meets the floor",
                    "note": "n",
                },
                "note": None,
            }
        },
    }
    t.update(over)
    return t


def _rec(table=None, **over):
    r = {
        "job_id": "job-7",
        "status": "done",
        "finished_at": "2026-12-01T10:00:00Z",
        "intents": [
            {
                "intent": "base",
                "outcome": "ok",
                "bess_requirement": _table() if table is None else table,
            }
        ],
    }
    r.update(over)
    return r


def _doc(**src):
    ev = E.collect_evidence(**KW, **src)
    return ev, assemble.evidence_only_document(
        ev, title="t", report_id="r", figure_pngs={}
    )


def _text(doc, sid):
    sec = next(s for s in doc.sections if s.section_id == sid)
    return " ".join(str(getattr(b, "text", "")) for b in sec.blocks)


def _load(rec, **kw):
    ev, doc = _doc(dc_load=VIEW, bess_record=rec, **kw)
    return ev, _text(doc, C.STUDY_LOAD)


def test_the_stored_table_prints_unrounded_with_identity_and_the_currency_disclaimer():
    ev, text = _load(_rec())
    assert "job-7" in text and "not covered by the report's staleness check" in text
    assert "currency not checked here" in text
    assert str(LONG) in text or any(
        str(LONG) in c for r in ev.tables[C.STUDY_LOAD].rows for c in r
    )
    rows = [
        r for r in ev.tables[C.STUDY_LOAD].rows if "base / load_side: Power" in r[0]
    ]
    assert (
        rows
        and rows[0][1] == f"{LONG} MW"
        and "held 3.5 MW, shortfall 1.25 MW" in rows[0][3]
    )
    assert "no driver" in " ".join(" ".join(r) for r in ev.tables[C.STUDY_LOAD].rows)
    assert (
        "indicative only" in text
        and "meets the floor" in text
        and "role-less split" in text
    )


@pytest.mark.parametrize("schema", ["1", 1.0, True, 2, None])
def test_any_schema_but_the_int_one_is_unknown_and_shows_no_figures(schema):
    ev, text = _load(_rec(_table(schema=schema)))
    assert (
        f"unknown schema ({schema if schema is not None else 'not established'})"
        in text
    )
    assert not [r for r in ev.tables[C.STUDY_LOAD].rows if "base /" in r[0]]
    assert str(LONG) not in text


def test_refused_none_and_unreadable_entries_are_named_never_zero():
    _, text = _load(_rec({"refused": "no stage-4 inputs"}))
    assert "refused: no stage-4 inputs" in text
    _, text = _load(
        _rec(table=None) | {"intents": [{"intent": "x", "bess_requirement": None}]}
    )
    assert "no requirement table is held" in text
    _, text = _load(_rec() | {"intents": "garbage"})
    assert "could not be read" in text
    _, text = _load(
        _rec() | {"intents": [{"intent": "x", "bess_requirement": ["a"]}, "junk"]}
    )
    assert "could not be read" in text


def test_no_record_in_this_process_says_not_run_in_this_server_session():
    for rec in (None, "x"):
        _, text = _load(rec)
        assert "not run in this server session" in text


def test_a_stale_load_run_still_carries_the_bess_lines_in_its_note():
    _, doc = _doc(dc_load={"state": "none"}, bess_record=_rec())
    assert "job-7" in _text(doc, C.STUDY_LOAD)


def test_stored_markup_is_printed_as_data():
    t = _table(notes=["**bold** [x](http://evil) `c`"])
    t["groups"]["load_side"]["quantities"]["power_mw"]["label"] = "*it*"
    ev, text = _load(_rec(t))
    kinds = {k for k, _, _ in tokenize_inline(text) if k != "text"}
    assert not kinds, kinds
    for row in ev.tables[C.STUDY_LOAD].rows:
        assert not {k for c in row for k, _, _ in tokenize_inline(c) if k != "text"}


def _ram_rec(**over):
    r = {
        "artefact_id": "scenario_bundle_ram.json#run-9",
        "run_id": "run-9",
        "target_availability": 0.999,
        "floor": {"mw": 12.5, "refused": None},
        "check": {"ok": True},
    }
    r.update(over)
    return r


def _ram(record, ram=RAM_CURRENT):
    return _doc(ram=ram, ram_record=record)


def test_the_ram_record_prints_as_stored_in_the_rbd_chapter_only():
    _, doc = _ram({"record": _ram_rec()})
    t = _text(doc, C.STUDY_RAM_RBD)
    assert (
        "run-9" in t
        and "scenario_bundle_ram.json#run-9" in t
        and "Target availability: 0.999" in t
    )
    assert (
        '"mw": 12.5' in t
        and '"ok": true' in t
        and "not covered by the report's staleness check" in t
    )
    assert "run-9" not in _text(doc, C.STUDY_RAM_FMECA) + _text(doc, C.STUDY_RAM_SPOFS)


def test_a_missing_record_adds_nothing_and_an_unreadable_one_says_so():
    _, doc = _ram(None)
    assert "scenario_bundle_ram" not in _text(doc, C.STUDY_RAM_RBD)
    _, doc = _ram({"record": None})
    assert "could not be read" in _text(doc, C.STUDY_RAM_RBD)


def test_a_record_with_odd_field_types_prints_never_raises():
    rec = _ram_rec(
        floor="12", check=[1, {"a": None}], run_id=None, target_availability="x"
    )
    _, doc = _ram({"record": rec})
    t = _text(doc, C.STUDY_RAM_RBD)
    assert (
        "Floor: 12 (stored in an unexpected form)" in t and "run not established" in t
    )
    rec = {"floor": {1: object()}}
    _, doc = _ram({"record": rec})
    assert "Floor:" in _text(doc, C.STUDY_RAM_RBD)


def test_the_record_shows_with_a_not_current_ram_section():
    _, doc = _ram({"record": _ram_rec()}, ram={"state": "busy", "message": ""})
    assert "run-9" in _text(doc, C.STUDY_RAM_RBD)


def test_the_maintenance_note_prints_as_stored():
    fig = dict(
        RAM_CURRENT["figures"],
        maintenance_note="Windows are not read by the RBD (note).",
    )
    _, doc = _ram(None, ram=dict(RAM_CURRENT, figures=fig))
    assert "Maintenance note: Windows are not read by the RBD (note)." in _text(
        doc, C.STUDY_RAM_FMECA
    )


STATES_BESS = [None, _rec(), _rec({"refused": "r"}), _rec(_table(schema=2))]
STATES_RAM = [None, {"record": _ram_rec()}, {"record": None}]


def test_the_hash_is_the_masters_across_every_state_of_both_sources():
    assert E.evidence_hash(E.collect_evidence(**KW)) == MASTER_HASH
    for b in STATES_BESS:
        for r in STATES_RAM:
            ev = E.collect_evidence(
                **KW, dc_load=VIEW, ram=RAM_CURRENT, bess_record=b, ram_record=r
            )
            assert E.evidence_hash(ev) == MASTER_HASH
            assert not any("BESS" in x or "RAM stage" in x for x in ev.not_established)


# ── the route's sources ─────────────────────────────────────────────────────────


@pytest.fixture
def jobs(monkeypatch):
    from services.compare import intent_jobs

    store = {}
    monkeypatch.setattr(
        intent_jobs, "bess_requirements", lambda project: store.get(project)
    )
    return store


def _src(tmp_path, project="u1"):
    from routers import reports

    return reports._study_record_sources(SimpleNamespace(uuid=project), tmp_path)


def test_another_projects_record_never_prints(jobs, tmp_path):
    jobs["other"] = _rec()
    assert _src(tmp_path, "u1")["bess_record"] is None
    jobs["u1"] = _rec()
    assert _src(tmp_path, "u1")["bess_record"]["job_id"] == "job-7"


def test_no_file_is_no_source_and_a_read_writes_nothing(jobs, tmp_path):
    assert "ram_record" not in _src(tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_a_good_file_is_read_as_stored(jobs, tmp_path):
    (tmp_path / "scenario_bundle_ram.json").write_text(json.dumps(_ram_rec()))
    assert _src(tmp_path)["ram_record"] == {"record": _ram_rec()}


@pytest.mark.parametrize(
    "data",
    [b"\xff\xfe\x00not utf8", b"[" * 200000 + b"]" * 200000, b"{bad", b"[1]", b"7"],
)
def test_an_unreadable_file_reads_could_not_be_read_never_500(
    jobs, tmp_path, data, caplog
):
    (tmp_path / "scenario_bundle_ram.json").write_bytes(data)
    with caplog.at_level(logging.WARNING):
        src = _src(tmp_path)
    assert src["ram_record"] == {"record": None}
    _, doc = _ram(src["ram_record"])
    assert "could not be read" in _text(doc, C.STUDY_RAM_RBD)


# ── survivors of the first mutant run ───────────────────────────────────────────


def test_a_group_note_and_a_missing_held_value_print():
    t = _table()
    t["groups"]["load_side"]["note"] = "holds no unit"
    ev, text = _load(_rec(t))
    assert "base / load_side: holds no unit" in text
    strings = [r for r in ev.tables[C.STUDY_LOAD].rows if r[0].endswith("Strings")][0]
    assert strings[1:] == ["not sized", "not sized: no driver", "not established"]
    _, text = _load(_rec(_table(groups={"g": {"note": None}})))
    assert "base / g:" not in text


def test_a_quantity_that_is_not_an_object_prints_as_not_established_never_raises():
    t = _table()
    t["groups"]["load_side"]["quantities"] = {"power_mw": "junk"}
    ev, _ = _load(_rec(t))
    row = [r for r in ev.tables[C.STUDY_LOAD].rows if "load_side" in r[0]][0]
    assert row[1] == "not sized"


def test_a_payload_without_the_bess_keys_still_renders_the_default_line():
    payload = C.study_load_payload(VIEW)
    for k in ("bess_rows", "bess_lines"):
        payload.pop(k)
    assert C.NO_BESS_SIZING in C.study_load_disclosures(payload)
    assert C.study_load_table(payload, "/p").rows


def test_a_table_without_schema_or_refused_is_unknown_and_a_refused_key_beside_schema_one_is_a_table():
    t = _table()
    t.pop("schema")
    _, text = _load(_rec(t))
    assert "unknown schema (not established)" in text
    ev, text = _load(_rec(_table(refused="x")))
    assert "refused: x" not in text and any(
        "base /" in r[0] for r in ev.tables[C.STUDY_LOAD].rows
    )


def test_the_unexpected_form_note_names_only_a_scalar_floor_or_check():
    _, doc = _ram({"record": _ram_rec(floor="12", check=None, target_availability="x")})
    t = _text(doc, C.STUDY_RAM_RBD)
    assert "Floor: 12 (stored in an unexpected form)" in t
    assert "Check: not established" in t and "Check: not established (stored" not in t
    assert "Target availability: x" in t and "Target availability: x (stored" not in t
    _, doc = _ram({"record": _ram_rec()})
    assert "(stored in an unexpected form)" not in _text(doc, C.STUDY_RAM_RBD)
