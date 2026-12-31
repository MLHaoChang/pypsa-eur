"""DC review 01a: the cost, reliability and CO2 front in chat.

The reader's words are the panel's (`frontModel.ts`), the run is charged to a
campaign at the engine's own solve count, the apply goes through the route's
revision check behind a card, and the tools reach the same records as the
panel's routes.
"""

from __future__ import annotations

import pathlib
import re
import time

import pytest

from tests.test_pg15_chat_writers_settle_the_run import solved  # noqa: F401
from tests.test_project_flow import site  # noqa: F401
from fastapi import HTTPException

from services.adequacy import front_words as W

FRONT_MODEL = (
    pathlib.Path(__file__).resolve().parents[2]
    / "frontend/src/pages/results/front/frontModel.ts"
)


# --------------------------------------------------------------------------
# The panel's words
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        W.OUT_OF_DATE_TEXT,
        W.SOURCE_WORDS["front"],
        W.SOURCE_WORDS["eh_study"],
        W.FAIL_INFEASIBLE,
        W.FAIL_ERROR,
        W.FAIL_OTHER,
        W.ON_FRONT,
        W.NOT_JUDGED,
        W.DOMINATED_BY.strip(),
        W.LEVEL_ENS,
        W.LEVEL_MARGIN,
        W.APPLY_REVISION,
        W.APPLY_EDITED,
        W.APPLY_BUSY,
        W.NOT_READ,
    ],
)
def test_each_copied_string_is_the_panels(text):
    src = FRONT_MODEL.read_text("utf-8")
    assert text in src


def test_the_mismatch_refusal_is_the_panels():
    # The TS literal is double-quoted (it holds an apostrophe).
    assert f'"{W.APPLY_MISMATCH}"' in FRONT_MODEL.read_text("utf-8")


def test_the_schema_copy_of_the_budget_is_the_engines():
    from harness.catalogue_tools import multi_objective_front as F
    from services.adequacy.front import MAX_FRONT_SOLVES

    assert F._MAX_FRONT_SOLVES == MAX_FRONT_SOLVES


def _point(
    i,
    *,
    level=None,
    cap=None,
    cost=None,
    eue=None,
    co2=None,
    on_front=True,
    by=(),
    status="ok",
):
    """testFixtures.ts's `point`: a reserve-margin lever, generic toy values."""
    cost = 1_000_000 + i * 50_000 if cost is None else cost
    eue = 4 - i if eue is None else eue
    lole = 3 - i * 0.5
    ok = status == "ok"
    return {
        "index": i,
        "lever": "reserve_margin",
        "level": 0.1 + 0.05 * i if level is None else level,
        "co2_cap_t_per_yr": cap,
        "status": status,
        "point": None
        if not ok
        else {
            "capex_eur_per_yr": cost * 0.7,
            "opex_eur_per_yr": cost * 0.3,
            "total_eur_per_yr": cost,
            "lp_ens_mwh": 0,
            "co2_t_per_yr": 2000 - i * 100 if co2 is None else co2,
            "capacities": {
                "generators:gas_turbine": 10 + i,
                "storage_units:bess": 4 + i,
                "stores:h2_tank": 20,
            },
            "capacity_units": {
                "generators:gas_turbine": "MW",
                "storage_units:bess": "MW",
                "stores:h2_tank": "MWh",
            },
        },
        "mc": None
        if not ok
        else {
            "lole_hours": lole,
            "lole_ci": [lole * 0.8, lole * 1.2],
            "eue_mwh": eue,
            "eue_ci": [eue * 0.75, eue * 1.25],
            "time_basis": "hours_per_year",
        },
        "dominated_by": list(by),
        "on_front": None if not ok else on_front,
    }


def _record(**o):
    points = [
        _point(0),
        _point(1),
        _point(2, cost=1_200_000, eue=1.5, co2=1500, cap=1500),
        _point(3, cost=1_250_000, eue=3.5, co2=1900, on_front=False, by=[1]),
        _point(4, status="infeasible"),
    ]
    res = {
        "lever": "reserve_margin",
        "levels": [0.1, 0.15, 0.2],
        "co2_caps_t_per_yr": [None, 1500],
        "points": points,
        "currency": "EUR",
        "reliability_basis": "mc_eue",
        "reliability_basis_note": None,
        "degenerate": {"axes": {}, "all": False, "text": None},
        "warning": None,
        "aborted": False,
    }
    return {
        "status": "done",
        "result": res,
        "error": None,
        "edited_since_study": False,
        **o,
    }


