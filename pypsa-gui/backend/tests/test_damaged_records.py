"""A project file can hold any value where the app wrote a number, a list or a text."""

import json

import pandas as pd
import pypsa
import pytest

from gridspine.ingest.background_harmonics import (
    BACKGROUND_JSON,
    load_background,
    parse_background,
    save_background,
)
from gridspine.schema.contracts import ContractError
from services import (
    campus_electrical_service,
    chat_tools,
    project_meta,
    study_chain,
)
from services.adequacy import critical_load, grid_connection, ram_inputs
from services.commercial import lp_bindings
from services.study_chain import bundle_chain, feedback_store, record

HALF = "\ud800"  # half of a surrogate pair: UTF-8 can't write it
DEEP = "[" * 200_000 + "]" * 200_000
ODD = [10**400, float("inf"), float("nan"), "text", HALF, [1], {"a": 1}, True]
by_kind = pytest.mark.parametrize("odd", ODD, ids=lambda x: repr(x)[:12])


@pytest.mark.parametrize(
    "odd",
    [*ODD, 0, -1, 2.5, lp_bindings.LP_RECIPE + 1, None],
    ids=lambda x: repr(x)[:12],
)
def test_a_solve_without_a_readable_recipe_asks_for_a_new_solve(odd):
    solved = {"import": "imp", "lp_recipe": odd}
    assert lp_bindings.energy_recipe_of(solved) == 1
    assert lp_bindings.capacity_all_newly_bound(solved)


def test_a_recipe_that_a_solve_wrote_is_kept():
    for recipe in range(1, lp_bindings.LP_RECIPE + 1):
        assert lp_bindings.energy_recipe_of({"lp_recipe": recipe}) == recipe
    assert not lp_bindings.capacity_all_newly_bound(
        {"lp_recipe": lp_bindings.LP_RECIPE}
    )


@by_kind
def test_a_connection_record_that_is_none_reads_as_no_record(odd):
    n = pypsa.Network()
    assert lp_bindings.links_record(n) is None
    n.meta[lp_bindings.META_LINKS] = odd
    assert lp_bindings.links_record(n) == (odd if isinstance(odd, dict) else None)
    if not isinstance(odd, dict):
        assert lp_bindings.energy_cost_rows(n, None) is None


@pytest.mark.parametrize(
    "text",
    [DEEP, "[", HALF, "7", '["a", 3]'],
    ids=lambda x: x[:4].encode(errors="replace").decode(),
)
def test_the_connections_a_control_watches_read_as_not_entered(text):
    assert grid_connection.protected_names(text) == ()


@pytest.mark.parametrize(
    "text", [DEEP, "[", "7", "\xff"], ids=["deep", "cut off", "number", "other bytes"]
)
def test_the_island_settings_read_as_none(tmp_path, text):
    from services.adequacy.island_config import SIDECAR_NAME

    (tmp_path / SIDECAR_NAME).write_bytes(text.encode("latin-1"))
    assert critical_load.sidecar(tmp_path) is None
    assert critical_load.sidecar(None) is None


def test_a_load_name_can_be_shown():
    n = pypsa.Network()
    n.add("Bus", "b")
    n.add("Load", ["dc", "office"], bus="b")
    n.loads["eh_critical"] = [True, False]
    said = critical_load.quoted([HALF + "x" * 500, "dc"])
    assert said == f"“?{'x' * 79}” and “dc”"
    said.encode()
    assert critical_load.note(n, None) is None


@by_kind
def test_a_floor_that_is_no_cover_is_refused(odd):
    row = {"period": 2030, "value": odd, "k": None}
    with pytest.raises(record.StageRecordError, match="cover in MW") as refused:
        record._floor_periods([row])
    assert len(str(refused.value)) < 200
    assert record._floor_periods([{**row, "value": 3}])[0]["value"] == 3


@by_kind
def test_the_chat_reads_a_case_with_odd_flags(odd):
    for flags in (odd, [odd]):
        report = {"sections": {"project": {"payload": {"flags": flags, "owner": HALF}}}}
        for said in (
            chat_tools._ic_summary({}, report),
            chat_tools._ic_summary({"flags": flags}, None),
        ):
            assert len(said["flags"]) == isinstance(flags, list)
            json.dumps(said, ensure_ascii=False).encode()


