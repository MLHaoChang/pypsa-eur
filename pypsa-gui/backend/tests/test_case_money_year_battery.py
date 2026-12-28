# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""A battery's parts in another money year than the case's (MONEY-YEAR-2; `test_case_money_year.py`).

The IPP plant that must build 10 MW of battery: on its own the sizing buys none, for the wear of its cells. A file of its
own, because the case reads the results of the one network the backend holds."""

from __future__ import annotations

import pytest

from project_templates import eh_templates as T
from services.asset_schema import provenance
from tests.test_case_money_year import F5, _costs, _fin, _fom, _records, stamps  # noqa: F401  (fixture)
from tests.test_eh_ipp import TID, _case, _module_backend, _solve  # noqa: F401  (fixture)


@pytest.fixture(scope="module")
def ipp(_module_backend):  # noqa: F811
    n = T.BUILDERS[TID]()
    n.storage_units.loc["bess", "p_nom_min"] = 10.0
    n, cfg, _da = _solve(T.solver_config(TID), network=n)
    return n, cfg


def test_every_part_of_the_battery_and_its_upkeep_is_converted(ipp):
    n, cfg = ipp
    before, _ = _case(n, cfg, _fin(cfg, currency_year=2025))
    case, _ = _case(n, cfg)
    got, was = _records(case), _costs(before)
    for part in ("power", "energy"):
        assert was["bess", part] > 0.0
        assert got["bess", part].converted == pytest.approx(was["bess", part] * F5)
    assert got["bess", "fixed_om"].note == "year_from_investment"
    fom = "fom:StorageUnit:bess"
    assert _fom(case)[fom] == pytest.approx(_fom(before)[fom] * F5)


def test_a_replacement_is_converted_once_and_escalated_once(ipp):
    n, cfg = ipp
    before, _ = _case(n, cfg, _fin(cfg, currency_year=2025))
    _case_, res = _case(n, cfg)
    x, paid = next((x, v) for x, v in res.op.replacement_items if x.part == "power")
    want = _costs(before)["bess", "power"] * 1.02**5 * 1.02 ** (x.year - 2030)
    assert x.year > 2030 and paid == pytest.approx(want)


def test_the_typed_part_of_the_battery_stays_and_the_pack_part_moves(ipp, stamps):  # noqa: F811
    n, cfg = ipp
    before, _ = _case(n, cfg, _fin(cfg, currency_year=2025))
    provenance.mark_customised(n, "StorageUnit", "bess", ["inv_power_overnight"])
    case, _ = _case(n, cfg)
    was, now = _costs(before), _costs(case)
    assert now["bess", "power"] == was["bess", "power"]
    assert now["bess", "energy"] == pytest.approx(was["bess", "energy"] * F5)
    bess = next(a for a in case.assets if a.name == "bess")
    assert bess.overnight_cost == pytest.approx(
        now["bess", "power"] + now["bess", "energy"]
    )
    kept = _records(case, converted=False)
    assert kept["bess", "power"].note == "no_money_year"
    # The battery's upkeep is a share of the power part only, so it stays with it.
    fom = "fom:StorageUnit:bess"
    assert _fom(case)[fom] == pytest.approx(_fom(before)[fom])


def test_each_part_takes_the_year_of_its_own_column(ipp, stamps):  # noqa: F811
    n, cfg = ipp
    was = _costs(_case(n, cfg, _fin(cfg, currency_year=2025))[0])
    stamps["StorageUnit"]["bess"]["inv_power_overnight"]["currency_year"] = 2028
    got = _records(_case(n, cfg)[0])
    assert (got["bess", "power"].money_year, got["bess", "energy"].money_year) == (
        2028,
        2025,
    )
    assert got["bess", "power"].converted == pytest.approx(
        was["bess", "power"] * 1.02**2
    )
