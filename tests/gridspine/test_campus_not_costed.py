# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E6-09 step B: equipment the investment table does not cost has a row that says so, and no amount moves."""

from __future__ import annotations

import math
from types import SimpleNamespace

import pandas as pd
import pytest

from gridspine.ingest import campus as ingest_campus
from gridspine.static import campus_invest
from gridspine.static.campus_bays import (
    GRID_FEEDER,
    BayRule,
    currents_table,
    feeders,
    read_currents,
)
from gridspine.static.campus_invest import COST_COLUMNS, select_assets
from gridspine.static.campus_milp import select_assets_milp
from gridspine.static.campus_not_costed import not_costed, not_costed_count
from gridspine.static.campus_reactive import ReactiveRequirement
from tests.gridspine.test_campus import t
from tests.gridspine.test_campus_invest import (
    H7,
    PROFILE,
    WIDE,
    comp,
    dark_hours,
    hourly,
    library,
    lowpf_spec,
    row,
    sg,
    single_spec,
    tr,
    wide_cable_spec,
)
from tests.gridspine.test_campus_milp import joint_case

LIGHT = (2030, 7, {**H7, "DC_LOAD": -20.0}, {})
SG20 = sg("SG20", 20.0, 31.5, 20e3)


def _lib(tmp_path, **kinds):
    return library(
        tmp_path,
        **{"transformers": [tr("T63", 63.0, 1.0e6)], "switchgear": [], **kinds},
    )


def _run(tmp_path, spec=None, hours=(LIGHT,), **settings):
    table, sel = hourly(*hours)
    kinds = settings.pop("kinds", {})
    return select_assets(
        spec or wide_cable_spec(),
        table,
        sel,
        _lib(tmp_path, **kinds),
        WIDE,
        PROFILE,
        **settings,
    )


def _empty(r):
    return all(pd.isna(r[c]) for c in COST_COLUMNS)


def test_a_cable_that_needs_no_purchase_says_so_with_its_loading(tmp_path):
    out = _run(tmp_path)
    r = row(out, "cable CB1")
    assert (r["status"], r["units"], r["existing"]) == ("not_costed", 0, False)
    assert _empty(r) and pd.isna(r["library_id"])
    assert r["reason"].startswith("nothing to buy: loaded to at most ")
    assert "in every hour and case of the study" in r["reason"]
    assert not out["unresolved"]


def _study_of(loadings, cases=1, **board):
    """The final study's three tables: one hour with ``cases`` cases, the loadings of CB1, and the boards."""
    board = {
        "vn_kv": 110.0,
        "rated_ka": 40.0,
        "adequate": True,
        "ikss_max_ka": 9.0,
        "ip_max_ka": 20.0,
        **board,
    }
    return SimpleNamespace(
        flows={(2030, 7): dict.fromkeys(range(cases))},
        line=pd.DataFrame(
            {"cable": "CB1", "loading_pct": loadings}, columns=["cable", "loading_pct"]
        ),
        short_circuit=pd.DataFrame(
            [{"bus": "PCC", **board}, {"bus": "LONELY", **board}]
        ),
    )


def _reasons(study, covered=(), grid_side=True, campus=None, no_solution=()):
    bays = SimpleNamespace(built=(), grid_side=grid_side, absent=frozenset())
    return dict(
        not_costed(
            campus or wide_cable_spec()["campus"],
            study,
            {"switchgear": []},
            bays,
            set(covered),
            no_solution,
        )
    )


def test_only_what_has_no_row_yet_and_has_a_bay_gets_one():
    assert set(_reasons(_study_of([40.0]))) == {
        "cable CB1",
        "switchgear PCC",
    }  # LONELY has no feeder
    assert set(_reasons(_study_of([40.0]), {"cable CB1"})) == {"switchgear PCC"}
    assert set(_reasons(_study_of([40.0]), {"switchgear PCC"})) == {"cable CB1"}
    campus = wide_cable_spec()["campus"]
    campus["cables"] = None
    assert set(_reasons(_study_of([]), campus=campus)) == {"switchgear PCC"}