def test_the_rows_read_as_the_panel_reads_them():
    out = W.describe_front(
        _record(applied={"index": 2, "network_revision": 7}), "front", 7
    )
    rows = out["rows"]
    assert [r["label"] for r in rows] == ["#1", "#2", "#3", "#4", "#5"]
    assert [r["verdict"] for r in rows] == [
        "on the front",
        "on the front",
        "on the front",
        "dominated by #2",
        "not judged",
    ]
    assert rows[4]["failure"] == "No design meets this level" and rows[4]["built"] == []
    assert rows[0]["level"] == "10" and rows[2]["level"] == "20"
    assert rows[0]["co2_cap"] == "none" and rows[2]["co2_cap"] == "1,500"
    assert rows[0]["built"][0] == "gas_turbine: 10 MW"
    assert rows[2]["built"][2] == "h2_tank: 20 MWh"
    assert rows[2]["reliability"] == 1.5 and rows[2]["reliability_ci"] == [1.125, 1.875]
    assert rows[2]["chosen"] and not rows[1]["chosen"]
    assert out["applied"] == {"label": "#3", "network_revision": 7}
    assert out["headers"] == {
        "level": "Reserve margin (%)",
        "reliability": "EUE (MWh/yr)",
        "lole": "h/yr",
        "cost": "€/yr",
        "co2": "t/yr",
    }
    assert out["source_words"] == "Front study" and out["applicable"] is True
    assert out["out_of_date"] is None and out["network_revision"] == 7


def test_an_lp_basis_ens_lever_and_a_stale_record():
    rec = _record(edited_since_study=True)
    res = rec["result"]
    res.update(
        lever="ens_cap",
        reliability_basis="lp_ens",
        cost_note="the average over the plan's years",
        reliability_basis_note="ranked on the dispatch model's ENS",
        range_note="Rare outages are not in the simulated ranges of #1, so their upper ends can be too low.",
        degenerate={
            "axes": {"co2": {"text": "the CO2 cap never bound"}},
            "all": False,
            "text": None,
        },
    )
    for p in res["points"]:
        p["lever"] = "ens_cap"
    out = W.describe_front(rec, "front", 1)
    assert out["headers"]["level"] == "ENS target (per 10,000 of demand)"
    assert out["headers"]["reliability"] == "ENS in the dispatch model (MWh)"
    assert out["rows"][0]["level"] == "0.1"
    assert (
        out["rows"][0]["reliability"] == 0 and out["rows"][0]["reliability_ci"] is None
    )
    assert out["notices"] == [
        "the CO2 cap never bound",
        "the average over the plan's years",
        "ranked on the dispatch model's ENS",
        "Rare outages are not in the simulated ranges of #1, so their upper ends can be too low.",
    ]
    assert out["out_of_date"] == W.OUT_OF_DATE_TEXT


def test_the_energy_hub_front_is_read_only():
    out = W.describe_front(_record(source="eh_study", applicable=False), "eh_study", 3)
    assert out["source_words"] == "Energy Hub study" and out["applicable"] is False


def test_every_source_and_no_data_word_and_their_fallbacks():
    """The whole lookup maps, and a key outside them reads plainly."""
    assert W.SOURCE_WORDS == {"front": "Front study", "eh_study": "Energy Hub study"}
    assert set(W._NO_DATA) == {"front", "eh_study", None}
    for key, text in W._NO_DATA.items():
        assert W.no_data(key) == {"status": "no_data", "source": key, "message": text}
    assert W.no_data("other")["message"] == W._NO_DATA[None]
    assert W.describe_front(_record(), "other", 1)["source_words"] == "other"


@pytest.mark.parametrize(
    "value, text",
    [
        (250.5, "251"),
        (-250.5, "-251"),
        (1500, "1,500"),
        (22_520_000, "22,520,000"),
        (15.000000000000002, "15"),
        (0.12345, "0.123"),
        (99.95, "100"),
        (1e-5, "0.00001"),
        (1e-12, "0"),
        (12, "12"),
        (0.1, "0.1"),
    ],
)
def test_numbers_round_as_the_panels_intl_format_does(value, text):
    """As frontModel's `sig` is toLocaleString('en-GB'): half away from zero,
    grouped from 100 up, 3 significant digits below, no exponent."""
    assert W._sig(value) == text


