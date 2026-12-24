"""A financial PPA/CfD whose year-1 difference is exactly 0 books no cash in ANY year."""

import sys

sys.path.insert(0, ".")
import tests.test_finance_two_leg as T
from models.finance import SolvePpa
from services.finance.case import CONTRACT_CLASS, TemplateLine
from services.finance.engine import run_case


def go(price, solve=None):
    q = 700.0
    c = T._case(
        (
            TemplateLine(
                "contract:c1:ppa_energy",
                "ppa_settlement",
                (price - 60.0) * q,
                CONTRACT_CLASS,
                indexation=0.02,
                contract_id="c1",
                price=price,
                price_qty_mwh=q,
            ),
            TemplateLine("m", "energy_export", 60_000.0, "export"),
        ),
        solve,
    )
    r = run_case(c, layers=T.LAYER)
    l = r.op.lines["contract:c1:ppa_energy"]
    print(
        price,
        "y1",
        round(l[1], 2),
        "y10",
        round(l[10], 2),
        "NPV",
        round(r.metrics["project_post_tax_npv"]),
        r.metrics.get("solve_ppa_status"),
        r.metrics.get("solved_ppa_price"),
    )


for p in (59.999, 60.0, 60.001):
    go(p, SolvePpa(contract_id="c1", target_irr=0.09, target_year=25))
print("hand y10:", 700 * 60 * (1.02**9 - 1))
