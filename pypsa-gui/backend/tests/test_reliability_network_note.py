# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""RELIABILITY-NETWORK-1, step 1: every reliability result says that no load
flow is run for the outages, and which branch outages it does count."""

from __future__ import annotations

import copy
from types import SimpleNamespace

import pandas as pd
import pytest
from openpyxl import Workbook

from services.adequacy import elcc, link_supply
from services.adequacy import network_note as nn
from services.adequacy.front_words import describe_front
from services.adequacy import study_report
from services.adequacy.study_report import build_study_report
from services.reports.assemble import evidence_only_document
from services.reports.chapters import STUDY_RAM_FMECA, study_ram_payload
from services.reports.evidence import (
    collect_evidence,
    evidence_hash,
    network_lines,
    slice_for,
)
from services.reports.report_job import _summary_slice
from services.results_workbook.views import Table, _write_table
from tests.test_adequacy_mc_sampled_fleet import _net
from tests.test_report_ram import CURRENT

NO_FLOW = (
    "No load flow is run for the outages, so hours lost because a line, cable or "
    "transformer overloads, or a voltage leaves its limits, are not counted."
)
GRID = "Outages of the grid connection are included."
OTHER = "Outages of other lines, cables and transformers are not counted."
NOT_CHECKED = "Voltages and reactive power are not checked."
NONE = "Outages of lines, cables and transformers are not counted."


def _scope(grid=(0, 0), feeders=(0, 0)):
    return {"grid": list(grid), "feeders": list(feeders)}


# ── the words ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("scope", "said"),
    [
        (_scope(grid=(1, 1)), [GRID, OTHER]),
        (_scope(grid=(2, 2)), [GRID, OTHER]),
        (
            _scope(grid=(1, 2)),
            ["Outages of 1 of the 2 grid connections are included.", OTHER],
        ),
        (
            _scope(feeders=(1, 1)),
            ["Outages of the feeder to a must-stay-on load are included.", OTHER],
        ),
        (
            _scope(grid=(1, 1), feeders=(2, 2)),
            [
                GRID,
                "Outages of the feeders to must-stay-on loads are included.",
                OTHER,
            ],
        ),
        (
            _scope(feeders=(1, 3)),
            [
                "Outages of 1 of the 3 feeders to must-stay-on loads are included.",
                OTHER,
            ],
        ),
        (_scope(grid=(0, 1), feeders=(0, 2)), [NONE]),
        # A fact the stored result lacks is not said, nor read as "not included".
        (
            {"grid": None, "feeders": [1, 2]},
            ["Outages of 1 of the 2 feeders to must-stay-on loads are included."],
        ),
        ({"grid": None, "feeders": [0, 2]}, []),
        ({"grid": [1, 1], "feeders": None}, [GRID]),
        (None, []),
    ],
)
def test_the_full_text(scope, said):
    assert nn.full_text(scope) == " ".join([NO_FLOW, *said])


# ── the fact it is worded from ────────────────────────────────────────────


def _link(name, model):
    return {"name": name, "model": model}


def test_only_a_drawn_outage_of_a_supplying_link_counts():
    links = [
        _link("a", "sampled_unit"),
        _link("b", "firm_block"),
        _link("c", "islanded"),
        _link("d", "excluded"),
    ]
    assert nn.run_scope(links)["grid"] == [1, 2]
    event = {"link": "b", "applied": True, "rate": 0.01}
    assert nn.run_scope(links, [event])["grid"] == [2, 2]
    assert nn.run_scope(links, [{**event, "applied": False}])["grid"] == [1, 2]
    assert nn.run_scope(links, [{**event, "rate": 0.0}])["grid"] == [1, 2]


def test_a_connection_that_is_closed_or_never_fails_is_not_claimed():
    a = {**_link("a", "sampled_unit"), "q": 0.02, "cap_mw_max": 50.0}
    assert nn.run_scope([a])["grid"] == [1, 1]
    assert nn.run_scope([{**a, "cap_mw_max": 0.0}])["grid"] == [0, 0]
    assert nn.run_scope([{**a, "q": 0.0}])["grid"] == [0, 1]
    event = {"link": "a", "applied": True, "rate": 0.01}
    assert nn.run_scope([{**a, "q": 0.0}], [event])["grid"] == [1, 1]
    assert nn.run_scope([{**a, "cap_mw_max": 0.0}], [event])["grid"] == [0, 0]
    feeder = {"name": "f", "model": "composed", "q": 0.0}
    assert nn.run_scope([], feeders=[feeder])["feeders"] == [0, 1]


@pytest.mark.parametrize(
    ("p_nom", "extendable", "grid"),
    [(0.0, False, [0, 0]), (0.0, True, None), (40.0, True, [1, 1])],
)
def test_a_loop_claims_nothing_of_a_connection_it_can_still_build(
    p_nom, extendable, grid
):
    n = _net()
    n.links["p_nom"], n.links["p_nom_extendable"] = p_nom, extendable
    n.links["p_nom_opt"] = p_nom
    fleet = link_supply.sampled_fleet(n, keep_zero_capacity=True)
    assert fleet.network_scope["grid"] == grid


def test_a_bounded_or_unread_feeder_is_not_counted():
    rows = [
        {"name": n, "model": m}
        for n, m in [
            ("f1", "composed"),
            ("f2", "sampled"),
            ("f3", "unsampled"),
            ("f4", "no_outage_data"),
            # One feeder of two pockets counts only when both count it.
            ("f1", "composed"),
            ("f2", "unsampled"),
        ]
    ]
    assert nn.run_scope([], feeders=rows)["feeders"] == [1, 4]


def test_a_fleet_scope_saved_without_link_models_is_unknown():
    assert nn.scope_of_fleet(None) is None
    assert nn.scope_of_fleet({"mode": "hub_side"}) is None
    assert nn.scope_of_fleet({"mode": "whole_network"}) == _scope()


def test_a_stored_common_cause_event_counts():
    event = {"link": "b", "applied": True, "rate": 0.01}
    fleet = {"mode": "hub_side", "import_link_models": [_link("b", "firm_block")]}
    assert nn.scope_of_fleet(fleet)["grid"] == [0, 1]
    fleet["import_common_mode"] = [event]
    assert nn.scope_of_fleet(fleet)["grid"] == [1, 1]


def test_a_run_without_a_supplying_link_drew_no_branch_outage():
    import dataclasses

    bare = dataclasses.replace(link_supply.sampled_fleet(_net()), network_scope=None)
    assert nn.scope_of_inputs(bare) == nn.NO_BRANCH_OUTAGES


@pytest.mark.parametrize(("data", "grid"), [((0.01, 12.0), [1, 1]), (None, [0, 1])])
def test_the_sampled_fleet_carries_its_scope(data, grid):
    assert link_supply.sampled_fleet(_net(import_data=data)).network_scope == {
        "grid": grid,
        "feeders": [0, 0],
    }


def test_the_scope_is_not_in_the_baseline_key():
    import dataclasses

    inputs = link_supply.sampled_fleet(_net())
    bare = dataclasses.replace(inputs, network_scope=None)
    run = dict(draws=10, seed=1, cov_target=0.05, max_draws=10, batch=10)
    assert elcc.baseline_key(inputs, **run) == elcc.baseline_key(bare, **run)


# ── what each reader is served ────────────────────────────────────────────


def test_a_monte_carlo_result_new_and_stored():
    new = {
        "status": "done",
        "result": {"engine": "mc", "network_scope": _scope((1, 1))},
    }
    before = copy.deepcopy(new)
    out = nn.serve("mc", new)
    assert out["result"]["network_note"] == " ".join([NO_FLOW, GRID, OTHER])
    assert new == before
    stored = {"status": "done", "result": {"engine": "mc"}}
    assert nn.serve("mc", stored)["result"]["network_note"] == NO_FLOW
    running = {"status": "running", "result": None}
    assert nn.serve("mc", running) == running


@pytest.mark.parametrize("kind", ["coupling_loop", "margin_loop"])
def test_a_loop_says_it_only_with_a_result(kind):
    rec = {"iterations": [{"mc": {}}], "network_scope": _scope((1, 1))}
    assert nn.serve(kind, rec)["network_note"] == " ".join([NO_FLOW, GRID, OTHER])
    assert nn.serve(kind, {"iterations": [{}]})["network_note"] == NO_FLOW
    empty = {"iterations": [], "network_scope": _scope()}
    assert nn.serve(kind, empty) == empty


def test_a_front_covers_only_what_every_sampled_point_covers():
    def front(*scopes):
        points = [
            {"mc": {"network_scope": s} if s != "old" else {"n": 1}} for s in scopes
        ]
        return {"result": {"points": [{"mc": None}, *points]}}

    def text(rec):
        return nn.serve("front", rec)["result"].get("network_note")

    assert text(front(_scope((1, 1)), _scope((1, 1)))) == nn.full_text(_scope((1, 1)))
    assert text(front(_scope((2, 2)), _scope((1, 2)))) == nn.full_text(_scope((1, 2)))
    assert text(front(_scope((1, 1)), "old")) == NO_FLOW
    assert text(front()) is None


def test_the_screening_and_the_sweep():
    assert nn.serve("copt", {})["network_note"] == f"{NO_FLOW} {NONE}"
    b, c = ({"failure_mode": {"failure_class": x}} for x in "BC")
    kinds = {"network_limited_kinds": ["links", "transformers"]}
    limits = "with the power limits of the links and transformers"
    assert nn.serve("fmea_sweep", {"rows": [b, c], **kinds})["network_note"] == (
        f"Each outage and stress scenario is solved again {limits}. {NOT_CHECKED}"
    )
    # An outage that did not solve has no failure mode; it is still an outage.
    assert nn.serve("fmea_sweep", {"rows": [{}], **kinds})["network_note"] == (
        f"Each outage is solved again {limits}. {NOT_CHECKED}"
    )
    # Nor has a stress scenario, and one without its profiles was never solved.
    unsolved = {"id": "scenario:cold", "status": "infeasible", "failure_mode": None}
    assert nn.serve("fmea_sweep", {"rows": [unsolved], **kinds})["network_note"] == (
        f"Each stress scenario is solved again {limits}. {NOT_CHECKED}"
    )
    never = {"rows": [{**unsolved, "status": "profiles_incomplete"}]}
    assert nn.serve("fmea_sweep", never) == never
    assert nn.serve("fmea_sweep", {"rows": []}) == {"rows": []}


@pytest.mark.parametrize(
    ("kinds", "classes", "said"),
    [
        (
            ["links"],
            "B",
            "Each outage is solved again with the power limits of the links.",
        ),
        (
            ["links", "lines", "transformers"],
            "BC",
            "Each outage and stress scenario is solved again with the power limits "
            "of the links, lines and transformers.",
        ),
        (
            ["lines"],
            "C",
            "Each stress scenario is solved again with the power limits of the lines.",
        ),
        # A sweep saved before the kinds were: no limits are named.
        (None, "B", "Each outage is solved again."),
    ],
)
def test_the_sweep_names_only_the_kinds_the_project_has(kinds, classes, said):
    assert nn.sweep_text(kinds, classes) == f"{said} {NOT_CHECKED}"


def test_the_kinds_are_those_of_the_network():
    import pypsa

    n = pypsa.Network()
    n.add("Bus", ["a", "b"])
    assert nn.limited_kinds(n) == []
    n.add("Transformer", "t", bus0="a", bus1="b", s_nom=1, x=0.1)
    n.add("Link", "l", bus0="a", bus1="b")
    assert nn.limited_kinds(n) == ["links", "transformers"]


def _report(cert=None, fmea=None):
    sections = {}
    if cert is not None:
        sections["certification"] = {"status": "ok", "payload": cert}
    if fmea is not None:
        sections["fmea_top"] = {"status": "ok", "payload": fmea}
    return {"sections": sections, "completeness": {}}


CERT = {
    "metric": "mc_lole",
    "mc_lole_h": 1.0,
    "verdict": "pass",
    "warning": "one weather year",
    "critical_feeders": [{"name": "f1", "model": "composed"}],
    "fleet_scope": {
        "mode": "hub_side",
        "import_link_models": [_link("poc", "sampled_unit")],
        "import_common_mode": [],
    },
}
CERT_TEXT = " ".join(
    [
        NO_FLOW,
        GRID,
        "Outages of the feeder to a must-stay-on load are included.",
        OTHER,
    ]
)


def test_the_certification_is_worded_from_what_it_stored():
    body = _report(cert=CERT)
    before = copy.deepcopy(body)
    payload = nn.serve_report(body)["sections"]["certification"]["payload"]
    assert payload["network_note"] == CERT_TEXT
    assert payload["network_note_short"] == nn.SHORT
    assert body == before
    feeder = "Outages of the feeder to a must-stay-on load are included."
    for missing, said in (
        ("critical_feeders", NO_FLOW),
        ("fleet_scope", f"{NO_FLOW} {feeder}"),
    ):
        old = {k: v for k, v in CERT.items() if k != missing}
        served = nn.serve_report(_report(cert=old))["sections"]["certification"]
        assert served["payload"]["network_note"] == said
    none = _report(cert={k: v for k, v in CERT.items() if k != "mc_lole_h"})
    assert nn.serve_report(none) == none


def test_the_fmea_rows_say_which_engine_they_come_from():
    a = {"rows": [{"failure_class": "A"}], "fleet_scope": CERT["fleet_scope"]}
    served = nn.serve_fmea_top(
        {"rows": [{}], "class_a": a, "network_limited_kinds": ["links"]}
    )
    screening = f"{NO_FLOW} {GRID} {OTHER}"
    sweep = (
        f"Each outage is solved again with the power limits of the links. {NOT_CHECKED}"
    )
    assert served["network_note"] == (
        f"Generator outage rows: {screening} Link outage rows: {sweep}"
    )
    assert served["network_note_by_class"] == (
        f"Class A rows: {screening} Class B rows: {sweep}"
    )
    only_a = nn.serve_fmea_top({"rows": [], "class_a": a})
    assert only_a["network_note"] == f"Generator outage rows: {screening}"
    assert nn.serve_fmea_top({"rows": []}) == {"rows": []}


def test_the_fmea_rows_with_scenarios_and_the_users_own():
    both = nn.fmea_texts(None, {"B", "C", "D"}, ["links"])
    said = (
        "Each outage and stress scenario is solved again with the power limits of "
        f"the links. {NOT_CHECKED}"
    )
    assert both == {
        "network_note": f"Link outage and stress scenario rows: {said}",
        "network_note_by_class": f"Class B and C rows: {said}",
    }
    alone = nn.fmea_texts(None, {"C"})["network_note"]
    assert alone.startswith(
        "Stress scenario rows: Each stress scenario is solved again."
    )
    assert nn.fmea_texts(None, {"D"}) == {}


# ── the reports: shown, never hashed ──────────────────────────────────────

MC = {
    "status": "done",
    "result": {
        "engine": "mc",
        "fidelity": "sequential_mc",
        "metrics": {"lole_hours": 1.0},
        "warning": "one weather year",
    },
}


def _study(mc):
    no = {"status": "no_data", "message": "never run"}
    import pypsa

    return build_study_report(pypsa.Network(), lambda k: mc if k == "mc" else no)


def _collected(mc, body):
    return collect_evidence(study_report=_study(mc), eh_report=body, worksheet=None)


def test_a_stored_payload_keeps_the_facts_and_no_text():
    served = {
        "result": {nn.TEXT_KEY: "x", nn.SCOPE_KEY: {"grid": [1, 1]}},
        "sections": [
            {
                nn.CLASS_KEY: "x",
                nn.SHORT_KEY: "x",
                nn.WORKSHEET_KEY: "x",
                nn.KINDS_KEY: ["links"],
            }
        ],
    }
    before = copy.deepcopy(served)
    assert nn.without_text(served) == {
        "result": {nn.SCOPE_KEY: {"grid": [1, 1]}},
        "sections": [{nn.KINDS_KEY: ["links"]}],
    }
    assert served == before


def test_the_evidence_hash_does_not_move_and_the_text_is_shown():
    body = _report(cert=CERT)
    old = _collected(MC, body)
    scoped = {**MC, "result": {**MC["result"], "network_scope": _scope((1, 1))}}
    new = _collected(nn.serve("mc", scoped), nn.serve_report(body))
    assert evidence_hash(new) == evidence_hash(old)
    assert new.model_dump() == old.model_dump()

    mc_text = " ".join([NO_FLOW, GRID, OTHER])
    doc = evidence_only_document(new, title="t", report_id="r", figure_pngs={})
    assert doc.evidence_hash == evidence_hash(old)

    def lines(section_id):
        (section,) = [s for s in doc.sections if s.section_id == section_id]
        return [b.text for b in section.blocks if b.type == "callout"]

    assert lines("certification").count(CERT_TEXT) == 1
    assert lines("mc").count(mc_text) == 1
    # In the summary each text says which result it is about.
    summary = lines("executive_summary")
    title = new.sections["certification"].title
    assert summary.count(f"{title}: {CERT_TEXT}") == 1
    assert summary.count(f"{new.sections['mc'].title}: {mc_text}") == 1
    assert CERT_TEXT in slice_for(new, "certification")["required_disclosures"]
    assert mc_text not in slice_for(new, "certification")["required_disclosures"]
    # The same lines go to the writer of the summary.
    writer = _summary_slice(
        SimpleNamespace(evidence=new),
        SimpleNamespace(heading="h", status="ok", blocks=[]),
    )
    assert f"{title}: {CERT_TEXT}" in writer["required_disclosures"]


def test_the_summary_repeats_only_the_results_it_quotes():
    ev = _collected(MC, _report(cert=CERT))
    ev.network_notes.update({"certification": "c", "mc": "c", "fmea_top": "f"})
    titles = ", ".join(ev.sections[k].title for k in ("certification", "mc"))
    assert network_lines(ev) == [f"{titles}: c"]


@pytest.mark.parametrize("note", ["x", None])
def test_the_front_in_words_carries_it(note):
    result = {} if note is None else {nn.TEXT_KEY: note}
    said = describe_front({"status": "done", "result": result}, "front", 1)
    assert said.get("network_note") == note


def test_the_studys_front_is_served_with_it(client, install_network, monkeypatch):
    from routers.simulation import _state

    install_network(_net())
    point = {"mc": {nn.SCOPE_KEY: _scope((1, 1))}}
    monkeypatch.setitem(_state, "eh_front", {"points": [point]})
    served = client.get("/api/results/eh_front").json()["result"]
    assert served["network_note"] == " ".join([NO_FLOW, GRID, OTHER])


def test_the_report_of_an_fmeca_has_the_text_for_a_table_alone():
    figs = {**CURRENT["figures"], nn.WORKSHEET_KEY: nn.FMECA}
    chapter = study_ram_payload(STUDY_RAM_FMECA, {**CURRENT, "figures": figs})
    assert chapter[nn.TEXT_KEY] == nn.FMECA


def test_the_workbook_names_the_runs_only_when_their_texts_differ():
    def written(*notes):
        frame = pd.DataFrame({"mode": ["g"], "MWh": [1.0]})
        tables = [Table("t", "", frame, footnote=n) for n in notes]
        ws = Workbook().active
        _write_table(ws, 1, "t", ["base", "b"], tables)
        return [c.value for (c,) in ws.iter_rows(min_row=5, max_col=1) if c.value]

    assert written("x", "x") == ["x"]
    assert written("x", "y") == ["base: x", "b: y"]


def test_the_write_up_names_the_front_by_its_title():
    ok = {"status": "ok", "payload": {nn.TEXT_KEY: "x"}}
    said = study_report._network_lines([{**ok, "id": k} for k in ("frontier", "mc")])
    front = "Cost-of-reliability frontier (adequacy campaign)"
    assert said == [f"{front}, Sequential Monte-Carlo LOLE/EUE: x"]


def test_the_chat_write_up_requires_each_text_once_with_its_sections():
    lines = _study(nn.serve("mc", MC))["required_disclosures"]
    assert lines[-1] == f"Sequential Monte-Carlo LOLE/EUE: {NO_FLOW}"
    assert "network_lines" not in _study(MC)
