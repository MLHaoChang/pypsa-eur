"""A gas price on either heating value (task 92): by hand."""

from __future__ import annotations

import pytest

from services.fuel_basis import both_bases_text, fuel_price


def test_five_dollars_per_million_btu_on_the_higher_value_by_hand():
    # 5 / 0.293071 = 17.0607 USD/MWh on the higher value; / 0.90 = 18.9563 on the lower one.
    p = fuel_price(5.0, unit="per_mmbtu", basis="hhv")
    assert p.per_mwh_hhv == pytest.approx(17.0607, abs=5e-5)
    assert p.per_mwh_lhv == pytest.approx(18.9563, abs=5e-5)
    assert p.per_mmbtu_hhv == pytest.approx(5.0, rel=1e-12)
    assert p.per_mmbtu_lhv == pytest.approx(5.0 / 0.90, rel=1e-12)
    assert both_bases_text(p, "USD") == (
        "18.96 USD/MWh on the lower heating value = 17.06 USD/MWh "
        "(5.00 USD per million BTU) on the higher one (lower / higher = 0.9)"
    )


def test_a_price_on_the_lower_value_is_stored_as_entered():
    p = fuel_price(30.0, unit="per_mwh", basis="lhv")
    assert p.per_mwh_lhv == 30.0 and p.per_mwh_hhv == pytest.approx(27.0)
    q = fuel_price(27.0, unit="per_mwh", basis="hhv")
    assert q.per_mwh_lhv == pytest.approx(30.0)
    assert fuel_price(
        30.0 * 0.293071, unit="per_mmbtu", basis="lhv"
    ).per_mwh_lhv == pytest.approx(30.0)


def test_the_ratio_of_the_gas_at_hand_and_a_negative_price():
    assert fuel_price(
        10.0, unit="per_mwh", basis="hhv", lhv_per_hhv=0.8
    ).per_mwh_lhv == pytest.approx(12.5)
    assert fuel_price(-9.0, unit="per_mwh", basis="hhv").per_mwh_lhv == pytest.approx(
        -10.0
    )


@pytest.mark.parametrize(
    "kwargs",
    [
        {"unit": "per_therm", "basis": "hhv"},
        {"unit": "per_mwh", "basis": "gross"},
        {"unit": "per_mwh", "basis": "hhv", "lhv_per_hhv": 0.0},
        {"unit": "per_mwh", "basis": "hhv", "lhv_per_hhv": 1.1},
        {"unit": "per_mwh", "basis": "hhv", "lhv_per_hhv": float("nan")},
    ],
)
def test_refusals(kwargs):
    with pytest.raises(ValueError):
        fuel_price(5.0, **kwargs)
    with pytest.raises(ValueError):
        fuel_price(float("inf"), unit="per_mwh", basis="lhv")


def test_a_fuel_with_one_heating_value_is_accepted():
    p = fuel_price(10.0, unit="per_mwh", basis="hhv", lhv_per_hhv=1.0)
    assert p.per_mwh_lhv == p.per_mwh_hhv == 10.0
