# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""A switchgear rating that rests on an assumed highest grid fault level says so (engine check E6-24)."""

import math

import pandas as pd
import pytest

from gridspine.ingest.campus import build_campus
from gridspine.static import campus_sc
from gridspine.static import fault_level_assumed as fla
from gridspine.static.branch_years import at_period
from gridspine.static.campus_ratings import SwitchgearAssumptions, choose_switchgear
from gridspine.static.campus_sc import campus_fault_levels
from tests.gridspine.test_campus import campus_spec, t

NONE = {2030: set()}
ALL = {2030: {"BESS1", "PV1", "GEN1"}}
SQRT3_U = math.sqrt(3) * 110.0


def _campus(source="assumed", rated=40.0, bus="PCC", sk_max=3000.0, rx=0.1, **pcc):
    spec = campus_spec()
    c = spec["campus"]
    c["pcc"].update(sk_max_mva=t(sk_max, source), rx_max=t(rx), **pcc)
    (c["pcc"] if bus == "PCC" else c["buses"][bus])["ik_rated_ka"] = t(
        rated, "datasheet"
    )
    return build_campus(spec)


def _levels(campus, installed):
    return pd.concat(
        [
            campus_fault_levels(campus, units).assign(period=p)
            for p, units in installed.items()
        ],
        ignore_index=True,
    )


def _declared(campus, installed=NONE, bus="PCC"):
    out = fla.annotate_short_circuit(campus, installed, _levels(campus, installed))
    return out.set_index("bus").loc[bus]


@pytest.mark.parametrize("source", ["measured", "datasheet", "user", "project"])
def test_a_stated_highest_level_leaves_the_tables_as_they_were(source):
    campus = _campus(source)
    sc = _levels(campus, NONE)
    pd.testing.assert_frame_equal(fla.annotate_short_circuit(campus, NONE, sc), sc)
    sg = choose_switchgear(sc, None, 50, 0.2)
    pd.testing.assert_frame_equal(fla.annotate_ratings(campus, NONE, sg, 0.2), sg)


def test_a_declared_rating_on_one_busbar_holds_to_the_hand_value():
    # no plant: Ik'' = S / (sqrt(3) U), so 40 kA at 110 kV is sqrt(3) 110 40 = 7621 MVA; the peak does not bind
    row = _declared(_campus())
    assert row.holds_to_mva == pytest.approx(SQRT3_U * 40.0, rel=1e-3)
    assert row.holds_to_mva <= SQRT3_U * 40.0
    assert "highest grid fault level is assumed (3000 MVA)" in row.on_assumed
    assert "“Maximum short-circuit power (MVA)”" in row.on_assumed
    assert f"holds up to {row.holds_to_mva:.0f} MVA" in row.on_assumed


def test_the_peak_can_decide_the_level():
    # R/X 0.01: kappa = 1.02 + 0.98 exp(-0.03), so ip reaches 2.5 x 40 kA before Ik'' reaches 40 kA
    kappa = 1.02 + 0.98 * math.exp(-0.03)
    hand = SQRT3_U * 2.5 * 40.0 / (math.sqrt(2) * kappa)
    assert hand < SQRT3_U * 40.0
    assert _declared(_campus(rx=0.01)).holds_to_mva == pytest.approx(hand, rel=1e-3)


def test_a_chosen_rating_holds_to_the_level_its_own_check_fails_at():
    # 3000 MVA gives 15.75 kA; with 20 % margin the ladder's 20 kA is chosen. Ith = 1.0169 Ik'' governs it
    # (kappa 1.746, m = 0.0341 over 1 s at 50 Hz), so it holds to sqrt(3) 110 20 / 1.0169 = 3747 MVA and is chosen
    # with the margin up to 3747 / 1.2 = 3122 MVA.
    campus = _campus()
    sg = choose_switchgear(_levels(campus, NONE), None, 50, 0.2)
    row = fla.annotate_ratings(campus, NONE, sg, 0.2).set_index("bus").loc["PCC"]
    assert row.chosen_ka == 20.0
    assert row.holds_to_mva == pytest.approx(3747.0, rel=1e-3)
    assert row.chosen_to_mva == pytest.approx(3122.0, rel=1e-3)
    assert (
        f"chosen with the 20 % margin up to {row.chosen_to_mva:.0f} MVA"
        in row.on_assumed
    )


