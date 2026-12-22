<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Issue 26: state on 22 December 2026

Branch `claude/generating-plant-reactive`, no PR yet. Code head `3657f116`; it holds master `0f35efbb`.

## Built

- The draft writes no class into the campus file. `site_class` in `gridspine/ingest/campus.py` calculates it whenever the file is read; `pcc.generating_plant` is only the user's override. The requirement carries `generating_plant`, `site_class_stated` and `site_class` for every site.
- `pcc_reactive` is unknown on a generating plant, in both tables. A power factor stated by the user keeps it judged.
- "Sized for the limit of demand sites, which does not apply to this site." stands on the sizing table (`note`), the purchase, renewal and unresolved rows of both investment methods, the unresolved list and the equipment schedule. The escalation history and the harmonic filter's balance note say it in their own words.
- The backend state has `site_class` (calculated class and reason); the campus form has the select "Site class".

## Verdicts

- GK GridSpine (12), session_01G7qCujzn3gxLA6b6KvCYQb: GO, and yes to four points (22 December, 15:04 UTC). No OK on a head yet.
  1. A calculated demand site keeps master's text in its detail.
  2. The PR body names the two places without the sentence: the per-period cost table and the owner assets handed to the investment case.
  3. The flag "the case is not compliant without it" stays until issue 09. Write into issue 09 that the sentence has to change in `CampusInvestmentSection.tsx`, in the chat tool's text in `campus_electrical.py` and in the flag of the investment case. NOT DONE: no file for issue 09 was found on master, `claude/control-strategy-reason` or `claude/integrated-design-records`.
  4. The follow-up issue is `issues/01-readers-of-the-demand-limit.md`. The PR body names it.
- UX (68), session_01G7qCujqkKtcD8jjoJiBoJm: places OK, words GO; the words are built. Two differences to tell UX: the line under the table ends "P_ref is 40 MW, peak export over every hour of the prepared periods.", because the source is the engine's text; the detail does not name a load that the draft left out.
- Pictures for UX, at most 800 px wide: the form (calculated, and set against the calculation), the compliance row, one investment row with the sentence; Guided and Expert where they differ, one dark. `shoot.mjs` is on `claude/control-strategy-reason`.

## Tests

- The backend failure of the earlier session did not come back. On that session's code merged with master `0f35efbb`, all 441 gridspine and 393 backend tests of its list passed. Files were probably edited while its tests ran; not proven.
- On `3657f116`: `test_generating_plant.py` 29 passed; five selected panel and form tests and `tsc` passed. `test_equipment_schedule.py` had 62 passed and 1 failed on a "; " that the new words made ". "; the test was corrected and not run again.
- The wider tests were running on `9c31ce0e`, one commit earlier: 391 gridspine tests passed and none failed when they were stopped. The backend group had shown no failure, but was not finished. Repeat both on the final head. Split them over three processes; `test_campus_electrical_service.py` and `test_bundle_campus.py` alone take 13 minutes.

## Left

1. Nine templates, before (master) and after. No study result exists yet; the solves were in the old container. `solve9.py`, `nine_sites.py` and `table.py` are in `.scratch/integrated-design/grid-checks-4/` on `claude/control-strategy-reason`. The concentrator needs `"mip_rel_gap": 0.002` in the solver options (323 s here); say so in the PR.
2. The wider tests, above.
3. Pictures, then `scripts/coord/mutants.py` on the changed engine and service modules. It changes the file in place, so use a worktree of its own.
4. `mp-code-review` ran on `5eb1d5ce`; its findings are fixed in the two commits after it, which were not reviewed again. Not changed: the assistant's tool text still calls `requirement` "the PCC reactive band applied" (the chat attribute list is at its limit).
5. `scripts/coord/prepush.sh`, then the PR from master. The PR body also says that the campus file does not keep the list of loads the draft left out (it is in the backend's notes file, shown above the form), and that a run from before this change keeps its old verdict until it is run again.
6. Issue 24 (`claude/one-connection-checks`) changes the same row, with the same form: status "unknown" and "Not judged: ...". Whoever lands second merges, keeps both and runs the nine templates again.
7. Not told yet: the planning lead, that issue 09 replaces this sizing (GK's A3), and the generic engine's session, the function name `is_generating_plant`. Its old id, session_01G7qCukZvbi1GEBToTrZwqP, is inactive.
