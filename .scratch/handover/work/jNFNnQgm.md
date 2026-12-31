# jNFNnQgm: builder of the integrated design, P0

Session `session_01G7qCuk7z95TmMCjNFNnQgm`. State: 31 December 2026, 10:45Z. **It ends after this note.** The merges below and the branch heads were checked on GitHub today.

## Done, all on master

P0 of the integrated design (#3098, #3464, #3298, #3351 and the smaller ones between them), issue 48 (#3541), its follow-ups #3574 (hours of board faults) and #3576 (words), and issue 40 (#3577, a test: contracts, tariffs and price series cost the same in the design run as in the project's own optimisation; no template failed).

## Open

### #3157: the reliability results say that no load flow is run for the outages

- Branch `claude/reliability-network-wording`, head `e33da1f04ba8689090c56d171e0461fabbe24e2b`. OKs on that head: UX, GK A2. The second pass gave its OK on `2d0422fcf872391dc0d2c2e64c5424589cbefcf0`, not on this head.
- **GitHub says it can't be merged.** It waited for #3277, which is on master since 30 December. The merge lead has not named a place for it since.
- My old local merge is saved as `claude/reliability-network-wording-wip` @378ff559a15eda81b3b7a1c86bfb051e6869b0a5 (the head plus batch 67, `75ba28f3`, which is on master). **Not tested, no figures from it.** It still conflicts with today's master in 23 files, so a fresh merge from `e33da1f0` may be less work; use it only to look up how a place was joined.
- Next: when the merge lead names it, merge master once by hand, run its tests, push, and ask UX, GK A2 and the second pass for renewals; GK A2 wants to see the hand-merged places (`coupling_loop_runner.py`, `link_supply.py`, `mc.py`, `api/simulation.ts`).
- Later remark of GK A2: the sentence for running without the grid could say "keep the critical load supplied", because the rows count the critical load only.
- Not known: which sentences are still missing on result pages that came to master after 22 December. Search for the results that name no load flow before you merge.

### Issue 47, PR 1 (a failed grid check goes back into the search)

- Not started, no branch. PR 0 (#3561, room on the grid import) is on master. It waits for issue 49 = #3635 (@9011d06ba29af61bd8f8583eb5f6de62b5e34121, open, first in batch 89).
- Contract: `.scratch/integrated-design/issues/47-failed-grid-check-back-into-the-search.md` on `claude/reliability-network-spec` (@9ea8b8bcf0).
- What I know of the code and its traps: `.scratch/integrated-design/47-handoff.md` on `claude/integrated-design-47-notes` @361e30f30a9472ed46c68d387b7b3c458d089505 (written for PR 0; places and traps hold for PR 1).
- Order of the reviews: plan to GK GridSpine first. Then GK A2 (search and reliability), GK app if the stored record changes, UX for new sentences, second pass, Security.

### Issue 37 (a switchboard in two sections)

Taken over by #3547. My plan and its reviews are on `claude/board-two-sections` @53ca8a91990df249c809e45f71776b61f657f48a, `.scratch/integrated-design/issue-37-plan.md`; `board_split.py` with its tests is there too. Step 6 (what the loss of a section does without the grid) is not built.

## Small things nobody has taken

- `services/integrated_design/normal_operation.py` (two places): the campus frequency (`campus_f_hz`) is read from its file for each dispatch; read it once in `engine.read_site`.
- `services/integrated_design/known_effects.py`, `of`: ask the stop event inside, so a stop is quick there too.
- Island engine: plainer words for its technical refusal reasons.
- Finance: the price year of the units on offer is not turned into the project's `money_year`.
- UX: hour counts with a comma ("12 of 8,760 hours do not pass"); "The checks that pass also pass with another power factor of the loads, judged in chosen hours only."
- GridSpine: no load flow is run for the rest of the site when a part without load is cut off (an issue of its own under `gridspine/`).
- #3468's `cut_origin.py` and #3541 touch the same question, who says why a plan was cut. Both are on master; GK GridSpine may want to look once.
- A project where nothing has a cost can't be optimised: PyPSA refuses the empty objective, and the app reports an internal error. Seen on the hybrid plant with all its prices taken out; the project's own optimisation and the design run behave alike.

## Measured (HiGHS 1.16.1, sizes fixed, no upgrades, EUR a year, with the project's own terms / without them)

data centre 46,190,439 / 36,554,439; hydrogen hub 9,225,897 / 7,387,349; hybrid plant with 2 MW of own load −12,661,947 / 0; microgrid 3,851,075 / 3,851,075. From `pypsa-gui/backend`: `pytest tests/test_integrated_design_contract_costs.py`.

## Unpublished

Nothing worth keeping. Local only: early drafts of the design engine (`claude/integrated-design-engine`), replaced by what is on master, and a merge of master into the board branch.

## Files only I should change

None.
