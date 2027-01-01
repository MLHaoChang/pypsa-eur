"""E6-09 step B: every reader of the campus investment table says how many items the costs leave out.

The engine writes the count into ``campus_invest_scope.json``; the state, the assistant's answers and the investment
case take it from there. A run from before the count says "not recorded" (None), never 0.
"""

import dataclasses
import io
import json
import math

import openpyxl
import pytest
import yaml
from fastapi import HTTPException

from services import campus_electrical_service as ce
from tests.test_campus_electrical_ic_source import milp_dir, run_milp
from tests.test_campus_electrical_milp_job import (  # noqa: F401  (fixtures)
    SETTINGS,
    _clean_slot,
    hub,
)
from tests.test_campus_electrical_service import (  # noqa: F401  (fixtures)
    fake_investment,
    inv_row,
    purchase_rows,
    user_and_db,
)

NONE = float("nan")


def _left_out(need):
    row = inv_row(
        need,
        None,
        "cable",
        0,
        period=None,
        capex=NONE,
        status="not_costed",
        reason="nothing to buy",
    )
    return {**row, "opex_eur_per_a": NONE, "annualised_eur_per_a": NONE}


def _record(run, count):
    path = run / ce.cs.INVEST_SCOPE_JSON
    path.write_text(json.dumps({**json.loads(path.read_text()), "not_costed": count}))


def _study(project):
    """A real run whose PCC board is rated high enough, so it needs no purchase."""
    campus = yaml.safe_load(ce.get_state(project)["campus_yaml"])
    campus["campus"]["pcc"]["ik_rated_ka"] = {"value": 63.0, "source": "datasheet"}
    ce.save_campus(project, yaml.safe_dump(campus, sort_keys=False))
    ce.run(project, {**SETTINGS, "invest": True})
    return ce.campus_dir(project) / "run"


def test_a_run_says_how_many_items_it_left_out_wherever_its_cost_is_read(hub):  # noqa: F811
    _study(hub)
    state = ce.get_state(hub)["results"]
    rows = [r for r in state["investment"] if r["status"] == "not_costed"]
    assert rows and all(r["reason"] for r in rows)
    assert {
        r[c]
        for r in rows
        for c in ("capex_eur", "opex_eur_per_a", "annualised_eur_per_a")
    } == {None}
    assert state["not_costed"] == ce.get_investment(hub)["not_costed"] == len(rows)
    assert ce.owner_assets_response(hub)["not_costed"] == len(rows)
    json.dumps(ce.get_investment(hub), allow_nan=False)


def test_a_run_from_before_the_count_is_not_recorded_never_none_left_out(hub):  # noqa: F811
    path = _study(hub) / ce.cs.INVEST_SCOPE_JSON
    path.write_text(
        json.dumps(
            {k: v for k, v in json.loads(path.read_text()).items() if k != "not_costed"}
        )
    )
    assert ce.get_state(hub)["results"]["not_costed"] is None
    assert ce.get_investment(hub)["not_costed"] is None
    assert ce.owner_assets_response(hub)["not_costed"] is None
    assert any("null means not recorded" in n for n in ce.get_investment(hub)["notes"])


def test_an_item_without_a_price_is_no_asset_and_no_unmet_need_of_the_case(hub):  # noqa: F811
    run = fake_investment(hub, purchase_rows())
    before = ce.owner_assets_response(hub)
    run = fake_investment(hub, [*purchase_rows(), _left_out("cable CBL_2")])
    _record(run, 1)
    after = ce.owner_assets_response(hub)
    assert [a["name"] for a in after["assets"]] == [a["name"] for a in before["assets"]]
    assert (
        after["unresolved"] == before["unresolved"] == [] and after["not_costed"] == 1
    )
    assert not math.isnan(ce._least_cost_total(run))


@pytest.mark.parametrize("cost", [0.0, NONE])
def test_the_total_and_the_assets_are_the_same_with_an_older_tables_zero(hub, cost):  # noqa: F811
    kept = inv_row(
        "transformer T",
        None,
        "keep",
        1,
        existing=True,
        status="kept",
        reason="replacement unpriced",
        capex=cost,
    )
    run = fake_investment(
        hub,
        [
            {**purchase_rows()[0], "annualised_eur_per_a": 5.0},
            {**kept, "annualised_eur_per_a": cost},
        ],
    )
    assert ce._least_cost_total(run) == 5.0
    assert len(ce.owner_assets_response(hub)["assets"]) == 1


def test_a_row_with_an_unknown_status_is_refused_never_bought(hub):  # noqa: F811
    rows = purchase_rows()
    fake_investment(hub, [{**rows[0], "status": "leased"}, *rows[1:]])
    with pytest.raises(HTTPException) as err:
        ce.owner_assets_response(hub)
    assert err.value.status_code == 422
    assert (
        err.value.detail.startswith(f"{rows[0]['need']}: ")
        and "its status in the investment table" in err.value.detail
    )


def test_the_study_page_stays_readable_with_a_status_it_does_not_know(hub):  # noqa: F811
    rows = purchase_rows()
    fake_investment(hub, rows)
    fine = ce.get_state(hub)
    assert fine["owner_assets_error"] is None and fine["owner_assets_count"] > 0
    fake_investment(hub, [{**rows[0], "status": "leased"}, *rows[1:]])
    state = ce.get_state(hub)
    assert state["owner_assets_error"].startswith(f"{rows[0]['need']}: ")
    assert (state["owner_assets_count"], state["owner_assets_method"]) == (None, None)


