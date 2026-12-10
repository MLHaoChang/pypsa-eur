<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# FMEA ΔEUE larger than the year's energy

Status: needs-triage
Type: bug
Model: Opus. Review: GK A.
Size: S
Confidentiality: SAGC-1. Public standards and generic engineering only.
Parent: `../README.md` (Reliability results, single-year template).

## Problem

Results › Reliability › Energy Hub reference design, FMEA row for the site transformer: "€7.0m/yr, ΔEUE 281,730.08 MWh" at about 0.61 occurrences per year. That ΔEUE is about 70 % of a year's site energy, while the same view states an ENS cap of a few hundred MWh. A plausible single-transformer ΔEUE is the outage energy times its frequency. The criticality in € per year inherits the scale.

## Acceptance criteria

- [ ] Reproduce on a fresh `eh_datacenter` project; find whether ΔEUE is per event, per year or summed over draws or weightings.
- [ ] ΔEUE states its basis and is bounded by the annual energy at risk; a test pins it on the template.
- [ ] "Criticality (€ per year)" follows the corrected ΔEUE.

## Likely files

`backend/services/adequacy/fmea*.py`, `backend/services/adequacy/bop.py`, `frontend/src/pages/results/AdequacyTab.tsx`.