@by_kind
def test_a_group_of_shared_outages_that_cannot_be_read_is_refused(odd):
    group = {"name": "pumps", "kind": "gas_supply", "members": ["a", "b"], "beta": 0.1}
    assert ram_inputs.parse_groups([group])[0].beta == 0.1
    for key in group:
        if odd == "text" and key in ("name", "kind"):
            continue
        with pytest.raises(ram_inputs.RamInputError) as refused:
            ram_inputs.parse_groups([{**group, key: odd}])
        json.dumps(refused.value.detail(), ensure_ascii=False).encode()
        with pytest.raises(ram_inputs.RamInputError):
            ram_inputs.parse_groups([{**group, "members": ["a", HALF]}])


@by_kind
def test_a_maintenance_window_that_cannot_be_read_is_refused(odd):
    window = {"component": "a", "start_h": 1, "end_h": 5}
    assert ram_inputs.parse_windows([window])
    for key in window:
        if odd == "text" and key == "component":
            continue
        with pytest.raises(ram_inputs.RamInputError) as refused:
            ram_inputs.parse_windows([{**window, key: odd}])
        json.dumps(refused.value.detail(), ensure_ascii=False).encode()


@by_kind
def test_saved_groups_of_an_odd_schema_are_refused_in_one_short_sentence(tmp_path, odd):
    path = tmp_path / ram_inputs.CC_FILE
    path.write_text(json.dumps({"schema": odd, "version": 1, "groups": []}))
    with pytest.raises(ram_inputs.RamInputError) as refused:
        ram_inputs.load_groups(tmp_path)
    assert (
        "an unknown schema" in refused.value.message
        and len(refused.value.message) < 200
    )


@pytest.mark.parametrize("value", ["1e300", "100.1"])
def test_a_harmonic_above_the_voltage_itself_is_refused(value):
    said = {"poc": "P", "source": "meter", "measured_on": "2026-01-01"}
    assert parse_background("order,u_h_pct_p95\n5,100\n", **said)["orders_pct"] == {
        5: 100.0
    }
    with pytest.raises(ContractError, match="order 5"):
        parse_background(f"order,u_h_pct_p95\n5,{value}\n", **said)


def test_an_infinite_figure_of_a_table_reads_as_none():
    rows = campus_electrical_service._records(
        pd.DataFrame({"a": [float("inf"), float("nan"), 1.0]})
    )
    assert rows == [{"a": None}, {"a": None}, {"a": 1.0}]


@by_kind
def test_a_stored_background_with_an_odd_value_is_refused(tmp_path, odd):
    stored = parse_background(
        "order,u_h_pct_p95\n5,1\n", poc="P", source="meter", measured_on="2026-01-01"
    )
    save_background(tmp_path, stored)
    assert load_background(tmp_path)["orders_pct"] == {5: 1.0}
    odds = [
        {**stored, "orders_pct": {5: odd}},
        {**stored, "orders_pct": odd},
        {**stored, "source": HALF},
    ]
    for kept in odds if odd is not True else odds[1:]:
        (tmp_path / BACKGROUND_JSON).write_text(json.dumps(kept))
        with pytest.raises(
            ContractError, match="import the background again"
        ) as refused:
            load_background(tmp_path)
        str(refused.value).encode()


@pytest.mark.parametrize(
    ("orders", "why"),
    [
        ({}, "no order"),
        ({"5": 2.0, "05": 1.0}, "an order given twice"),
        ({"0": 1.0}, "an order outside 2..50"),
        ({"51": 1.0}, "an order outside 2..50"),
    ],
)
def test_a_stored_background_holds_what_an_import_takes(tmp_path, orders, why):
    stored = parse_background(
        "order,u_h_pct_p95\n5,1\n", poc="P", source="meter", measured_on="2026-01-01"
    )
    (tmp_path / BACKGROUND_JSON).write_text(
        json.dumps({**stored, "orders_pct": orders})
    )
    with pytest.raises(ContractError, match=why):
        load_background(tmp_path)


def test_a_background_nested_too_deep_is_refused(tmp_path):
    (tmp_path / BACKGROUND_JSON).write_text(DEEP)
    with pytest.raises(ContractError, match="import the background again"):
        load_background(tmp_path)


def _unit(comp, **own):
    n = pypsa.Network(snapshots=range(3))
    n.add("Bus", ["fuel", "site"])
    n.add("Load", "l", bus="site", p_set=5.0)
    at = {"bus": "site"} if comp == "Generator" else {"bus0": "fuel", "bus1": "site"}
    n.add("Generator", "source", bus="fuel", p_nom=100.0)
    n.add(comp, "unit", p_nom=10.0, marginal_cost=1.0, **at, **own)
    return n


