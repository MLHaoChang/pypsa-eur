<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Hand-off: planning lead, integrated design, 22 December 2026 (the fifth's, kept up to date by the sixth)

Branch `claude/reliability-network-spec`. No product code, no PR. A rebase is blocked in this repo: merge.

## Files

| File | What |
|---|---|
| `spec.md`, `issues/01` to `31` | the spec with worked examples and simplifications; one issue per package |
| `packages.md` | the split, for every site type, with order and owner decisions |
| `state.md` | what exists; wrong figures found |
| `generic.md` | GENERIC-1: inventory, site facts, G0 to G7 |
| `p0-contracts-review.md` | second round at the end is current: R1 to R12, C16 withdrawn |
| `p11-review.md` | plan for the other site types accepted, five changes |
| `branch-outages.md` | method for P4, I1 to I13, a full year counted and timed |
| `cost-path.md` | sourced cost per purchase year, for P5 |
| `../reliability-network/issues/02`, `03` | P3 and P3b, conditions final |

## Done by the fourth lead

- In the files: ISLAND-DATA-2, HYBRID-GOAL-1, MONEY-YEAR-2 and -3, OUTAGE-DATA-2 and -3, the store sentence beside the 30 days, T1 to T8 in issue 16.
- The worked examples again with the new failure data, on P0's simulation (`repro/example_sets_exact.py`). "20 times the draws" is withdrawn: 100,000 draws decide every set of the data centre.
- New issues: 29 (money year), 30 (missing failure data).
- Switchgear faults in the data centre's example, simulated (`repro/example_switchgear.py`): two shared ones turn the cheapest set from one generator to two.

## Done by the fifth lead

- BATTERY-RELIEF-2 in issue 31, 07 and the spec, with a count of the templates: no shipped figure moves, the worked examples' choice stays (`repro/battery_held_templates.py`, `repro/example_battery_held.py`).
- P0's records, PR #3098 @fc8bf6b284ab: reviewed, they fit the spec (`p0-contracts-review.md`, end).
- Conditions in issues 01 (page), 04 and 07 (counting outages), 24 (6 to 10); order of 23 to 26. Second pass (14) read all edits up to 262cb77d85: no objection, not an OK on a head.
- REAL-RATE-1 in issues 06 and 15. The second pass's two notes on switchgear in the spec and issue 07.

## Next

1. **"Validated" is decided (VALIDATED-1, option 1):** in the Verdict section of `spec.md`, issues 10, 13, 14, 30 and 32. The records get it in #3098. **"Fields fixed"** comes from GK A2 (15) after the next head; four small asks, none adds a field: issuecomment-7954778136.
1a. **Fuel store of the microgrid:** settled, drawn in issue 17 (spec, Microgrid example).
1b. **Outages running at a week's start are no events:** in issues 01 and 04; P0 told.
1c. **Can start without waiting:** 31, 28, the transformers of 27, the table of 30, the island load flow fix, the notes of `../reliability-network/issues/01` (begun on `claude/reliability-network-wording`), and from 06 the sources only: prices per purchase year and transformers above 40 MVA.
2. **When P0's fields are fixed:** tell the coordinator, the microgrid slice (17) opens.
3. **Issue 07's plan** goes to GK A2 (12), GK GridSpine (9) and second pass (14) before any code.
4. **After the grid connection's source (OUTAGE-DATA-3) merges:** run `repro/example_sets_exact.py` and `repro/example_switchgear.py` again (arguments in the spec's tables and the files' heads); every data-centre figure changes. The price of transformers above 40 MVA is still missing (issue 06).
5. **Money year (29):** its builder may report a changed scope from the finance gatekeeper or the owner; change the issue.
6. Not run again: ammonia's 97.0 % and staged hydrogen's 99.4 %, both too low by the prototype's faults; site types (2) does it, not urgent.
8. **Issue 31:** ready, own PR before P0's PR 2. The owner sees the builder's list before the merge.
9. **After REAL-RATE-1** (session_01G7qCumEwsdzNh8QZrFyFjR): run the hydrogen example again, and every staged baseline.
10. **GK A2 (12) follows (10) and (11):** it gives "fields fixed" and reviews issue 31's plan.
7. E7's findings into `state.md` (asked twice, no answer).

## Packages: ready or waiting

- **In work:** P0, P12, switch data, pages, G, island loop fix, sourced failure data, grid checks (24, 23, 26, 25, 28, then 27).
- **29 has its builder,** session_01G7qCunbuj3aoHfcwA1fjEf.
- **Ready next:** 31, builder waits for a place; 30 once OUTAGE-DATA-3 is in review. It does not need P0.
- **Not ready:** P1, P5, P7 (P0 merged; P5 also G4), P2 (P2a, G4), P2a and P3 (E4 fixes on master), P8 (G3, #3059), T1 (P0's fields, 09, island loop).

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

## Rules agreed with others

- Causes: each hour counts once, under the outages present when the shortfall began; combinations get their own line.
- Goal reached: only when the whole range, unchecked and not-judged hours included, is within the goal. Else "not decided", or "not reached" when all of it is above.
- P6's curve replaces the old front on the page; the front stays in Expert until the curve carries CO2.
- Switch package: carries `ride_through_s`, `restart_time_h` and `takes_over_without_gap` on the campus units in its slice 2; P3b only reads them. No default stored. A battery that takes over without a gap still needs grid-forming control to bridge.
- One campus diagram for switches and outage states: the pages session plans it with the switch builder's slice 8.
- S3 under ACCURACY-FIRST-1 (GK GridSpine): repeat the linear cut at the AC solution until it stops changing, and test it against a brute-force smallest cut. S2: model the ride-through of a section left with only a battery, or show why it cannot be done.

## Ideas not tried

- The cost step as the project's own solve with unit sizes (`p_nom_mod`) and the ruled-out sets as extra rows, so tariff, CO2 and hourly matching apply.

## Who

**New ids, 22 December 14:35Z, they hold over the list below:** GK A2 (14) session_01G7qCukHXsgV2UEkGxhWdJd · GK app (9) session_01G7qCunYJvhGRMABTaQyFGh · UX (67) session_01G7qCujmycTjSmrzEcewJDk · P0 (6) session_01G7qCuk7z95TmMCjNFNnQgm · failure data (5) session_01G7qCujivZVhezLxTxntsGc · interest rate (4) session_01G7qCumJauB8SHUCiqkYBko · money year (5) session_01G7qCuj7yNRsgpdjcyBPvaQ · issue 24 session_01G7qCum1zGFAQA3HZmjbogh · stopped solves (6) session_01G7qCumALoLRn49Kis2Nu95 · generic engine (3) session_01G7qCujKhJyNruVNoRFeUQT · issues 28, then 27 session_01G7qCuk3U2uW1Dzu6ubSdNa · issue 32 session_01G7qCukHGVUFSaoJMnTKovM. From 13:20Z: GK GridSpine (12) session_01G7qCujzn3gxLA6b6KvCYQb · second pass, engine and grid (18) session_01G7qCuo2Nt1LAKgWndJ6jns · pages (5) session_01G7qCunx2hNyejGpc4bR1LY · switches (4) session_01G7qCuj5yK3djonk4wvwsQR · issues 23, then 25 session_01G7qCuk8dbJsgmCxNDNx1Uh · issue 26 session_01G7qCuj1UCV7NZLFLZLfH88 · issues 24, 28, 27 session_01G7qCujfujxKpm3zCBww1Jf · island load flow session_01G7qCuo9BQXhDGDZXzTibC8 · notes "no load flow" session_01G7qCumEWL6uxoewXbGNF6E · REAL-RATE session_01G7qCumEwsdzNh8QZrFyFjR · money year session_01G7qCumUGZ4zL6LJjeS2T5S.

Coordinator session_01G7qCume5QucSBEEycvVWxS · switches (2) session_01G7qCun18h4Cm3oHGN9P9ER, closed → switches (3) session_01G7qCuk3E9iPVGXdVfbuZbH, waits for a place · failure data (3) session_01G7qCujyvTzrBVgPRLwdq9q, waits for a place, goes on with issue 30 · E4 (5) session_01G7qCukpB6eZD4YcgFCnWjQ, waits for a place · GK A2 (12) session_01G7qCunKsZWuLXi6atkwAr8, (9)'s and (10)'s GOs stand; says "fields fixed" when P0's records are cleared; reviews the battery plan · battery builder (31) session_01G7qCujZiBEkeCEKka7LKRG, waits for a place · GK A (74) session_01G7qCunXEBnmJim1LoLxGZJ · microgrid fixes (6) session_01G7qCunPnDQpzz5WPR1uTxZ · Merge lead (6) session_01G7qCukWLJoRyh4nHLDzqTs · GK GridSpine (9), all earlier rulings stand, session_01G7qCunJt3QEuSrQaq8jNCQ · GK app (7) session_01G7qCuje3dK4SLk9ZUMaGsH · UX (66) session_01G7qCuo5vSsVxFTLKPHe9qg · waiting for a place: GK finance (3) session_01G7qCukRYaBRnYDkBFeoGDB, G (2) session_01G7qCukZvbi1GEBToTrZwqP, pages (3) session_01G7qCummaMzAN5zQySVABqi, site types (2) session_01G7qCunxJZJYxbiaP73Lr7G · P0, new builder, PR 1a (records), session_01G7qCuiwEwoPLv4B5QqkfBN (before: session_01G7qCuj4osDetebXrtvSww4) · second pass (14) session_01G7qCukauPd98ULVQMoALzN · grid checks (24, 23, 26, 25, 28) session_01G7qCuo3c4AFTioYB5sYj1n, handed off → grid checks (2) session_01G7qCuimvcskwuvGCpGQECt (24) · grid checks, 23, 26, 25 first part: session_01G7qCukiEg33y76CAWoBQri; who takes 28 and 27 is open · sizing loop (5) session_01G7qCujaFAzj4uRVz9Sf9L4.