@pytest.mark.parametrize(
    "loadings, cases, said",
    [
        ([100.0], 1, "nothing to buy: loaded to at most 100.0 %"),
        ([40.0, 130.0], 2, "loaded to 130.0 %, and the study chose no other cable"),
        ([130.0], 2, "loaded to 130.0 %, and the study chose no other cable"),
        ([40.0], 2, "loading not judged: only 1 of the 2 load-flow cases"),
        (
            [40.0, float("nan")],
            2,
            "loading not judged: only 1 of the 2 load-flow cases",
        ),
        ([], 2, "loading not judged: only 0 of the 2 load-flow cases"),
        ([], 0, "loading not judged: only 0 of the 0 load-flow cases"),
    ],
)
def test_a_cables_reason_follows_its_loadings(loadings, cases, said):
    assert _reasons(_study_of(loadings, cases))["cable CB1"].startswith(said)


@pytest.mark.parametrize("column", ["ikss_max_ka", "ip_max_ka"])
def test_a_rating_is_not_enough_against_a_fault_level_that_is_not_known(column):
    reason = _reasons(_study_of([40.0], **{column: float("nan")}))["switchgear PCC"]
    assert "not judged in every period" in reason and "enough in every" not in reason


def test_a_cable_is_not_judged_when_an_hour_has_no_solution_although_it_has_a_loading():
    reason = _reasons(_study_of([40.0]), no_solution=((2030, 7, "intact"),))[
        "cable CB1"
    ]
    assert reason.startswith(
        "loading not judged: no load-flow solution in 1 case: period 2030 hour 7 intact"
    )
    assert "nothing to buy" not in reason


def test_an_hour_whose_reactive_correction_failed_is_not_judged(tmp_path, monkeypatch):
    """The load flow gives a loading, but the correction it was solved with has no solution."""
    real = campus_invest.study_from

    def correction_failed(*a, **k):
        study = real(*a, **k)
        study.q["converged"] = False
        return study

    monkeypatch.setattr(campus_invest, "study_from", correction_failed)
    reason = row(_run(tmp_path), "cable CB1")["reason"]
    assert reason.startswith("loading not judged: no load-flow solution in 1 case")


def test_only_the_board_at_the_grid_connection_has_a_bay_of_the_grid_operator():
    study = _study_of([40.0])
    study.short_circuit.loc[1, "bus"] = "MV1"
    got = _reasons(study, grid_side=False)
    assert got["switchgear PCC"].startswith(
        "the grid operator pays the bay of the grid connection; for the site's own bays: nothing to buy"
    )
    assert "grid operator" not in got["switchgear MV1"]
    assert "grid operator" not in _reasons(study)["switchgear PCC"]


def test_a_case_without_a_loading_is_not_judged(tmp_path, monkeypatch):
    real = campus_invest.study_from

    def one_case_missing(*a, **k):
        study = real(*a, **k)
        study.line = study.line.iloc[1:]
        return study

    monkeypatch.setattr(campus_invest, "study_from", one_case_missing)
    reason = row(_run(tmp_path), "cable CB1")["reason"]
    assert reason.startswith("loading not judged: only 2 of the 3 load-flow cases")
    assert "nothing to buy" not in reason


def test_a_bus_at_a_voltage_without_switchgear_names_it(tmp_path):
    spec = wide_cable_spec()
    # Without a word on its motors, whether 31.5 kA is enough at MV1 would be open.
    spec["campus"]["units"]["DC_LOAD"]["motors_total_kw"] = {
        "value": 0.0,
        "source": "datasheet",
    }
    out = _run(tmp_path, spec, kinds={"switchgear": [SG20]})
    assert (
        row(out, "switchgear PCC")["reason"]
        == "no price: the library has no switchgear at 110 kV"
    )
    assert _empty(row(out, "switchgear PCC"))
    assert row(out, "switchgear MV1")["status"] == "chosen"


