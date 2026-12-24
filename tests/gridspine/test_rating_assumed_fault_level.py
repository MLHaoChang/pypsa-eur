# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""A switchgear rating that rests on an assumed highest grid fault level says so (engine check E6-24)."""

import math

import pandas as pd
import pytest

from gridspine.ingest.campus import build_campus
from gridspine.static import fault_level_assumed as fla
from gridspine.static.campus_ratings import choose_switchgear
from gridspine.static.campus_sc import campus_fault_levels
from tests.gridspine.test_campus import campus_spec, t

NONE = {2030: set()}
ALL = {2030: {"BESS1", "PV1", "GEN1"}}
SQRT3_U = math.sqrt(3) * 110.0


def _campus(source="assumed", rated=40.0, bus="PCC", sk_max=3000.0, rx=0.1, **pcc):
    spec = campus_spec()
    c = spec["campus"]
    c["pcc"].update(sk_max_mva=t(sk_max, source), rx_max=t(rx), **pcc)
    (c["pcc"] if bus == "PCC" else c["buses"][bus])["ik_rated_ka"] = t(rated, "datasheet")
    return build_campus(spec)


def _levels(campus, installed):
    return pd.concat(
        [campus_fault_levels(campus, units).assign(period=p) for p, units in installed.items()],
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
    assert f"chosen with the 20 % margin up to {row.chosen_to_mva:.0f} MVA" in row.on_assumed


def test_behind_a_transformer_the_figure_is_where_the_check_turns_to_fail():
    campus = _campus(bus="MV1", rated=20.0)
    holds = _declared(campus, ALL, "MV1").holds_to_mva
    at = lambda sk: campus_fault_levels(_campus(bus="MV1", rated=20.0, sk_max=sk), ALL[2030]).set_index("bus")
    assert at(holds).at["MV1", "adequate"] and not at(holds * 1.01).at["MV1", "adequate"]


def test_a_rating_the_grid_cannot_reach_says_any_level_and_still_states_the_assumption():
    row = _declared(_campus(bus="MV1", rated=200.0), ALL, "MV1")
    assert math.isnan(row.holds_to_mva)
    assert "assumed (3000 MVA)" in row.on_assumed and "holds at any grid fault level" in row.on_assumed


def test_the_weakest_period_decides():
    campus = _campus(bus="MV1", rated=20.0)
    both = {2030: set(), 2040: ALL[2030]}
    assert _declared(campus, both, "MV1").holds_to_mva.iloc[0] == pytest.approx(
        _declared(campus, ALL, "MV1").holds_to_mva, rel=1e-3
    )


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


def _scorecard(status="pass"):
    return pd.DataFrame(
        [{"check": "switchgear", "status_as_is": status, "status_with_measures": status, "detail": "every rated bus"}]
    )


def test_the_scorecard_pass_stays_a_pass_and_carries_the_condition():
    campus = _campus()
    sc = fla.annotate_short_circuit(campus, NONE, _levels(campus, NONE))
    row = fla.mark_compliance(_scorecard(), sc).iloc[0]
    assert row.status_as_is == "pass" and row.status_with_measures == "pass"
    assert row.on_assumed.startswith("The highest grid fault level is assumed") and "PCC" in row.on_assumed
    assert row.detail == f"{row.on_assumed} every rated bus"
    assert row.on_assumed_with_measures == row.on_assumed


@pytest.mark.parametrize("status", ["fail", "not_rated"])
def test_the_scorecard_leaves_a_fail_and_not_rated_alone(status):
    campus = _campus()
    sc = fla.annotate_short_circuit(campus, NONE, _levels(campus, NONE))
    table = _scorecard(status)
    pd.testing.assert_frame_equal(fla.mark_compliance(table, sc), table)
