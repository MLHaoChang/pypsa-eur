# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The gas supply of a site as one event of the simulation (E4-42): values worked out by hand."""

from __future__ import annotations

import dataclasses

import numpy as np
import pandas as pd
import pypsa
import pytest
from services.adequacy import gas_line as G
from services.adequacy import mc
from services.adequacy.assumed_ranges import End
from services.adequacy.common_cause import CommonCauseGroup, mc_inputs
from services.adequacy.link_supply import assemble_fleet, loop_scope

H = 8760


def site(engines=1, *, load=1.0, carrier="gas", q=0.05, mw=1.0, **bus):
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=H, freq="h"))
    n.add("Bus", "hub", carrier="AC", v_nom=20.0)
    for k, v in bus.items():
        n.buses[k] = v
    n.add("Load", "site", bus="hub", p_set=load)
    for i in range(engines):
        n.add(
            "Generator",
            f"engine_{i + 1}",
            bus="hub",
            carrier=carrier,
            p_nom=mw,
            p_nom_opt=mw,
        )
    n.generators["outage_rate_value"] = q
    n.generators["outage_rate_basis"] = "FOR"
    n.generators["mttr_hours"] = 20.0
    return n


def fleet(n):
    return assemble_fleet(n, loop_scope(n))


def hours(inputs, draws=400, seed=5):
    got = mc.mc_adequacy(inputs, draws=draws, max_draws=draws, seed=seed)
    return got["lole_hours"], got["lole_ci"]


# ── The values ─────────────────────────────────────────────────────────────


def test_good_case_is_the_dutch_mean_and_the_pressure_station():
    data, _code = G.failure_data(site(country="DE"))
    # 0.0064 x 176.1 min + 4 min a year = 5.127 min = 0.0855 h
    assert data.good.failures_per_year * data.good.hours_to_repair == pytest.approx(
        0.0855, abs=1e-4
    )


@pytest.mark.parametrize(
    "code, hours_a_year",
    # Highest rate x longest hours + 4 min of the pressure station.
    [
        ("DE", 0.0334 * 21.4 + 4 / 60),
        ("de ", 0.0334 * 21.4 + 4 / 60),
        ("NL", 0.0084 * 8.7 + 4 / 60),
        ("GE", 0.56 * 16.5 + 4 / 60),
        ("ES", 0.56 * 16.5 + 4 / 60),  # no figure: the worst counted country
        ("", 0.56 * 16.5 + 4 / 60),
    ],
)
def test_bad_case_by_country(code, hours_a_year):
    data, _code = G.failure_data(site(country=code))
    assert data.bad.failures_per_year * data.bad.hours_to_repair == pytest.approx(
        hours_a_year
    )


def test_every_country_makes_a_range_and_names_its_source():
    for code, (name, _end) in G._COUNTRIES.items():
        data, _code = G.failure_data(site(country=code))
        assert name in G.bad_source(data.bad)


def test_typed_numbers_win():
    n = site(country="DE", gas_outages_per_year=2.0, gas_outage_hours=5.0)
    assert G.failure_data(n) == (End(2.0, 5.0), "")
    line = G.line_of(fleet(n))
    assert (line.q, line.mttr_hours, line.range) == (
        pytest.approx(10 / 8760),
        5.0,
        None,
    )


def test_different_countries_on_one_site_count_as_not_set():
    n = site(2, country="DE")
    n.add("Bus", "second", carrier="AC", country="NL")
    n.generators.loc["engine_2", "bus"] = "second"
    assert G.country(n) == ""


# ── The simulation ─────────────────────────────────────────────────────────


def test_one_engine_and_the_line():
    n = site(gas_outages_per_year=30.0, gas_outage_hours=14.6)  # out 5 % of the year
    got, (low, high) = hours(fleet(n))
    want = H * (1 - 0.95 * 0.95)  # 854.1 h
    assert low <= want <= high
    assert got == pytest.approx(want, rel=0.02)


def test_two_engines_and_the_line():
    n = site(2, gas_outages_per_year=30.0, gas_outage_hours=14.6)
    got, (low, high) = hours(fleet(n))
    want = H * (1 - 0.95 * (1 - 0.05**2))  # 458.8 h; without the line 21.9 h
    assert low <= want <= high
    assert got == pytest.approx(want, rel=0.04)