def test_a_stated_rating_that_is_enough_is_not_costed(tmp_path):
    spec = wide_cable_spec()
    spec["campus"]["pcc"]["ik_rated_ka"] = {"value": 40.0, "source": "datasheet"}
    r = row(_run(tmp_path, spec), "switchgear PCC")
    assert r["status"] == "not_costed" and _empty(r) and not r["existing"]
    assert r["reason"].startswith(
        "nothing to buy: the campus file states a rating of 40 kA, which is enough in every period"
    )


@pytest.mark.parametrize(
    "judged, said",
    [([True, None], "not judged in every period"), ([True, False], "is not enough")],
)
def test_a_rating_not_judged_or_not_enough_is_never_called_enough(judged, said):
    from gridspine.static.campus_not_costed import _bus_reason

    rows = pd.DataFrame(
        {
            "vn_kv": 110.0,
            "rated_ka": 40.0,
            "adequate": judged,
            "ikss_max_ka": 9.0,
            "ip_max_ka": 20.0,
        }
    )
    reason = _bus_reason(rows, {"switchgear": []})
    assert said in reason and "is enough in every" not in reason


def test_a_bay_the_grid_operator_pays_says_so(tmp_path, monkeypatch):
    out = _run(tmp_path, pcc_switchgear=False)
    assert row(out, "switchgear PCC")["reason"] == (
        "the grid operator pays the bay of the grid connection; for the site's own bays: "
        "no price: the library has no switchgear at 110 kV"
    )
    # only the grid's bay at the bus: its price is not the question
    from gridspine.static import campus_not_costed

    def only_grid(campus, bus, built, grid_side=True, absent=frozenset()):
        if bus != "PCC":
            return feeders(campus, bus, built, grid_side, absent)
        return [GRID_FEEDER] if grid_side else []

    monkeypatch.setattr(campus_not_costed, "feeders", only_grid)
    out = _run(tmp_path, pcc_switchgear=False)
    assert (
        row(out, "switchgear PCC")["reason"]
        == "the grid operator pays the bay of the grid connection"
    )


def test_what_the_file_says_exists_is_kept_without_a_price(tmp_path):
    spec = wide_cable_spec()
    spec["campus"]["cables"]["CB1"]["existing"] = True
    out = _run(tmp_path, spec)
    r = row(out, "cable CB1")
    assert (r["status"], r["existing"], _empty(r)) == ("kept", True, True)
    assert r["reason"].startswith("replacement unpriced: no library_id")


def test_a_need_the_library_cannot_meet_has_no_cost_and_is_counted(tmp_path):
    """A cost of 0 would hide the one purchase that is known to be missing."""
    kinds = {"transformers": [tr("T10", 10.0, 1e6)]}
    out = _run(tmp_path, single_spec(), kinds=kinds)
    inv = out["investment"]
    r = row(out, "transformer TR1")
    assert (r["status"], r["library_id"] is None, _empty(r)) == (
        "unresolved",
        True,
        True,
    )
    assert (
        out["scope"]["not_costed"]
        == inv["annualised_eur_per_a"].isna().sum()
        > (inv["status"] == "not_costed").sum()
    )
    assert (
        out["cost"]["annualised_eur_per_a"] == 0.0
    ).all() and campus_invest.ranked_annual(inv) == 0.0


def _with_bank(**more):
    spec = wide_cable_spec()
    bank = {
        "name": "CAP1",
        "bus": "MV1",
        "kind": "capacitor_bank",
        "q_mvar": t(1.0),
        "steps": 1,
    }
    spec["campus"]["compensation"] = [{**bank, **more}]
    return spec


