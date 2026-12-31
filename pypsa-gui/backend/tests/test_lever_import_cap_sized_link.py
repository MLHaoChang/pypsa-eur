"""E8-11: an import cap is a limit on a link the solve sizes, whose annual cost is in every option.

The network of `test_energization_extendable`: 60 EUR/MWh on the grid, 90 EUR/MWh on site, a 100 MW load, a link up to
100 MW at 50,000 EUR/MW a year. Each MW of import saves 30 x 8,760 = 262,800 EUR a year and costs 50,000.
"""

from __future__ import annotations

import queue
import threading
from datetime import date

import pytest

from models.commercial import ConnectionAgreement
from models.energy_hub import AvailabilityTarget
from services.adequacy import levers as L
from services.solver_service import SolverConfig
from tests.test_energization_extendable import LINK, network, solve

ALL_ON_SITE = 100.0 * 90.0 * 8760.0
SAVED, CC = 30.0 * 8760.0, 50_000.0


def table(n, values, **cfg):
    return L.compare_lever_scenarios(
        n,
        SolverConfig(voll=1000.0, ens_cap_permyriad=1000.0, **cfg),
        lock=threading.Lock(),
        stop_event=threading.Event(),
        log_queue=queue.SimpleQueue(),
        kind="import_cap",
        values=values,
        availability=AvailabilityTarget(ens_cap_permyriad=1000.0),
    )["options"]


def cost_with(mw, entered=0.0):
    return ALL_ON_SITE - mw * SAVED + (mw - entered) * CC


@pytest.mark.parametrize("entered", [0.0, 60.0])
def test_every_cap_and_the_base_hold_the_links_cost_on_one_basis(entered):
    """Across the entered size (60 MW), at no import and above the largest size: the entered part comes off all alike."""
    options = table(network(None, p_nom=entered), (0.0, 40.0, 60.0, 80.0, 250.0))
    assert [o["cost_at_target_eur"] for o in options] == [
        pytest.approx(cost_with(mw, entered)) for mw in (0.0, 40.0, 60.0, 80.0, 100.0)
    ]
    base = network(None, p_nom=entered)
    solve(base)
    assert base.objective == pytest.approx(cost_with(100.0, entered))


def test_the_issues_two_caps():
    a, b = table(network(None), (40.0, 80.0))
    assert (
        a["cost_at_target_eur"] == pytest.approx(70_328_000.0)
        and a["solved_sizes_mw"] is None
    )
    assert b["cost_at_target_eur"] == pytest.approx(61_816_000.0)


def test_a_fixed_links_cost_stays_out_of_every_cap():
    options = table(
        network(None, p_nom_extendable=False, p_nom=100.0), (0.0, 40.0, 80.0)
    )
    assert [o["cost_at_target_eur"] for o in options] == [
        pytest.approx(ALL_ON_SITE - mw * SAVED) for mw in (0.0, 40.0, 80.0)
    ]
    assert not any(o["refusal"] or o["solved_sizes_mw"] for o in options)


def test_a_size_below_the_cap_is_shown_beside_it():
    n = network(30.0)
    [o] = table(n, (80.0,))
    assert o["solved_sizes_mw"] == {LINK: pytest.approx(30.0)}
    assert o["exceeds_pack_cap"] is False and o["cap_without_effect_mw"] is None


def test_a_cap_above_the_largest_size_has_no_effect_and_is_permitted():
    """The solve never exceeds the largest size, so the plan is the one without this cap."""
    within, above = table(network(None), (100.0, 120.0))
    assert within["cap_without_effect_mw"] is None
    assert above["cap_without_effect_mw"] == {LINK: 100.0}
    # At its largest size there is no second figure to show.
    assert above["solved_sizes_mw"] is None
    for o in (within, above):
        assert o["exceeds_pack_cap"] is False and o["autonomy_note"] is None
    assert above["cost_at_target_eur"] == pytest.approx(within["cost_at_target_eur"])
    [o] = table(network(30.0), (120.0,))
    assert o["cap_without_effect_mw"] == {LINK: 100.0}
    assert o["solved_sizes_mw"] == {LINK: pytest.approx(30.0)}


