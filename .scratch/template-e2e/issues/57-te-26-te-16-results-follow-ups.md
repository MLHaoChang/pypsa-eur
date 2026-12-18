<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Results follow-ups from te 26 and te 16

Status: done
Model: claude-sonnet-5-5
Review: UX
Blocked by: none
Size: M
Type: task
Source: te 26 hand-off (#2127), te 16 (#2129) (filed 2026-11-28 from the coordinator's follow-up lists)

## What is left

- te 26: a per-row Edit link in `AssumptionsBehindResult.tsx` (reuse `editFor` from `WhyThisNumber.tsx`).
- te 26: no group for a project without a template marker (`useHubTemplate` null); the synthetic line is gated on ledger rows, not `LoadProfileInfo.synthetic`.
- te 26 UX: em-dash chains in the Adequacy intro and firm-capacity note; mono "Reliability goal: could not be read" (`AdequacyTab`).
- te 16 UX: show the study run time near the exports.

## Comments

## Outcome

Done in the PR on `claude/te-57-results-follow-ups`. `AssumptionsBehindResult` has an Edit link per study-run row (`editFor`) and lists the run's rows for a project without a template. The synthetic line reads `LoadProfileInfo.synthetic` through the ledger's "load shape" row, falls back to the old ledger-source rule when the id is unknown, and with no template shows when the library has any synthetic profile. The em-dash chains and the mono "could not be read" are gone, The te 16 run-time item needed no change: the Exports tab's results-workbook picker already says "Holds the latest run, from <date, time>", and the other formats are the network, not a study run, so a second line would only repeat it.

## Follow-up

- `AssumptionsBehindResult` is not user-reachable: nothing in the app mounts it (the results card uses `WhatWeAssumed`). The Edit links and the no-template group are tested and shot with fixture data only. Mount it, or fold its Edit link and no-template group into `WhatWeAssumed`, in a later issue.
