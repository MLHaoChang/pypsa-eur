"""NPV and the party sums are unchanged for a project with no offsite contract
(SCU04 K7b, issue 17 criterion 4; GK B plan answer (b)).

The literals were computed on master d2eb2d968fc34f6b45853d784b60d7f73d1c1501,
before K7b, on the hourly-year integration fixture of
`test_finance_case_adapter.py` with two on-site contracts that carry cash: the
reconciliation fixture's physical pay-as-produced PPA on `pv` (Solar BV) and
its lease on `bess` (Leasing GmbH). K7b adds the board's offsite cards and the
`offsite_ppa_kind` rule, and changes no settlement, ledger or finance code, so
these stay bit-equal.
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

# Master d2eb2d96 (HiGHS), full precision: the business case's pre-tax NPVs and each
# party's net. The NPVs are compared exactly (review-gk: an unchanged-vs-master pin
# is ==). The party nets are compared to 1e-12 relative: in CI one net
# (om_contractor) came out 1 ulp apart depending on which tests ran before it on
# the worker (#2806, twice), so their last bit is not stable; 1e-12 still catches
# any settlement change, which moves a net by cents or more.
NET_REL = 1e-12
# E5-24 raised both by 38,000,000 × (1 − 1 / 1.02): the investment is paid a year earlier, in that year's money.
# E5-21: the PV's ageing is its own effect (aged solve), no longer a share of the whole investment's.
PROJECT_PRE_TAX_NPV = 122043816.08849975
EQUITY_PRE_TAX_NPV = 94229811.44481882
PARTY_NET = {
    "Leasing GmbH": 120000.0,
    "Solar BV": 1264729.0698219524,
    "capex_supplier": 3354365.5453211777,
    "dso": 5414645.531699827,
    "market": 10042680.92527394,
    "om_contractor": 7897.778347348079,
    "retailer": 23714094.136384323,
    "site": -43918412.98684857,
}


def _run(extra_contracts=()):
    n, com = F._hourly_year()
    com["contracts"] = [copy.deepcopy(R.PPA), copy.deepcopy(R.LEASE), *extra_contracts]
    if extra_contracts:
        com["value_flows"] = {
            **com["value_flows"],
            "externals": [*com["value_flows"]["externals"], "Offtaker AG"],
        }
    n, cfg = R._solve(n, com)
    _inputs, vf, ledger, _res = R._ledger(n, cfg)
    # The figures are a battery's that keeps its capacity (E5-23 wears it otherwise).
    fin = F._fin(degradation_by_asset={"pv": 0.005, "bess": [0.0]})
    metrics = run_case(F._case(n, cfg, fin)).metrics
    nets = {who: d["net"] for who, d in P.by_participant(ledger, vf)["_"].items()}
    return cfg, metrics, nets


@pytest.mark.live_solve
def test_npv_and_party_sums_are_masters_with_no_offsite_contract(reset_backend):
    cfg, metrics, nets = _run()
    stored = CommercialConfig.model_validate(cfg.commercial).contracts
    assert [K.offsite_ppa_kind(c) for c in stored] == [None, None]
    assert metrics["project_pre_tax_npv"] == PROJECT_PRE_TAX_NPV
    assert metrics["equity_pre_tax_npv"] == EQUITY_PRE_TAX_NPV
    assert nets == pytest.approx(PARTY_NET, rel=NET_REL, abs=0)
    # The contracts carry cash: the fixture can see a settlement change.
    assert nets["Solar BV"] > 0 and nets["Leasing GmbH"] > 0


@pytest.mark.live_solve
def test_an_offsite_ppa_between_two_other_parties_leaves_the_sites_npv(reset_backend):
    sleeved = {
        "type": "ppa",
        "id": "sleeved_far",
        "kind": "sleeved",
        "price": 55.0,
        "tenor_years": 10,
        "seller": "Solar BV",
        "buyer": "Offtaker AG",
        "asset_ids": ["pv"],
        "sleeving_fee_eur_per_mwh": 3.0,
        "sleeving_party": "retailer",
    }
    _cfg, metrics, nets = _run([sleeved])
    assert metrics["project_pre_tax_npv"] == PROJECT_PRE_TAX_NPV
    assert metrics["equity_pre_tax_npv"] == EQUITY_PRE_TAX_NPV
    assert nets["site"] == pytest.approx(PARTY_NET["site"], rel=NET_REL, abs=0)
