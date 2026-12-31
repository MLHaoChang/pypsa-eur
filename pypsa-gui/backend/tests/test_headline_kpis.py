"""The headline figures at the top of Results (ui-modern 03 S1)."""
# ruff: noqa: F811 -- imported shared fixtures.

import math
from types import SimpleNamespace

import pandas as pd
import pytest
from fastapi import HTTPException

from routers import results as results_router
from services.results import headline_kpis as hk
from tests.test_investment_assurance import lcoe_hand, project, store  # noqa: F401
from tests.test_result_profiles_assurance import solve, windy  # noqa: F401
from tests.test_workflow_tools import baseline  # noqa: F401

URL = "/api/results/headline_kpis"
GATE = "PYPSA_GUI_ANSWER_ASSURANCE_PROFILES"
MODE = "PYPSA_GUI_ANSWER_ASSURANCE_MODE"


@pytest.fixture(autouse=True)
def checked_profiles_on(monkeypatch):
    """The three checked profiles are opt-in; the tests below turn them on."""
    monkeypatch.setenv(MODE, "strict")
    monkeypatch.setenv(GATE, ",".join(profile for profile, _ in hk.CHECKED.values()))


def cards(client):
    response = client.get(URL)
    assert response.status_code == 200, response.text
    body = response.json()
    return (
        body["kind"],
        {c["id"]: c for c in body["cards"]},
        [c["id"] for c in body["cards"]],
    )


def as_template(monkeypatch, template_id):
    monkeypatch.setattr(
        results_router, "_workbook_template", lambda: {"id": template_id}
    )


def test_nothing_solved_answers_204(baseline, client):
    assert client.get(URL).status_code == 204


def test_a_plain_network_reads_cost_and_the_checked_curtailed_share(windy, client):
    solve(windy)
    kind, by_id, order = cards(client)
    assert (kind, tuple(order)) == ("network", hk.ORDER["network"])
    cost = client.get("/api/results/cost_breakdown").json()
    # The strip and the Capacity expansion tab read one payload.
    assert by_id["system_cost"]["value"] == pytest.approx(cost["total"])
    # Opex is over the modelled snapshots (two hours here), so no "/yr"; the
    # annualised new-build cost of a single-period run is a year's.
    assert by_id["system_cost"]["unit"] == "currency"
    assert by_id["new_build_capital"]["unit"] == "currency/yr"
    assert by_id["new_build_capital"]["value"] == pytest.approx(cost["capex_expansion"])
    # 33 of 50 MWh available curtailed (the `windy` fixture).
    share = by_id["curtailed_share"]
    assert (
        share["value"] == pytest.approx(66)
        and share["unit"] == "%"
        and share["state"] == "ready"
    )
    assert share["formula_id"] == "curtailment-share-of-available/1"


def test_a_figure_the_run_did_not_produce_is_a_state_with_its_sentence(windy, client):
    solve(windy)
    _, by_id, _ = cards(client)
    # No lines: nothing to load. A computed zero keeps its 0.
    line = by_id["peak_line_loading"]
    assert (line["value"], line["state"], line["reason"]) == (
        None,
        "not_applicable",
        hk.REASONS["unknown_branch"][1],
    )
    assert (
        by_id["new_build_capital"]["value"] == 0
        and by_id["new_build_capital"]["state"] == "zero"
    )


def test_peak_line_loading_names_its_line(windy, client):
    n = windy.network
    # A lightly loaded spur listed first: the name is the peak's, not the first branch's.
    n.add("Bus", "B3", v_nom=110)
    n.add("Line", "A spur", bus0="B1", bus1="B3", x=0.1, r=0.01, s_nom=10)
    n.add("Load", "L3", bus="B3", p_set=0.5)
    n.add("Bus", "B2", v_nom=110)
    n.add("Line", "North tie", bus0="B1", bus1="B2", x=0.1, r=0.01, s_nom=10)
    n.add("Load", "L2", bus="B2", p_set=2)
    solve(windy)
    _, by_id, _ = cards(client)
    line = by_id["peak_line_loading"]
    assert line["value"] == pytest.approx(20) and line["unit"] == "%"
    assert line["detail"] == "North tie" and line["formula_id"]


def test_inputs_changed_since_the_solve_reads_out_of_date(windy, client):
    solve(windy)
    windy.network.loads_t.p_set = pd.DataFrame(
        {"L1": [6, 7]}, index=windy.network.snapshots
    )
    _, by_id, _ = cards(client)
    share = by_id["curtailed_share"]
    assert (share["value"], share["state"]) == (None, "stale")
    assert share["reason"] == "The inputs changed since this solve."


LOAD_FLOW = "A load flow replaced the results of this solve."
NOT_OPTIMAL = "The solve did not finish with an optimal result."


@pytest.mark.parametrize(
    "change, expected",
    [
        ({"ac_pf_results": {"converged": True}}, ("unavailable", LOAD_FLOW)),
        ({"lopf_results": {"kept": True}}, ("unavailable", LOAD_FLOW)),
        ({"condition": "suboptimal"}, ("unavailable", NOT_OPTIMAL)),
        ({"status": "failed"}, ("unavailable", NOT_OPTIMAL)),
    ],
)
def test_an_unverified_solve_says_which_check_failed(
    windy, client, monkeypatch, change, expected
):
    solve(windy)
    for key, value in change.items():
        monkeypatch.setitem(windy.solver_state, key, value)
    # The inputs did not change, so the card must not say they did.
    assert (
        hk._refused(windy, "curtailed_share", "unverified_solve")["reason"]
        == (expected[1])
    )
    assert (
        hk._refused(windy, "curtailed_share", "unverified_solve")["state"]
        == (expected[0])
    )


def test_a_load_flow_over_the_solve_is_not_called_changed_inputs(
    windy, client, monkeypatch
):
    solve(windy)
    monkeypatch.setitem(windy.solver_state, "ac_pf_results", {"converged": True})
    share = hk._checked(windy, "curtailed_share")
    assert (share["value"], share["state"], share["reason"]) == (
        None,
        *hk.LOAD_FLOW_REPLACED,
    )


CASE = {
    "status": "completed",
    "present": True,
    "stale": False,
    "assumptions_hash": "a",
    "current_hash": "a",
}


