# H2 and ammonia walk 18: island ride through false pass

Status: needs-triage; partly done (#3078), checked 2026-12-30; left: An island study made before a network edit still reads as a pass (with a note to re-run), and a reactive-power shortfall with a zero-sized unit reads 'unknown'.
Severity: major
Evidence: reproduced in-process by a code-review subagent; not seen live

## What was seen

eh_h2_hub with fixed small batteries: the island rows are skipped, yet ride-through passes at zero cost. A pass also stays after the network is edited. eh_h2_hub_staged: the page says to run the island study, which then answers a raw 422 (multi-period).

## Where to look

services/adequacy/grid_readiness.py:2446; services/solver/island.py:624,701. Also grid_readiness.py:2237: a 91.7 against 96 Mvar shortfall reads unknown.

## Repro

`../repro/`: rev-grid/test_h.py, test_d.py, test_b.py

## Comments

**GK A plan ruling: GO, with these conditions (verbatim).**

M1 One rule, one function, in island.py. A variant counts as checked only when all of these hold: status ok, condition optimal, facts present, not `skipped`, `critical_loads` not empty, `missing` empty. Otherwise it is `not_checked`, with a plain reason that names the units. `not_built` (removed by the mix) is not `missing`. The producer, the reader of stored studies and `island_survival` (its own copy of the test is near line 225) all call it.
M2 A known fuel shortfall (facts.fuel.status "fail") makes the ride-through row read fail. The note names the fuel bus, the MWh needed and the MWh held, or "no tank". The costs table's reason column says the same.
M3 When the site asks for a fuel autonomy, the scorecard shows fuel as its own line, "Fuel on site": Not checked (`unknown`) with the reason when the study could not check it (gensets with no fuel tank in the model, as in the shipped DC templates) or when there is no checked study; pass or fail from facts.fuel when the study did check it; no line at all when no fuel autonomy is asked for. The ride-through row's verdict does not change because of an unchecked fuel, and its note points to the fuel line. Check every reader that lists scorecard rows by id (run_gates families, harness/grid_readiness_calculations.py, the Word report, the workbook, the frontend) and update the tests that pin the set of rows.
M4 not_checked means no objective, no cost of island capability, no cost_of_seamless and no "0 limits reached".
M5 Two more readers: stageChain.tsx (near line 218) marks the Guided Dynamics stage as done when `controlFindings` is non-null, so a study that checked nothing would still show it done; results_workbook/views_grid.py (near 379) writes the key figure "Cost of island capability" and must say "not checked", not be blank.
M6 The reason must not tell the user to do something the app does not offer. The survival check of a fixed plan runs only inside an assistant task today. File a follow-up issue: "the island study of a fixed plan runs the survival check". For the 422, keep a machine-readable kind and grep every use of the old prefix; two tests match on it.
M7 Reactive range at solved size 0 is NOT in this PR (own PR after GridSpine 01).
M8 Tests: the four cases above through the real `island_study`, plus a time-limited solve. In the PR body, a before/after table of the ride-through rows and costs for every shipped template with an island sidecar. Mutants on the M1 rule: each clause dropped must fail a named test.
M9 (2b) Fingerprint the network the study actually read: `_network(project)` can return the Guided study's own solved file, and the open project can hold unsaved edits, so the open context's fingerprint may be the wrong one. Record the site frequency as well (it comes from the campus file). Three answers: current, edited since, unknown; a missing or unreadable side is unknown. A stale fail also stops being current, and the note keeps the last result. Send the gatekeeper a short 2b plan first.
Settled: "Not checked" is verdict `unknown`, no fifth value; a stored study with no record reads unknown until it is run again.
