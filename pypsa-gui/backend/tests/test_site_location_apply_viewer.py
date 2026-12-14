# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""DC COH 06 (GK B C3): a viewer cannot confirm the site location, and so cannot
move the anchor or the buses. The rule is `PUT /api/projects/{name}/site-anchor`
in services/_project_write_rules.py."""

# ruff: noqa: F811 -- imported pytest fixtures
from __future__ import annotations

from services.project_write_gate import KIND
from tests.test_viewer_role_gate import as_user, baseline, world  # noqa: F401


def test_a_viewer_is_refused_and_neither_the_anchor_nor_the_buses_move(world, as_user):
    base = f"/api/projects/{world['project']}"
    ctx = world["ctx"]
    buses_before = ctx.network.buses[["x", "y"]].copy()
    viewer = as_user(world["viewer"])
    doc = viewer.get(f"{base}/site-anchor")
    assert doc.status_code == 200
    r = viewer.put(
        f"{base}/site-anchor",
        json={
            "anchor": {
                "lat": 52.52,
                "lng": 13.4,
                "source": "manual",
                "confirmed": True,
            },
            "expected_revision": doc.json()["revision"],
        },
    )
    assert r.status_code == 403 and r.json()["detail"]["error_kind"] == KIND, r.text
    assert viewer.get(f"{base}/site-anchor").json() == doc.json()
    assert ctx.network.buses[["x", "y"]].equals(buses_before)
