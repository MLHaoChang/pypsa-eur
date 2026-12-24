# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
Figures worked by hand, or pinned from an earlier version, with every cable of the minimum case at 80 °C.
``test_fault_heat.py`` covers the temperature itself (E2-07); a file that imports ``cables_at_80_degc`` holds
everything else in the calculation to the figures it had.
"""

import pytest

from gridspine.static import fault_heat as FH


@pytest.fixture(autouse=True)
def cables_at_80_degc(monkeypatch):
    monkeypatch.setattr(FH, "THETA_START_C", 80.0)
    monkeypatch.setattr(
        FH, "settle", lambda currents, r20, t_s: (dict.fromkeys(r20, 80.0), True)
    )
