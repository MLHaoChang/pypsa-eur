# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
The investment case reads the party board's splits (site-commercial-ux 04, K4):
a hand oracle on a two-party case, the F6 toy site of
`test_finance_case_adapter` (1 MW load, 2 MW midday PV, TOU 60/180, demand
9 $/kW-month) with the bill split site (landlord, the owner) 70 / tenant 30.
"""

from __future__ import annotations

import copy

import pytest

from tests.test_finance_case_adapter import (
    COD,
    DEMAND,
    F6_VF,
    TOU,
    _case,
    _f6_network,
    _fin,
    _lines,
    _net,
    _solve,
)

# Per year (F6's docstring): bill energy 2,880·365 actual vs 3,960·365
# counterfactual; demand 1,000 vs 1,500 kW × 9 × 12; commodity 50 × 20 vs 26
# MWh a day. Incremental 557,700, of which the bill 448,200.
BILL_SAVING = (3_960 - 2_880) * 365 + 500 * 9.0 * 12  # 448,200
INCREMENTAL = BILL_SAVING + 50.0 * 6 * 365  # 557,700
TENANT = 0.3


def _two_party(splits):
    vf = copy.deepcopy(F6_VF)
    vf["participants"] = [
        *vf["participants"],
        {"id": "tenant", "name": "Tenant", "role": "offtaker"},
    ]
    vf["splits"] = splits
    return vf


def _solved(vf):
    com = {
        "poc_link": "import",
        "value_flows": vf,
        "import_tariff": {
            "id": "t",
            "name": "t",
            "jurisdiction": "US",
            "valid_from": "2029-01-01",
            "items": [TOU, DEMAND],
        },
    }
    return _solve(_f6_network(), com)


@pytest.mark.live_solve
def test_a_70_30_bill_split_by_hand(reset_backend):
    from services.finance.engine import run_case
    from services.finance.metrics import npv
    from services.finance.report import _participants_payload

    n, cfg = _solved(
        _two_party([{"stream": "bill", "shares": {"site": 0.7, "tenant": TENANT}}])
    )
    case = _case(n, cfg, _fin(cod_by_asset={"pv": COD}))
    (t,), (cf,) = case.templates, case.counterfactual
    act, cfl = _lines(t), _lines(cf)
    # The tenant pays the site (the owner) its share of each item, on both sides.
    assert act["split:bill:energy:tenant"].amount == pytest.approx(TENANT * 2_880 * 365)
    assert cfl["split:bill:energy:tenant"].amount == pytest.approx(TENANT * 3_960 * 365)
    assert act["split:bill:demand:tenant"].amount == pytest.approx(
        TENANT * 1_000 * 9 * 12
    )
    assert cfl["split:bill:demand:tenant"].amount == pytest.approx(
        TENANT * 1_500 * 9 * 12
    )
    assert {act[k].counterparty for k in act if k.startswith("split:")} == {"tenant"}
    # The owner keeps 70 % of the bill saving: its incremental cash falls by the tenant's.
    tenant_saving = TENANT * BILL_SAVING  # 134,460
    assert _net(t) - _net(cf) == pytest.approx(INCREMENTAL - tenant_saving, abs=0.01)
    assert case.party_scope == (("tenant", None),)

    r = run_case(case, layers=())
    assert r.op_incremental["net"][1] == pytest.approx(
        INCREMENTAL - tenant_saving, abs=0.01
    )
    payload = _participants_payload(r, case)
    assert payload["structure"] == "multi_party"
    (row,) = payload["party_npv"]
    assert (
        row["participant"] == "tenant" and row["reason"] is None and row["incremental"]
    )
    # By hand: the tenant's saving in operating year k — its share of the
    # bill saving, less its share of the energy-item saving the PV loses as it
    # degrades 0.5 %/yr (C5, g = 1: the only generator; demand does not
    # degrade) — escalated 2 % a year from COD (the tariff class), over 15
    # years, discounted at the WACC (7 %); index 0 (financial close) is empty.
    s_energy = (3_960 - 2_880) * 365
    cash = [0.0] + [
        (tenant_saving - TENANT * s_energy * (1 - 0.995 ** (k - 1))) * 1.02 ** (k - 1)
        for k in range(1, 16)
    ]
    assert len(r.op_incremental["net"]) == 16
    hand = sum(c / 1.07**k for k, c in enumerate(cash))
    assert row["npv"] == pytest.approx(hand, rel=1e-9)
    assert row["npv"] == pytest.approx(npv(0.07, cash), rel=1e-12)
    # The two parties' incremental cash adds up to the site's, every year (F6:
    # the site's S is the energy items plus the commodity, which is not split).
    owner = r.op_incremental["net"]
    s_site = s_energy + 50.0 * 6 * 365
    for k in range(1, 16):
        site_k = (INCREMENTAL - s_site * (1 - 0.995 ** (k - 1))) * 1.02 ** (k - 1)
        assert owner[k] + cash[k] == pytest.approx(site_k, abs=0.01)


@pytest.mark.live_solve
def test_a_party_with_cash_outside_the_owner_case_has_no_npv(reset_backend):
    from services.finance.engine import run_case
    from services.finance.report import _participants_payload

    vf = _two_party([])
    vf["participants"].append(
        {"id": "landlord", "name": "Landlord", "role": "site_owner"}
    )
    vf["splits"] = [{"stream": "bill", "shares": {"site": 0.5, "tenant": 0.5}}]
    # The landlord owns nothing and is in no split: no lines at all.
    n, cfg = _solved(vf)
    case = _case(n, cfg, _fin(cod_by_asset={"pv": COD}))
    scope = dict(case.party_scope)
    assert scope == {"tenant": None, "landlord": "party_has_no_lines"}
    rows = {
        x["participant"]: x
        for x in _participants_payload(run_case(case, layers=()), case)["party_npv"]
    }
    assert rows["landlord"]["npv"] is None
    assert rows["landlord"]["reason"] == "party_has_no_lines"
    assert rows["tenant"]["npv"] is not None


@pytest.mark.live_solve
def test_a_party_npv_not_established_says_why(reset_backend):
    import dataclasses

    from services.finance.engine import run_case
    from services.finance.report import _party_npv

    n, cfg = _solved(
        _two_party([{"stream": "bill", "shares": {"site": 0.7, "tenant": TENANT}}])
    )
    case = _case(n, cfg, _fin(cod_by_asset={"pv": COD}))
    r = run_case(case, layers=())
    (row,) = _party_npv(r, case)
    assert row["reason"] is None and row["npv"] is not None

    def only(rows):
        (row,) = rows
        assert row["participant"] == "tenant" and row["npv"] is None, row
        return row["reason"]

    # The owner's own incremental view is not established.
    blocked = dataclasses.replace(
        case, flags=(*case.flags, "counterfactual_not_established:test")
    )
    assert only(_party_npv(r, blocked)) == "counterfactual_not_established"
    # No rate to discount at.
    no_rate = dataclasses.replace(
        case, inputs=case.inputs.model_copy(update={"wacc_nominal": None})
    )
    assert only(_party_npv(r, no_rate)) == "wacc_nominal_missing"

    # One of the tenant's lines has an unknown amount.
    def unknown(t):
        return dataclasses.replace(
            t,
            lines=tuple(
                dataclasses.replace(ln, amount=None)
                if ln.key == "split:bill:demand:tenant"
                else ln
                for ln in t.lines
            ),
        )

    (t,) = case.templates
    assert "split:bill:demand:tenant" in _lines(t)
    gap = dataclasses.replace(case, templates=(unknown(t),))
    assert only(_party_npv(run_case(gap, layers=()), gap)) == "party_amount_unknown"
