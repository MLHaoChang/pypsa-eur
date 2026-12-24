# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The FMECA payload of the data centre, recorded on master 5778188c.

Common-cause groups and maintenance windows must leave a study without them as
it was, so both test files compare with this one digest. OUTAGE-DATA-1 has
changed two inputs since: the site transformer's failure data and the words of
one library source. Both are put back, so the digest stays the recorded one and
every other byte is still compared. E4-12 counts the public supply's 0.487 h as entered,
not as an hour: ``one_hour_floor`` puts that back.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from unittest import mock

from services.adequacy import rbd

MASTER_SHA256 = "8c7dc432c468dc8544c13c90d342fd4d9da1d7f8b41148b1718c7b4365e64832"
_SOURCE_NOW = "assumed 336 h (two weeks), no source: no on-site spare transformer"
_SOURCE_THEN = "assumed 336 h (two weeks): no on-site spare transformer"


def one_hour_floor():
    """Within it, the diagram takes a repair time under one hour as one hour, as it did before E4-12."""
    rates = rbd._rates

    def floored(c):
        return rates(replace(c, mttr_hours=max(1.0, c.mttr_hours)))

    return mock.patch.object(rbd, "_rates", floored)


def digest(body: dict) -> str:
    text = json.dumps(body, sort_keys=True, default=str)
    assert _SOURCE_NOW in text
    return hashlib.sha256(text.replace(_SOURCE_NOW, _SOURCE_THEN).encode()).hexdigest()