def test_behind_a_transformer_the_figure_is_where_the_check_turns_to_fail():
    campus = _campus(bus="MV1", rated=20.0)
    holds = _declared(campus, ALL, "MV1").holds_to_mva

    def at(sk):
        return campus_fault_levels(
            _campus(bus="MV1", rated=20.0, sk_max=sk), ALL[2030]
        ).set_index("bus")

    assert (
        at(holds).at["MV1", "adequate"] and not at(holds * 1.01).at["MV1", "adequate"]
    )


def test_a_rating_the_grid_cannot_reach_says_any_level_and_still_states_the_assumption():
    row = _declared(_campus(bus="MV1", rated=200.0), ALL, "MV1")
    assert math.isnan(row.holds_to_mva)
    assert (
        "assumed (3000 MVA)" in row.on_assumed
        and "holds at any grid fault level" in row.on_assumed
    )


def test_the_weakest_period_decides():
    campus = _campus(bus="MV1", rated=20.0)
    both = {2030: set(), 2040: ALL[2030]}
    assert _declared(campus, both, "MV1").holds_to_mva.iloc[0] == pytest.approx(
        _declared(campus, ALL, "MV1").holds_to_mva, rel=1e-3
    )


def _from_2040(rated, second="built in 2040"):
    """``_campus`` rated at MV1, its second transformer built in 2040, there from the start, or left out."""
    spec = campus_spec()
    c = spec["campus"]
    c["pcc"].update(sk_max_mva=t(3000.0, "assumed"), rx_max=t(0.1))
    c["buses"]["MV1"]["ik_rated_ka"] = t(rated, "datasheet")
    if second == "built in 2040":
        c["transformers"]["TR2"]["build_year"] = t(2040)
    elif second == "left out":
        del c["transformers"]["TR2"]
    return spec


@pytest.mark.parametrize(
    ("rated", "periods", "same_as"),
    [(10.5, (2030,), "left out"), (20.0, (2030, 2040), "there")],
)
def test_each_period_is_calculated_with_the_branches_that_stand_in_it(
    rated, periods, same_as
):
    installed = {p: set() for p in periods}
    campus = build_campus(_from_2040(rated))
    table = pd.concat(
        [
            campus_fault_levels(at_period(campus, p), set()).assign(period=p)
            for p in periods
        ],
        ignore_index=True,
    )
    row = fla.annotate_short_circuit(campus, installed, table).set_index("bus")
    want = _declared(build_campus(_from_2040(rated, same_as)), NONE, "MV1")
    assert math.isfinite(want.holds_to_mva)
    assert set(row.loc[["MV1"], "holds_to_mva"]) == {want.holds_to_mva}
    assert set(row.loc[["MV1"], "on_assumed"]) == {want.on_assumed}


def test_the_invested_scorecard_takes_each_period_with_its_branches():
    from gridspine.drivers import campus_study as cs

    def row(second):
        spec = _from_2040(10.5, second)
        hourly = pd.DataFrame({"period": [2030], "status": [0], "unit_id": ["GEN1"]})
        table = pd.DataFrame(
            [
                {
                    "check": "switchgear",
                    "status_as_is": "pass",
                    "detail": "",
                    "status_with_measures": "pass",
                    "detail_with_measures": "",
                }
            ]
        )
        return cs._mark_invested(hourly, spec, spec, table).iloc[0]

    got, want = row("built in 2040"), row("left out")
    assert "holds up to" in want.on_assumed
    assert got.on_assumed == want.on_assumed
    assert got.on_assumed_with_measures == want.on_assumed_with_measures


