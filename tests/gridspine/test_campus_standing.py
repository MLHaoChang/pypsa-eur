# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""A switchgear board that stands is charged for the bays the design adds to it, not for itself."""

from __future__ import annotations

import copy
from types import SimpleNamespace

import pandas as pd
import pytest

from gridspine.ingest.campus import build_campus
from gridspine.schema.contracts import ContractError
from gridspine.static.campus_bays import MOST_NAMES
from gridspine.static.campus_board_notes import BoardNotes
from gridspine.static.campus_invest import (
    COST_COLUMNS,
    Need,
    _standing_candidates,
    open_candidates,
    select_assets,
)
from gridspine.static.campus_milp import _Problem, select_assets_milp
from gridspine.static.campus_standing import (
    added_bays,
    added_note,
    not_said,
    standing_feeders,
)
from tests.gridspine.test_campus import t
from tests.gridspine.test_campus_invest import (
    H7,
    PROFILE,
    WIDE,
    comp,
    crf,
    dark_hours,
    hourly,
    library,
    sg,
    tr,
    wide_cable_spec,
)

LIGHT = (2030, 7, {**H7, "DC_LOAD": -20.0}, {})
HEAVY = (2030, 7, {**H7, "DC_LOAD": -45.0}, {})
#: One bay a year: 1 % upkeep, 40 years, 5 %.
BAY = 20e3
A_YEAR = BAY * (crf(0.05, 40) + 0.01)


def lib(tmp_path, **kinds):
    boards = [sg("SG25", 20.0, 25.0, 15e3), sg("SG31", 20.0, 31.5, BAY)]
    return library(
        tmp_path,
        **{"transformers": [tr("T63", 63.0, 1.0e6)], "switchgear": boards, **kinds},
    )


def _bus(spec):
    """The 20 kV bus the transformers feed, by name."""
    return str(next(iter(spec["campus"]["transformers"].values()))["lv_bus"])


def site(rated=None, marked=None, units_stand=True, trafos_stand=True):
    """The two-transformer campus with a statement on its 20 kV board, its units and its transformers."""
    spec = wide_cable_spec()
    c = spec["campus"]
    board = c["buses"][_bus(spec)]
    board.pop("ik_rated_ka", None)
    if rated is not None:
        board["ik_rated_ka"] = t(rated)
    if marked is not None:
        board["existing"] = marked
    if units_stand:
        for u in c["units"].values():
            u["p_existing_mw"] = copy.deepcopy(u["p_mw"])
    if trafos_stand:
        for tr_ in c["transformers"].values():
            tr_["existing"] = True
        for cb in c["cables"].values():
            cb["existing"] = True
    return spec


def run(tmp_path, spec, hours=(LIGHT,), solve=select_assets, **settings):
    table, sel = hourly(*hours)
    kinds = settings.pop("kinds", {})
    return solve(spec, table, sel, lib(tmp_path, **kinds), WIDE, PROFILE, **settings)


def rows(out, spec):
    inv = out["investment"]
    return inv[inv["need"] == f"switchgear {_bus(spec)}"].reset_index(drop=True)


def no_cost(r):
    return all(pd.isna(r[c]) for c in COST_COLUMNS)


def test_a_marked_board_that_gets_nothing_new_is_kept_and_nothing_is_bought(tmp_path):
    spec = site(rated=31.5, marked=True)
    (r,) = rows(run(tmp_path, spec), spec).to_dict("records")
    assert (r["status"], r["action"], bool(r["existing"])) == ("kept", "keep", True)
    assert no_cost(r) and "does not name the board's library entry" in r["reason"]


def test_a_rating_alone_charges_no_board_but_does_not_say_that_it_stands(tmp_path):
    spec = site(rated=31.5)
    (r,) = rows(run(tmp_path, spec), spec).to_dict("records")
    assert (r["status"], bool(r["existing"])) == ("not_costed", False)
    assert no_cost(r)
    assert "states a rating of 31.5 kA, which is enough" in r["reason"]
    assert "does not say whether the board exists" in r["reason"]


@pytest.mark.parametrize("marked", [True, None])
def test_a_new_unit_pays_its_own_bay_and_no_other(tmp_path, marked):
    spec = site(rated=31.5, marked=marked)
    name = next(
        k for k, u in spec["campus"]["units"].items() if str(u["bus"]) == _bus(spec)
    )
    spec["campus"]["units"][name]["p_existing_mw"] = t(0.0)
    board, add = rows(run(tmp_path, spec), spec).to_dict("records")
    assert board["status"] == ("kept" if marked else "not_costed")
    assert (add["action"], add["units"], add["library_id"]) == ("add", 1, "SG31")
    assert add["capex_eur"] == pytest.approx(BAY)
    assert add["annualised_eur_per_a"] == pytest.approx(A_YEAR)
    assert f"for “{name}”" in add["reason"]
    assert "does not say" not in add["reason"]  # the file does say it: 0 MW stand


