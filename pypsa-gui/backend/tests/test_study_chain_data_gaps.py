"""The data-gap and assumptions summary (DC chain 05)."""

from __future__ import annotations

import json

from services.study_chain import data_gaps, record as R

LEDGER = [
    {"item": "PUE", "value": 1.3, "source": "assumed", "note": "template"},
    {
        "item": "Grid price",
        "value": 80.0,
        "unit": "EUR/MWh",
        "source": "assumed",
        "component": "Generator",
        "entity": "grid",
        "field": "marginal_cost",
    },
    {"item": "Site name", "value": "x", "source": "user"},
]
PROFILE = [
    {"item": "PUE", "value": "1.3 at or below 20 °C", "source": "assumed", "note": "n"},
    {
        "item": "ignored: waste heat export is not modelled",
        "value": "not modelled",
        "source": "assumed",
        "note": "n",
    },
]
RUN = [
    {
        "key": "mc_draws",
        "label": "Runs",
        "value": 200,
        "shown": "200",
        "reason": "default",
        "section": "scenarios",
        "card": "reliability",
        "component": "",
        "entity": "",
        "field": "mc_draws",
    },
    {
        "key": "outage_rate:Generator:gas",
        "label": "Gas outage rate",
        "value": 0.02,
        "shown": "2 %",
        "reason": "carrier default",
        "section": "assets",
        "card": "reliability",
        "component": "Generator",
        "entity": "",
        "field": "",
    },
]


def chain(status="done", freshness="fresh"):
    return {
        "stages": [
            {
                "stage": "planning",
                "status": status,
                "freshness": freshness,
                "problem": None,
                "record": {
                    "assumptions": [
                        {
                            "item": "BESS cost",
                            "provenance": "assumed",
                            "moves_result": True,
                            "value": 3,
                            "unit": "k",
                        },
                        {
                            "item": "Site area",
                            "provenance": "user",
                            "moves_result": True,
                        },
                    ]
                },
            }
        ]
    }


def rows():
    return data_gaps.merge_rows(
        ledger=LEDGER,
        dc_assumed=["pue_at_design", "backup.mode"],
        profile_ledger=PROFILE,
        run_assumptions=RUN,
        chain=chain(),
    )


def test_no_assumed_value_is_missing():
    keys = {r["key"] for r in rows()}
    assert {
        "ledger:item:PUE",
        "ledger:field:Generator/grid/marginal_cost",
        "dc_assumed:pue_at_design",
        "dc_assumed:backup.mode",
        "load_profile:PUE",
        "run:mc_draws",
        "run:outage_rate:Generator:gas",
        "record:planning:BESS cost",
    } <= keys
    # a stated value is not a gap
    assert not any("Site" in r["label"] for r in rows())


def test_sorted_by_impact_then_stage():
    out = rows()
    order = [data_gaps._IMPACT_ORDER[r["moves_result"]] for r in out]
    assert order == sorted(order)
    moving = [r for r in out if r["moves_result"] is True]
    stages = [R.STAGES.index(r["stage"]) for r in moving]
    assert stages == sorted(stages)
    assert out[-1]["moves_result"] is False


def test_fix_targets_only_where_a_field_edits_the_input():
    by = {r["key"]: r for r in rows()}
    assert (
        by["ledger:field:Generator/grid/marginal_cost"]["fix"]["field"]
        == "marginal_cost"
    )
    assert by["dc_assumed:backup.mode"]["fix"]["section"] == "assets"
    assert by["run:mc_draws"]["fix"]["section"] == "scenarios"
    assert by["ledger:item:PUE"]["fix"] is None
    assert by["load_profile:PUE"]["fix"] is None
    assert by["run:outage_rate:Generator:gas"]["stage"] == "ram"


def test_ignored_profile_rows_do_not_move_the_result():
    by = {r["key"]: r for r in rows()}
    assert (
        by["load_profile:ignored: waste heat export is not modelled"]["moves_result"]
        is False
    )


def test_a_template_run_misses_no_assumed_row():
    """Walk a created DC template: every ledger row marked assumed, every
    assumed DC field and every profile row marked assumed is in the table."""
    from project_templates import eh_templates as T

    planning = T.planning_spec("eh_datacenter", {"start_year": 2027, "end_year": 2040})
    spec, assumed = T.dc_load_create("eh_datacenter", {}, planning)
    block = T.dc_load_meta("eh_datacenter", spec, assumed)
    ledger = T.TEMPLATE_META["eh_datacenter"].get("ledger") or []
    out = data_gaps.merge_rows(
        ledger=ledger, dc_assumed=block["assumed"], profile_ledger=block["ledger"]
    )
    keys = {r["key"] for r in out}
    for r in ledger:
        if r.get("source") in ("assumed", "illustrative"):
            assert f"ledger:{R.ledger_key(r) or r.get('item')}" in keys
    assert {f"dc_assumed:{f}" for f in assumed} <= keys
    for r in block["ledger"]:
        assert f"load_profile:{r['item']}" in keys
    assert len(out) == len(keys)