def test_a_point_not_judged_never_reads_on_the_front():
    """F4: a solved point the engine did not judge, and a failed one."""
    rec = _record()
    rec["result"]["points"][0]["on_front"] = None
    rows = W.describe_front(rec, "front", 1)["rows"]
    assert rows[0]["ok"] and rows[0]["verdict"] == "not judged"
    assert rows[4]["verdict"] == "not judged"
    assert all(r["verdict"] != "on the front" for r in (rows[0], rows[4]))


@pytest.mark.parametrize("value", [None, float("nan"), "12"])
def test_a_size_that_cannot_be_read_says_not_read(value):
    """F4: never zero, never an empty cell, never a unit on no number."""
    rec = _record()
    rec["result"]["points"][1]["point"]["capacities"]["stores:h2_tank"] = value
    built = W.describe_front(rec, "front", 1)["rows"][1]["built"]
    assert built[2] == "h2_tank: not read"


def test_a_size_with_no_unit_is_bare():
    rec = _record()
    del rec["result"]["points"][1]["point"]["capacity_units"]["stores:h2_tank"]
    assert W.describe_front(rec, "front", 1)["rows"][1]["built"][2] == "h2_tank: 20"


@pytest.mark.parametrize(
    "status, detail, words",
    [
        (409, "expected network revision 3, it is 4", W.APPLY_REVISION),
        (
            409,
            "the network has changed since the front study started; rerun it",
            W.APPLY_EDITED,
        ),
        (409, "a study is running", W.APPLY_BUSY),
        (422, "front point 4 did not solve", W.APPLY_MISMATCH),
        (404, "no front study has been run in this session", ""),
    ],
)
def test_each_apply_refusal_is_the_panels(status, detail, words):
    assert W.apply_words(status, detail) == words


@pytest.mark.parametrize(
    "status, detail, words",
    [
        # Only a 409 is a revision, an edit or a busy refusal.
        (422, "expected network revision 3, it is 4", W.APPLY_MISMATCH),
        (500, "the network has changed since the front study started", ""),
        (409, f"{W.APPLY_ROW_CHANGED} (differs: cost)", ""),
        (409, "it is not the expected network revision", W.APPLY_BUSY),
    ],
)
def test_an_apply_refusal_is_worded_by_its_status_and_its_detail(status, detail, words):
    assert W.apply_words(status, detail) == words


def _bound(row):
    return {k: row[k] for k in W.BOUND_FIELDS}


def test_the_bound_row_compares_each_field_on_its_own():
    row = W.front_rows(_record())[2]
    assert row["ok"] and row["built"]
    assert W.bound_row_changed(row, _bound(row)) == []
    for k, other in [
        ("level", "99"),
        ("co2_cap", "none"),
        ("cost", row["cost"] * 1.01),
        ("currency", "USD"),
        ("built", row["built"][:-1]),
    ]:
        assert W.bound_row_changed(row, {**_bound(row), k: other}) == [k]


def test_the_cost_compares_to_a_part_in_a_million_and_never_to_a_missing_one():
    row = W.front_rows(_record())[2]
    near = {**_bound(row), "cost": row["cost"] * (1 + 1e-8)}
    assert W.bound_row_changed(row, near) == []
    assert W.bound_row_changed(row, {**_bound(row), "cost": None}) == ["cost"]
    assert W.bound_row_changed(row, {**_bound(row), "cost": "1.2"}) == ["cost"]
    assert W.bound_row_changed({**row, "cost": None}, _bound(row)) == ["cost"]
    assert W.bound_row_changed(row, {**_bound(row), "built": None}) == ["built"]
    assert (
        W.bound_row_changed({**row, "built": None}, {**_bound(row), "built": []}) == []
    )


def test_a_gone_or_unsolved_row_differs_on_every_field():
    rows = W.front_rows(_record())
    assert W.bound_row_changed(None, _bound(rows[2])) == list(W.BOUND_FIELDS)
    assert not rows[4]["ok"]
    assert W.bound_row_changed(rows[4], _bound(rows[2])) == list(W.BOUND_FIELDS)