def _invested(described, bought, check="switchgear", unit="GEN1"):
    """The scorecard row of the invest step for a period in which ``unit`` does not run."""
    from gridspine.drivers import campus_study as cs

    hourly = pd.DataFrame({"period": [2030], "status": [0], "unit_id": [unit]})
    table = _scorecard().assign(check=check, detail="", detail_with_measures="")
    return cs._mark_invested(hourly, described, bought, table).iloc[0]


def test_each_side_of_the_invested_scorecard_has_its_own_condition():
    described, bought = _from_2040(20.0, "there"), _from_2040(25.0, "there")
    row = _invested(described, bought)
    assert row.on_assumed == _invested(described, described).on_assumed
    assert row.on_assumed_with_measures == _invested(bought, bought).on_assumed
    assert "holds up to" in row.on_assumed
    assert row.on_assumed != row.on_assumed_with_measures


def test_the_invested_scorecard_counts_a_statcom():
    """A statcom has no row in the hourly table, and still feeds the fault."""
    spec = _from_2040(20.0, "there")
    without = _invested(spec, spec)
    spec["campus"]["compensation"] = [
        {"name": "ST1", "bus": "MV1", "kind": "statcom", "q_mvar": t(40.0)}
    ]
    want = _declared(build_campus(spec), NONE, "MV1").on_assumed
    row = _invested(spec, spec)
    for said in (row.on_assumed, row.on_assumed_with_measures):
        assert said.startswith(want) and said != without.on_assumed


def test_the_invested_scorecard_judges_the_switches(monkeypatch):
    """The purchase refuses a campus with switches today; its scorecard is ready for one."""
    from functools import partial

    from gridspine.drivers import campus_study as cs
    from tests.gridspine.test_switches_study import mill, rated

    reads = partial(build_campus, reader="gridspine.static.switches")
    monkeypatch.setattr(cs, "build_campus", reads)
    spec = rated(mill("A"))
    spec["campus"]["pcc"]["sk_max_mva"]["source"] = "assumed"
    row = _invested(spec, spec, "switch_fault_level")
    for said in (row.on_assumed, row.on_assumed_with_measures):
        assert "assumed" in said and "holds" in said


def test_only_the_units_that_run_in_a_period_feed_its_fault():
    from gridspine.drivers import campus_study as cs

    hourly = pd.DataFrame(
        {
            "period": [2030, 2030, 2040, 2040],
            "status": [1, 0, 0, 0],
            "unit_id": ["GEN1", "PV1", "GEN1", "PV1"],
        }
    )
    assert cs._installed(hourly) == {2030: {"GEN1"}, 2040: set()}


def test_a_rating_that_fails_at_the_assumed_level_itself_gets_no_figure():
    levels = fla._Levels(_campus(), NONE)
    with pytest.raises(fla._Unsettled, match=fla.NOT_SETTLED):
        levels.highest(("bus", "PCC"), 3000.0, lambda ik, ip: False)


def test_a_verdict_withheld_for_its_branch_years_gets_no_condition(tmp_path):
    """A row that is not judged says why, and not up to which level it would hold."""
    import json

    from gridspine.drivers import campus_study as cs
    from tests.gridspine.test_switches_study import mill, rated, study

    spec = rated(mill("A"))
    spec["campus"]["pcc"]["sk_max_mva"]["source"] = "assumed"
    run, _, rows = study(tmp_path, spec, {0: {}})
    assert rows.loc["switchgear"].status_as_is == "pass"
    (run / cs.BRANCH_YEARS_JSON).write_text(json.dumps({"later": {"TR1": [2030]}}))
    row = cs.size_campus(run)["compliance"].set_index("check").loc["switchgear"]
    assert row.status_as_is == "unknown" and "Not judged" in row.detail
    assert "holds" not in row.detail and pd.isna(row.get("on_assumed"))


