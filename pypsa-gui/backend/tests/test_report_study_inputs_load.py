# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""DC chain 33 PR2: the "Inputs and assumptions" and "High-resolution load" report chapters."""

from __future__ import annotations

import itertools
import json

from services.reports import assemble, chapters as C, evidence as E

KW = dict(
    study_report=None, eh_report=None, worksheet=None, template_ledger={"ledger": []}
)

ROWS = [
    {
        "key": "ledger:item:PUE",
        "stage": "inputs",
        "label": "PUE at design",
        "shown": "1.3",
        "provenance": "assumed",
        "status": None,
        "moves_result": True,
        "source": "template value",
        "fix": None,
        "stale": False,
        "unreadable": False,
        "conflicts_with": [],
    },
    {
        "key": "ledger:item:Tariff",
        "stage": "inputs",
        "label": "Tariff",
        "shown": "80 EUR/MWh",
        "provenance": "user",
        "status": None,
        "moves_result": False,
        "source": None,
        "fix": None,
        "stale": False,
        "unreadable": False,
        "conflicts_with": [],
    },
    {
        "key": "unreadable:ledger",
        "stage": "inputs",
        "label": "Ledger",
        "shown": "",
        "provenance": "assumed",
        "moves_result": None,
        "source": "bad",
        "fix": None,
        "unreadable": True,
    },
]
VIEW = {
    "state": "current",
    "soc_band": [0.1, 0.9],
    "soc_source": "assumed",
    "ramp_as_run": 5.0,
    "windows": [{"index": 0}, {"index": 1}],
    "schedule_note": "Hours without a window carry no schedule.",
    "notes": ["Cycles are an upper estimate."],
    "requirements": [
        {
            "id": "power_mw",
            "quantity": "Power",
            "value": 12.5,
            "unit": "MW",
            "source": "simulated",
            "note": "largest |battery power| over the windows",
        },
        {
            "id": "cycles",
            "quantity": "Equivalent cycles per year",
            "value": None,
            "unit": "1/a",
            "source": "simulated",
            "note": "needs the year's active hours",
        },
    ],
    "reconciliation": [
        {
            "id": "power_mw",
            "floor": 10.0,
            "simulated": 12.5,
            "delta": 2.5,
            "used": 12.5,
            "unit": "MW",
            "status": "meets floor",
            "reason": "filter lag",
        }
    ],
}


def _doc(**src):
    ev = E.collect_evidence(**KW, **src)
    return ev, assemble.evidence_only_document(
        ev, title="t", report_id="r", figure_pngs={}
    )


def _sec(doc, sid):
    return next(s for s in doc.sections if s.section_id == sid)


def _text(sec):
    return " ".join(str(getattr(b, "text", "")) for b in sec.blocks)


def test_without_the_sources_there_are_no_chapters_and_the_hash_is_unchanged():
    ev, doc = _doc()
    assert not {C.STUDY_INPUTS, C.STUDY_LOAD} & {s.section_id for s in doc.sections}
    base = E.evidence_hash(ev)
    with_all = E.collect_evidence(**KW, study_assumptions={"rows": ROWS}, dc_load=VIEW)
    assert E.evidence_hash(with_all) == base
    assert (
        E.evidence_hash(E.collect_evidence(**KW, study_assumptions={}, dc_load={}))
        == base
    )


def test_missing_sources_say_not_established():
    _, doc = _doc(
        study_assumptions={}, dc_load={"state": "none", "message": "Generate it first."}
    )
    for sid in (C.STUDY_INPUTS, C.STUDY_LOAD):
        assert _sec(doc, sid).status == "not_established"
    assert "Generate it first." in _text(_sec(doc, C.STUDY_LOAD))


def test_a_stale_run_is_not_established_and_prints_no_figure():
    _, doc = _doc(
        dc_load={
            "state": "stale",
            "message": "Out of date: run again.",
            "requirements": VIEW["requirements"],
        }
    )
    sec = _sec(doc, C.STUDY_LOAD)
    assert sec.status == "not_established" and "12.5" not in _text(sec)


