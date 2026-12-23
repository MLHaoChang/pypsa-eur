"""
The switches of a built campus (``schema/switches.py``) on its pandapower net.
"""

import copy

from gridspine.schema.contracts import ContractError
from gridspine.schema.switches import OPEN, contacts, interlocks_hold


def with_position(campus, position, out=()):
    """
    A copy of ``campus`` whose net stands in ``position`` (``{switch:
    position}`` for every switch). ``campus`` is not changed.

    A position that breaks an interlock is refused. ``out`` names the elements
    that are out, which count as open for the interlocks; a switch among them
    must stand open. Transformers and cables are not taken out of service here.
    """
    if not interlocks_hold(campus, position, out):
        raise ContractError(f"{campus.name}: an interlock forbids this position")
    closed = {
        contact: position[name] == closing
        for name, row in campus.switches.items()
        for contact, _, _, closing in contacts(name, row)
    }
    stuck = sorted(n for n in out if n in campus.switches and position[n] != OPEN)
    if stuck:
        raise ContractError(
            f"{campus.name}: {', '.join(stuck)} is out and cannot be closed"
        )
    new = copy.copy(campus)
    new.net = copy.deepcopy(campus.net)
    names = new.net.switch["name"]
    for contact, state in closed.items():
        new.net.switch.loc[names == contact, "closed"] = state
    return new