def test_a_copy_of_the_lowest_level_is_named_as_one():
    said = _declared(_campus(sk_max=2000.0)).on_assumed
    assert "assumed to be the same as the lowest (2000 MVA)" in said


def test_a_failing_rating_gets_no_condition():
    row = _declared(_campus(rated=10.0))
    assert not row.adequate and pd.isna(row.on_assumed)


def test_no_figure_when_the_calculation_does_not_settle(monkeypatch):
    campus = _campus()
    sc = _levels(campus, NONE)

    def broken(*a, **k):
        raise RuntimeError("no solution")

    monkeypatch.setattr(fla, "campus_fault_levels", broken)
    row = fla.annotate_short_circuit(campus, NONE, sc).set_index("bus").loc["PCC"]
    assert math.isnan(row.holds_to_mva) and "did not settle" in row.on_assumed
    assert row[fla.UNSETTLED_COLUMN] == fla.NOT_SETTLED
    held = fla.annotate_short_circuit(campus, NONE, sc.assign(rated_ka=None))
    assert (
        held[fla.UNSETTLED_COLUMN] == ""
    ).all()  # nothing declared: nothing to settle


SAID = "The highest grid fault level is assumed."


def _rows(kind, ratings):
    """Declared ratings ``{name: figure or reason}``; an infinite figure is "any level"."""
    return pd.DataFrame(
        [
            {
                kind: name,
                "on_assumed": f"{SAID} {fla._no_figure(v) if isinstance(v, str) else fla._holds(v)}",
                "holds_to_mva": math.nan if isinstance(v, str) else fla._shown(v),
                fla.UNSETTLED_COLUMN: v if isinstance(v, str) else "",
            }
            for name, v in ratings.items()
        ]
    )


@pytest.mark.parametrize("kind", ["bus", "switch"])
@pytest.mark.parametrize("a", [5000.0, math.inf])
def test_a_rating_that_did_not_settle_comes_before_every_other_one(kind, a, tmp_path):
    """A holds up to 5000 MVA, or at any level; B did not settle, so nobody knows that B holds as much."""
    table = _rows(kind, {"A": a, "B": fla.NOT_SETTLED})
    said = fla.condition_of(table, kind)
    assert (
        said
        == f"{SAID} No figure for how high “B” holds: the short-circuit calculation did not settle."
    )
    # as a file gives it back: the empty reason is NaN
    table.to_csv(tmp_path / "t.csv", index=False)
    assert fla.condition_of(pd.read_csv(tmp_path / "t.csv"), kind) == said


def test_ratings_without_a_figure_are_named_five_at_most_and_by_reason():
    def said(n):
        return fla.condition_of(_rows("bus", {f"B{i}": "why" for i in range(n)}))

    assert said(2) == f"{SAID} No figure for how high “B0” and “B1” hold: why."
    assert (
        said(5)
        == f"{SAID} No figure for how high “B0”, “B1”, “B2”, “B3” and “B4” hold: why."
    )
    assert (
        said(7)
        == f"{SAID} No figure for how high “B0”, “B1”, “B2”, “B3”, “B4” and 2 more hold: why."
    )
    both = fla.condition_of(_rows("bus", {"A": "one", "B": 5000.0, "C": "two"}))
    assert both == (
        f"{SAID} No figure for how high “A” holds: one. No figure for how high “C” holds: two."
    )


@pytest.mark.parametrize("kind", ["bus", "switch"])
def test_settled_ratings_keep_the_lowest_figure_and_any_level(kind):
    lowest = fla.condition_of(_rows(kind, {"A": 5000.0, "B": math.inf}), kind)
    assert (
        lowest
        == f"{SAID} This rating holds up to 5000 MVA. (Lowest figure of the declared ratings: A.)"
    )
    both = fla.condition_of(_rows(kind, {"A": math.inf, "B": math.inf}), kind)
    assert both.startswith(f"{SAID} This rating {fla.ANY_LEVEL}.")


