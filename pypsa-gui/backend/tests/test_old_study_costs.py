"""A project saved before the study cost was corrected (.scratch/study-cost-lcoe).

Its wrong figures are withheld with "run the study again" wherever they are read; the ones
the old formula got right stay, and a record of this version is never touched.
"""

from __future__ import annotations

import copy
import pickle

import pytest

from services.adequacy import old_study_costs as O
from services.adequacy import solve_basis as SB

WHY = SB.REASON_TEXT[SB.OLD_BASIS]
STAGED, FLAT = ("2027", "2030"), ("ALL",)


def _target(periods, ens: float) -> dict:
    return {
        "system": {
            "cap_mwh": 100.0,
            "achieved_ens_mwh": ens,
            "by_period": [{"period": p} for p in periods],
        }
    }


def _section(payload, status="ok") -> dict:
    return {"status": status, "payload": payload, "note": None}


def _option(ens, **kw) -> dict:
    return {
        "status": "ok",
        "cost_at_target_eur": 900.0,
        "achieved_ens_mwh": ens,
        "meets_target": True,
        **kw,
    }


def _report(periods=STAGED, basis=None, ens=5.0, others=None, tea=None) -> dict:
    """``others``: the shed per carrier of a site with a product or heat; None = electricity only."""
    basis = basis or ("npv_multi_period" if periods == STAGED else "single_period")
    # 100 MWh of ENS allowed at 10 ‱: 100,000 MWh of demand.
    block = {"lcoe_eur_per_mwh": 1e6 / (1e5 - ens), "notes": "old", **(tea or {})}
    multi = (
        _section(None, "skipped")
        if others is None
        else _section({"ens_by_carrier_mwh": others})
    )
    sections = {
        "target": _section(_target(periods, ens)),
        "cost": _section({"total_system_cost_eur": 1e6, "reason": None}),
        "tea": _section(dict(block)),
        "multi_energy": multi,
    }
    return {
        "archetype": "weak_flexible",
        "pack_hash": "p",
        "assumptions_hash": "a",
        "period_basis": basis,
        "ens_cap_permyriad": 10.0,
        "cost_at_target_eur": 1e6,
        "tea": block,
        "sections": sections,
        "completeness": {k: v["status"] for k, v in sections.items()},
    }


def _withheld(report: dict) -> dict:
    state = {"eh_reference_design_report": report}
    O.withhold(state)
    return state["eh_reference_design_report"]


# ── through the file: every stored copy, on every reader ─────────────────


@pytest.fixture
def saved(client, api_project, project_storage_dir, session_state):
    """A project saved with a staged study that shed load, in every stored copy.
    ``reopen(old)`` reads it back, as saved before the corrections when ``old``."""
    api_project("p")
    state = session_state(client)
    report = _report()
    report["sections"]["levers"] = _section({"options": [_option(5.0), _option(4.0)]})
    state["eh_study"] = {"status": "done", "report": copy.deepcopy(report)}
    state["eh_reference_design_report"] = report
    state["eh_redundancy_comparison"] = {"options": [_option(5.0)]}
    state["eh_lever_comparison"] = {"options": [_option(5.0)], "base_cost_eur": 1e6}
    state["eh_dtc_planning"] = {"contingencies": [_option(5.0)]}
    state["eh_front"] = {
        "points": [
            {"status": "ok", "point": {"total_eur_per_yr": 7.0, "lp_ens_mwh": 0.0}}
        ]
    }
    state["adequacy_report"] = _adequacy()
    r = client.post("/api/projects/p", params={"force": True, "rebind": True})
    assert r.status_code == 200, r.text
    path = project_storage_dir("p") / "results_state.pkl"

    def reopen(old: bool) -> None:
        raw = pickle.loads(path.read_bytes())
        assert raw[O.BASIS_KEY] == O.BASIS
        if not old:
            for r in (
                raw["data"]["eh_reference_design_report"],
                raw["data"]["eh_study_record"]["report"],
            ):
                r["tea"]["electricity_only"] = True
        else:
            del raw[O.BASIS_KEY]
        path.write_bytes(pickle.dumps(raw))
        for key in O._KEYS:
            session_state(client)[key] = None
        session_state(client)["eh_study"] = None
        assert client.get("/api/projects/p").status_code == 200

    return reopen


