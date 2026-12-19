<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# LC-20d — plausibility: a branch outside its build year is not a coverage gap

Status: needs-triage
Type: task
Parent: LC-20b (`20b-plausibility-link-branch-screen.md`)
Review: GK A
Size: S
Source: GK A (60)/(61) follow-up, unfiled until GK A (64)

## What

`services/results/plausibility.py` `_branches` (Lines, Transformers) and the Link screen append "outside build year/lifetime" to `missing` for a fixed branch in a period where it is not active. Any `missing` entry turns the rule's verdict to `not_evaluated` (line ~678). A branch that is not active in a period carries no flow by construction, so a multi-period network with one retired or not-yet-built branch never reads `passed`. GK A (60) 3: a refusal for missing data applies only to units the rule counts, never to units it excludes.

## Acceptance

- A fixed branch outside its build year/lifetime in a period is skipped for that period, not listed as not evaluated; a multi-period fixture with one such branch reads `passed` (test for Lines, Transformers and Links)
- Extendable branches keep their "effective branch capacity is not covered" entry (unchanged; existing test)
- A branch inactive in every period is named in an informational line only if the rule's output already has one; otherwise nothing changes (GK A (61) 4)