def _scorecard(status="pass"):
    return pd.DataFrame(
        [
            {
                "check": "switchgear",
                "status_as_is": status,
                "status_with_measures": status,
                "detail": "every rated bus",
            }
        ]
    )


def test_the_scorecard_pass_stays_a_pass_and_carries_the_condition():
    campus = _campus()
    sc = fla.annotate_short_circuit(campus, NONE, _levels(campus, NONE))
    row = fla.mark_compliance(_scorecard(), sc).iloc[0]
    assert row.status_as_is == "pass" and row.status_with_measures == "pass"
    assert (
        row.on_assumed.startswith("The highest grid fault level is assumed")
        and "PCC" in row.on_assumed
    )
    assert row.detail == f"{row.on_assumed} every rated bus"
    assert row.on_assumed_with_measures == row.on_assumed


def test_the_scorecard_leaves_not_rated_alone():
    campus = _campus()
    sc = fla.annotate_short_circuit(campus, NONE, _levels(campus, NONE))
    table = _scorecard("not_rated")
    out = fla.mark_compliance(table, sc, assumed=fla.assumption(campus))
    pd.testing.assert_frame_equal(out, table)


def test_a_fail_stays_a_fail_and_names_the_assumed_level_and_the_field():
    campus = _campus(rated=10.0)
    sc = fla.annotate_short_circuit(campus, NONE, _levels(campus, NONE))
    said = fla.assumption(campus)
    row = fla.mark_compliance(_scorecard("fail"), sc, assumed=said).iloc[0]
    assert row.status_as_is == "fail" and row.status_with_measures == "fail"
    assert "assumed (3000 MVA)" in said and "Maximum short-circuit power" in said
    assert row.on_assumed == said and row.on_assumed_with_measures == said
    assert row.detail == f"{said} every rated bus" and "holds" not in said
    assert fla.assumption(_campus("datasheet")) is None


def _study(tmp_path, source=None, rated=None):
    """
    A drafted hub run through sizing, rating and the purchase; ``source`` states its highest level,
    ``rated`` the switchgear at the PCC.
    """
    import json

    from gridspine.drivers import campus_study as cs
    from tests.gridspine.test_campus_built_limit import draft_campus, hub

    n = hub(5.0)
    n.links.loc["electrolyser", ["marginal_cost"]] = 0.0
    n.buses.drop(
        columns="eh_sk_mva", errors="ignore", inplace=True
    )  # no fault level in the project
    spec = draft_campus(n).spec
    if source:
        spec["campus"]["pcc"]["sk_max_mva"]["source"] = source
    else:
        assert spec["campus"]["pcc"]["sk_max_mva"]["source"] == "assumed"
    if rated:
        spec["campus"]["pcc"]["ik_rated_ka"] = t(rated)
    path, run = tmp_path / "network.nc", tmp_path / "run"
    n.export_to_netcdf(str(path))
    cs.prepare_campus(run, spec, path)
    cs.rank_campus(run)
    cs.size_campus(run)
    out = cs.rate_campus(run)
    cs.invest_campus(run)
    requirement = json.loads((run / cs.REQUIREMENT_JSON).read_text())
    return cs, run, out, requirement


def test_a_study_on_an_assumed_level_says_so_on_every_table(tmp_path):
    cs, run, out, requirement = _study(tmp_path)
    assert requirement["assumed_fault_rule"] == cs.ASSUMED_FAULT_RULE
    sg = out["switchgear"]
    assert (
        sg["on_assumed"].str.startswith("The highest grid fault level is assumed").all()
    )
    assert (sg["holds_to_mva"].isna() | (sg["holds_to_mva"] > 0)).all()
    # the count of bays stands beside it (E6-10)
    assert (sg["bays"] >= 1).all()
    # the purchase rated its buses: the scorecard with measures passes, and says on what
    invested = (
        pd.read_csv(run / cs.COMPLIANCE_INVESTED_CSV)
        .set_index("check")
        .loc["switchgear"]
    )
    assert invested.status_with_measures == "pass"
    assert invested.on_assumed_with_measures in invested.detail_with_measures


