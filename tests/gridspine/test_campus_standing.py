# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""A switchgear board that stands is charged for the bays the design adds to it, not for itself."""

from __future__ import annotations

import copy

import pandas as pd
import pytest

from gridspine.ingest.campus import build_campus
from gridspine.schema.contracts import ContractError
from gridspine.static.campus_invest import COST_COLUMNS, select_assets
from gridspine.static.campus_milp import select_assets_milp
from tests.gridspine.test_campus import t
from tests.gridspine.test_campus_invest import (
    H7,
    PROFILE,
    WIDE,
    crf,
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
        f"does not say whether “{name}” stands already, so it counts as new"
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


def test_a_marked_board_that_is_too_weak_is_replaced_whole_and_says_why(tmp_path):
    spec = site(rated=1.0, marked=True)
    (r,) = rows(run(tmp_path, spec), spec).to_dict("records")
    assert (r["action"], r["library_id"], r["status"]) == ("replace", "SG25", "chosen")
    assert r["units"] > 1
    assert r["reason"].startswith(
        "replaces the board that stands: rated 1 kA, not enough for Ik''"
    )


def test_a_marked_board_without_a_rating_is_kept_and_never_reads_as_checked(tmp_path):
    spec = site(marked=True)
    out = run(tmp_path, spec)
    (r,) = rows(out, spec).to_dict("records")
    assert (r["status"], r["action"]) == ("kept", "keep") and no_cost(r)
    assert r["reason"].startswith("its strength is not checked")
    assert out["scope"]["not_costed"] >= 1  # the design does not read as complete


def test_the_bay_added_to_a_board_without_a_rating_withstands_the_fault_level(tmp_path):
    spec = site(marked=True, units_stand=False)
    out = run(
        tmp_path,
        spec,
        kinds={"switchgear": [sg("WEAK", 20.0, 1.0, 1e3), sg("SG31", 20.0, 31.5, BAY)]},
    )
    assert rows(out, spec).iloc[1]["library_id"] == "SG31"


def test_added_bays_without_a_price_in_the_library_say_so(tmp_path):
    spec = site(rated=40.0, marked=True, units_stand=False)
    out = run(tmp_path, spec)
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
        ((20.0, 25.0), "and needs the 25 kA type"),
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
    said = "Assumes that the UPS feeds no fault current (19.5 kA, peak 49.7 kA). If yours can, the board sees 21.6 kA"
    assert (said in r["reason"]) == (then is not None)
    if then:
        assert then in r["reason"]


def test_a_stated_rating_says_when_the_ups_would_be_too_much_for_it(tmp_path):
    spec = with_ups(site(rated=20.0, marked=True))
    r = rows(run(tmp_path, spec, hours=(UPS_IDLE,)), spec).iloc[0]
    assert r["status"] == "kept"
    assert "more than its rating of 20 kA allows" in r["reason"]


@pytest.mark.parametrize("mva", [3000.0, 1250.0])
def test_a_board_names_the_grid_fault_level_it_rests_on(tmp_path, mva):
    spec = site()
    spec["campus"]["pcc"]["sk_max_mva"] = t(mva)
    spec["campus"]["pcc"]["sk_min_mva"] = t(1000.0)
    r = rows(run(tmp_path, spec), spec).iloc[0]
    assert (
        f"Rests on a grid fault level of at most {mva:,.0f} MVA; ask the grid operator for the highest value"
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
        (("units",), {"p_existing_mw": t(1e4)}, "is above p_mw"),
        (("units",), {"p_existing_mw": 3.0}, "must be a mapping with 'value'"),
    ],
)
def test_the_campus_file_refuses_a_wrong_statement(path, wrong, says):
    spec = site()
    next(iter(spec["campus"][path[0]].values())).update(wrong)
    with pytest.raises(ContractError, match=says):
        build_campus(spec)
