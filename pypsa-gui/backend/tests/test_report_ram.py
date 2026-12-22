"""The three RAM report chapters (DC study chain 33, PR4): reliability block diagram, FMECA, single points of
failure. Display-only, read through the worksheet route's own function, printed as stored and never combined,
every refusal a named state with no figures."""

from __future__ import annotations

import hashlib
import json
import logging
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from routers import reports as R
from services.adequacy.fmea_sweep_runner import FmecaRefusal
from services.reports import assemble, chapters as C, evidence as E

KW = dict(
    study_report=None, eh_report=None, worksheet=None, template_ledger={"ledger": []}
)
CC, MW = "adequacy_common_cause.json", "adequacy_maintenance.json"
RAM_KINDS = (C.STUDY_RAM_RBD, C.STUDY_RAM_FMECA, C.STUDY_RAM_SPOFS)

RBD_ROWS = [
    {
        "path": "Supply",
        "depth": 0,
        "name": "Supply",
        "kind": "series",
        "rule": "all must work",
        "capacity_mw": 10.0,
        "availability": 0.99,
        "unavailability": 0.01,
        "downtime_h_per_year": 87.6,
        "mttr_hours": None,
        "source": "",
        "note": "assumed failed for want of outage data: Feeder",
    },
    {
        "path": "Supply / Feeder",
        "depth": 1,
        "name": "Feeder",
        "kind": "component",
        "rule": "",
        "capacity_mw": 10.0,
        "availability": 0.995,
        "unavailability": 0.005,
        "downtime_h_per_year": 43.8,
        "mttr_hours": 24.0,
        "source": "generic",
        "note": "a note",
    },
]


def _row(name, spof):
    return {
        "mode_id": f"rbd:{name}:fail",
        "name": name,
        "role": "feeder",
        "failure_mode": "fails",
        "effect": "bus loses supply",
        "parent_block": "Supply",
        "lowest_cut_order": 1 if spof else 2,
        "spof": spof,
        "occurrence_per_year": 0.5,
        "severity_eur": 100.0,
        "detection": "monitored",
        "unavailability_contribution": 0.005,
        "criticality_eur_per_year": 50.0,
        "criticality_basis": "annualised",
        "redundancy_scenario": "n+1",
        "recommendation": "add a unit",
        "sweep_criticality_eur_per_year": None,
        "sweep_criticality_basis": None,
    }


FIG = {
    "rows": [_row("Feeder", True), _row("Spare", False)],
    "spofs": ["Feeder"],
    "critical_bus": "Bus A",
    "critical_peak_mw": 10.0,
    "voll_eur_per_mwh": None,
    "system_availability": 0.99,
    "criticality_basis": "annualised",
    "criticality_basis_text": "expected annual cost",
    "max_cut_order": 3,
    "truncated": False,
    "capped": False,
    "sweep_reference": "none",
    "not_credited": [
        {"name": "Idle", "component": "G1", "capacity_mw": 0.0, "note": "zero rating"}
    ],
    "rbd_rows": RBD_ROWS,
    "assumptions": [
        {
            "key": "voll",
            "label": "Value of lost load",
            "value": None,
            "shown": "not set",
            "source": "missing",
            "reason": "unserved energy is not priced",
        }
    ],
}
DIG = {CC: "a" * 64, MW: None}
CURRENT = {"state": "current", "figures": FIG, "network_revision": 7, "digests": DIG}


def _doc(**src):
    ev = E.collect_evidence(**KW, **src)
    return ev, assemble.evidence_only_document(
        ev, title="t", report_id="r", figure_pngs={}
    )


def _text(sec):
    return " ".join(str(getattr(b, "text", "")) for b in sec.blocks)


def test_without_the_source_there_is_no_chapter():
    ev, doc = _doc()
    assert not set(RAM_KINDS) & set(ev.sections)
    assert not set(RAM_KINDS) & {s.section_id for s in doc.sections}


