"""NPV and the party sums are unchanged for a project with no offsite contract
(SCU04 K7b, issue 17 criterion 4; GK B plan answer (b)).

The literals were computed on master d2eb2d968fc34f6b45853d784b60d7f73d1c1501,
before K7b, on the hourly-year integration fixture of
`test_finance_case_adapter.py` with two on-site contracts that carry cash: the
reconciliation fixture's physical pay-as-produced PPA on `pv` (Solar BV) and
its lease on `bess` (Leasing GmbH). K7b adds the board's offsite cards and the
`offsite_ppa_kind` rule, and changes no settlement, ledger or finance code, so
these stay to the cent.
"""
from __future__ import annotations

import copy

import pytest

from models.commercial import CommercialConfig
from services.commercial import contracts as K
from services.commercial import participants as P
from services.finance.engine import run_case
from tests import test_finance_case_adapter as F
from tests import test_value_flow_reconciliation as R

# Master d2eb2d96 (HiGHS): the business case's pre-tax NPVs and each party's net.
PROJECT_PRE_TAX_NPV = 119_377_756.2055
EQUITY_PRE_TAX_NPV = 92_020_777.7229
PARTY_NET = {"Leasing GmbH": 120_000.0, "Solar BV": 1_264_729.0698,
             "capex_supplier": 3_354_365.5453, "dso": 5_414_645.5317,
             "market": 10_042_680.9253, "om_contractor": 7_897.7783,
             "retailer": 23_714_094.1364, "site": -43_918_412.9868}


def _run(extra_contracts=()):
    n, com = F._hourly_year()
    com["contracts"] = [copy.deepcopy(R.PPA), copy.deepcopy(R.LEASE), *extra_contracts]
    if extra_contracts:
        com["value_flows"] = {**com["value_flows"],
                              "externals": [*com["value_flows"]["externals"], "Offtaker AG"]}
    n, cfg = R._solve(n, com)
    _inputs, vf, ledger, _res = R._ledger(n, cfg)
    metrics = run_case(F._case(n, cfg)).metrics
    nets = {who: d["net"] for who, d in P.by_participant(ledger, vf)["_"].items()}
    return cfg, metrics, nets


@pytest.mark.live_solve
def test_npv_and_party_sums_are_masters_with_no_offsite_contract(reset_backend):
    cfg, metrics, nets = _run()
    stored = CommercialConfig.model_validate(cfg.commercial).contracts
    assert [K.offsite_ppa_kind(c) for c in stored] == [None, None]
    assert metrics["project_pre_tax_npv"] == pytest.approx(PROJECT_PRE_TAX_NPV, abs=0.01)
    assert metrics["equity_pre_tax_npv"] == pytest.approx(EQUITY_PRE_TAX_NPV, abs=0.01)
    assert set(nets) == set(PARTY_NET)
    for who, net in PARTY_NET.items():
        assert nets[who] == pytest.approx(net, abs=0.01), who
    # The contracts carry cash: the fixture can see a settlement change.
    assert nets["Solar BV"] > 0 and nets["Leasing GmbH"] > 0


@pytest.mark.live_solve
def test_an_offsite_ppa_between_two_other_parties_leaves_the_sites_npv(reset_backend):
    sleeved = {"type": "ppa", "id": "sleeved_far", "kind": "sleeved", "price": 55.0,
               "tenor_years": 10, "seller": "Solar BV", "buyer": "Offtaker AG",
               "asset_ids": ["pv"], "sleeving_fee_eur_per_mwh": 3.0,
               "sleeving_party": "retailer"}
    _cfg, metrics, nets = _run([sleeved])
    assert metrics["project_pre_tax_npv"] == pytest.approx(PROJECT_PRE_TAX_NPV, abs=0.01)
    assert metrics["equity_pre_tax_npv"] == pytest.approx(EQUITY_PRE_TAX_NPV, abs=0.01)
    assert nets["site"] == pytest.approx(PARTY_NET["site"], abs=0.01)
