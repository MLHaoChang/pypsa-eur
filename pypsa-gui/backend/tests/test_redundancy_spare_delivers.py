# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""A spare unit of a redundancy option can bring power to the site (E4-18)."""

from __future__ import annotations

import queue
import threading

import pandas as pd
import pypsa
import pytest

from project_templates import eh_templates as T
from services.adequacy import redundancy as R
from services.solver_service import SolverConfig


def _short_site(plant=90.0) -> pypsa.Network:
    """100 MW of load with ``plant`` MW of supply, one day standing for a year."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=24, freq="h"))
    n.snapshot_weightings.loc[:, :] = 365.0
    n.add("Bus", "b", carrier="AC")
    n.add("Load", "l", bus="b", p_set=100.0)
    n.add("Generator", "plant", bus="b", carrier="gas", p_nom=plant, marginal_cost=10.0)
    return n


def _compare(n, *scenarios):
    table = R.compare_redundancy_scenarios(
        n,
        SolverConfig(voll=3000.0, ens_cap_permyriad=1.0),
        lock=threading.Lock(),
        stop_event=threading.Event(),
        log_queue=queue.SimpleQueue(),
        scenarios=scenarios,
    )
    return table, {o["scenario_id"]: o for o in table["options"]}


def _reason(n):
    _, record = R.apply_redundancy_scenario(n, "n1_conversion")
    assert record["not_applicable"] is True and record["applied"] == []
    return record["not_applicable_reason"]


UNPRICED = "{} has no investment cost, so a larger one cannot be compared: enter its capital cost in the model"


def _with_link(n, *, bus0, bus1, name="fc", role="eh_conversion", **kw):
    n.add(
        "Link",
        name,
        bus0=bus0,
        bus1=bus1,
        carrier="H2",
        **{"p_nom": 4.0, "efficiency": 0.5, "capital_cost": 1e5, **kw},
    )
    n.links["eh_role"] = role
    return n


@pytest.mark.live_solve
def test_the_spare_conversion_path_meets_the_target_on_a_short_site():
    table, by_id = _compare(_short_site(), "base", "n1_conversion")
    assert by_id["base"]["meets_target"] is not True
    spare = by_id["n1_conversion"]
    assert spare["meets_target"] is True
    assert table["selection"]["selected_id"] == "n1_conversion"


def test_the_spare_path_runs_to_the_load_and_covers_the_missing_power():
    n = _short_site()
    _, record = R.apply_redundancy_scenario(n, "n1_conversion")
    n.optimize(solver_name="highs", log_to_console=False)
    # 10 MW missing at the load is 10 / 0.95 MW at the link's input.
    assert n.links.at["eh_spare_conversion", "p_nom_opt"] == pytest.approx(10 / 0.95)
    assert -n.links_t.p1["eh_spare_conversion"].to_numpy() == pytest.approx([10.0] * 24)
    row = next(a for a in record["applied"] if a["component"] == "Link")
    assert (row["bus0"], row["bus1"]) == ("eh_n1_conv_bus", "b")


def test_a_short_microgrid_is_covered_by_the_spare_path():
    n = T.BUILDERS["eh_microgrid"]()
    n.set_snapshots(n.snapshots[:48])
    n.generators.loc[n.generators.p_nom_extendable, "p_nom_extendable"] = False
    n.generators["p_nom"] = 0.0
    n.storage_units["p_nom_extendable"] = False
    n.storage_units["p_nom"] = 0.0
    R.apply_redundancy_scenario(n, "n1_conversion")
    status, condition = n.optimize(solver_name="highs", log_to_console=False)
    assert (status, condition) == ("ok", "optimal")
    assert n.links.at["eh_spare_conversion", "p_nom_opt"] > 0


# ── a conversion link of the site's own ───────────────────────────────────


def test_an_electrolyser_cannot_back_the_site_up():
    n = _short_site()
    n.add("Bus", "h2", carrier="H2")
    _with_link(n, bus0="b", bus1="h2", name="electrolyser")
    before = n.links.copy()
    assert _reason(n) == (
        "no conversion unit of this site delivers power to its load "
        "(electrolyser), so a larger one cannot back it up"
    )
    pd.testing.assert_frame_equal(n.links, before)


def test_the_hydrogen_hub_reads_its_fuel_cell_not_its_electrolyser():
    # It can already be built larger than the option would allow.
    assert _reason(T.BUILDERS["eh_h2_hub"]()) == (
        "fuel_cell can already grow to 80 MW here, and this option would allow 60 MW"
    )
    # On the staged hub it is fixed, so its 80 MW limit is no headroom.
    assert _reason(T.BUILDERS["eh_h2_hub_staged"]()) == UNPRICED.format("fuel_cell")


def test_a_standing_unit_grows_past_a_limit_it_never_had():
    """A fixed unit's ``p_nom_max`` says nothing: 10 MW may grow to 60."""
    n = T.BUILDERS["eh_h2_hub_staged"]()
    n.links.at["fuel_cell", "capital_cost"] = 1e5
    assert n.links.at["fuel_cell", "p_nom_max"] == 80.0
    _, record = R.apply_redundancy_scenario(n, "n1_conversion")
    (row,) = record["applied"]
    assert (row["name"], row["new_p_nom_max"]) == ("fuel_cell", 60.0)
    assert n.links.at["fuel_cell", "p_nom_min"] == 10.0


