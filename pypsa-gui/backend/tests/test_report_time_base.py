"""The "Time base and fidelity" report chapter (DC study chain 33, PR3): display-only, read through the
time-base route's own function, printed as stored, every refusal a named state with no figures."""

from __future__ import annotations

import json
import logging

import pytest

from services.reports import assemble, chapters as C, evidence as E
from tests.test_time_base_fidelity import _hand_net

KW = dict(
    study_report=None, eh_report=None, worksheet=None, template_ledger={"ledger": []}
)


def _day(date, weight, sid=None):
    return {
        "month": date[:7],
        "date": date,
        "start": date + "T00:00:00",
        "weight_days": weight,
        "stress_id": sid,
        "load_multiplier": 1.0,
        "availability_multiplier": 1.0,
    }


FIG = {
    "n_days": 12,
    "steps_linked": 288,
    "steps_full": 8760,
    "total_hours": 8760.0,
    "metrics": [
        {
            "id": "severity",
            "label": "Energy from other sources",
            "full": 69000.0,
            "linked": 68760.0,
            "error_pct": -0.34782608695652173,
            "reason": None,
        },
        {
            "id": "peak_net_load",
            "label": "Peak net load",
            "full": 0.0,
            "linked": 17.0,
            "error_pct": None,
            "reason": "Peak net load: the full year's figure is zero, so no error can be worked out.",
        },
    ],
    "score": {
        "value": None,
        "band": None,
        "basis": "worst metric error",
        "worst_metric": None,
        "worst_error_pct": None,
        "tolerance_pct": 3.0,
        "fair_pct": 10.0,
        "reason": "no error.",
    },
    "stress_cases": [
        {
            "id": "best",
            "name": "Best",
            "probability": 0.3,
            "severity_mwh": 68760.0,
            "peak_net_load_mw": 17.0,
            "renewable_yield_mwh": 26280.0,
            "days": [_day("2030-01-20", 31.0), _day("2030-02-18", 28.0, "cold")],
        }
    ],
    "duration_curves": {"full": {}, "linked": {}},
    "member_traces": [{"id": "best"}],
    "notes": ["Cost and storage throughput are not evaluated in this view."],
}
CURRENT = {"state": "current", "figures": FIG, "network_revision": 7}


def _doc(**src):
    ev = E.collect_evidence(**KW, **src)
    return ev, assemble.evidence_only_document(
        ev, title="t", report_id="r", figure_pngs={}
    )


def _text(sec):
    return " ".join(str(getattr(b, "text", "")) for b in sec.blocks)


def test_without_the_source_there_is_no_chapter():
    ev, doc = _doc()
    assert C.STUDY_TIME_BASE not in ev.sections
    assert all(s.section_id != C.STUDY_TIME_BASE for s in doc.sections)


def test_the_payload_is_pinned_whole_and_drops_only_the_plot_series():
    payload = C.study_time_base_payload(CURRENT)
    assert payload == {
        **{
            k: v
            for k, v in FIG.items()
            if k not in ("duration_curves", "member_traces")
        },
        "network_revision": 7,
    }


def test_the_table_is_pinned_row_by_row_and_prints_values_as_stored():
    ev, _ = _doc(time_base=CURRENT)
    t = ev.tables[C.STUDY_TIME_BASE]
    assert t.columns == ["Quantity", "Value", "Note"]
    assert t.rows[:8] == [
        ["Representative days", "12", "linked days standing in for the year"],
        ["Steps, linked days", "288", ""],
        ["Steps, full year", "8760", ""],
        ["Total hours", "8760.0 h", "equal on both sides"],
        ["Energy from other sources, full year", "69000.0", ""],
        ["Energy from other sources, linked days", "68760.0", ""],
        ["Energy from other sources, error", "-0.34782608695652173 %", ""],
        ["Peak net load, full year", "0.0", ""],
    ]
    by_q = {r[0]: r for r in t.rows}
    assert by_q["Peak net load, error"][1] == "not established"
    assert "zero" in by_q["Peak net load, error"][2]
    assert by_q["Fidelity score"][1] == "not established"
    assert by_q["Stress case best: severity_mwh"][1] == "68760.0 MWh"
    assert by_q["Stress case best: day 2030-02-18"] == [
        "Stress case best: day 2030-02-18",
        "28.0 days",
        "month 2030-02; stress cold; load x1.0; availability x1.0",
    ]
    assert "None" not in json.dumps(t.rows)