@pytest.mark.parametrize(
    "status, words",
    [
        ("infeasible", W.FAIL_INFEASIBLE),
        ("error", W.FAIL_ERROR),
        ("timeout", W.FAIL_OTHER),
        (None, W.FAIL_OTHER),
    ],
)
def test_each_failure_reads_in_words(status, words):
    assert W._failure({"status": status}) == words


def test_the_reads_flags_follow_the_record():
    base = _record()
    d = W.describe_front(base, "front", 7)
    assert d["applicable"] is True and d["network_revision"] == 7
    assert "plan" not in d and d["aborted"] is False and d["degenerate"] is False
    assert (
        W.describe_front({**base, "applicable": False}, "front", 7)["applicable"]
        is False
    )
    assert W.describe_front(base, "eh_study", 7)["applicable"] is False
    plan = {"solves": 3}
    assert (
        W.describe_front({**base, "status": "running", "plan": plan}, "front", 7)[
            "plan"
        ]
        == plan
    )
    assert "plan" not in W.describe_front(
        {**base, "status": "done", "plan": plan}, "front", 7
    )
    assert "plan" not in W.describe_front(
        {**base, "status": "running", "plan": None}, "front", 7
    )


# --------------------------------------------------------------------------
# The catalogue: tiers and the campaign charge
# --------------------------------------------------------------------------


def test_the_tiers_card_the_run_the_stop_and_the_apply():
    from harness.catalogue import safety_tier_for

    assert safety_tier_for("get_multi_objective_front") == "read"
    assert safety_tier_for("run_multi_objective_front") == "execution"
    assert safety_tier_for("abort_multi_objective_front") == "destructive"
    assert safety_tier_for("apply_front_point") == "destructive"
    # GK B C3: the three effect tools are carded in every mode, never NOT_EDITS.
    from harness import confirm, edit_card

    for name in (
        "run_multi_objective_front",
        "abort_multi_objective_front",
        "apply_front_point",
    ):
        assert safety_tier_for(name) in confirm.DESTRUCTIVE_TIERS, name
        assert name not in edit_card.NOT_EDITS, name


@pytest.mark.parametrize(
    "levels, caps, solves",
    [([0.1, 0.2], None, 2), ([0.1, 0.2], [None, 1500.0], 4), ([0.1], [1500.0], 2)],
)
def test_the_campaign_charges_the_engines_solve_count(levels, caps, solves):
    from services.adequacy import campaign

    assert "front" in campaign.CHARGEABLE
    assert (
        campaign.estimate_solves(None, "front", levels=levels, co2_caps_t=caps)
        == solves
    )


def test_the_run_is_a_tracked_study_job():
    """wait_for_job follows the front like the other studies, points at its
    own reader and its own stop, and a lapsed hold knows it ran a solver."""
    from harness import activity_history, job_adapters as ja, job_holds

    assert ja.STUDY_TOOL_KEYS["run_multi_objective_front"] == "front"
    assert job_holds.JOB_KINDS["run_multi_objective_front"] == job_holds.INPROC_SOLVER
    assert "run_multi_objective_front" in activity_history._TOOLS["adequacy_study"]
    handle = ja.StudyJob(
        job_id="ad:x",
        family=ja.STUDY_FAMILY,
        study_key="front",
        tool_name="run_multi_objective_front",
        tool_use_id="t",
        owner_user_id=None,
        project_uuid=None,
        created_at=0.0,
    )
    assert ja._study_job_view(handle, {"status": "running"})["monitor"] == (
        "get_multi_objective_front"
    )


# --------------------------------------------------------------------------
# End to end through the dispatchers
# --------------------------------------------------------------------------


@pytest.fixture
def chat(client, install_network, session_ctx):
    """The client's network, a solver config, and the dispatchers bound to it."""
    from services.chat_dispatchers import multi_objective_front as D
    from services.pypsa_service import PyPSAService
    from tests.test_adequacy_front_http import _net

    install_network(_net())
    r = client.put(
        "/api/simulation/solver_config", json={"solver_name": "highs", "voll": 5000.0}
    )
    assert r.status_code == 200, r.text
    binding = PyPSAService.bind_request_context(session_ctx(client))
    try:
        yield D
    finally:
        PyPSAService.reset_request_context(binding)