def test_what_the_file_does_not_say_counts_as_new_and_is_named(tmp_path):
    spec = site(rated=31.5, marked=True)
    name = next(
        k for k, u in spec["campus"]["units"].items() if str(u["bus"]) == _bus(spec)
    )
    del spec["campus"]["units"][name]["p_existing_mw"]
    add = rows(run(tmp_path, spec), spec).iloc[1]
    assert add["units"] == 1
    assert (
        f"does not say whether “{name}” exists already, so it counts as new"
        in add["reason"]
    )


@pytest.mark.parametrize("said", [None, False])
def test_a_replaced_transformer_uses_its_bay_again_and_a_new_one_pays(tmp_path, said):
    """Two larger units are bought: one takes the bay of the unit that stands, the other needs its own."""
    spec = site(rated=31.5, marked=True)
    first, second = spec["campus"]["transformers"]
    spec["campus"]["transformers"][second].pop("existing")
    if said is not None:
        spec["campus"]["transformers"][second]["existing"] = said
    out = run(tmp_path, spec, hours=(HEAVY,))
    group = out["investment"][out["investment"]["need"].str.startswith("transformer")]
    assert (group.iloc[0]["action"], group.iloc[0]["units"]) == ("replace", 2)
    add = rows(out, spec).iloc[1]
    assert (add["action"], add["units"]) == ("add", 1)
    assert ("does not say whether" in add["reason"]) == (said is None)


@pytest.mark.parametrize("bay_ka, demand", [(0.5, 2), (0.7, 1)])
def test_a_new_cable_reuses_the_bay_of_a_cable_retired_before_the_study(
    tmp_path, bay_ka, demand
):
    spec = site(rated=31.5, marked=True)
    cables = spec["campus"]["cables"]
    cables["CB_RETIRED"] = {
        **copy.deepcopy(cables["CB1"]),
        "build_year": t(2000),
        "lifetime": t(10),
        "max_i_ka": t(0.5),
    }
    cables["CB1"]["existing"] = False
    bay = {**sg("SG31", 20.0, 31.5, BAY), "i_rated_ka": t(bay_ka)}
    out = run(tmp_path, spec, kinds={"switchgear": [bay]})

    board, *purchases = rows(out, spec).to_dict("records")
    assert (board["status"], board["action"]) == ("kept", "keep")
    if demand == 2:
        (add,) = purchases
        assert (add["action"], add["units"], add["library_id"]) == ("add", 1, "SG31")
        assert add["capex_eur"] == pytest.approx(BAY)
        assert add["annualised_eur_per_a"] == pytest.approx(A_YEAR)
        assert "for “CB1”" in add["reason"]
        reason = add["reason"]
    else:
        assert purchases == []
        reason = board["reason"]
    assert "1 bay of replaced equipment is used again" in reason
    assert "“CB_RETIRED”" in reason

    state = out["state"]
    design = out["spec"]["campus"]
    bus, currents = _bus(spec), state.study.currents
    counts = state.bays.per_feeder(design, bus, bay, currents)
    assert counts["CB1"] == demand
    assert "CB_RETIRED" not in counts
    assert state.bays.added(design, bus, bay, currents)["CB_RETIRED"] == -1


def test_surplus_retired_bays_are_available_but_only_demand_is_reused(tmp_path):
    spec = site(rated=31.5, marked=True)
    cables = spec["campus"]["cables"]
    for name in ("CB_RETIRED_A", "CB_RETIRED_B"):
        cables[name] = {
            **copy.deepcopy(cables["CB1"]),
            "build_year": t(2000),
            "lifetime": t(10),
            "max_i_ka": t(0.5),
        }
    cables["CB1"]["existing"] = False
    bay = {**sg("SG31", 20.0, 31.5, BAY), "i_rated_ka": t(0.7)}
    out = run(tmp_path, spec, kinds={"switchgear": [bay]})

    (board,) = rows(out, spec).to_dict("records")
    assert (board["status"], board["action"]) == ("kept", "keep")
    reason = board["reason"]
    assert "1 of 2 available bays of replaced equipment is used again" in reason
    assert "“CB_RETIRED_A”" in reason
    assert "“CB_RETIRED_B”" in reason


