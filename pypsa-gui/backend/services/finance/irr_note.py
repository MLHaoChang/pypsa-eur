# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""An IRR that hangs on a very small first payment (IRR-NOTE-1, finance ruling 23 December 2026).

Where a case pays little at first and most of its investment later, the first year's cash can
make the IRR very high though the investment as a whole earns far less. Such an IRR is shown
with a note, is never the headline and never ranks designs. Both must hold:

1. the first payment, the investment paid before the first year with positive net cash, is under
   `FIRST_PAYMENT_SHARE` of all investment (every stage, no replacements);
2. with that first year's net cash set to 0 the IRR falls by more than `IRR_FALL` of itself, or
   no IRR is left.

A small first payment alone would also mark a sound IRR. Only an IRR above 0 is looked at."""
from __future__ import annotations

import numpy as np

from services.finance.metrics import irr

#: Assumed, set by finance; the only place they are written.
FIRST_PAYMENT_SHARE = 0.10
IRR_FALL = 0.25


def first_year_irr(cash, investment, value: float | None) -> dict | None:
    """``{"first_payment_share", "irr_without_first_year"}`` where the IRR ``value`` of the yearly
    ``cash`` hangs on its first year, else None. ``investment`` is what this cash's owner pays in
    each year (positive), without replacements."""
    if value is None or value <= 0:
        return None
    cash, investment = np.asarray(cash, dtype=float), np.asarray(investment, dtype=float)
    total = float(investment.sum())
    paid = np.flatnonzero(cash < 0)
    if total <= 0 or not len(paid):
        return None
    earning = np.flatnonzero(cash > 0)
    earning = earning[earning > paid[0]]
    if not len(earning):
        return None
    first = int(earning[0])
    share = float(investment[:first].sum()) / total
    if share >= FIRST_PAYMENT_SHARE:
        return None
    without = cash.copy()
    without[first] = 0.0
    left, _ = irr(without)
    if left is not None and value - left <= IRR_FALL * value:
        return None
    return {"first_payment_share": share, "irr_without_first_year": left}


#: ``<series>:irr_hangs_on_first_year:<share>:<IRR without the first year, or none>`` in a result's flags.
FLAG = "irr_hangs_on_first_year"


def flag(series: str, found: dict) -> str:
    left = found["irr_without_first_year"]
    return f"{series}:{FLAG}:{found['first_payment_share']!r}:{'none' if left is None else repr(left)}"


def notes(flags, metrics: dict) -> dict[str, str]:
    """``{series: note}`` for the IRRs a result's flags mark, e.g. ``project_post_tax``."""
    out = {}
    for f in flags or ():
        series, _, rest = str(f).partition(f":{FLAG}:")
        if rest:
            share, left = rest.split(":")
            out[series] = note({"first_payment_share": float(share),
                                "irr_without_first_year": None if left == "none" else float(left)},
                               metrics[f"{series}_irr"],
                               npv_established=metrics.get(f"{series}_npv") is not None)
    return out


def note(found: dict, value: float, *, npv_established: bool) -> str:
    """The note beside such an IRR, in words."""
    left = found["irr_without_first_year"]
    after = (f"the IRR would be {_pct(left)} instead of {_pct(value)}" if left is not None
             else f"there would be no IRR instead of {_pct(value)}")
    guide = " The net present value is the better guide." if npv_established else ""
    return (f"The first payment is {_pct(found['first_payment_share'])} of all investment. "
            f"Without the first year's cash {after}.{guide}")


def _pct(x: float) -> str:
    return f"{100 * x:.1f} %"
