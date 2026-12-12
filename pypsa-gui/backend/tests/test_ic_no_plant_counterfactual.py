# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""A plant with no load is compared with no plant (owner decision TRIAGE-1201,
template-e2e 64): the adapter flags `counterfactual_no_plant`, and the report
and the workbook say "compared with no plant", never an energy bill."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from services.finance import report as R
from tests.test_finance_case_adapter import F6_VF, _case, _f6_com, _f6_network, _fin
from tests.test_value_flow_reconciliation import _solve


def _block(monkeypatch, flags):
    for name in ("_avoided_co2", "_incremental_split", "_lost_product"):
        monkeypatch.setattr(R, name, lambda *_: None)
    result = SimpleNamespace(flags=flags, reasons={})
    template = SimpleNamespace(lines=[], first_year=2030)
    case = SimpleNamespace(counterfactual=[template], templates=[template], counterfactual_hash=None)
    return R._counterfactual_block(result, case)


@pytest.mark.parametrize("basis", [[], ["counterfactual_basis:site_today"]])
def test_the_no_plant_flag_names_no_plant_on_either_basis(monkeypatch, basis):
    block = _block(monkeypatch, [*basis, "counterfactual_no_plant"])
    assert block["no_plant"] is True
    assert block["basis"] == "compared with no plant"
    assert "bill" not in block["basis"] and "; " not in block["basis"]
    # The basis code the gates read is unchanged.
    assert block["counterfactual_basis"] == ("site_today" if basis else "analytic")


def test_a_site_with_load_keeps_its_bill_sentence(monkeypatch):
    block = _block(monkeypatch, [])
    assert block["no_plant"] is False
    assert "bill" in block["basis"]


@pytest.mark.live_solve
def test_a_site_with_no_load_is_flagged_no_plant(reset_backend):
    n = _f6_network()
    n.remove("Load", "load")
    n, cfg = _solve(n, _f6_com(vf=F6_VF))
    assert "counterfactual_no_plant" in _case(n, cfg, _fin()).flags
    # With its load, the same site is not.
    n2, cfg2 = _solve(_f6_network(), _f6_com(vf=F6_VF))
    assert "counterfactual_no_plant" not in _case(n2, cfg2, _fin()).flags
