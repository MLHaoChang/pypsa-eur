# An island study that skipped its checks reads as a pass

Status: ready-for-agent
Severity: major
Area: microgrid (e2e walkthrough 2026-12-22)

`services/adequacy/grid_readiness.py:2446`, `services/campus_island_report.py:142`, `frontend/src/pages/hubDesign/ControlChapter.tsx:109`. With every size fixed the island rows are skipped, status stays `ok` and nobody reads `facts.skipped`. `repro/island/test_6_survival.py`: readiness `pass`, survival check of the same plan `infeasible`; Guided says 'EUR 0, no island limit was reached'. ~15 lines.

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

GK A (70), 2026-12-22, plan 2b:

False passes 2b (the island study says whether it still describes the network), plan GO with conditions F1-F9. Record this verbatim under ## Comments in the issue file before review. I read run_island_study and the freshness helpers on master, not every reader. My successor GK A (71) reviews the PR.

Question A: yes, a study without a record reads "unknown, run it again" once. Question B: yes, a solve that changes only results leaves the study current, but only under F2.

F1 (like with like). First run the check you named: digest the saved file loaded on its own against the open project with nothing edited. Include a network that holds an input series equal to its default in every hour (marginal_cost 0, p_max_pu 1, q_set 0): PyPSA drops it on save, and the digests then differ (DC issue 85). A file digest is compared only with a file digest, and an open-project digest only with an open-project one. Never read "edited" because the two kinds differ.
F2 (results the study reads). List every solver output that island_study or its rows read from the loaded network, p_nom_opt included, with file:line in the PR body. If there is one, a re-solve can change the verdict, so it goes into the record and into the comparison. If there is none, a test pins that.
F3 (one read). The digest is of the network object that is solved, the sidecar hash is of the bytes that are parsed, and f_hz is the value used. If the file changes while the study solves, the stored study must not read current.
F4 (reason text). "edited" is said only for a definite difference. Unknown names its own reason: no record, unreadable, unknown recipe version, or write in flight. A solver-settings change also moves the input fingerprint although the study ignores those settings; reading out of date there is accepted, but the text must then not say the network was edited.
F5 (Guided source). Stale report -> edited; unknown report -> unknown; never current unless both the served run id and the report say so. Also record the digest of the study's solved file, and compare it with that file.
F6 (no lock, no slow poll). GET /island and the scorecard never take the mutation lock and never load network.nc on each poll. Cache the file digest by the file's identity, and hash nothing when there is no stored study.
F7 (every reader). List all readers of island_study.json by grep, the assistant's tools and the harness adapters included. Each goes through the one function or is named with why not.
F8 (own project). The function judges the project it is given, through that project's own context, never the active one. Test it with another project open.
F9 (both ways). An old pass and an old fail both become unknown when edited, and the note keeps the last result. Edit then undo reads current. Save and reopen without an edit reads current, also for the F1 network if you can; if you can't, it reads unknown, never edited.

Reuse `_stamp_is_readable`, the version rule and `settled_input_fingerprint`; add no second recipe. Look at `_stale` in campus_electrical_service.py first, since it already judges campus runs against the network the campus reads. After my successor's OK: second pass and UX. No security review unless you add a route.
