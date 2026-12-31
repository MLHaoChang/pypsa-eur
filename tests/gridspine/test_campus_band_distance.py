# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
How far the grid connection stays from the operator's reactive limits (CAP-RESERVE-1).

Each hour is compared with its own limit; the figures are worked out by hand.
"""

import pandas as pd

from gridspine.static.campus_compliance import band_distance, hours_outside_curve


def _pcc(*rows):
    return pd.DataFrame(
        [
            {
                "period": 2030,
                "hour": h,
                "case": case,
                "p_mw": p,
                "q_mvar": q,
                "converged": ok,
            }
            for h, case, p, q, ok in rows
        ]
    )


REQ = {"q_limit_mvar": 10.0, "p_ref_mw": 50.0}


def _by(out):
    return {
        e["direction"]: (round(e["mvar"], 6), e["hour"], round(e["band_mvar"], 6))
        for e in out
    }


def test_a_constant_limit_gives_the_limit_less_the_highest_exchange():
    out = band_distance(
        _pcc((0, "intact", 40, 7.5, True), (1, "intact", 40, -4.0, True)), REQ, {}
    )
    assert _by(out) == {"import": (2.5, 0, 10.0), "export": (6.0, 1, 10.0)}


def test_each_hour_is_compared_with_its_own_limit():
    """
    The band is 20 Mvar at 50 MW and 5 Mvar at 0 MW: hour 1 draws less than
    hour 0 and still is the closest one.
    """
    band = {"q_capability_pq": {"points": [[0.0, -0.1, 0.1], [1.0, -0.4, 0.4]]}}
    req = {**REQ, "q_limit_mvar": 100.0}
    out = band_distance(
        _pcc((0, "intact", 50, 12.0, True), (1, "intact", 0, 4.0, True)), req, band
    )
    assert _by(out)["import"] == (1.0, 1, 5.0)


def test_outside_the_limit_is_a_distance_below_zero():
    out = band_distance(_pcc((3, "intact", 40, 11.5, True)), REQ, {})
    assert _by(out)["import"] == (-1.5, 3, 10.0)


def test_the_power_factor_counts_where_it_is_the_tighter_limit():
    """A lagging power factor of 0.8 at 8 MW allows 6 Mvar, less than the 10 of the requirement."""
    out = band_distance(
        _pcc((0, "intact", 8, 5.0, True)), REQ, {"pf_min_lagging": {"value": 0.8}}
    )
    assert _by(out) == {"import": (1.0, 0, 6.0), "export": (15.0, 0, 10.0)}


def test_an_outage_and_an_unsolved_hour_give_no_distance():
    out = band_distance(
        _pcc(
            (0, "intact", 40, 6.0, True),
            (0, "N-1:TR1", 40, 9.0, True),
            (1, "intact", 40, float("nan"), False),
        ),
        REQ,
        {},
    )
    assert _by(out)["import"] == (4.0, 0, 10.0)


def test_nothing_solved_gives_no_distance():
    assert band_distance(_pcc((0, "intact", 40, float("nan"), False)), REQ, {}) == []


BAND = {"q_capability_pq": {"points": [[0.2, -0.1, 0.1], [1.0, -0.4, 0.4]]}}


def test_an_hour_outside_the_curves_power_range_is_left_out_and_counted():
    """5 and 60 MW lie outside 10 to 50 MW; at 50 MW the constant 10 Mvar is the tighter limit."""
    pcc = _pcc(
        (0, "intact", 60, 9.9, True),
        (1, "intact", 5, 9.8, True),
        (2, "intact", 50, 7.0, True),
        (2, "N-1:TR1", 60, 7.0, True),
    )
    assert _by(band_distance(pcc, REQ, BAND))["import"] == (3.0, 2, 10.0)
    assert hours_outside_curve(pcc, REQ, BAND) == 2


def test_no_hour_with_a_limit_gives_no_distance():
    pcc = _pcc((0, "intact", 60, 7.0, True))
    assert band_distance(pcc, REQ, BAND) == []
    assert hours_outside_curve(pcc, REQ, BAND) == 1


def test_a_per_unit_limit_without_the_connection_capacity_gives_no_distance():
    pcc, req = _pcc((0, "intact", 40, 7.0, True)), {**REQ, "p_ref_mw": None}
    assert (
        band_distance(pcc, req, BAND) == [] and hours_outside_curve(pcc, req, BAND) == 0
    )
    assert _by(band_distance(pcc, req, {}))["import"] == (3.0, 0, 10.0)


def test_a_power_factor_counts_from_a_tenth_of_the_connection_capacity():
    """At 5 of 50 MW a lagging power factor of 0.8 allows 3.75 Mvar; just below, only the constant limit holds."""
    pf = {"pf_min_lagging": {"value": 0.8}}
    assert _by(band_distance(_pcc((0, "intact", 5.0, 3.0, True)), REQ, pf))[
        "import"
    ] == (0.75, 0, 3.75)
    assert _by(band_distance(_pcc((0, "intact", 4.9, 3.0, True)), REQ, pf))[
        "import"
    ] == (7.0, 0, 10.0)


def test_the_export_side_has_its_own_limit():
    """The curve allows 5 Mvar of export and 8 of import at 50 MW."""
    band = {"q_capability_pq": {"points": [[0.0, -0.1, 0.16], [1.0, -0.1, 0.16]]}}
    out = band_distance(_pcc((0, "intact", 50, -4.0, True)), REQ, band)
    assert _by(out) == {"import": (12.0, 0, 8.0), "export": (1.0, 0, 5.0)}


def test_an_hour_without_a_figure_is_left_out_even_if_it_reads_as_solved():
    nan = float("nan")
    pcc = _pcc(
        (0, "intact", 40, nan, True),
        (1, "intact", nan, 9.0, True),
        (2, "intact", 40, 6.0, True),
    )
    assert _by(band_distance(pcc, REQ, {})) == {
        "import": (4.0, 2, 10.0),
        "export": (16.0, 2, 10.0),
    }


def test_a_power_factor_without_the_connection_capacity_gives_no_distance():
    pcc, req = _pcc((0, "intact", 40, 7.0, True)), {**REQ, "p_ref_mw": None}
    assert band_distance(pcc, req, {"pf_min_lagging": {"value": 0.8}}) == []


def test_of_two_hours_equally_close_the_first_is_named():
    pcc = _pcc((4, "intact", 40, 7.0, True), (9, "intact", 40, 7.0, True))
    assert _by(band_distance(pcc, REQ, {}))["import"] == (3.0, 4, 10.0)


def test_without_the_constant_limit_only_the_operators_own_limits_are_measured():
    """
    A generating plant that states no power factor (GK on #3269): 10 Mvar is the limit of demand sites and none of
    its own. The curve allows 20 Mvar at 50 MW, so 12 Mvar is 8 inside it and 2 outside the constant limit.
    """
    band = {"q_capability_pq": {"points": [[0.0, -0.1, 0.1], [1.0, -0.4, 0.4]]}}
    pcc = _pcc((0, "intact", 50, 12.0, True))
    assert _by(band_distance(pcc, REQ, band))["import"] == (-2.0, 0, 10.0)
    assert _by(band_distance(pcc, REQ, band, constant=False)) == {
        "import": (8.0, 0, 20.0),
        "export": (32.0, 0, 20.0),
    }


def test_without_the_constant_limit_a_power_factor_limit_is_measured_alone():
    """0.95 lagging at 40 MW allows 13.147 Mvar drawn; nothing limits the other direction, so it has no entry."""
    lagging = {"pf_min_lagging": {"value": 0.95}}
    pcc = _pcc((0, "intact", 40, 12.0, True), (1, "intact", 2, 9.0, True))
    out = _by(band_distance(pcc, REQ, lagging, constant=False))
    assert out == {
        "import": (1.147364, 0, 13.147364)
    }  # hour 1 is below a tenth of the capacity: no limit there


def test_without_the_constant_limit_and_without_another_there_is_no_distance():
    pcc = _pcc((0, "intact", 40, 12.0, True))
    assert band_distance(pcc, REQ, {}, constant=False) == []
    assert band_distance(pcc, {**REQ, "p_ref_mw": None}, {}, constant=False) == []
