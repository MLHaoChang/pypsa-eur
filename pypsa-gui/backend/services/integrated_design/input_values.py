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
from services.integrated_design import grid_checks

logger = logging.getLogger(__name__)

#: A value that a user entered in the campus file.
_ENTERED = "user"
_TABLES = ("generators", "storage_units", "links")


def of(n, folder) -> tuple[C.InputValue, ...]:
    """``folder``: the one with the project's files. Raises ``grid_checks.Unreadable``."""
    out = _of_grid(grid_checks.Typed.of(folder))
    for df in _TABLES:
        table = getattr(n, df)
        for name in table.index[table["active"].astype(bool)]:
            rate, repair, rate_source, repair_source = offers._outage(n, df, name)
            if rate is None:
                continue
            for key, label, value, unit, source in (
                (
                    "rate",
                    "share of the time out of service",
                    rate * 100,
                    "%",
                    rate_source,
                ),
                ("repair", "repair time", repair, "h", repair_source),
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


def _of_grid(typed: grid_checks.Typed) -> list[C.InputValue]:
    """What the grid checks take from the project's own campus file."""
    source = C.Source(_ENTERED, "campus file of the project")
    out = []
    if typed.f_hz is not None:
        out.append(C.InputValue("campus:f_hz", "frequency", typed.f_hz, "Hz", source=source))  # fmt: skip
    for key, (label, unit) in grid_checks.FROM_THE_OPERATOR.items():
        if key in typed.pcc:
            out.append(C.InputValue(f"campus:pcc:{key}", f"grid connection: {label}", typed.pcc[key]["value"], unit, source=source))  # fmt: skip
    for name, pf in typed.power_factors.items():
        out.append(C.InputValue(f"campus:pf:{name}", f"{name}: power factor", pf["value"], source=source))  # fmt: skip
    return out


def now(ctx, folder) -> tuple[C.InputValue, ...] | None:
    """Those of an open project, None when they cannot be read."""
    if ctx is None:
        return None
    try:
        return of(ctx.network, folder)
    except Exception:  # noqa: BLE001 - a table in the middle of a change must not fail the read
        logger.warning("integrated design: the inputs cannot be read", exc_info=True)
        return None