@pytest.mark.parametrize(
    "state, expected",
    [
        # Literal states: only a changed solve is "stale" (it dims the strip).
        (None, ("not_run", "The investment case has not run on this solve.")),
        (
            {**CASE, "present": False},
            ("not_run", "The investment case has not run on this solve."),
        ),
        (
            {**CASE, "status": "running"},
            ("running", "The investment case is still running."),
        ),
        (
            {**CASE, "stale": True},
            ("unavailable", "The investment case is out of date: run it again."),
        ),
        (
            {**CASE, "current_hash": "b"},
            ("unavailable", "The investment case is out of date: run it again."),
        ),
        # No key to compare against: its age is unknown, so it is not called old.
        (
            {**CASE, "stale": True, "current_hash": None},
            ("unavailable", "The investment case cannot be compared with its inputs."),
        ),
        (
            {**CASE, "stale": True, "assumptions_hash": None},
            ("unavailable", "The investment case cannot be compared with its inputs."),
        ),
        # Current, but the stored report is not this one.
        (CASE, ("unavailable", "The investment case could not be read.")),
    ],
)
def test_an_lcoe_card_says_why_the_case_is_not_current(
    windy, monkeypatch, state, expected
):
    solve(windy)
    monkeypatch.setattr(hk.calculations.investment, "current", lambda ctx: state)
    lcoe = hk._checked(windy, "lcoe")
    assert (lcoe["value"], lcoe["state"], lcoe["reason"]) == (None, *expected)


@pytest.mark.parametrize(
    "error",
    [HTTPException(409, "busy"), ValueError("v"), KeyError("k"), TypeError("t")],
)
def test_a_case_that_cannot_be_read_says_so(windy, monkeypatch, error):
    def failing(ctx):
        raise error

    monkeypatch.setattr(hk.calculations.investment, "current", failing)
    assert hk._case_not_current(windy) == (
        "unavailable",
        "The investment case could not be read.",
    )


def test_a_solve_that_recorded_no_inputs_is_not_called_changed(windy, client):
    solve(windy)
    for key in hk.SOLVE_FINGERPRINTS:
        assert windy.network.meta.pop(key)
    _, by_id, _ = cards(client)
    share = by_id["curtailed_share"]
    # Nothing was compared, so neither "stale" nor "the inputs changed".
    assert (share["value"], share["state"], share["reason"]) == (
        None,
        "unavailable",
        "This solve did not record its inputs, so this figure is not checked.",
    )


@pytest.mark.parametrize(
    "change, expected",
    [
        ({"status": "failed"}, ("unavailable", NOT_OPTIMAL)),
        ({"ac_pf_results": {"converged": True}}, ("unavailable", LOAD_FLOW)),
    ],
)
def test_no_fingerprints_does_not_hide_a_failed_or_replaced_solve(
    windy, monkeypatch, change, expected
):
    solve(windy)
    for key in hk.SOLVE_FINGERPRINTS:
        del windy.network.meta[key]
    for key, value in change.items():
        monkeypatch.setitem(windy.solver_state, key, value)
    assert hk._unverified(windy) == expected


def test_a_branch_without_a_loading_is_passed_over_for_the_peak_name(monkeypatch):
    raw = {
        "branches": {"a": {"name": "No flows"}, "b": {"name": "North tie"}},
        "energy_weight": [1.0],
    }
    branch = hk.calculations.branch
    monkeypatch.setattr(branch, "_window", lambda raw, scope: (0, 0))
    monkeypatch.setattr(
        branch,
        "_loading",
        lambda item, weights, a, b: (
            None if item["name"] == "No flows" else {"peak_branch_utilisation": 20.0}
        ),
    )
    assert hk._peak_branch(raw, {}, 20.0) == "North tie"


@pytest.mark.parametrize("missing", hk.SOLVE_FINGERPRINTS)
def test_one_missing_fingerprint_is_also_not_compared(windy, missing):
    solve(windy)
    del windy.network.meta[missing]
    assert hk._unverified(windy) == hk.NOT_COMPARED


def test_a_peak_line_name_that_cannot_be_read_costs_one_card(
    windy, client, monkeypatch
):
    n = windy.network
    n.add("Bus", "B2", v_nom=110)
    n.add("Line", "North tie", bus0="B1", bus1="B2", x=0.1, r=0.01, s_nom=10)
    n.add("Load", "L2", bus="B2", p_set=2)
    solve(windy)

    def odd(raw, scope, peak):
        raise KeyError("branches")

    monkeypatch.setattr(hk, "_peak_branch", odd)
    _, by_id, _ = cards(client)
    line = by_id["peak_line_loading"]
    assert (line["value"], line["state"]) == (None, "unavailable")
    assert by_id["system_cost"]["state"] == "ready"


def test_a_ready_lcoe_card_carries_the_checked_figure(project, client, monkeypatch):
    store(project, lcoe_hand)
    as_template(monkeypatch, "eh_datacenter")
    _, by_id, order = cards(client)
    lcoe = by_id["lcoe"]
    assert order[0] == "lcoe" and lcoe["state"] == "ready" and lcoe["reason"] is None
    # tests/test_investment_assurance.py::test_the_lcoe_from_the_retained_series.
    assert lcoe["value"] == pytest.approx(
        169.42148760330576 / (10 / 1.0784313725490196 + 10 / 1.0784313725490196**2)
    )
    assert lcoe["unit"] == "USD/MWh"
    assert lcoe["formula_id"] == "investment-lcoe-real/1"


def test_a_busy_network_costs_one_card_not_the_strip(windy, client, monkeypatch):
    from contextlib import contextmanager

    import harness.durable

    solve(windy)

    @contextmanager
    def busy():
        raise HTTPException(409, {"error_kind": "assurance_context_changed"})
        yield

    monkeypatch.setattr(harness.durable, "network_guard", busy)
    _, by_id, _ = cards(client)
    share = by_id["curtailed_share"]
    assert (share["value"], share["state"], share["reason"]) == (None, *hk.BUSY)
    assert by_id["system_cost"]["state"] == "ready"


@pytest.mark.parametrize("error", [KeyError("p"), TypeError("odd frame")])
def test_an_odd_source_costs_one_card_not_the_strip(
    windy, client, monkeypatch, error, caplog
):
    solve(windy)

    def odd(raw, scope):
        raise error

    monkeypatch.setattr(hk.calculations, "scoped_calculate", odd)
    _, by_id, _ = cards(client)
    share = by_id["curtailed_share"]
    assert (share["value"], share["state"], share["reason"]) == (
        None,
        *hk._UNAVAILABLE,
    )
    assert by_id["system_cost"]["state"] == "ready"
    # A programming error is logged, not only turned into a sentence.
    logged = [r for r in caplog.records if "curtailed_share" in r.getMessage()]
    assert logged and logged[0].exc_info[1] is error