def test_a_site_without_gas_keeps_its_fleet_and_its_draws():
    n = site(2, carrier="diesel", country="DE")
    assert fleet(n).common_cause == ()


def test_the_other_machines_draw_the_same_beside_the_line():
    n = site(3, gas_outages_per_year=30.0, gas_outage_hours=14.6)
    n.generators.loc["engine_2", "carrier"] = "diesel"
    inputs = fleet(n)
    without = dataclasses.replace(inputs, common_cause=())
    kw = dict(H=H, draws=3, seed=1, periods=inputs.periods)
    a = mc.sample_unit_states(inputs.units, common_cause=inputs.common_cause, **kw)
    b = mc.sample_unit_states(without.units, **kw)
    assert np.array_equal(a[1], b[1])  # the diesel engine
    up = mc.sample_unit_states(
        (dataclasses.replace(inputs.units[0], q=0.0), *inputs.units[1:]),
        common_cause=inputs.common_cause,
        **kw,
    )[0]
    # Each gas engine is up when it is up by itself and the line is.
    assert np.array_equal(a[0], b[0] & up) and np.array_equal(a[2], b[2] & up)
    assert not up.all()


def test_a_group_on_the_gas_supply_replaces_the_line_for_its_members():
    inputs = fleet(site(3, country="DE"))
    grouped = mc_inputs(
        inputs, [CommonCauseGroup("fuel", "gas_supply", ("engine_1", "engine_2"), 0.1)]
    )
    assert [e.name for e in grouped.common_cause] == ["fuel", G.NAME]
    assert G.line_of(grouped).members == (2,)
    everyone = mc_inputs(
        inputs,
        [
            CommonCauseGroup(
                "fuel", "gas_supply", ("engine_1", "engine_2", "engine_3"), 0.1
            )
        ],
    )
    assert G.line_of(everyone) is None


def test_a_group_of_another_kind_and_the_line_both_stop_their_machines():
    n = site(2, q=0.05, gas_outages_per_year=30.0, gas_outage_hours=14.6)
    inputs = mc_inputs(
        fleet(n),
        [CommonCauseGroup("board", "shared_switchgear", ("engine_1", "engine_2"), 0.9)],
    )
    assert G.line_of(inputs).members == (0, 1)
    got, (low, high) = hours(inputs, draws=2000)
    failed = (
        0.05 / 0.95
    )  # failures an hour x 20 h of one engine: 90 % with the board, 10 % by itself
    board, alone = 0.9 * failed / (1 + 0.9 * failed), 0.1 * failed / (1 + 0.1 * failed)
    want = H * (1 - 0.95 * (1 - board) * (1 - alone**2))
    assert low <= want <= high
    assert got == pytest.approx(want, rel=0.03)


# ── The contract ───────────────────────────────────────────────────────────


def test_without_gas_the_other_machines_keep_their_place():
    n = site(2, gas_supply_can_be_cut="yes")
    n.add(
        "Generator",
        "diesel",
        bus="hub",
        carrier="diesel",
        p_nom=1.0,
        p_nom_opt=1.0,
        outage_rate_value=0.05,
        outage_rate_basis="FOR",
        mttr_hours=20.0,
    )
    inputs = fleet(G.without_gas(n))
    assert [u.name for u in inputs.units] == [
        "engine_1",
        "engine_2",
        "diesel",
    ]  # each keeps its place
    got, (low, high) = hours(inputs)
    assert low <= H * 0.05 <= high
    assert got == pytest.approx(H * 0.05, rel=0.04)


def test_a_network_that_was_just_solved_is_judged_without_gas_too():
    n = site(1)
    n.generators["marginal_cost"] = 1.0
    n.optimize(solver_name="highs")
    assert n.model.solver_model is not None  # PyPSA refuses to copy it like this
    assert np.allclose(fleet(G.without_gas(n)).residual, 1.0)


def test_without_gas_an_engine_without_failure_data_gives_nothing_either():
    n = site(1, carrier="biogas", gas_supply_can_be_cut="yes", q=float("nan"))
    assert np.allclose(fleet(G.without_gas(n)).residual, 1.0)


@pytest.mark.parametrize(
    "said, want", [("yes", "yes"), ("no", "no"), ("", ""), (float("nan"), "")]
)
def test_what_is_stated_of_the_contract(said, want):
    assert G.contract(site(gas_supply_can_be_cut=said), "hub") == want