def test_a_marked_board_that_is_too_weak_is_replaced_whole_and_says_why(tmp_path):
    spec = site(rated=1.0, marked=True)
    (r,) = rows(run(tmp_path, spec), spec).to_dict("records")
    assert (r["action"], r["library_id"], r["status"]) == ("replace", "SG25", "chosen")
    assert r["units"] > 1
    assert r["reason"].startswith(
        "Replaces the existing board: its rating of 1 kA is not enough for Ik''"
    )


def test_a_marked_board_without_a_rating_is_kept_and_never_reads_as_checked(tmp_path):
    spec = site(marked=True)
    out = run(tmp_path, spec)
    (r,) = rows(out, spec).to_dict("records")
    assert (r["status"], r["action"]) == ("kept", "keep") and no_cost(r)
    assert r["reason"].startswith("its strength is not checked")
    assert out["scope"]["not_costed"] >= 1  # the design does not read as complete
    assert "Rests on a grid fault level" in r["reason"]


def test_the_bay_added_to_a_board_without_a_rating_withstands_the_fault_level(tmp_path):
    spec = site(marked=True, units_stand=False)
    out = run(
        tmp_path,
        spec,
        kinds={"switchgear": [sg("WEAK", 20.0, 1.0, 1e3), sg("SG31", 20.0, 31.5, BAY)]},
    )
    assert rows(out, spec).iloc[1]["library_id"] == "SG31"


@pytest.mark.parametrize("solve", [select_assets, select_assets_milp])
def test_added_bays_without_a_price_in_the_library_say_so(tmp_path, solve):
    spec = site(rated=40.0, marked=True, units_stand=False)
    out = run(tmp_path, spec, solve=solve)
    add = rows(out, spec).iloc[1]
    assert (add["status"], add["kind"]) == ("not_costed", "switchgear")
    assert add["units"] >= 1 and no_cost(add)
    assert add["reason"].startswith("no price: the library has no switchgear bay")


def test_the_joint_optimisation_counts_the_added_bays_too(tmp_path):
    spec = site(rated=31.5, marked=True, units_stand=False)
    least = run(tmp_path, spec)
    joint = run(tmp_path, spec, solve=select_assets_milp)
    a, b = (
        rows(o, spec)[["library_id", "units", "action", "capex_eur"]]
        for o in (least, joint)
    )
    pd.testing.assert_frame_equal(a, b)
    c = joint["comparison"].set_index("need").loc[f"switchgear {_bus(spec)}"]
    assert c["milp_annualised_eur_per_a"] == pytest.approx(c["c8_annualised_eur_per_a"])


def with_ups(spec):
    """60 MVA of UPS at the 20 kV board: 1.73 kA rated, so 2.08 kA if it fed a fault at 1.2 times that."""
    spec["campus"]["units"]["UPS1"] = {
        "bus": _bus(spec),
        "kind": "ups",
        "p_mw": t(57.0),
        "s_mva": t(60.0),
        "e_mwh": t(20.0),
        "p_existing_mw": t(57.0),
        "island": {
            "it_load": ["DC_LOAD"],
            "walk_in_s": t(15.0),
            "f_window_hz": t(2.0),
        },
    }
    return spec


UPS_IDLE = (2030, 7, {**LIGHT[2], "UPS1": 0.0}, {})


@pytest.mark.parametrize(
    "types, then",
    [
        ((20.0, 25.0), "and the board needs the 25 kA type"),
        ((20.0,), "and no type in the library is enough"),
        ((25.0,), None),  # enough either way: the UPS decides nothing
    ],
)
def test_a_board_says_when_the_ups_decides_its_type(tmp_path, types, then):
    """The board sees 19.5 kA without the UPS and 19.53 + 2.08 = 21.6 kA with it."""
    spec = with_ups(site())
    boards = [sg(f"SG{k:g}", 20.0, k, 1e3 * k) for k in types]
    out = run(tmp_path, spec, hours=(UPS_IDLE,), kinds={"switchgear": boards})
    r = rows(out, spec).iloc[0]
    assert (
        r["library_id"] == f"SG{types[0]:g}"
    )  # the bought type is the one without the UPS
    said = "Assumes that the UPS feeds no fault current: the fault level is then 19.5 kA, peak 49.7 kA. If yours can, it is 21.6 kA"
    assert (said in r["reason"]) == (then is not None)
    if then:
        assert then in r["reason"]