def test_inputs_rows_are_the_routes_rows_in_order():
    ev, doc = _doc(study_assumptions={"rows": ROWS})
    t = ev.tables[C.STUDY_INPUTS]
    assert [r[1] for r in t.rows] == ["PUE at design", "Tariff", "Ledger"]
    assert t.rows[0] == [
        "inputs",
        "PUE at design",
        "1.3",
        "Assumed",
        "Moves the result",
        "template value",
    ]
    assert t.rows[1][3:] == ["Entered", "Does not move the result", "not established"]
    assert t.rows[2][2] == "Not readable"
    assert "could not be read" in _text(_sec(doc, C.STUDY_INPUTS))


def test_an_empty_row_list_says_no_row_listed_not_nothing_assumed():
    _, doc = _doc(study_assumptions={"rows": []})
    sec = _sec(doc, C.STUDY_INPUTS)
    assert sec.status == "ok" and "lists no input row" in _text(sec)


def test_load_requirements_are_printed_as_stored():
    ev, doc = _doc(dc_load=VIEW)
    rows = ev.tables[C.STUDY_LOAD].rows
    assert rows[0][:2] == ["Power", "12.5 MW"]
    assert rows[1][1] == "not established"
    assert rows[2][0] == "power_mw: closed-form floor" and rows[2][1] == "10.0 MW"
    assert "meets floor. filter lag" in rows[2][3]
    text = _text(_sec(doc, C.STUDY_LOAD))
    assert (
        "Cycles are an upper estimate." in text and "over 2 stored load windows" in text
    )


def test_the_bess_sizing_line_says_not_established_with_no_stub_table():
    ev, doc = _doc(dc_load=VIEW)
    assert "not run in this server session" in _text(_sec(doc, C.STUDY_LOAD))
    assert set(ev.tables) >= {C.STUDY_LOAD} and "bess" not in " ".join(ev.tables)


def test_the_chapters_sit_between_method_and_limitations():
    from services.study_chain import record as R

    chain = {"started": False, "problems": [], "stages": R.evaluate({}, [])}
    _, doc = _doc(study_chain=chain, study_assumptions={"rows": ROWS}, dc_load=VIEW)
    ids = [s.section_id for s in doc.sections]
    assert (
        ids.index(C.STUDY_METHOD)
        < ids.index(C.STUDY_INPUTS)
        < ids.index(C.STUDY_LOAD)
        < ids.index(C.STUDY_LIMITATIONS)
    )


def test_the_chapters_are_display_only():
    assert {"study_inputs", "study_load"} <= set(E.DISPLAY_ONLY_KINDS)
    ev = E.collect_evidence(**KW, study_assumptions={"rows": ROWS}, dc_load=VIEW)
    assert ev.sections[C.STUDY_INPUTS].status == "ok"
    assert ev.not_established == E.collect_evidence(**KW).not_established
    bad = E.collect_evidence(**KW, study_assumptions={}, dc_load={})
    assert bad.not_established == E.collect_evidence(**KW).not_established


def _canon(v):
    return json.dumps(v, sort_keys=True, separators=(",", ":"))


def test_the_inputs_payload_equals_the_routes_payload(
    client, api_project, project_storage_dir
):
    from routers import study_chain as router
    from services import study_chain

    name = api_project("inputs_parity")
    d = project_storage_dir(name)
    (d / "eh_template.json").write_text(
        json.dumps({"ledger": [{"item": "PUE", "value": 1.3}]})
    )
    study_chain.record_stage(d, "inputs", ledger_keys=["item:PUE"])
    served = client.get(f"/api/projects/{name}/study-chain/assumptions").json()
    assert served["rows"], "the fixture must give the route something to serve"
    ev = E.collect_evidence(**KW, study_assumptions=served)
    assert _canon(ev.sections[C.STUDY_INPUTS].payload) == _canon(served)
    assert len(ev.tables[C.STUDY_INPUTS].rows) == len(served["rows"])
    assert [r[1] for r in ev.tables[C.STUDY_INPUTS].rows] == [
        r["label"] for r in served["rows"]
    ]
    assert router.assumptions_payload  # the route and the report read one function


def test_the_report_route_carries_both_chapters(
    client, api_project, project_storage_dir
):
    from tests.test_report_chapters import _post

    name = api_project("inputs_route")
    (project_storage_dir(name) / "eh_template.json").write_text(
        json.dumps({"ledger": [{"item": "PUE", "value": 1}]})
    )
    by_id = {s["section_id"]: s for s in _post(client, name)["document"]["sections"]}
    assert by_id[C.STUDY_INPUTS]["status"] == "ok"
    assert by_id[C.STUDY_LOAD]["status"] == "not_established"