def with_fixed_import(mw):
    """A second import link, of a fixed size, beside the one the solve sizes."""
    n = network(None)
    n.add("Link", "fixed", bus0="grid", bus1="site", p_nom=mw, eh_role="grid_import")
    return n


def test_beside_a_link_the_solve_sizes_a_fixed_link_keeps_its_own_limit():
    within, above = table(with_fixed_import(20.0), (20.0, 60.0))
    assert within["exceeds_pack_cap"] is False
    assert above["exceeds_pack_cap"] is True
    assert above["autonomy_note"] == (
        "above the connection's current 20 MW rating: the pack does not permit this plan"
    )
    # This cap changes the fixed link, so it has an effect.
    [far] = table(with_fixed_import(20.0), (120.0,))
    assert far["cap_without_effect_mw"] is None and far["exceeds_pack_cap"] is True


def test_the_entered_size_of_a_link_the_solve_sizes_is_not_the_connections_rating():
    n = with_fixed_import(20.0)
    n.links.loc[LINK, "p_nom"] = 80.0
    [o] = table(n, (60.0,))
    assert o["exceeds_pack_cap"] is True


def test_a_cap_above_only_one_of_two_largest_sizes_has_an_effect():
    n = network(None)
    n.add(
        "Link",
        "second",
        bus0="grid",
        bus1="site",
        p_nom_extendable=True,
        p_nom_max=40.0,
        capital_cost=CC,
        eh_role="grid_import",
    )
    between, above = table(n, (60.0, 120.0))
    assert between["cap_without_effect_mw"] is None
    assert above["cap_without_effect_mw"] == {LINK: 100.0, "second": 40.0}


@pytest.mark.parametrize(
    "column,words", [("p_nom_min", "minimum size"), ("p_nom_set", "set capacity")]
)
def test_a_size_above_the_cap_is_refused_by_name_and_the_other_caps_compare(
    column, words
):
    low, equal, high = table(network(None, **{column: 50.0}), (40.0, 50.0, 80.0))
    assert (low["status"], low["cost_at_target_eur"]) == ("refused", None)
    assert low["refusal"] == f"the {words} of “{LINK}” is 50 MW, above this cap"
    assert equal["status"] == high["status"] == "ok" and equal["refusal"] is None


@pytest.mark.parametrize("entered", [0.0, 40.0])
def test_no_import_is_compared_whatever_the_minimum_size(entered):
    """A cap of 0 MW closes the link and keeps its size, so the 40 MW are paid for and carry nothing. With the
    default caps this leaves two options to compare."""
    n = network(None, p_nom=entered, p_nom_min=40.0)
    got = {}
    got["options"] = table(n, L.DEFAULT_IMPORT_CAPS_MW)
    closed, low, high = got["options"]
    assert closed["status"] == high["status"] == "ok" and low["status"] == "refused"
    # Closed, it still has its size, and the row says so.
    assert closed["refusal"] is None
    assert closed["solved_sizes_mw"] == {LINK: pytest.approx(40.0)}
    assert closed["cap_without_effect_mw"] is None
    assert closed["cost_at_target_eur"] == pytest.approx(
        ALL_ON_SITE + (40.0 - entered) * CC
    )
    assert high["cost_at_target_eur"] == pytest.approx(cost_with(50.0, entered))
    assert L.levers_section_status(got) == ("ok", None)


def test_no_import_is_compared_for_a_set_capacity():
    [o] = table(network(None, p_nom_set=40.0), (0.0,))
    assert o["status"] == "ok"
    assert o["cost_at_target_eur"] == pytest.approx(ALL_ON_SITE + 40.0 * CC)


def test_no_import_shows_no_size_where_none_is_built():
    [o] = table(network(None), (0.0,))
    assert o["status"] == "ok" and o["solved_sizes_mw"] is None