def test_each_payload_is_pinned_whole():
    ident = {"network_revision": 7, "inputs_digests": DIG}
    assert C.study_ram_payload(C.STUDY_RAM_RBD, CURRENT) == {
        **ident,
        "rows": RBD_ROWS,
        "not_credited": FIG["not_credited"],
    }
    keys = C._RAM_ROW_KEYS[C.STUDY_RAM_FMECA]
    assert C.study_ram_payload(C.STUDY_RAM_FMECA, CURRENT) == {
        **ident,
        "rows": [{k: r[k] for k in keys} for r in FIG["rows"]],
        **{k: FIG[k] for k in C._RAM_FMECA_KEYS},
    }
    spof = {
        "name": "Feeder",
        "role": "feeder",
        "failure_mode": "fails",
        "effect": "bus loses supply",
        "lowest_cut_order": 1,
        "redundancy_scenario": "n+1",
        "recommendation": "add a unit",
    }
    assert C.study_ram_payload(C.STUDY_RAM_SPOFS, CURRENT) == {
        **ident,
        "spofs": ["Feeder"],
        "rows": [spof],
    }


def test_the_rbd_table_is_pinned_and_prints_stored_values_and_notes():
    ev, doc = _doc(ram=CURRENT)
    t = ev.tables[C.STUDY_RAM_RBD]
    assert t.rows == [
        [
            "Supply",
            "series",
            "all must work",
            "10.0 MW",
            "0.99",
            "0.01",
            "87.6 h/year",
            "not established",
            "",
            "assumed failed for want of outage data: Feeder",
        ],
        [
            "Supply / Feeder",
            "component",
            "",
            "10.0 MW",
            "0.995",
            "0.005",
            "43.8 h/year",
            "24.0 h",
            "generic",
            "a note",
        ],
        ["Idle", "not credited", "", "0.0 MW", "", "", "", "", "G1", "zero rating"],
    ]
    text = _text(next(s for s in doc.sections if s.section_id == C.STUDY_RAM_RBD))
    assert (
        "zero rating" in text and "not covered by the report's staleness check" in text
    )
    assert (
        "network revision 7" in text
        and "a" * 64 in text
        and "adequacy_maintenance.json: no file" in text
    )


def test_the_fmeca_table_prints_units_and_never_totals():
    ev, doc = _doc(ram=CURRENT)
    t = ev.tables[C.STUDY_RAM_FMECA]
    assert t.rows[0][:2] == ["Critical bus", "Bus A"]
    assert t.rows[1][:2] == ["Critical peak", "10.0 MW"]
    assert t.rows[2][:2] == ["Value of lost load", "not established"]
    assert t.rows[7] == [
        "Feeder",
        "feeder",
        "fails",
        "bus loses supply",
        "1",
        "True",
        "0.5 per year",
        "100.0 EUR",
        "monitored",
        "0.005",
        "50.0 EUR/year",
        "annualised",
        "n+1",
        "add a unit",
    ]
    assert "Sweep criticality" not in t.columns
    text = _text(next(s for s in doc.sections if s.section_id == C.STUDY_RAM_FMECA))
    assert "expected annual cost" in text and "unserved energy is not priced" in text
    assert "no finished contingency sweep" in text


def test_a_current_sweep_adds_its_columns_and_finish_time():
    fig = {
        **FIG,
        "sweep_reference": "current",
        "rows": [
            {
                **_row("Feeder", True),
                "sweep_criticality_eur_per_year": 12.5,
                "sweep_criticality_basis": "per year, measured by the sweep",
            },
            _row("Spare", False),
        ],
    }
    ev, doc = _doc(
        ram={**CURRENT, "figures": fig, "sweep_finished_at": "2030-01-01T00:00:00Z"}
    )
    t = ev.tables[C.STUDY_RAM_FMECA]
    assert t.columns[-2:] == ["Sweep criticality", "Sweep basis"]
    assert t.rows[7][-2:] == ["12.5 EUR/year", "per year, measured by the sweep"]
    assert "2030-01-01T00:00:00Z" in _text(
        next(s for s in doc.sections if s.section_id == C.STUDY_RAM_FMECA)
    )