def test_only_the_machines_of_the_site_and_of_that_contract_are_left_out():
    n = site(3, country="DE")
    for bus, said in (("firm", "no"), ("grid_side", "yes")):
        n.add("Bus", bus, carrier="AC", gas_supply_can_be_cut=said, country="DE")
    n.generators.loc["engine_2", "bus"], n.generators.loc["engine_3", "bus"] = (
        "firm",
        "grid_side",
    )
    n.buses["eh_poc"] = n.buses.index == "hub"  # a site of several buses
    dry = G.without_gas(n, ["hub", "firm"])
    assert list(dry.generators_t.p_max_pu.columns) == ["engine_1"]
    assert G.in_doubt(n, fleet(n), ["hub", "firm"]) == {"engine_1": ""}
    assert G.in_doubt(n, fleet(n)) == {"engine_1": "", "engine_3": "yes"}
    assert G.without_gas(n, ["firm"]) is n


# ── One line per site ──────────────────────────────────────────────────────


def test_a_plant_on_the_grid_side_is_not_on_the_line():
    """Two engines on the site, one plant in the grid beyond the connection: the line stops only the two."""
    n = site(3)
    n.add("Bus", "grid", carrier="AC")
    n.generators.loc["engine_3", "bus"] = "grid"
    n.add("Link", "import", bus0="grid", bus1="hub", p_nom=1.0, carrier="AC")
    n.links["eh_role"] = "grid_import"
    inputs = fleet(n)
    (line,) = inputs.common_cause
    assert [inputs.units[i].name for i in line.members] == ["engine_1", "engine_2"]
    assert G.state(n)["machines"] == ["engine_1", "engine_2"]


@pytest.mark.parametrize(
    ("builder", "why"),
    [
        ("build_3bus", "is part of a power grid, not of a site."),
        ("build_ieee14", "“Gas 2” and “Gas 3” don't stand on one site."),
    ],
)
def test_the_gas_plants_of_a_power_grid_share_no_line(builder, why):
    from project_templates import _build
    from services.adequacy.loop_feeders import snapshot

    n = getattr(_build, builder)()
    inputs = fleet(n)
    assert inputs.common_cause == () and G.in_doubt(n, inputs) == {}
    (text,) = G.notes(n, inputs)
    assert text.startswith("A failure of the gas supply is not counted, because “")
    assert text.endswith(why)
    assert G.capacity_table_note(n, inputs.units) == text[:-1]
    assert G.state(n)["machines"] == []
    assert snapshot(n).inputs.fleet_notes[-1] == text


@pytest.mark.parametrize("mark", ["none", "eh_poc", "eh_critical", "line"])
def test_what_makes_a_network_one_site(mark):
    """Without a mark: all machines on gas at one electrical bus, and no Line between two electrical buses."""
    n = site(2)
    n.add("Bus", "hall", carrier="AC", v_nom=20.0)
    if mark in ("eh_poc", "eh_critical"):
        n.generators.loc["engine_2", "bus"] = "hall"
        assert not G.one_site(n)
        n.buses[mark] = n.buses.index == "hub"
    elif mark == "line":
        n.add("Line", "cable", bus0="hub", bus1="hall", s_nom=1.0, x=0.1)
    assert G.one_site(n) is (mark != "line")


# ── What the result says ───────────────────────────────────────────────────


def said(n):
    return G.notes(n, fleet(n))


@pytest.mark.parametrize("how", ["not built", "switched off"])
def test_an_engine_that_is_not_there_is_not_named(how):
    n = site(1, q=float("nan"))
    if how == "not built":
        n.generators.loc["engine_1", ["p_nom_extendable", "p_nom_opt"]] = (True, 0.0)
    else:
        n.generators.loc["engine_1", "active"] = False
    assert said(n) == []
    assert G.capacity_table_note(n, fleet(n).units) is None


def test_the_result_names_what_is_not_stated():
    lines = said(site())
    assert lines == [
        "The country of the site is not set, so the bad case counts 9.3 h a year without gas. Set the country under Gas "
        "supply.",
        "Extreme cold and a gas shortage are not counted, so the real shortfall can be higher.",
        "It is not stated whether the supplier may cut the gas. This result assumes not, so the real shortfall can be "
        "higher. State it under Gas supply.",
    ]


