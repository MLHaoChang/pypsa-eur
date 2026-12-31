"""
A case whose load flow has no solution is never read as a pass: the study
says how many there are and names the first one.

Two transformers of 63 and 5 MVA side by side carry about 25 MVA well. With
the large one out the small one cannot, and the load flow has no solution.
"""

import dataclasses
import math
import re
from types import SimpleNamespace

import pandas as pd
import pytest

from gridspine.drivers import campus_study as cs
from gridspine.ingest.campus import build_campus
from gridspine.schema.contracts import ContractError
from gridspine.static import campus_flow as F
from gridspine.static import campus_invest as I
from gridspine.static.campus_bays import BayRule
from gridspine.static.campus_reactive import ReactiveRequirement, size_compensation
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
    criteria, bays = F.SizingCriteria(margin=margin), BayRule(frozenset(), margin)
    needs = I._needs(spec, got, LIBRARY, criteria, [2030], by_id, bays)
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
        assert rows.at[check, "detail"].endswith(
            ". No load-flow solution in 1 case: period 2030 hour 0 N-1:TR1."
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
            "No load-flow solution in 3 cases: period 2030 hour 1 intact, "
            in rows.at[check, "detail"]
        )
    assert "pass" not in set(rows.loc[Q_ROWS, "status_as_is"])
    assert rows.at["pcc_reactive", "detail"].endswith(  # the others have no limit
        "No load-flow solution in 1 case: period 2030 hour 1 intact."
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
            ". No load-flow solution in 1 case: "
        )
        assert (
            "recommended" if check == "transformer_loading" else "worst CB1"
        ) in said
        assert also == "period 2030 hour 0 N-1:TR1."
        assert rows.at[check, "status_with_measures"] != "pass"
    assert "(now 22 + 5 MVA)" in rows.at["transformer_loading", "detail"]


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


NO_SOLUTION_WITH = r"the load flow with the present 63 \+ 5 MVA found no solution in"