def _read(client) -> dict:
    def get(url):
        r = client.get(f"/api/results/{url}")
        assert r.status_code == 200, (url, r.text)
        return r.json()

    report, study = get("eh_reference_design"), get("eh_study")["report"]
    compare = client.get("/api/projects/p/compare-state").json()["eh_study"]
    return {
        "report": report["cost_at_target_eur"],
        "report per MWh": report["tea"]["lcoe_eur_per_mwh"],
        "report levers": report["sections"]["levers"]["payload"]["options"][0][
            "cost_at_target_eur"
        ],
        "study": study["cost_at_target_eur"],
        "study per MWh": study["tea"]["lcoe_eur_per_mwh"],
        "compare": compare["cost_at_target_eur"],
        "redundancy": get("eh_redundancy")["options"][0]["cost_at_target_eur"],
        "levers": get("eh_levers")["options"][0]["cost_at_target_eur"],
        "lever base": get("eh_levers")["base_cost_eur"],
        "planning": get("eh_dtc_planning")["contingencies"][0]["cost_at_target_eur"],
        "front": get("eh_front")["result"]["points"][0]["point"]["total_eur_per_yr"],
        "adequacy": get("adequacy")["cost"]["total_system_cost_eur"],
    }


def test_an_old_project_shows_no_wrong_figure_on_any_route(client, saved):
    saved(old=True)
    assert {k: v for k, v in _read(client).items() if v is not None} == {}
    compare = client.get("/api/projects/p/compare-state").json()["eh_study"]
    assert compare["cost_reason"] == WHY and WHY.endswith(
        "Run the study again to get it"
    )
    from services.adequacy.eh_report import OLD_COST_PER_MWH_NOTE

    report = client.get("/api/results/eh_reference_design").json()
    assert report["tea"]["lcoe_note"] == OLD_COST_PER_MWH_NOTE


def test_a_project_of_this_version_keeps_every_figure(client, saved):
    saved(old=False)
    assert [k for k, v in _read(client).items() if v is None] == []


def test_a_file_from_before_versioning_is_old_too():
    from routers.projects import _unwrap_results_state

    got = _unwrap_results_state({"eh_reference_design_report": _report()})
    assert got["eh_reference_design_report"]["cost_at_target_eur"] is None


def test_an_unreadable_old_record_is_dropped_and_the_rest_still_loads():
    state = {
        "eh_reference_design_report": {"sections": 3},
        "adequacy_report": _adequacy(),
        "lopf_results": {"a": 1},
    }
    O.withhold(state)
    assert state == {
        "eh_reference_design_report": None,
        "adequacy_report": None,
        "lopf_results": {"a": 1},
    }


def test_every_kind_of_study_record_is_dropped_when_one_cannot_be_read():
    kinds = (
        "adequacy_report",
        "eh_reference_design_report",
        "eh_study_record",
        "eh_redundancy_comparison",
        "eh_lever_comparison",
        "eh_dtc_planning",
        "eh_front",
    )
    state = dict.fromkeys(kinds, {"cost_at_target_eur": 1.0})
    state["eh_reference_design_report"] = {"sections": 3}
    O.withhold(state)
    assert state == dict.fromkeys(kinds)


# ── the study cost ───────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("kw", "stands"),
    [
        ({}, False),
        ({"ens": 0.0}, True),
        ({"ens": None, "tea": {"lcoe_eur_per_mwh": None}}, False),  # not recorded
        ({"ens": 0.0, "others": {}}, True),
        ({"ens": 0.0, "others": {"hydrogen": 0.0}}, True),
        ({"ens": 0.0, "others": {"hydrogen": 3.0}}, False),  # h2 09: a product shed
        ({"periods": FLAT}, True),
        # Investment periods solved with multi-investment off read "single_period".
        ({"basis": "single_period"}, False),
    ],
)
def test_the_study_cost_stands_only_where_nothing_was_shed_or_one_period(kw, stands):
    if kw.get("ens", 0) is None:
        report = _report(ens=0.0)
        report["sections"]["target"]["payload"]["system"]["achieved_ens_mwh"] = None
        report = _withheld(report)
    else:
        report = _withheld(_report(**kw))
    cost = report["sections"]["cost"]
    if stands:
        assert (
            report["cost_at_target_eur"]
            == 1e6
            == cost["payload"]["total_system_cost_eur"]
        )
        assert cost["status"] == report["completeness"]["cost"] == "ok"
        return
    assert report["cost_at_target_eur"] is None
    assert cost == {
        "status": "not_established",
        "payload": {"total_system_cost_eur": None, "reason": SB.OLD_BASIS},
        "note": f"Study cost not established: {WHY}",
    }
    assert report["completeness"]["cost"] == "not_established"