def test_the_result_of_a_stated_site():
    assert said(site(country="DE", gas_supply_can_be_cut="no")) == [
        "Extreme cold and a gas shortage are not counted, so the real shortfall can be higher."
    ]
    assert said(site(country="ES", gas_supply_can_be_cut="no"))[0] == (
        "There is no published figure for the country of the site, so the bad case counts 9.3 h a year without gas."
    )
    assert said(site(2, country="DE", gas_supply_can_be_cut="yes"))[0] == (
        "The hours without electricity and the energy, cost and CO₂ shown are those of a year in which the gas flows."
    )
    assert said(site(carrier="diesel")) == []


def test_an_engine_without_failure_data_is_outside_the_line_and_the_result_says_so():
    lines = said(
        site(
            1,
            carrier="biogas",
            q=float("nan"),
            country="DE",
            gas_supply_can_be_cut="no",
        )
    )
    assert lines == [
        "A failure of the gas supply line is not counted. It would stop “engine_1”, so the real shortfall can be higher."
    ]


# ── The study and the reliability check ────────────────────────────────────


def _study(target, *, diesel=False, **bus):
    from tests.test_energy_hub_mc_certify import _cert, _cert_network, _pack, _run

    n = _cert_network(units=1, unit_mw=100.0, load_mw=100.0, hours=H)
    n.generators["outage_rate_value"], n.generators["outage_rate_basis"] = 0.0, "FOR"
    n.generators["mttr_hours"] = 10.0
    n.buses = n.buses.drop(columns=[G.RATE_COL, G.HOURS_COL, G.CONTRACT_COL])
    if diesel:
        n.add("Carrier", "diesel")
        n.add(
            "Generator",
            "diesel",
            bus="hub",
            carrier="diesel",
            p_nom=100.0,
            marginal_cost=500.0,
            outage_rate_value=0.0,
            outage_rate_basis="FOR",
            mttr_hours=10.0,
        )
    for k, v in bus.items():
        n.buses[k] = v
    return _cert(_run(n, _pack(target=target))).payload


def test_entering_the_country_changes_the_verdict():
    """The engine itself never fails: 0.78 h a year without gas in Germany's bad case, 9.3 where no country is set."""
    unknown = _study(3.0, gas_supply_can_be_cut="no")
    assert unknown["verdict"] == "inconclusive"
    assert unknown["assumed_ranges"]["deciding"] == [[G.NAME]]
    low, high = unknown["assumed_ranges"]["bad_case"]["lole_ci_h_per_year"]
    assert low <= 0.56 * 16.5 + 4 / 60 <= high
    germany = _study(3.0, country="DE", gas_supply_can_be_cut="no")
    assert germany["verdict"] == "pass"
    [unit] = germany["assumed_ranges"]["units"]
    assert unit["label"] == "Gas supply line" and "Germany" in unit["bad"]["source"]


def test_a_goal_reached_only_with_gas_is_not_decided_where_the_supplier_may_cut_it():
    payload = _study(3.0, country="DE", gas_supply_can_be_cut="yes")
    assert (payload["verdict"], payload["confident"]) == ("inconclusive", False)
    why = payload["no_failure_data"]
    assert (why["cause"], why["holds"], why["names"]) == (G.KEY, True, ["local0"])
    assert why["without_gas_h_per_year"] == pytest.approx(
        H
    )  # nothing else feeds the load
    assert why["text"].startswith(
        "Not decided. The supplier may cut the gas. With gas the load is without electricity "
    )
    assert (
        "in a year without any gas 8,760 h. A contract that rules out cuts"
        in why["text"]
    )


def test_a_goal_reached_only_with_gas_is_reached_on_a_condition_where_nobody_said():
    payload = _study(3.0, country="DE")
    assert (payload["verdict"], payload["confident"]) == ("inconclusive", False)
    text = payload["no_failure_data"]["text"]
    assert text.startswith(
        "Reached, if the gas supply is firm (assumed, not answered). With gas "
    )
    assert G.UNSTATED not in payload["not_counted"]


@pytest.mark.parametrize(
    ("contract", "title"),
    [
        ("yes", "Certification not decided: it depends on the gas supply"),
        ("", "Reached, if the gas supply is firm"),
    ],
)
def test_the_finding_and_the_summary_use_the_short_verdict(contract, title):
    """The owner's words where nobody answered; "not decided" stays for a supplier who may cut the gas."""
    from services.adequacy.eh_review import review_report

    payload = _study(3.0, country="DE", gas_supply_can_be_cut=contract)
    review = review_report({"sections": {"certification": {"status": "ok", "payload": payload}}})  # fmt: skip
    [found] = [f for f in review["findings"] if f["id"] == "certification_inconclusive"]
    assert found["title"] == title
    assert review["summary"].get("reached_if") == (None if contract else title)


