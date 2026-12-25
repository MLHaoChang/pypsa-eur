# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
E2E walk 2026-12-22 (IPP and investment): an edit that keeps the solved run on
screen (`runs.kept_run_stale`) leaves the investment case's key as it was, so
every reader of the case's staleness must pass it through `after_stale_run`.
The business case and the sensitivities did not, and read current beside an
investment case that read out of date. The business case also runs for the
owner the investment case ran for.
"""

import copy

import pytest
from fastapi import HTTPException
from services import ic_sensitivity as ics
from tests.test_business_case_routes import BC_URL, INPUTS_URL, _bc_poll
from tests.test_ic_sensitivity_e2e import NAME, SENS, _poll, _run_case, _solve, ipp  # noqa: F401

IC = "/api/results/investment_case"
CFG = "/api/simulation/solver_config"
FLOWS = "/api/simulation/commercial/value_flows"
LINES = {
    "inputs": {
        "lines": [
            {
                "name": "Guarantees of origin",
                "kind": "revenue",
                "category": "other",
                "unit": "MWh",
                "quantity_source": "typed",
                "quantity": 100.0,
                "price": 10.0,
                "escalation": "contract",
                "indexation": 0.0,
            }
        ]
    }
}


def _run_business_case(client) -> dict:
    r = client.put(INPUTS_URL, json={"business_case": LINES})
    assert r.status_code == 200, r.text
    r = client.post(BC_URL)
    assert r.status_code == 200, r.text
    return _bc_poll(client)


def _wind_cap(client, value: float) -> float:
    """Set the wind farm's `p_nom_max`; the value it had."""
    row = next(
        g
        for g in client.get("/api/network/generators").json()
        if g["name"] == "wind_farm"
    )
    r = client.patch(
        "/api/network/_bulk",
        json={
            "component_class": "Generator",
            "names": ["wind_farm"],
            "updates": {"p_nom_max": value},
        },
    )
    assert r.status_code == 200, r.text
    return row["p_nom_max"]


def _edit_that_keeps_the_run(client) -> float:
    before = _wind_cap(client, 7.0)
    # The premise: the investment case itself reads out of date.
    assert client.get(IC).json()["report"]["stale"] is True
    return before


def _put_flows(client, flows: dict) -> None:
    digest = client.get(FLOWS).json().get("digest", "*")
    r = client.put(FLOWS, json={"value_flows": flows}, headers={"If-Match": digest})
    assert r.status_code == 200, r.text


def _start_sensitivities(client) -> None:
    r = client.post(SENS)
    assert r.status_code == 200, r.text
    client.post(f"{SENS}/abort")
    _poll(lambda: client.get(SENS).json()["status"] != "running" or None, 120)


def _run_case_for(client, owner: str) -> None:
    assert client.post(IC, json={"owner": owner}).status_code == 200
    body = _poll(
        lambda: (lambda b: b if b["status"] != "running" else None)(
            client.get(IC).json()
        ),
        120,
    )
    assert body["status"] == "done", (owner, body.get("error"))


def _verdicts(client) -> dict:
    """What each reader of the one case says now."""
    return {
        "case": client.get(IC).json()["report"]["stale"],
        "business_case": client.get(BC_URL).json()["staleness"]["stale"],
        "sensitivities": client.get(SENS).json()["out_of_date"],
    }


def _all(stale: bool) -> dict:
    return dict.fromkeys(("case", "business_case", "sensitivities"), stale)


@pytest.mark.live_solve
def test_the_business_case_goes_out_of_date_with_its_investment_case(ipp):  # noqa: F811
    client, _report, _root = ipp
    got = _run_business_case(client)
    assert got["status"] == "done", got
    assert got["staleness"]["stale"] is False
    _edit_that_keeps_the_run(client)
    after = client.get(BC_URL).json()["staleness"]
    assert after["stale"] is True
    assert after["changed"] == ["investment_case"]


@pytest.mark.live_solve
def test_the_sensitivities_go_out_of_date_with_their_case(ipp):  # noqa: F811
    client, _report, root = ipp
    _start_sensitivities(client)
    assert client.get(SENS).json()["out_of_date"] is False
    _edit_that_keeps_the_run(client)
    assert client.get(SENS).json()["out_of_date"] is True
    # Nor may new steps depart from it.
    r = client.post(SENS)
    assert r.status_code == 409, r.text
    assert "ic_sensitivity_case_stale" in r.text


