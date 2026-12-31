# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""A solve that is out of date only because the app's own solve rules changed: no text blames the inputs."""

from __future__ import annotations

import pytest

from services.solver import solve_rules as R
from tests.test_pg13_edit_keeps_run import _solved_site
from tests.test_pg14_stale_run_snapshot import _edit, _workbook_rows
from tests.test_project_flow import _flow, site  # noqa: F401

FIX = {"fix": (1, lambda n, cfg: True)}
URL = "/api/results/workbook.xlsx"


@pytest.mark.parametrize("deferred", [False, True])
def test_the_flow_says_when_only_the_app_changed(client, site, monkeypatch, deferred):  # noqa: F811
    """The Results page picks its words by this (`useOnlyRulesChanged`)."""
    from routers import simulation

    project = _solved_site(client, site, "rules_flow")
    if (
        deferred
    ):  # the readiness check waits for a running solve: the flow's other answer
        busy = {"deferred": True, "deferred_reason": "busy"}
        monkeypatch.setattr(
            simulation, "preflight_validate", lambda _gather: (busy, [], None)
        )

    def results():
        sections = _flow(client, project)["sections"]
        return next(s for s in sections if s["section"] == "results")

    assert "only_rules_changed" not in results()
    monkeypatch.setattr(R, "RULES", FIX)
    after = results()
    assert after["freshness_by_kind"]["optimisation"] == "stale"
    assert after["only_rules_changed"] is True
    # An edited input is the user's change: the words about the app alone no longer hold.
    row = next(r for r in client.get("/api/network/loads").json() if r["name"] == "l")
    assert (
        client.put("/api/network/loads/l", json={**row, "p_set": 35.0}).status_code
        == 200
    )
    edited = results()
    assert edited["freshness_by_kind"]["optimisation"] == "stale"
    assert "only_rules_changed" not in edited


def test_the_workbook_says_the_app_changed_and_not_the_inputs(
    client,
    site,  # noqa: F811
    monkeypatch,
):
    from routers import results as rr

    _solved_site(client, site, "rules_workbook")
    monkeypatch.setattr(R, "RULES", FIX)

    def said():
        refused = client.get(URL)
        assert refused.status_code == 409, refused.text
        views = client.get("/api/results/workbook/views").json()
        stored = client.get(URL, params={"stored": "true"})
        assert stored.status_code == 200, stored.text
        return (
            refused.json()["detail"]["message"],
            views["blocked"],
            _workbook_rows(stored.content, "About", "Results")[1],
        )

    message, blocked, about = said()
    assert message == rr.WORKBOOK_RULES_CHANGED_MESSAGE
    assert blocked in (None, message)
    assert about == (
        "Out of date: the app now solves this project more accurately. "
        "These are this run's stored results, exported on request."
    )
    assert not any("inputs changed" in text for text in (message, about))
    # An edited input is the user's change: the words about the inputs are true again.
    _edit(client, "generators", "g", "marginal_cost", 25.0)
    message, blocked, about = said()
    assert message == blocked == rr.WORKBOOK_OUT_OF_DATE_MESSAGE
    assert "the inputs changed after this run" in about


@pytest.mark.parametrize("rules_only", [True, False])
def test_a_kept_run_is_refused_for_the_reason_that_holds(monkeypatch, rules_only):
    from routers import results as rr
    from services.provenance_graph import runs

    monkeypatch.setattr(runs, "only_rules_changed", lambda ctx=None: rules_only)
    plain, export = (rr._workbook_stale_message(offer) for offer in (False, True))
    assert ("inputs changed" in plain, "inputs changed" in export) == (
        not rules_only,
        not rules_only,
    )
    assert "export the last run as it is" in export
    assert rr._kept_run_freshness().get("only_rules_changed", False) is rules_only


@pytest.mark.parametrize("rules_only", [True, False])
def test_the_chat_note_follows_the_same_rule(monkeypatch, rules_only):
    from services import workflow_tools
    from services.chat_tools import _with_freshness

    stale = {"inputs_changed_since_solve": True, "results_current": False}
    monkeypatch.setattr(
        workflow_tools,
        "solve_freshness",
        lambda: {**stale, **({"only_rules_changed": True} if rules_only else {})},
    )
    note = _with_freshness({})["freshness_note"]
    assert note.startswith("stale: ")
    assert ("no input changed" in note) is rules_only
    assert ("the inputs changed after this solve" in note) is not rules_only