def test_maintenance_note_and_calendar_print_as_stored_when_present_and_are_never_required():
    m = {
        "availability": 0.98,
        "overlap_h": 0.0,
        "maintenance_h": 48.0,
        "windows": 2,
        "text": "calendar words",
    }
    fig = {
        **FIG,
        "maintenance": m,
        "maintenance_note": "2 maintenance windows stored, not modelled here",
    }
    _, doc = _doc(ram={**CURRENT, "figures": fig})
    text = _text(next(s for s in doc.sections if s.section_id == C.STUDY_RAM_FMECA))
    assert "Maintenance note: 2 maintenance windows stored, not modelled here" in text
    assert (
        "availability 0.98, overlap 0.0 h, maintenance 48.0 h, windows 2. calendar words"
        in text
    )
    _, doc = _doc(ram=CURRENT)
    assert "Maintenance calendar" not in _text(
        next(s for s in doc.sections if s.section_id == C.STUDY_RAM_FMECA)
    )


def test_the_spof_table_lists_flagged_rows_in_stored_order_and_an_empty_list_is_stated():
    ev, _ = _doc(ram=CURRENT)
    assert ev.tables[C.STUDY_RAM_SPOFS].rows == [
        ["Feeder", "feeder", "fails", "bus loses supply", "1", "n+1", "add a unit"]
    ]
    none = {**FIG, "spofs": [], "rows": [_row("Spare", False)]}
    ev, _ = _doc(ram={**CURRENT, "figures": none})
    assert ev.tables[C.STUDY_RAM_SPOFS].rows == [
        ["none listed", "", "", "", "", "", ""]
    ]


@pytest.mark.parametrize(
    "kind,drop",
    [
        (C.STUDY_RAM_RBD, "rbd_rows"),
        (C.STUDY_RAM_FMECA, "rows"),
        (C.STUDY_RAM_SPOFS, "spofs"),
    ],
)
def test_a_missing_source_key_is_not_established_for_that_chapter_only(kind, drop):
    fig = {k: v for k, v in FIG.items() if k != drop}
    ev, doc = _doc(ram={**CURRENT, "figures": fig})
    broken = {kind, *((C.STUDY_RAM_SPOFS,) if drop == "rows" else ())}
    for other in RAM_KINDS:
        assert (ev.sections[other].status == "ok") == (other not in broken)
    sec = next(s for s in doc.sections if s.section_id == kind)
    assert sec.status == "not_established"
    assert "not established" in _text(sec) and "not in the expected form" in _text(sec)
    assert kind not in ev.tables


def test_the_literal_no_source_reasons():
    assert C.study_ram_reason(C.STUDY_RAM_RBD, None) == (
        "the reliability block diagram could not be read for this project: it is not established"
    )
    assert C.study_ram_reason(C.STUDY_RAM_FMECA, {}) == (
        "the failure modes and criticality could not be read for this project: they are not established"
    )
    assert C.study_ram_reason(C.STUDY_RAM_SPOFS, {"state": ""}) == (
        "the single points of failure could not be read for this project: they are not established"
    )


@pytest.mark.parametrize(
    "state", ["not_open", "busy", "unreadable", "refused", "mystery"]
)
def test_every_non_current_state_is_named_and_prints_no_figures(state):
    ev, doc = _doc(ram={"state": state, "message": "plain words", "figures": FIG})
    for kind in RAM_KINDS:
        sec = next(s for s in doc.sections if s.section_id == kind)
        assert sec.status == "not_established"
        assert "plain words" in _text(sec) and "not established" in _text(sec)
        assert kind not in ev.tables
        assert "Feeder" not in _text(sec)
    if state == "mystery":
        assert "not known (mystery)" in _text(
            next(s for s in doc.sections if s.section_id == C.STUDY_RAM_RBD)
        )
    else:
        assert "Python" not in json.dumps(C._RAM_STATES) and "Error" not in json.dumps(
            C._RAM_STATES
        )


def test_the_evidence_hash_is_byte_equal_with_and_without_the_chapters():
    base = E.collect_evidence(**KW)
    assert E.evidence_hash(E.collect_evidence(**KW, ram=CURRENT)) == E.evidence_hash(
        base
    )
    assert E.evidence_hash(
        E.collect_evidence(**KW, ram={"state": "busy"})
    ) == E.evidence_hash(base)
    # Literal, computed on master for this fixture (no chapter).
    assert (
        E.evidence_hash(base)
        == "f5ed59858366d0f01f01e9af9a660f2305ebfe9566aa4efc201bc00c63b609aa"
    )


