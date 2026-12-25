# Issue 45 "Use this design": GK app's GO, 24 December, with conditions

Plan: `services/integrated_design/take.py`, GET (what would change) and POST (does it) `/integrated-design/take`; the offer is made again on the unchanged project, must equal the stored candidates, and its rows go in, one per unit.

1. main.py's undo, edit counter and clearing of results run only for /api/network paths. Do all three in the route, on the context of the PATH project, with the existing helpers (their callers take the active one today).
2. No undo step, no take: push without the 0.5 s slot; None = refuse, nothing changed. Half-way failure: restore the network, drop that step by its token.
3. Undo lives in memory (20 steps, 500 MB). Text: "undo brings it back until you close the project".
4. Old rows at 0 MW stay (the search removes them): test that they change nothing in reliability (machine count, draws, k-of-n), island rules, dispatch, campus run. Everything else equals offer()'s network field by field, series too.
5. One list of every setting by unit name: island units; finance cod_by_asset, construction_months_by_asset, degradation_by_asset, depreciation_class_by_asset; commercial asset_owners; outage, role, campus equipment. Test that fails when a model gets a new one. Each: carried over or refused, never dropped. Carried-over settings must come back with undo, else refuse in this PR.
6. State "current", fingerprint and offer equality checked under the same hold of the locks as the write (or the network fingerprint compared again inside). Measure offer() on the largest template; out of the lock above 0.2 s. Refuse: solve, queued job, running study, another's edit lock, viewer; not open = 409.
7. The list's fingerprint covers all shown and all written, prices too.
8. After undo "current" again, button again. Compare network, series, settings, template file. Take-save-reopen: note there. Take then edit a unit: no longer claimed. A copy keeps no untrue claim.
9. New name exists already: refuse. Names cleaned; list limited with "N more".
10. A sizeable row with p_nom 100 and minimum 0: the list says "from 100 MW to 0".

Tests also on a staged and a hydrogen template. May be split: backend first, button second. Finance (GK finance) not answered yet: how the investment case knows the new rows as purchases.

From #3351's builder: the offer also depends on the app's asset library and default failure data (a newer build can differ: the comparison with result.candidates catches it). `baseline.dimensioned` (BASELINE-1) can later hold sizes that are not in `candidates`: empty today; take must refuse while it is not empty, until it writes them too.

## GK finance: OK for points 1 to 5, 24 December, with conditions

Marker: neither. `services/results/baseline.py::plan_baseline`: a fixed unit is an investment when `overnight_cost` > 0; existing when it is 0, or untyped with capital_cost 0. Price decides whether, purchase year when. No new mark.
F1. Every row has a typed price (`overnight_cost`, or a battery's price parts), life, yearly fixed cost, own discount rate. Priced only by capital_cost = flagged mismatch.
F2. Owner: the case counts only units in `value_flows.asset_owners`. New rows get the source row's owner entry, and its other entries by name (start date, write-off class, fading, incentives, contracts).
F3. New rows = only what the design adds; the old row keeps its existing size.
F4. Old candidates are HELD at that size (not sizeable), else the next solve buys them again.
F5. Investment budget probably sees only sized units: check; if so compare the design's investment with the budget before the click and say when it is above.
F6. Undo takes back the entries of F2 too.
Tests: case after the click = the design's list by unit and year, to the euro; total yearly cost on Results = the design's (not the objective); 10 MW existing + 20 MW added: investment for 20; mutants: no owner entry, old candidate left free. If the case reads a new row as existing: back to GK finance first.

## For the PR that lists the pages (from #3351 @ace91cdf, real grid checks)
- "Not every grid check is decided" (verdict reason) repeats "The grid checks are not decided: …" in `missing`: drop one.
- `Check.assumed` can hold 15 names: show a count first.
- UX's two optional words of #3345: where to tick "Critical bus"; no quotes around "3 more products".

## State 24 Dec, backend done (98803a44 on claude/integrated-design-take, local)
- Undo steps end with a save, so the text says "until you save or close the project".
- The button PR must save the project right after the click (autosave, `clear_undo=false`): the island file is written at once, the network only with a save. Closed without a save, the two would not fit.
- Body of the POST is `{project, seen}`; `seen` also covers the project's folder.
- Notes the page must show: UNDO, CAMPUS, NO_BRIDGE, lost places in the 3D view.

## 24 Dec, evening
- #3384 @84b4593a: FINANCE OK, GK app's two asks done and waiting for the new look, Security open. #3351 @925b8765 is in it. #3365 stays at 12da9c12.
- #3397 @62b428d3 (branch claude/integrated-design-use): the button; reviews asked of UX, GK app, Security, second pass.
- With the next push: `_budget` in take.py names a unit without a price twice (`names = [*unpriced, *no_price]`: drop doubles).
- #3313 is merged (batch 28, master d9a21851).
- #3384 @84b4593a: GK app, FINANCE, SECURITY OK. #3397 @3f86371f: UX's four asks and finance's double name done; renewals asked.
- With the next push (Security's two suggestions, optional): a JSON file that is no valid settings or is nested very deeply is told, not a general error (`_island_settings`, `_documents`, `_in_3d`; `RecursionError`); `apply_undo` keeps the step on every kind of error.

## 25 Dec
- #3365 @12da9c12, #3384 @72b3ad5c, #3397 @3b1aa191: all approved, out of draft; the merge lead plans batch 50 (claude/batch-1222-93). It waits for #3351 @925b8765 (its builder was told what is missing).
- #3345 @a967fe99 is inside #3365.
- Next push, optional: UX's plainer sentence for settings without the grid that are not valid yet.
