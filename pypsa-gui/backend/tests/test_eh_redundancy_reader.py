"""GET /results/eh_redundancy: a stored comparison is always readable.

Studies saved before the pricing disclosure returned None for a blank pack
figure hold NaN in ``pricing.inv_energy_fom_share`` of both spare-battery
options and of the same two under ``selection.dominated``. The response encoder
refuses NaN, so the route answered 500 and the redundancy table never loaded.
"""

from __future__ import annotations

import copy
import json
import math

import pytest

from tests.test_eh_study_record_survives_reactivation import hub_project

URL = "/api/results/eh_redundancy"
SAVED = "old-redundancy"


def _option(scenario_id: str, **pricing) -> dict:
    return {
        "scenario_id": scenario_id,
        "status": "ok",
        "cost_at_target_eur": 1234.5,
        "meets_target": True,
        "applied": [{"name": "spare", "pricing": pricing}] if pricing else [],
    }


def _old_table() -> dict:
    """The shape an ``eh_microgrid`` study saved, plus one infinity."""
    batteries = [
        _option(
            f"parallel_storage@{k}",
            inv_power_fom_share=0.0,
            inv_energy_fom_share=math.nan,
        )
        for k in (1, 2)
    ]
    base, conversion = _option("base"), _option("n1_conversion")
    generation = _option("n1_generation", capital_cost=math.inf)
    return {
        "options": [base, generation, conversion, *batteries],
        "selection": {
            "selected_id": "n1_generation",
            "dominated": copy.deepcopy([base, conversion, *batteries]),
        },
    }


@pytest.fixture
def reopened(client, install_network, session_state):
    """A project saved with an old table, then reopened from its file."""
    hub_project(client, install_network, SAVED)
    session_state(client)["eh_redundancy_comparison"] = _old_table()
    r = client.post(f"/api/projects/{SAVED}", params={"force": True, "rebind": True})
    assert r.status_code == 200, r.text
    session_state(client)["eh_redundancy_comparison"] = None
    assert client.get(f"/api/projects/{SAVED}").status_code == 200
    return client


def _assert_readable(body: dict) -> None:
    json.dumps(body, allow_nan=False)
    for option in body["options"][3:5] + body["selection"]["dominated"][2:4]:
        pricing = option["applied"][0]["pricing"]
        assert pricing["inv_energy_fom_share"] is None  # missing, never 0
        assert pricing["inv_power_fom_share"] == 0.0  # a stated zero stays
        assert option["cost_at_target_eur"] == 1234.5
        assert option["meets_target"] is True
    assert body["options"][1]["applied"][0]["pricing"]["capital_cost"] is None


def test_no_comparison_is_204(client):
    assert client.get(URL).status_code == 204


def test_an_old_saved_study_opens(reopened):
    r = reopened.get(URL)
    assert r.status_code == 200, r.text
    _assert_readable(r.json())


def test_reading_leaves_the_stored_table_as_saved(reopened, session_state):
    assert reopened.get(URL).status_code == 200
    stored = session_state(reopened)["eh_redundancy_comparison"]
    assert repr(stored) == repr(_old_table())


def test_the_assistant_reads_the_same_table(reopened, _auth_db):
    from services import chat_tools
    from tests.test_eh_study_edited_since import _as_session

    with _as_session(reopened, _auth_db):
        _assert_readable(chat_tools.get_adequacy_results("eh_redundancy"))
