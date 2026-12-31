"""Refresh-terminal: NPV effect at IT-hardware shape (5-y life, 5-y refresh, 10-y case), and no-refresh-year variant."""

import sys

sys.path.insert(0, ".")
import dataclasses

from services.finance.engine import run_case
from tests.test_business_case_engine import PACK, _capex, _inputs, _rla_ic, _run, _term

ic0 = _rla_ic()
IC = dataclasses.replace(
    ic0, inputs=ic0.inputs.model_copy(update={"analysis_years": 10})
)
bc, r = _run(_inputs(_capex(life_years=5.0, refresh_years=5.0)), ic=IC)
c = dataclasses.replace(
    bc.case,
    inputs=bc.case.inputs.model_copy(
        update={
            "replacement_capex": [
                (y - 1, a, v) for y, a, v in bc.case.inputs.replacement_capex
            ]
        }
    ),
)
r2 = run_case(c, PACK)
print(
    "terminal as is",
    _term(r, "plant").value,
    "| paid at the engine's convention (last service year)",
    _term(r2, "plant").value,
    _term(r2, "plant").remaining_years,
)
