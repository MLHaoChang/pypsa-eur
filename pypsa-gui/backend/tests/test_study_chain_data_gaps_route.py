"""The assumptions summary route (DC chain 05)."""

from __future__ import annotations

import json

from tests import test_viewer_role_gate as gate


baseline, helpers_state, world, as_user = (
    gate.baseline,
    gate.helpers_state,
    gate.world,
    gate.as_user,
)


def test_the_route_is_project_scoped(client):
    assert (
        client.get("/api/projects/no_such_project/study-chain/assumptions").status_code
        == 404
    )


def test_a_viewer_reads_and_a_non_member_is_refused(world, as_user, other_org_client):
    url = f"/api/projects/{world['project']}/study-chain/assumptions"
    assert as_user(world["viewer"]).get(url).status_code == 200
    stranger = as_user(gate._member(world["session_local"], gate._org_of(world)))
    assert stranger.get(url).status_code == 404
    assert other_org_client.get(url).status_code == 404


def test_the_route_lists_the_template_rows_and_an_unreadable_marker(
    client, api_project, project_storage_dir
):
    name = api_project("gaps_route")
    d = project_storage_dir(name)
    (d / "eh_template.json").write_text(
        json.dumps(
            {
                "template": "eh_datacenter",
                "ledger": [{"item": "PUE", "value": 1.3, "source": "assumed"}],
            }
        )
    )
    body = client.get(f"/api/projects/{name}/study-chain/assumptions").json()
    assert "ledger:item:PUE" in {r["key"] for r in body["rows"]}
    (d / "eh_template.json").write_text("{not json")
    rows_ = client.get(f"/api/projects/{name}/study-chain/assumptions").json()["rows"]
    assert "unreadable:template ledger" in {r["key"] for r in rows_}


def test_a_write_in_flight_is_a_409_not_a_wait(client, api_project, monkeypatch):
    name = api_project("gaps_busy")
    from services import study_chain

    monkeypatch.setattr(study_chain, "_quiet", lambda ctx: None)
    r = client.get(f"/api/projects/{name}/study-chain/assumptions")
    assert r.status_code == 409
    assert r.json()["detail"]["error_kind"] == "network_busy"
