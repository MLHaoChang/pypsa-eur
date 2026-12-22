"""Business-case refresh capex: terminal credits one phantom year."""

import sys

sys.path.insert(0, ".")
import dataclasses

from tests.test_business_case_engine import (
    _capex,
    _inputs,
    _rla_ic,
    _run,
    _term,
    _years,
)

ic0 = _rla_ic()
IC = dataclasses.replace(
    ic0, inputs=ic0.inputs.model_copy(update={"analysis_years": 10})
)
for ry in (None, 5.0):
    bc, r = _run(_inputs(_capex(life_years=5.0, refresh_years=ry)), ic=IC)
    t = _term(r, "plant")
    print(
        "refresh",
        ry,
        "years",
        _years(r)[0],
        _years(r)[-1],
        "rep",
        [x for x in bc.case.inputs.replacement_capex],
        "start",
        t.start_year,
        "remaining",
        t.remaining_years,
        "value",
        round(t.value, 2),
        "base",
        round(t.base, 2),
        "dep",
    )