def test_a_failing_cost_breakdown_leaves_the_checked_cards(windy, client, monkeypatch):
    solve(windy)

    def broken(n, config):
        raise RuntimeError("statistics failed")

    monkeypatch.setattr(results_router, "compute_cost_breakdown", broken)
    _, by_id, _ = cards(client)
    for card_id in ("system_cost", "new_build_capital"):
        assert (by_id[card_id]["value"], by_id[card_id]["reason"]) == (None, hk.NO_COST)
    assert by_id["curtailed_share"]["state"] == "ready"


@pytest.mark.parametrize("value", [None, "", "some-other-profile"])
def test_checked_cards_follow_the_answer_assurance_switch(
    windy, client, monkeypatch, value
):
    solve(windy)
    if value is None:
        monkeypatch.delenv(GATE)
    else:
        monkeypatch.setenv(GATE, value)
    _, by_id, _ = cards(client)
    for card_id in ("curtailed_share", "peak_line_loading"):
        card = by_id[card_id]
        assert (card["value"], card["state"], card["reason"], card["formula_id"]) == (
            None,
            "unavailable",
            "Checked figures are off on this installation; an administrator can turn them on.",
            None,
        )
    assert by_id["system_cost"]["state"] == "ready"


def test_one_listed_profile_shows_only_its_card(windy, client, monkeypatch):
    solve(windy)
    monkeypatch.setenv(GATE, hk.CHECKED["curtailed_share"][0])
    _, by_id, _ = cards(client)
    assert by_id["curtailed_share"]["state"] == "ready"
    assert by_id["peak_line_loading"]["reason"] == hk.SWITCHED_OFF[1]


@pytest.mark.parametrize(
    "mode, shown",
    [
        (None, False),
        ("disabled", False),
        ("shadow", False),
        ("no-such-mode", False),
        ("pilot", True),
        ("strict", True),
    ],
)
def test_a_listed_profile_also_needs_a_mode_that_admits_checked_answers(
    windy, client, monkeypatch, mode, shown
):
    """GK B G2: listed profiles alone do not switch checked answers on."""
    solve(windy)
    if mode is None:
        monkeypatch.delenv(MODE)
    else:
        monkeypatch.setenv(MODE, mode)
    _, by_id, _ = cards(client)
    for card_id in ("curtailed_share", "peak_line_loading"):
        card = by_id[card_id]
        if shown:
            assert card["reason"] != hk.SWITCHED_OFF[1]
            assert card["formula_id"] is not None or card["state"] != "ready"
        else:
            assert (card["value"], card["state"], card["reason"]) == (
                None,
                *hk.SWITCHED_OFF,
            )
    assert (by_id["curtailed_share"]["state"] == "ready") is shown
    assert by_id["system_cost"]["state"] == "ready"


def test_an_lcoe_card_repeats_the_cases_own_reason(project, client, monkeypatch):
    """E5-02: a case without an LCOE says why, on the card as in the case."""
    from harness import investment_calculations
    from services.finance.added_energy import ALMOST_NO_ENERGY, WORDS

    why = WORDS[ALMOST_NO_ENERGY]
    store(
        project,
        lambda p: (
            lcoe_hand(p),
            p.update(
                lcoe_nominal_per_mwh=None,
                lcoe_real_per_mwh=None,
                lcoe_not_established=why,
            ),
        ),
    )
    monkeypatch.setattr(hk, "_shown", lambda profile: True)
    card = hk._checked(project, "lcoe")
    assert (card["value"], card["state"], card["reason"]) == (
        None,
        "unavailable",
        f"{why[0].upper()}{why[1:]}.",
    )
    raw = {
        "profile": investment_calculations.LCOE_PROFILE,
        "lcoe_not_established": why,
        "lcoe_inputs": None,
        "lcoe_headlines": {},
        "rates": {"cost_of_equity": 0.1},
        "cash": {},
        "index": ["2026"],
    }
    _facts, slots = investment_calculations._lcoe(
        raw,
        {
            "profile": raw["profile"],
            "metrics": ["lcoe_nominal"],
            "entity_id": "network",
        },
        "EUR",
    )
    assert {s["reason"] for s in slots} == {"lcoe_not_established"}


def test_an_lcoe_profile_that_is_not_listed_switches_its_card_off(
    project, client, monkeypatch
):
    """GK B G1: the LCOE card passes the same gate as the other checked cards."""
    store(project, lcoe_hand)
    as_template(monkeypatch, "eh_datacenter")
    monkeypatch.setenv(GATE, hk.CHECKED["curtailed_share"][0])
    _, by_id, order = cards(client)
    lcoe = by_id["lcoe"]
    assert order[0] == "lcoe"
    assert (lcoe["value"], lcoe["state"], lcoe["reason"], lcoe["formula_id"]) == (
        None,
        *hk.SWITCHED_OFF_LCOE,
        None,
    )
    # Walk 2026-11-17 issue 06: the off card says where the figure is found.
    assert "Investment case" in lcoe["reason"]


def test_the_strip_gate_is_one_switch(windy, client, monkeypatch):
    solve(windy)
    asked = []
    monkeypatch.setattr(hk, "_shown", lambda profile: asked.append(profile))
    _, by_id, _ = cards(client)
    share = by_id["curtailed_share"]
    assert (share["value"], share["state"], share["formula_id"]) == (
        None,
        "unavailable",
        None,
    )
    assert asked == [hk.CHECKED[c][0] for c in ("curtailed_share", "peak_line_loading")]
    assert by_id["system_cost"]["state"] == "ready"


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_a_non_finite_figure_is_never_shown(value):
    card = hk._card("system_cost", value, "currency")
    assert (card["value"], card["state"], card["reason"]) == (None, *hk._UNAVAILABLE)


@pytest.mark.parametrize(
    "periods, new_build_unit", [([], "currency/yr"), ([2030, 2040], "currency")]
)
def test_cost_units_follow_the_horizon(monkeypatch, periods, new_build_unit):
    monkeypatch.setattr(hk, "_checked", lambda ctx, card_id: hk._card(card_id))
    ctx = SimpleNamespace(network=SimpleNamespace(investment_periods=periods))
    by_id = {
        c["id"]: c
        for c in hk.headline_kpis(
            ctx,
            template={"id": "eh_microgrid"},
            cost={"total": 9.0, "capex_expansion": 4.0},
            lost_load=None,
        )["cards"]
    }
    # The system cost never reads per year; see `headline_kpis`.
    assert by_id["system_cost"]["unit"] == "currency"
    assert by_id["new_build_capital"]["unit"] == new_build_unit