def test_a_source_that_is_not_the_expected_object_reads_not_established_and_never_raises():
    for bad in ([], "rows", 3, {"rows": "x"}, {"rows": None}):
        assert C.study_inputs_payload(bad) is None
    for bad in (
        [],
        "current",
        3,
        {"state": "current"},
        {"state": "current", "requirements": "x"},
    ):
        assert C.study_load_payload(bad) is None
    assert C.study_load_reason([]) == C.NO_STUDY_LOAD
    assert "not been generated" in C.study_load_reason({"state": "none"})
    assert C.study_load_reason({}) == C.NO_STUDY_LOAD


def test_a_run_with_no_schedule_note_prints_none_instead_of_the_word_none():
    view = {**VIEW, "schedule_note": None}
    lines = C.study_load_disclosures(C.study_load_payload(view))
    assert "None" not in " ".join(lines) and any("over 2 stored" in x for x in lines)
    assert any(
        "Hours without a window" in x
        for x in C.study_load_disclosures(C.study_load_payload(VIEW))
    )


def test_a_current_run_stored_without_windows_reconciliation_or_notes_still_reports():
    lean = {"state": "current", "requirements": VIEW["requirements"]}
    payload = C.study_load_payload(lean)
    assert (
        payload["windows"] == 0
        and payload["reconciliation"] == []
        and payload["notes"] == []
    )
    ev = E.collect_evidence(**KW, dc_load=lean)
    assert ev.sections[C.STUDY_LOAD].status == "ok"
    assert len(ev.tables[C.STUDY_LOAD].rows) == 2


def test_the_inputs_chapter_states_its_basis_for_a_listed_row():
    assert C.study_inputs_disclosures({"rows": ROWS[:2]}) == [
        "Rows are as the study chain's assumptions summary lists them when this report was made; "
        "they are not covered by the report's staleness check."
    ]


def _project(tmp_path, name="p"):
    from types import SimpleNamespace

    return SimpleNamespace(
        name=name, directory=str(tmp_path), registry_key=name, org_id=None, uuid="u"
    )