def test_a_product_shed_that_was_not_recorded_is_not_none():
    report = _report(ens=0.0, others={})
    report["sections"]["multi_energy"]["payload"]["ens_by_carrier_mwh"] = None
    assert _withheld(report)["cost_at_target_eur"] is None


def _adequacy(periods=STAGED, shed=5.0, partial=False) -> dict:
    return {
        "target": _target(periods, shed or 0.0),
        "energy": {"involuntary_mwh": shed},
        "reserve_margin": {"partial_periods": partial},
        "cost": {
            "total_system_cost_eur": 1e6,
            "total_system_cost_reason": None,
            "period_basis": "single_period" if periods == FLAT else "npv_multi_period",
        },
    }


@pytest.mark.parametrize(
    ("kw", "reason"),
    [
        ({}, SB.OLD_BASIS),
        ({"shed": None}, SB.OLD_BASIS),
        ({"shed": 0.0}, None),
        ({"periods": FLAT}, None),
        ({"shed": 0.0, "partial": True}, SB.MYOPIC),  # the last period's cost only
    ],
)
def test_the_adequacy_reports_cost(kw, reason):
    from models.adequacy import CostBlock

    state = {"adequacy_report": _adequacy(**kw)}
    O.withhold(state)
    cost = state["adequacy_report"]["cost"]
    assert cost["total_system_cost_reason"] == reason
    assert cost["total_system_cost_eur"] == (1e6 if reason is None else None)
    CostBlock.model_validate(cost)


def test_a_missing_cost_keeps_the_reason_it_was_saved_with():
    adequacy = _adequacy()
    adequacy["cost"].update(
        total_system_cost_eur=None, total_system_cost_reason=SB.MYOPIC
    )
    report = _report()
    report["cost_at_target_eur"] = None
    report["sections"]["cost"].update(status="not_established", note="solved in parts")
    state = {"adequacy_report": adequacy, "eh_reference_design_report": report}
    O.withhold(state)
    assert state["adequacy_report"]["cost"]["total_system_cost_reason"] == SB.MYOPIC
    after = state["eh_reference_design_report"]["sections"]["cost"]
    assert after["note"] == "solved in parts"


def test_an_old_cost_goes_also_where_the_target_has_no_periods():
    report = _report()
    report["sections"]["target"]["payload"] = None
    assert _withheld(report)["cost_at_target_eur"] is None  # its shed is not known


# ── a study from after the shed was taken off as charged (E1-28) ─────────


def _tables(report: dict) -> dict:
    report["sections"]["sizing"] = _section(
        {"product_slacks": [{"name": "b", "energy": 9.0}]}
    )
    state = {
        "eh_reference_design_report": report,
        "eh_lever_comparison": {"options": [_option(5.0)]},
        "eh_front": _front(),
    }
    O.withhold(state)
    return state


def test_a_corrected_study_keeps_its_costs_and_loses_what_was_still_wrong():
    state = _tables(_report(tea={"electricity_only": True}))
    report = state["eh_reference_design_report"]
    assert report["cost_at_target_eur"] == 1e6
    assert report["sections"]["cost"]["status"] == "ok"
    assert state["eh_lever_comparison"]["options"][0]["cost_at_target_eur"] == 900.0
    assert (
        report["sections"]["sizing"]["payload"]["product_slacks"][0]["energy"] is None
    )
    assert state["eh_front"]["points"][0]["point"]["total_eur_per_yr"] is None