def test_display_only_and_ordered_after_load_before_limitations():
    assert set(RAM_KINDS) <= set(E.DISPLAY_ONLY_KINDS)
    ev, doc = _doc(ram=CURRENT, time_base={"state": "busy"})
    order = [s.section_id for s in doc.sections if s.section_id.startswith("study_")]
    assert order[order.index(C.STUDY_TIME_BASE) + 1 :] == [*RAM_KINDS]


def test_every_stored_fmeca_key_is_printed():
    ev, doc = _doc(ram=CURRENT)
    payload = ev.sections[C.STUDY_RAM_FMECA].payload
    assert set(C._RAM_FMECA_KEYS) <= set(payload)
    assert set(C._RAM_ROW_KEYS[C.STUDY_RAM_FMECA]) <= set(payload["rows"][0])
    t = ev.tables[C.STUDY_RAM_FMECA]
    assert all(len(r) == len(t.columns) for r in t.rows)


# ── the source function ──────────────────────────────────────────────────


class _Ctx(SimpleNamespace):
    pass


@pytest.fixture
def route(monkeypatch, tmp_path):
    from routers import results
    from services import study_chain
    from services.pypsa_service import PyPSAService

    ctx = _Ctx(network_revision=7, storage_dir=tmp_path, loaded_project="p")
    holder = {"ctx": ctx, "active": ctx}
    monkeypatch.setattr(study_chain, "_resident", lambda name, key: holder["ctx"])
    monkeypatch.setattr(
        PyPSAService, "get_active_context", staticmethod(lambda: holder["active"])
    )
    calls = {"fn": lambda: FIG}
    monkeypatch.setattr(results, "_fmeca_payload", lambda: calls["fn"]())
    monkeypatch.setattr(results, "_state", {})
    return SimpleNamespace(
        ctx=ctx, holder=holder, calls=calls, dir=tmp_path, results=results
    )


PROJECT = SimpleNamespace(name="p", registry_key="k")


def test_the_source_reads_the_routes_figures_with_revision_and_digests(route):
    (route.dir / CC).write_bytes(b"{}")
    out = R._study_ram_source(PROJECT)["ram"]
    assert out == {
        "state": "current",
        "figures": FIG,
        "network_revision": 7,
        "digests": {CC: hashlib.sha256(b"{}").hexdigest(), MW: None},
    }


def test_the_source_adds_the_sweep_finish_time_only_for_a_current_sweep(route):
    route.results._state["fmea_sweep"] = {"finished_at": "T1"}
    assert "sweep_finished_at" not in R._study_ram_source(PROJECT)["ram"]
    route.calls["fn"] = lambda: {**FIG, "sweep_reference": "current"}
    assert R._study_ram_source(PROJECT)["ram"]["sweep_finished_at"] == "T1"


def test_not_open_when_the_project_is_not_the_active_network(route):
    route.holder["active"] = _Ctx()
    assert R._study_ram_source(PROJECT)["ram"]["state"] == "not_open"
    route.holder["ctx"] = None
    assert R._study_ram_source(PROJECT)["ram"]["state"] == "not_open"


def test_a_revision_move_during_the_read_is_busy(route):
    def move():
        route.ctx.network_revision = 8
        return FIG

    route.calls["fn"] = move
    assert R._study_ram_source(PROJECT)["ram"]["state"] == "busy"


@pytest.mark.parametrize("which", ["resident", "active"])
def test_a_context_swap_at_the_same_revision_is_busy(route, which):
    def swap():
        route.holder["ctx" if which == "resident" else "active"] = _Ctx(
            network_revision=7, storage_dir=route.dir
        )
        return FIG

    route.calls["fn"] = swap
    assert R._study_ram_source(PROJECT)["ram"]["state"] == "busy"


@pytest.mark.parametrize(
    "before,write",
    [
        (None, b"{}"),  # appeared
        (b"{}", None),  # vanished
        (b"{}", b"[]"),  # changed
    ],
)
def test_a_sidecar_write_during_the_read_is_busy_with_no_figures(route, before, write):
    path = route.dir / CC
    if before is not None:
        path.write_bytes(before)

    def inject():
        if write is None:
            path.unlink()
        else:
            path.write_bytes(write)
        return FIG

    route.calls["fn"] = inject
    out = R._study_ram_source(PROJECT)["ram"]
    assert out["state"] == "busy" and "figures" not in out


