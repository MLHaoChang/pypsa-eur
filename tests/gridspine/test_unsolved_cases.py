"""
A case whose load flow has no solution is never read as a pass: the study
says how many there are and names the first one.

Two transformers of 63 and 5 MVA side by side carry about 25 MVA well. With
the large one out the small one cannot, and the load flow has no solution.
"""

import re

import pandas as pd
import pytest

from gridspine.ingest.campus import build_campus
from gridspine.static import campus_flow as F
from gridspine.static import campus_invest as I
from gridspine.static.campus_reactive import ReactiveRequirement
from gridspine.templates.campus_assets import load_asset_library
from gridspine.templates.grid_codes import load_grid_code
from tests.gridspine.test_campus import campus_spec, t

PROFILE = load_grid_code("eu_rfg_dcc_ce")
REQ = ReactiveRequirement(50.0, "test clause", "assumed", 60.0)
LOAD_FLOW_ROWS = [
    "pcc_voltage",
    "campus_voltage",
    "transformer_loading",
    "cable_loading",
]
Q_ROWS = ["pcc_reactive", "pcc_q_band", "pcc_power_factor"]


def lopsided(small=5.0):
    spec = campus_spec()
    c = spec["campus"]
    for name, sn in (("TR1", 63.0), ("TR2", small)):
        c["transformers"][name] |= {"sn_mva": t(sn), "vn_lv_kv": t(20.0)}
    c["pcc"]["ik_rated_ka"] = t(63.0)
    for b in c["buses"].values():
        b["ik_rated_ka"] = t(63.0)
    c["units"] = {
        "DC_LOAD": {"kind": "load", "bus": "MV2", "p_mw": t(25.0), "pf": t(0.99)}
    }
    return spec


def study(spec, *loads):
    campus = build_campus(spec)
    hours = {
        (2030, h): pd.DataFrame({"unit_id": ["DC_LOAD"], "p_mw": [-p], "status": [1]})
        for h, p in enumerate(loads)
    }
    got = I.study_from(
        campus,
        {k: I.reactive_need(campus, rows, REQ) for k, rows in hours.items()},
        {k: F.solve_cases(campus, rows) for k, rows in hours.items()},
        {2030: set()},
        REQ,
        F.SizingCriteria(margin=0.0),
        recheck=False,
    )
    return got, I._compliance(got, REQ, PROFILE).set_index("check")


LIBRARY = load_asset_library(None)
RATING = {r["id"]: r["s_mva"]["value"] for r in LIBRARY["transformers"]}


def transformer_needs(spec, got, margin=0.0):
    by_id = {
        r["id"]: r for rows in LIBRARY.values() if isinstance(rows, list) for r in rows
    }
    needs = I._needs(spec, got, LIBRARY, F.SizingCriteria(margin=margin), [2030], by_id)
    return [n for n in needs if n.kind == "transformer"]


def test_an_outage_without_a_solution_keeps_the_rows_from_passing():
    got, rows = study(lopsided(), 25.0)
    cases = got.flows[(2030, 0)]
    assert [cases[c].converged for c in ("intact", "N-1:TR1", "N-1:TR2")] == [
        True,
        False,
        True,
    ]
    for check in LOAD_FLOW_ROWS:
        assert rows.at[check, "status_as_is"] == "unknown", check
        assert rows.at[check, "status_with_measures"] != "pass", check
        assert rows.at[check, "detail"].startswith(
            "Not judged: the load flow found no solution in 1 of 3 cases. First one: period 2030, hour 0, with “TR1” out. "
        ), check
    # the connection point is judged on the intact case, and the fault level on none
    assert set(rows.loc[[*Q_ROWS, "switchgear"], "status_as_is"]) <= {"pass", "unknown"}
    assert (
        not rows.loc[[*Q_ROWS, "switchgear"], "detail"]
        .str.contains("no solution")
        .any()
    )
    assert rows.at["pcc_reactive", "status_as_is"] == "pass"


def test_the_sizing_is_not_adequate_and_keeps_the_size():
    got, rows = study(lopsided(), 25.0)
    (row,) = got.sizing.to_dict("records")
    assert (row["adequate"], row["unconverged_hours"]) == (False, 1)
    assert row["utilisation"] <= 1.0
    assert row["recommended_unit_mva"] >= row["unit_rating_mva"]
    assert "recommended" not in rows.at["transformer_loading", "detail"]


def test_an_hour_without_a_solution_keeps_every_load_flow_row_from_passing():
    """The second hour asks for far more than the grid can give."""
    got, rows = study(lopsided(small=63.0), 25.0, 5000.0)
    assert got.sizing["unconverged_hours"].tolist() == [1]
    assert not got.sizing["adequate"].any()
    for check in LOAD_FLOW_ROWS:
        assert rows.at[check, "status_as_is"] == "unknown", check
        assert (
            "found no solution in 3 of 6 cases. First one: period 2030, hour 1, intact."
            in rows.at[check, "detail"]
        )
    for check in Q_ROWS:
        assert rows.at[check, "status_as_is"] != "pass", check
        assert (
            "found no solution in 1 of 2 hours. First one: period 2030, hour 1, intact."
            in rows.at[check, "detail"]
        )
    assert rows.at["switchgear", "status_as_is"] == "pass"


