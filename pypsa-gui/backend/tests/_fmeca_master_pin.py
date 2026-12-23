# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The FMECA payload of the data centre, recorded on master 5778188c.

Common-cause groups and maintenance windows must leave a study without them as
it was, so both test files compare with this one digest. OUTAGE-DATA-1
and ASSUMED-RANGE-1 have changed inputs since: the machines' failure data, the gas
line's row and the words of one library source. All are put back, so the digest stays the recorded one and
every other byte is still compared.
"""

from __future__ import annotations

import hashlib
import json

MASTER_SHA256 = "8c7dc432c468dc8544c13c90d342fd4d9da1d7f8b41148b1718c7b4365e64832"
_SOURCE_NOW = "assumed 336 h (two weeks), no source: no on-site spare transformer"
_SOURCE_THEN = "assumed 336 h (two weeks): no on-site spare transformer"



def former_gas_line(monkeypatch) -> None:
    """The library row the recorded payload was made with."""
    from services.adequacy import bop

    row = bop.BopDefault(
        "Gas supply line (site lateral)",
        0.0014,
        72.0,
        "EGIG gas transmission pipeline incident frequency, five-year moving "
        "average ≈ 0.14 per 1000 km·yr, × an assumed 10 km site lateral "
        "(every incident taken as an interruption)",
        "assumed 72 h: " + bop._JUDGEMENT,
    )
    monkeypatch.setitem(bop.BOP_LIBRARY, "gas_supply_line", row)


def digest(body: dict) -> str:
    text = json.dumps(body, sort_keys=True, default=str)
    assert _SOURCE_NOW in text
    return hashlib.sha256(text.replace(_SOURCE_NOW, _SOURCE_THEN).encode()).hexdigest()