@pytest.mark.parametrize("comp", ["Generator", "Link"])
@pytest.mark.parametrize(
    "field, words",
    [("min_up_time", "minimum up time"), ("min_down_time", "minimum down time")],
)
def test_no_solve_starts_with_a_minimum_time_of_more_than_a_year(comp, field, words):
    from services.solver_service import SolverConfig
    from services.validation_service import validate_for_run

    def said(n):
        return [
            i.message for i in validate_for_run(n, SolverConfig()) if words in i.message
        ]

    long = _unit(comp, committable=True, **{field: 8761})
    assert said(long) == [
        f"The {words} of “unit” (8,761 h) is longer than 8,760 hours, a year. Enter at most 8,760."
    ]
    with pytest.raises(ValueError, match=words):
        long.optimize.create_model()
    most = _unit(comp, committable=True, **{field: 8760})
    assert not said(most)
    most.optimize.create_model()
    always_on = _unit(comp, **{field: 8761})
    assert not said(always_on)
    always_on.optimize.create_model()


def test_the_form_takes_a_minimum_time_of_at_most_a_year():
    from pydantic import ValidationError

    from models import schemas
    from services.solver import minimum_times

    models = [
        m
        for m in vars(schemas).values()
        if "min_up_time" in getattr(m, "model_fields", {})
    ]
    assert len(models) >= 2
    for model in models:
        need = {k: "x" for k, f in model.model_fields.items() if f.is_required()}
        model(**need, min_up_time=minimum_times.MOST, min_down_time=minimum_times.MOST)
        for field in minimum_times.FIELDS:
            with pytest.raises(ValidationError):
                model(**need, **{field: minimum_times.MOST + 1})


@pytest.mark.parametrize("odd", [HALF, "x" * 300_000], ids=["half", "long"])
def test_a_study_record_with_a_text_no_answer_can_carry_is_refused(odd):
    stored = record.build_record(
        "planning",
        status="skipped",
        reason="why",
        ledger=[],
        records={},
        artefacts=[{"kind": "table", "id": "t"}],
        solve_rules={"rule": 1},
    )
    assert record.validate(stored) == stored
    inputs = stored["inputs"]
    for bad in (
        {**stored, "reason": odd},
        {**stored, "artefacts": [{"kind": "table", "id": odd}]},
        {**stored, "inputs": {**inputs, "solve_rules": {odd: 1}}},
        {**stored, "inputs": {**inputs, "ledger": {odd: "f"}}},
    ):
        with pytest.raises(record.StageRecordError):
            record.validate(bad)
    note = {"status": "failed", "reason": odd, "at": stored["ran_at"]}
    rows = record.evaluate({}, [], attempts={"planning": note})
    (row,) = (r for r in rows if r["stage"] == "planning")
    assert row["status"] == record.UNREADABLE
    json.dumps(rows, ensure_ascii=False).encode()
    assert record.build_attempt("failed", reason=odd)["reason"].strip()


@pytest.mark.parametrize(
    "reason, shown",
    [
        ("no plan", "no plan"),
        (f"unit {HALF}1 has no size", "unit ?1 has no size"),
        ("é" * record.MAX_TEXT, "é" * record.MAX_TEXT),
        ("é" * (record.MAX_TEXT + 1), "é" * (record.MAX_TEXT - 1) + "…"),
        (HALF * 10**6, "?" * (record.MAX_TEXT - 1) + "…"),
    ],
    ids=list("abcde"),
)
def test_a_failed_stage_says_why(reason, shown, tmp_path):
    """Whatever the reason holds, the stage reads failed with it."""
    study_chain.mark_attempt(tmp_path, "planning", "running")
    study_chain.mark_attempt(tmp_path, "planning", "failed", reason=reason)
    attempts = project_meta.read_key(tmp_path, study_chain.META_KEY)["attempts"]
    rows = record.evaluate({}, [], attempts=attempts)
    (row,) = (r for r in rows if r["stage"] == "planning")
    assert (row["status"], row["attempt"]["reason"]) == ("failed", shown)
    json.dumps(rows, ensure_ascii=False).encode()
    assert bundle_chain.StepRefused(reason).reason == shown


@pytest.mark.parametrize("reason", ["", "  \n", None], ids=list("abc"))
def test_a_failed_stage_without_a_reason_says_so(reason, tmp_path):
    study_chain.mark_attempt(tmp_path, "planning", "running")
    study_chain.mark_attempt(tmp_path, "planning", "failed", reason=reason)
    stored = project_meta.read_key(tmp_path, study_chain.META_KEY)
    attempt = stored["attempts"]["planning"]
    assert attempt["status"] == "failed"
    assert attempt["reason"] == "The stage failed and gave no reason."