@pytest.mark.parametrize(
    "more, price",
    [
        ({}, "its price is not known"),
        (
            {"library_id": "GONE"},
            "its library entry “GONE” is not in the library the run used",
        ),
    ],
)
def test_compensation_without_a_price_is_never_said_to_exist(tmp_path, more, price):
    out = _run(tmp_path, _with_bank(**more))
    r = row(out, "compensation CAP1")
    assert (r["status"], r["existing"], r["units"], _empty(r)) == (
        "not_costed",
        False,
        0,
        True,
    )
    assert r["reason"] == f"{price}, and the campus file does not say whether it exists"
    assert out["scope"]["not_costed"] == _run(tmp_path)["scope"]["not_costed"] + 1


def test_compensation_with_a_price_and_compensation_just_bought_have_no_such_row(
    tmp_path,
):
    kinds = {"capacitor_banks": [comp("capacitor_banks", "CAP3", 3.0, 120e3)]}
    out = _run(tmp_path, _with_bank(library_id="CAP3"), kinds=kinds)
    assert row(out, "compensation CAP1")["status"] == "kept"
    table, sel = dark_hours((2040, 25.0))
    out = select_assets(
        lowpf_spec(),
        table,
        sel,
        _lib(tmp_path, **kinds),
        ReactiveRequirement(15.0, "c", "code"),
        PROFILE,
    )
    assert (
        row(out, "reactive")["library_id"] == "CAP3"
        and out["spec"]["campus"]["compensation"]
    )
    assert not out["investment"]["need"].str.startswith("compensation ").any()


def test_the_totals_of_a_table_from_before_with_a_zero_are_the_same(tmp_path):
    """An existing transformer without a price had a cost of 0 in an older table; its cost is empty now."""
    spec = wide_cable_spec()
    for trafo in spec["campus"]["transformers"].values():
        trafo["existing"] = True
    now = _run(tmp_path, spec, kinds={"switchgear": [sg("SG110", 110.0, 31.5, 100e3)]})[
        "investment"
    ]
    empty = now["reason"].str.startswith("replacement unpriced")
    older = now[now["status"] != "not_costed"].copy()
    older.loc[empty, list(COST_COLUMNS)] = 0.0
    assert empty.sum() == 1 and older["annualised_eur_per_a"].notna().all()
    assert campus_invest.ranked_annual(now) == campus_invest.ranked_annual(older) > 0
    horizon = campus_invest._Horizon([2030], {2030: 1}, {2030: "project"})
    pd.testing.assert_frame_equal(
        campus_invest._cost(now, horizon), campus_invest._cost(older, horizon)
    )


@pytest.mark.parametrize("library_id", [None, "GONE"])
def test_what_is_kept_without_a_price_counts_as_not_costed(tmp_path, library_id):
    before = _run(tmp_path)["scope"]["not_costed"]
    spec = wide_cable_spec()
    exists = {"existing": True, **({"library_id": library_id} if library_id else {})}
    for item in (
        spec["campus"]["cables"]["CB1"],
        *spec["campus"]["transformers"].values(),
    ):
        item.update(exists)
    out = _run(tmp_path, spec)
    kept = out["investment"][
        out["investment"]["reason"].str.startswith("replacement unpriced")
    ]
    assert set(kept["need"]) == {"cable CB1", "transformer TR1+TR2"}
    assert all(map(_empty, kept.to_dict("records")))
    # the cable had a row before (not costed), the transformers were bought
    assert out["scope"]["not_costed"] == before + 1


def test_every_piece_of_equipment_has_one_kind_of_row_and_the_count_is_the_tables(
    tmp_path,
):
    out = _run(tmp_path)
    inv = out["investment"]
    needs = set(inv["need"])
    campus = wide_cable_spec()["campus"]
    assert {f"cable {c}" for c in campus["cables"]} <= needs
    assert {"switchgear PCC", "switchgear MV1", "switchgear MV2"} <= needs
    assert any(n.startswith("transformer ") for n in needs)
    left_out = inv[inv["status"] == "not_costed"]
    assert left_out["need"].is_unique
    assert not set(left_out["need"]) & set(
        inv.loc[inv["status"] != "not_costed", "need"]
    )
    assert out["scope"]["not_costed"] == not_costed_count(inv) == len(left_out) == 4