def by_key(**kw):
    return {r["key"]: r for r in data_gaps.merge_rows(**kw)}


def test_moves_source_says_where_the_flag_comes_from():
    out = by_key(
        ledger=LEDGER,
        dc_assumed=["pue_at_design"],
        profile_ledger=PROFILE,
        run_assumptions=RUN,
        chain=chain(),
    )
    assert out["dc_assumed:pue_at_design"]["moves_source"] == "static"
    assert out["run:mc_draws"]["moves_source"] == "static"
    assert out["load_profile:PUE"]["moves_source"] == "unknown"
    rec = out["record:planning:BESS cost"]
    assert (rec["moves_result"], rec["moves_source"], rec["stale"]) == (
        True,
        "record",
        False,
    )


def test_a_stale_or_unchecked_record_does_not_count_as_measured():
    for status, fresh in (
        ("done", "stale"),
        ("done", "unknown"),
        ("out_of_date", "stale"),
    ):
        rec = by_key(chain=chain(status, fresh))["record:planning:BESS cost"]
        assert (rec["moves_result"], rec["moves_source"], rec["stale"]) == (
            None,
            "unknown",
            True,
        )


def test_no_non_assumed_row_appears():
    out = rows()
    assert all(r["provenance"] == "assumed" for r in out)
    labels = {r["label"] for r in out}
    assert "Site name" not in labels and "Site area" not in labels


def test_the_same_input_from_two_sources_keeps_both_and_names_the_conflict():
    out = by_key(
        ledger=[{"item": "Discount rate", "value": 0.07, "source": "assumed"}],
        run_assumptions=[{"key": "dr", "label": "discount rate", "shown": "0.08"}],
    )
    a, b = out["ledger:item:Discount rate"], out["run:dr"]
    assert a["conflicts_with"] == ["run:dr"] and b["conflicts_with"] == [
        "ledger:item:Discount rate"
    ]
    same = by_key(
        ledger=[{"item": "Discount rate", "value": "0.07", "source": "assumed"}],
        run_assumptions=[{"key": "dr", "label": "Discount rate", "shown": "0.07"}],
    )
    assert not any("conflicts_with" in r for r in same.values())


def test_a_later_duplicate_in_one_source_wins():
    out = by_key(
        ledger=[
            {"item": "X", "value": 1, "source": "assumed"},
            {"item": "X", "value": 2, "source": "assumed"},
        ]
    )
    assert out["ledger:item:X"]["shown"] == "2"


def test_an_unreadable_source_is_a_named_row_never_an_empty_one():
    out = by_key(
        ledger_problem="the template marker cannot be read",
        profile_ledger="junk",
        run_problem="busy",
        chain={
            "stages": [{"stage": "ram", "status": "unreadable", "problem": "bad entry"}]
        },
    )
    for key in (
        "unreadable:template ledger",
        "unreadable:load profile ledger",
        "unreadable:run assumptions",
        "unreadable:ram stage record",
    ):
        assert out[key]["unreadable"] is True and out[key]["moves_source"] == "unknown"
    # absent is no rows
    assert (
        data_gaps.merge_rows(ledger=None, profile_ledger=None, chain={"stages": []})
        == []
    )


def test_every_fix_target_names_a_real_input():
    """No dangling link: the section is a flow section, a component field is
    a field of that PyPSA component, a DC field is one the dc-load write
    route takes, a goal field is one the reliability goal has."""
    import pypsa
    from services.dc_assumed import FIELDS as DC_FIELDS
    from services.dc_load_update import PATCH_KEYS
    from services.reliability_goal import GOAL_FIELDS

    from services.flow_sections import SECTION_IDS as sections

    comps = pypsa.Network().components
    dc = data_gaps.merge_rows(dc_assumed=list(DC_FIELDS))
    out = [*rows(), *dc]
    seen = 0
    for r in out:
        f = r["fix"]
        if not f:
            continue
        seen += 1
        assert f["section"] in sections, r["key"]
        if r["key"].startswith("dc_assumed:"):
            assert f["field"].split(".")[0] in PATCH_KEYS, r["key"]
        elif f["card"] == "reliability" and f["section"] == "scenarios":
            assert f["field"] in GOAL_FIELDS, r["key"]
        elif f["component"] and f["field"]:
            assert f["field"] in comps[f["component"]].defaults.index, r["key"]
    assert seen >= 4


# ── the route ───────────────────────────────────────────────────────────────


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