@pytest.mark.parametrize("said_of_contract", ["yes", ""])
def test_a_goal_reached_without_gas_too_is_reached(said_of_contract):
    """A diesel engine that never fails carries the load alone."""
    payload = _study(3.0, diesel=True, gas_supply_can_be_cut=said_of_contract)
    assert payload["verdict"] == "pass" and "no_failure_data" not in payload
    assert "Reached, also without gas." in payload["not_counted"]
    assert G.UNSTATED not in payload["not_counted"]


def test_a_goal_missed_with_gas_is_not_judged_without():
    payload = _study(
        0.05,
        gas_supply_can_be_cut="yes",
        gas_outages_per_year=30.0,
        gas_outage_hours=14.6,
    )
    assert payload["verdict"] == "fail" and "no_failure_data" not in payload


def test_the_line_beside_an_import_that_the_two_area_simulation_draws():
    """The engine never fails; without electricity only while both the gas (5 %) and the import (10 %) are out."""
    from services.adequacy import mc_zonal as Z
    from services.adequacy.copt import CoptUnit

    hub = fleet(site(1, q=0.0, gas_outages_per_year=30.0, gas_outage_hours=14.6))
    link = CoptUnit("link:import", 1.0, 0.1, 10.0)
    hub = dataclasses.replace(hub, units=(*hub.units, link))
    area = Z.GridArea(None, (1,), np.zeros(H), np.ones(H))
    got = Z.zonal_mc_adequacy(
        Z.ZonalInputs(hub, (area,)), draws=1000, max_draws=1000, seed=3
    )
    low, high = got["lole_ci"]
    assert low <= H * 0.05 * 0.1 <= high
    assert got["lole_hours"] == pytest.approx(43.8, rel=0.1)


def _two_boards(contract):
    """One engine on gas that never fails, and a second board on a cable: no mark of a site, so no shared line."""
    n = site(1, q=0.0, gas_supply_can_be_cut=contract)
    n.add("Bus", "hall", carrier="AC", v_nom=20.0)
    n.add("Line", "cable", bus0="hub", bus1="hall", s_nom=1.0, x=0.1)
    assert not G.one_site(n)
    return n


def test_a_stated_contract_counts_on_every_network():
    n = _two_boards("yes")
    inputs = fleet(n)
    assert G.in_doubt(n, inputs) == {"engine_1": "yes"}
    dry = G.without_gas(n)
    assert (dry.generators_t.p_max_pu["engine_1"] == 0.0).all()
    assert _loop_goal(n)["verdict"] == "miss"
    assert G.notes(n, inputs)[0] == G.GAS_FLOWS
    # The unanswered question and the line stay limited to one site.
    n = _two_boards("")
    assert G.in_doubt(n, fleet(n)) == {} and fleet(n).common_cause == ()


def test_the_study_holds_a_stated_contract_against_a_goal_on_every_network(monkeypatch):
    monkeypatch.setattr(G, "one_site", lambda *_a, **_k: False)
    payload = _study(3.0, gas_supply_can_be_cut="yes")
    assert payload["verdict"] == "inconclusive"
    assert payload["no_failure_data"]["text"].startswith("Not decided. The supplier")


def test_a_second_run_without_a_figure_does_not_read_as_a_missed_goal():
    for contract in ("yes", ""):
        text = G.held({"engine_1": contract}, 1.2, None)["text"]
        assert "The year without gas could not be calculated." in text
        assert "missed" not in text


def test_a_stopped_second_run_says_that_it_gave_no_figure():
    """The real path: ``once`` ends the second run without a certification."""
    from types import SimpleNamespace

    from services.adequacy import range_certificate as RC

    n = site(1, q=0.0, country="DE", gas_supply_can_be_cut="yes")
    st = SimpleNamespace(network=n, aborted=False, sections={}, fixed_plan=None)
    frozen = SimpleNamespace(mc_inputs=fleet(n), zonal_inputs=None)

    def once(case):
        case.aborted = True
        case.sections["certification"] = ("aborted", None, "stopped")

    payload = {"horizon_years": 1.0, "lole_h_per_horizon": 1.2, "not_counted": []}
    why = RC._only_with_gas(st, once, lambda _st: ({"hub_buses": ["hub"]}, frozen), payload)  # fmt: skip
    assert st.aborted and why["without_gas_h_per_year"] is None
    assert "The year without gas could not be calculated." in why["text"]


