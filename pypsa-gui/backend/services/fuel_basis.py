"""
A gas price on either heating value (task 92, sites in the United States).

The app stores a fuel price per MWh of fuel on the LOWER heating value (`fuel_price`,
`services/fuel_curve.py`). US gas is quoted per million BTU on the HIGHER heating value. A price
is entered on either basis, stored on the lower one, and both are shown.

- 1 million BTU = 0.293071 MWh (the International Table BTU, 1055.056 J; 1 MWh = 3600 MJ).
- Lower / higher heating value of pipeline natural gas: 0.90, a stated default. It is a property of
  the gas, so the caller may give the ratio of the gas at hand.

The same energy costs more per MWh on the lower value, because the lower value counts fewer MWh in it.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

MWH_PER_MMBTU = 0.293071
NATURAL_GAS_LHV_PER_HHV = 0.90

Basis = Literal["lhv", "hhv"]
Unit = Literal["per_mwh", "per_mmbtu"]


@dataclass(frozen=True)
class FuelPrice:
    """One price on both heating values. `per_mwh_lhv` is the stored value."""

    per_mwh_lhv: float
    per_mwh_hhv: float
    per_mmbtu_lhv: float
    per_mmbtu_hhv: float
    lhv_per_hhv: float


def fuel_price(
    value: float,
    *,
    unit: Unit,
    basis: Basis,
    lhv_per_hhv: float = NATURAL_GAS_LHV_PER_HHV,
) -> FuelPrice:
    """The price `value` (currency per `unit` of fuel energy on `basis`) on both heating values."""
    if unit not in ("per_mwh", "per_mmbtu"):
        raise ValueError(f"unit must be per_mwh or per_mmbtu, got {unit!r}")
    if basis not in ("lhv", "hhv"):
        raise ValueError(f"basis must be lhv or hhv, got {basis!r}")
    if not math.isfinite(value):
        raise ValueError("the price must be a finite number")
    if not (math.isfinite(lhv_per_hhv) and 0 < lhv_per_hhv <= 1):
        raise ValueError(f"lhv_per_hhv must be in (0, 1], got {lhv_per_hhv}")
    per_mwh = value / MWH_PER_MMBTU if unit == "per_mmbtu" else value
    lhv = per_mwh / lhv_per_hhv if basis == "hhv" else per_mwh
    hhv = lhv * lhv_per_hhv
    return FuelPrice(
        per_mwh_lhv=lhv,
        per_mwh_hhv=hhv,
        per_mmbtu_lhv=lhv * MWH_PER_MMBTU,
        per_mmbtu_hhv=hhv * MWH_PER_MMBTU,
        lhv_per_hhv=lhv_per_hhv,
    )


def both_bases_text(price: FuelPrice, currency: str) -> str:
    """Both values in words, the stored one first."""
    return (
        f"{price.per_mwh_lhv:.2f} {currency}/MWh on the lower heating value "
        f"= {price.per_mwh_hhv:.2f} {currency}/MWh "
        f"({price.per_mmbtu_hhv:.2f} {currency} per million BTU) on the higher one "
        f"(lower / higher = {price.lhv_per_hhv:g})"
    )
