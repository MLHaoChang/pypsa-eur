"""
Offsite PPAs and the CfD: their cash flows worked by hand (SCU04 K7b, issue 17
criterion 4), from `settle` to the value-flow ledger.

Issue: .scratch/site-commercial-ux/issues/17-k7-contracts-offsite-ppas.md.
Every expected amount is the arithmetic written out in the comments, on one
four-interval fixture that crosses a month end, independently of
`services/commercial/contracts.py`.

Fixture (the generator "wind", MW, and the reference price, per interval):

    stamp              w (h)  gen (MW)  ref (per MWh)
    2030-01-31 22:00   1      4         30
    2030-01-31 23:00   2      2        -10
    2030-02-01 00:00   1      6         90
    2030-02-01 01:00   2      0         50

With share 0.5 the covered output is 0.5 × gen × w = [2, 2, 3, 0] MWh (7 MWh).
A yearly volume cap of 5840 MWh pro-rates to 5840 × Σw / 8760 = 5840 × 6 / 8760
= 4 MWh for these represented hours.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from models.commercial import CfdContract, PpaContract, ValueFlowConfig
from services.commercial import contracts as K
from services.commercial import participants as P

REF = {"id": "px", "version": 1, "hash": "a" * 64, "source": "t"}
INDEX = pd.DatetimeIndex(
    ["2030-01-31 22:00", "2030-01-31 23:00", "2030-02-01 00:00", "2030-02-01 01:00"]
)
W = np.array([1.0, 2.0, 1.0, 2.0])
GEN = pd.DataFrame({"wind": [4.0, 2.0, 6.0, 0.0]}, index=INDEX)
PRICES = pd.Series([30.0, -10.0, 90.0, 50.0], index=INDEX)
CAP_4_MWH = 5840.0


def _inputs(cid: str, ref=PRICES) -> K.SettlementInputs:
    refs = {} if ref is None else {cid: (ref, [])}
    return K.SettlementInputs(
        period=None,
        index=INDEX,
        weights=W,
        generators=GEN,
        references=refs,
        modelled_year=2030,
    )


def _one(lines, stream):
    (line,) = [x for x in lines if x.value_stream == stream]
    return line


def _c(x):
    return None if x is None else round(float(x), 6)


# ── the CfD ─────────────────────────────────────────────────────────────────


def _cfd(**over):
    base = dict(
        id="cfd1",
        strike=60.0,
        tenor_years=15,
        asset_ids=["wind"],
        share=0.5,
        reference_price=REF,
        generator_owner="Wind BV",
        counterparty="State",
        indexation_pct_per_year=2.0,
        base_year=2028,
    )
    return CfdContract(**{**base, **over})


# strike_2030 = 60 × 1.02² = 62.424.


def test_an_interval_cfd_pays_the_difference_both_ways_by_hand():
    # (62.424 − 30) × 2 + (62.424 + 10) × 2 + (62.424 − 90) × 3 + 0
    # = 64.848 + 144.848 − 82.728 = 126.968, on 7 MWh.
    line = _one(K.settle(_cfd(), _inputs("cfd1")), "cfd_difference")
    assert (line.payer, line.payee) == ("State", "Wind BV")
    assert (_c(line.quantity_mwh), _c(line.amount)) == (7.0, 126.968)


def test_an_interval_cfd_suspended_at_negative_prices_turns_negative_by_hand():
    # The −10 interval pays nothing: 64.848 − 82.728 = −17.88 on 5 MWh, so the
    # generator owner pays the counterparty 17.88.
    line = _one(
        K.settle(_cfd(suspend_on_negative_price=True), _inputs("cfd1")),
        "cfd_difference",
    )
    assert (_c(line.quantity_mwh), _c(line.amount)) == (5.0, -17.88)


def test_a_reference_of_exactly_zero_is_paid_not_suspended_by_hand():
    # Suspension is for a NEGATIVE price only. With the second interval at 0:
    # (62.424 − 30) × 2 + (62.424 − 0) × 2 + (62.424 − 90) × 3
    # = 64.848 + 124.848 − 82.728 = 106.968 on 7 MWh.
    zero = pd.Series([30.0, 0.0, 90.0, 50.0], index=INDEX)
    line = _one(
        K.settle(_cfd(suspend_on_negative_price=True), _inputs("cfd1", ref=zero)),
        "cfd_difference",
    )
    assert (_c(line.quantity_mwh), _c(line.amount)) == (7.0, 106.968)


def test_a_monthly_capture_cfd_settles_on_each_months_weighted_reference_by_hand():
    # January: capture (30 × 2 − 10 × 2) / 4 = 10, difference 52.424; the −10
    # interval is suspended, so 52.424 × 2 = 104.848. February: capture
    # 90 × 3 / 3 = 90, difference −27.576 × 3 = −82.728. Total 22.12 on 5 MWh.
    line = _one(
        K.settle(
            _cfd(reference="monthly_capture", suspend_on_negative_price=True),
            _inputs("cfd1"),
        ),
        "cfd_difference",
    )
    assert (_c(line.quantity_mwh), _c(line.amount)) == (5.0, 22.12)


def test_a_cfd_without_its_reference_is_none_never_zero():
    line = _one(K.settle(_cfd(), _inputs("cfd1", ref=None)), "cfd_difference")
    assert line.amount is None and "reference_price_missing" in line.flags


# ── the financial (virtual) PPA ─────────────────────────────────────────────


def _virtual(**over):
    base = dict(
        id="vppa",
        kind="pay_as_produced",
        price=50.0,
        tenor_years=10,
        seller="Wind BV",
        buyer="site",
        asset_ids=["wind"],
        share=0.5,
        settlement="financial",
        reference_price=REF,
    )
    return PpaContract(**{**base, **over})


def test_a_virtual_ppa_settles_the_difference_on_the_covered_output_by_hand():
    # Suspended at −10 (the default): (50 − 30) × 2 + (50 − 90) × 3 = 40 − 120
    # = −80 on 5 MWh. Negative: the seller pays the buyer.
    lines = K.settle(_virtual(), _inputs("vppa"))
    line = _one(lines, "ppa_energy")
    assert (line.payer, line.payee) == ("site", "Wind BV")
    assert (_c(line.quantity_mwh), _c(line.amount)) == (5.0, -80.0)
    assert [x.value_stream for x in lines] == ["ppa_energy"]  # no energy, no fee


def test_a_virtual_ppa_suspends_before_its_volume_cap_by_hand():
    # Suspension first: [2, 0, 3, 0]. The 4 MWh cap fills chronologically:
    # [2, 0, 2, 0], 1 MWh over. (50 − 30) × 2 + (50 − 90) × 2 = 40 − 80 = −40.
    lines = K.settle(_virtual(volume_cap_mwh_per_year=CAP_4_MWH), _inputs("vppa"))
    energy, excess = _one(lines, "ppa_energy"), _one(lines, "ppa_excess_mwh")
    assert (_c(energy.quantity_mwh), _c(energy.amount)) == (4.0, -40.0)
    assert (_c(excess.quantity_mwh), excess.amount) == (1.0, 0.0)
    assert "ppa_volume_cap_exceeded" in excess.flags


def test_a_virtual_ppa_paying_through_negative_prices_by_hand():
    # No suspension: 40 + (50 + 10) × 2 − 120 = 40.
    line = _one(
        K.settle(_virtual(suspend_on_negative_price=False), _inputs("vppa")),
        "ppa_energy",
    )
    assert (_c(line.quantity_mwh), _c(line.amount)) == (7.0, 40.0)


def test_a_virtual_ppa_the_site_sells_runs_the_other_way():
    line = _one(
        K.settle(_virtual(seller="site", buyer="Offtaker"), _inputs("vppa")),
        "ppa_energy",
    )
    assert (line.payer, line.payee, _c(line.amount)) == ("Offtaker", "site", -80.0)


def test_a_financial_baseload_ppa_settles_its_fixed_shape_by_hand():
    # 3 MW × w = [3, 6, 3, 6] MWh; (50 − 30) × 3 + (50 + 10) × 6 + (50 − 90) × 3
    # + (50 − 50) × 6 = 60 + 360 − 120 + 0 = 300 on 18 MWh.
    ppa = PpaContract(
        id="base",
        kind="baseload",
        price=50.0,
        tenor_years=10,
        seller="Wind BV",
        buyer="site",
        asset_ids=["wind"],
        baseload_mw=3.0,
        reference_price=REF,
    )
    line = _one(K.settle(ppa, _inputs("base")), "ppa_energy")
    assert (_c(line.quantity_mwh), _c(line.amount)) == (18.0, 300.0)


def test_a_virtual_ppa_without_its_reference_is_none_never_zero():
    line = _one(K.settle(_virtual(), _inputs("vppa", ref=None)), "ppa_energy")
    assert line.amount is None and "reference_price_missing" in line.flags


# ── the sleeved PPA ─────────────────────────────────────────────────────────


def _sleeved(**over):
    base = dict(
        id="sl",
        kind="sleeved",
        price=55.0,
        tenor_years=10,
        seller="Wind BV",
        buyer="site",
        asset_ids=["wind"],
        share=0.5,
        sleeving_fee_eur_per_mwh=3.0,
        sleeving_party="Retailer",
    )
    return PpaContract(**{**base, **over})


def test_a_sleeved_ppa_pays_energy_to_the_seller_and_the_fee_to_the_sleever_by_hand():
    # Energy 55 × 7 = 385 to the seller; the fee 3 × 7 = 21 to the sleeving party.
    lines = K.settle(_sleeved(), _inputs("sl", ref=None))
    energy, fee = _one(lines, "ppa_energy"), _one(lines, "ppa_sleeving_fee")
    assert (energy.payer, energy.payee, _c(energy.quantity_mwh), _c(energy.amount)) == (
        "site",
        "Wind BV",
        7.0,
        385.0,
    )
    assert (fee.payer, fee.payee, _c(fee.quantity_mwh), _c(fee.amount)) == (
        "site",
        "Retailer",
        7.0,
        21.0,
    )


def test_a_capped_sleeved_ppa_still_pays_the_fee_on_all_the_output_by_hand():
    # The cap fills [2, 2, 0, 0]: 55 × 4 = 220, 3 MWh over. The sleeving party
    # still delivers all 7 MWh: fee 21.
    lines = K.settle(
        _sleeved(volume_cap_mwh_per_year=CAP_4_MWH), _inputs("sl", ref=None)
    )
    assert _c(_one(lines, "ppa_energy").amount) == 220.0
    assert _c(_one(lines, "ppa_excess_mwh").quantity_mwh) == 3.0
    assert _c(_one(lines, "ppa_sleeving_fee").amount) == 21.0


def test_a_sleeved_ppa_without_its_fee_is_none_never_zero():
    fee = _one(
        K.settle(_sleeved(sleeving_fee_eur_per_mwh=None), _inputs("sl", ref=None)),
        "ppa_sleeving_fee",
    )
    assert fee.amount is None and "sleeving_fee_not_established" in fee.flags


# ── the same cash flows on the value-flow ledger ────────────────────────────


VF = ValueFlowConfig.model_validate(
    {
        "participants": [{"id": "site", "name": "Site", "role": "site_owner"}],
        "externals": ["Wind BV", "Retailer", "State"],
    }
)


def _ledger(lines):
    settlement = [
        {
            "period": "_",
            "contract_id": ln.contract_id,
            "payer": ln.payer,
            "payee": ln.payee,
            "value_stream": ln.value_stream,
            "amount": ln.amount,
            "quantity_mwh": ln.quantity_mwh,
            "flags": ln.flags,
        }
        for ln in lines
    ]
    inputs = P.LedgerInputs(
        periods=["_"],
        site_party="site",
        bill_items={},
        bill={"_": {}},
        bill_flags={"_": []},
        retailer=None,
        settlement=settlement,
        connection_fee={"_": None},
        connection_fixed_fee={},
        curtailment_compensation=False,
        export_revenue={"_": None},
        export_split=None,
        assets=[],
        cost_breakdown_total={"_": None},
        lp_commercial={"_": None},
        disclosures={"_": {"dsr_slack": None, "voll": None}},
    )
    return sorted(
        (
            (ln.contract_id, ln.payer, ln.payee, ln.value_stream, _c(ln.amount))
            for ln in P.build_ledger(inputs, VF).periods["_"]
            if ln.contract_id
        ),
        key=repr,
    )


def test_the_ledger_books_the_three_contracts_by_party_by_hand():
    lines = (
        K.settle(
            _cfd(
                counterparty="State",
                generator_owner="site",
                suspend_on_negative_price=True,
            ),
            _inputs("cfd1"),
        )
        + K.settle(_virtual(), _inputs("vppa"))
        + K.settle(_sleeved(), _inputs("sl", ref=None))
    )
    assert _ledger(lines) == [
        # The CfD's −17.88 is reversed: the site (generator owner) pays the State.
        ("cfd1", "site", "State", "cfd_settlement", 17.88),
        ("sl", "site", "Retailer", "ppa_settlement", 21.0),
        ("sl", "site", "Wind BV", "ppa_settlement", 385.0),
        # The virtual PPA's −80 is reversed: the seller pays the site.
        ("vppa", "Wind BV", "site", "ppa_settlement", 80.0),
    ]


def test_a_sleeved_ppa_whose_fee_is_unknown_stays_unknown_on_the_ledger():
    lines = K.settle(_sleeved(sleeving_fee_eur_per_mwh=None), _inputs("sl", ref=None))
    assert ("sl", "site", "Retailer", "ppa_settlement", None) in _ledger(lines)