def test_the_maintenance_sidecar_is_bracketed_too(route):
    def inject():
        (route.dir / MW).write_bytes(b"{}")
        return FIG

    route.calls["fn"] = inject
    assert R._study_ram_source(PROJECT)["ram"]["state"] == "busy"


def test_a_fmeca_refusal_reads_refused_with_its_message_not_unreadable(route):
    def refuse():
        raise FmecaRefusal("no critical bus")

    route.calls["fn"] = refuse
    assert R._study_ram_source(PROJECT)["ram"] == {
        "state": "refused",
        "message": "no critical bus",
    }


def test_a_period_without_a_diagram_reads_refused(route):
    message = "in 2030, nothing supplies the source bus dc_mv"

    def refuse():
        raise HTTPException(
            422,
            {
                "error_kind": "fmeca_period_no_diagram",
                "message": message,
                "periods": [],
            },
        )

    route.calls["fn"] = refuse
    assert R._study_ram_source(PROJECT)["ram"] == {
        "state": "refused",
        "message": message,
    }


def test_the_routes_own_422_refusal_reads_refused(route):
    def refuse():
        raise HTTPException(422, "no critical bus")

    route.calls["fn"] = refuse
    assert R._study_ram_source(PROJECT)["ram"] == {
        "state": "refused",
        "message": "no critical bus",
    }


def test_busy_and_named_input_errors_and_unknown(route):
    def raiser(exc):
        def f():
            raise exc

        return f

    route.calls["fn"] = raiser(
        HTTPException(409, {"error_kind": "network_busy", "message": "m"})
    )
    assert R._study_ram_source(PROJECT)["ram"]["state"] == "busy"
    route.calls["fn"] = raiser(
        HTTPException(
            422, {"error_kind": "cc_unreadable", "message": "the groups file"}
        )
    )
    assert R._study_ram_source(PROJECT)["ram"] == {
        "state": "unreadable",
        "message": "the groups file",
    }
    route.calls["fn"] = raiser(HTTPException(500))
    assert R._study_ram_source(PROJECT)["ram"]["state"] == "unknown"


def test_os_and_value_errors_are_unreadable_logged_and_a_bug_is_not_swallowed(
    route, caplog
):
    def raiser(exc):
        def f():
            raise exc

        return f

    for exc in (OSError("disk"), ValueError("bad")):
        route.calls["fn"] = raiser(exc)
        with caplog.at_level(logging.WARNING):
            out = R._study_ram_source(PROJECT)["ram"]
        assert out == {"state": "unreadable", "message": ""}
    assert "reliability model not read" in caplog.text
    route.calls["fn"] = raiser(KeyError("bug"))
    with pytest.raises(KeyError):
        R._study_ram_source(PROJECT)


def test_the_unreadable_text_names_what_cannot_be_read_not_a_python_class():
    text = C.study_ram_reason(C.STUDY_RAM_RBD, {"state": "unreadable", "message": ""})
    assert text.startswith(
        "the project's reliability diagram or its saved reliability inputs could not be read"
    )
    assert "OSError" not in text and "ValueError" not in text


# ── malformed sources: no chapter, no crash (mutant survivors) ───────────


@pytest.mark.parametrize("kind", RAM_KINDS)
@pytest.mark.parametrize(
    "src",
    [
        None,
        [],
        {"state": "current", "figures": None},
        {"state": "current", "figures": [FIG]},
    ],
)
def test_a_source_that_is_not_a_figures_dict_gives_no_payload(kind, src):
    assert C.study_ram_payload(kind, src) is None


def _with(**fig):
    return {**CURRENT, "figures": {**FIG, **fig}}


@pytest.mark.parametrize(
    "kind,key", [(C.STUDY_RAM_RBD, "rbd_rows"), (C.STUDY_RAM_FMECA, "rows")]
)
@pytest.mark.parametrize("bad", [[], "rows", [1, 2], [FIG["rows"][0], 3]])
def test_empty_or_non_dict_rows_give_no_payload(kind, key, bad):
    assert C.study_ram_payload(kind, _with(**{key: bad})) is None