def test_a_stated_level_leaves_the_study_files_without_the_new_words(tmp_path):
    cs, run, _, requirement = _study(tmp_path, "datasheet")
    assert "assumed_fault_rule" not in requirement
    for name in (
        cs.SHORT_CIRCUIT_CSV,
        cs.COMPLIANCE_CSV,
        cs.SWITCHGEAR_RATING_CSV,
        cs.COMPLIANCE_INVESTED_CSV,
    ):
        assert not [
            c for c in pd.read_csv(run / name).columns if "assumed" in c or "holds" in c
        ], name


def test_a_campus_with_switches_says_so_for_its_buses_and_its_switches(tmp_path):
    from gridspine.drivers import campus_study as cs
    from tests.gridspine.test_switches_study import mill, rated, study

    spec = rated(mill("A"))
    spec["campus"]["pcc"]["sk_max_mva"]["source"] = "assumed"
    run, _, rows = study(tmp_path, spec, {0: {}})
    for check in ("switchgear", "switch_fault_level"):
        row = rows.loc[check]
        assert row.status_as_is == "pass" and row.on_assumed in row.detail, check
    for name, key in ((cs.SHORT_CIRCUIT_CSV, "bus"), (cs.SC_SWITCH_CSV, "switch")):
        table = pd.read_csv(run / name)
        said = table[table["on_assumed"].notna()]
        assert len(said), name
        assert said["on_assumed"].str.contains("holds").all(), name


def test_the_peak_decides_a_chosen_rating_with_the_margin():
    # R/X 0.01 and no plant: 3000 MVA is 15.75 kA, kappa 1.97, so ip = 43.9 kA, with 20 % 52.7 kA: 20 kA (peak 50)
    # falls short and 25 kA (peak 62.5) is chosen. Over 10 s the thermal current is near Ik'', so the peak
    # decides: up to 62.5 / (sqrt(2) kappa) kA, and that / 1.2 with the margin.
    kappa = 1.02 + 0.98 * math.exp(-0.03)
    hand = SQRT3_U * 62.5 / (math.sqrt(2) * kappa)
    sa = SwitchgearAssumptions(tk_s=10.0, tkr_s=10.0)
    campus = _campus(rx=0.01)
    sg = choose_switchgear(_levels(campus, NONE), None, 50, 0.2, sa)
    row = fla.annotate_ratings(campus, NONE, sg, 0.2, sa).set_index("bus").loc["PCC"]
    assert row.chosen_ka == 25.0
    assert row.holds_to_mva == pytest.approx(hand, rel=1e-3)
    assert row.chosen_to_mva == pytest.approx(hand / 1.2, rel=1e-3)


def test_without_a_margin_there_is_no_margin_sentence():
    campus = _campus()
    sg = choose_switchgear(_levels(campus, NONE), None, 50, 0.0)
    row = fla.annotate_ratings(campus, NONE, sg, 0.0).set_index("bus").loc["PCC"]
    assert "margin" not in row.on_assumed and math.isnan(row.chosen_to_mva)


def test_a_fail_in_one_period_leaves_the_bus_without_a_condition():
    # MV1 passes without plant and fails with it: the rating fails, whatever the other period says
    campus = _campus(bus="MV1", rated=18.0)
    sc = _levels(campus, {2030: set(), 2040: ALL[2030]})
    mv1 = sc[sc.bus == "MV1"]
    assert sorted(mv1.adequate) == [False, True]
    out = fla.annotate_short_circuit(campus, {2030: set(), 2040: ALL[2030]}, sc)
    assert out[out.bus == "MV1"].on_assumed.isna().all()


def test_a_bus_with_no_calculated_duty_gets_no_figure():
    levels = fla._Levels(_campus(), NONE)
    with pytest.raises(fla._Unsettled):
        levels.highest(("bus", "no such bus"), 3000.0, lambda ik, ip: True)