@pytest.mark.parametrize("series", [False, True])
def test_no_import_is_compared_for_size_limits_per_period(series):
    """The steps copy the closed limit, also in place of a limit per hour: nothing comes through any of them."""
    n = network(None, periods=[2030, 2040], lifetime=50.0, build_year=2030)
    if series:
        n.links_t.p_max_pu[LINK] = 0.9
    n.meta["vintage_bounds"] = {
        "Link": {LINK: {"2030": {"p_nom_min": 10.0, "p_nom_max": 60.0}}}
    }
    undo, _ = L.apply_lever_scenario(n, "import_cap", value=0.0)
    flow = solve(n, multi_investment_periods=True)
    assert flow.abs().max() == pytest.approx(0.0, abs=1e-6)
    assert n.generators_t.p["onsite"].min() == pytest.approx(100.0)
    assert n.links.at[LINK, "p_nom_opt"] == pytest.approx(10.0)
    undo()


def test_no_import_solves_under_a_firm_agreement_with_a_minimum_size():
    """The agreement writes the largest size from the cap; 0 MW there would be below the minimum size."""
    agreement = ConnectionAgreement(
        kind="firm", import_cap_mw=80.0, available_from=date(2030, 1, 1)
    )
    [o] = table(
        network(None, p_nom_min=40.0),
        (0.0,),
        commercial={"poc_link": LINK, "connection": agreement.model_dump(mode="json")},
    )
    assert o["status"] == "ok"
    assert o["cost_at_target_eur"] == pytest.approx(ALL_ON_SITE + 40.0 * CC)


@pytest.mark.parametrize("sized", [True, False])
def test_a_link_with_size_limits_per_period_is_refused_by_name(sized):
    """The solve sizes its steps, whether the link itself is entered as sized or as fixed."""
    n = network(None, periods=[2030, 2040], p_nom_extendable=sized)
    n.meta["vintage_bounds"] = {
        "Link": {LINK: {"2030": {"p_nom_min": 0.0, "p_nom_max": 60.0}}}
    }
    [o] = table(n, (40.0,), multi_investment_periods=True)
    assert (
        o["status"] == "refused"
        and o["refusal"]
        == f"“{LINK}” has a size limit for each investment period, and one import cap can't replace them"
    )


def test_the_reserve_margin_refusal_shows_on_the_cap():
    n = network(None)
    n.buses["carrier"] = "AC"
    n.generators["outage_rate_value"], n.generators["outage_rate_basis"] = 0.02, "FOR"
    n.generators["mttr_hours"] = 24.0
    [o] = table(n, (40.0,), reserve_margin=0.1)
    assert o["status"] not in ("ok", "optimal")
    assert o["refusal"] == (
        "the reserve margin needs a grid import of a fixed size, and the solve sizes "
        f"“{LINK}”. Give it a fixed size, or turn the reserve margin off"
    )


def test_a_cap_without_a_solution_gives_no_refusal_of_the_reserve_margin():
    """Without power on site a 40 MW cap leaves most of the load unserved; no reserve margin is set."""
    n = network(None)
    n.generators.loc["onsite", "p_nom"] = 0.0
    [o] = table(n, (40.0,))
    assert o["status"] not in ("ok", "optimal", "refused")
    assert o["refusal"] is None and o["solved_sizes_mw"] is None


def test_the_lever_leaves_the_link_as_it_was():
    n = network(None, p_nom=60.0)
    before = n.links.copy()
    undo, mutation = L.apply_lever_scenario(n, "import_cap", value=40.0)
    row = n.links.loc[LINK]
    assert (row.p_nom, row.p_nom_max, bool(row.p_nom_extendable)) == (60.0, 40.0, True)
    assert mutation["sized_links"] == [LINK]
    undo()
    assert n.links.equals(before)


def test_a_rung_is_too_large_once_one_fixed_link_gets_more_than_its_size():
    """30 + 10 MW: 20 MW on each fits the 40 MW together, not the 10 MW connection."""
    n = network(None, p_nom_extendable=False, p_nom=30.0)
    n.add("Link", "fixed", bus0="grid", bus1="site", p_nom=10.0, eh_role="grid_import")
    n.links.loc[LINK, "p_max_pu"] = 0.5
    within, above = table(n, (10.0, 20.0))
    assert within["exceeds_pack_cap"] is False
    assert above["exceeds_pack_cap"] is True
    assert above["autonomy_note"] == (
        "above the current 10 MW rating of “fixed” (20 MW on each of 2 connections): "
        "the pack does not permit this plan"
    )