def test_a_round_of_a_chain_feedback_run_is_kept_whole():
    row = {"round": 1, "sizes": {f"unit {k}": float(k) for k in range(5_000)}}
    assert feedback_store._json(row) == row


@pytest.mark.parametrize("reason", [f"unit {HALF}1", "x" * 10**5], ids=list("ab"))
def test_a_chain_feedback_run_ends_with_its_verdict(reason, tmp_path):
    feedback_store.start(tmp_path, "r")
    feedback_store.begin_attempt(tmp_path, "r")
    out = feedback_store.finish(tmp_path, "r", "failed", reason)
    assert out["status"] == "failed"
    assert out["verdict"] == record.carried(reason)
    attempt = project_meta.read_key(tmp_path, study_chain.META_KEY)["attempts"][
        "planning"
    ]
    assert attempt["status"] == "failed" and len(attempt["reason"]) <= record.MAX_TEXT
    json.dumps([out, attempt], ensure_ascii=False).encode()


# --- stored files that a page reads ---------------------------------------------------------------------------

ODD_FILES = {
    "deep": "[" * 100_000,
    "digits": "9" * 5_000,
    "bytes": b"\xff\xfe\x00",
    "list": "[1]",
    "number": "5",
    "empty": "",
}


def _put(path, content):
    path.write_bytes(content if isinstance(content, bytes) else content.encode())


@pytest.mark.parametrize("content", ODD_FILES.values(), ids=ODD_FILES.keys())
def test_a_damaged_sites_or_map_file_reads_as_none(tmp_path, content):
    from services import map_layout_service as ml, site_service as ss

    _put(tmp_path / ss.SITES_FILE, content)
    _put(tmp_path / ml.MAP_LAYOUT_FILE, content)
    assert ss.read_sites(tmp_path) == ss.empty_document()
    assert ml.read_map_layout(tmp_path) == ml.empty_document()


def test_a_name_with_half_a_character_stays_sendable_in_the_map_and_the_sites(tmp_path):
    from services import map_layout_service as ml, site_service as ss

    _put(
        tmp_path / ml.MAP_LAYOUT_FILE,
        '{"routes": {"Line/a\\ud800": [[1, 2], [3, NaN]]}, "bubbles": {}}',
    )
    _put(tmp_path / ss.SITES_FILE, '{"sites": [{"name": "a\\ud800"}]}')
    assert ml.read_map_layout(tmp_path)["routes"] == {"Line/a?": [[1, 2], [3, None]]}
    assert ss.read_sites(tmp_path)["sites"] == [{"name": "a?"}]


CUT = {
    "period": 2030,
    "hour": 1,
    "scenario": "seamless",
    "kind": "inertia",
    "required": 5.0,
}
ODD_CUTS = {
    "a number for the cuts": {"cuts": 5},
    "a text as a cut": {"cuts": ["x"]},
    "no kind": {"cuts": [{**CUT, "kind": None}]},
    "half a character": {"cuts": [{**CUT, "kind": "a\ud800"}]},
    "infinity": {"cuts": [{**CUT, "required": float("inf")}]},
    "a huge number": {"cuts": [{**CUT, "required": 10**400}]},
    "a huge hour": {"cuts": [{**CUT, "hour": 10**400}]},
}


@pytest.mark.parametrize(
    "held",
    [*map(json.dumps, ODD_CUTS.values()), *ODD_FILES.values()],
    ids=[*ODD_CUTS, *ODD_FILES],
)
def test_damaged_frequency_cuts_are_refused_and_name_the_way_out(tmp_path, held):
    from services.solver.island import (
        CUTS_FILE,
        CUTS_UNREADABLE,
        IslandRefusal,
        load_applied_cuts,
    )

    _put(tmp_path / CUTS_FILE, held)
    with pytest.raises(IslandRefusal) as said:
        load_applied_cuts(tmp_path, [])
    assert str(said.value) == CUTS_UNREADABLE


