<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# LG-08a: Tariff eligibility preflight (contracted kW and connection class)

Status: needs-triage
Type: implementation
Group: R3
Blocked by: 08
Gated: yes
Review: GK B

Split from LG-08 (GK B (105) T6: a moved condition moves its acceptance test too). LG-08 records the eligibility range of `nl-liander-2026-ms` as data (`meta.source_cells.eligibility`: contracted kW above 136 and up to 2,000, voltage 1-20 kV) but the engine and preflight do not enforce it.

## Acceptance test (verbatim from LG-08-03, eligibility half)

| ID | Trigger | Required observation |
|---|---|---|
| LG-08-03 | Use an ineligible voltage class or expired schedule. | Selection/use refuses or requires an explicit eligible choice. |

Likely shape: a preflight warning in the `commercial.tariff_out_of_validity` pattern (`services/commercial/preflight.py`), keyed on the connection's contracted kW outside (136, 2000] or a non-MS connection, for any tariff whose meta declares an eligibility range. Needs a plan to GK B with an exact file allowlist before code (it touches commercial services).
