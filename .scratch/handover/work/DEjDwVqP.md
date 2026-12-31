# State note: builder, task 87 (needs from arrivals, ship calls and counts)

Role: builder. Session: session_01G7qCuibU4YyiN1DEjDwVqP. Written 2026-12-31 08:15 UTC.

## Tasks and PRs

Task 87 (`.scratch/integrated-tool-2026-12-31/issues/87-needs-from-arrivals-and-calls.md`, owner decision ARRIVALS-1), two PRs:

- **#3622**, branch `claude/needs-from-counts`, head `4851ff3a9cb7b49fdf3dfc58b5126f2a9ee1b3cb`: the generic event part (`pypsa-gui/backend/services/profile_gen/load_events.py`) and the count kind `vehicles` in `load_archetypes.py`.
- **#3626**, branch `claude/needs-from-calls`, head `8c9782fe481cd7ba2338ff64b33da223f0c1ca97`: `ship_calls`, `cranes`, `reefers`. Built on #3622 (holds its commits); read it with `git diff 4851ff3a9 8c9782fe481cd7ba2338ff64b33da223f0c1ca97`. #3622 lands first, or both in one batch.

## Done

- Plan to GK A2: GO with eleven changes (06:50 UTC); all are in. Where each is met is in my review request to GK A2 and in the PR texts.
- Both slices built, tested, read once by an independent reviewer each, findings fixed (lists in the PR texts).
- Security's NOT OK on #3622 @2ce776f26 (PR comment 8247771068; a log's rows went out in full with every answer) is answered in commit 6cb581a99 (`answer_record`).
- #3622 @4851ff3a9: CI green; SECURITY OK on the PR. SP18 says it is read and right, its OK follows.
- #3626: SP18's NOT OK @39248490 (an even spread put classes with equal numbers in the same minute) is answered in 8c9782fe4.
- Review requests sent to GK A2, SP18 and Security for both PRs; the coordinator has the PR numbers.

## Unpublished

Nothing. Both branches are pushed at the heads above.

## Next step, and what I wait for

- Waiting for: #3622: GK OK, SECOND PASS OK. #3626: GK OK, SECOND PASS OK, SECURITY OK, CI.
- Mutant lists into the PR texts (`scripts/coord/mutants.py`; about 18 s a mutant, no resume). A full run on #3622's head is going in this session. Not yet run for #3626: `load_archetypes.py` against `tests/test_profile_gen_count_calls.py`.
- Then `scripts/coord/premerge.sh <pr>` and `ready for batch <full sha>` to the merge lead.

## Findings and verdicts not on GitHub

- Mutant survivors so far (partial runs: 35 of 116 and 30 of 114 on `load_events.py`, 30 of 305 on `load_archetypes.py`), both in `load_events.py`: `need > window*(1+_TOL)+_TOL` → `>=` and `total > places*n_hours*(1+_TOL)` → `>=`. Both differ only for an input exactly on the 1e-9 tolerance.
- Known and left: the ready shapes' `holidays` and `timezone` messages still echo the value in full (older code). #3622 has about 2,100 changed lines, about 1,250 of them tests (above PR-SIZE-1, not split).
- For task 47 (the page): `/load-archetypes` does not list the count kinds yet; an answer carries a long log or list of calls as its number and the first five rows, the stored record keeps all.

## Measurements and local test results

- `cd pypsa-gui/backend && /root/.venv-pypsa-gui/bin/python -m pytest -p no:warnings -q tests/test_profile_gen_load_events.py tests/test_profile_gen_count_kinds.py tests/test_profile_gen_count_calls.py tests/test_hourly_assumption_audit.py tests/test_profiles_load_routes.py tests/test_profile_gen_load_family.py tests/test_catalogue_settings.py`: all pass on 8c9782fe4.
- `scripts/coord/prepush.sh`: full run passed on d2de359dc (slice 2 before the merge of slice 1's fixes). On the two heads only ruff, the repr guard and the tests above were run again.
- 475,800 vehicle stops on 140 chargers (random window, 2024): 0.4 s. An independent reading measured 500,000 calls with berths and a 100,000-row list at under 3 s each.
- Hand cases in the tests: 20 trucks × 200 km × 1.2 kWh/km on 50 kW from 18:00 = 1,000 kW for 4 h, 800 kWh in the fifth hour, 1,000 kW as the peak inside it; one 2 MW ship, 24 h, 1 h off at each end = 44 MWh.

## Files only I should change at the moment

`pypsa-gui/backend/services/profile_gen/load_events.py`, the "Count kinds" section of `load_archetypes.py`, `tests/test_profile_gen_load_events.py`, `tests/test_profile_gen_count_kinds.py`, `tests/test_profile_gen_count_calls.py`.
