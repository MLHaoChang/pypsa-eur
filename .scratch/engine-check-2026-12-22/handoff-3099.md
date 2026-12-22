<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Hand-off 2: #3099, connection schedule on a sized link (E8-11, E8-12)

Delete this file before the PR merges.

**Order.** Merges after #3080 (7ac3a340 is merged in) and #3096 (its older 213294de is in; its head was 82e555b0). Merge master once both are in. This PR's own change: `git diff $(git merge-tree --write-tree 213294de 7ac3a340) HEAD`.

**Reviewers** (they rotate; look up the ids with `list_sessions`): GK A2 (12) was at its context limit, its successor GK A2 (13) gives the verdict. Second pass (16) session_01G7qCumiRrvodJQyEsPM9MB. UX (67) session_01G7qCujmycTjSmrzEcewJDk. GK finance (3) session_01G7qCukRYaBRnYDkBFeoGDB should see the import-cap costs (E8-11), GK A2 asks; not told yet. No OK yet; UX NOT OK @0b6d87f0 is the last verdict.

## Built since 2711af68

- **0 MW import cap**: never refused (minimum size, set capacity, size limits per period). Found on the way: under a firm agreement without a fee it was also written as the largest size, below the minimum, so that solve had no solution. Fixed in `levers.apply_lever_scenario`. The row says which size stays (GK A2 asks for it).
- **UX asks 1 to 5** with UX (66)'s words. The engine now gives data, `solved_sizes_mw` and `cap_without_effect_mw`, and `EhReferenceDesignPanel.leverNote` words it; `size_note` is gone.
- **Old availability records**: `record.SCHEDULE_CODE` and `SCHEDULE_KEY` ("connection_schedule"), `NetworkProbe.scheduled`, `energization.has_flat_schedule`, `mix.SCHEDULE_FIGURE`, `option_ranking._leaves_out_the_schedule`, the report's RAM lines and `becauseWords`.
- **Guard tests** from GK A2 and the second pass: `built_in_steps` in `apply_energization` (killed by hand), the schedule's price added to the link's own, a negative schedule value, `co2_cap.unreachable` in the list of solve calls, the CFE bound.
- Issues: E8-11, E8-12 and gridspine-coherence 25 set to done; E8-15 filed (GK A2: own issue, rank A). Release note extended.

Sent to UX (67), no answer yet, four wordings UX (66) did not give: "the connection is closed but keeps its size of 40 MW"; "this cap has no effect: the connection may be 62 MW at most · solved size 30 MW"; "the connection's limit of 48 MW, above its size of 40 MW"; the three texts for old records.

Second pass (16) was asked for the two other guards its predecessor's summary mentions ("3 guards removable"); the PR comment names one.

## Left

1. **Pictures** for UX: none made. Copy the pattern of `.scratch/engine-check-2026-12-22/shots/shoot.mjs` (a temporary vite page, API answers mocked, `.small` copies through `scripts/coord/shots.sh`).
   - The import-cap table, light and dark: `EhReferenceDesignPanel` (click `eh-reference-design-toggle`; `/results/eh_study`, `/results/eh_levers`). The test network of `test_lever_import_cap_sized_link` with a 30 MW schedule, `p_nom_min` 20 and `p_nom_max` 62 should give every kind of row with caps 0 (closed), 10 (refused), 25 (plain meets), 50 (solved size 30) and 80 (no effect); not run.
   - The week view with a fixed limit below the size and with a varying one: `LoadShapeTab` (`/results/displayed/loadshape`).
   - The study chain's RAM stage out of date with `connection_schedule`: `StudyChainStepper`.
   - None of the first two reads the Guided/Expert mode, so one mode shows both; say so to UX.
2. **Affected tests**: 551 files for this PR's own change, 2 done. Run on the final code: ENERGY_HUB `e2e_review`, `import_energy_cap`, `review`; `lever_import_cap_sized_link`, `energization_extendable`, `results_load_shape`, `results_plausibility`, `oj18_oj19_plausibility_journey`, `adequacy_rbd_periods`, `scenario_bundle_ram_periods`, `cfe_constraint` pass, and the vitest files of the panel and the stepper, and `tsc`. (The first three and the load-shape, plausibility-journey ones ran before the last edits to `levers.py` or other files.)
3. **Mutants**: none finished in this session. For this PR's own lines only: make a commit from the merge tree above (`git commit-tree <tree> -p 213294de`), a second one from HEAD's tree on top of it, check that out in a worktree and pass the first as `--base`; the same worktree and base serve `affected-tests.py`. Modules and tests: `load_shape` / `test_results_load_shape`; `plausibility` / `test_results_plausibility`; `levers` / `test_lever_import_cap_sized_link`; `record`, `chapters`, `bundle_chain`, `study_chain/__init__` / `test_scenario_bundle_ram_periods`; `mix`, `option_ranking`, `rbd` / `test_adequacy_rbd_periods`; `site_import_calculations` / `test_site_import_assurance`; `cfe_constraint` / `test_cfe_constraint`; `energization`, `contingency_dispatch`, `process_uc`, `objective`, `island`, `island_survival`, `sizing_loop_runner`, `_build` / `test_energization_extendable`. GK A2 asks for the process, island, levers, load shape, plausibility, flat diagram and CFE ones.
4. PR body: the results of 2 and 3, the new behaviour above, `cfe_constraint` for fixed links in the reader table, E8-15 under "Not in this PR", the session id.
5. Then ask all four reviewers for the verdict on that head, green CI, `ready for batch <full sha>` to the merge lead, session_01G7qCukWLJoRyh4nHLDzqTs.