def test_a_stated_rating_says_when_the_ups_would_be_too_much_for_it(tmp_path):
    spec = with_ups(site(rated=20.0, marked=True))
    r = rows(run(tmp_path, spec, hours=(UPS_IDLE,)), spec).iloc[0]
    assert r["status"] == "kept"
    assert "more than the board's rating of 20 kA allows" in r["reason"]


@pytest.mark.parametrize("mva", [3000.0, 1250.0])
def test_a_board_names_the_grid_fault_level_it_rests_on(tmp_path, mva):
    spec = site()
    spec["campus"]["pcc"]["sk_max_mva"] = t(mva)
    spec["campus"]["pcc"]["sk_min_mva"] = t(1000.0)
    r = rows(run(tmp_path, spec), spec).iloc[0]
    assert (
        f"Rests on a grid fault level of at most {mva:,.0f} MVA. Ask the grid operator for the highest value"
        in r["reason"]
    )


def test_a_board_that_the_grid_does_not_reach_does_not_name_it(tmp_path, monkeypatch):
    from gridspine.static import campus_board_notes

    spec = site()
    monkeypatch.setattr(campus_board_notes, "DEPENDS", 10.0)
    r = rows(run(tmp_path, spec), spec).iloc[0]
    assert "Rests on a grid fault level" not in r["reason"]


@pytest.mark.parametrize(
    "path,wrong,says",
    [
        (("buses",), {"existing": "yes"}, "existing must be true or false"),
        (("units",), {"p_existing_mw": 3.0}, "must be a mapping with 'value'"),
    ],
)
def test_the_campus_file_refuses_a_wrong_statement(path, wrong, says):
    spec = site()
    next(iter(spec["campus"][path[0]].values())).update(wrong)
    with pytest.raises(ContractError, match=says):
        build_campus(spec)


def _unit_at(spec):
    """A unit of the 20 kV board, by name."""
    units = spec["campus"]["units"]
    return next(k for k, u in units.items() if str(u["bus"]) == _bus(spec))


def test_a_unit_whose_rating_was_lowered_by_hand_stands_whole(tmp_path):
    """The draft wrote what stood at the old rating: the file stays readable and the bay stays free."""
    spec = site(rated=31.5, marked=True)
    unit = spec["campus"]["units"][_unit_at(spec)]
    unit["p_existing_mw"] = t(2.0 * unit["p_mw"]["value"])
    (r,) = rows(run(tmp_path, spec), spec).to_dict("records")
    assert (r["status"], r["action"]) == ("kept", "keep") and no_cost(r)


YEARS = {2030: 10, 2040: 10, 2050: 10}


@pytest.mark.parametrize("marked", [True, None])
def test_what_is_bought_in_the_first_period_stands_in_the_later_ones(tmp_path, marked):
    """One added bay at a board that stands, or a whole new board: bought once, not again in each period."""
    spec = site(rated=31.5 if marked else None, marked=marked)
    spec["campus"]["units"][_unit_at(spec)]["p_existing_mw"] = t(0.0)
    hours = [(year, *LIGHT[1:]) for year in YEARS]
    out = run(tmp_path, spec, hours=hours, period_years=YEARS)
    got = rows(out, spec)
    bought = got[got["capex_eur"].notna()]
    assert len(bought) == 1
    bays = bought.iloc[0]["units"]
    assert bays == 1 if marked else bays > 1
    everything = out["investment"]["capex_eur"].sum()  # the 20 kV load board too
    capex = out["cost"].set_index("period")["capex_eur"]
    assert list(capex) == pytest.approx([everything, 0, 0])


def test_a_larger_transformer_that_needs_two_bays_pays_for_the_second(tmp_path):
    """1.25 kA bays: 40 MVA at 20 kV takes 1.15 kA and one bay, 63 MVA takes 1.82 kA and two."""
    spec = site(rated=31.5, marked=True)
    boards = [{**sg("SG31", 20.0, 31.5, BAY), "i_rated_ka": t(1.25)}]
    out = run(tmp_path, spec, hours=(HEAVY,), kinds={"switchgear": boards})
    group = out["investment"][out["investment"]["need"].str.startswith("transformer")]
    assert (group.iloc[0]["action"], group.iloc[0]["units"]) == ("replace", 2)
    add = rows(out, spec).iloc[1]
    names = [f for f in spec["campus"]["transformers"]]
    assert (add["action"], add["units"]) == ("add", len(names))
    assert all(f"“{f}”" in add["reason"] for f in names)


