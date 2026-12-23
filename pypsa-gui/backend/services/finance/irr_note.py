# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""An IRR that hangs on a very small first payment (IRR-NOTE-1, finance ruling 23 December 2026).

Where a case pays little at first and most of its investment later, the income in between can
make the IRR very high though the investment as a whole earns far less. Such an IRR is shown
with a note, is never the headline and never ranks designs. Both must hold:

1. the first payment, the investment paid before the first year with positive net cash, is under
   `FIRST_PAYMENT_SHARE` of all investment (every stage, no replacements);
2. without the operating cash from that year to the year before the next large investment, or
   without that year's alone where none follows, the IRR falls by more than `IRR_FALL` of
   itself, or no IRR is left. An investment is large from `LARGE_INVESTMENT_SHARE` of all; the
   investments themselves stay in.

A small first payment alone would also mark a sound IRR. Only an IRR above 0 is looked at."""

from __future__ import annotations

import numpy as np

from services.finance.metrics import irr

#: Assumed, set by finance; the only place they are written.
FIRST_PAYMENT_SHARE = 0.10
LARGE_INVESTMENT_SHARE = 0.10
IRR_FALL = 0.25


def early_income_irr(cash, investment, value: float | None) -> dict | None:
    """``{"first_payment_share", "irr_without_early_income", "large_later"}`` where the IRR ``value`` of the yearly
    ``cash`` hangs on its early income, else None. ``investment`` is what this cash's owner pays in
    each year (positive), without replacements."""
    if value is None or value <= 0:
        return None
    cash, investment = (
        np.asarray(cash, dtype=float),
        np.asarray(investment, dtype=float),
    )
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
    later = np.flatnonzero(investment[first + 1 :] >= LARGE_INVESTMENT_SHARE * total)
    end = first + 1 + int(later[0]) if len(later) else first + 1
    without = cash.copy()
    without[first:end] = -investment[first:end]
    left, _ = irr(without)
    if left is not None and value - left <= IRR_FALL * value:
        return None
    return {
        "first_payment_share": share,
        "irr_without_early_income": left,
        "large_later": len(later) > 0,
    }


#: In a result's flags: ``<series>:irr_hangs_on_early_income:<share>:<IRR without it, or none>:<large_later, 1 or 0>``.
FLAG = "irr_hangs_on_early_income"
#: The four IRRs in words, by series.
NAMES = {
    f"{o}_{t}": f"{o.capitalize()} IRR, {t.replace('_', '-')}"
    for o in ("project", "equity")
    for t in ("pre_tax", "post_tax")
}


def flag(series: str, found: dict) -> str:
    left = found["irr_without_early_income"]
    left = "none" if left is None else str(float(left))
    return f"{series}:{FLAG}:{float(found['first_payment_share'])}:{left}:{found['large_later']:d}"


def note_of(payload: dict | None, series: str) -> str | None:
    """The note a report's project payload keeps for one IRR, or None."""
    return ((payload or {}).get("irr_notes") or {}).get(series)


def notes(flags, metrics: dict) -> dict[str, str]:
    """``{series: note}`` for the IRRs a result's flags mark, e.g. ``project_post_tax``."""
    out = {}
    for f in flags or ():
        series, _, rest = str(f).partition(f":{FLAG}:")
        if rest:
            share, left, large_later = rest.split(":")
            out[series] = note(
                {
                    "first_payment_share": float(share),
                    "irr_without_early_income": None if left == "none" else float(left),
                    "large_later": large_later == "1",
                },
                metrics[f"{series}_irr"],
                npv_established=metrics.get(f"{series}_npv") is not None,
            )
    return out


def note(found: dict, value: float, *, npv_established: bool) -> str:
    """The note beside such an IRR, in words."""
    left = found["irr_without_early_income"]
    after = (
        f"the IRR would be {_pct(left)} instead of {_pct(value)}"
        if left is not None
        else f"there would be no IRR instead of {_pct(value)}"
    )
    income = (
        "income before the next large investment"
        if found["large_later"]
        else "first year's income"
    )
    guide = " The net present value is the better guide." if npv_established else ""
    return (
        f"The first payment is {_pct(found['first_payment_share'])} of all investment. "
        f"Without the {income} {after}.{guide}"
    )


def _pct(x: float) -> str:
    return f"{100 * x:.1f} %"