def test_the_scorecard_keeps_its_input_and_marks_only_the_side_asked():
    buses = pd.DataFrame(
        {"bus": ["PCC"], "on_assumed": ["Said."], "holds_to_mva": [4000.0]}
    )
    table = pd.DataFrame(
        {
            "check": ["switchgear"],
            "status_as_is": ["pass"],
            "status_with_measures": ["pass"],
            "detail": [float("nan")],
            "detail_with_measures": [""],
        }
    )
    before = table.copy()
    out = fla.mark_compliance(table, buses)
    pd.testing.assert_frame_equal(table, before)
    assert out.detail[0] == "Said. (Lowest figure of the declared ratings: PCC.)"
    assert "on_assumed_with_measures" not in out
    nothing = fla.mark_compliance(table, buses.drop(columns="on_assumed"))
    pd.testing.assert_frame_equal(nothing, before)


# -- how many calculations one search takes, and its stop --

BOARDS = {"PCC": 40.0, "MV1": 25.0, "MV2": 31.5}


def _many(ratings=BOARDS):
    spec = campus_spec()
    c = spec["campus"]
    c["pcc"].update(sk_max_mva=t(3000.0, "assumed"), rx_max=t(0.1))
    for bus, ka in ratings.items():
        (c["pcc"] if bus == "PCC" else c["buses"][bus])["ik_rated_ka"] = t(
            ka, "datasheet"
        )
    return build_campus(spec)


@pytest.fixture
def calculated(monkeypatch):
    """The grid levels the fault calculation was asked for, one entry per calculation."""
    asked, real = [], fla.campus_fault_levels

    def counted(campus, installed, **k):
        asked.append(float(campus.net.ext_grid["s_sc_max_mva"].iloc[0]))
        return real(campus, installed, **k)

    monkeypatch.setattr(fla, "campus_fault_levels", counted)
    return asked


def test_ratings_of_different_size_share_their_levels(calculated):
    campus = _many()
    out = fla.annotate_short_circuit(campus, ALL, _levels(campus, ALL))
    holds = out.set_index("bus")["holds_to_mva"][list(BOARDS)]
    assert (
        len(calculated) == len(set(calculated)) <= 2 + 17 * holds.notna().sum()
    )  # no level twice


def test_busbars_and_switches_share_one_search(monkeypatch):
    """The switches of a campus are judged from the levels its busbars were already calculated at."""
    from tests.gridspine.test_switches_study import mill, rated

    spec = rated(mill("A"))
    spec["campus"]["pcc"]["sk_max_mva"]["source"] = "assumed"
    campus = build_campus(spec, reader="gridspine.static.switches")
    asked, real = [], fla.position_fault_levels

    def counted(c, installed):
        asked.append(float(c.net.ext_grid["s_sc_max_mva"].iloc[0]))
        return real(c, installed)

    monkeypatch.setattr(fla, "position_fault_levels", counted)
    units = {2030: set()}
    inner, one = [], campus_sc.campus_fault_levels
    with monkeypatch.context() as m:
        m.setattr(
            campus_sc,
            "campus_fault_levels",
            lambda *a, **k: inner.append(1) or one(*a, **k),
        )
        buses, switches, calculations = fla.fault_tables(campus, units[2030])
    assert calculations == len(inner) > 1  # every position counts, once
    asked.clear()
    together = fla.annotate_faults(campus, units, buses, switches)
    assert len(asked) == len(set(asked))
    alone = (
        fla.annotate_short_circuit(campus, units, buses),
        fla.annotate_short_circuit(campus, units, switches, "switch"),
    )
    assert alone[1]["on_assumed"].notna().any()
    for got, want in zip(together, alone):
        pd.testing.assert_frame_equal(got, want)


