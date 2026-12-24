"""Through the real adapter: a financial PPA priced at its flat reference (difference exactly 0)."""

import copy

import numpy as np
import pytest
from services.finance.cashflow import build_operating
from services.finance.timeline import build_timeline
from tests.test_finance_case_adapter import *  # noqa
from tests.test_finance_case_adapter import (
    _case,
    _commercial,
    _edge7,
    _fin,
    _lines,
    _solve,
)

for _k in [k for k in globals() if k.startswith("test_")]:
    del globals()[_k]


@pytest.mark.parametrize("d", [0.0, 0.001])
def test_z(reset_backend, d):
    vf = {
        **copy.deepcopy(VF),
        "export_revenue_to": "asset_owner",
        "participants": [
            {"id": "site", "name": "Site", "role": "offtaker"},
            {"id": "developer", "name": "Dev", "role": "developer"},
        ],
        "asset_owners": [
            {"asset_id": "pv", "component": "Generator", "owner": "developer"},
            {"asset_id": "bess", "component": "StorageUnit", "owner": "site"},
        ],
    }
    ppa = {
        **PPA,
        "seller": "developer",
        "changes_dispatch": False,
        "settlement": "financial",
        "share": 0.6,
        "reference_price": REF,
        "suspend_on_negative_price": False,
    }
    from services.commercial import settlement_inputs as SI

    n, cfg = _solve(_edge7(), _commercial(vf, contracts=[ppa]))
    SI.write_reference_series(
        n,
        {
            SI.contract_column("ppa1"): (
                np.full(len(n.snapshots), PPA["price"] + d),
                REF,
            )
        },
        frame=SI.REF_PRICE_ATTR,
    )
    c = _case(n, cfg, _fin(annualise=True, cod_by_asset={"pv": COD}), owner="developer")
    ln = _lines(c.templates[0])["contract:ppa1:ppa_energy"]
    op = build_operating(c, build_timeline(c))
    print(
        "ZZ d",
        d,
        "amount",
        ln.amount,
        "qty",
        ln.price_qty_mwh,
        "price",
        ln.price,
        "idx",
        ln.indexation,
        "tenor",
        ln.tenor_years,
        "esc",
        c.inputs.escalation,
        "cash",
        np.round(op.lines["contract:ppa1:ppa_energy"], 1),
        op.reasons,
    )
