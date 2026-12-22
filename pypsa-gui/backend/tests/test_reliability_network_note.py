# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""RELIABILITY-NETWORK-1, step 1: every reliability result says that no load
flow is run for the outages, and which branch outages it does count."""

from __future__ import annotations

import copy

import pytest

from services.adequacy import elcc, link_supply
from services.adequacy import network_note as nn
from services.adequacy.study_report import build_study_report
from services.reports.assemble import evidence_only_document
from services.reports.evidence import collect_evidence, evidence_hash, slice_for
from tests.test_adequacy_mc_sampled_fleet import _net

NO_FLOW = (
    "No load flow is run for the outages, so hours lost because a line, cable or "
    "transformer overloads, or a voltage leaves its limits, are not counted."
)
GRID = "Outages of the grid connection are included."
OTHER = "Outages of other lines, cables and transformers are not counted."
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
    new = {"status": "done", "result": {"engine": "mc", "network_scope": _scope((1, 1))}}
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
        points = [{"mc": {"network_scope": s} if s != "old" else {"n": 1}} for s in scopes]
        return {"result": {"points": [{"mc": None}, *points]}}

    def text(rec):
        return nn.serve("front", rec)["result"].get("network_note")

    assert text(front(_scope((1, 1)), _scope((1, 1)))) == nn.full_text(_scope((1, 1)))
    assert text(front(_scope((2, 2)), _scope((1, 2)))) == nn.full_text(_scope((1, 2)))
    assert text(front(_scope((1, 1)), "old")) == NO_FLOW
    assert text(front()) is None


def test_the_screening_and_the_sweep():
    assert nn.serve("copt", {})["network_note"] == f"{NO_FLOW} {NONE}"
    assert nn.serve("fmea_sweep", {"rows": [{}]})["network_note"] == nn.SWEEP
    assert nn.serve("fmea_sweep", {"rows": []}) == {"rows": []}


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
    for missing in ("critical_feeders", "fleet_scope"):
        old = {k: v for k, v in CERT.items() if k != missing}
        served = nn.serve_report(_report(cert=old))["sections"]["certification"]
        assert served["payload"]["network_note"] == NO_FLOW
    none = _report(cert={k: v for k, v in CERT.items() if k != "mc_lole_h"})
    assert nn.serve_report(none) == none


def test_the_fmea_rows_say_which_engine_they_come_from():
    a = {"rows": [{"failure_class": "A"}], "fleet_scope": CERT["fleet_scope"]}
    served = nn.serve_fmea_top({"rows": [{"failure_class": "B"}], "class_a": a})
    screening = f"Screening rows: {NO_FLOW} {GRID} {OTHER}"
    sweep = f"Link outage rows: {nn.SWEEP}"
    assert served["network_note"] == f"{screening} {sweep}"
    assert nn.serve_fmea_top({"rows": [], "class_a": a})["network_note"] == screening
    assert nn.serve_fmea_top({"rows": [{}]})["network_note"] == sweep
    assert nn.serve_fmea_top({"rows": []}) == {"rows": []}
    assert nn.fmea_text(None, {"C"}) == sweep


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
    assert lines("executive_summary").count(CERT_TEXT) == 1
    assert lines("executive_summary").count(mc_text) == 1
    assert CERT_TEXT in slice_for(new, "certification")["required_disclosures"]
    assert mc_text not in slice_for(new, "certification")["required_disclosures"]


def test_the_chat_write_up_requires_each_text_once_with_its_sections():
    lines = _study(nn.serve("mc", MC))["required_disclosures"]
    assert lines[-1] == f"mc: {NO_FLOW}"
    assert "network_lines" not in _study(MC)