def test_a_record_that_leaves_no_hour_with_gas_does_not_count_and_the_result_says_so():
    n = site(1, country="DE", gas_supply_can_be_cut="no", gas_outages_per_year=400.0, gas_outage_hours=24.0)  # fmt: skip
    assert said(n)[0] == G.IMPOSSIBLE
    assert G.ranged(fleet(n))  # the country's range takes its place
    assert G.typed(n, ["hub"]) is None


# ── The sizing loops ───────────────────────────────────────────────────────


def _loop_goal(n, target=3.0):
    from services.adequacy.enough_draws import draw_plan
    from services.adequacy.loop_feeders import snapshot

    plan = snapshot(n)
    return draw_plan(
        lambda hub, _areas, **kw: mc.mc_adequacy(hub, **kw),
        plan.inputs,
        target,
        seed=1,
        feeders=plan,
    )["goal"]


def test_a_loop_never_counts_gas_that_the_supplier_may_cut():
    n = site(1, q=0.0, country="DE", gas_supply_can_be_cut="yes")
    assert _loop_goal(n)["verdict"] == "miss"


def test_a_loop_does_not_end_on_met_while_nobody_said_whether_the_gas_may_be_cut():
    n = site(1, q=0.0, country="DE")
    goal = _loop_goal(n)
    assert (goal["verdict"], goal["confident"]) == ("not_confident", False)
    assert goal["without_gas_h"] == pytest.approx(H)
    from services.adequacy.lole_verdict import goal_fields, not_confident_copy
    from services.run_gates import _not_confident_words

    mc_block = {"goal": goal, "lole_ci": goal["range_h"], "lole_hours": 0.0}
    text = not_confident_copy(mc_block, 3.0, "a reserve margin of 10%")
    assert text.startswith(
        "Reached, if the gas supply is firm: the plan at a reserve margin of 10% then meets the goal of at most 3 h of "
        "shortfall. Without gas it is short for 8,760 h."
    )
    # The record the screens, the gate and the run list read.
    record = goal_fields({"mc": mc_block}, None)
    assert record["reached_if"] == "Reached, if the gas supply is firm"
    assert _not_confident_words({**record, "draws_limit": 256_000}).startswith(
        "Reached, if the gas supply is firm: the loop's nearest plan meets the goal only then, so the rule is not evaluated"
    )
    n.buses["gas_supply_can_be_cut"] = "no"
    assert _loop_goal(n)["verdict"] == "pass"


def test_a_loop_ends_on_met_where_the_plan_reaches_the_goal_without_gas():
    n = site(1, q=0.0, country="DE")
    n.add("Generator", "diesel", bus="hub", carrier="diesel", p_nom=1.0, p_nom_opt=1.0,
          outage_rate_value=0.0, outage_rate_basis="FOR", mttr_hours=20.0)  # fmt: skip
    assert _loop_goal(n)["verdict"] == "pass"


@pytest.mark.parametrize("grows", [True, False])
def test_a_loop_without_a_plan_says_that_it_counts_such_gas_as_nothing(grows):
    from services.adequacy.loop_feeders import snapshot, without_a_plan

    n = site(2, country="DE", gas_supply_can_be_cut="yes")
    n.generators["p_nom_extendable"] = grows
    plan = snapshot(n)
    text = without_a_plan("unreachable", plan)
    assert text.startswith(
        " The supplier may cut the gas, so “engine_1” and “engine_2” count as nothing here, "
    )
    assert ("Set their maximum to 0" in text) is grows
    assert "offer supply that needs no gas" in text.lower()
    assert without_a_plan("met", plan) == without_a_plan("aborted", plan) == ""
    n.buses["gas_supply_can_be_cut"] = "no"
    assert without_a_plan("unreachable", snapshot(n)) == ""


def test_a_loop_without_a_plan_names_a_single_machine_as_one():
    n = site(1, country="DE", gas_supply_can_be_cut="yes")
    n.generators["p_nom_extendable"] = True
    assert G.not_counted_in_a_loop(n) == (
        "The supplier may cut the gas, so “engine_1” counts as nothing here, but the plan still buys it. Set its "
        "maximum to 0, or offer supply that needs no gas."
    )


