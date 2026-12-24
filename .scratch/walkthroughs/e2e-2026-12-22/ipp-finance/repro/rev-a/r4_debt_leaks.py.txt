"""(a) equity source ignores a grant; (b) book_value: UNLEVERED NPV depends on IDC."""

import sys

sys.path.insert(0, ".")
import dataclasses
from datetime import date

import tests.test_finance_two_leg as T
from models.finance import DebtTranche, Incentive, TerminalValueRule
from services.finance.engine import run_case
from services.finance.report import *


def mk(debt, inc=(), tv=None, **kw):
    c = T._case(T._physical())
    u = dict(
        debt=debt,
        incentives=list(inc),
        financial_close=date(2028, 1, 1),
        capex_phasing=[0.4, 0.3, 0.3],
        analysis_years=8,
        **kw,
    )
    if tv:
        u["terminal_value"] = TerminalValueRule(method=tv)
    c = dataclasses.replace(c, inputs=c.inputs.model_copy(update=u))
    layers = (
        T.TaxLayer(
            name="corp",
            rate=0.25,
            depreciation=(T.DepreciationClass("pv:sl_20", 1.0, T.sl_half_year(20)),),
        ),
    )
    return run_case(c, layers=layers)


d = lambda a: (
    [
        DebtTranche(
            kind="term_loan",
            amount=a,
            rate=0.08,
            tenor_years=8,
            dsra_months=0,
            upfront_fee=0,
            commitment_fee=0,
            grace_years=0,
        )
    ]
    if a
    else []
)
for a in (0, 1, 300_000.0, 500_000.0):
    r = mk(d(a), tv="book_value")
    print(
        "book_value debt",
        a,
        "idc",
        round(r.debt.idc_total),
        "project pre/post NPV",
        round(r.metrics["project_pre_tax_npv"]),
        round(r.metrics["project_post_tax_npv"]),
        "terminal",
        round(r.terminal[-1]),
    )
for a in (0, 500_000.0):
    r = mk(d(a), tv=None)
    print("none debt", a, "project NPV", round(r.metrics["project_post_tax_npv"]))
r = mk(
    d(300_000.0),
    [Incentive(kind="grant", amount=200_000.0, grant_tax_treatment="reduces_basis")],
)
e = r.cash["equity_pre_tax"]
c = r.tl.index(r.tl.cod_year)
print(
    "grant 200k: sources",
    r.debt.sources,
    "uses",
    r.debt.uses,
    "equity cash paid in construction",
    -e[:c].sum(),
)
r = mk(d(620_000.0))
print(
    "over-borrowed by a fixed amount: project (unlevered) NPV",
    r.metrics["project_post_tax_npv"],
    r.reasons,
)