def test_the_load_run_is_read_only_for_the_open_project(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from routers import campus_electrical, reports, study_chain as study_chain_router
    from services.adequacy import grid_readiness
    from services.pypsa_service import PyPSAService
    from services.solver import load_smoothing_view as v

    monkeypatch.setattr(
        study_chain_router, "assumptions_payload", lambda proj: {"rows": []}
    )
    calls = []
    monkeypatch.setattr(grid_readiness, "connection_ramp", lambda row: 7.5)
    monkeypatch.setattr(
        campus_electrical, "_quiet_read", lambda ctx, read: read("NET", "UTC")
    )
    monkeypatch.setattr(
        v,
        "state_view",
        lambda d, n, ramp, timezone: (
            calls.append((n, ramp, timezone))
            or {"state": "current", "requirements": []}
        ),
    )

    def active(name, network):
        monkeypatch.setattr(
            PyPSAService,
            "get_active_context",
            staticmethod(lambda: SimpleNamespace(loaded_project=name, network=network)),
        )

    active("p", "NET")
    got = reports._study_load_sources(_project(tmp_path), tmp_path)
    assert got["dc_load"] == {"state": "current", "requirements": []} and calls == [
        ("NET", 7.5, "UTC")
    ]
    assert got["study_assumptions"] == {"rows": []}
    for name, network in (("other", "NET"), ("p", None)):
        active(name, network)
        calls.clear()
        out = reports._study_load_sources(_project(tmp_path), tmp_path)
        assert "Open the project" in out["dc_load"]["message"] and calls == []
    # DC 40c R3: a ramp limit that cannot be read is named in the report, and the run is not read
    active("p", "NET")
    calls.clear()

    def unreadable(row):
        raise grid_readiness.RampUnreadable(
            "The ramp limit could not be read: the stored study basis is invalid."
        )

    monkeypatch.setattr(grid_readiness, "connection_ramp", unreadable)
    out = reports._study_load_sources(_project(tmp_path), tmp_path)
    assert out["dc_load"] == {
        "message": "The load run was not checked. The ramp limit could not be read: "
        "the stored study basis is invalid."
    }
    assert calls == []


def test_values_print_as_stored_never_rounded_again():
    view = {
        **VIEW,
        "requirements": [{**VIEW["requirements"][0], "value": 12.3456789}],
        "reconciliation": [
            {**VIEW["reconciliation"][0], "floor": 10.123456789, "simulated": 0.1 + 0.2}
        ],
    }
    ev = E.collect_evidence(**KW, dc_load=view)
    rows = ev.tables[C.STUDY_LOAD].rows
    assert rows[0][1] == "12.3456789 MW"
    assert rows[1][1] == "10.123456789 MW" and "0.30000000000000004 MW" in rows[1][3]


def test_the_load_chapter_names_the_run_and_says_it_is_outside_the_staleness_check():
    ev, doc = _doc(dc_load={**VIEW, "digest": "abc123def"})
    text = _text(_sec(doc, C.STUDY_LOAD))
    assert "abc123def" in text and "not covered by the report's staleness check" in text
    _, doc = _doc(study_assumptions={"rows": ROWS})
    assert "not covered by the report's staleness check" in _text(
        _sec(doc, C.STUDY_INPUTS)
    )


def test_every_state_but_current_names_itself_and_prints_no_figure():
    cases = {
        "none": ("has not been generated", {"message": "Generate it."}),
        "stale": (
            "is out of date (ramp_unknown)",
            {"reason": "ramp_unknown", "message": "Run again."},
        ),
        "unknown": ("state is not known (unknown)", {}),
        "weird": ("state is not known (weird)", {}),
    }
    for state, (words, extra) in cases.items():
        _, doc = _doc(
            dc_load={"state": state, "requirements": VIEW["requirements"], **extra}
        )
        sec = _sec(doc, C.STUDY_LOAD)
        assert sec.status == "not_established", state
        assert words in _text(sec) and "12.5" not in _text(sec), state
    _, doc = _doc(dc_load={"state": "current", "requirements": "unparsed"})
    assert "could not be read" in _text(_sec(doc, C.STUDY_LOAD))


def test_the_hash_is_equal_across_every_probe_state_of_both_chapters():
    base = E.evidence_hash(E.collect_evidence(**KW))
    for assumptions in (None, {}, {"rows": []}, {"rows": ROWS}):
        for load in (
            None,
            {},
            {"message": "Open the project to read its load run."},
            {"state": "none"},
            {"state": "stale", "reason": "ramp_unknown"},
            VIEW,
        ):
            ev = E.collect_evidence(**KW, study_assumptions=assumptions, dc_load=load)
            assert E.evidence_hash(ev) == base, (assumptions, load)


def test_a_write_landing_during_the_read_reads_not_established_never_a_mix(
    tmp_path, monkeypatch
):
    from types import SimpleNamespace

    from routers import reports, study_chain as study_chain_router
    from services import study_chain
    from services.adequacy import grid_readiness
    from services.pypsa_service import PyPSAService

    monkeypatch.setattr(
        study_chain_router, "assumptions_payload", lambda proj: {"rows": []}
    )
    monkeypatch.setattr(grid_readiness, "connection_ramp", lambda row: 5.0)
    monkeypatch.setattr(
        PyPSAService,
        "get_active_context",
        staticmethod(lambda: SimpleNamespace(loaded_project="p", network="NET")),
    )
    ticks = itertools.count()
    monkeypatch.setattr(
        study_chain, "_quiet", lambda ctx: next(ticks)
    )  # the epoch moves at every look
    monkeypatch.setattr(
        "services.profile_gen.apply.commercial_timezone", lambda ctx: "UTC"
    )
    from services.solver import load_smoothing_view as v

    monkeypatch.setattr(v, "state_view", lambda *a, **k: VIEW)
    out = reports._study_load_sources(_project(tmp_path), tmp_path)
    assert (
        "could not be read just now" in out["dc_load"]["message"]
        and "requirements" not in out["dc_load"]
    )
    _, doc = _doc(**out)
    assert _sec(doc, C.STUDY_LOAD).status == "not_established"


def test_the_failed_reads_are_logged_at_warning(tmp_path, monkeypatch, caplog):
    import logging

    from fastapi import HTTPException

    from routers import reports, study_chain as study_chain_router
    from services.pypsa_service import PyPSAService
    from types import SimpleNamespace

    def busy(proj):
        raise HTTPException(409, {"error_kind": "network_busy"})

    monkeypatch.setattr(study_chain_router, "assumptions_payload", busy)
    monkeypatch.setattr(
        PyPSAService,
        "get_active_context",
        staticmethod(lambda: SimpleNamespace(loaded_project="x", network=None)),
    )
    with caplog.at_level(logging.WARNING):
        out = reports._study_load_sources(_project(tmp_path), tmp_path)
    assert out["study_assumptions"] == {}
    assert any(
        "assumptions not read" in r.message and r.levelno == logging.WARNING
        for r in caplog.records
    )


def test_an_unreadable_ledger_file_reaches_the_report_as_a_not_readable_row(
    client, api_project, project_storage_dir
):
    name = api_project("inputs_unreadable")
    (project_storage_dir(name) / "eh_template.json").write_text("{not json")
    served = client.get(f"/api/projects/{name}/study-chain/assumptions").json()
    assert any(r.get("unreadable") for r in served["rows"])
    ev = E.collect_evidence(**KW, study_assumptions=served)
    assert any(r[2] == "Not readable" for r in ev.tables[C.STUDY_INPUTS].rows)


def test_a_reason_is_shown_only_for_a_stale_run_and_a_bare_message_is_kept():
    assert "(ramp_unknown)" in C.study_load_reason(
        {"state": "stale", "reason": "ramp_unknown"}
    )
    assert "ramp_unknown" not in C.study_load_reason(
        {"state": "none", "reason": "ramp_unknown"}
    )
    assert (
        C.study_load_reason({"message": "Open the project first."})
        == "Open the project first."
    )
    assert C.study_load_reason({"state": "stale"}).endswith(
        "out of date: not established."
    )


def test_a_stored_value_that_is_missing_prints_not_established_never_the_word_none():
    row = {
        "id": "x",
        "quantity": "Cycles",
        "value": None,
        "unit": "1/a",
        "source": "s",
        "note": "n",
    }
    assert C.study_load_table(
        C.study_load_payload({**VIEW, "requirements": [row]}), "/p"
    ).rows[0][1] == ("not established")
    assert C._stored(0, "MW") == "0 MW" and C._stored(2.5) == "2.5"


def _open_project_route(client, api_project, project_storage_dir, monkeypatch, view):
    """A report POST for a project that is open, with ``view`` standing in for the stored smoothing read."""
    from services.adequacy import grid_readiness
    from services.pypsa_service import PyPSAService
    from services.solver import load_smoothing_view as v

    name = api_project("load_route")
    (project_storage_dir(name) / "eh_template.json").write_text(
        json.dumps({"ledger": [{"item": "PUE", "value": 1}]})
    )
    ctx = (
        PyPSAService.get_active_context()
    )  # the real context, opened on this project with an empty network
    monkeypatch.setattr(ctx, "loaded_project", name, raising=False)
    monkeypatch.setattr(ctx, "network", __import__("pypsa").Network(), raising=False)
    monkeypatch.setattr(grid_readiness, "connection_ramp", lambda row: 5.0)
    monkeypatch.setattr(
        "services.profile_gen.apply.commercial_timezone", lambda c: "UTC"
    )
    monkeypatch.setattr(v, "state_view", view)
    return name


def _load_section(client, name):
    from tests.test_report_chapters import _post

    return {s["section_id"]: s for s in _post(client, name)["document"]["sections"]}[
        C.STUDY_LOAD
    ]


def test_an_unreadable_cooling_plant_states_the_load_chapter_not_established_and_logs(
    client, api_project, project_storage_dir, monkeypatch, caplog
):
    import logging

    from services.dc_cooling_plant import CoolingPlantUnreadable

    def refuse(*a, **k):
        raise CoolingPlantUnreadable("plant", "cooling")

    name = _open_project_route(
        client, api_project, project_storage_dir, monkeypatch, refuse
    )
    with caplog.at_level(logging.WARNING):
        sec = _load_section(client, name)
    assert sec["status"] == "not_established"
    assert any(
        "cooling plant unreadable" in r.message and r.levelno == logging.WARNING
        for r in caplog.records
    )


def test_a_run_replaced_mid_read_states_the_load_chapter_not_established(
    client, api_project, project_storage_dir, monkeypatch
):
    from services.solver import load_smoothing_view as v

    def changed(*a, **k):
        raise v.RunChanged("replaced")

    name = _open_project_route(
        client, api_project, project_storage_dir, monkeypatch, changed
    )
    assert _load_section(client, name)["status"] == "not_established"


def test_a_write_landing_mid_read_in_the_report_route_never_prints_the_figures(
    client, api_project, project_storage_dir, monkeypatch
):
    from services import study_chain

    name = _open_project_route(
        client, api_project, project_storage_dir, monkeypatch, lambda *a, **k: VIEW
    )
    sec = _load_section(client, name)
    assert sec["status"] == "ok"  # a quiet network: the figures print
    ticks = iter(range(1000))
    monkeypatch.setattr(
        study_chain, "_quiet", lambda ctx: next(ticks)
    )  # the epoch moves at every look
    sec = _load_section(client, name)
    assert sec["status"] == "not_established" and "12.5" not in json.dumps(sec)


def _row(**kw):
    return {
        "conflicts_with": [],
        "stale": False,
        "status": None,
        "unreadable": False,
        "moves_result": True,
        "moves_source": "static",
        "provenance": "assumed",
        **kw,
    }


def test_the_assumptions_route_body_is_pinned_field_by_field(
    client, api_project, project_storage_dir
):
    """Not a parity check: the route's JSON on a small fixture as a whole literal, so a change to its
    fields (a dropped ``moves_result``, a renamed ``provenance``) fails here and not only in the report."""
    from services import study_chain

    name = api_project("inputs_pin")
    d = project_storage_dir(name)
    (d / "eh_template.json").write_text(
        json.dumps({"ledger": [{"item": "PUE", "value": 1.3}]})
    )
    study_chain.record_stage(d, "inputs", ledger_keys=["item:PUE"])
    served = client.get(f"/api/projects/{name}/study-chain/assumptions").json()
    assert served == {
        "rows": [
            _row(
                key="run:outage_rate:Generator:gas",
                stage="ram",
                # The outage rate opens its field since OUTAGE-DATA-1.
                fix={
                    "card": "reliability",
                    "component": "Generator",
                    "entity": "gas",
                    "field": "outage_rate_value",
                    "section": "assets",
                },
                label="Outage rate of gas generating units (gas)",
                shown="5 % forced outage rate on demand, repair 50 h",
                source="the typical value for gas units, about NERC GADS 2019\u20132023 gas CT/CC fleet class "
                "average (forced outage rate on demand)",
            ),
            # E4-40: how often a generator fails to start, where nobody entered it.
            _row(
                key="run:start_failure_rate:Generator:gas",
                stage="planning",
                label="Chance that gas generators fail to start (\u201cgas\u201d)",
                shown="0.94 % per start; a pass must also hold at 1.88 %",
                source="0.94 % is what NREL advises for well kept standby diesels (NREL 2023, TP-7A40-83132, p. 19), "
                "1.88 % the worst value of badly kept ones (Marqusee and Jenket 2020, table 3); on top of the outage "
                "rate; a failed start takes a generator out for the repair time you entered, else for 37.3 h, or for "
                "its assumed repair time where that is shorter. The 37.3 h are for all failures of US Army diesels, "
                "waits for parts included (the same report, table A-2); no figure for failed starts alone was found; "
                "no figures for gas generators were found, so those of diesels are used",
                fix={
                    "card": "reliability",
                    "component": "Generator",
                    "entity": "gas",
                    "field": "start_failure_rate",
                    "section": "assets",
                },
            ),
            _row(
                key="run:mc_draws",
                stage="planning",
                label="Draws at the first look",
                shown="500 draws",
                source="the engine default",
                fix={
                    "card": "reliability",
                    "component": "",
                    "entity": "",
                    "field": "mc_draws",
                    "section": "scenarios",
                },
            ),
            _row(
                key="run:site_archetype",
                stage="planning",
                label="Site type",
                shown="Strong grid",
                source="the engine default",
                fix={
                    "card": "reliability",
                    "component": "",
                    "entity": "",
                    "field": "site_archetype",
                    "section": "scenarios",
                },
            ),
            # E4-56: a plant whose unit size nobody entered counts as one unit.
            _row(
                key="run:unit_size:Generator:gas",
                stage="planning",
                label="Unit size (gas)",
                shown="one unit",
                source="no unit size was entered, so a failure takes out the whole plant",
                fix={
                    "card": "reliability",
                    "component": "Generator",
                    "entity": "gas",
                    "field": "unit_size_mw",
                    "section": "assets",
                },
            ),
        ]
    }
