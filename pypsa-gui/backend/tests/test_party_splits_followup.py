# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""Party splits, K4 follow-up (site-commercial-ux 14): one spelling per party
in the split legs, a bill split needs an import tariff, and the four oracles
K4's mutant run found missing (site-today with splits, an owner that is not
the site party, a connection split through the counterfactual, an unknown
degradation value or share through a split)."""

from __future__ import annotations

import copy

import pypsa
import pytest

from models.commercial import CommercialConfig
from services.commercial import participants as P
from tests.test_value_flow_ledger import _inputs
from tests.test_value_flow_splits import _split, _vf

# ── one spelling per party ──────────────────────────────────────────────────


def test_a_party_spelt_two_ways_is_one_counterparty():
    spelt = _vf([{"stream": "bill", "shares": {"LANDLORD ": 0.7, "tenant": 0.3}}])
    plain = _vf([{"stream": "bill", "shares": {"landlord": 0.7, "tenant": 0.3}}])
    got = _split(P.build_ledger(_inputs(), spelt))
    assert got == _split(P.build_ledger(_inputs(), plain))
    assert {pay for _s, pay, _p, _a in got if pay != "site"} == {"landlord", "tenant"}
    assert not [s for s, *_ in got if "LANDLORD" in s]


def test_the_counterfactual_recharge_uses_the_participant_id_too():
    from services.results.finance_case import _split_counterfactual, _split_recharges

    vf = _vf([{"stream": "bill", "shares": {"Site ": 0.7, " TENANT": 0.3}}])
    assert _split_recharges(vf, "peak", "site") == [("tenant", 0.3)]
    (cf,) = _split_counterfactual(
        vf, "site", "peak", "energy_import", 1_000.0, "_", 2030
    )
    assert (cf.key, cf.counterparty, cf.source_id) == (
        "split:bill:peak:tenant",
        "tenant",
        "bill:peak:tenant",
    )


# ── a bill item needs a tariff ──────────────────────────────────────────────


def _commercial(tariff: bool) -> CommercialConfig:
    from tests.test_value_flow_config import DEMAND, TOU

    raw = {"poc_link": "x", "site_party": "site"}
    if tariff:
        raw["import_tariff"] = {
            "id": "t",
            "name": "t",
            "jurisdiction": "US",
            "valid_from": "2029-01-01",
            "items": [TOU, DEMAND],
        }
    return CommercialConfig.model_validate(raw)


@pytest.mark.parametrize("stream", ["bill:energy", "bill:ghost"])
def test_an_item_split_with_no_import_tariff_is_refused(stream):
    vf = _vf([{"stream": stream, "shares": {"landlord": 0.7, "tenant": 0.3}}])
    (prob,) = P.value_flows_problems(vf, _commercial(False), pypsa.Network())
    assert (
        prob
        == f"split names bill item {stream[5:]}, but the project has no import tariff"
    )


def test_a_whole_bill_split_with_no_import_tariff_is_no_problem():
    vf = _vf(
        [
            {"stream": "bill", "shares": {"landlord": 0.7, "tenant": 0.3}},
            {"stream": "connection", "shares": {"landlord": 0.5, "tenant": 0.5}},
        ]
    )
    assert P.value_flows_problems(vf, _commercial(False), pypsa.Network()) == []
    vf = _vf([{"stream": "bill:energy", "shares": {"landlord": 0.7, "tenant": 0.3}}])
    assert P.value_flows_problems(vf, _commercial(True), pypsa.Network()) == []


# ── oracle: an unknown value or share through a split (finance_case C5) ─────


def _bill(amount, key="bill:peak"):
    from services.finance.case import TemplateLine

    return TemplateLine(
        key=key,
        stream="energy_import",
        amount=amount,
        esc_class="tariff",
        source="bill",
        source_id=key.split(":")[1],
        period="_",
    )


@pytest.mark.parametrize(
    ("share", "act", "cf"),
    [(None, -400.0, -1_000.0), (0.5, None, -1_000.0), (0.5, -400.0, None)],
)
def test_an_unknown_degradation_input_leaves_the_party_pair_none(share, act, cf):
    from services.results.finance_case import _split_c5_pairs

    vf = _vf([{"stream": "bill", "shares": {"site": 0.7, "tenant": 0.3}}])
    deg, base = _split_c5_pairs(
        "pv", share, [_bill(act)], [_bill(cf)], vf, "site", {"peak"}, "_", 2030
    )
    assert (deg.amount, base.amount) == (None, None)
    assert {deg.counterparty, base.counterparty} == {"tenant"}


def test_a_known_degradation_input_still_prices_the_party_pair():
    from services.results.finance_case import _split_c5_pairs

    vf = _vf([{"stream": "bill", "shares": {"site": 0.7, "tenant": 0.3}}])
    deg, base = _split_c5_pairs(
        "pv", 0.5, [_bill(-400.0)], [_bill(-1_000.0)], vf, "site", {"peak"}, "_", 2030
    )
    # S = 0.3 × (−400 − −1,000) = 180; × g 0.5 = 90.
    assert (deg.amount, base.amount) == (-90.0, 90.0)


# ── the live oracles ────────────────────────────────────────────────────────

from tests.test_finance_case_adapter import (  # noqa: E402
    COD,
    DEMAND,
    F6_VF,
    TOU,
    _case,
    _f6_network,
    _fin,
    _lines,
    _solve,
)
from tests.test_value_flow_reconciliation import FEE  # noqa: E402


def _f6_vf(splits, **extra):
    vf = copy.deepcopy(F6_VF)
    vf["participants"] = [
        *vf["participants"],
        {"id": "tenant", "name": "Tenant", "role": "offtaker"},
    ]
    vf["splits"] = splits
    vf.update(extra)
    return vf


def _f6_solved(vf, **extra):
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
        **extra,
    }
    return _solve(_f6_network(), com)


@pytest.mark.live_solve
def test_an_owner_that_is_not_the_site_party_has_no_party_npv(reset_backend):
    """The developer owns the PV, the site pays the bill and recharges the
    tenant: the tenant's cash runs with the site, outside the developer's case,
    so its NPV is not established (never the developer's cash against it)."""
    from services.finance.engine import run_case
    from services.finance.report import _party_npv

    vf = _f6_vf([{"stream": "bill", "shares": {"site": 0.7, "tenant": 0.3}}])
    vf["participants"].append(
        {"id": "developer", "name": "Developer", "role": "developer"}
    )
    vf["asset_owners"] = [
        {"asset_id": "pv", "component": "Generator", "owner": "developer"}
    ]
    n, cfg = _f6_solved(vf)
    case = _case(n, cfg, _fin(cod_by_asset={"pv": COD}), owner="developer")
    assert case.owner == "developer"
    assert dict(case.party_scope)["tenant"] == "party_lines_outside_owner_case"
    rows = {x["participant"]: x for x in _party_npv(run_case(case, layers=()), case)}
    assert rows["tenant"]["npv"] is None
    assert rows["tenant"]["reason"] == "party_lines_outside_owner_case"


@pytest.mark.live_solve
def test_a_connection_split_runs_through_the_counterfactual_unchanged(reset_backend):
    """The connection fee exists with or without the assets, so the tenant's
    recharge of it is on both sides, identical (they cancel), and it is part
    of the tenant's cash."""
    from services.finance.engine import run_case
    from services.finance.report import _party_npv

    vf = _f6_vf([{"stream": "connection", "shares": {"site": 0.6, "tenant": 0.4}}])
    n, cfg = _f6_solved(vf, connection={**FEE, "import_cap_mw": 5.0})
    case = _case(n, cfg, _fin(cod_by_asset={"pv": COD}))
    (t,), (cf,) = case.templates, case.counterfactual
    act, cfl = _lines(t), _lines(cf)
    keys = [k for k in act if k.startswith("split:") and "connection" in k]
    assert len(keys) == 1, sorted(act)
    key = keys[0]
    assert act[key].counterparty == "tenant" and act[key].amount is not None
    # The tenant's 40 % of the fee line (the recharge is the fee's own sign: the
    # owner is the site that pays the fee and is paid back).
    assert act[key].amount == pytest.approx(
        -0.4 * act["connection:fee"].amount, abs=0.01
    )
    assert act[key].amount != 0
    assert cfl[key].amount == act[key].amount  # carried into the counterfactual
    assert cfl["connection:fee"].amount == act["connection:fee"].amount
    (row,) = _party_npv(run_case(case, layers=()), case)
    assert (
        row["participant"] == "tenant"
        and row["reason"] is None
        and row["npv"] is not None
    )


@pytest.mark.live_solve
def test_a_site_today_counterfactual_carries_the_split_recharge(reset_backend):
    """On the site-today basis the counterfactual bill is the baseline's, and
    the tenant's recharge of it is that bill times its share, as on the actual."""
    from services.finance.engine import run_case
    from services.finance.report import _party_npv
    from tests.test_finance_baseline import _baseline_case, _fresh_cache, _site  # noqa: F401

    n, com = _site(pv_cost=500_000.0)
    vf = copy.deepcopy(com["value_flows"])
    vf["participants"] = [
        *vf["participants"],
        {"id": "tenant", "name": "Tenant", "role": "offtaker"},
    ]
    vf["splits"] = [{"stream": "bill", "shares": {"site": 0.7, "tenant": 0.3}}]
    com["value_flows"] = vf
    n, cfg = _solve(n, com)
    case, _base = _baseline_case(n, cfg)
    assert "counterfactual_basis:site_today" in case.flags
    (t,), (cf,) = case.templates, case.counterfactual
    act, cfl = _lines(t), _lines(cf)
    for item in ("energy", "demand"):
        a, c = act[f"bill:{item}"].amount, cfl[f"bill:{item}"].amount
        # The PV never raises the bill (costs are −): it lowers the energy item; the peak is the same but for rounding.
        if item == "energy":
            assert c < a - 1.0
        else:
            assert c == pytest.approx(a, rel=1e-9)
        assert act[f"split:bill:{item}:tenant"].amount == pytest.approx(-0.3 * a)
        assert cfl[f"split:bill:{item}:tenant"].amount == pytest.approx(-0.3 * c)
    assert dict(case.party_scope) == {"tenant": None}
    (row,) = _party_npv(run_case(case, layers=()), case)
    assert row["participant"] == "tenant" and row["reason"] is None
    assert (
        row["npv"] is not None and row["npv"] > 0
    )  # the tenant keeps 30 % of the saving
