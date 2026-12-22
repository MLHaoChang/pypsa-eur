<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Hand-off: planning lead, integrated design, 22 December 2026 (fourth; the third planning lead's)

Branch `claude/reliability-network-spec`. No product code, no PR. A rebase is blocked in this repo: merge.

## Files

| File | What |
|---|---|
| `spec.md`, `issues/01` to `22` | the spec with worked examples and simplifications; one issue per package |
| `packages.md` | the split, for every site type, with order and owner decisions |
| `state.md` | what exists; wrong figures found |
| `generic.md` | GENERIC-1: inventory, site facts, G0 to G7 |
| `p0-contracts-review.md` | second round at the end is current: R1 to R12, C16 withdrawn |
| `p11-review.md` | plan for the other site types accepted, five changes |
| `branch-outages.md` | method for P4, I1 to I13, a full year counted and timed |
| `cost-path.md` | sourced cost per purchase year, for P5 |
| `../reliability-network/issues/02`, `03` | P3 and P3b, conditions final |

## Arrived after the hand-off, already in the files

GK GridSpine (7) on issues 07, 09 and 23 to 26 (new: 27, 28); finance gatekeeper on 06; UX (64) on the page (13, `p0-contracts-review.md`); LATE-DELIVERY-1 (spec, 16, R13). Where a point below differs, these hold. **Still to do:** the worked examples again once the owner has chosen the transformer's failure data (`state.md`); the second pass's T1 to T8 into 16 and `packages.md`; the G successor needs GK GridSpine's class rule (issue 26). GK A2 (8) has not read the spec; (9) reviews it.

## Next

1. **Not delivered, these sessions were closed.** Send to their successors (ids from the coordinator):
   - **GK A2 (9):** (a) 24, N15 and N17 of `03-switching.md` carry GK A2 (8)'s three additions. (b) Q1 to Q9 on P11 are in `issues/16`. (c) C16 is withdrawn, the coordinator agrees. (d) Review asked of `spec.md` ("The rules", "Simplifications"), issues 04, 05, 07, 08, 15 and `branch-outages.md`, "A full year". Did GK A2 (8) see this? It was sent, no answer came. Three questions: are equal units on one bus exactly one kind, with common causes and maintenance too? How large a margin before a set that misses without load flow is dropped, with batteries? More draws near the goal for P0, under D3? (e) GK A2 gave P0's records @7a8949e3 a NOT YET with 15 asks; it decides on what a figure means. Ask when the fields are fixed.
   - **Generic engine (G):** field `physical_connection` on the link, no list in `site_facts.py`; grid-code class per connection and per unit with source, defaults in `generic.md`; the hybrid plant's default goal stays empty until the owner answers.
   - **Pages:** hydrogen figures from the current `spec.md`; the hub is the case for "no upgrade needed". The page shows "Reliability goal reached" beside "Not validated". Take issues 12 and 13 to UX (64), who was asked whether its GO still holds.
2. **Tell the coordinator when P0's fields are fixed:** it then opens the microgrid slice (issue 17).
3. **Reviews out, no answer yet:** GK GridSpine (7) on `spec.md` "Compliance", issues 07 and 09, and whether the concentrator's 30 % dip at a mill start is true; second pass on `spec.md`; finance gatekeeper on issue 06 (four questions); UX (64).
4. **Asked of the coordinator:** the second pass's eight asks on the P11 plan (two are in issue 16); a builder for issues 23 to 26.
5. **With the owner:** projects without island data (before P4; recommended: as today with a sentence, never "validated"); default of the hybrid plant (recommended: 97 %, assumed).
6. E7's findings into `state.md` (asked twice, no answer).
7. Not run again: ammonia's 97.0 % and staged hydrogen's 99.4 %, both too low by the prototype's faults.

## Packages: ready or waiting

- **In work:** P0, P12, switch data, pages, G, island loop fix, sourced failure data.
- **Ready:** issues 23 to 26, one builder.
- **Not ready:** P1, P5, P7 (P0 merged; P5 also G4), P2 (P2a, G4), P2a and P3 (E4 fixes on master), P8 (G3, #3059).

### Brief: island load flow that does not settle

- **Goal:** `gridspine/static/island_flow.py` settles on weak buses. Today the converters' Q(U) curve is applied undamped, Q jumps between two values for 60 rounds, and the state reads "the outer loops did not settle". Found by GK GridSpine (6) on the hydrogen hub: 31 of 78 grid-out states; with its trial all 31 settle and hold, at most 9 load flows each.
- **Conditions (GK GridSpine):** damp only Q, only after a sign change, so settled cases stay byte-identical. The last check uses the full residual. Tests: one such state against a solution found independently (bisection on U); one that truly has none still says so; all templates with an island file before and after. A current limit reached only by an overshoot must not stick: test it or name it.
- **Files:** `gridspine/static/island_flow.py` and its tests. **Reviewer:** GK GridSpine (6), second pass. **Depends on:** nothing; before P3.

## Decisions of the owner since the first hand-off

All of today's decisions: branch `claude/coordinator-v104-1797911074` @a7b6f4789f41474dc01e3eebe0f1d17217042ae2, `.scratch/owner-decisions-2026-12-22.md`, until #3044 merges. RESULT-PAGE-1: result page in arrangement A, the answer first.

BASELINE-1, ALL-TEMPLATES-1, GENERIC-1, SWITCHING-3: in `packages.md`. RUNTIME-24H-1, ACCURACY-FIRST-1 and the re-dispatch rule: `packages.md` and below.

- **Re-dispatch.** Shifting output between running units does not count in the base figure; it is shown separately with what it would solve.
- **ACCURACY-FIRST-1** asks for a table of every simplification: full model, reason (missing data, or measured run time above the limit), measured effect, what the user sees. AC in place of linear flow; a full year in the final run.
- **RUNTIME-24H-1:** its own job outside the app process, progress, estimate, saved steps, resume, cancel, design frozen by fingerprint. Only the full run can say "validated". Measure on the campus template and a larger model, with the number of cores.

## Open with the coordinator

- To come back to the owner: projects without island data. Third choice: those hours keep today's reading, with the sentence that they had no load flow.

## Rules agreed with others

- Causes: each hour counts once, under the outages present when the shortfall began; combinations get their own line.
- Goal reached: only when the whole range, unchecked and not-judged hours included, is within the goal. Else "not decided", or "not reached" when all of it is above.
- P6's curve replaces the old front on the page; the front stays in Expert until the curve carries CO2.
- Switch package: carries `ride_through_s`, `restart_time_h` and `takes_over_without_gap` on the campus units in its slice 2; P3b only reads them. No default stored. A battery that takes over without a gap still needs grid-forming control to bridge.
- One campus diagram for switches and outage states: the pages session plans it with the switch builder's slice 8.
- S3 under ACCURACY-FIRST-1 (GK GridSpine): repeat the linear cut at the AC solution until it stops changing, and test it against a brute-force smallest cut. S2: model the ride-through of a section left with only a battery, or show why it cannot be done.

## Ideas not tried

- The cost step as the project's own solve with unit sizes (`p_nom_mod`) and the ruled-out sets as extra rows, so tariff, CO2 and hourly matching apply.
- More draws near the goal.

## Who

Coordinator session_01G7qCume5QucSBEEycvVWxS · P0 (2) session_01G7qCumcygiepC7zhDvnaNW · switches (2) session_01G7qCun18h4Cm3oHGN9P9ER · pages (2) session_01G7qCunEAGPzG36azKgutp7 · generic engine session_01G7qCunkMUNMvovjRWvqegJ · island load flow session_01G7qCuo9BQXhDGDZXzTibC8 · failure data session_01G7qCunWEucwtLnig6wjHCt · P12 session_01G7qCunn5uQGcDeZPCsFpT9 · GK A2 (8) session_01G7qCumaEVRe3V5FvdKS6A8 · GK GridSpine (7) session_01G7qCujsBuAUcS1gJ1jsaHZ · second pass (10) session_01G7qCuiRzZPSpyjL1PBgpeB · finance gatekeeper session_01G7qCumeumG2TbzH3JffaWp · chain check E7 session_01G7qCuneF7RWm1CUqECKJgL · microgrid fixes session_01G7qCunoPXQjJUC2SuyW7QU · UX (64) session_01G7qCuiSTqehPvM8WzCxDBb · GK app (7) session_01G7qCuje3dK4SLk9ZUMaGsH · stopped solves and search loops session_01G7qCuikscJViTkDhvwnP2M (owns `coupling.py`).
