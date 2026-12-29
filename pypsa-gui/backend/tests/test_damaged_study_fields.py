"""A saved study can come from a file, so its cost reason and its products left short can have any type.
Every reader answers all the same: what it cannot read it leaves out or names, and what it can is as before."""

from __future__ import annotations

import json
import pickle

import numpy as np
import pytest

from routers.projects import _unwrap_results_state
from services.adequacy import front_words, levers, redundancy
from services.adequacy import old_study_costs as O
from services.adequacy import solve_basis as SB
from services.adequacy.eh_review import _MAX_UNMET, review_report
from services.reports import evidence as E

HALF_PAIR = "\ud800"
#: No text of a reason; the last is one no answer can carry.
ODD = [["x"], {"a": 1}, 7, True, float("nan"), b"x", HALF_PAIR]
LONG = "x" * 300_000
MYOPIC_WORDS = SB.REASON_TEXT[SB.MYOPIC]


def _row(**kw) -> dict:
    return {
        "product": "H2",
        "bus": "p",
        "name": "Hydrogen",
        "loads": ["a", "b"],
        "unmet": 150.0,
        "demand": 1000.0,
        "share": 0.15,
        "unit": "MWh",
        **kw,
    }


def _review(sections: dict, completeness: dict | None = None) -> list[dict]:
    found = review_report({"completeness": completeness or {}, "sections": sections})[
        "findings"
    ]
    json.dumps(found, allow_nan=False, ensure_ascii=False).encode(
        "utf-8"
    )  # as the route answers
    return found


def _unmet(stored) -> list[dict]:
    found = _review(
        {"multi_energy": {"status": "ok", "payload": {"unmet_products": stored}}}
    )
    return [f for f in found if f["id"].startswith("unmet_product")]


@pytest.mark.parametrize("code", ODD)
def test_a_reason_that_is_no_text_is_none(code):
    assert SB.reason_text(code) is None


def test_a_reason_is_in_words_and_never_longer_than_300_characters():
    assert SB.reason_text(SB.MYOPIC) == MYOPIC_WORDS
    assert len(SB.reason_text(LONG)) == 300
    assert max(map(len, SB.REASON_TEXT.values())) < 300


# ── the compare page ─────────────────────────────────────────────────────


@pytest.fixture
def compare(client, api_project, project_storage_dir, session_state):
    """The compare page's study, of a project whose saved study has these ``sections``."""
    api_project("p")
    session_state(client)["eh_study"] = {
        "status": "done",
        "report": {"cost_at_target_eur": None},
    }
    r = client.post("/api/projects/p", params={"force": True, "rebind": True})
    assert r.status_code == 200, r.text
    path = project_storage_dir("p") / "results_state.pkl"

    def read(sections, basis=O.BASIS) -> dict:
        raw = pickle.loads(path.read_bytes())
        raw[O.BASIS_KEY] = basis
        raw["data"]["eh_study_record"]["report"]["sections"] = sections
        path.write_bytes(pickle.dumps(raw))
        r = client.get("/api/projects/p/compare-state")
        assert r.status_code == 200, r.text
        return r.json()["eh_study"]

    return read


def _cost(reason) -> dict:
    return {
        "cost": {
            "status": "not_established",
            "note": None,
            "payload": {"reason": reason},
        }
    }


def test_the_compare_page_opens_whatever_the_cost_section_holds(compare):
    damaged = [
        ["x"],
        "x",
        7,
        {"cost": ["x"]},
        {"cost": "x"},
        {"cost": {"payload": ["x"]}},
        {"cost": {"payload": 7}},
    ]
    for sections in [*damaged, *map(_cost, ODD)]:
        assert compare(sections)["cost_reason"] is None, sections
    assert len(compare(_cost(LONG))["cost_reason"]) == 300
    assert compare(_cost(SB.MYOPIC))["cost_reason"] == MYOPIC_WORDS


# ── the review ───────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "section",
    [
        ["x"],
        "x",
        7,
        {"status": "not_established", "payload": ["x"]},
        *map(lambda r: _cost(r)["cost"], ODD),
    ],
)
def test_the_review_reads_past_a_damaged_cost_section(section):
    ids = [f["id"] for f in _review({"cost": section}, {"cost": "not_established"})]
    assert "not_established_cost" in ids and "cost_not_established" not in ids


@pytest.mark.parametrize("note", [*ODD, LONG])
def test_the_review_says_there_is_no_cost_with_a_damaged_note(note):
    section = {
        "status": "not_established",
        "note": note,
        "payload": {"reason": SB.MYOPIC},
    }
    (f,) = [f for f in _review({"cost": section}) if f["id"] == "cost_not_established"]
    assert f["title"] == "Study cost not established" or (
        note == LONG and len(f["title"]) <= 500
    )
    assert "full horizon" in f["recommendation"]