@pytest.mark.parametrize("solve", [select_assets, select_assets_milp])
@pytest.mark.parametrize("owner_pays", [True, False])
def test_the_grid_operators_bay_is_in_no_count_of_added_bays(
    tmp_path, solve, owner_pays
):
    """The grid's bay stands with the board, whoever pays it: two new transformers are two bays."""
    spec = site(trafos_stand=False)
    spec["campus"]["pcc"].update(ik_rated_ka=t(40.0), existing=True)
    boards = [sg("SG110", 110.0, 40.0, 100e3), sg("SG20", 20.0, 31.5, BAY)]
    out = run(
        tmp_path,
        spec,
        solve=solve,
        pcc_switchgear=owner_pays,
        kinds={"switchgear": boards},
    )
    inv = out["investment"]
    add = inv[(inv["need"] == "switchgear PCC") & (inv["action"] == "add")]
    assert list(add["units"]) == [2]


def test_the_bay_of_a_second_bank_decides_the_joint_choice(tmp_path):
    """
    The case of ``test_campus_milp.test_bays_a_choice_adds_are_priced_in_the_milp`` at a board that stands: two small
    banks are cheaper than one large one, until each pays the bay it adds. The transformer that replaces the one that
    stands takes its bay, so the large bank's is the only one the board gets.
    """
    spec = site(rated=31.5, marked=True)
    trafos, units = spec["campus"]["transformers"], spec["campus"]["units"]
    del trafos[list(trafos)[1]]
    units["DC_LOAD"]["pf"] = t(0.85)
    small, large, a_bay = 70e3, 160e3, 200e3
    banks = [
        comp("capacitor_banks", "CAP_S", 4.0, small),
        comp("capacitor_banks", "CAP_B", 8.0, large),
    ]
    kinds = {
        "transformers": [tr("T100", 100.0, 1.5e6, vk=18.0)],
        "capacitor_banks": banks,
        "switchgear": [sg("SG20", 20.0, 31.5, a_bay)],
    }
    table, sel = dark_hours((2030, 50.0))
    out = select_assets_milp(spec, table, sel, lib(tmp_path, **kinds), WIDE, PROFILE)

    def bank(capex):
        return capex * (crf(0.05, 25) + 0.02)

    bay = a_bay * (crf(0.05, 40) + 0.01)
    assert 2 * bank(small) < bank(large) < 2 * bank(small) + bay
    choice = out["comparison"].set_index("need").at["reactive", "milp_choice"]
    assert choice == "1 x CAP_B"
    add = rows(out, spec).iloc[1]
    assert (add["action"], add["units"]) == ("add", 1)
    # the load's board neither stands nor has a rating: it is bought whole, with the bays of the cable and the load
    want = 1.5e6 * (crf(0.05, 40) + 0.01) + bank(large) + (1 + 2) * bay
    assert out["summary"]["milp_cost"] == pytest.approx(want)


# --------------------------------------------------------------------------
# a board that the design itself makes too weak: larger transformers raise the fault level
# --------------------------------------------------------------------------


def _highest_ka(out, spec):
    sc = out["short_circuit"]
    return float(sc[sc["bus"] == _bus(spec)]["ikss_max_ka"].max())


def _between(tmp_path):
    """A rating between the 20 kV fault level as it is and the one with the larger transformers, and the two levels."""
    spec = site(marked=True, units_stand=False)
    before, after = (
        _highest_ka(run(tmp_path, spec, hours=(h,), kinds={"switchgear": []}), spec)
        for h in (LIGHT, HEAVY)
    )
    assert before * 1.02 < after
    return (before + after) / 2


@pytest.mark.parametrize("solve", [select_assets, select_assets_milp])
def test_a_bay_too_weak_for_the_final_design_is_not_added(tmp_path, solve):
    """The board has no rating, so the bay itself must withstand the level that the new transformers bring."""
    weak = _between(tmp_path)
    boards = [sg("WEAK", 20.0, weak, 1e3), sg("SG40", 20.0, 40.0, BAY)]
    spec = site(marked=True, units_stand=False)
    out = run(tmp_path, spec, hours=(HEAVY,), solve=solve, kinds={"switchgear": boards})
    board, add = rows(out, spec).to_dict("records")
    assert (board["status"], add["action"], add["library_id"]) == (
        "kept",
        "add",
        "SG40",
    )
    assert "Rests on a grid fault level" in board["reason"]
    steps = out["history"]
    said = steps[steps["need"] == f"switchgear {_bus(spec)}"]["detail"].iloc[0]
    assert f"against the {weak:g} kA of the added bays" in said