def test_an_energy_hub_leads_with_lcoe_and_says_when_the_case_has_not_run(
    windy, client, monkeypatch
):
    solve(windy)
    as_template(monkeypatch, "eh_datacenter")
    kind, by_id, order = cards(client)
    # No data-centre load: the time-to-power card is absent, not a tile.
    # Time to power (with a data-centre load) and CO2 (with a CO2 limit) are
    # absent here: the project has neither.
    expected = tuple(
        c
        for c in hk.ORDER["energy_hub"]
        if c not in ("time_to_power", "co2_annual", "hydrogen_cost", "hydrogen_output")
    )
    assert (kind, tuple(order)) == ("energy_hub", expected)
    assert (by_id["lcoe"]["value"], by_id["lcoe"]["state"]) == (None, "not_run")
    assert by_id["lcoe"]["reason"] == "The investment case has not run on this solve."
    # No value of lost load in the solve: unserved energy was not measured, not zero.
    unserved = by_id["unserved_energy"]
    assert (unserved["value"], unserved["state"]) == (None, "not_modelled")


def test_a_microgrid_leads_with_unserved_energy_and_keeps_a_real_zero(
    windy, client, monkeypatch
):
    solve(windy, voll=1000)
    as_template(monkeypatch, "eh_microgrid_staged")
    kind, by_id, order = cards(client)
    assert (kind, order[0]) == ("microgrid", "unserved_energy")
    unserved = by_id["unserved_energy"]
    assert (unserved["value"], unserved["unit"], unserved["state"]) == (
        0,
        "MWh",
        "zero",
    )


def test_a_missing_payload_is_a_state_never_a_zero(windy):
    solve(windy)
    template = {"id": "eh_microgrid"}
    by_id = {
        c["id"]: c
        for c in hk.headline_kpis(windy, template=template, cost=None, lost_load=None)[
            "cards"
        ]
    }
    for card_id in ("system_cost", "new_build_capital"):
        assert (
            by_id[card_id]["value"],
            by_id[card_id]["state"],
            by_id[card_id]["reason"],
        ) == (
            None,
            "unavailable",
            hk.NO_COST,
        )
    assert (by_id["unserved_energy"]["value"], by_id["unserved_energy"]["state"]) == (
        None,
        "not_modelled",
    )
    # One missing field leaves the other card its figure.
    partial = {"total": 5.0, "capex_expansion": None}
    by_id = {
        c["id"]: c
        for c in hk.headline_kpis(
            windy, template=template, cost=partial, lost_load=None
        )["cards"]
    }
    assert (by_id["system_cost"]["value"], by_id["system_cost"]["state"]) == (
        5.0,
        "ready",
    )
    assert by_id["new_build_capital"]["state"] == "unavailable"


@pytest.mark.parametrize(
    "template, kind",
    [
        (None, "network"),
        ({"id": "eh_microgrid"}, "microgrid"),
        ({"id": "eh_datacenter_staged"}, "energy_hub"),
        ({"id": "eh_site", "site_type": "hospital"}, "energy_hub"),
    ],
)
def test_project_kind(template, kind):
    assert hk.project_kind(template) == kind


def test_card_sets_are_short_and_reasons_carry_no_engine_identifier():
    # Five, and an energy hub's four that appear only with their input: time to
    # power (a data-centre load), CO2 (a CO2 limit, DC review 02) and the two
    # hydrogen cards (an electrolyser, guided-results 11).
    conditional = {"time_to_power", "co2_annual", "hydrogen_cost", "hydrogen_output"}
    assert all(
        len(set(ids) - conditional) <= 5 and len(set(ids)) == len(ids)
        for ids in hk.ORDER.values()
    )
    assert [c for c in hk.ORDER["energy_hub"] if c in conditional] == [
        "co2_annual",
        "hydrogen_cost",
        "hydrogen_output",
        "time_to_power",
    ]
    assert all(len(ids) <= 5 for kind, ids in hk.ORDER.items() if kind != "energy_hub")
    split = [
        hk._UNAVAILABLE,
        hk.SWITCHED_OFF,
        hk.SWITCHED_OFF_LCOE,
        hk.BUSY,
        hk.INPUTS_CHANGED,
        hk.LOAD_FLOW_REPLACED,
        hk.NOT_OPTIMAL,
        hk.NOT_COMPARED,
        hk.CASE_NOT_RUN,
        hk.CASE_RUNNING,
        hk.CASE_STALE,
        hk.CASE_UNREAD,
        hk.CASE_NO_KEY,
    ]
    sentences = [r for _, r in [*hk.REASONS.values(), *split]] + [
        hk.NOT_MODELLED_LOST_LOAD,
        hk.NO_COST,
    ]
    for sentence in sentences:
        assert "_" not in sentence and "/" not in sentence and sentence.endswith(".")
    assert {s for s, _ in [*hk.REASONS.values(), *split]} <= {
        "stale",
        "not_applicable",
        "not_run",
        "running",
        "unavailable",
    }


# --- S3: the delta against the base case, and the trend over periods ---------

from contextlib import contextmanager  # noqa: E402

from harness import sensitivity_comparison as sc  # noqa: E402
from services import chat_tools, project_registry  # noqa: E402
from services import workflow_tools as wt  # noqa: E402
from services.pypsa_service import PyPSAService  # noqa: E402
from services.results import headline_delta as hd  # noqa: E402
from tests.test_sensitivity_comparison import (  # noqa: E402, F401
    edit_saved,
    set_price,
    sweep,
    swept,
)
from tests.test_sensitivity_comparison import solve as solve_saved  # noqa: E402

COMPARE = URL + "?compare=1"


def strip(client, name=None, url=COMPARE):
    """The strip's answer, after opening the saved project `name` if given."""
    if name is not None:
        opened = client.get(f"/api/projects/{name}")
        assert opened.status_code == 200, opened.text
    response = client.get(url)
    assert response.status_code == 200, response.text
    body = response.json()
    return body, {c["id"]: c for c in body["cards"]}


def no_deltas(by_id):
    return all(card["delta"] is None for card in by_id.values())


def reads_as_no_base(client, name=None):
    """The compared answer is the plain strip's, byte for byte: no base, no
    name, no id and nothing that says one was looked for."""
    if name is not None:
        assert client.get(f"/api/projects/{name}").status_code == 200
    compared, plain = client.get(COMPARE), client.get(URL)
    assert compared.status_code == plain.status_code == 200
    assert compared.content == plain.content
    assert compared.json()["comparison"] is None
    return True


@contextmanager
def open_saved(project_id):
    """The saved project as the request's context, as a request on it has it."""
    with chat_tools._acting() as (db, user):
        row = project_registry.resolve_project(db, user, project_id)
    ctx = wt._load_context(row)
    binding = PyPSAService.bind_request_context(ctx)
    cell = PyPSAService.bind_turn_cell()
    try:
        yield ctx
    finally:
        PyPSAService._turn_cell.reset(cell)
        PyPSAService.reset_request_context(binding)