@pytest.mark.parametrize(
    "stored",
    [
        "x",
        7,
        {"a": 1},
        ["x"],
        [None],
        [{}],
        [_row(product=["x"])],
        [_row(bus=None)],
        [_row(product=HALF_PAIR)],
    ],
)
def test_a_product_row_that_cannot_be_read_is_said_not_dropped(stored):
    (f,) = _unmet(stored)
    assert (f["title"], f["severity"]) == ("Product delivery not known", "medium")
    assert "Run the study again" in f["recommendation"]


@pytest.mark.parametrize("payload", [["x"], "x", 7])
def test_the_review_reads_past_a_damaged_product_section(payload):
    assert (
        _review({"multi_energy": payload})
        == _review({"multi_energy": {"payload": payload}})
        == []
    )


@pytest.mark.parametrize("field", ["share", "unmet"])
@pytest.mark.parametrize(
    "value", [None, "x", ["x"], float("nan"), float("inf"), 10**400]
)
def test_a_shortfall_without_a_finite_figure_is_not_known(field, value):
    (f,) = _unmet([_row(**{field: value})])
    assert f["title"] == "Hydrogen delivery not known" and f["severity"] == "medium"


def test_a_negative_share_is_not_known_either():
    (f,) = _unmet([_row(share=-0.2)])
    assert f["title"] == "Hydrogen delivery not known"


@pytest.mark.parametrize(
    "odd",
    [
        {"name": ["x"]},
        {"loads": "ab"},
        {"loads": [["x"], None]},
        {"unit": ["x"]},
        {"demand": float("inf")},
        {"more": LONG},
    ],
)
def test_other_odd_fields_do_not_hide_the_shortfall(odd):
    (f,) = _unmet([_row(**odd)])
    assert f["severity"] == "high" and "(15.0 % of demand)" in f["title"]
    assert len(json.dumps(f)) < 2000


def test_a_sound_row_reads_as_before():
    (f,) = _unmet([_row()])
    assert f["evidence"] == {
        "product": "Hydrogen",
        "bus": "p",
        "loads": "a, b",
        "unmet": 150.0,
        "demand": 1000.0,
        "share": 0.15,
        "unit": "MWh",
    }


def test_a_study_with_very_many_products_gives_a_short_answer_that_says_so():
    found = _unmet(
        [_row(bus=f"b{i}", name=LONG, loads=[LONG] * 500) for i in range(2_000)]
    )
    assert len(found) == _MAX_UNMET + 1
    assert found[-1]["title"] == "Product delivery not known"
    assert len(json.dumps(found)) < 500_000


# ── the report, the front and the option tables ──────────────────────────


@pytest.mark.parametrize("reason", ODD)
def test_the_report_is_built_with_a_damaged_reason(reason):
    from tests.test_report_evidence import _populated

    report = _populated()
    report["completeness"]["levers"] = "ok"
    report["sections"]["frontier"]["payload"]["points"][2]["cost_reason"] = reason
    report["sections"]["levers"] = {
        "status": "ok",
        "note": None,
        "payload": {
            "options": [
                {"cost_reason": reason},
                {"cost_reason": MYOPIC_WORDS},
                {"cost_reason": LONG},
            ]
        },
    }
    tables = E.collect_evidence(
        eh_report=report, study_report=None, worksheet=None
    ).tables
    said = [v for k, v in tables["levers"].rows if k == "Cost not established"]
    assert said == [MYOPIC_WORDS, "x" * 299 + "…"]
    assert "Not established:" not in tables["frontier"].rows[2][2]


@pytest.mark.parametrize("reason", ODD)
def test_a_front_with_a_damaged_reason_still_reads(reason):
    res = {
        "cost_note": reason,
        "points": [{"status": "ok", "point": {"cost_reason": reason}}],
    }
    assert front_words.front_rows({"result": res})[0]["cost_reason"] is None
    assert front_words._notices(res) == []


@pytest.mark.parametrize("reason", ODD)
def test_an_option_table_with_a_damaged_reason_gives_its_plain_words(reason):
    option = {
        "status": "ok",
        "meets_target": True,
        "cost_at_target_eur": None,
        "cost_reason": reason,
    }
    with pytest.raises(
        redundancy.RedundancyScenarioError, match="no feasible redundancy option"
    ):
        redundancy.select_redundancy_option({"options": [option]})
    assert "Cost not established" not in str(
        levers.levers_section_status({"options": [option]})
    )


# ── the version of the cost definition in the file ───────────────────────


@pytest.mark.parametrize(
    "basis", [np.array([1, 1]), np.array([]), [1], "1", True, 1.0, None]
)
def test_a_file_whose_version_is_no_number_is_read_as_an_old_one(basis, monkeypatch):
    seen = []
    monkeypatch.setattr(O, "withhold", seen.append)
    data = {"adequacy_report": None}
    assert (
        _unwrap_results_state({"__schema__": 1, "data": data, O.BASIS_KEY: basis})
        is data
    )
    assert seen == [data]
    assert (
        _unwrap_results_state({"__schema__": 1, "data": data, O.BASIS_KEY: O.BASIS})
        is data
    )
    assert len(seen) == 1


def test_the_compare_page_opens_with_a_damaged_version(compare):
    assert compare({}, basis=np.array([1, 1]))["state"] in ("current", "out_of_date")