@pytest.mark.parametrize("solve", [select_assets, select_assets_milp])
@pytest.mark.parametrize("marked, action", [(True, "replace"), (None, "buy")])
def test_a_board_that_the_new_transformers_outgrow_is_bought_whole(
    tmp_path, solve, marked, action
):
    spec = site(rated=_between(tmp_path), marked=marked)
    boards = [sg("SG40", 20.0, 40.0, BAY)]
    out = run(tmp_path, spec, hours=(HEAVY,), solve=solve, kinds={"switchgear": boards})
    (r,) = rows(out, spec).to_dict("records")
    assert (r["library_id"], r["action"], r["status"]) == ("SG40", action, "chosen")
    assert r["units"] > 2  # every feeder, not only what is new
    ka = _highest_ka(
        out, spec
    )  # with the new transformers: the level the old board could not take
    why = f"is not enough for Ik'' {ka:.2f} kA"
    assert (why in r["reason"]) == bool(marked)


def test_a_new_board_is_bought_and_replaces_nothing(tmp_path):
    spec = site()
    (r,) = rows(run(tmp_path, spec), spec).to_dict("records")
    assert (r["action"], r["status"]) == ("buy", "chosen")
    assert "replaces" not in r["reason"]


@pytest.mark.parametrize("rated", [31.5, None])
def test_the_grid_sentence_is_said_once_with_the_board_that_stays(tmp_path, rated):
    spec = site(rated=rated, marked=True, units_stand=False)
    board, add = rows(run(tmp_path, spec), spec).to_dict("records")
    assert "Rests on a grid fault level" in board["reason"]
    assert "Rests on a grid fault level" not in add["reason"]


def test_the_levels_in_the_ups_sentence_are_the_studys_with_a_statcom_too(tmp_path):
    spec = with_ups(site())
    spec["campus"]["compensation"] = [
        {
            "name": "ST1",
            "bus": _bus(spec),
            "kind": "statcom",
            "q_mvar": t(20.0),
        }
    ]
    out = run(tmp_path, spec, hours=(UPS_IDLE,), kinds={"switchgear": []})
    level = _highest_ka(out, spec)
    boards = [sg("SGA", 20.0, level + 0.5, 1e3)]
    out = run(tmp_path, spec, hours=(UPS_IDLE,), kinds={"switchgear": boards})
    said = f"Assumes that the UPS feeds no fault current: the fault level is then {level:.1f} kA"
    assert said in rows(out, spec).iloc[0]["reason"]


# --------------------------------------------------------------------------
# what stands, by hand at a 20 kV board
# --------------------------------------------------------------------------

BY_HAND = {
    "pcc": {"bus": "PCC", "vn_kv": 110.0},
    "buses": {"B": {"vn_kv": 20.0}, "C": {"vn_kv": 20.0}},
    "units": {
        "PV": {
            "bus": "B",
            "kind": "pv",
            "p_mw": t(36.0),
            "s_mva": t(40.0),
            "p_existing_mw": t(9.0),
        }
    },
    "transformers": {
        "T1": {"hv_bus": "PCC", "lv_bus": "B", "sn_mva": t(40.0), "existing": True}
    },
    "cables": {
        "K1": {
            "from_bus": "B",
            "to_bus": "C",
            "max_i_ka": t(0.7),
            "parallel": 2,
            "existing": True,
        }
    },
    "compensation": [
        {
            "name": "A",
            "bus": "B",
            "kind": "capacitor_bank",
            "q_mvar": t(4.0),
            "commissioning_year": t(2015),
        },
        {
            "name": "L",
            "bus": "B",
            "kind": "capacitor_bank",
            "q_mvar": t(4.0),
            "library_id": "CAP",
        },
        {"name": "U", "bus": "B", "kind": "capacitor_bank", "q_mvar": t(4.0)},
    ],
}
BUILT = frozenset({"PV"})
ROOT3_20 = 3**0.5 * 20.0
ENTRY = {"id": "SG", "i_rated_ka": t(0.5)}


def test_what_stands_at_a_board_by_hand():
    """
    A quarter of the PV plant stands; a cable stands with all its runs; a bank stands when the file says so or
    names its library entry.
    """
    got = standing_feeders(BY_HAND, "B", BUILT)
    want = {
        "PV": (0.25 * 40.0 / ROOT3_20, False),
        "T1": (40.0 / ROOT3_20, True),
        "K1": (1.4, True),
        "A": (4.0 / ROOT3_20, True),
        "L": (4.0 / ROOT3_20, True),
    }
    assert {f: ka for f, (ka, _) in got.items()} == pytest.approx(
        {f: ka for f, (ka, _) in want.items()}
    )
    assert {f: whole for f, (_, whole) in got.items()} == {
        f: whole for f, (_, whole) in want.items()
    }
    assert not_said(BY_HAND, "B", BUILT) == ["U"]