def test_no_amount_and_no_other_row_moves(tmp_path, monkeypatch):
    hours = (LIGHT, (2040, 19, {**H7, "DC_LOAD": -30.0}, {}), (2060, 3, H7, {}))
    kinds = {"switchgear": [sg("SG110", 110.0, 31.5, 100e3)]}
    new = _run(tmp_path, hours=hours, kinds=kinds)
    monkeypatch.setattr(campus_invest, "not_costed", lambda *a: [])
    old = _run(tmp_path, hours=hours, kinds=kinds)
    pd.testing.assert_frame_equal(new["cost"], old["cost"])
    rows = new["investment"][new["investment"]["status"] != "not_costed"].reset_index(
        drop=True
    )
    pd.testing.assert_frame_equal(rows, old["investment"])
    assert (rows["action"] == "renew").any()  # replacements in later periods, too
    assert campus_invest.ranked_annual(
        new["investment"]
    ) == campus_invest.ranked_annual(old["investment"])


def test_no_amount_and_no_other_row_moves_in_the_joint_optimisation(
    tmp_path, monkeypatch
):
    spec, table, sel, lib, req = joint_case(tmp_path)
    new = select_assets_milp(
        spec, table, sel, lib, req, PROFILE, period_years={2030: 50}
    )
    monkeypatch.setattr(campus_invest, "not_costed", lambda *a: [])
    old = select_assets_milp(
        spec, table, sel, lib, req, PROFILE, period_years={2030: 50}
    )
    assert new["fallback"] is None and new["summary"] == old["summary"]
    pd.testing.assert_frame_equal(new["cost"], old["cost"])
    rows = new["investment"][new["investment"]["status"] != "not_costed"].reset_index(
        drop=True
    )
    pd.testing.assert_frame_equal(rows, old["investment"])
    assert (rows["action"] == "renew").any()
    assert new["scope"]["not_costed"] == len(new["investment"]) - len(rows) > 0


def _unit_called_as_the_grid():
    campus = wide_cable_spec()["campus"]
    pv = campus["units"].pop("PV1")
    campus["units"][str(GRID_FEEDER)] = {**pv, "bus": campus["pcc"]["bus"]}
    return campus


def test_a_unit_named_grid_connection_keeps_its_own_bay(tmp_path):
    campus = _unit_called_as_the_grid()
    at_pcc = feeders(campus, "PCC", {"grid connection"})
    assert at_pcc == ["TR1", "TR2", "grid connection", GRID_FEEDER]
    entry = {"i_rated_ka": t(1.25)}
    currents = {
        ("PCC", "TR1"): 0.1,
        ("PCC", "TR2"): 0.1,
        ("PCC", "grid connection"): 0.2,
        ("PCC", GRID_FEEDER): 3.0,
    }
    rule = BayRule(frozenset({"grid connection"}), 0.2)
    path = tmp_path / "currents.csv"
    currents_table(currents).to_csv(path, index=False)
    for got in (currents, read_currents(path)):
        assert got == currents
        assert rule.per_feeder(campus, "PCC", entry, got) == {
            "TR1": 1,
            "TR2": 1,
            "grid connection": 1,
            GRID_FEEDER: 3,
        }
        assert rule.note(campus, "PCC", entry, got).startswith(
            "grid connection has 3 bays: 3,600 A"
        )


def test_an_older_runs_currents_name_the_grid(tmp_path):
    path = tmp_path / "currents.csv"
    path.write_text("bus,feeder,i_ka\nPCC,grid connection,0.4\nPCC,NA,0.1\n")
    assert read_currents(path) == {("PCC", GRID_FEEDER): 0.4, ("PCC", "NA"): 0.1}