def test_the_chapter_says_it_is_a_live_read_outside_the_staleness_check():
    _, doc = _doc(time_base=CURRENT)
    sec = next(s for s in doc.sections if s.section_id == C.STUDY_TIME_BASE)
    text = _text(sec)
    assert sec.status == "ok" and "not covered by the report's staleness check" in text
    assert "Cost and storage throughput are not evaluated" in text
    assert "network revision 7" in text


@pytest.mark.parametrize(
    "src, word",
    [
        ({"state": "not_open", "message": "The project is not open."}, "not open"),
        (
            {"state": "not_linked", "message": "No linked days."},
            "does not use linked representative days",
        ),
        (
            {"state": "unreadable", "message": "The year is not whole."},
            "could not be read",
        ),
        ({"state": "busy", "message": ""}, "being written to"),
        ({"state": "unknown", "message": ""}, "not known (unknown)"),
        ({"state": "weird"}, "not known (weird)"),
        ({"state": "current", "figures": {"n_days": 12}}, "not in the expected form"),
        ({"state": "current", "figures": "x"}, "not in the expected form"),
        (
            {"state": "current", "figures": {**FIG, "metrics": [1]}},
            "not in the expected form",
        ),
        (
            {"state": "current", "figures": {**FIG, "stress_cases": [{"days": None}]}},
            "not in the expected form",
        ),
        (
            {"state": "current", "figures": {**FIG, "score": "x"}},
            "not in the expected form",
        ),
        (
            {"state": "current", "figures": {**FIG, "stress_cases": "x"}},
            "not in the expected form",
        ),
        (
            {"state": "current", "figures": {**FIG, "stress_cases": [1]}},
            "not in the expected form",
        ),
        (
            {"state": "current", "figures": {**FIG, "notes": "x"}},
            "not in the expected form",
        ),
        (
            {"state": "current", "figures": {**FIG, "metrics": "x"}},
            "not in the expected form",
        ),
        (
            {"state": "current", "figures": {**FIG, "metrics": {}}},
            "not in the expected form",
        ),
        (
            {"state": "current", "figures": {**FIG, "stress_cases": {}}},
            "not in the expected form",
        ),
        (
            {"state": "current", "figures": list(C._TIME_BASE_KEYS)},
            "not in the expected form",
        ),
        ({"state": "not_open", "figures": FIG}, "not open"),
        ({}, "not established"),
        ("junk", "not established"),
    ],
)
def test_every_state_but_current_names_itself_and_prints_no_figure(src, word):
    ev, doc = _doc(time_base=src)
    sec = ev.sections[C.STUDY_TIME_BASE]
    assert sec.status == "not_established" and C.STUDY_TIME_BASE not in ev.tables
    assert word in (sec.note or "") and "not established" in sec.note
    assert "8760" not in (sec.note or "") and "None" not in (sec.note or "")


def test_the_hash_is_unchanged_across_every_state():
    base = E.evidence_hash(E.collect_evidence(**KW))
    for src in (
        None,
        {},
        CURRENT,
        {"state": "not_open"},
        {"state": "not_linked"},
        {"state": "unreadable"},
        {"state": "current", "figures": {}},
    ):
        assert E.evidence_hash(E.collect_evidence(**KW, time_base=src)) == base, src


def test_it_is_display_only_and_sits_after_inputs_before_load():
    assert "study_time_base" in E.DISPLAY_ONLY_KINDS
    _, doc = _doc(
        time_base=CURRENT,
        study_chain={"stages": []},
        study_assumptions={"rows": []},
        dc_load={"state": "none"},
    )
    ids = [s.section_id for s in doc.sections]
    if C.STUDY_INPUTS in ids and C.STUDY_LOAD in ids:
        assert (
            ids.index(C.STUDY_INPUTS)
            < ids.index(C.STUDY_TIME_BASE)
            < ids.index(C.STUDY_LOAD)
        )


# ── the route, and the report POST ────────────────────────────────────────


@pytest.fixture
def route(client, api_project, project_storage_dir, project_row):
    from services import project_registry, study_chain

    name = api_project("tbf_report")
    d = project_storage_dir(name)
    (d / "eh_template.json").write_text(
        json.dumps({"ledger": [{"item": "PUE", "value": 1}]})
    )
    ctx = study_chain._resident(name, project_registry.registry_key(project_row(name)))
    assert ctx is not None
    cfg, original = ctx.solver_state["solver_config"], ctx.network
    cfg.lf_time_base = "monthly_linked"
    ctx.network = _hand_net()
    yield type("R", (), {"name": name, "ctx": ctx, "cfg": cfg, "dir": d})
    ctx.network, cfg.lf_time_base = original, "clustered"