@pytest.mark.live_solve
def test_every_reader_follows_an_edit_and_its_undoing(ipp):  # noqa: F811
    """A value edit that keeps the run, then its undoing; a commercial-only edit, then
    its undoing. The three readers agree at every step (GK I3)."""
    client, _report, _root = ipp
    # The PUT writes the template's flows out in full, which the key and the solve's inputs
    # read as an edit: solve from that form, so that putting them back later is an undoing.
    _put_flows(client, client.get(CFG).json()["commercial"]["value_flows"])
    flows = client.get(CFG).json()["commercial"]["value_flows"]
    _solve(client)
    _run_case(client)
    assert _run_business_case(client)["status"] == "done"
    # The lines put above are an edit of the open project; the steps solve its saved copy.
    r = client.post(f"/api/projects/{NAME}", params={"force": True, "rebind": True})
    assert r.status_code == 200, r.text
    _start_sensitivities(client)
    assert _verdicts(client) == _all(False)

    before = _edit_that_keeps_the_run(client)
    assert _verdicts(client) == _all(True)
    _wind_cap(client, before)
    assert _verdicts(client) == _all(False)

    edited = copy.deepcopy(flows)
    edited["participants"].append(
        {"id": "bess_co", "name": "BESS owner", "role": "developer"}
    )
    _put_flows(client, edited)
    assert _verdicts(client) == _all(True)
    # The run is still the inputs' own: the reason is the terms, not the dispatch.
    assert "dispatch" not in client.get(IC).json()["report"]["changed"]
    after = client.get(BC_URL).json()["staleness"]
    assert after["changed"] == ["investment_case"]
    _put_flows(client, flows)
    assert _verdicts(client) == _all(False)


@pytest.mark.live_solve
def test_the_chat_step_refuses_a_case_whose_run_was_edited(ipp, bound_ctx):  # noqa: F811
    client, _report, _root = ipp
    args = {"driver": "capex", "side": "high"}
    with bound_ctx(client):
        assert ics.card(args)["key"] == "capex:high"
    before = _edit_that_keeps_the_run(client)
    with bound_ctx(client), pytest.raises(HTTPException) as exc:
        ics.card(args)
    assert exc.value.status_code == 409
    assert exc.value.detail["error_kind"] == "ic_sensitivity_case_stale"
    _wind_cap(client, before)
    with bound_ctx(client):
        assert ics.card(args)["key"] == "capex:high"


@pytest.mark.live_solve
def test_the_business_case_runs_for_the_owner_the_case_ran_for(ipp):  # noqa: F811
    client, _report, _root = ipp
    flows = copy.deepcopy(client.get(CFG).json()["commercial"]["value_flows"])
    flows["participants"].append(
        {"id": "bess_co", "name": "BESS owner", "role": "developer"}
    )
    for o in flows["asset_owners"]:
        if o["asset_id"] == "bess":
            o["owner"] = "bess_co"
    _put_flows(client, flows)
    # Each owner's own case: `done` means the rebuilt case has the stored case's hash.
    for owner in ("ipp", "bess_co"):
        _run_case_for(client, owner)
        if owner == "bess_co":
            # The first owner's business case is not this case's (the key names no owner).
            after = client.get(BC_URL).json()["staleness"]
            assert (after["stale"], after["changed"]) == (True, ["investment_case"])
            _run_case_for(client, "ipp")
            assert client.get(BC_URL).json()["staleness"]["stale"] is False
            _run_case_for(client, owner)
        got = _run_business_case(client)
        assert got["status"] == "done", (owner, got.get("error"))
    # The sensitivities step the saved project, from the second owner's NPV.
    r = client.post(f"/api/projects/{NAME}", params={"force": True, "rebind": True})
    assert r.status_code == 200, r.text
    _start_sensitivities(client)
    assert _verdicts(client) == _all(False)
    _run_case_for(client, "ipp")
    assert client.get(SENS).json()["out_of_date"] is True
    # A case for no named owner is refused: nothing run on an owner's case is its own.
    assert client.post(IC, json={}).status_code == 200
    refused = _poll(
        lambda: (lambda b: b if b["status"] != "running" else None)(
            client.get(IC).json()
        ),
        120,
    )
    assert "owner_ambiguous" in str(refused)
    after = client.get(BC_URL).json()["staleness"]
    assert (after["stale"], after["changed"]) == (True, ["investment_case"])
    assert client.get(SENS).json()["out_of_date"] is True
    _run_case_for(client, "bess_co")
    assert _verdicts(client) == _all(False)
    # The owner is removed again: that case is out of date, so nothing runs for them.
    flows["participants"].pop()
    for o in flows["asset_owners"]:
        if o["asset_id"] == "bess":
            o["owner"] = "ipp"
    _put_flows(client, flows)
    r = client.post(BC_URL)
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["code"] == "investment_case_missing"


@pytest.mark.live_solve
def test_results_from_before_the_conversion_go_out_of_date(ipp, monkeypatch):  # noqa: F811
    """MONEY-YEAR-2, -3 (GK finance, condition 4): a case stored without the `money_years` part gave its figures
    on 2025 costs. It, its business case and its sensitivities read out of date, and the case names the part."""
    from services.results import case_money

    client, _report, _root = ipp
    with monkeypatch.context() as m:
        m.setattr(case_money, "money_years_digest", lambda *_a: None)
        _run_case(client)
        assert _run_business_case(client)["status"] == "done"
        _start_sensitivities(client)
        assert _verdicts(client) == _all(False)
    assert _verdicts(client) == _all(True)
    assert "money_years" in client.get(IC).json()["report"]["changed"]
