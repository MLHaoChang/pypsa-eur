# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
The failure data of the site's own machines, with where each value comes from: a result keeps them, and a later reader
compares them with the project as it is then. What is on offer has its own figures in the result.
"""

from __future__ import annotations

import logging

from services.integrated_design import candidates as offers
from services.integrated_design import contracts as C

logger = logging.getLogger(__name__)

_TABLES = ("generators", "storage_units", "links")


def of(n) -> tuple[C.InputValue, ...]:
    out = []
    for df in _TABLES:
        table = getattr(n, df)
        for name in table.index[table["active"].astype(bool)]:
            rate, repair, source = offers._outage(n, df, name)
            if rate is None:
                continue
            for key, label, value, unit in (
                ("rate", "share of the time out of service", rate * 100, "%"),
                ("repair", "repair time", repair, "h"),
            ):
                out.append(
                    C.InputValue(
                        f"{df}:{name}:{key}",
                        f"{name}: {label}",
                        round(value, 9),
                        unit,
                        source=source,
                    )
                )
    return tuple(out)


def now(ctx) -> tuple[C.InputValue, ...] | None:
    """Those of an open project, None when they cannot be read."""
    if ctx is None:
        return None
    try:
        return of(ctx.network)
    except Exception:  # noqa: BLE001 - a table in the middle of a change must not fail the read
        logger.warning("integrated design: the inputs cannot be read", exc_info=True)
        return None
