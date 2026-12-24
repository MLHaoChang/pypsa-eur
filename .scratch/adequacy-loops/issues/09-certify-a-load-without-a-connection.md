<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 09 — Certify a site with a load that nothing connects

Status: needs-triage
Rank: B
Blocked by: E4-52 (`archetypes.unconnected_loads`)
Gated: GK A2 (14)
Likely files: pypsa-gui/backend/services/adequacy/archetypes.py; pypsa-gui/backend/services/adequacy/mc.py; pypsa-gui/backend/tests/test_load_without_connection.py
Type: feature

## What

A load that no branch joins to the site or to the grid used to drop out of the certification of an energy hub. Since E4-52 the study refuses such a network at its start and names the load. It does the same for a load on a part with a grid connection of its own and none to the rest (`archetypes.loads_on_other_parts`). A part of the site that runs on its own supply on purpose can't be studied together with the rest that way.

## Acceptance

- Such a part is simulated with its own supply. An hour in which it or the hub is short counts once.
- The result names the part and its own hours.
- A part without any supply is still refused.
- The nine shipped templates don't change.
