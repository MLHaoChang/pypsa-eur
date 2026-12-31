# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
The site study in chat, on every kind of project: each template, and a network that came without one.

Each tool the workflow names, and each write to the study basis, gives an answer or a typed refusal. None gives an
internal error, and none a figure for a data-centre load that is not there.
"""

from __future__ import annotations

import json
import pathlib
import re

import pytest

from harness import catalogue
from harness.workflows import get as get_workflow
from services import chat_service, chat_tools, study_chain
from services.pypsa_service import PyPSAService
from services.study_chain import marking
from services.study_chain import record as R

TEMPLATES = sorted(
    p.parent.name
    for p in (pathlib.Path(__file__).parents[1] / "project_templates").glob(
        "eh_*/eh_template.json"
    )
)
OWN = "3bus"
GENERIC = "eh_site"
SITES = [*TEMPLATES, GENERIC, OWN]
DATA_CENTRES = {"eh_datacenter", "eh_datacenter_staged"}
#: The call did not reach the tool, or the tool broke.
NOT_AN_ANSWER = {
    "internal_error",
    "no_active_project",
    "restriction_unavailable",
    "tool_error",
}
#: Asked of a person.
NOT_CALLED = {"ask_user"}


def _tools() -> list[str]:
    wf = get_workflow("dc-study-chain")
    text = wf.preamble + "".join(s.body for s in wf.steps)
    known = {t["name"] for t in catalogue.TOOLS}
    return sorted(set(re.findall(r"`([a-z_]+)`", text)) & known - NOT_CALLED)


@pytest.fixture
def site(client, request, _auth_db, seeded_identity):
    from db.models import Project
    from services import project_registry

    name = f"s_{request.param}"
    made = client.post(f"/api/projects/from_template/{request.param}", params={"name": name})  # fmt: skip
    assert made.status_code < 300, made.text
    _, session_local = _auth_db
    with session_local() as db:
        row = db.query(Project).filter_by(name=name).one()
        key = project_registry.registry_key(row)
        folder = project_registry.project_dir(row)
    ctx = study_chain._resident(name, key)
    assert ctx is not None, "the new project is not open"
    return {
        "id": request.param,
        "name": name,
        "client": client,
        "user": seeded_identity["user_id"],
        "ctx": ctx,
        "folder": folder,
    }


def _call(site, tool, args):
    """(error, cards, result) of one call as the chat makes it; a card is always declined."""
    session = chat_service.ChatSession()
    chat_tools.set_chat_session(session)
    chat_tools.set_acting_user(site["user"])
    binding = PyPSAService.bind_request_context(site["ctx"])
    frames, cards, told = [], [], []
    try:
        for event, data in chat_service._dispatch_real_tool_call(
            session, {"id": "t1", "name": tool, "input": args}, told
        ):
            frames.append((event, data))
            if event == "tool_pending_confirmation":
                cards.append(data)
                session.record_decision(data["confirmation_token"], "deny")
    finally:
        PyPSAService.reset_request_context(binding)
        chat_tools.set_chat_session(None)
    errors = [d for e, d in frames if e == "tool_error"]
    out = told[-1]["content"] if told and not errors else None  # what the model reads
    return (errors[0] if errors else None), cards, out


ARGS = {
    "study_chain_gate": [{"stage": s} for s in R.STAGES],
    "set_study_criterion": [
        {"cid": "thd", "value": 2.0, "note": "the operator's letter"}
    ],  # fmt: skip
    "set_study_boundary": [
        {
            "poc": None,
            "assets_in": ["site"],
            "assets_out": ["the public network"],
            "grid_role": "both",
            "note": "agreed with the operator",
        }
    ],
}


def test_the_workflow_names_the_tools_this_file_calls():
    assert {"study_chain_gate", "get_study_chain", "get_fmeca", "run_fmea_sweep"} <= set(_tools())  # fmt: skip


@pytest.mark.parametrize("site", SITES, indirect=True)
def test_every_tool_of_the_study_answers_or_refuses_by_name(site):
    bad = []
    for tool in [*_tools(), "set_study_criterion", "set_study_boundary"]:
        need = {t["name"]: t for t in catalogue.TOOLS}[tool]["input_schema"].get(
            "required", []
        )
        own = {k: site["name"] for k in ("name", "project_id") if k in need}
        for args in ARGS.get(tool, [own]):
            err, cards, out = _call(site, tool, args)
            if err is not None:
                kind = err.get("error_kind")
                my_fault = "did not run: the arguments" in err.get("message", "")
                if not kind or kind in NOT_AN_ANSWER or my_fault:
                    bad.append((tool, args, err))
            elif not cards and out is None:
                bad.append((tool, args, "no answer"))
    assert not bad, bad


@pytest.mark.parametrize("site", SITES, indirect=True)
def test_the_chain_says_what_the_site_has_and_what_the_app_cannot_mark(site):
    has = {**dict.fromkeys(TEMPLATES, False), **dict.fromkeys(DATA_CENTRES, True), GENERIC: None, OWN: None}  # fmt: skip
    out = site["client"].get(f"/api/projects/{site['name']}/study-chain").json()
    assert out["data_centre_load"] is has[site["id"]]
    # A site without a data-centre load has no load to study, so nothing marks that stage.
    asked = [s for s in R.STAGES if s != "load" or has[site["id"]] is not False]
    where = {s["stage"]: s["marking"]["where"] for s in out["stages"] if s["marking"]}
    assert list(where) == asked
    drawn = site["id"] not in {"eh_h2_hub_staged", "eh_ipp_hybrid", OWN}
    here = ["inputs", "ram"] if drawn else ["inputs"]
    assert [s for s in asked if where[s] == "here"] == here
    err, _, told = _call(site, "get_study_chain", {})
    assert err is None, err
    # The model gets a long answer cut to its beginning: both facts are in it, each stage it cannot mark by name.
    assert '"spill"' in told
    assert f'"data_centre_load": {json.dumps(has[site["id"]])}' in told.replace(
        "\\", ""
    )
    assert all(R.STAGE_LABELS[s] in told for s in asked if s not in here)
    # A thread that is already past the first step hears it from its own stage's gate.
    err, _, gate = _call(site, "study_chain_gate", {"stage": "inputs"})
    assert err is None and '"passed": false' in gate and '"optimisation"' in gate
    for stage in R.STAGES[1:]:
        err, _, gate = _call(site, "study_chain_gate", {"stage": stage})
        assert err is None and '"passed": false' in gate
        if stage not in asked:  # held up by the inputs alone
            assert '"not_applicable"' in gate and "can't be finished" not in gate
            continue
        if stage in here:
            assert '"reliability_study"' in gate and "can't be finished" not in gate
            continue
        assert (
            R.STAGE_LABELS[stage] in gate
            and "can't be finished on this project" in gate
        )
        # marking the bus that the diagram needs is the user's to do
        limit = "a limit of the app, not of your inputs" in gate
        assert limit is (stage != "ram") and (limit or "Critical bus" in gate)


@pytest.mark.parametrize("site", SITES, indirect=True)
def test_power_quality_gives_no_figure_without_a_data_centre_set_up(site):
    """The two data-centre templates are made here without their set-up form: that is said, not hidden."""
    r = site["client"].get(f"/api/projects/{site['name']}/study-chain/power-quality")
    kind = (
        "pq_dc_not_known"
        if site["id"] in {OWN, GENERIC, *DATA_CENTRES}
        else "pq_not_dc"
    )
    assert r.status_code == 409 and r.json()["detail"]["error_kind"] == kind
    said = "its set-up is missing" in r.json()["detail"]["message"]
    assert said is (site["id"] in DATA_CENTRES)


@pytest.mark.parametrize("site", ["eh_h2_hub"], indirect=True)
def test_a_stage_that_is_done_has_no_note(site):
    err, _, _ = _call(site, "get_study_chain", {})
    assert err is None
    study_chain.record_stage(site["folder"], "inputs")
    err, _, gate = _call(site, "study_chain_gate", {"stage": "inputs"})
    assert err is None and '"passed": true' in gate and '"marking": null' in gate


@pytest.mark.parametrize("site", ["eh_site"], indirect=True)
def test_a_product_row_that_cannot_be_read_leaves_the_chain_readable(site):
    from services.template_marker import MARKER_FILE

    marker = site["folder"] / MARKER_FILE
    told = json.loads(marker.read_text())
    told["site"] = {"loads": [], "products": [{"load": ["x"]}, {"load": {"a": 1}}, 7]}
    marker.write_text(json.dumps(told))
    r = site["client"].get(f"/api/projects/{site['name']}/study-chain")
    assert r.status_code == 200 and r.json()["data_centre_load"] is None
    r = site["client"].get(f"/api/projects/{site['name']}/study-chain/power-quality")
    assert r.status_code == 409
    assert r.json()["detail"]["error_kind"] == "pq_dc_not_known"
    err, _, _ = _call(site, "get_study_chain", {})
    assert err is None


@pytest.mark.parametrize("site", ["eh_datacenter"], indirect=True)
def test_without_a_critical_bus_the_copies_are_no_way_to_reliability(site):
    site["ctx"].network.buses["eh_critical"] = False
    r = site["client"].get(f"/api/projects/{site['name']}/study-chain")
    reasons = {x["stage"]: x["reason"] for x in r.json()["cannot_be_finished_here"]}
    assert "“Critical bus”" in reasons[R.STAGE_LABELS["ram"]]
    assert "Three futures" in reasons[R.STAGE_LABELS["planning"]]
    err, _, gate = _call(site, "study_chain_gate", {"stage": "ram"})
    assert err is None and "Critical bus" in gate and "Three futures" not in gate


@pytest.mark.parametrize("site", ["eh_datacenter", "eh_microgrid"], indirect=True)
def test_a_link_to_a_bus_that_is_gone_does_not_stop_the_study(site):
    n = site["ctx"].network
    critical = n.buses.index[n.buses["eh_critical"].fillna(False).astype(bool)][0]
    feeder = n.links.index[n.links["bus1"] == critical][0]
    n.remove("Bus", n.links.at[feeder, "bus0"])
    assert marking.draws_diagram(n) is False
    r = site["client"].get(f"/api/projects/{site['name']}/study-chain")
    assert r.status_code == 200, r.text
    err, _, gate = _call(site, "study_chain_gate", {"stage": "ram"})
    assert err is None and "can't be finished on this project yet" in gate