@pytest.mark.live_solve
def test_a_standing_unit_is_enlarged_never_left_out():
    n = _short_site(plant=120.0)  # nothing is missing
    n.add("Bus", "h2", carrier="H2")
    n.add("Generator", "h2", bus="h2", carrier="H2", p_nom=200.0, marginal_cost=60.0)
    _with_link(n, bus0="h2", bus1="b", capital_cost=1e5)
    _, by_id = _compare(n, "base", "n1_conversion")
    costs = {k: o["cost_at_target_eur"] for k, o in by_id.items()}
    assert costs["n1_conversion"] == pytest.approx(costs["base"])
    assert by_id["n1_conversion"]["cost_note"] is None  # it has a price


def test_a_unit_without_a_price_is_not_enlarged():
    """The pre-flight check refuses it: the solve could build it for nothing."""
    n = _short_site()
    n.add("Bus", "h2", carrier="H2")
    _with_link(n, bus0="h2", bus1="b", capital_cost=0.0)
    before = n.links.copy()
    assert _reason(n) == UNPRICED.format("fc")
    pd.testing.assert_frame_equal(n.links, before)
    n.links["overnight_cost"] = 1e6  # a price of either kind will do
    _, record = R.apply_redundancy_scenario(n, "n1_conversion")
    assert [a["name"] for a in record["applied"]] == ["fc"]


def test_a_fuel_cell_beside_an_electrolyser_is_the_one_enlarged():
    n = _short_site()
    n.add("Bus", "h2", carrier="H2")
    _with_link(n, bus0="b", bus1="h2", name="electrolyser")
    _with_link(n, bus0="h2", bus1="b", name="fc")
    _, record = R.apply_redundancy_scenario(n, "n1_conversion")
    assert [a["name"] for a in record["applied"]] == ["fc"]


def _behind(n, how):
    """The load moves behind its own transformer, line or feeder link."""
    n.add("Bus", "it", carrier="AC", v_nom=1.0)
    n.loads.at["l", "bus"] = "it"
    if how == "transformer":
        n.add("Transformer", "x", bus0="b", bus1="it", s_nom=200.0, x=0.1)
    elif how == "line, drawn the other way":
        n.add("Line", "x", bus0="it", bus1="b", s_nom=200.0, x=0.1)
    elif how == "reversible link, drawn the other way":
        n.add("Link", "x", bus0="it", bus1="b", p_nom=200.0, p_min_pu=-1.0)
    else:
        n.add("Link", "x", bus0="b", bus1="it", p_nom=200.0)
    return n