def case_block(base_id, **over):
    return {
        "role": "case",
        "base_name": "Tool Baseline",
        "base_project_id": base_id,
        "comparable": True,
        "reason": None,
        "basis": hd.BASIS,
        **over,
    }


def test_a_case_reads_each_cards_change_against_its_base(swept, client):
    """G1 serves 5 MW for 2 h: 100 at the base's price of 10, 200 at 20."""
    base_id, _cases = swept
    body, by_id = strip(client, "Gas 20")
    assert body["comparison"] == case_block(base_id)
    assert by_id["system_cost"]["value"] == pytest.approx(200)
    assert by_id["system_cost"]["delta"] == {
        "value": pytest.approx(100),
        "pct": pytest.approx(100),
        "note": None,
    }
    # Nothing is built in either: a zero base has a delta and no percentage.
    assert by_id["new_build_capital"]["delta"] == {
        "value": 0,
        "pct": None,
        "note": "zero base: no percentage",
    }


def test_a_cheaper_case_reads_a_negative_change(swept, client):
    _body, by_id = strip(client, "Gas 5")
    assert by_id["system_cost"]["delta"] == {
        "value": pytest.approx(-50),
        "pct": pytest.approx(-50),
        "note": None,
    }


def test_the_plain_fetch_never_reads_the_base(swept, client, monkeypatch):
    """The base is read on `compare=1` only, so the strip paints without it."""
    strip(client, "Gas 20")
    monkeypatch.setattr(hd, "base_case", lambda ctx: pytest.fail("the base was read"))
    body, by_id = strip(client, url=URL)
    assert body["comparison"] is None and no_deltas(by_id)
    assert by_id["system_cost"]["value"] == pytest.approx(200)


def test_a_plain_projects_answer_is_s2s_with_the_new_keys_null(baseline, client):
    _ctx, base_id, _root = baseline
    solve_saved(base_id)
    body, by_id = strip(client, url=URL)
    assert list(body) == ["kind", "cards", "comparison"] and body["comparison"] is None
    for card in body["cards"]:
        assert list(card) == [
            "id",
            "value",
            "unit",
            "state",
            "reason",
            "formula_id",
            "detail",
            "delta",
            "trend",
        ]
        assert card["delta"] is None and card["trend"] is None
    assert reads_as_no_base(client)


def test_the_base_says_it_is_the_base_and_carries_no_delta(swept, client):
    base_id, _cases = swept
    body, by_id = strip(client)
    assert body["comparison"] == {
        "role": "base",
        "base_name": "Tool Baseline",
        "base_project_id": base_id,
        "comparable": True,
        "reason": None,
        "basis": None,
    }
    assert no_deltas(by_id)


def test_a_case_whose_base_changed_says_why_and_carries_no_delta(swept, client):
    base_id, _cases = swept
    edit_saved(base_id, set_price(11))
    solve_saved(base_id)
    body, by_id = strip(client, "Gas 20")
    assert body["comparison"] == case_block(
        base_id,
        comparable=False,
        basis=None,
        reason=(
            "Not compared with the base case: the base's inputs or finance "
            "settings changed since this case was created."
        ),
    )
    assert no_deltas(by_id)
    assert by_id["system_cost"]["value"] == pytest.approx(200)


def test_a_base_out_of_date_is_named_first(swept, client):
    base_id, _cases = swept
    edit_saved(base_id, set_price(11))
    body, by_id = strip(client, "Gas 20")
    assert body["comparison"]["reason"] == (
        "Not compared with the base case: the base has no current results to "
        "compare with. The base's inputs or finance settings changed since "
        "this case was created."
    )
    assert no_deltas(by_id)


@pytest.mark.parametrize("status", [403, 404])
def test_a_base_the_user_cannot_open_reads_as_no_base(
    swept, client, monkeypatch, status
):
    """GK B S1: closed to the user, in another workspace, deleted or never
    there, the answer is the one a project without a base gets."""
    base_id, _cases = swept
    resolve = project_registry.resolve_project

    def closed(db, user, ref):
        if str(ref) == base_id:
            raise HTTPException(status, "no")
        return resolve(db, user, ref)

    monkeypatch.setattr(project_registry, "resolve_project", closed)
    assert reads_as_no_base(client, "Gas 20")


def test_a_case_whose_base_row_is_gone_reads_as_no_base(swept, client, monkeypatch):
    spec = hd._spec
    monkeypatch.setattr(
        hd, "_spec", lambda project: dict(spec(project), baseline_id="gone")
    )
    assert reads_as_no_base(client, "Gas 20")


def test_a_base_counts_only_the_cases_the_user_can_open(swept, client, monkeypatch):
    base_id, cases = swept
    resolve = project_registry.resolve_project

    def closed(db, user, ref):
        if str(ref) in cases.values():
            raise HTTPException(404, "no")
        return resolve(db, user, ref)

    monkeypatch.setattr(project_registry, "resolve_project", closed)
    assert reads_as_no_base(client)


@pytest.mark.parametrize("error", [KeyError("x"), OSError("x"), HTTPException(409)])
def test_a_base_that_cannot_be_read_costs_the_deltas_only(
    swept, client, monkeypatch, error
):
    def broken(project):
        raise error

    base_id, _cases = swept
    strip(client, "Gas 20")
    monkeypatch.setattr(sc, "_read", broken)
    body, by_id = strip(client)
    assert body["comparison"] == case_block(
        base_id, comparable=False, basis=None, reason=hd.BASE_UNREADABLE
    )
    assert no_deltas(by_id)
    assert by_id["system_cost"]["value"] == pytest.approx(200)


def test_base_figures_that_fail_cost_the_deltas_only(swept, client, monkeypatch):
    strip(client, "Gas 20")
    build, calls = results_router._headline_cards, []

    def second_fails(run=None):  # the case's read hands its run in (te 58 F1)
        calls.append(1)
        if len(calls) == 2:
            raise RuntimeError("base")
        return build(run)

    monkeypatch.setattr(results_router, "_headline_cards", second_fails)
    body, by_id = strip(client)
    assert body["comparison"]["comparable"] is False
    assert body["comparison"]["reason"] == hd.BASE_UNREADABLE
    assert body["comparison"]["basis"] is None
    assert no_deltas(by_id)
    # The base's context is unbound again: the next read is the case's.
    monkeypatch.setattr(results_router, "_headline_cards", build)
    assert strip(client)[1]["system_cost"]["value"] == pytest.approx(200)


