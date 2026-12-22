<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E6-12 — The Results Summary's grid line does not say that grid checks failed

Status: needs-triage
Rank: B
Area: E6

## What is wrong

The readiness count has two parts: the scorecard and the grid checks after the campus run. The Guided and Expert sentences show both. The Results Summary's sentence shows only the first, also when checks after the run fail.

## Reproduction

`repro/e6/e6_12_headline.py`, with `PYTHONPATH` = `pypsa-gui/backend` and the repo root. Scorecard: 5 pass, 2 unknown. After the run: 3 of 4 grid checks fail.

| Reader | Text |
|---|---|
| Expert | 0 red flags · 2 unknown · 3 assumed · grid checks after the run: 1 of 4 pass |
| Results Summary | **5 of 7 grid-readiness checks pass** |

The summary's line is the same with and without the failed checks. Second route: `SummaryTab.tsx` 359 prints `count.text.headline` and nothing else. The counts themselves are right: checked by an own count on six templates.

## Who sees it

Results Summary, the line on its grid card.

## Line at fault

`pypsa-gui/backend/services/adequacy/grid_readiness.py`, `readiness_count`, key `headline`.

## Fix

Add the after-run part to `headline`, as in the other two, and count failed checks after the run as red flags or name them.

## Test

With a failed check after the run, `headline` names it. It fails today, so it stays out of the suite.