@pytest.mark.parametrize("periods", [STAGED, FLAT])
def test_a_corrected_study_solved_in_parts_loses_its_costs(periods):
    """Its cost covers the last window only, also where nothing was unserved."""
    from services.adequacy.eh_report import WINDOWED_SOLVE_NOTE

    tea = {
        "electricity_only": True,
        "lcoe_eur_per_mwh": None,
        "lcoe_note": WINDOWED_SOLVE_NOTE,
    }
    state = _tables(_report(periods=periods, ens=0.0, tea=tea))
    report = state["eh_reference_design_report"]
    assert report["cost_at_target_eur"] is None
    assert report["sections"]["cost"]["payload"]["reason"] == SB.OLD_BASIS
    assert state["eh_lever_comparison"]["options"][0]["cost_at_target_eur"] is None
    energy = report["sections"]["sizing"]["payload"]["product_slacks"][0]["energy"]
    assert energy == (None if periods == STAGED else 9.0)


def test_an_adequacy_report_whose_capture_holds_the_charged_shed_keeps_its_cost():
    state = {
        "adequacy_report": _adequacy(),
        "last_lost_load": {"lost_load_objective_eur": 1.0},
    }
    O.withhold(state)
    assert state["adequacy_report"]["cost"]["total_system_cost_eur"] == 1e6


# ── the other costs per unit are `mark_legacy_report`'s ──────────────────


def test_a_report_without_a_cost_block_still_opens():
    report = _report()
    report["tea"] = None
    report["sections"]["levers"] = _section(None, "skipped")
    after = _withheld(report)
    assert after["pack_hash"] == "p" and after["tea"] is None
    assert after["sections"]["levers"] == _section(None, "skipped")


def test_a_report_that_never_had_a_cost_per_mwh_keeps_its_own_reason():
    report = _report(tea={"lcoe_eur_per_mwh": None, "notes": "no study cost"})
    report["sections"]["tea"].update(status="skipped", note="no study cost")
    report["completeness"]["tea"] = "skipped"
    before = copy.deepcopy(report)
    after = _withheld(report)
    assert after["tea"] == before["tea"]
    assert after["sections"]["tea"] == before["sections"]["tea"]
    assert after["completeness"]["tea"] == "skipped"


# ── the compared options, the curve and the front ────────────────────────


@pytest.mark.parametrize(
    ("report", "left"),
    [
        (_report(), [None, 900.0]),  # the second option shed nothing
        (
            _report(others={"hydrogen": 0.0}),
            [None, None],
        ),  # a row hides a product's shed
        (_report(periods=FLAT), [900.0, 900.0]),
        (None, [None, None]),  # no report says what the plan was
    ],
)
@pytest.mark.parametrize(
    ("key", "rows"),
    [
        ("eh_redundancy_comparison", "options"),
        ("eh_lever_comparison", "options"),
        ("eh_dtc_planning", "contingencies"),
    ],
)
def test_the_compared_options(key, rows, report, left):
    state = {
        key: {rows: [_option(5.0), _option(0.0)]},
        "eh_study_record": None
        if report is None
        else {"report": copy.deepcopy(report)},
    }
    O.withhold(state)
    got = state[key][rows]
    assert [o["cost_at_target_eur"] for o in got] == left
    assert [o.get("cost_reason") for o in got] == [
        WHY if c is None else None for c in left
    ]


def test_the_reports_own_tables_and_what_was_read_off_them():
    report = _report()
    levers = {
        "options": [_option(5.0), _option(4.0, cost_at_target_eur=800.0)],
        "distinct_costs": 2,
        "base_cost_eur": 1e6,
    }
    planning = {"contingencies": [_option(5.0)]}
    report["sections"].update(
        levers=_section(levers),
        redundancy=_section(
            {"options": [_option(5.0)], "selection": {"selected_id": "a"}}
        ),
        dtc=_section({"mode": "stress+planning", "stress": {}, "planning": planning}),
    )
    report["completeness"]["levers"] = "ok"
    sections = _withheld(report)["sections"]
    assert levers["base_cost_eur"] is None and levers["distinct_costs"] == 0
    assert sections["levers"]["status"] == "not_established"
    assert sections["levers"]["note"] == f"Cost not established: {WHY}"
    assert report["completeness"]["levers"] == "not_established"
    red = sections["redundancy"]["payload"]
    assert red["selection"] is None and WHY in red["selection_error"]
    assert planning["contingencies"][0]["cost_at_target_eur"] is None
    report["sections"]["dtc"] = _section(
        {"mode": "planning", "contingencies": [_option(5.0)]}
    )
    only = _withheld(report)["sections"]["dtc"]["payload"]["contingencies"]
    assert only[0]["cost_at_target_eur"] is None