def test_an_earthing_transformer_is_named_only_at_its_bus():
    campus = wide_cable_spec()["campus"]
    campus["earthing_transformers"] = {"ET1": {"bus": "MV1", "x0_ohm": t(10.0)}}
    rule, entry = BayRule(frozenset(), 0.2), {"i_rated_ka": t(100.0)}
    currents = {(b, f): 0.1 for b in ("PCC", "MV1") for f in feeders(campus, b, ())}
    assert "ET1" not in feeders(campus, "MV1", ())
    assert rule.note(campus, "MV1", entry, currents) == (
        "the earthing transformer “ET1” has no bay of its own in this count"
    )
    assert rule.note(campus, "PCC", entry, currents) == ""


def test_equipment_the_library_has_no_kind_for_has_a_row_and_is_counted(tmp_path):
    spec = wide_cable_spec()
    spec["campus"]["buses"]["MV9"] = {"vn_kv": 20.0}
    spec["campus"]["earthing_transformers"] = {"ET1": {"bus": "MV1", "x0_ohm": t(10.0)}}
    spec["campus"]["series_capacitors"] = {
        "SC1": {"from_bus": "MV1", "to_bus": "MV9", "xc_ohm": t(0.1)}
    }
    out, before = _run(tmp_path, spec), _run(tmp_path)
    for need, kind in (
        ("earthing transformer ET1", "earthing transformers"),
        ("series capacitor SC1", "series capacitors"),
    ):
        r = row(out, need)
        assert (r["status"], r["existing"], r["units"], _empty(r)) == (
            "not_costed",
            False,
            0,
            True,
        )
        assert r["reason"] == (
            f"no price: the equipment library has no {kind}, and the campus file does not say whether it exists"
        )
    assert out["scope"]["not_costed"] == before["scope"]["not_costed"] + 2
    pd.testing.assert_frame_equal(out["cost"], before["cost"])


def test_every_block_of_the_campus_file_is_known_to_the_investment_table():
    """A new block of equipment needs a row of its own, or a place in this list with the reason it has none."""
    a_need_or_a_row = {
        "transformers",
        "cables",
        "buses",  # its switchgear
        "compensation",
        "earthing_transformers",
        "series_capacitors",
    }
    no_equipment_of_the_grid = {
        "name",
        "f_hz",
        "pcc",
        "island",
        "vendor_models",
        "units",  # costed with the project itself
        "relays",  # part of the switchgear
    }
    # The investment refuses a campus with switches (``schema/switches.refuse_switches``): there is no table
    # then, so none that could miss their row. When it reads them, they need a row or a reason here.
    no_table_with_them = {"switches", "interlocks"}
    assert (
        ingest_campus._TOP
        == a_need_or_a_row | no_equipment_of_the_grid | no_table_with_them
    )


@pytest.mark.parametrize(
    ("years", "words"),
    [
        (
            (2040, math.inf),
            "nothing to buy: loaded to at most 60.0 % in every hour and case",
        ),
        (
            (2050, math.inf),
            "nothing to buy: the cable stands in no period of the study",
        ),
        ((2000, 10), "nothing to buy: the cable stands in no period of the study"),
    ],
)
def test_a_cables_cases_are_those_of_the_periods_it_stands_in(years, words):
    """Two periods with two cases each. A cable built in 2040 has a loading in two of the four, and that is all of its."""
    from gridspine.static.campus_not_costed import _cable_reason

    stands = years[0] <= 2040 < years[0] + years[1]
    study = SimpleNamespace(
        campus=SimpleNamespace(branch_years={"CB1": years}),
        flows={(2030, 7): dict.fromkeys(range(2)), (2040, 7): dict.fromkeys(range(2))},
        line=pd.DataFrame(
            {
                "cable": "CB1",
                "loading_pct": [
                    math.nan,
                    math.nan,
                    *([60.0, 55.0] if stands else [math.nan] * 2),
                ],
            }
        ),
    )
    assert _cable_reason(study, "CB1", ()).startswith(words)