@pytest.mark.parametrize(
    "loads, n_minus_1, want",
    [
        ([25.0], True, rf"{NO_SOLUTION_WITH} 1 hour"),
        ([25.0, 25.0], True, rf"{NO_SOLUTION_WITH} 2 hours"),
        ([25.0], False, "part of the group is not built yet, .*"),
        ([63.0], True, r"63 \+ 5 MVA as is, 68.17 MVA a unit needed .*"),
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


def test_units_that_differ_are_named_and_never_recommended_smaller_in_all():
    got, rows = study(lopsided(), 25.0)
    (row,) = got.sizing.to_dict("records")
    # 68 MVA stand there: two of 31.5 are less, two of 40 are as much
    assert row["unit_ratings_mva"] == "63 + 5" and row["recommended_unit_mva"] == 40.0
    groups = [c.items[0] for c in transformer_needs(lopsided(), got)[0].candidates]
    assert groups and all(RATING[lid] * n >= 68.0 for _, lid, n in groups)
    # without such an hour the size follows from the load alone
    got, _ = study(lopsided(63.0), 25.0)
    assert "unit_ratings_mva" not in got.sizing
    assert got.sizing["recommended_unit_mva"].tolist() == [31.5]


@pytest.mark.parametrize(
    "ratings, says",
    [([40.0, 40.0], "2 × 40 MVA"), ([5.0], "1 × 5 MVA"), ([63.0, 5.0], "63 + 5 MVA")],
)
def test_the_units_of_a_group_in_words(ratings, says):
    assert F.units_text(ratings) == says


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


def purchases(spec, *hours, library=LIBRARY, max_iter=I.MAX_ITER):
    """
    The whole investment step, every unit in place already: what it spends
    on each transformer group, and what stays open.
    """
    for x in spec["campus"]["transformers"].values():
        x["existing"] = True
    hourly = pd.DataFrame(
        [{"unit_id": u, "period": 2030, "hour": h, "p_mw": -p, "status": 1}
         for h, loads in enumerate(hours) for u, p in loads.items()]
    )  # fmt: skip
    out = I.select_assets(spec, hourly, hourly[["period", "hour"]].drop_duplicates(), library, REQ, PROFILE,
                          F.SizingCriteria(margin=0.0), max_iter=max_iter)  # fmt: skip
    rows = out["investment"]
    rows = rows[rows["need"].str.startswith("transformer")]
    return rows.groupby("need")["capex_eur"].sum().to_dict(), str(out["unresolved"])


def test_an_hour_without_any_solution_buys_nothing_for_a_group_that_is_large_enough():
    spent, left = purchases(lopsided(63.0), {"DC_LOAD": 25.0}, {"DC_LOAD": 5000.0})
    assert spent == {"transformer TR1+TR2": 0.0}
    assert "did not converge" in left


def lose_every_trial(monkeypatch):
    """The campus as it is has a solution; with the purchases in it no hour has one."""
    solve = I.taps_dispatch

    def lost(*args):
        r, flows, log, hunt = solve(*args)
        r = dataclasses.replace(r, converged=False, q0_mvar=math.nan)
        return r, {case: F._not_converged() for case in flows}, log, hunt

    monkeypatch.setattr(I, "taps_dispatch", lost)


def test_a_search_that_loses_every_hour_says_so_and_does_not_stop(monkeypatch):
    lose_every_trial(monkeypatch)
    _, left = purchases(lopsided(63.0), {"DC_LOAD": 25.0})
    assert "load flow" in left and "did not converge" in left


def test_a_group_that_is_large_enough_does_not_pay_for_another_one():
    spec = lopsided(63.0)
    c = spec["campus"]
    c["buses"]["SIDE"] = {"vn_kv": 20.0, "ik_rated_ka": t(63.0)}
    c["transformers"]["TS"] = {
        **c["transformers"]["TR1"],
        "lv_bus": "SIDE",
        "sn_mva": t(5.0),
    }
    c["units"]["SMALL"] = {**c["units"]["DC_LOAD"], "bus": "SIDE", "p_mw": t(30.0)}
    hours = ({"DC_LOAD": 10.0, "SMALL": 1.0}, {"DC_LOAD": 10.0, "SMALL": 30.0})
    spent, left = purchases(spec, *hours)
    assert spent["transformer TR1+TR2"] == 0.0
    # nobody can tell from this hour which group is at fault, so it stays open
    assert "did not converge" in left


def test_an_outage_of_its_own_without_a_solution_buys():
    spent, left = purchases(lopsided(), {"DC_LOAD": 25.0})
    assert spent["transformer TR1+TR2"] > 0.0
    assert "did not converge" not in left


def test_the_purchase_falls_in_the_period_of_its_own_outage():
    """No solution at all in the first period, an outage without one in the second."""
    spec = lopsided()
    for x in spec["campus"]["transformers"].values():
        x["existing"] = True
    got, _ = study(spec, 5000.0, 25.0)
    got.flows = {(2030 + 10 * h, h): v for (_, h), v in got.flows.items()}
    got.trafo["period"] = 2030 + 10 * got.trafo["hour"]
    fails = I._fail_period(
        "TR1+TR2", ["TR1", "TR2"], got, F.SizingCriteria(margin=0.0), [2030, 2040]
    )
    assert fails == 2040


@pytest.mark.parametrize("load, keeps", [(25.0, True), (80.0, False)])
def test_a_group_that_is_too_small_is_not_kept_beside_an_hour_without_a_solution(
    load, keeps
):
    spec = lopsided(63.0)
    for x in spec["campus"]["transformers"].values():
        x["existing"] = True
    got, _ = study(spec, load, 5000.0)
    (need,) = transformer_needs(spec, got)
    assert any(c.existing for c in need.candidates) == keeps
    # it can still be replaced when the re-check fails, and then not for the hour without a solution
    assert (
        need.target["failed"].startswith("keeping it failed the AC re-check") == keeps
    )


def test_equal_units_keep_their_own_size_when_it_is_no_standard_one():
    spec = lopsided(45.0)
    spec["campus"]["transformers"]["TR1"]["sn_mva"] = t(45.0)
    got, _ = study(spec, 3.0, 5000.0)
    assert got.sizing["recommended_unit_mva"].tolist() == [45.0]


def existing(spec):
    for x in spec["campus"]["transformers"].values():
        x["existing"] = True
    return spec


def test_a_group_that_is_too_small_by_the_design_margin_only_is_not_kept():
    """32 MVA with one out, on 40 MVA: within the rating, and not with a margin of 30 %."""
    spec = existing(lopsided(40.0))
    spec["campus"]["transformers"]["TR1"]["sn_mva"] = t(40.0)
    got, _ = study(spec, 32.0, 5000.0)
    assert got.trafo["loading_pct"].max() < 100.0
    for margin, keeps in ((0.0, True), (0.3, False)):
        got.sizing = F.size_transformers(
            got.flows, got.campus, F.SizingCriteria(margin=margin)
        )
        (need,) = transformer_needs(spec, got, margin)
        assert any(c.existing for c in need.candidates) == keeps


def test_with_the_largest_unit_out_the_others_are_the_floor():
    """63 + 5 MVA: 5 MVA are left with the large one out, so a purchase need not carry 63 there."""
    got, _ = study(lopsided(), 25.0)
    (need,) = transformer_needs(lopsided(), got)
    (row,) = got.sizing.to_dict("records")
    assert need.target["s_n1"] == pytest.approx(row["max_s_n1_mva"])
    assert need.target["s_n1"] < 63.0 and need.target["s_tot"] == pytest.approx(68.0)
    # with almost no load in the hour that has a solution, the 5 MVA themselves
    got, _ = study(lopsided(), 1.0, 5000.0)
    (need,) = transformer_needs(lopsided(), got)
    assert need.target["s_n1"] == pytest.approx(5.0)


def test_overloads_are_repaired_before_an_hour_without_a_solution_ends_the_search():
    def bought(*loads):
        spec = lopsided(5.0)
        spec["campus"]["transformers"]["TR1"]["sn_mva"] = t(5.0)
        hours = [{"DC_LOAD": p} for p in loads]
        spent, left = purchases(spec, *hours)
        return spent["transformer TR1+TR2"], left

    alone, left = bought(25.0)
    assert alone > 0.0 and "did not converge" not in left
    beside, left = bought(25.0, 5000.0)
    assert beside == alone
    assert left.count("did not converge") == 1  # once, not once an iteration


def test_an_hour_without_a_solution_stays_open_however_the_search_ends():
    def left(**how):
        spec = lopsided(5.0)
        spec["campus"]["transformers"]["TR1"]["sn_mva"] = t(5.0)
        return purchases(spec, {"DC_LOAD": 25.0}, {"DC_LOAD": 5000.0}, **how)[1]

    at_110_kv = next(r for r in LIBRARY["transformers"] if r["id"] == "TR_110_20_16")
    small = [{**at_110_kv, "s_mva": t(10.0)}]
    # at the iteration cap, and with nothing in the library that is large enough
    for open_ in (left(max_iter=1), left(library={**LIBRARY, "transformers": small})):
        assert "did not converge" in open_ and "transformer TR1+TR2" in open_


def compensation(*loads):
    campus = build_campus(lopsided(63.0))
    return I.size_compensation(
        {
            (2030, h): I.reactive_need(
                campus,
                pd.DataFrame({"unit_id": ["DC_LOAD"], "p_mw": [-p], "status": [1]}),
                REQ,
            )
            for h, p in enumerate(loads)
        }
    )


def test_the_compensation_says_that_an_hour_has_no_solution():
    size = compensation(25.0, 5000.0)
    assert (
        size[F.SIZING_REASON]
        == "The load flow found no solution in 1 of 2 hours, so the size is for the other hours only. First one: period 2030, hour 1."
    ).all()
    assert (
        size["no_solution"] == "the load flow found no solution in 1 of 2 hours"
    ).all()
    assert size["recommended_mvar"].notna().all()
    assert {F.SIZING_REASON, "no_solution"}.isdisjoint(compensation(25.0))


@pytest.mark.parametrize(
    "loads, where",
    [
        ((5000.0, 5000.0), "in any of the 2 studied hours"),
        ((5000.0,), "in the studied hour"),
    ],
)
def test_the_compensation_has_no_size_when_no_hour_has_a_solution(loads, where):
    size = compensation(*loads)
    assert size[["required_mvar", "recommended_mvar"]].isna().all(axis=None)
    assert (
        size[F.SIZING_REASON] == f"Not judged: the load flow found no solution {where}."
    ).all()


@pytest.mark.parametrize("loads", [(25.0, 5000.0), (25.0,)])
def test_the_joint_optimisation_ends_when_an_hour_has_no_solution(monkeypatch, loads):
    from gridspine.static import campus_milp as M

    spec = lopsided(63.0)
    for x in spec["campus"]["transformers"].values():
        x["existing"] = True
    hourly = pd.DataFrame(
        [{"unit_id": "DC_LOAD", "period": 2030, "hour": h, "p_mw": -p, "status": 1}
         for h, p in enumerate(loads)]
    )  # fmt: skip
    if len(loads) == 1:
        lose_every_trial(monkeypatch)
        monkeypatch.setattr(
            M, "solve_cases", lambda *a, **k: {"intact": F._not_converged()}
        )
    out = M.select_assets_milp(spec, hourly, hourly[["period", "hour"]], LIBRARY, REQ, PROFILE,
                             F.SizingCriteria(margin=0.0))  # fmt: skip
    assert out["fallback"] is not None
    rows = out["compliance"].set_index("check")["status_with_measures"]
    # the fault level does not come from the load flow
    assert "pass" not in set(rows.drop("switchgear"))


@pytest.mark.parametrize(
    "q0, says",
    [
        ([1.0], "Not judged: the reactive correction found no solution in the studied"),
        ([1.0, None], "The reactive correction found no solution in 1 of 2 hours, so"),
        ([1.0, math.nan], "the load flow or the reactive correction found no solution"),
        ([math.nan, None], "The load flow found no solution in 1 of 2 hours, so"),
    ],
)
def test_the_compensation_says_what_has_no_solution(q0, says):
    """An hour whose correction failed has a load flow; None is an hour that is solved."""
    results = {
        (2030, h): SimpleNamespace(
            converged=q is None, no_supply="", q0_mvar=q or 0.0, q_comp_mvar=0.0
        )
        for h, q in enumerate(q0)
    }
    size = size_compensation(results)
    assert size[F.SIZING_REASON].str.contains(says, regex=False).all()


def test_the_purchases_do_not_read_a_missing_size_as_zero(monkeypatch):
    # the hour has a load flow, and its reactive correction has none
    need = I.reactive_need
    monkeypatch.setattr(
        I, "reactive_need",
        lambda *a, **k: dataclasses.replace(need(*a, **k), converged=False),
    )  # fmt: skip
    _, left = purchases(lopsided(63.0), {"DC_LOAD": 25.0})
    assert "compensation is not sized: no studied hour has a result" in left


def test_nothing_is_bought_when_no_hour_has_a_solution():
    with pytest.raises(ContractError, match="no hour has a load-flow"):
        purchases(lopsided(63.0), {"DC_LOAD": 5000.0})


def test_an_overload_by_the_design_margin_only_is_repaired_too():
    """32 MVA with one out, on 40 MVA, beside an hour without a solution."""
    spec = lopsided(40.0)
    spec["campus"]["transformers"]["TR1"]["sn_mva"] = t(40.0)
    for margin, want in (
        (0.0, ["load_flow"]),
        (0.3, ["transformer_loading", "load_flow"]),
    ):
        got, rows = study(spec, 32.0, 5000.0)
        criteria = F.SizingCriteria(margin=margin)
        got.sizing = F.size_transformers(got.flows, got.campus, criteria)
        needs = transformer_needs(spec, got, margin)
        fails = I._failures(
            got, rows.reset_index(), needs, REQ, criteria, set(), {}, None
        )
        assert [f[1] for f in fails] == want


def pcc_hours(*hours):
    """``(import in the capacity expansion, PCC import of the load flow or None)`` per hour."""
    lf = pd.DataFrame(
        [
            {"period": 2030, "hour": h, "case": "intact", "converged": p is not None,
             "p_mw": math.nan if p is None else p, "q_mvar": 0.0}
            for h, (_, p) in enumerate(hours)
        ]
    )  # fmt: skip
    model = pd.DataFrame(
        [{"period": 2030, "hour": h, "import_mw": x} for h, (x, _) in enumerate(hours)]
    )
    bus = pd.DataFrame(columns=["period", "case", "bus", "hour", "vm_pu"])
    return {"pcc": lf, "bus": bus}, model


def test_the_losses_of_an_hour_without_a_solution_are_the_largest_of_the_others():
    lf, model = pcc_hours((10.0, 10.5), (20.0, 22.0), (30.0, None))
    found = cs._imports(lf["pcc"], model, 2030)
    assert (found.solved, found.unsolved) == ({0: 10.0, 1: 20.0}, {2: 30.0})
    assert found.losses == pytest.approx(2.0)


@pytest.mark.parametrize("rated", [None, 60.0])
def test_an_importing_hour_without_a_solution_binds_when_the_others_export(rated):
    lf, model = pcc_hours((-10.0, -9.0), (50.0, None))
    got = cs._vs_period(lf, "GRID", 2030, rated, cs._imports(lf["pcc"], model, 2030))
    assert got[0] == pytest.approx(rated or 51.0)
    assert "no load flow solution at hour 1 (50 MW)" in got[1]


def test_an_exporting_hour_without_a_solution_is_named_and_binds_nothing():
    lf, model = pcc_hours((-10.0, -9.0), (-20.0, None))
    got = cs._vs_period(lf, "GRID", 2030, None, cs._imports(lf["pcc"], model, 2030))
    assert got.startswith("no converged hour imports from the grid")
    assert "no load flow solution at hour 1 (-20 MW)" in got


def test_an_hour_cut_off_by_a_switch_does_not_count_as_one_without_a_solution():
    need = I.reactive_need(
        build_campus(lopsided(63.0)),
        pd.DataFrame({"unit_id": ["DC_LOAD"], "p_mw": [-25.0], "status": [1]}),
        REQ,
    )
    lost = dataclasses.replace(need, converged=False, q0_mvar=math.nan)
    cut = dataclasses.replace(lost, no_supply=("DC_LOAD",))
    size = size_compensation({(2030, 0): need, (2030, 1): lost, (2030, 2): cut})
    assert (
        size["no_solution"] == "the load flow found no solution in 1 of 3 hours"
    ).all()
