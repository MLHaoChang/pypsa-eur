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
    assert not any(r["conflicts_with"] for r in same.values())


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


def test_a_row_that_is_not_an_object_is_skipped():
    assert (
        data_gaps.merge_rows(
            ledger=["junk", None], profile_ledger=[3], run_assumptions=["x"]
        )
        == []
    )


def test_a_record_counts_only_when_done_and_fresh():
    rec = by_key(chain=chain("failed", "fresh"))["record:planning:BESS cost"]
    assert rec["moves_source"] == "unknown" and rec["stale"] is True


def test_template_value_and_empty_rows_never_conflict():
    out = by_key(
        ledger=[{"item": "PUE at design", "value": 1.3, "source": "assumed"}],
        dc_assumed=["pue_at_design"],
        run_assumptions=[{"key": "e", "label": "PUE at design", "shown": ""}],
    )
    assert not any(r["conflicts_with"] for r in out.values())
    out = by_key(
        ledger=[{"item": "Rate", "value": 1, "source": "assumed"}],
        run_assumptions=[{"key": "r", "label": "Rate", "shown": "2"}],
    )
    assert all(r["conflicts_with"] for r in out.values())


def test_a_rows_label_and_key_fall_back_to_the_item_and_the_empty_string():
    out = data_gaps.merge_rows(
        ledger=[{"item": "Only item", "value": 1, "source": "assumed"}],
        profile_ledger=[{"value": 1, "source": "assumed"}],
        run_assumptions=[{"label": "L", "shown": "s"}],
    )
    assert {r["label"] for r in out} == {"Only item", "", "L"}
    assert {r["key"] for r in out} >= {"load_profile:", "run:"}


def test_project_rows_reads_files_only(tmp_path):
    assert data_gaps.project_rows(tmp_path) == []
    (tmp_path / "eh_template.json").write_text(
        json.dumps(
            {
                "template": "eh_datacenter",
                "ledger": [{"item": "A", "value": 1, "source": "assumed"}],
            }
        )
    )
    assert [r["key"] for r in data_gaps.project_rows(tmp_path)] == ["ledger:item:A"]
    (tmp_path / "eh_template.json").write_text("{bad")
    keys = {r["key"] for r in data_gaps.project_rows(tmp_path)}
    assert keys == {"unreadable:template ledger"}
    # a dc_load block's assumed fields and ledger are read
    (tmp_path / "eh_template.json").write_text(
        json.dumps(
            {
                "template": "eh_datacenter",
                "ledger": [],
                "dc_load": {
                    "assumed": ["pue_at_design"],
                    "ledger": [{"item": "PUE", "value": "1.3", "source": "assumed"}],
                },
            }
        )
    )
    keys = {r["key"] for r in data_gaps.project_rows(tmp_path)}
    assert {"dc_assumed:pue_at_design", "load_profile:PUE"} <= keys


def test_fix_targets_are_exact_with_and_without_component_and_entity():
    out = by_key(
        ledger=[
            {"item": "a", "value": 1, "source": "assumed", "field": "f"},
            {
                "item": "b",
                "value": 1,
                "source": "assumed",
                "field": "g",
                "component": "Generator",
                "entity": "e1",
            },
        ],
        run_assumptions=[
            {
                "key": "k1",
                "label": "k1",
                "shown": "1",
                "card": "reliability",
                "field": "mc_draws",
            },
            {
                "key": "k2",
                "label": "k2",
                "shown": "1",
                "card": "reliability",
                "field": "x",
                "component": "Link",
                "entity": "l1",
                "section": "assets",
            },
        ],
    )
    assert (
        out["ledger:field://f"]["fix"] is None
    )  # no component, no goal field: no home
    assert out["ledger:field:Generator/e1/g"]["fix"] == {
        "card": "inputs",
        "section": "assets",
        "component": "Generator",
        "entity": "e1",
        "field": "g",
    }
    assert out["run:k1"]["fix"] == {
        "card": "reliability",
        "section": "scenarios",
        "component": "",
        "entity": "",
        "field": "mc_draws",
    }
    assert out["run:k2"]["fix"] == {
        "card": "reliability",
        "section": "assets",
        "component": "Link",
        "entity": "l1",
        "field": "x",
    }


def test_a_record_assumption_without_a_value_shows_nothing():
    c = chain()
    c["stages"][0]["record"]["assumptions"].append(
        {"item": "No value", "provenance": "assumed", "moves_result": False}
    )
    assert by_key(chain=c)["record:planning:No value"]["shown"] == ""


def test_a_profile_row_that_is_not_assumed_is_not_a_gap():
    assert (
        data_gaps.merge_rows(
            profile_ledger=[{"item": "m", "value": 1, "source": "measured"}]
        )
        == []
    )


def test_every_row_has_one_shape():
    for r in rows():
        assert {"stale", "unreadable", "conflicts_with"} <= set(r)
        assert isinstance(r["conflicts_with"], list)