@pytest.mark.parametrize("worst_first", [True, False])
def test_the_worst_of_two_records_counts(worst_first):
    """1 failure of 100 h a year is out longer than 4 of 5 h, whichever bus holds it."""
    n = _two_boards("no")
    records = [(1.0, 100.0), (4.0, 5.0)]
    n.buses[["gas_outages_per_year", "gas_outage_hours"]] = (
        records if worst_first else records[::-1]
    )
    assert G.typed(n, ["hub", "hall"]) == G.End(1.0, 100.0)


def test_what_nobody_stated_of_the_gas_supply_is_listed_to_check():
    from services.adequacy.run_assumptions import gas_supply_rows

    keys = lambda **bus: [r["key"] for r in gas_supply_rows(site(1, **bus))]  # noqa: E731
    assert keys() == ["gas_contract", "gas_country"]
    assert keys(country="DE", gas_supply_can_be_cut="no") == []
    # The site's own record takes the country's place.
    assert (
        keys(
            gas_supply_can_be_cut="yes", gas_outages_per_year=1.0, gas_outage_hours=5.0
        )
        == []
    )
    assert gas_supply_rows(site(1, carrier="diesel")) == []
    [_contract, where] = gas_supply_rows(site(1))
    assert where["field"] == "gas_supply" and where["section"] == "connection"
    assert (
        "9.3 h a year without gas" in where["reason"]
    )  # 0.56 × 16.5 h + 1/32 × 2.13 h


def test_what_differs_between_the_buses_is_listed_as_different_not_as_unset():
    from services.adequacy.run_assumptions import gas_supply_rows

    n = site(2)
    n.add("Bus", "hall", carrier="AC", v_nom=20.0, eh_critical=True)
    n.generators.loc["engine_2", "bus"] = "hall"
    for col, values in (("gas_supply_can_be_cut", ("yes", "no")), ("country", ("DE", "NL"))):  # fmt: skip
        n.buses.loc[["hub", "hall"], col] = values
    [cut, where] = gas_supply_rows(n)
    assert cut["shown"] == "different answers are set on the buses of this site"
    assert where["shown"] == "different countries are set on the buses of this site"
    # Two records that differ: the worst counts, so the country is not asked for.
    n.buses.loc[["hub", "hall"], "gas_outages_per_year"] = (1.0, 2.0)
    n.buses.loc[["hub", "hall"], "gas_outage_hours"] = (5.0, 5.0)
    assert G.state(n)["good"] is None
    assert [r["key"] for r in gas_supply_rows(n)] == ["gas_contract"]


def test_the_capacity_table_says_that_it_leaves_the_line_out():
    n = site(2)
    assert G.capacity_table_note(n, fleet(n).units) == (
        "This table does not hold a failure of the gas supply line, which would stop “engine_1” and “engine_2” at once, "
        "so the real shortfall can be higher"
    )
    n = site(1, carrier="diesel")
    assert G.capacity_table_note(n, fleet(n).units) is None


def test_the_assumed_failure_data_do_not_say_reached_beside_a_goal_that_gas_decides(
    client, install_network
):
    """Expert's check: both cases reach the goal while the gas flows, and nobody said whether it may be cut."""
    from tests.test_adequacy_mc_endpoint import _poll, _set_goal

    n = site(2)
    n.generators[["outage_rate_value", "mttr_hours"]] = float("nan")
    n.generators["outage_range"] = "battery"
    install_network(n)
    _set_goal(target_lole_h=500.0)
    r = client.post("/api/results/mc", json={"draws": 300, "seed": 1})
    assert r.status_code == 200, r.text
    result = _poll(client)["result"]
    said = result["assumed_ranges"]
    assert said["bad_case"]["lole_h_per_year"] < 500.0
    assert result["goal"]["verdict"] == "not_confident"
    assert result["no_failure_data"]["cause"] == G.KEY
    assert said["text"] is None and said["figure"]


def test_the_capacity_table_leaves_nothing_out_where_the_gas_never_fails():
    n = site(2)
    assert "a failure of the gas supply line" in G.capacity_table_note(
        n, fleet(n).units
    )
    n.buses[G.RATE_COL], n.buses[G.HOURS_COL] = 0.0, 1.0
    assert G.capacity_table_note(n, fleet(n).units) is None
