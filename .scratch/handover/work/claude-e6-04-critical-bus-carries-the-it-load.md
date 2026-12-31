# Hand-over: claude/e6-04-critical-bus-carries-the-it-load (PR #3186)

## Goal

E6-04: a data-centre project whose critical bus carries less than the IT load gets no pass on reliability or on the island checks; the result says why and where to correct it.

## Done

- The change itself was approved on 7ecf71cf by all four reviewers (gatekeeper, second pass, UX, security).
- 31 December: master 01dbd662 merged in (merge commit 471014f6), the PR's base set to master. Twelve files joined by hand, both sides kept: `adequacy/coupling.py`, `coupling_loop_runner.py`, `eh_review.py`, `grid_readiness.py`, `lole_verdict.py`, `margin_loop_runner.py`, `mc_loop_runner.py`, `range_certificate.py`, and in the frontend `api/simulation.ts`, `ResultsCard.tsx`, `EhReferenceDesignPanel.tsx`, `McPanel.tsx`.
- 31 December, later: #3600 @c1dc3027 merged in on the merge lead's word (it lands first, in batch 88). One file by hand, both sides kept: frontend `api/siteScene.ts` (the outcome of a confirmed location carries the move of the critical bus and the move of the example layout). The site-location test reads the revision now, since a template project comes with its example's place.
- New with the merge: `critical_load_gate.held_back`, used in `coupling.py` before `lole_verdict`, so that a verdict a plan brings with it (master's "drawn until decided") is withheld too. The module is on the integrated design's list of pinned code (`integrated_design/inputs.ALSO_PINNED`), so stored design results read out of date once.
- A withheld verdict reads "Reliability goal not decided: ..." (master's words) where the PR said "Not confident: ...".
- Tests that master's newer rules had overtaken now follow them (fuel rule of the island study, outages a run can't simulate, the verdict words). No app behaviour was changed for them.

## Next step

This PR stays with builder UVN6b8zK (`session_01G7qCumW1EjKMH9VUN6b8zK`) to its end (coordinator, 31 December 13:28Z).

0. Built on GK A2's ask on 94447b33: with a critical load that is too small, the row "Fuel on site" no longer says "Reached, if the tank holds …" for an assumed tank (`grid_readiness._island_rows`, read from the study's facts through `island.assumed_tank_holds`); a tank that is too small keeps its own reason. GK A2 reads only this change.
1. Verdicts on the head with the fix for a staged plan (`McPanel.tsx` `stagedGoalText` names the held-back critical load; the one ask of the app gatekeeper and of the second pass on 94447b33): app gatekeeper, second pass (18), UX (one new sentence), Security (not answered yet on any head since the merges), engine gatekeeper GK A2 (a carry of GK OK @6dc9ceeb over the join with #3600: `grid_readiness.py` and `site_location_apply.py` were merged by git, no hand work in the backend).
2. #3600's final head a42376cb is merged in (merge lead, 31 December 13:43Z). One file by hand, both sides kept: `services/adequacy/mc_loop_runner.py` (the study's snapshot carries the note of the critical load and what the study does not count). The gate's test builds the finding with the engine's own type. Prepush fails only on ruff D213 in `.scratch/template-outage-data/measure.py`, a file of #3600.
3. `scripts/coord/premerge.sh 3186`, then "ready for batch <head>" to the merge lead.
4. The five false-pass fixes of another session join this PR's batch later (coordinator's decision).
5. UX, can wait: `eh_review.py:382` says "Certification not decided".

## Open questions

None.

## How to test

From `pypsa-gui/backend`, with the test environment's Python:

- `pytest tests/test_dc_critical_load.py tests/test_critical_load_gate.py tests/test_integrated_design_inputs.py`
- every test file that names `critical_load`, `withheld`, `lole_verdict` or `not_confident_copy` (138 files, about an hour on four cores)
- `python smoke/template_parity_fixture.py`, `pytest tests/test_investment_case_tripwires.py tests/test_template_names_in_engines.py`, `python tests/run_qa_drivers.py`

From `pypsa-gui/frontend`: `npx vitest run src/pages/results/McPanel.test.tsx src/pages/CompareView.study.test.tsx src/pages/hubDesign/headline.test.ts`.

## Half done

Nothing.
