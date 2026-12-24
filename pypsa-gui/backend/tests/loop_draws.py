# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""For tests that give a sizing loop ready-made Monte Carlo figures (E4-27)."""

import numpy as np


def answer_looks(until, lole_h: float, event_h: float = 0.0) -> None:
    """The last look of ``enough_draws.PlanDraws`` at draws with the mean
    ``lole_h``, all alike but one that is worth ``event_h`` of the mean."""
    draws = np.full(until.limit, float(lole_h) - event_h)
    draws[0] += event_h * until.limit
    # All of a draw's hours in the first period, none in the others.
    until([draws, *(draws * 0.0 for _ in until.inputs.periods[1:])])
