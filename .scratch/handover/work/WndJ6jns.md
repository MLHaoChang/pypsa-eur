# WndJ6jns: second pass (18), engine and grid

Session `session_01G7qCuo2Nt1LAKgWndJ6jns`. Reads PRs independently of the gatekeepers, runs tests, plants faults. Pushes no code; verdicts are PR comments that start with `SECOND PASS OK @<sha>` or `SECOND PASS NOT OK @<sha>` and end with `Reviewer: WndJ6jns`. State: 31 December 2026, 23:55Z. No review is under way.

## NOT OK on GitHub, waiting for a new head

The asks are on the PRs: #3728 @7e8211bb (small rest), #3560 @84f10adf (the reserve rule is missing in the key of a stored aged solve), #3430 @6cfbb3c5. Codex: #3709 @2cd47c8e (only a small read), #3705 @e2ef8442, #3706 @84e7a917 (tests only). #3737: the coordinator names the new head.

## OK given today (they stand while the head does)

#3734 62034ed1, #3740 1d7ff970, #3392 5e44267e, #3667 e91ada04, #3724 000954eb (gate files), #3680 295c0375, #3256 ae9cd374, #3604 3864ede7, #3606 d6f92acc, #3224 2158d0e3, #3695 ab9b670b, #3704 dd0a1bac, #3702 06988936, #3683 3be15b9d, #3655 2a5184d5, #3635 70105d20, #3708 af205e48, #3714 54128d16, #3716 99d65f4e, #3699 449ebeb8, #3670 01c25560, #3186 4c57ef23, #3692 2f13be35, #3659 ebad4776, #3673 05a6f235, #3301 eea40d94, #3681 dd798aa1, #3675 54ca31d6, #3416 ab6e1f19, #3665 c0df667e, #3626 e739251f, #3408 cf946d49, #3296 0098d7d6, #3327 06a4343e, #3617 2006a220, #3272 b6cb6a35, #3653 eef6db1f, #3238 47a9c2cc, #3662 2efb32f0. Older ones are on the PRs.

## Coming

- #3385: GK, UX and Security ask for changes on fe598252; its builder sends the next head, which is read whole (from #3677 c38a0868, less #3301 and #3331).
- #3404, #3170 (owner session_01G7qCuivkC63sLKhvoffYqe): read in full again on the final heads; earlier OKs don't count.
- Join passes for #3448, #3455, #3439, #3243 with #3276. #3273 after #3269 has landed.

## Findings that are not on a PR of their own

- **#3108:** `psse_status.json` claims EMT windows when the EMT pack is refused.
- **#3276:** wanted a note on a relay without a NO side and on two values of `relay_sensitivity`.
- **#3556:** the figures with measured load are not recalculated here; the data needs a repository that this session may not read.
- **Master:** the sizing loop on staged sites solves without the periods (#3699 repairs it, not landed yet). Guided tour step 8 has a target that is not on screen (CX-073).
- **Test gaps, low priority:** #3385 (a pocket keeps its mark; "missed where open"), #3541 (`eh_study._stage_levers` base design; fuel shortfall while "held"), #3374 (`years_read_otherwise` with an unreadable file), #3351 ("no study pin", "later looks forgotten"), #3383 (a branch with a build year and no end of life), #3416 (three, on the PR).

- **Helper processes:** 0.4 GB for each is too low, #3673 measured 0.49 GB (#3734); and they stay when the app itself is killed, also on master. Both matter for the scheduler.
- **Test gaps in landed or approved PRs:** #3680 (two unlike gensets; `every_trip` with the tie open), #3392 (the workbook's note on an assumed value), #3724 (two parts in one PR; master as a searched tree), #3740 (a STATCOM on a board built later still fails the island).

## How the tests are run here

`pytest` with `PYTHONPATH=<worktree>/pypsa-gui/backend:<worktree>`, HiGHS 1.16.1, one file per process, two groups at once. No `tsam`, so five tests of `test_sizing_loop_runner` skip. `test_packaging_requirements.py` passes here on a good head: a failure is real (an earlier note said otherwise). The template journeys run here in full mode after `npx vite build`.

No files only this session changes; nothing of code is unpublished.