def test_the_real_template_fix_targets_resolve():
    """eh_datacenter as built: each row's fix names a flow section, a component
    that exists, its first entity in the network, and a field that is a column
    of that component's table, the outage rate, or the goal."""
    from project_templates import eh_templates as T
    from services.adequacy.run_assumptions import run_assumptions
    from services.flow_sections import SECTION_IDS
    from services.reliability_goal import GOAL_FIELDS

    n = T.build_eh_datacenter()
    tpl = T.TEMPLATE_META["eh_datacenter"]
    out = data_gaps.merge_rows(
        ledger=tpl["ledger"],
        run_assumptions=run_assumptions(n, {}, tpl),
        links=frozenset({"grid_import"}),
    )
    fixes = [r for r in out if r["fix"]]
    assert len(fixes) >= 5
    for r in out:
        f = r["fix"]
        if not f:
            continue
        assert f["section"] in SECTION_IDS, r["key"]
        if not f["component"]:
            assert f["field"] in GOAL_FIELDS and f["section"] == "scenarios", r["key"]
            continue
        static = n.components[f["component"]].static
        assert f["entity"] in static.index, (r["key"], f["entity"])
        if r["key"].startswith("run:shared_failures:"):
            assert not f["field"]  # the page opens the common-cause groups
            continue
        # The first write adds the outage rate's column, on every component a row can name
        # (test_template_outage_data.py writes it through the route and reads it back). The
        # unit size has a field on the form and no column: the solver settings keep it
        # (test_unit_size_entry.py).
        assert f["field"] in static.columns or f["field"] in (
            "outage_rate_value",
            "unit_size_mw",
            "start_failure_rate",  # as the outage rate (test_start_failures.py)
        ), r["key"]
    by = {r["key"]: r for r in out}
    lole = by["ledger:field://target_lole_h"]
    assert (
        lole["fix"]["section"] == "scenarios"
        and lole["fix"]["field"] == "target_lole_h"
    )
    assert by["ledger:field:Link/grid_import/connection_ramp"]["fix"] is None


def test_a_dc_load_that_is_not_an_object_is_an_unreadable_row(tmp_path):
    for bad in ("junk", ["a"], 3):
        (tmp_path / "eh_template.json").write_text(
            json.dumps({"template": "eh_datacenter", "ledger": [], "dc_load": bad})
        )
        keys = {r["key"] for r in data_gaps.project_rows(tmp_path)}
        assert keys == {"unreadable:data-centre set-up"}


def test_fields_no_write_route_is_checked_for_have_no_link():
    for field in (
        "outage_rate_basis",
        "connection_ramp",
        "oscillation",
    ):
        out = by_key(
            ledger=[
                {
                    "item": "x",
                    "value": 1,
                    "source": "assumed",
                    "component": "Link",
                    "entity": "grid_import",
                    "field": field,
                }
            ],
            run_assumptions=[
                {
                    "key": "k",
                    "label": "k",
                    "shown": "1",
                    "card": "reliability",
                    "section": "assets",
                    "component": "Generator",
                    "entity": "g",
                    "field": field,
                }
            ],
        )
        assert all(r["fix"] is None for r in out.values()), field


def test_an_unreadable_row_has_one_plain_label_and_no_exception_text():
    r = by_key(run_problem="the run's assumed inputs could not be read")[
        "unreadable:run assumptions"
    ]
    assert r["label"] == "Run assumptions" and r["shown"] == ""
    assert "Error" not in r["label"] + r["source"]


def test_values_share_one_format_and_labels_are_sentence_case():
    assert data_gaps._shown(80.123456, "EUR/MWh") == "80.12 EUR/MWh"
    assert data_gaps._shown(3, "MW") == "3 MW"
    assert data_gaps._shown(12345.6) == "12,350"
    assert data_gaps._shown(250000.0, "EUR") == "250,000 EUR"
    assert data_gaps._shown(0.00012345) == "0.0001234"
    assert data_gaps._shown(1.5) == "1.5"
    assert data_gaps._shown(0.0) == "0"
    assert data_gaps._shown(float("nan")) == "nan"
    assert data_gaps._shown(float("inf")) == "inf"
    assert data_gaps._shown(-float("inf")) == "-inf"
    assert data_gaps._sentence("  grid price ") == "Grid price"
    assert data_gaps._shown(True) == "yes"
    assert data_gaps._sentence("grid price") == "Grid price"
    assert data_gaps._sentence("PUE at design") == "PUE at design"


def test_run_rows_format_a_value_and_pass_a_given_shown_through():
    out = data_gaps._run_rows(
        [
            {"key": "a", "label": "grid price", "value": 12345.6, "unit": "EUR/MWh"},
            {
                "key": "b",
                "label": "kept",
                "value": 1.5,
                "unit": "x",
                "shown": "as given",
            },
        ],
        frozenset(),
    )
    assert out[0]["shown"] == "12,350 EUR/MWh"
    assert out[1]["shown"] == "as given"


def test_every_label_site_is_sentence_case_and_keeps_acronyms():
    ledger = data_gaps._ledger_rows(
        [{"item": "x", "label": "grid price", "value": 1, "source": "assumed"}],
        frozenset(),
    )
    assert ledger[0]["label"] == "Grid price"
    profile = data_gaps._profile_rows(
        [{"item": "pue at design", "value": 1.3, "source": "assumed"}]
    )
    assert profile[0]["label"] == "Pue at design"
    profile = data_gaps._profile_rows(
        [{"item": "PUE at design", "value": 1.3, "source": "assumed"}]
    )
    assert profile[0]["label"] == "PUE at design"
    run = data_gaps._run_rows([{"key": "k", "label": "mc draws"}], frozenset())
    assert run[0]["label"] == "Mc draws"
    run = data_gaps._run_rows([{"key": "k", "label": "MTTR hours"}], frozenset())
    assert run[0]["label"] == "MTTR hours"
    record = data_gaps._record_rows(
        {
            "stages": [
                {
                    "stage": "load",
                    "status": "done",
                    "freshness": "fresh",
                    "record": {
                        "assumptions": [
                            {
                                "item": "peak share",
                                "provenance": "assumed",
                                "value": 2.0,
                                "moves_result": True,
                            },
                            {
                                "item": "UPS efficiency",
                                "provenance": "assumed",
                                "value": 2.0,
                                "moves_result": True,
                            },
                        ]
                    },
                }
            ]
        }
    )
    assert [r["label"] for r in record] == ["Peak share", "UPS efficiency"]