def test_the_page_of_the_cuts_refuses_a_damaged_file_and_reads_odd_trials(
    tmp_path, monkeypatch
):
    from fastapi import HTTPException

    from services import campus_island_cuts as cic
    from services.solver.island import CUTS_FILE

    monkeypatch.setattr(cic, "_cuts_path", lambda project: tmp_path / CUTS_FILE)
    monkeypatch.setattr(cic, "_proposed_rows", lambda project: [])
    monkeypatch.setattr(cic, "_closed", lambda project: None)
    monkeypatch.setattr(cic, "_origin", lambda project: None)
    _put(tmp_path / CUTS_FILE, json.dumps({"cuts": [CUT], "trials": 7}))
    out = cic.get_cuts(None)
    assert out["applied"] == [CUT] and out["trials"] == []
    more = {"note": "a\ud800", "event": {"mw": 10**400}}
    _put(tmp_path / CUTS_FILE, json.dumps({"cuts": [CUT | more]}))
    assert cic.get_cuts(None)["applied"] == [CUT]
    _put(
        tmp_path / CUTS_FILE,
        json.dumps(
            {"cuts": [CUT], "trials": [{"verdict": "a\ud800", "objective": 10**400}]}
        ),
    )
    assert cic.get_cuts(None)["trials"] == [{"verdict": "a?", "objective": None}]
    _put(tmp_path / CUTS_FILE, json.dumps({"cuts": 5}))
    with pytest.raises(HTTPException) as said:
        cic.get_cuts(None)
    assert (
        said.value.status_code == 422
        and said.value.detail["error_kind"] == "island_cuts_unreadable"
    )
    assert cic.clear_cuts(None)["applied"] == []


# --- what a network's own notes hold ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "periods",
    [
        5,
        "x",
        [{"build_year": float("inf"), "p_nom_opt": 1.0}],
        [{"build_year": 10**400, "p_nom_opt": 10**400}],
    ],
    ids=["number", "text", "infinity", "huge"],
)
def test_a_damaged_vintage_record_leaves_the_row_its_own_size(periods):
    import pandas as pd

    from services.adequacy.activity import vintage_breakdown

    n = pypsa.Network()
    n.meta["vintage_results"] = {
        "Generator": {"g": {"initial_capacity": 0.0, "periods": periods}}
    }
    row = pd.Series({"p_nom_opt": 1.0, "lifetime": 20.0})
    assert vintage_breakdown(n, "generators", "g", row) is None
    n.meta["vintage_results"]["Generator"]["g"] = {
        "initial_capacity": 10**400,
        "periods": [],
    }
    assert vintage_breakdown(n, "generators", "g", row) is None


def test_a_write_off_class_has_at_most_a_hundred_years():
    from datetime import date

    from services.finance.tax_layers import ClassRefused, schedule_for

    for cls in ("sl_10000000000", "db_0.2_101", "afa_101"):
        with pytest.raises(ClassRefused, match="at most 100 years"):
            schedule_for(cls, None, date(2030, 1, 1))
    assert sum(schedule_for("afa_100", None, date(2030, 1, 1))) == pytest.approx(1.0)


@pytest.mark.parametrize("skipped", [5, "x", ["x"], [10**400], [None]])
def test_a_damaged_count_of_skipped_solves_says_nothing(skipped):
    from services.solver import pcs_statcom as ps

    n = pypsa.Network()
    n.meta.update({ps.BASIS_KEY: ps.MAX_BASIS, ps.SKIPPED_KEY: skipped})
    assert not any("the solver retried" in note for note in ps.cost_notes(n))
    n.meta[ps.SKIPPED_KEY] = [2.0, 3]
    assert "(LP 2, 3, a build" in ps.cost_notes(n)[-1]


def test_an_answer_can_carry_whatever_a_file_held():
    from services.request_text import sendable

    deep = held = {}
    for _ in range(5_000):
        held["x"] = held = {}
    out = sendable(
        {
            "a\ud800": [
                1,
                True,
                None,
                "b\udfff",
                float("nan"),
                -float("inf"),
                10**400,
                (2.5,),
            ],
            "deep": deep,
        }
    )
    assert out["a?"] == [1, True, None, "b?", None, None, None, [2.5]]
    json.dumps(out, allow_nan=False, ensure_ascii=False).encode()


@pytest.mark.parametrize(
    ("module", "reader"),
    [
        ("results.grid_risk_production", "_num"),
        ("reports.figures", "_finite"),
        ("reports.chapters", "_num"),
        ("reports.network_chapters", "_num"),
        ("adequacy.activity", "_finite"),
        ("adequacy.front_words", "_num"),
        ("adequacy.verdict_line", "_num"),
        ("study_chain.data_request", "_number"),
        ("run_actions", "_num"),
        ("study.option_ranking", "_finite"),
        ("equipment_schedule", "_num"),
        ("provenance_graph.explain", "_finite"),
        ("study_chain.feedback", "_finite"),
        ("campus_island_tuning", "_number"),
    ],
)
def test_a_whole_number_that_no_float_holds_is_no_number(module, reader):
    import importlib

    read = getattr(importlib.import_module(f"services.{module}"), reader)
    assert read(10**400) is None and read([1]) is None and read(float("nan")) is None
    assert read(2) == 2.0 and read(2.5) == 2.5