@pytest.mark.parametrize("bad", ["rows", [1], [FIG["rows"][0], 3]])
def test_spof_rows_must_be_a_list_of_dicts(bad):
    assert C.study_ram_payload(C.STUDY_RAM_SPOFS, _with(rows=bad)) is None


@pytest.mark.parametrize("bad", [None, "x", {"a": 1}])
def test_the_rbd_needs_a_not_credited_list(bad):
    assert C.study_ram_payload(C.STUDY_RAM_RBD, _with(not_credited=bad)) is None
    assert C.study_ram_payload(C.STUDY_RAM_RBD, _with(not_credited=[])) is not None


@pytest.mark.parametrize("key", C._RAM_FMECA_KEYS)
def test_the_fmeca_needs_every_stored_key(key):
    fig = {k: v for k, v in FIG.items() if k != key}
    assert C.study_ram_payload(C.STUDY_RAM_FMECA, {**CURRENT, "figures": fig}) is None


def test_the_fmeca_assumptions_must_be_a_list():
    assert C.study_ram_payload(C.STUDY_RAM_FMECA, _with(assumptions="x")) is None


@pytest.mark.parametrize("digests", [None, {}])
def test_a_source_without_digests_has_an_empty_identity(digests):
    assert (
        C.study_ram_payload(C.STUDY_RAM_RBD, {**CURRENT, "digests": digests})[
            "inputs_digests"
        ]
        == {}
    )


def test_a_reason_without_a_message_never_prints_none():
    for src in ({"state": "busy"}, {"state": "busy", "message": None}):
        text = C.study_ram_reason(C.STUDY_RAM_RBD, src)
        assert "None" not in text and text.endswith("not established.")


def test_no_not_credited_line_when_nothing_is_not_credited():
    _, doc = _doc(ram=_with(not_credited=[]))
    assert "Not credited" not in _text(
        next(s for s in doc.sections if s.section_id == C.STUDY_RAM_RBD)
    )


def test_the_sidecar_digests_of_a_network_with_no_project_folder_are_none():
    assert R._ram_sidecar_digests(None) == {CC: None, MW: None}


def test_the_source_with_no_context_and_no_active_network_is_not_open(route):
    route.holder["ctx"] = None
    route.holder["active"] = None
    assert R._study_ram_source(PROJECT)["ram"]["state"] == "not_open"


@pytest.mark.parametrize("record", [None, [], "x"])
def test_a_non_dict_sweep_record_adds_no_finish_time(route, record):
    route.calls["fn"] = lambda: {**FIG, "sweep_reference": "current"}
    route.results._state["fmea_sweep"] = record
    assert "sweep_finished_at" not in R._study_ram_source(PROJECT)["ram"]


def test_a_non_dict_figures_value_is_carried_without_a_crash(route):
    route.calls["fn"] = lambda: []
    out = R._study_ram_source(PROJECT)["ram"]
    assert out["state"] == "current" and "sweep_finished_at" not in out
    assert C.study_ram_payload(C.STUDY_RAM_RBD, out) is None


def test_an_input_error_without_a_message_reads_unreadable_with_an_empty_message(route):
    def raiser():
        raise HTTPException(422, {"error_kind": "cc_unreadable"})

    route.calls["fn"] = raiser
    assert R._study_ram_source(PROJECT)["ram"] == {"state": "unreadable", "message": ""}


def test_empty_worksheet_rows_are_not_established_for_the_spofs_too():
    assert C.study_ram_payload(C.STUDY_RAM_SPOFS, _with(rows=[])) is None


def test_the_spofs_chapter_states_the_stored_flag_list_and_where_the_table_comes_from():
    _, doc = _doc(ram=CURRENT)
    text = _text(next(s for s in doc.sections if s.section_id == C.STUDY_RAM_SPOFS))
    assert (
        "Flagged by the worksheet as single points of failure: Feeder. The table lists the worksheet rows"
        in text
    )
    _, doc = _doc(ram=_with(spofs=[], rows=[_row("Spare", False)]))
    assert "single points of failure: none." in _text(
        next(s for s in doc.sections if s.section_id == C.STUDY_RAM_SPOFS)
    )


