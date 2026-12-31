# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""Read the stored outside figures and hold the app to their allowed differences."""

import json
from pathlib import Path

HERE = Path(__file__).parent


def figures(name: str) -> dict:
    """A stored figures file: its source, the outside values and the allowed differences."""
    return json.loads((HERE / name).read_text(encoding="utf-8"))


def assert_within(label: str, app, outside, *, rel: float = 0.0, abs_: float = 0.0):
    """Every app value lies within the larger of ``rel`` of the outside value and ``abs_``."""
    app, outside = list(app), list(outside)
    assert len(app) == len(outside), (
        f"{label}: {len(app)} app values, {len(outside)} outside"
    )
    assert outside, f"{label}: nothing to compare"
    # ``not (<=)`` so that a NaN on either side fails.
    far = [
        f"[{i}] app {a!r}, outside {o!r}, allowed {max(rel * abs(o), abs_)!r}"
        for i, (a, o) in enumerate(zip(app, outside))
        if not abs(a - o) <= max(rel * abs(o), abs_)
    ]
    assert not far, f"{label}: " + "; ".join(far)
