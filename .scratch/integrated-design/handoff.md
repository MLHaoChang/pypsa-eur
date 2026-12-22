<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Hand-off: planning lead, integrated design, 22 December 2026 (second)

Branch `claude/reliability-network-spec`. No product code, no PR. A rebase is blocked in this repo: merge.

## Files

| File | What |
|---|---|
| `packages.md` | the split, for every site type, with order |
| `state.md` | what exists; grid checks per template; wrong figures found |
| `generic.md` | GENERIC-1: inventory and G0 to G7 |
| `p0-contracts-review.md` | C1 to C15, P0's two questions answered |
| `branch-outages.md` | method for S4, check, measurements, GK A2's I1 to I13 |
| `cost-path.md` | sourced cost per purchase year, for P5 |
| `../reliability-network/issues/02`, `03` | conditions 1 to 26, N15 to N17 |
| `../reliability-network/spec.md`, `handoff.md` | network plan, N1 to N14, P1 to P5. Sections 1 and 6 of the spec are out of date |

## Next, in this order

1. **P0's next `contracts.py`** against C1 to C15; then GO, and GK A2 and GK app for P0's plan.
2. **03-switching is agreed in full.** Send GK GridSpine (6) and GK A2 (8) (successor of 7, ask the coordinator) the commit for the wording check. A test interval and a chance per demand both entered: refused by name.
3. **Answer the second pass** (session_01G7qCuiRzZPSpyjL1PBgpeB) with the commit. P1: island load flow measured. P2: partly, see below. P3: solved by `branch-outages.md`. P4: open, each class (busbar, breaker that fails to open, planned branch outage) needs a state or a name. P5: decision 4 and I11.
4. **Measure for P2 and I6:** a full year, exact battery power, up to two of 19 branches out, cuts, one staged project, number of cores. Try reusing the matrices (5.8 against 33 ms on a test network).
5. **N1 to N14:** N10 settled for branches that cut something off, S5 only once charging hours are judged. N13 answered for six templates. The rest goes into the spec as agreed.
6. **`spec.md`** with the worked example on the data centre, the microgrid and one product site; the table of simplifications; one issue per package, each with the template table.
7. **`state.md`:** E7's findings (asked twice, no answer), hybrid plant draft "not solved", ammonia, concentrator, the two staged runs.

## Packages: ready or waiting

- **Open:** P0, P12, switch data, pages, G (session_01G7qCunkMUNMvovjRWvqegJ, G2 first), all other site types.
- **Ready to open:** the island loop fix, brief below.
- **Not ready:** P1, P5, P7 (P0 merged; P5 also G4), P2 (P2a, G4), P8 (G3, #3059).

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

- The failure data of the data centre's transformer (options sent with this hand-off).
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

Coordinator session_01G7qCume5QucSBEEycvVWxS · GK A2 (7) session_01G7qCum1SXEXYRsTHvfB9zh, (8) takes over · GK GridSpine (6) session_01G7qCukY5EVXkpzcAEs9jpE · second pass session_01G7qCuiRzZPSpyjL1PBgpeB · UX (63) session_01G7qCunPtuR2hUjVecTMxPV · finance gatekeeper session_01G7qCumeumG2TbzH3JffaWp · GK app (6) session_01G7qCuo8YDVXQXkLGbDpgMm · chain check E7 session_01G7qCuneF7RWm1CUqECKJgL · pages session_01G7qCunEAGPzG36azKgutp7 · P12 session_01G7qCunn5uQGcDeZPCsFpT9 · microgrid fixes session_01G7qCunoPXQjJUC2SuyW7QU · P0 and switch data: successors not known yet, ask the coordinator.
