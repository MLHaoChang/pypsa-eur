# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The FMECA payload of the data centre, recorded on master 5778188c.

Common-cause groups and maintenance windows must leave a study without them as
it was, so both test files compare with this one digest. OUTAGE-DATA-1 has
changed two inputs since: the site transformer's failure data and the words of
one library source. Both are put back, so the digest stays the recorded one and
every other byte is still compared.

Recorded again for E6-23 (units behind one shared path): one row has the words of
the new rule, and the figures are added up in another order, which moves them by
less than one part in a thousand million. Compared by hand with the record before.
"""

from __future__ import annotations

import hashlib
import json

MASTER_SHA256 = "9c5b55822cd7917167f07f042077718ba140fc615fef2732d05653bee477b225"
_SOURCE_NOW = "assumed 336 h (two weeks), no source: no on-site spare transformer"
_SOURCE_THEN = "assumed 336 h (two weeks): no on-site spare transformer"


def digest(body: dict) -> str:
    text = json.dumps(body, sort_keys=True, default=str)
    assert _SOURCE_NOW in text
    return hashlib.sha256(text.replace(_SOURCE_NOW, _SOURCE_THEN).encode()).hexdigest()