def test_an_overload_still_fails_beside_a_case_without_a_solution():
    spec = lopsided()
    spec["campus"]["transformers"]["TR1"]["sn_mva"] = t(22.0)
    spec["campus"]["cables"]["CB1"]["max_i_ka"] = t(0.3)
    got, rows = study(spec, 25.0)
    assert not got.flows[(2030, 0)]["N-1:TR1"].converged
    for check in ("transformer_loading", "cable_loading"):
        assert rows.at[check, "status_as_is"] == "fail", check
        said, also = rows.at[check, "detail"].split(
            ". The load flow also found no solution in 1 of 3 cases. "
        )
        assert (
            "recommended" if check == "transformer_loading" else "worst CB1"
        ) in said
        assert also == "First one: period 2030, hour 0, with “TR1” out."
        assert rows.at[check, "status_with_measures"] != "pass"


def test_a_study_in_which_everything_converged_says_nothing():
    got, rows = study(lopsided(small=63.0), 25.0)
    assert got.sizing["adequate"].all() and got.sizing[
        "unconverged_hours"
    ].tolist() == [0]
    assert set(rows.loc[LOAD_FLOW_ROWS, "status_as_is"]) == {"pass"}
    assert not rows["detail"].str.contains("no solution").any()


def test_an_outage_that_is_not_asked_for_does_not_count_against_the_size():
    """Without N-1 in the criteria the size is judged on the intact case alone."""
    got, _ = study(lopsided(), 25.0)
    sizing = F.size_transformers(
        got.flows, got.campus, F.SizingCriteria(margin=0.0, n_minus_1=False)
    )
    assert sizing["adequate"].all() and sizing["unconverged_hours"].tolist() == [0]


def test_another_groups_outage_does_not_count_against_a_group():
    spec = lopsided()
    c = spec["campus"]
    c["buses"]["LV"] = {"vn_kv": 0.4}
    c["transformers"]["TL"] = {**c["transformers"]["TR1"], "hv_bus": "MV1", "lv_bus": "LV", "vn_hv_kv": t(20.0),
                               "vn_lv_kv": t(0.4), "sn_mva": t(1.0)}  # fmt: skip
    got, _ = study(spec, 25.0)
    assert dict(zip(got.sizing["group"], got.sizing["unconverged_hours"])) == {
        "TL": 0,
        "TR1+TR2": 1,
    }


NO_SOLUTION_WITH = "the load flow with the present 2 × 5 MVA found no solution in"


@pytest.mark.parametrize(
    "loads, n_minus_1, want",
    [
        ([25.0], True, rf"{NO_SOLUTION_WITH} 1 hour"),
        ([25.0, 25.0], True, rf"{NO_SOLUTION_WITH} 2 hours"),
        ([25.0], False, "part of the group is not built yet, .*"),
        ([63.0], True, "2 x 5 MVA as is, 68.17 MVA a unit needed .*"),
    ],
)
def test_the_purchase_says_why_the_present_units_do_not_do(loads, n_minus_1, want):
    got, _ = study(lopsided(), *loads)
    got.sizing = F.size_transformers(
        got.flows, got.campus, F.SizingCriteria(margin=0.0, n_minus_1=n_minus_1)
    )
    (need,) = transformer_needs(lopsided(), got)
    assert re.fullmatch(want, need.target["failed"])


def test_no_smaller_transformers_are_bought_than_there_are():
    """The hours with a result carry almost nothing, so on their own they would ask for 2 x 16 MVA."""
    spec = lopsided(40.0)
    spec["campus"]["transformers"]["TR1"]["sn_mva"] = t(40.0)
    for loads, floor in (((3.0,), 0.0), ((3.0, 5000.0), 40.0)):
        got, _ = study(spec, *loads)
        assert got.sizing["unconverged_hours"].tolist() == [len(loads) - 1]
        # a smaller size is recommended when every hour has a result, and not otherwise
        (row,) = got.sizing.to_dict("records")
        assert (row["recommended_unit_mva"] < 40.0) == (floor == 0.0) and row[
            "adequate"
        ] == (floor == 0.0)
        for margin in (0.0, 0.2):
            (need,) = transformer_needs(spec, got, margin)
            smallest = min(
                RATING[lid] * n / 2 for c in need.candidates for _, lid, n in c.items
            )
            assert smallest >= floor and (smallest < 40.0) == (floor == 0.0)


def test_two_units_in_place_of_three_carry_as_much_with_one_out():
    spec = lopsided(40.0)
    c = spec["campus"]["transformers"]
    c["TR1"]["sn_mva"] = t(40.0)
    c["TR3"] = {**c["TR2"]}
    got, _ = study(spec, 3.0, 5000.0)
    groups = [c.items[0] for c in transformer_needs(spec, got)[0].candidates]
    assert groups and all(RATING[lid] * (n - 1) >= 80.0 for _, lid, n in groups)


def test_only_a_campus_with_a_cable_has_one_that_is_not_judged():
    spec = lopsided()
    assert study(spec, 25.0)[1].at["cable_loading", "status_as_is"] == "unknown"
    c = spec["campus"]
    del c["cables"], c["buses"]["MV2"]
    c["units"]["DC_LOAD"]["bus"] = "MV1"
    row = study(spec, 25.0)[1].loc["cable_loading"]
    assert (row["status_as_is"], row["detail"]) == ("pass", "no cable")