def test_a_site_that_needs_too_many_calculations_gets_its_reason_and_no_figure(
    calculated, monkeypatch
):
    campus = _many()
    sc = _levels(campus, ALL)
    calculated.clear()
    monkeypatch.setattr(fla, "MAX_CALCULATIONS", 5)
    out = fla.annotate_short_circuit(campus, ALL, sc).set_index("bus")
    assert len(calculated) == 5
    row = out.loc["PCC"]
    assert math.isnan(row.holds_to_mva) and row[fla.UNSETTLED_COLUMN] == fla.TOO_MANY
    assert row.on_assumed.endswith(f"No figure for how high it holds: {fla.TOO_MANY}.")
    assert fla.TOO_MANY in fla.condition_of(out.reset_index())


def test_the_limit_counts_every_period_and_is_not_passed(calculated, monkeypatch):
    campus = _many()
    units = {2030: set(), 2035: set()}
    sc = _levels(campus, units)
    calculated.clear()
    monkeypatch.setattr(fla, "MAX_CALCULATIONS", 5)
    fla.annotate_short_circuit(campus, units, sc)
    assert len(calculated) == 4  # a third level would be six


def test_a_chosen_rating_keeps_its_figure_when_only_the_margin_has_none(monkeypatch):
    campus = _campus()
    sg = choose_switchgear(_levels(campus, NONE), None, 50, 0.2)
    sg = sg[sg["bus"] == "PCC"]
    full = fla.annotate_ratings(campus, NONE, sg, 0.0).iloc[0]
    levels = fla._Levels(campus, NONE)
    levels.highest(("bus", "PCC"), 3000.0, lambda ik, ip: ik <= 19.67)
    monkeypatch.setattr(fla, "MAX_CALCULATIONS", levels.spent + 1)
    row = fla.annotate_ratings(campus, NONE, sg, 0.2).iloc[0]
    assert row.holds_to_mva == full.holds_to_mva and math.isnan(row.chosen_to_mva)
    assert row.on_assumed == (
        f"{full.on_assumed} No figure for how high it is chosen with the 20 % margin: {fla.TOO_MANY}."
    )


@pytest.mark.parametrize("stage", ["declared", "chosen"])
def test_a_stop_ends_the_search_between_two_levels(calculated, stage):
    from gridspine.static.parallel import Stopped

    campus = _many()
    sc = _levels(campus, NONE)
    sg = choose_switchgear(sc, None, 50, 0.2)
    calculated.clear()

    def stop():
        return len(calculated) == 3

    with pytest.raises(Stopped):
        if stage == "declared":
            fla.annotate_faults(campus, NONE, sc, should_stop=stop)
        else:
            fla.annotate_ratings(campus, NONE, sg, 0.2, should_stop=stop)
    assert len(calculated) == 3


def test_the_stages_hand_their_stop_to_the_search(tmp_path, monkeypatch):
    """A stop first asked for inside the search ends sizing, rating and purchase."""
    from gridspine.static.parallel import Stopped

    cs, run, _, _ = _study(tmp_path, rated=60.0)
    inside, real = [], fla._Levels.__call__

    def entered(self, mva):
        inside.append(mva)
        return real(self, mva)

    monkeypatch.setattr(fla._Levels, "__call__", entered)
    for stage, written in (
        (cs.size_campus, cs.COMPLIANCE_CSV),
        (cs.rate_campus, cs.SWITCHGEAR_RATING_CSV),
        (cs.invest_campus, cs.COMPLIANCE_INVESTED_CSV),
    ):
        inside.clear()
        (run / written).unlink()
        # which processes ran is not a result
        before = {
            f: f.stat().st_mtime_ns for f in run.iterdir() if f.name != cs.WORKERS_JSON
        }
        with pytest.raises(Stopped):
            stage(run, should_stop=lambda: bool(inside))
        assert len(inside) == 1
        after = {
            f: f.stat().st_mtime_ns for f in run.iterdir() if f.name != cs.WORKERS_JSON
        }
        assert after == before, f"{stage.__name__} wrote a file before it stopped"
        if stage is not cs.invest_campus:
            stage(run)