def test_a_unit_that_grows_pays_the_bays_beyond_those_that_stand():
    """0.29 kA stand and take one bay of 0.5 kA; the whole plant, 1.15 kA, takes three."""
    bays = {"PV": 3, "T1": 5, "K1": 3, "A": 1, "L": 1, "U": 1}
    got = added_bays(BY_HAND, BY_HAND, "B", bays, ENTRY, BUILT)
    assert got == {"PV": 2, "T1": 0, "K1": 0, "A": 0, "L": 0, "U": 1}


def test_a_bank_that_stands_and_stays_pays_no_bay_whatever_the_study_counts():
    got = added_bays(BY_HAND, BY_HAND, "B", {"A": 2}, ENTRY, BUILT)
    assert got["A"] == 0


def test_a_board_that_is_too_weak_anyway_does_not_blame_the_ups(monkeypatch):
    study = SimpleNamespace(
        campus=SimpleNamespace(
            units=pd.DataFrame({"kind": ["ups"]}), net=SimpleNamespace(f_hz=50.0)
        )
    )
    monkeypatch.setattr(BoardNotes, "_highest", lambda self, **k: {"B": (30.0, 60.0)})
    assert BoardNotes(study, {}).ups("B", 25.0) == ""


@pytest.mark.parametrize(
    "standing, rated, offered",
    [
        (False, None, ["SG25 per bay", "SG31 per bay"]),  # a new board: every type
        (True, None, ["add bays SG25", "add bays SG31"]),  # it stands: only its bays
        (
            True,
            25.0,
            ["add bays SG25", "add bays SG31", "SG25 per bay", "SG31 per bay"],
        ),
        (False, 1.0, ["SG25 per bay", "SG31 per bay"]),  # too weak: every type
    ],
)
def test_the_joint_optimisation_is_offered_what_fits_the_board(
    tmp_path, standing, rated, offered
):
    target = {"bus": "B", "kv": 20.0, "standing": standing, "rated": rated}
    need = Need("switchgear B", "switchgear", target, [], 2030)
    got = open_candidates(need, lib(tmp_path), {}, WIDE, 50)
    assert [c.label for c in got] == offered


@pytest.mark.parametrize(
    "gone, says",
    [
        ("A", "1 bay of replaced equipment is used again"),
        ("K1", "2 of 3 available bays of replaced equipment are used again"),
    ],
)
def test_the_bays_of_what_goes_are_used_again(gone, says):
    now = copy.deepcopy(BY_HAND)
    now["compensation"] = [x for x in now["compensation"] if x["name"] != gone]
    now["cables"].pop(gone, None)
    bays = {f: 1 for f in ("PV", "T1", "K1", "A", "L", "U", "NEW") if f != gone}
    got = added_bays(BY_HAND, now, "B", bays, ENTRY, BUILT)
    assert got[gone] == (-1 if gone == "A" else -3)
    assert says in added_note(BY_HAND, "B", got, BUILT)


def test_a_note_without_freed_bays_says_nothing_of_them():
    note = added_note(BY_HAND, "B", {"NEW": 1, "T1": 0}, BUILT)
    assert note == "Only the bays the design adds are counted, those for “NEW”"


def test_a_note_names_as_many_feeders_as_it_may_and_counts_the_rest():
    names = [f"N{k}" for k in range(MOST_NAMES)]
    assert "more" not in added_note(BY_HAND, "B", dict.fromkeys(names, 1), BUILT)
    assert "and 1 more" in added_note(
        BY_HAND, "B", dict.fromkeys([*names, "X"], 1), BUILT
    )


def test_a_campus_file_with_units_alone_is_read():
    bare = {k: BY_HAND[k] for k in ("pcc", "buses", "units")}
    assert list(standing_feeders(bare, "B", BUILT)) == ["PV"]
    assert not_said(bare, "B", BUILT) == []
    assert added_bays(bare, bare, "B", {"PV": 1}, ENTRY, BUILT) == {"PV": 0}


