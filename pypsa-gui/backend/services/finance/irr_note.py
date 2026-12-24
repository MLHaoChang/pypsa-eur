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

#: A stored report's limits: a case runs for at most 60 years, and a note takes about 200 characters.
MAX_YEARS = 300
MAX_NOTE = 400


def early_income_irr(cash, investment, value: float | None) -> dict | None:
    """``{"first_payment_share", "irr_without_early_income", "large_later"}`` where the IRR ``value`` of the yearly
    ``cash`` hangs on its early income, else None. ``investment`` is what this cash's owner pays in
    each year (positive), without replacements."""
    if value is None or value <= 0 or len(cash) > MAX_YEARS:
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


def stored_notes(payload) -> dict[str, str]:
    """The notes a report's project payload keeps, by series. Every reader of a stored note goes through this one:
    a report can come from a file, so only text for one of the four IRRs counts, cut to `MAX_NOTE`."""
    kept = payload.get("irr_notes") if isinstance(payload, dict) else None
    if not isinstance(kept, dict):
        return {}
    return {s: text[:MAX_NOTE] for s in NAMES if _is_writable(text := kept.get(s))}


def _is_writable(text) -> bool:
    if not isinstance(text, str) or not text.strip():
        return False
    try:
        text.encode("utf-8")
    except (
        UnicodeEncodeError
    ):  # half of a surrogate pair: no answer and no file can carry it
        return False
    return True


def note_of(payload: dict | None, series: str) -> str | None:
    """The note a report's project payload keeps for one IRR, or None."""
    return stored_notes(payload).get(series)


def _marked(flags) -> dict[str, dict]:
    """What `early_income_irr` found, by series, read back from a result's flags."""
    out = {}
    for f in flags or ():
        series, _, rest = str(f).partition(f":{FLAG}:")
        if rest:
            share, left, large_later = rest.split(":")
            out[series] = {
                "first_payment_share": float(share),
                "irr_without_early_income": None if left == "none" else float(left),
                "large_later": large_later == "1",
            }
    return out


def notes(flags, metrics: dict) -> dict[str, str]:
    """``{series: note}`` for the IRRs a result's flags mark, e.g. ``project_post_tax``."""
    return {
        series: note(
            found,
            metrics[f"{series}_irr"],
            npv_established=metrics.get(f"{series}_npv") is not None,
        )
        for series, found in _marked(flags).items()
    }


def figures(flags, metrics: dict, series: str) -> str | None:
    """A note's two IRRs alone, for a list whose first note is said in full; None without one."""
    if (found := _marked(flags).get(series)) is None:
        return None
    left = found["irr_without_early_income"]
    return f"{'none' if left is None else _pct(left)} instead of {_pct(metrics[f'{series}_irr'])}"


def note(found: dict, value: float, *, npv_established: bool) -> str:
    """The note beside such an IRR, in words."""
    left = found["irr_without_early_income"]
    income = (
        "income before the next large investment"
        if found["large_later"]
        else "first year's income"
    )
    effect = (
        f"Without the {income} the IRR would be {_pct(left)} instead of {_pct(value)}."
        if left is not None
        else f"The IRR is {_pct(value)}, but without the {income} there would be none."
    )
    guide = " The net present value is the better guide." if npv_established else ""
    return f"The first payment is {_pct(found['first_payment_share'])} of all investment. {effect}{guide}"


def _pct(x: float) -> str:
    return f"{100 * x:.1f} %"
