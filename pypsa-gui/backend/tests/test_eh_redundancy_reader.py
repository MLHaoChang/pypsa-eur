"""GET /results/eh_redundancy: a stored comparison is always readable.

Studies saved before the pricing disclosure returned None for a blank pack
figure hold a NaN in ``options[].applied[].pricing.inv_energy_fom_share``. The
response encoder refuses NaN, so the route answered 500 and the redundancy
table never loaded.
"""

from __future__ import annotations

import json

import pytest

from tests.test_eh_study_record_survives_reactivation import hub_project

URL = "/api/results/eh_redundancy"


def _old_table() -> dict:
    option = {
        "scenario_id": "parallel_storage@1",
        "status": "ok",
        "cost_at_target_eur": 1234.5,
        "achieved_ens_mwh": 0.0,
        "meets_target": True,
        "applied": [
            {
                "name": "eh_spare_storage",
                "pricing": {
                    "technology": "battery",
                    "inv_power_fom_share": 0.0,
                    "inv_energy_fom_share": float("nan"),
                },
            }
        ],
    }
    return {
        "options": [option],
        "selection": {"selected_id": "base", "dominated": [option]},
    }


def _assert_readable(r):
    assert r.status_code == 200, r.text
    body = json.loads(r.text, parse_constant=lambda c: pytest.fail(f"{c} on the wire"))
    for option in (body["options"][0], body["selection"]["dominated"][0]):
        pricing = option["applied"][0]["pricing"]
        assert pricing["inv_energy_fom_share"] is None  # missing, never 0
        assert pricing["inv_power_fom_share"] == 0.0  # a stated zero stays
        assert option["cost_at_target_eur"] == 1234.5
        assert option["meets_target"] is True


def test_no_comparison_is_204(client):
    assert client.get(URL).status_code == 204


def test_an_old_saved_study_with_a_blank_share_opens(
    client, install_network, session_state
):
    name = hub_project(client, install_network, "old-redundancy")
    session_state(client)["eh_redundancy_comparison"] = _old_table()
    _assert_readable(client.get(URL))

    r = client.post(f"/api/projects/{name}", params={"force": True, "rebind": True})
    assert r.status_code == 200, r.text
    session_state(client)["eh_redundancy_comparison"] = None
    assert client.get(f"/api/projects/{name}").status_code == 200
    _assert_readable(client.get(URL))


def test_the_assistant_reads_the_same_nulls(
    client, install_network, session_state, _auth_db
):
    from services import chat_tools
    from tests.test_eh_study_edited_since import _as_session

    hub_project(client, install_network, "old-redundancy-chat")
    session_state(client)["eh_redundancy_comparison"] = _old_table()
    with _as_session(client, _auth_db):
        table = chat_tools.get_adequacy_results("eh_redundancy")
    json.dumps(table, allow_nan=False)