@pytest.mark.parametrize("broken", [None, "relation", "read", "cards"])
def test_the_comparison_leaves_the_user_and_the_open_project_as_it_found_them(
    swept, monkeypatch, broken
):
    """GK B S2: whatever the base read does, the acting user and the request's
    project are the ones the request came with."""
    _base_id, cases = swept
    actor = chat_tools.acting_user_id()
    if broken == "relation":
        monkeypatch.setattr(hd, "_relation", lambda ctx: 1 / 0)
    if broken == "read":  # any failure of the base read, not a listed few
        monkeypatch.setattr(sc, "_read", lambda project: 1 / 0)
    with open_saved(cases["Gas 20"]) as ctx:
        cards = results_router._headline_cards()["cards"]
        if broken == "cards":
            monkeypatch.setattr(
                results_router, "_headline_cards", lambda run=None: 1 / 0
            )
        chat_tools.set_acting_user("someone-else")
        try:
            if broken == "relation":
                with pytest.raises(ZeroDivisionError):
                    results_router._headline_comparison(cards, actor)
            else:
                block = results_router._headline_comparison(cards, actor)
                assert block["comparable"] is (broken is None)
                if broken:
                    assert block["reason"] == hd.BASE_UNREADABLE
            assert chat_tools.acting_user_id() == "someone-else"
            assert PyPSAService.get_active_context() is ctx
        finally:
            chat_tools.set_acting_user(actor)


def test_the_comparison_acts_as_the_requests_user_only(swept):
    """A request with no signed-in user compares nothing, whoever a chat turn
    left bound as the acting user."""
    _base_id, cases = swept
    actor = chat_tools.acting_user_id()
    assert actor is not None
    with open_saved(cases["Gas 20"]):
        cards = results_router._headline_cards()["cards"]
        assert results_router._headline_comparison(cards, None) is None
        assert no_deltas({c["id"]: c for c in cards})
    assert chat_tools.acting_user_id() == actor


def _saved_files(project_id):
    with chat_tools._acting() as (db, user):
        row = project_registry.resolve_project(db, user, project_id)
        root = project_registry.project_dir(row)
    return {
        str(f.relative_to(root)): (f.stat().st_mtime_ns, f.stat().st_size)
        for f in sorted(root.rglob("*"))
        if f.is_file()
    }, wt._network_input_fingerprint(wt._load_context(row))


def test_comparing_only_reads_the_base(swept):
    """GK B S3: no file of the base is written, its input fingerprint stays,
    and the request's project is still the case."""
    base_id, cases = swept
    before = _saved_files(base_id)
    with open_saved(cases["Gas 20"]) as ctx:
        cards = results_router._headline_cards()["cards"]
        revision = ctx.network_revision
        block = results_router._headline_comparison(cards, chat_tools.acting_user_id())
        assert block["comparable"] is True
        assert cards[0]["delta"] is not None
        assert PyPSAService.get_active_context() is ctx
        assert ctx.network_revision == revision
    assert _saved_files(base_id) == before


def test_a_case_in_another_currency_is_not_compared(swept, client):
    """GK B S6: the money cards carry the literal unit `currency`. The currency
    and money year are finance settings, and those are in the fingerprint the
    comparison checks, so a case whose money differs never gets a delta."""
    base_id, cases = swept

    def other_money(ctx):
        cfg = ctx.solver_state["solver_config"]
        cfg.finance = dict(cfg.finance or {}, currency="USD", currency_year=2031)

    edit_saved(cases["Gas 20"], other_money)
    body, by_id = strip(client, "Gas 20")
    assert body["comparison"]["comparable"] is False
    assert "inputs or finance settings changed" in body["comparison"]["reason"]
    assert body["comparison"]["basis"] is None
    assert no_deltas(by_id)


def test_a_scratch_network_has_no_comparison():
    assert hd.base_case(SimpleNamespace(project_uuid=None)) == (None, None)


def card(card_id, value, unit="currency", state="ready"):
    return {"id": card_id, "value": value, "unit": unit, "state": state, "delta": None}


def deltas(cards, base):
    hd.add_deltas(cards, base)
    return {c["id"]: c["delta"] for c in cards}


@pytest.mark.parametrize(
    "base, case",
    [
        (5e-324, 1.0),  # the percentage overflows to inf
        (1e308, -1e308),  # the difference overflows to inf
    ],
)
def test_a_change_that_is_not_finite_gives_no_number(base, case):
    """GK B S7: inf would be a 500 under allow_nan=False; the card says why."""
    got = deltas([card("a", case)], [card("a", base)])["a"]
    assert got["value"] is None or math.isfinite(got["value"])
    assert got["pct"] is None or math.isfinite(got["pct"])
    assert got["note"] == hd.NOT_FINITE


def test_a_delta_is_the_case_minus_the_base_over_the_bases_size():
    got = deltas(
        [card("a", 90.0), card("f", -30.0), card("z", 0.0, state="zero")],
        [card("a", 120.0), card("f", -20.0), card("z", 4.0)],
    )
    assert got["a"] == {"value": -30.0, "pct": -25.0, "note": None}
    # Over the base's size: a more negative figure is a negative change.
    assert got["f"] == {"value": -10.0, "pct": -50.0, "note": None}
    assert got["z"] == {"value": -4.0, "pct": -100.0, "note": None}


def test_no_rounding_on_the_server():
    got = deltas([card("a", 1 / 3)], [card("a", 1 / 7)])
    assert got["a"]["value"] == 1 / 3 - 1 / 7
    assert got["a"]["pct"] == (1 / 3 - 1 / 7) / (1 / 7) * 100


NO_NUMBER = {"value": None, "pct": None}


@pytest.mark.parametrize(
    "other",
    [
        None,
        card("a", None, state="unavailable"),
        card("a", None, state="not_run"),
        card("a", 5.0, state="stale"),
        card("a", 5.0, state="unavailable"),
        card("a", float("nan")),
        card("a", float("inf")),
    ],
)
def test_a_base_card_without_a_figure_gives_a_reason_never_a_number(other):
    """GK B S5, S7: only `ready` and `zero` are subtracted; the other cards
    keep their deltas."""
    got = deltas(
        [card("a", 1.0), card("b", 3.0)],
        [c for c in (other, card("b", 2.0)) if c is not None],
    )
    assert got["a"] == {**NO_NUMBER, "note": hd.NO_BASE_FIGURE}
    assert got["b"] == {"value": 1.0, "pct": 50.0, "note": None}