def _section(client, name):
    from tests.test_report_chapters import _post

    return {s["section_id"]: s for s in _post(client, name)["document"]["sections"]}[
        C.STUDY_TIME_BASE
    ]


def test_the_report_route_prints_the_routes_figures(client, route):
    served = client.get(f"/api/projects/{route.name}/time-base-fidelity").json()
    sec = _section(client, route.name)
    assert sec["status"] == "ok"
    from tests.test_report_chapters import _post

    tables = _post(client, route.name)["document"]
    rows = json.dumps(tables)
    assert repr(served["metrics"][0]["error_pct"]) in rows
    assert served["score"]["value"] == 63 and "Stress case best: severity_mwh" in rows


def test_the_time_base_route_body_is_pinned_whole(client, route):
    body = client.get(f"/api/projects/{route.name}/time-base-fidelity").json()
    assert body.pop("duration_curves").keys() == {"full", "linked"}
    ids = [t["id"] for t in body.pop("member_traces")]
    assert ids == [c["id"] for c in body["stress_cases"]] and len(ids) == 3
    assert body["metrics"] == [
        {
            "id": "severity",
            "label": "Energy from other sources",
            "full": 69000.0,
            "linked": 68760.0,
            "error_pct": -0.34782608695652173,
            "reason": None,
        },
        {
            "id": "peak_net_load",
            "label": "Peak net load",
            "full": 27.0,
            "linked": 17.0,
            "error_pct": -37.03703703703704,
            "reason": None,
        },
        {
            "id": "renewable_yield",
            "label": "Renewable yield",
            "full": 26280.0,
            "linked": 26280.0,
            "error_pct": 0.0,
            "reason": None,
        },
    ]
    assert body["score"] == {
        "value": 63,
        "band": "poor",
        "basis": "worst metric error",
        "worst_metric": "peak_net_load",
        "worst_error_pct": 37.03703703703704,
        "tolerance_pct": 3.0,
        "fair_pct": 10.0,
        "reason": None,
    }
    assert (
        body["n_days"],
        body["steps_linked"],
        body["steps_full"],
        body["total_hours"],
    ) == (12, 288, 8760, 8760.0)
    assert body["notes"] == [
        "Cost and storage throughput are not evaluated in this view. The score judges the net-load figures only."
    ]


def test_not_linked_states_the_chapter_not_established(client, route):
    route.cfg.lf_time_base = "clustered"
    sec = _section(client, route.name)
    assert sec["status"] == "not_established"
    assert "linked representative days" in json.dumps(sec) and "63" not in json.dumps(
        sec
    )


def test_not_open_states_the_chapter_not_established(client, route, monkeypatch):
    from services import study_chain

    monkeypatch.setattr(study_chain, "_resident", lambda *a, **k: None)
    sec = _section(client, route.name)
    assert sec["status"] == "not_established" and "not open" in json.dumps(sec)


def test_an_unreadable_year_states_the_chapter_not_established(client, route):
    n = _hand_net()
    n.set_snapshots(
        n.snapshots[:100]
    )  # not a whole calendar year: the bundle refuses by name
    route.ctx.network = n
    sec = _section(client, route.name)
    assert sec[
        "status"
    ] == "not_established" and "not a whole calendar year" in json.dumps(sec)


def test_an_unparsable_stress_file_states_the_chapter_not_established(client, route):
    (route.dir / "adequacy_stress_scenarios.json").write_text("{not json")
    sec = _section(client, route.name)
    assert sec["status"] == "not_established" and "63" not in json.dumps(sec)


def test_a_write_in_flight_states_the_chapter_busy(client, route, monkeypatch, caplog):
    from services.network_read import NetworkBusy
    from services import time_base_fidelity

    def busy(*a, **k):
        raise NetworkBusy()

    monkeypatch.setattr(time_base_fidelity, "build", busy)
    with caplog.at_level(logging.WARNING):
        sec = _section(client, route.name)
    assert sec["status"] == "not_established" and "being written to" in json.dumps(sec)
    assert any("time base not read" in r.message for r in caplog.records)