@pytest.mark.parametrize(
    "how",
    [
        "transformer",
        "line, drawn the other way",
        "reversible link, drawn the other way",
        "link",
    ],
)
def test_a_unit_on_the_sites_other_bus_delivers_to_the_load(how):
    n = _behind(_short_site(), how)
    n.add("Bus", "h2", carrier="H2")
    _with_link(n, bus0="h2", bus1="b")
    n.links.loc[n.links.index != "fc", "eh_role"] = ""
    _, record = R.apply_redundancy_scenario(n, "n1_conversion")
    assert [a["name"] for a in record["applied"]] == ["fc"]


@pytest.mark.parametrize(
    "cut", ["active", "p_max_pu", "direction", "line", "transformer"]
)
def test_a_unit_whose_way_to_the_load_is_cut_does_not(cut):
    how = {"line": "line, drawn the other way", "transformer": cut}.get(cut, "link")
    n = _behind(_short_site(), how)
    if cut in ("line", "transformer"):
        getattr(n, f"{cut}s")["active"] = False
    elif cut == "active":
        n.links["active"] = False
    elif cut == "p_max_pu":
        n.links["p_max_pu"] = 0.0
    else:
        n.links.loc["x", ["bus0", "bus1"]] = ["it", "b"]
    n.add("Bus", "h2", carrier="H2")
    _with_link(n, bus0="h2", bus1="b")
    n.links.loc[n.links.index != "fc", "eh_role"] = ""
    assert "(fc)" in _reason(n)


def test_a_way_that_opens_by_the_hour_is_open():
    n = _behind(_short_site(), "link")
    n.links["p_max_pu"] = 0.0  # the hourly values below rule
    n.links_t.p_max_pu["x"] = 1.0
    n.add("Bus", "h2", carrier="H2")
    _with_link(n, bus0="h2", bus1="b")
    n.links.loc["x", "eh_role"] = ""
    _, record = R.apply_redundancy_scenario(n, "n1_conversion")
    assert [a["name"] for a in record["applied"]] == ["fc"]


def test_a_second_output_counts_only_when_it_delivers():
    def chp(efficiency2):
        n = _short_site()
        n.add("Bus", "h2", carrier="H2")
        n.add("Bus", "heat", carrier="heat")
        return _with_link(n, bus0="h2", bus1="heat", bus2="b", efficiency2=efficiency2)

    _, record = R.apply_redundancy_scenario(chp(0.4), "n1_conversion")
    assert [a["name"] for a in record["applied"]] == ["fc"]
    assert "(fc)" in _reason(chp(-0.1))  # it draws power at the site


# ── the supply behind the spare link is not paid for ──────────────────────

UNPAID = (
    "the cost leaves out the 50 MW supply behind it. "
    "Only that supply's running cost is counted."
)


@pytest.mark.live_solve
def test_the_option_and_its_section_say_the_supply_is_not_paid_for():
    from services.adequacy.eh_review import review_report

    table, by_id = _compare(_short_site(), "base", "n1_conversion", "n1_generation")
    assert by_id["n1_conversion"]["cost_note"] == UNPAID
    assert by_id["n1_generation"]["cost_note"] is None
    assert by_id["base"]["cost_note"] is None
    if table["selection"]["selected_id"] != "n1_conversion":
        table["selection"] = {"selected_id": "n1_conversion"}
    assert R.redundancy_section_status(table) == ("ok", f"Spare conversion: {UNPAID}")

    def said():
        report = {"sections": {"redundancy": {"status": "ok", "payload": table}}}
        found = review_report(report)["findings"]
        return [
            f["recommendation"] for f in found if f["id"] == "redundancy_unpaid_supply"
        ]

    assert said() == [f"Spare conversion: {UNPAID}"]
    table["selection"] = {"selected_id": "n1_generation"}
    assert R.redundancy_section_status(table) == ("ok", None)
    assert said() == []
    # A study without the table is reviewed all the same.
    for section in (None, {"status": "skipped", "payload": None}):
        review_report({"sections": {"redundancy": section}})