def test_another_unit_gives_a_reason_never_a_number():
    got = deltas([card("d", 1.0, "currency/yr")], [card("d", 1.0, "currency")])
    assert got["d"] == {**NO_NUMBER, "note": hd.OTHER_UNIT}


@pytest.mark.parametrize(
    "mine",
    [
        card("a", None, state="unavailable"),
        card("a", 5.0, state="stale"),
        card("a", float("nan")),
    ],
)
def test_a_card_without_a_figure_of_its_own_has_no_delta(mine):
    assert deltas([mine], [card("a", 2.0)])["a"] is None


def periods(*totals, total=None):
    return {
        "total": sum(totals) if total is None else total,
        "capex_expansion": 1.0,
        "by_period": [
            {"period": 2030 + 10 * i, "total": t} for i, t in enumerate(totals)
        ],
    }


def cost_cards(cost, investment_periods=(2030, 2040, 2050)):
    ctx = SimpleNamespace(
        network=SimpleNamespace(investment_periods=investment_periods)
    )
    payload = hk.headline_kpis(ctx, template=None, cost=cost, lost_load=None)
    return {c["id"]: c for c in payload["cards"] if c["id"] in hk.ORDER["network"][:2]}


def test_system_cost_carries_its_total_per_investment_period(monkeypatch):
    monkeypatch.setattr(hk, "_checked", lambda ctx, cid: hk._card(cid))
    by_id = cost_cards(periods(41.0, 37.5, 33.0))
    assert by_id["system_cost"]["trend"] == {
        "basis": hk.TREND_BASIS,
        "points": [
            {"period": 2030, "value": 41.0},
            {"period": 2040, "value": 37.5},
            {"period": 2050, "value": 33.0},
        ],
    }
    assert "undiscounted" in hk.TREND_BASIS
    assert by_id["new_build_capital"]["trend"] is None


@pytest.mark.parametrize(
    "cost, investment_periods",
    [
        (periods(41.0), (2030,)),
        (periods(), ()),
        (periods(41.0, float("nan")), (2030, 2040)),
        ({"total": 1.0}, (2030, 2040)),
        # A period with no cost row: the series would read complete.
        (periods(41.0, 37.5), (2030, 2040, 2050)),
        (periods(41.0, 37.5), (2030, 2045)),
        # A cost with no period is in the total and in no point.
        (periods(41.0, 37.5, total=80.0), (2030, 2040)),
    ],
)
def test_no_trend_without_a_complete_finite_series(
    monkeypatch, cost, investment_periods
):
    monkeypatch.setattr(hk, "_checked", lambda ctx, cid: hk._card(cid))
    assert cost_cards(cost, investment_periods)["system_cost"]["trend"] is None


def test_the_trend_of_a_solved_multi_period_run_adds_up_with_uneven_periods(
    monkeypatch,
):
    """GK B S9: periods of 10 and 5 years; each point is its period's cost over
    its years, and the points are the card's total."""
    import pypsa

    from services.results.cost_breakdown import compute_cost_breakdown
    from services.solver_service import SolverConfig

    n = pypsa.Network()
    n.set_snapshots(
        pd.MultiIndex.from_product(
            [[2030, 2040], pd.date_range("2030-01-01", periods=2, freq="h")]
        )
    )
    n.investment_periods = [2030, 2040]
    # GK B T1: snapshot weights that are not 1 and years that differ from the
    # objective weights, so a dropped snapshot weight or a years/objective swap
    # changes a point.
    n.snapshot_weightings.loc[:, :] = 3.0
    n.investment_period_weightings["years"] = [10.0, 5.0]
    n.investment_period_weightings["objective"] = [7.0, 2.0]
    n.add("Bus", "B1")
    n.add("Generator", "G1", bus="B1", p_nom=20, marginal_cost=10)
    n.add("Load", "L1", bus="B1", p_set=5)
    n.optimize(multi_investment_period=True)
    cost = compute_cost_breakdown(n, SolverConfig())
    monkeypatch.setattr(hk, "_checked", lambda ctx, cid: hk._card(cid))
    payload = hk.headline_kpis(
        SimpleNamespace(network=n), template=None, cost=cost, lost_load=None
    )
    system = next(c for c in payload["cards"] if c["id"] == "system_cost")
    points = system["trend"]["points"]
    # 5 MW for 2 snapshots of 3 h at 10 per MWh is 300 a year: 3,000 over ten
    # years, 1,500 over five.
    assert [(p["period"], p["value"]) for p in points] == [
        (2030, pytest.approx(3000)),
        (2040, pytest.approx(1500)),
    ]
    assert sum(p["value"] for p in points) == pytest.approx(system["value"])


def test_a_failed_expansion_compute_is_unavailable_not_a_zero(
    windy, client, monkeypatch
):
    """ui-modern 06: the expansion CAPEX loop raising leaves no figure, never 0.00."""
    from services.results import cost_breakdown as cb

    solve(windy)
    real = cb.periodized_cost_view

    def failing_for_expansion(n, cfg, *args, **kwargs):
        # The lifetime resolve opens the view with `for_back_calculation`; only
        # the expansion compute (opened without it) fails.
        if kwargs.get("for_back_calculation"):
            return real(n, cfg, *args, **kwargs)
        raise RuntimeError("expansion view failed")

    monkeypatch.setattr(cb, "periodized_cost_view", failing_for_expansion)
    cost = client.get("/api/results/cost_breakdown").json()
    assert cost["capex_expansion"] is None
    assert cost["storage_capex_expansion"] is None
    assert all(row["capex_expansion"] is None for row in cost["by_component"])
    # The figures that do not depend on the expansion compute stay.
    assert isinstance(cost["capex"], float) and isinstance(cost["total"], float)
    _, by_id, _ = cards(client)
    card = by_id["new_build_capital"]
    assert (card["state"], card["value"], card["reason"]) == (
        "unavailable",
        None,
        hk.FIGURE_NOT_COMPUTED,
    )
    assert by_id["system_cost"]["state"] != "unavailable"


def _ttp_card(monkeypatch, spec, stages, stage_reason=None):
    """The time-to-power card read from a faked saved-project source."""
    from services import assurance_records

    raw = {
        "version": 1,
        "profile": hk.CHECKED["time_to_power"][0],
        "entity_id": "network",
        "index": ["saved project"],
        "spec": spec,
        "stages": stages,
        "stage_reason": stage_reason,
        "unsaved_edits": False,
    }
    monkeypatch.setenv(MODE, "strict")
    monkeypatch.setenv(GATE, "time-to-power/1")
    monkeypatch.setattr(assurance_records, "scoped_read", lambda *a, **k: raw)
    return hk._checked(SimpleNamespace(project_uuid="p"), "time_to_power")


