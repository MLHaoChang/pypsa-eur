<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# FMEA ΔEUE larger than the year's energy

Status: ready-for-agent
Type: bug
Model: Opus. Review: GK A.
Size: S
Confidentiality: SAGC-1. Public standards and generic engineering only.
Parent: `../README.md` (Reliability results, single-year template).

## Problem

Results › Reliability › Energy Hub reference design, FMEA row for the site transformer: a criticality in € per year and a ΔEUE in MWh, at less than one occurrence per year. That ΔEUE is a large share (well over half) of a year's site energy, and about three orders of magnitude above the ENS cap the same view states. A plausible single-transformer ΔEUE is the outage energy times its frequency. The criticality in € per year inherits the scale.

## Acceptance criteria

- [ ] Reproduce on a fresh `eh_datacenter` project; find whether ΔEUE is per event, per year or summed over draws or weightings.
- [ ] ΔEUE states its basis and is bounded by the annual energy at risk; a test pins it on the template.
- [ ] "Criticality (€ per year)" follows the corrected ΔEUE.

## Likely files

`backend/services/adequacy/fmea*.py`, `backend/services/adequacy/bop.py`, `frontend/src/pages/results/AdequacyTab.tsx`.