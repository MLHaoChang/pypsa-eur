<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 27 Without investment periods, Guided does not say the cut-set search was cut short

Status: ready-for-agent
Size: S
Review: UX
Source: UX (62) on issue 04 slice 2, 2026-12-22; left out there because GK A2 (5) keeps a project without periods on master's words

## What

On a project without investment periods, Guided's "What can cut supply on its own" says that no single element can cut supply, and does not say when the search was cut short. The sentence is right: a capped search still finds every single point of failure. What the user cannot see is that larger combinations of failures may not all be listed. Expert says it in the key under its table. A staged project says it in both modes since slice 2 (`CappedLine`).

## Fix and acceptance

- [ ] Guided shows "The search was cut short: larger combinations of failures may not all be listed." when the payload is `capped`
- [ ] Expert says it once, not in the new line and in the key as well
- [ ] The xlsx and the report of a project without periods say the same, or the issue records why not
- [ ] Pictures of the capped state in Guided and Expert

## Files

`pypsa-gui/frontend/src/pages/results/FmecaSection.tsx`, `FmecaPeriods.tsx` (`CappedLine`, `CAPPED_WORDS`), `pypsa-gui/backend/services/adequacy/fmea_sweep_runner.py` (`CAPPED_NOTE`), `pypsa-gui/backend/services/reports/chapters.py`