def _stage(period, start, end, mw, max_mw=None):
    return {
        "period": period,
        "start": start,
        "end": end,
        "energized_mw": mw,
        "max_mw": mw if max_mw is None else max_mw,
        "set": True,
    }


SPEC = {
    "project_start": "2026-01-01",
    "connection_date": None,
    "phases": [{"cod": "2027-01-01", "it_mw": 10}],
}


def test_time_to_power_is_in_the_energy_hub_set():
    assert hk.ORDER["energy_hub"][-1] == "time_to_power"
    assert hk.CHECKED["time_to_power"][1] == "time_to_power_months"


def test_a_data_centre_card_reads_the_months(monkeypatch):
    card = _ttp_card(
        monkeypatch, SPEC, [_stage(2027, "2027-01-01", "2030-01-01", 15.0)]
    )
    assert (card["value"], card["unit"], card["state"]) == (12, "months", "ready")
    assert card["formula_id"] == "dc-time-to-power/1" and card["detail"] is None


def test_a_card_not_exact_says_how_early_first_power_may_be(monkeypatch):
    stages = [
        _stage(2027, "2027-01-01", "2030-01-01", 0.0, max_mw=5.0),
        _stage(2030, "2030-01-01", "2035-01-01", 15.0),
    ]
    card = _ttp_card(monkeypatch, SPEC, stages)
    assert card["value"] == 48
    assert card["detail"] == "First power may be as early as 2027-01-01."


def test_a_project_without_a_data_centre_load_has_no_tile(monkeypatch):
    assert _ttp_card(monkeypatch, None, []) is None


def test_a_missing_input_is_a_sentence_never_zero(monkeypatch):
    spec = {**SPEC, "project_start": None}
    card = _ttp_card(monkeypatch, spec, [])
    assert (card["value"], card["state"]) == (None, "unavailable")
    assert card["reason"] == "The project start date is not set."


def test_a_switched_off_profile_leaves_no_time_to_power_tile(monkeypatch):
    _ttp_card(monkeypatch, SPEC, [])
    monkeypatch.setenv(GATE, "curtailment/1")
    assert hk._checked(SimpleNamespace(project_uuid="p"), "time_to_power") is None


# --- Hydrogen cost and output (guided-results 11, AC3-FOLD-1) ---------------


def _h2_ctx(hours=4):
    import pypsa

    n = pypsa.Network()
    n.set_snapshots(pd.RangeIndex(hours))
    return SimpleNamespace(network=n)


def _h2_cards(ctx, lcoh):
    out = (
        hk._hydrogen("hydrogen_cost", lcoh, None),
        hk._hydrogen("hydrogen_output", lcoh, hk._h2_hours(ctx)),
    )
    return out


LCOH = {
    "rows": [{"link": "electrolyser"}],
    "total": {"lcoh_eur_per_kg_h2": 4.25, "h2_produced_mwh": 0.3333},
    "currency": "EUR",
}


def test_hydrogen_cards_equal_the_lcoh_figure_and_state_kg_per_hour():
    cost, out = _h2_cards(_h2_ctx(4), LCOH)
    assert (cost["value"], cost["unit"], cost["state"]) == (4.25, "EUR/kg", "ready")
    # 0.3333 MWh at 0.03333 MWh/kg = 10 kg over 4 h.
    assert out["unit"] == "kg/h" and out["value"] == pytest.approx(2.5)


def test_hydrogen_cards_are_absent_without_an_electrolyser_or_a_read():
    empty = {"rows": [], "total": None, "currency": "EUR"}
    assert _h2_cards(_h2_ctx(), empty) == (None, None)
    assert _h2_cards(_h2_ctx(), ...) == (None, None)


def test_hydrogen_cards_say_why_when_lcoh_is_unavailable():
    mip = {
        "rows": [],
        "total": None,
        "unavailable_reason": "mip",
        "message": "No prices.",
    }
    for card in _h2_cards(_h2_ctx(), mip) + _h2_cards(_h2_ctx(), None):
        assert (
            card["state"] == "unavailable" and card["value"] is None and card["reason"]
        )


def test_the_energy_hub_strip_lists_the_hydrogen_cards_after_the_co2_card():
    order = hk.ORDER["energy_hub"]
    assert order.index("hydrogen_cost") == order.index("co2_annual") + 1
    assert order[order.index("hydrogen_cost") + 1] == "hydrogen_output"
    assert "hydrogen_cost" not in hk.ORDER["microgrid"]


def test_the_cost_says_when_the_search_for_its_plan_ran_out_of_time(windy, client):
    from services.solver import module_stages

    solve(windy)
    assert not cards(client)[1]["system_cost"].get("caveat")
    windy.network.meta[module_stages.META_KEY] = {"plants": ["chp"], "gap": 0.034}
    assert cards(client)[1]["system_cost"]["caveat"] == (
        "The search ran out of time: the best plan may be up to 3.4% cheaper than this one. The modules of “chp” are "
        "planned one by one, which takes long. A longer time limit for the solve may find a better plan."
    )
    left = {"plants": [f"chp {k}" for k in range(1, 8)], "gap": 0.0004}
    windy.network.meta[module_stages.META_KEY] = left
    said = cards(client)[1]["system_cost"]["caveat"]
    assert "the best plan is less than 0.1% cheaper than this one." in said
    assert "“chp 4”, “chp 5” and 2 more are planned" in said and "chp 6" not in said


@pytest.mark.parametrize(
    ("state", "told"),
    [
        (
            "not_held",
            "The sizes can't keep the reserves for running without the grid, so this cost is without them and can look "
            "too low. Why: X.",
        ),
        (
            "wrong_settings",
            "This cost is without the reserves for running without the grid. Why: X.",
        ),
        ("held", None),
        ("off", None),
        # a project file that something else has written
        (["not_held"], None),
        ({"not_held": 1}, None),
        (3, None),
    ],
)
def test_the_cost_says_that_the_plan_is_without_the_reserves(
    windy, client, state, told
):
    """Where the solve's other note on its plan stands, not in the log alone."""
    from services.solver import held_reserves, module_stages

    solve(windy)
    windy.network.meta[held_reserves.META_KEY] = {"state": state, "why": "x"}
    card = cards(client)[1]["system_cost"]
    assert card.get("caveat") == told
    windy.network.meta[module_stages.META_KEY] = {"plants": ["g"], "gap": 0.02}
    first = module_stages.plan_caveat(windy.network)
    card = cards(client)[1]["system_cost"]
    assert card["caveat"] == (f"{first} {told}" if told else first)