def test_the_pick_holds_when_only_an_option_that_misses_the_target_lost_its_cost():
    good = _option(0.0, scenario_id="good")
    bad = _option(50.0, scenario_id="bad", meets_target=False)
    table = {
        "options": [bad, good],
        "selection": {"selected_id": "good", "losers": [dict(bad)]},
    }
    O.withhold(
        {
            "eh_redundancy_comparison": table,
            "eh_reference_design_report": _report(),
        }
    )
    assert table["selection"]["selected_id"] == "good"
    assert table["selection"]["losers"][0]["cost_at_target_eur"] is None


def test_a_table_without_a_pick_gets_no_reason_for_a_lost_one():
    table = {"options": [_option(50.0)], "selection": None}
    O.withhold(
        {"eh_redundancy_comparison": table, "eh_reference_design_report": _report()}
    )
    assert table["options"][0]["cost_at_target_eur"] is None
    assert table["selection"] is None and "selection_error" not in table


def _curve(*ens) -> dict:
    return {
        "points": [
            {
                "status": "ok",
                "point": {"total_system_cost_eur": 1.0, "achieved_ens_mwh": e},
            }
            for e in ens
        ],
        "knee_index": 1,
        "knee_status": "ok",
        "n_ok": len(ens),
    }


def test_the_curve_loses_its_shed_points_and_its_knee():
    report = _report()
    report["sections"]["frontier"] = _section(_curve(9.0, 0.0, 0.0))
    section = _withheld(report)["sections"]["frontier"]
    curve = section["payload"]
    assert [p["status"] for p in curve["points"]] == [
        "cost_not_established",
        "ok",
        "ok",
    ]
    first = curve["points"][0]
    assert first["point"]["total_system_cost_eur"] is None
    assert (first["reason"], first["cost_reason"]) == (SB.OLD_BASIS, WHY)
    assert (curve["knee_index"], curve["knee_status"]) == (None, "not_established")
    assert curve["knee_note"] == WHY and curve["n_ok"] == 2
    assert section["status"] == "ok"

    report["sections"]["frontier"] = _section(_curve(9.0, 5.0, 0.0))
    section = _withheld(report)["sections"]["frontier"]
    assert section["status"] == "not_established"
    assert section["note"] == f"Cost not established: {WHY}"

    report["sections"]["frontier"] = _section(_curve(0.0, 0.0))
    assert _withheld(report)["sections"]["frontier"]["payload"]["knee_index"] == 1


def test_a_point_or_option_without_a_cost_keeps_its_own_status():
    report = _report()
    curve = _curve(9.0, 0.0, 0.0)
    failed = [
        {"status": "infeasible", "point": None},
        {"status": "cost_not_established", "point": {"total_system_cost_eur": None}},
    ]
    curve["points"] += copy.deepcopy(failed)
    report["sections"]["frontier"] = _section(curve)
    lost = _option(50.0, cost_at_target_eur=None, cost_reason="own reason")
    report["sections"]["levers"] = _section({"options": [lost, _option(50.0)]})
    sections = _withheld(report)["sections"]
    assert sections["frontier"]["payload"]["points"][3:] == failed
    options = sections["levers"]["payload"]["options"]
    assert [o["cost_reason"] for o in options] == ["own reason", WHY]


def test_the_curve_of_a_site_with_a_product_loses_every_cost():
    # A point records electrical shed only.
    report = _report(others={"hydrogen": 0.0})
    report["sections"]["frontier"] = _section(_curve(0.0, 0.0))
    points = _withheld(report)["sections"]["frontier"]["payload"]["points"]
    assert [p["point"]["total_system_cost_eur"] for p in points] == [None, None]


