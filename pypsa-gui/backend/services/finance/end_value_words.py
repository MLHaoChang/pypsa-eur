# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Why a case has no end value (END-VALUE-1), in one sentence that names the field to fill in: for the investment
case's note and the business case's workbook. The page reads the same words from `endValueReasons.json` (a test holds
the two together). Each stands after "Not established: " and before a full stop."""

from __future__ import annotations

from collections.abc import Iterable

END_VALUE_WORDS = {
    "terminal_needs_inflation": (
        "the end value needs an inflation rate. Enter “Inflation for the investment case” in Finance inputs, "
        "then run again"
    ),
    "terminal_rate_unusable": (
        "the inflation is above a discount rate, so the end value cannot be worked out. Correct one of the two in "
        "Finance inputs, then run again"
    ),
    "terminal_needs_lp_rate": (
        "the end value needs the discount rate of the optimisation. Run the optimisation again, then the investment "
        "case"
    ),
    "escalation_missing:capex": (
        "the end value needs a price increase for investment costs. Enter “Escalation capex” in Finance inputs, "
        "then run again"
    ),
}


def end_value_words(codes: Iterable[str]) -> str | None:
    """The sentence of the first of the end value's own reasons in `codes`, else None."""
    return next((END_VALUE_WORDS[c] for c in codes if c in END_VALUE_WORDS), None)
