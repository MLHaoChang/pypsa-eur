<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E8-45 The Reliability tab says "Not run yet" above a table of the study's figures

Status: ready-for-agent
Rank: C (wording; no figure is wrong)
Review: GK app + second pass + UX
Blocked by: #3085
Builder: fresh session
Source: picture `fmea-left-out-scope-expert-dark` of #3085, 24 December 2026; wording by UX (68)

## Problem

After a reliability study, without a run of the project itself, the chip beside "Reliability" and the page head say "Not run yet", above a full table of the study's figures.

## Wanted

- The tab's chip follows what the tab shows. "Not run yet" only when the tab has no figures at all.
- Figures from a study and no run of the project: "From the reliability study". When that study is out of date: "From the reliability study, out of date", warning colour.
- The page head uses the words it already has for this case, "the reliability study's solve". Where the study's solve is no longer loaded: "optimisation not run yet" instead of "not run yet".

## Acceptance

- [ ] A page test for each of the four states: nothing run, study only, study out of date, project run.
- [ ] The other result tabs are checked for the same case.
- [ ] Pictures in light and dark.
