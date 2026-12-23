# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""A gas supply that never fails and that nobody may cut, for tests whose figures are of the machines alone (E4-42)."""


def firm_gas(n):
    n.buses["gas_outages_per_year"], n.buses["gas_outage_hours"] = 0.0, 1.0
    n.buses["gas_supply_can_be_cut"] = "no"
    return n
