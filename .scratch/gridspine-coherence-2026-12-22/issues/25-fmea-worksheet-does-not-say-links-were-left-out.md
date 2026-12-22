<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 25 The FMEA worksheet does not say that links were left out

Status: ready-for-agent
Size: S
Review: UX
Source: UX review of #3092, 2026-12-22
Evidence: read from the code; `FmeaTab.tsx` has no reader for the keys below
Related: 15, which sends the keys

## What

`GET /results/fmea_modes` sends the links the link-outage sweep did not evaluate, with a reason each: `sweep_left_out` and `study_left_out` (not in service), `sweep_basis_refused` and `study_basis_refused` (outage basis not accepted). The worksheet lists the ranked links and shows none of these, so a reader can take the list as complete.

## Fix and acceptance

Show the lists above the table, in Guided and Expert, in the words the study's note uses ("Left out: “grid_import”, no capacity in this plan (none built, or not solved yet) · …", `sweep.left_out_text`).

- [ ] Each link left out is named with its reason, for study rows and for sweep rows
- [ ] More than five: the list ends "and N more"
- [ ] Guided shows the plain names (`plainReason`)
- [ ] Nothing is shown when no link was left out

## Files

`pypsa-gui/frontend/src/pages/results/FmeaTab.tsx`, `pypsa-gui/frontend/src/pages/results/fmea.ts`

## Comments

Built on `claude/fmea-left-out-links`, 2026-12-22 (UX (67) GO; GK A2 (14): text option (a), G6 relaxed for the study's note, the readiness reason and the tab). `occurrence.not_checked_text` holds the sentence, `tests/fixtures/basis_not_checked_sentences.json` holds the tab to it. Open: UX's answer on "Enter its FOR or EFORd instead"; pictures (the line with a left-out link and an unaccepted basis, in Guided and Expert, one dark, one with more than five); mutants; the PR, after #3092 has merged.

2026-12-22, found while taking the pictures (`../shots/25-*.small.png`), fixed on the same branch:

- `/results/fmea_modes` answered 204 whenever there was no row, so a sweep that could check no link named none, and the tab did not follow a first sweep while it ran. It now answers for any sweep, and says in `no_rows` why there is no row: still running, failed, stopped, no link could be checked, nothing ranked, or nothing to check; `no_rows_next` says what to do about it. The tab, the Improve card and the chat tool give that sentence (GK A2 (14), conditions 1 to 3; UX (68), words). 204 stays for no rows and no sweep. The workbook still writes no failure-mode table without rows.
- On a full page the table's scroll box shrank to height 0 (Expert, 1440×900; on master too). It keeps its height now.
- A study that ranked no link: issue 28.