@pytest.mark.parametrize("solve", [select_assets, select_assets_milp])
def test_the_cheapest_added_bays_and_not_the_cheapest_bay_are_bought(tmp_path, solve):
    """A new 60 MVA unit draws 1.73 kA: two bays of 1.25 kA at 15,000 EUR or one of 2.5 kA at 20,000 EUR."""
    spec = site(rated=25.0, marked=True)
    unit = spec["campus"]["units"][_unit_at(spec)]
    unit.update(p_existing_mw=t(0.0), s_mva=t(60.0))
    boards = [
        {**sg("A", 20.0, 25.0, 15e3), "i_rated_ka": t(1.25)},
        {**sg("B", 20.0, 25.0, 20e3), "i_rated_ka": t(2.5)},
    ]
    out = run(tmp_path, spec, solve=solve, kinds={"switchgear": boards})
    add = rows(out, spec).iloc[1]
    assert (add["library_id"], add["units"], add["capex_eur"]) == ("B", 1, 20e3)


def test_a_transformer_or_cable_named_by_a_number_is_read():
    spec = copy.deepcopy(BY_HAND)
    spec["transformers"] = {1: spec["transformers"]["T1"]}
    spec["cables"] = {2: spec["cables"]["K1"]}
    assert {"1", "2"} <= set(standing_feeders(spec, "B", BUILT))
    assert added_bays(spec, spec, "B", {"1": 3, "2": 3}, ENTRY, BUILT)["1"] == 0
    assert not_said(spec, "B", BUILT) == ["U"]


@pytest.mark.parametrize("solve", [select_assets, select_assets_milp])
@pytest.mark.parametrize("rated, marked", [(31.5, None), (None, True)])
def test_a_library_without_any_board_at_the_voltage_still_names_the_added_bays(
    tmp_path, solve, rated, marked
):
    """A rating or a mark is enough for the board to have its rows."""
    spec = site(rated=rated, marked=marked, units_stand=False)
    kinds = {"switchgear": [sg("SG110", 110.0, 31.5, BAY)]}
    board, add = rows(run(tmp_path, spec, solve=solve, kinds=kinds), spec).to_dict(
        "records"
    )
    assert board["status"] == ("kept" if marked else "not_costed")
    assert (add["status"], add["library_id"]) == ("not_costed", None)
    assert add["units"] >= 1 and no_cost(add)


@pytest.mark.parametrize(
    "price, bought",
    [(20e3, ("B", 1)), (40e3, ("A", 2))],
)
def test_added_bays_are_compared_by_what_they_cost_together(price, bought):
    """Two bays at 15,000 EUR against one at 20,000 or 40,000 EUR."""
    kit = {
        "discount_rate": t(0.05),
        "switchgear": [sg("A", 20.0, 25.0, 15e3), sg("B", 20.0, 25.0, price)],
    }
    count = {"A": 2, "B": 1}
    first = _standing_candidates(
        kit, 20.0, 25.0, 0.0, 0.0, 50, lambda e: count[e["id"]]
    )[0]
    assert (first.items[0][1], count[first.items[0][1]]) == bought


@pytest.mark.parametrize("rated, judged", [(25.0, 25.0), (None, 31.5)])
def test_the_joint_optimisation_judges_the_board_and_not_its_new_bay(rated, judged):
    """Without a rating of the board, the bay's own is all there is to judge."""
    kit = {"discount_rate": t(0.05), "switchgear": [sg("SG31", 20.0, 31.5, BAY)]}
    need = Need("switchgear B", "switchgear", {"bus": "B", "rated": rated}, [], 2030)
    (cand,) = _standing_candidates(kit, 20.0, rated, 0.0, 0.0, 50)
    problem = SimpleNamespace(
        needs=[need], lib_by_id={e["id"]: e for e in kit["switchgear"]}
    )
    assert _Problem._option(problem, 0, 0, cand).rating == judged


@pytest.mark.parametrize("rated", [20.0, None])
def test_the_ups_sentence_is_said_once_for_a_board_that_gets_bays(tmp_path, rated):
    """With the board's own rating, or with the new bays when the file gives none."""
    spec = with_ups(site(rated=rated, marked=True, units_stand=False))
    boards = [sg("SG20", 20.0, 20.0, 1e3), sg("SG25", 20.0, 25.0, 2e3)]
    out = run(tmp_path, spec, hours=(UPS_IDLE,), kinds={"switchgear": boards})
    board, add = rows(out, spec).to_dict("records")
    said = "Assumes that the UPS feeds no fault current"
    assert (said in board["reason"], said in add["reason"]) == (
        rated is not None,
        rated is None,
    )
