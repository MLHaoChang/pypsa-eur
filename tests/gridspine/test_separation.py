# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""What the loss of one element takes from the grid, and what the island loses with it (E8-41)."""

import copy

import pytest

from gridspine.ingest.campus import build_campus
from gridspine.schema.contracts import ContractError
from gridspine.static.separation import separation, separations
from tests.gridspine.test_campus import t
from tests.gridspine.test_island_earth import hv_campus
from tests.gridspine.test_switches_campus import _campus, two_bars

T1 = "PCC-MV-1"


def _of(spec, outage=T1):
    return separation(build_campus(spec), outage)


def _hv(**kw):
    s = hv_campus(**kw)
    return s, s["campus"]


def test_the_loss_of_the_only_transformer_takes_the_whole_site():
    s, _ = _hv(vector_group="YNd5")
    assert _of(s) == ((), ())


def test_a_unit_at_the_connection_point_stays_on_the_grid():
    s, c = _hv(vector_group="YNd5")
    c["units"]["P"] = {"kind": "load", "bus": "PCC", "p_mw": t(1.0), "pf": t(0.95)}
    assert _of(s).grid_side == ("P",)


def test_compensation_and_an_earthing_transformer_on_the_grid_side_count_too():
    s, c = _hv(vector_group="YNd5")
    c["compensation"] = [
        {
            "name": "C1",
            "kind": "capacitor_bank",
            "bus": "PCC",
            "q_mvar": t(5.0),
            "steps": 1,
        }
    ]
    c["earthing_transformers"] = {"ET": {"bus": "PCC", "x0_ohm": t(20.0)}}
    assert _of(s).grid_side == ("C1", "ET")


@pytest.mark.parametrize(
    "kw",
    [{"vector_group": "Dyn11", "earthing_lv": "solid"}, {}],
    ids=["stated", "assumed"],
)
def test_a_transformer_that_is_the_only_earthing_source_is_missed(kw):
    s, _ = _hv(**kw)
    assert _of(s).unearthed == ("MV",)


def test_an_earthing_transformer_in_the_site_keeps_the_island_earthed():
    s, c = _hv(vector_group="Dyn11", earthing_lv="solid")
    c["earthing_transformers"] = {"ET": {"bus": "MV", "x0_ohm": t(20.0)}}
    assert _of(s) == ((), ())


def test_earthing_that_reaches_the_site_through_the_lost_transformer_is_missed():
    s, c = _hv(vector_group="YNyn0", earthing_lv="solid")
    c["transformers"]["T1"]["earthing_hv"] = "solid"
    c["earthing_transformers"] = {"ET": {"bus": "PCC", "x0_ohm": t(20.0)}}
    assert _of(s) == (("ET",), ("MV",))


def test_a_site_earthed_only_by_the_grid_loses_its_earthing():
    s, c = _hv(vector_group="YNyn0", earthing_lv="solid")
    c["transformers"]["T1"]["earthing_hv"] = "solid"
    assert _of(s) == ((), ("MV",))


def test_a_second_transformer_keeps_the_site_on_the_grid():
    s, c = _hv(vector_group="YNd5")
    c["transformers"]["T2"] = dict(c["transformers"]["T1"])
    assert _of(s).grid_side == ("L",)


def test_the_campus_is_not_changed():
    campus = build_campus(hv_campus())
    separation(campus, T1)
    assert campus.net.trafo["in_service"].all()


def test_an_outage_the_campus_does_not_have_is_refused():
    with pytest.raises(ContractError, match="NOPE"):
        _of(hv_campus(), "NOPE")


def test_a_campus_with_switches_is_refused():
    """A switch may hold the site on the grid by another way, which the lost branch does not show."""
    with pytest.raises(ContractError, match="does not support switches yet"):
        separation(_campus(two_bars()), T1)


def test_with_build_years_each_period_in_which_the_loss_cuts_the_site_off_counts():
    s, c = _hv(vector_group="YNd5")
    (name,) = c["transformers"]
    second = f"{name}-second"
    c["transformers"][second] = copy.deepcopy(c["transformers"][name])
    c["transformers"][second]["build_year"] = {"value": 2030, "source": "project"}
    campus = build_campus(s)
    with pytest.raises(ContractError, match="needs the period it is for"):
        separation(campus, T1)
    # from 2030 on the second transformer keeps the site connected
    assert separations(campus, T1, [2025, 2030]) == [((), ())]
    with pytest.raises(ContractError, match="cuts no bus off"):
        separations(campus, T1, [2030])


def test_without_build_years_the_periods_change_nothing():
    s, _ = _hv(vector_group="YNd5")
    assert separations(build_campus(s), T1, [2025, 2030]) == [_of(s)]