# ── cases the review found ────────────────────────────────────────────────


def _hydrogen_site(plant=90.0, **link):
    n = _short_site(plant)
    n.add("Bus", "h2", carrier="H2")
    n.add("Generator", "h2", bus="h2", carrier="H2", p_nom=200.0, marginal_cost=60.0)
    return _with_link(n, bus0="h2", bus1="b", **link)


def _raised(n):
    _, record = R.apply_redundancy_scenario(n, "n1_conversion")
    return record["applied"][-1]["name"]


def test_a_fixed_unit_keeps_its_installed_size_not_an_older_result():
    n = _hydrogen_site(p_nom=10.0)
    n.links.at["fc", "p_nom_opt"] = 4.0
    _, record = R.apply_redundancy_scenario(n, "n1_conversion")
    assert record["applied"][0]["base_mw"] == 10.0
    assert n.links.at["fc", "p_nom_min"] == 10.0
    assert n.links.at["fc", "p_nom_max"] == 60.0


def test_a_unit_that_is_switched_off_reads_as_removed():
    n = _hydrogen_site()
    assert _raised(n.copy()) == "fc"
    n.links.at["fc", "active"] = False
    assert _raised(n) == "eh_spare_conversion"


def test_of_two_units_the_one_with_a_cost_is_compared():
    n = _hydrogen_site(capital_cost=0.0)
    assert _reason(n.copy()) == UNPRICED.format("fc")
    n.add(
        "Link",
        "second",
        bus0="h2",
        bus1="b",
        carrier="H2",
        p_nom=4.0,
        efficiency=0.5,
        capital_cost=1e5,
    )
    n.links["eh_role"] = "eh_conversion"
    assert _raised(n) == "second"


@pytest.mark.parametrize("series", [False, True])
def test_a_unit_that_runs_both_ways_can_deliver_from_its_far_end(series):
    n = _short_site()
    n.add("Bus", "h2", carrier="H2")
    _with_link(n, bus0="b", bus1="h2")
    assert "delivers power" in _reason(n.copy())
    if series:
        n.links_t.p_min_pu["fc"] = [0.0] * 23 + [-1.0]
    else:
        n.links.at["fc", "p_min_pu"] = -1.0
    assert _raised(n) == "fc"


@pytest.mark.live_solve
def test_what_the_base_design_builds_anyway_is_not_added():
    n = _hydrogen_site(p_nom=0.0, p_nom_extendable=True, p_nom_max=30.0)
    table, by_id = _compare(n, "n1_conversion", "base")
    assert by_id["n1_conversion"]["added_mw"] == pytest.approx(0.0, abs=1e-6)
    assert "built_mw" not in by_id["n1_conversion"]
    assert table["selection"]["selected_id"] == "base"
    assert table["selection"]["note"].startswith("No option adds any equipment")


def test_power_does_not_reach_the_load_over_a_hydrogen_bus():
    n = _short_site()
    n.add("Bus", "h2", carrier="H2")
    _with_link(n, bus0="b", bus1="h2", name="both_ways", p_min_pu=-1.0)
    assert R._buses_that_reach(n, "b") == {"b"}
    _with_link(n, bus0="h2", bus1="b", name="other_way", p_min_pu=-1.0)
    assert R._buses_that_reach(n, "b") == {"b"}


def test_a_grid_link_with_a_conversion_carrier_is_no_conversion_unit():
    n = _short_site()
    n.add("Bus", "grid", carrier="AC")
    _with_link(n, bus0="grid", bus1="b", name="tie", role="grid_import")
    assert R._conversion_links(n) == []