def _wait(D, timeout: float = 240.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        out = D.get_multi_objective_front("front")
        if out["status"] != "running":
            return out
        time.sleep(0.05)
    raise AssertionError("the front never finished")


def test_nothing_run_is_no_data_naming_the_tool(chat):
    """F5: each route's 204 is a no_data naming the run that is missing."""
    out = chat.get_multi_objective_front()
    assert out == {"status": "no_data", "source": None, "message": W._NO_DATA[None]}
    assert "run_multi_objective_front" in out["message"]
    front = chat.get_multi_objective_front("front")
    assert (
        front["status"] == "no_data" and "run_multi_objective_front" in front["message"]
    )
    eh = chat.get_multi_objective_front("eh_study")
    assert eh["status"] == "no_data" and "Energy Hub study" in eh["message"]
    with pytest.raises(HTTPException) as e:
        chat.abort_multi_objective_front()
    assert e.value.status_code == 404


@pytest.mark.parametrize(
    "body, solves",
    [
        ({"levels": [100.0], "co2_caps_t": [None, 219_000.0]}, 2),
        ({"levels": [100.0], "co2_caps_t": [219_000.0]}, 2),
    ],
    ids=["with-uncapped-column", "capped-only"],
)
def test_the_campaign_charge_is_what_the_engine_runs(chat, body, solves):
    """F1: the charge equals the solves a run on the fixture counts."""
    from routers.results import get_front
    from services.adequacy import campaign

    campaign.start("front charge check", 20)
    try:
        started = chat.run_multi_objective_front(**body, lever="ens_cap", mc_draws=10)
        assert started["campaign"]["solves_charged"] == solves
        assert _wait(chat)["status"] == "done"
        assert get_front()["result"]["solves"] == solves
    finally:
        campaign.end(None)


def test_run_read_and_apply_one_design(chat, client, session_ctx):
    from tests.test_adequacy_front_http import _BODY

    started = chat.run_multi_objective_front(**_BODY)
    assert started["status"] == "running"
    out = _wait(chat)
    assert out["status"] == "done" and out["source"] == "front", out
    ok = [r for r in out["rows"] if r["ok"]]
    assert ok and all(r["built"] for r in ok)
    rev = out["network_revision"]
    row = ok[0]

    def bound(r=row, **o):
        args = {
            "source": "front",
            "index": r["index"],
            "expected_revision": rev,
            "level": r["level"],
            "co2_cap": r["co2_cap"],
            "currency": r["currency"],
            "cost": r["cost"],
            "built": r["built"],
        }
        return {**args, **o}

    gens_before = session_ctx(client).network.generators.p_nom_extendable.copy()
    # F2: the Energy Hub source, a row that differs from the card, a moved revision.
    for args, status, words in (
        (bound(source="eh_study"), 422, W.APPLY_NOT_FRONT),
        (bound(cost=row["cost"] * 1.01), 409, W.APPLY_ROW_CHANGED),
        (bound(built=row["built"][:-1]), 409, W.APPLY_ROW_CHANGED),
        (bound(level="999"), 409, W.APPLY_ROW_CHANGED),
        (bound(index=len(out["rows"])), 409, W.APPLY_ROW_CHANGED),
        (bound(expected_revision=rev + 1), 409, W.APPLY_REVISION),
    ):
        with pytest.raises(HTTPException) as e:
            chat.apply_front_point(**args)
        assert e.value.status_code == status and e.value.detail.startswith(words), args
    assert session_ctx(client).network.generators.p_nom_extendable.equals(gens_before)
    assert chat.get_multi_objective_front()["network_revision"] == rev

    done = chat.apply_front_point(**bound())
    assert done["label"] == row["label"] and done["network_revision"] == rev + 1
    g = session_ctx(client).network.generators
    # What the design builds is fixed; what it leaves out is inactive, and the
    # answer names it.
    assert done["left_out"] == ["clean"]
    assert g.p_nom_extendable.to_dict() == {"gas": False, "clean": True}
    assert g.active.to_dict() == {"gas": True, "clean": False}

    # F3: the apply is an edit after the study. The read says the panel's
    # out-of-date text and a second apply is refused by the route's own
    # edited-since check, even at the current revision and the same row.
    after = chat.get_multi_objective_front()
    assert after["applied"]["label"] == row["label"]
    assert [r["chosen"] for r in after["rows"]].count(True) == 1
    assert after["out_of_date"] == W.OUT_OF_DATE_TEXT
    with pytest.raises(HTTPException) as e:
        chat.apply_front_point(**bound(expected_revision=after["network_revision"]))
    assert e.value.status_code == 409
    assert re.match(re.escape(W.APPLY_EDITED), e.value.detail)


# --------------------------------------------------------------------------
# GK B C2: the apply settles a kept run (provenance-graph 15)
# --------------------------------------------------------------------------


def test_the_apply_from_a_marked_run_clears_the_marker(client, solved):  # noqa: F811
    """The route is under /api/results/, so `tool_edits_network` does not list
    the apply and the PG15 seam leaves it alone; the route settles the run
    itself (`clear_dispatch` drops the kept-edit marker with the outputs), as
    it does over HTTP. Pinned here from a run an earlier value edit kept."""
    from services.dispatch_status import edit_kept
    from services.pypsa_service import PyPSAService
    from tests.test_pg15_chat_writers_settle_the_run import _chat
    from tests.test_project_flow import _flow, _kinds

    from harness import catalogue, loop

    assert not catalogue.tool_edits_network("apply_front_point")
    assert not loop._settles_dispatch("apply_front_point")
    project = solved("front_marked")
    _chat("update_solver_config", {"partial": {"voll": 5000.0}})
    _chat(
        "update_component",
        {"component_class": "Load", "name": "l", "attrs": {"p_set": 35.0}},
    )
    # Something for the front to size (capital_cost is derived, so not via chat).
    g = PyPSAService.get_network().generators
    g.loc["g", ["p_nom_extendable", "capital_cost", "p_nom_max"]] = [
        True,
        1000.0,
        500.0,
    ]
    _chat(
        "run_multi_objective_front",
        {"levels": [100.0], "lever": "ens_cap", "mc_draws": 10},
    )
    deadline = time.time() + 240
    while (out := _chat("get_multi_objective_front", {}))["status"] == "running":
        assert time.time() < deadline
        time.sleep(0.05)
    assert out["status"] == "done", out
    row = next(r for r in out["rows"] if r["ok"])
    assert edit_kept(PyPSAService.get_network())
    result = _chat(
        "apply_front_point",
        {
            "source": "front",
            "index": row["index"],
            "expected_revision": out["network_revision"],
            "level": row["level"],
            "co2_cap": row["co2_cap"],
            "cost": row["cost"],
            "currency": row["currency"],
            "built": row["built"],
        },
    )
    # EFFECTS declares no read-back for the apply (as for the study tools), so
    # the outcome says so; it never reads as failed.
    assert result["_outcome"]["outcome"] == "unverified", result
    assert result["_outcome"]["reason"] == "no_read_back"
    assert result["label"] == row["label"]
    assert not edit_kept(PyPSAService.get_network())
    assert _kinds(_flow(client, project))["optimisation"] == "not_run"


def test_a_run_that_replaces_the_record_after_the_read_is_refused_by_the_route(
    chat, client, session_ctx, monkeypatch
):
    """GK B C1: the dispatcher's re-read and the apply are two calls. A front
    run that finishes between them replaces the record at the same network
    revision; the route compares the row again under its lock and refuses,
    writing nothing. The dispatcher here still sees the old record."""
    import copy

    from routers import results as R
    from tests.test_adequacy_front_http import _BODY

    chat.run_multi_objective_front(**_BODY)
    out = _wait(chat)
    row = next(r for r in out["rows"] if r["ok"])
    seen = copy.deepcopy(R.get_front())
    monkeypatch.setattr(R, "get_front", lambda: seen)
    # The "new run": same revision, another design at the same index.
    live = session_ctx(client).solver_state["front"]
    live["result"]["points"][row["index"]]["point"]["total_eur_per_yr"] *= 1.5
    before = (
        session_ctx(client).network.generators[["p_nom", "p_nom_extendable"]].copy()
    )

    with pytest.raises(HTTPException) as e:
        chat.apply_front_point(
            source="front",
            index=row["index"],
            expected_revision=out["network_revision"],
            level=row["level"],
            co2_cap=row["co2_cap"],
            cost=row["cost"],
            currency=row["currency"],
            built=row["built"],
        )
    assert e.value.status_code == 409
    assert e.value.detail.startswith(W.APPLY_ROW_CHANGED) and "cost" in e.value.detail
    assert (
        session_ctx(client)
        .network.generators[["p_nom", "p_nom_extendable"]]
        .equals(before)
    )
    assert "applied" not in live


# --------------------------------------------------------------------------
# GK B C4: a viewer's role and a harness run's hold refuse the effect tools
# --------------------------------------------------------------------------

_EFFECT_TOOLS = (
    "run_multi_objective_front",
    "abort_multi_objective_front",
    "apply_front_point",
)


def test_a_viewer_is_offered_only_the_read():
    """The shared role gate admits by tier: a viewer gets the read alone,
    an editor every tool."""
    from harness import restrictions
    from harness.catalogue import safety_tier_for
    from services import project_acl

    viewer = {"project_role": project_acl.VIEW}
    editor = {"project_role": project_acl.EDIT}
    assert restrictions.role_admits(
        viewer, safety_tier_for("get_multi_objective_front")
    )
    for name in _EFFECT_TOOLS:
        assert not restrictions.role_admits(viewer, safety_tier_for(name)), name
        assert restrictions.role_admits(editor, safety_tier_for(name)), name


def test_a_harness_hold_refuses_the_run_and_the_apply_through_dispatch(
    chat, client, session_ctx, monkeypatch
):
    """The run and the apply are in the shared lock gate, which refuses while a
    harness run holds the project; the stop is exempt, as every study abort
    (main.py), so a held run can still be stopped. Proven by the same calls
    passing once the hold is gone."""
    from services import chat_tools, harness_locks
    from tests.test_adequacy_front_http import _BODY
    from tests.test_pg15_chat_writers_settle_the_run import _chat

    gated = chat_tools._lock_gated_tool_names()
    assert {"run_multi_objective_front", "apply_front_point"} <= gated
    assert "abort_multi_objective_front" not in gated

    def refused(name, args):
        from harness import loop
        from services import chat_service

        session = chat_service.ChatSession()
        for event, data in loop._dispatch_real_tool_call(
            session, {"id": "tu-h", "name": name, "input": args}, []
        ):
            if event == "tool_pending_confirmation":
                session.record_decision(data["confirmation_token"], "approve")
            if event == "tool_error":
                return data
        return None

    monkeypatch.setattr(harness_locks, "refuses_active", lambda: True)
    err = refused("run_multi_objective_front", _BODY)
    assert err is not None and "A harness run is editing this project" in str(err)
    assert chat.get_multi_objective_front("front")["status"] == "no_data"

    monkeypatch.setattr(harness_locks, "refuses_active", lambda: False)
    _chat("run_multi_objective_front", _BODY)
    out = _wait(chat)
    row = next(r for r in out["rows"] if r["ok"])
    args = {
        "source": "front",
        "index": row["index"],
        "expected_revision": out["network_revision"],
        "level": row["level"],
        "co2_cap": row["co2_cap"],
        "cost": row["cost"],
        "currency": row["currency"],
        "built": row["built"],
    }
    before = (
        session_ctx(client).network.generators[["p_nom", "p_nom_extendable"]].copy()
    )

    monkeypatch.setattr(harness_locks, "refuses_active", lambda: True)
    err = refused("apply_front_point", args)
    assert err is not None and "A harness run is editing this project" in str(err)
    assert (
        session_ctx(client)
        .network.generators[["p_nom", "p_nom_extendable"]]
        .equals(before)
    )

    monkeypatch.setattr(harness_locks, "refuses_active", lambda: False)
    assert _chat("apply_front_point", args)["label"] == row["label"]


def test_an_aborted_front_keeps_its_charge_like_its_peers(chat):
    """GK B C5: check, start, then record; never a refund (campaign.py's rule
    for every CHARGEABLE study). A front stopped at once still holds its
    charge, counted."""
    from services.adequacy import campaign

    campaign.start("front abort charge", 20)
    try:
        started = chat.run_multi_objective_front(
            levels=[50.0, 100.0],
            co2_caps_t=[None, 219_000.0],
            lever="ens_cap",
            mc_draws=10,
        )
        chat.abort_multi_objective_front()
        assert _wait(chat)["status"] in ("aborted", "done")
        assert started["campaign"]["solves_charged"] == 4
        assert campaign.status()["spent_solves"] == 4
    finally:
        campaign.end(None)