def test_an_os_error_is_logged_and_stated_never_raised(
    client, route, monkeypatch, caplog
):
    from routers import time_base_fidelity as tbf

    def boom(proj):
        raise OSError("disk")

    monkeypatch.setattr(tbf, "get_time_base_fidelity", boom)
    with caplog.at_level(logging.WARNING):
        sec = _section(client, route.name)
    assert sec["status"] == "not_established"
    assert any(
        r.levelno == logging.WARNING and "time base not read" in r.message
        for r in caplog.records
    )


def test_a_bug_in_the_read_is_not_swallowed(client, route, monkeypatch):
    from routers import time_base_fidelity as tbf

    def bug(proj):
        raise KeyError("bug")

    monkeypatch.setattr(tbf, "get_time_base_fidelity", bug)
    with pytest.raises(KeyError):
        _section(client, route.name)


@pytest.mark.parametrize(
    "detail, word",
    [
        ({"error_kind": "time_base_not_open"}, "not open"),
        ("plain string", "not known (unknown)"),
        ({"error_kind": "something_else", "message": "x"}, "not known (unknown)"),
    ],
)
def test_a_refusal_without_a_message_reads_its_state_and_never_prints_none(
    client, route, monkeypatch, detail, word
):
    from fastapi import HTTPException
    from routers import time_base_fidelity as tbf

    def refuse(proj):
        raise HTTPException(409, detail)

    monkeypatch.setattr(tbf, "get_time_base_fidelity", refuse)
    sec = _section(client, route.name)
    text = json.dumps(sec)
    assert sec["status"] == "not_established" and word in text and "None" not in text


def test_every_stored_score_key_is_printed():
    score = {
        "value": 63,
        "band": "poor",
        "basis": "worst metric error",
        "worst_metric": "peak_net_load",
        "worst_error_pct": 37.03703703703704,
        "tolerance_pct": 3.0,
        "fair_pct": 10.0,
        "reason": None,
    }
    ev, _ = _doc(
        time_base={
            "state": "current",
            "figures": {**FIG, "score": score},
            "network_revision": 7,
        }
    )
    by_q = {r[0]: r for r in ev.tables[C.STUDY_TIME_BASE].rows}
    assert by_q["Fidelity score"] == [
        "Fidelity score",
        "63",
        "band poor; worst metric error",
    ]
    assert by_q["Fidelity score: worst metric"][1] == "peak_net_load"
    assert by_q["Fidelity score: worst error"][1] == "37.03703703703704 %"
    assert by_q["Fidelity score: good within"][1] == "3.0 %"
    assert by_q["Fidelity score: fair within"][1] == "10.0 %"


def test_the_report_route_prints_the_revision_it_read(client, route):
    route.ctx.network_revision = 41
    assert "network revision 41" in json.dumps(_section(client, route.name))


def test_a_revision_that_moves_during_the_read_states_busy_and_prints_no_figures(
    client, route, monkeypatch, caplog
):
    from routers import time_base_fidelity as tbf

    real = tbf.get_time_base_fidelity

    def edit_during(proj):
        out = real(proj)
        route.ctx.network_revision += 1
        return out

    monkeypatch.setattr(tbf, "get_time_base_fidelity", edit_during)
    with caplog.at_level(logging.WARNING):
        sec = _section(client, route.name)
    text = json.dumps(sec)
    assert (
        sec["status"] == "not_established"
        and "being written to" in text
        and "63" not in text
    )
    assert any("revision moved" in r.message for r in caplog.records)


def test_a_context_swapped_during_the_read_states_busy_and_prints_no_figures(
    client, route, monkeypatch, caplog
):
    from types import SimpleNamespace

    from routers import time_base_fidelity as tbf
    from services import study_chain

    real, resident = tbf.get_time_base_fidelity, study_chain._resident
    swapped = SimpleNamespace(network_revision=route.ctx.network_revision)
    state = {"read": False}

    def read_then_swap(proj):
        out = real(proj)
        state["read"] = True
        return out

    monkeypatch.setattr(tbf, "get_time_base_fidelity", read_then_swap)
    monkeypatch.setattr(
        study_chain,
        "_resident",
        lambda *a, **k: swapped if state["read"] else resident(*a, **k),
    )
    with caplog.at_level(logging.WARNING):
        sec = _section(client, route.name)
    text = json.dumps(sec)
    assert (
        sec["status"] == "not_established"
        and "being written to" in text
        and "63" not in text
    )
    assert any("revision moved" in r.message for r in caplog.records)
