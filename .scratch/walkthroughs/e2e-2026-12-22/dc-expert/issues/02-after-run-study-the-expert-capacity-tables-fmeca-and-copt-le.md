# After Run study the Expert capacity tables, FMECA and COPT leave out what the study built

Status: FMECA, COPT and Monte Carlo fixed (PR 1); the capacity tables are open (PR 2, see `pr1-handoff.md`); partly done (#3085), checked 2026-12-30; left: After Run study, the Expert capacity tables still show nothing built although the headline figures include new equipment (risk tables are fixed).
Severity: major
Area: data-centre template, Expert mode (e2e-2026-12-22)
Evidence: walk (seen in the app and checked against the API)

## What happened

Capacity expansion > Build says '0 assets expanded' and 'No capacity-expansion costs' under KPIs of 2.21 M EUR new investment; Summary and Guided say 36.67 MW of new genset. Staged is the same (11.3 M EUR, 0 assets). The FMECA tab and `fmeca.xlsx` have no `genset_new` row, while the results workbook, made from the same run, has one and gives the gensets cut-set order 3 instead of 2.

## Cause and suggested fix

The KPIs read the study's own solve; these readers use the project network, where `p_nom_opt` is 0 (`GET /api/network/generators`: genset_new p_nom_opt 0). COPT lists 5 units, so it probably has the same gap (not traced). Read the sized units from the served solve. Size not estimated; engine review likely.

## Comments

- 2026-12-22 (builder): reproduced. The capacity tables, FMECA and COPT read the live network, where every size is 0 after a study; the KPIs read the study's solve. COPT confirmed: it leaves genset_new out too.
- 2026-12-22 (GK A plan verdict, verbatim):

  > GK A (66), dc-expert 02/07/08 plan: GO for PR 1 on the engine and adequacy side (fallback, FMECA, COPT, workbook FMEA) with V1–V7. The new /results/capacity route and the three frontend pages are GK B's, so send them the same plan. PR 2 (07) waits for the coordinator's answer and gets its own plan check. Record this GO verbatim under ## Comments in the issue files (GK A (43)).
  >
  > Q1: yes, with V1. Q2: yes, use the study's cfg, under V2. Q3: a follow-up is fine, under V5.
  >
  > V1 (Q1, the named reason): the row names each unit left out, with the size the out-of-date study gave it (genset_new 36.67 MW). It shows wherever the COPT, FMECA or workbook headline shows, not only in a footnote list. Every consumer surfaces the same reason, from one helper, and none falls back silently (GK A (60) 5). Check owner decision PG13-STALE-1 (typed stale reason for out-of-date runs) and reuse its reason type if it fits.
  > V2 (Q2, one pair): the network and the cfg come from the same fallback() answer, never the study's network with the live cfg or the reverse. Test it with a live cfg that differs (ens_cap_permyriad) and assert the study path uses the study's value.
  > V3 (freshness bracket, GK A (58) 2, (59) 3): after the read, re-resolve and compare the held state's identity and revision, plus every _state input the payload reads (eh_study, the report, fmea_sweep). On a change, take the live path or refuse by name, never a mixed answer. Test it by swapping the held state between the read and the check through the real route (GK A (61) 1).
  > V4 (08, completeness): when fallback() answers but eh_study, the report or fmea_sweep is missing, refuse by name or disclose it. Never let study_fmea_args return {} and silently compute a fresh class A COPT. Test it with each one missing. Also add a test that the workbook FMEA rows equal /fmea_modes row for row, including class B.
  > V5 (Q3 and coverage): list every reader of get_network() under results and adequacy in the PR body, classified as moved to fallback in this PR, follow-up (POST /mc, ELCC candidates) or not run-derived, with file:line. File the follow-up as one issue citing this PR.
  > V6 (d): a common-cause or maintenance group naming a unit the study network lacks gets a named 422 that names the group and the unit (GK A (62) 2: check the text that reaches the user). Test it.
  > V7: a live LOPF still wins and stays byte-identical to master on a run without a study. Tests red first, as you listed. mutants.py on the touched engine functions, survivors argued (GK A (63) 1). One release-note fragment. SAGC-1.
- 2026-12-22 (GK B app-half verdict, session_01G7qCuj58xxitCv2Lmqf1Hd, the conditions verbatim): GO with conditions, findings 02 and 08. Build the route; do not add the rows to the displayed `capex` view.

  > A1 One run per answer. The handler calls `_results_run()` once. Rows, `vintage_results` and `asset_costs` all come from that run's `network` and `cfg`, never from `PyPSAService.get_network()` or `_state["solver_config"]`. This includes the voltage fields `/network/transformers` adds. Test with a study config whose discount rate differs from the live one: the costs must follow the study's. Reuse `_serialize_component`, `_enrich_transformer_voltage` and `periodized_capital_costs`.
  >
  > A2 KPIs and rows never come from different solves. They are two requests, so one can change or fail without the other.
  >  - Put `source` ("live" | "study" | "snapshot") in the capacity body. The page compares it with the source of its displayed read (that response already carries `X-Results-Source`; no header means live). Do not change the displayed payload.
  >  - The live-row fallback on 204 applies only when the page's displayed read also has nothing. Displayed 200 with capacity 204, or differing sources, shows loading or unavailable, never live rows.
  >  - A capacity refetch that fails while old rows are cached also shows the tables as unavailable. `isError && !data` alone would leave old rows under new KPIs.
  >  - Key it under `nk(project, 'results', ...)`, so the existing `results` invalidations refresh it with the KPIs.
  >  Vitest one case for each: 200/204, differing source, failed refetch with cached rows.
  >
  > A3 No false zero. While capacity is loading, unavailable or failed, Capacity expansion shows neither "0 assets expanded" nor "No capacity-expansion costs", and no retired rows. Take `solved` for `retiredSize` from the capacity answer (200), not from the separate `simulationStatus` query. Otherwise live rows with p_nom_opt = 0 read as retirements whenever status says solved.
  >
  > A4 Costs that cannot be computed: return `asset_costs: null`, not `{}`. The page then shows "unavailable" through its existing NaN and `fmtCapexCell` path. With `{}`, `costPerUnit` falls back to the raw `capital_cost`, which prints EUR 0 for assets priced by overnight cost. Keep the logged error, and leave `/simulation/asset_costs` as it is.
  >
  > A5 Tests through the real writer. At least one route test runs a real study solve with VoLL slack and per-period bounds, so `study_solve.keep` stores the network. It asserts no `__voll_` or `parent@year` rows, correct vintage rows for a staged build, and valid JSON with an infinite p_nom_max. A hand-set `p_nom_opt` does not cover this. Also cover the out-of-date LOPF: edit a value after the solve, and the rows must show the solved inputs, with both headers.
  >
  > A6 Dispatch and Storage cycling each get a vitest where study sizes differ from live sizes, asserting the exact full-load hours, state of charge % and cycle count. For a staged asset, assert the period capacity too. Before any solve, Storage cycling must still show "no storage units", its not-run state and the reserve card.
  >
  > A7 Reader list in the PR body, the frontend version of GK A's V5. By my read, AggregatedOverview, Curtailment and CaptureTable use only names and carriers, so they can stay on the network routes; confirm that. `CanvasResultsContext` and `site3d/useSiteResults` also read live `vintage_results` and may show unsized capacity after a study. Trace both, and file a follow-up if they do. Say that Dispatch still reads buses and loads from the live network.
  >
  > A8 The "Left out" line. It is printed from the backend text, never rebuilt in the frontend. "The network has changed since" appears only when `edited_since` is True. When it is None, say it could not be checked. Test both, plus nothing left out (no line).
  >
  > A9 Two PRs (PR-SIZE-1: the work spans two reviewer areas). PR 1: your engine half with the FMECA, COPT and workbook readers and the "Left out" line. GK A reviews it; I check only its app surface (routes, panels, workbook sheet). PR 2: `/results/capacity`, the hook and the three pages. I review it. Finding 08 closes with PR 1, finding 02 with PR 2. If there is a hard dependency that prevents the split, tell me before you push.
  >
  > A10 Checks for PR 2: `test_route_chat_disposition`, `test_project_route_acl_policy`, `test_write_surface_lock_policy`, `test_golden_coverage` and the three smoke `--check`s, plus `tsc` and the results-page vitest files. Include a mutant table with one targeted test per guard: run.cfg swapped for the live config, live network used for vintages, source comparison removed, the 204 fallback made unconditional, null costs turned back into {}. Mark finding 12 fixed only for the Capacity expansion key, with a test that switches projects.
- 2026-12-22 (UX 58 plan verdict): GO. The "Left out" line sits beside the headline, muted, with the same backend text in FMECA and COPT; asset names as the user sees them; after 5 names "(N more) Show all"; "Run the study again" is plain text unless a real link (then ">" and withReturn). Build's count line uses whole words and agrees with the KPI tiles. A Guided screen that shows these figures shows the line too (Guided does show the FMECA sentences, `FmecaSection.tsx`). Shots, .small, light and dark: Build after a study with no LOPF, FMECA and COPT with the built units, the line after an edit (one unit and several).
- 2026-12-22 (GK A answers on V6 and V1, verbatim):

  > Q1: (a), keep the common-cause refusal as it is. It is true and names the group and the unit.
  > Q2: (a), fix it in this PR. The current text says a unit is gone when it is in the network, so it is a defect (GK A (60) 5, (62) 2). One addition: a unit that is not credited gets its own error_kind, not mw_component_not_in_diagram, because that kind's name makes the same false claim and the frontend may map it to "removed" text. Add it in this PR's own pypsa-gui/tool-error-kinds.d/<name>.json fragment, not the base file. Then run test_tool_error_kind_manifest.py and ChatPanel.manifest.test.tsx at the trial merge. Take the reason words from the same helper the group refusal and the FMECA "not credited" list use, never a copy. Tests, red first, through the real PUT: the not-credited unit gets the new kind and text, and a deleted unit keeps today's kind and text byte for byte.
  > V1: yes, show the "Left out" line in the Monte Carlo panel's COPT comparison too, from the same helper as the chips.
- 2026-12-22 (UX 58 answer on the line, verbatim):

  > 1. Build (a). The backend sends two finished sentences, and a "Show all" button swaps in the full one and goes away. The count is already in the sentence, so the button doesn't repeat it, and that replaces my "(N more) Show all" ask. The Excel files carry the full sentence. No button at 5 units or fewer, and no line when nothing is left out.
  > 2. Once per screen. Show the line beside the first figure it qualifies on a page, and not again lower on the same page (one notice per screen, as in #1761). On the FMEA tab with live rows, keep the line under the intro and drop the FMECA section's copy on that tab. Where the FMECA section stands on its own, it keeps its line. On Adequacy, if the COPT chips and the Monte Carlo engine comparison are on one screen, show it once under the chips. If the Monte Carlo panel opens on its own view, it keeps its own line.
  > 3. Names: use the label form ("Genset new") from the backend, the same helper as the FMECA table's label, so the line agrees with the table beside it. Raw network names are keys to the reader (UX-RULES-1122). The FMEA tab rows that already show raw names predate this PR; I'll send that to the coordinator as a follow-up, so don't change them here.
  > 4. The second FMEA line is fine as drafted, provided a fresh study run does store the link outages (bl). It's muted, under the intro, and shows only when the failure modes are missing.
  > 5. "Run the study again" as plain text is fine. The shots in my verdict still apply, plus the 7-unit state before and after Show all.
- 2026-12-22 (GK A (68), session_01G7qCujgWwziEJA7eXPLJ1h; plan check on Monte Carlo against COPT, verbatim):

  > Plan check on MC versus COPT for claude/expert-readers-served-solve: **(a), GO with M1-M6.** V5 accepted MC as a follow-up on the basis that both engines left the unit out; this PR makes them differ, so (b) would ship two numbers for two fleets side by side. The rest of issue 32 can stay a follow-up. Record this verbatim under ## Comments in issue 02 (GK A (43)).
  >
  > - **M1 (one solve for the whole snapshot):** everything `start_mc` takes from the network or the solve comes from the one pair: `loop_scope`, `fleet_side`, `assemble_fleet` with the pair's cfg, `horizon_years`, `_installed`, `has_process`, the activity block, `_common_cause`, `_maintenance`, `portfolio_population` and `network_fingerprint`. `last_reserve_margin` must belong to the same solve as the pair; if the live state's payload is another solve's, use none and say why in the portfolio block. The site-location gate and the RAM and sidecar files are the project's own and stay as they are.
  > - **M2 (no second read, no partial effects):** all of it runs inside one `read_pair` callback under the existing lock hold. `read_pair` can call that callback twice, so it only reads and returns: no record is published and no worker started inside it. An HTTPException raised in the callback (404, 422) reaches the user unchanged. Check there is no deadlock or lock-order change when `read_pair` runs under the mutation lock.
  > - **M3 (staleness):** the record carries `solve_source` in the form the sweep uses. `edited_since` must read the MC record stale when the study is run again or replaced, not only on an edit. Reuse the sweep's rule (`sweep_of_another_solve`), generalised; don't add a second one.
  > - **M4 (the sentence):** one backend helper, the same one for sweep and MC, serves it in `GET /results/mc`. Every consumer that shows MC next to COPT shows it: McPanel's comparison, the report, the workbook and the chat evidence reader. List them in the PR body by file:line. When the sources differ, the comparison says so and gives no agreement or difference verdict. A record saved before `solve_source` existed reads as not known, never as a match.
  > - **M5 (candidates):** `get_mc_elcc_candidates` uses the same pair and builds its list from the same snapshot function as the run. Test that each candidate offered is accepted by the run, and that the built unit is listed at its study size.
  > - **M6 (tests):** your list, red first, plus: the user's own dispatch solve present, where MC is byte-identical to master; a study replaced between the start and the read; and an equality test that MC's fleet equals COPT's fleet (names, MW, q) after a study. Run mutants.py on the changed lines.
  >
  > The PR still needs GK B for McPanel and a second pass. If this takes it well past 1,500 lines of code and tests, tell me and the coordinator before splitting. If you do split, the MC part must merge first or together with the rest.
