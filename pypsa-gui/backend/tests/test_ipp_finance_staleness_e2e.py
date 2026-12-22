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
from tests.test_business_case_routes import BC_URL, INPUTS_URL, _bc_poll
from tests.test_ic_sensitivity_e2e import SENS, _poll, ipp  # noqa: F401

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


def _edit_that_keeps_the_run(client) -> None:
    r = client.patch(
        "/api/network/_bulk",
        json={
            "component_class": "Generator",
            "names": ["wind_farm"],
            "updates": {"p_nom_max": 7.0},
        },
    )
    assert r.status_code == 200, r.text
    # The premise: the investment case itself reads out of date.
    assert client.get(IC).json()["report"]["stale"] is True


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
    r = client.post(SENS)
    assert r.status_code == 200, r.text
    client.post(f"{SENS}/abort")
    _poll(lambda: client.get(SENS).json()["status"] != "running" or None, 120)
    assert client.get(SENS).json()["out_of_date"] is False
    _edit_that_keeps_the_run(client)
    assert client.get(SENS).json()["out_of_date"] is True
    # Nor may new steps depart from it.
    r = client.post(SENS)
    assert r.status_code == 409, r.text
    assert "ic_sensitivity_case_stale" in r.text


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
    digest = client.get(FLOWS).json().get("digest", "*")
    r = client.put(FLOWS, json={"value_flows": flows}, headers={"If-Match": digest})
    assert r.status_code == 200, r.text
    assert client.post(IC, json={"owner": "ipp"}).status_code == 200
    _poll(lambda: client.get(IC).json()["status"] == "done" or None, 120)
    got = _run_business_case(client)
    assert got["status"] == "done", got.get("error")