def test_blocks_saved_as_null_do_not_cost_the_rest_of_the_record():
    report = {**_report(), "sections": None, "completeness": None}
    adequacy = {
        **_adequacy(),
        "target": None,
        "reserve_margin": None,
        "energy": None,
    }
    front = {"points": None}
    state = {
        "eh_reference_design_report": report,
        "adequacy_report": adequacy,
        "eh_front": front,
    }
    O.withhold(state)
    assert state["eh_reference_design_report"]["cost_at_target_eur"] is None
    assert state["adequacy_report"]["cost"]["total_system_cost_reason"] == SB.OLD_BASIS
    assert state["eh_front"] == {"points": None}

    partial = {**_report(), "completeness": None}
    after = _withheld(partial)
    assert after["sections"]["cost"]["status"] == "not_established"


def _front() -> dict:
    point = {
        "capex_eur_per_yr": 4.0,
        "opex_eur_per_yr": 3.0,
        "total_eur_per_yr": 7.0,
        "co2_shadow_eur_per_t": 800.0,
        "co2_t_per_yr": 5.0,
        "lp_ens_mwh": 0.0,
    }
    failed = {"status": "infeasible", "point": None}
    return {"points": [{"status": "ok", "on_front": True, "point": point}, failed]}


def test_the_battery_wear_goes_with_the_cost_it_is_a_part_of():
    report, adequacy, front = _report(), _adequacy(), _front()
    for holder in (report, report["sections"]["cost"]["payload"], adequacy["cost"]):
        holder["battery_wear_eur"] = 2e5
    front["points"][0]["point"]["battery_wear_eur_per_yr"] = 1.0
    state = {
        "eh_reference_design_report": report,
        "adequacy_report": adequacy,
        "eh_front": front,
    }
    O.withhold(state)
    assert "battery_wear" not in repr(state)
    kept = _report(ens=0.0)  # nothing shed: the cost stands, and its wear
    kept["battery_wear_eur"] = 2e5
    assert _withheld(kept)["battery_wear_eur"] == 2e5


@pytest.mark.parametrize("staged", [True, False])
def test_the_front_loses_its_yearly_cost_and_co2_price_on_a_staged_plan(staged):
    state = {
        "eh_front": _front(),
        # Shed or not: the front divided by the wrong years.
        "eh_reference_design_report": _report(STAGED if staged else FLAT, ens=0.0),
    }
    O.withhold(state)
    row = state["eh_front"]["points"][0]
    if not staged:
        assert row == _front()["points"][0]
        return
    assert row["point"] == {
        "capex_eur_per_yr": None,
        "opex_eur_per_yr": None,
        "total_eur_per_yr": None,
        "co2_shadow_eur_per_t": None,
        "co2_t_per_yr": 5.0,
        "lp_ens_mwh": 0.0,
        "cost_reason": WHY,
    }
    assert row["on_front"] is None  # judged on the yearly cost


def test_bought_in_energy_says_to_run_again_in_the_report():
    from services.reports.evidence import _slack_rows

    def slacks():
        return [
            {
                "process_role": "buy_in",
                "carrier": "NH3",
                "p_nom": 30.0,
                "energy": 58_067.0,
            },
            {
                "process_role": "shortfall",
                "carrier": "NH3",
                "p_nom": 9.0,
                "energy": 0.0,
            },
        ]

    report = _report(ens=0.0, others={})
    report["sections"]["sizing"] = _section({"product_slacks": slacks()})
    ((label, cell),) = _slack_rows(_withheld(report)["sections"]["sizing"]["payload"])
    assert label == "Bought in, NH3 (not counted)"
    assert cell.endswith(f" · Energy not established: {WHY}") and "58" not in cell

    flat = _report(periods=FLAT, others={})
    flat["sections"]["sizing"] = _section({"product_slacks": slacks()})
    assert (
        _withheld(flat)["sections"]["sizing"]["payload"]["product_slacks"] == slacks()
    )