def test_a_sweep_record_that_appears_or_is_replaced_during_the_read_is_busy(route):
    old = {"status": "done", "finished_at": "T1"}

    def appear():
        route.results._state["fmea_sweep"] = {"status": "done", "finished_at": "T1"}
        return {**FIG, "sweep_reference": "current"}

    route.calls["fn"] = appear
    assert R._study_ram_source(PROJECT)["ram"]["state"] == "busy"
    route.results._state["fmea_sweep"] = old

    def replace():
        # Same status and finish time, a different record: still a swap.
        route.results._state["fmea_sweep"] = {"status": "done", "finished_at": "T1"}
        return {**FIG, "sweep_reference": "current"}

    route.calls["fn"] = replace
    assert R._study_ram_source(PROJECT)["ram"]["state"] == "busy"
    route.results._state["fmea_sweep"] = old

    def finish():
        old["finished_at"] = "T2"
        return FIG

    route.calls["fn"] = finish
    assert R._study_ram_source(PROJECT)["ram"]["state"] == "busy"


def test_an_unmoved_sweep_record_is_read_and_its_finish_time_is_the_one_bracketed(
    route,
):
    route.results._state["fmea_sweep"] = {"status": "done", "finished_at": "T1"}
    route.calls["fn"] = lambda: {**FIG, "sweep_reference": "current"}
    assert R._study_ram_source(PROJECT)["ram"]["sweep_finished_at"] == "T1"


def test_no_sweep_says_it_is_for_this_server_session():
    _, doc = _doc(ram=CURRENT)
    text = _text(next(s for s in doc.sections if s.section_id == C.STUDY_RAM_FMECA))
    assert (
        "Sweep cross-check: no finished contingency sweep in this server session"
        in text
    )


def test_the_chapter_order_through_the_real_assemble_with_load_and_limitations_present():
    _, doc = _doc(
        ram=CURRENT,
        time_base={"state": "busy"},
        study_chain={"stages": []},
        study_assumptions={"rows": []},
        dc_load={"state": "none"},
    )
    ids = [s.section_id for s in doc.sections if s.section_id.startswith("study_")]
    assert ids == [
        C.STUDY_METHOD,
        C.STUDY_INPUTS,
        C.STUDY_TIME_BASE,
        C.STUDY_LOAD,
        *RAM_KINDS,
        C.STUDY_LIMITATIONS,
        C.STUDY_RECOMMENDATIONS,
        C.STUDY_RAM_BASIS,
    ]


def test_the_refused_reason_is_pinned_literally():
    assert C.study_ram_reason(
        C.STUDY_RAM_FMECA, {"state": "refused", "message": "no critical bus"}
    ) == (
        "the project's network has no reliability diagram to read: not established. no critical bus"
    )


def test_a_read_failure_is_logged_with_its_traceback(route, caplog):
    def boom():
        raise OSError("disk")

    route.calls["fn"] = boom
    with caplog.at_level(logging.WARNING):
        R._study_ram_source(PROJECT)
    rec = [r for r in caplog.records if "reliability model not read" in r.getMessage()]
    assert rec and rec[0].exc_info and rec[0].levelno == logging.WARNING


def test_a_solver_config_replaced_during_the_read_is_busy(route):
    route.results._state["solver_config"] = {"voll": 1.0}

    def replace():
        route.results._state["solver_config"] = {"voll": 2.0}
        return FIG

    route.calls["fn"] = replace
    assert R._study_ram_source(PROJECT)["ram"]["state"] == "busy"


def test_a_solver_config_that_appears_during_the_read_is_busy(route):
    def appear():
        route.results._state["solver_config"] = {"voll": 2.0}
        return FIG

    route.calls["fn"] = appear
    assert R._study_ram_source(PROJECT)["ram"]["state"] == "busy"


def test_an_unmoved_solver_config_and_sweep_read_current(route):
    route.results._state["solver_config"] = {"voll": 1.0}
    route.results._state["fmea_sweep"] = {"status": "done", "finished_at": "T1"}
    assert R._study_ram_source(PROJECT)["ram"]["state"] == "current"


def test_a_sweep_whose_only_change_is_its_status_during_the_read_is_busy(route):
    rec = {"status": "running", "finished_at": None}
    route.results._state["fmea_sweep"] = rec

    def cancel():
        rec["status"] = "cancelled"
        return FIG

    route.calls["fn"] = cancel
    assert R._study_ram_source(PROJECT)["ram"]["state"] == "busy"