def test_the_joint_optimisation_says_its_own_count(hub, monkeypatch):  # noqa: F811
    run_milp(hub, monkeypatch)
    _record(milp_dir(hub), 7)
    assert (
        ce.get_state(hub)["milp"]["results"]["not_costed"]
        == ce.get_milp(hub)["not_costed"]
        == 7
    )
    assert ce.owner_assets_response(hub)["not_costed"] == 7
    assert ce.get_state(hub)["results"]["not_costed"] != 7


@pytest.mark.parametrize(
    "count, said",
    [(3, 3), (0, 0), (None, None), ("3", None), (True, None), (-1, None), (1.5, None)],
)
def test_the_investment_case_takes_the_count_or_says_it_is_not_known(count, said):
    from routers.results import _ic_campus_summary
    from services.finance.report import _campus_study_block

    summary = _ic_campus_summary(
        {"study_method": "least_cost", "not_costed": count}, [], []
    )
    assert (
        _campus_study_block(summary)["not_costed"] == said
        and summary.not_costed == said
    )


def test_the_count_alone_is_a_statement_of_the_study_and_an_older_study_makes_none():
    from routers.results import _ic_campus_digest, _ic_campus_summary

    assert _ic_campus_summary({}, [], []) is None
    summary = _ic_campus_summary({"not_costed": 2}, [], [])
    assert summary.not_costed == 2
    old = dataclasses.replace(summary, not_costed=None, study_method="milp")
    new = dataclasses.replace(old, not_costed=2)
    digests = {_ic_campus_digest("h", False, (), [], (), s) for s in (old, new)}
    assert len(digests) == 2


def test_a_case_whose_study_does_not_say_keeps_its_hash():
    from services.finance.case import CampusSummary
    from services.results.finance_case import finance_case_hash
    from tests.test_finance_case_extra_assets import _hash_fixture

    summary = CampusSummary("least_cost", (("campus:x#1", "assumed", True),), ())
    assert (
        finance_case_hash(_hash_fixture(campus=summary)) == "ace03bfa949776a8"
    )  # as before the count: master cf449f89 gives this hash
    counted = dataclasses.replace(summary, not_costed=0)
    assert finance_case_hash(_hash_fixture(campus=counted)) != "ace03bfa949776a8"


@pytest.mark.parametrize(
    "block, said",
    [
        ({"not_costed": 3}, [3]),
        ({"not_costed": 0}, [0]),
        ({"study_method": "milp"}, ["not recorded"]),
        (None, []),
    ],
)
def test_the_cases_workbook_says_how_many_campus_items_it_leaves_out(block, said):
    from tests.test_finance_export_xlsx import _report, _values, build_workbook

    report = _report()
    if block is not None:
        report.sections["project"].payload["campus_study"] = block
    about = _values(openpyxl.load_workbook(io.BytesIO(build_workbook(report)))["About"])
    assert [r[1] for r in about if r[0] == "Campus items without a cost"] == said


@pytest.mark.parametrize(
    "study, said",
    [
        ({"not_costed": 3}, "3 campus items have no cost and are not in these figures"),
        ({"not_costed": 1}, "1 campus item has no cost and is not in these figures"),
        (
            {"not_costed": None},
            "the grid study did not record which campus items have no cost",
        ),
        ({}, "the grid study did not record which campus items have no cost"),
        ({"not_costed": 0}, None),
        (None, None),
    ],
)
def test_the_report_chapter_says_what_the_case_leaves_out(study, said):
    from services.reports.chapters import investment_disclosures, investment_payload

    project = {"payload": {} if study is None else {"campus_study": study}}
    lines = investment_disclosures(
        investment_payload({"sections": {"project": project}})
    )
    about = [line for line in lines if "campus item" in line]
    assert len(about) == (said is not None) and all(said in line for line in about)


@pytest.mark.parametrize("tool", ["campus_get_investment", "campus_get_milp"])
def test_the_assistants_tools_say_what_the_costs_leave_out(tool):
    from services.chat_tools_schema import TOOLS

    text = {t["name"]: t["description"] for t in TOOLS}[tool]
    assert "not_costed (how many items" in text and "say it with" in text


@pytest.mark.parametrize(
    "stored",
    [
        '{"not_costed": Infinity}',
        '{"not_costed": NaN}',
        '{"not_costed": -1}',
        '{"not_costed": 1.5}',
        '{"not_costed": true}',
        '{"not_costed": "3"}',
        '{"not_costed": "\\ud800"}',
        '{"not_costed": [3]}',
        "[3]",
        "3",
        '"three"',
        "{not json",
        pytest.param("[" * 200_000, id="unreadable"),
    ],
)
def test_a_stored_count_that_is_no_count_reads_as_not_recorded(hub, stored):  # noqa: F811
    """An imported project brings its record along: the count reads None, and the answer stays strict JSON."""
    run = fake_investment(hub, purchase_rows())
    (run / ce.cs.INVEST_SCOPE_JSON).write_text(stored)
    owner = ce.owner_assets_response(hub)
    assert owner["not_costed"] is None and owner["assets"]
    assert (
        ce._not_costed(run) is None
    )  # the one reader of the count, for the study page and the search too
    json.dumps(owner, allow_nan=False).encode("utf-8")


def test_a_stored_count_of_a_whole_number_is_read(hub):  # noqa: F811
    run = fake_investment(hub, purchase_rows())
    _record(run, 0)
    assert ce.owner_assets_response(hub)["not_costed"] == 0
    _record(run, 4)
    assert ce.owner_assets_response(hub)["not_costed"] == 4
