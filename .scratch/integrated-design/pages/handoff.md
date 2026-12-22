<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Hand-off: integrated design pages (P9a, P9b), 22 December 2026, second

State: **half-way through the next version. The prototype does not type-check or run at this commit.** The last version that runs is e094418a; the owner's page shows it. `design.md` and `shots/` still describe that version. No production code, no PR, no UX GO.

## What is done in `prototype/`, never opened in a browser

- `data.ts`: several goals per site (`targets`), each with its own unit, direction and "nothing can be decided without this data" (`held`). `runOf(site, version, state)` works out everything the result page needs. Its output was printed for all 9 sites and read; since then two factors, one limit and the "not decided" limit changed.
- `sites.ts`: 9 sites, the staged microgrid and staged hydrogen new. Data centre, microgrid and hydrogen (single) use the calculated figures of `spec.md`.
- `result.tsx`: written new for the points below. It has no type errors; the rest of what it does is unchecked.
- `oneline.tsx`: transfer switch, ring of three boards, boards on two rows, "gives no relief", a space of its own for each board name.

## What is left, in this order

1. **`goal.tsx`** (6 type errors): `contract` became `reference { text, set? }`, `fromStore` is gone. Draw `makeUp` (value, days, chip, its hint) under the product goals; rows with `home` read-only with a link; "Confirm all proposed values"; Save says why it is off, and "Saving makes the last result out of date" when there is a result. Missing values never block: `bad` must not look at `goal.missing`. `RunPage`: no run offered when `!covered(site, version)`, show `NOT_COVERED`. The Expert layout has the five parts already.
2. **`main.tsx`** (1 error): `go('missing')` opens the last part of the goal page; pass `goalChanged` after Save; hide states with `rule` on sites without one; the Summary tab shows `SummaryLine`; the label "every figure is invented" becomes `site.figures` for the page.
3. **`style.css`**: out of date without green, red or the accent: inside `.is-stale` the status colours become text colour, pills grey, `--color-chart-key` the grey of `--color-chart-2`.
4. **`check.mjs`**: rewrite for the new words. Keep: causes add up, none grows, no console error. New: the two marks per site and state; the staged sites in the first version show one sentence only; the headline stays when the baseline changes; in the diagram no line and no other text runs through a label (compare text boxes with points along each path), for every outage before and after.
5. **`shots.mjs`**: new state names, crops per block, 2x, then `scripts/coord/shots.sh` (at most 800 px). Delete the old shots.
6. **`design.md`**: rewrite to the new version, with the eight goal-setup points marked done or open.
7. `build.mjs`, publish `dist/*.artifact.html` to the owner's page at the same link (read it first), `prepush.sh`, push.
8. **Send UX (66)** head sha, crops, the eight points, and the full sentence under a changed baseline: "Only this table changes. The proposed design stays the same, and “before” everywhere else is still the site as first dimensioned." Then the coordinator: one or two pictures and what changed.

## What UX (66) checks

It holds only a summary, no full text of UX (64) or (65), and will not hold back points that are not in these lists. The numbers below are its own.

1. Blocks that stay on the deciding period name it. 2. The year in every title that follows the choice. 3. A "Grid checks" column per period. 4. The answer names the cost of first dimensioning; a row "Investment, together". 5. The sentence when another baseline is chosen. 6. Interruptions: number before hours. 7. Diagram as above, overload and "gives no relief" drawn. 8. Crops of at most 800 px.

Sets that break a project rule: own marker with a key; one muted line beside the answer, only when such a set is cheaper; the case where only such sets reach the goal (state `rule_only`). Text of the line: end of issue 13.

Also: the two short marks, "Not decided" when the range contains the goal or something is held back, the load flow sentence as first reason; the 22 conditions in `p0-conditions.md` on `claude/integrated-design-p0` @e8eef065. A run with anything not judged never reads plain "pass". No more digits than the source has.

**The eight goal-setup points** (as I have them, from the first hand-off): one home per value · one term "Expected shortfall, at most … h per year" · energy not supplied in % of demand · 3 h/yr named as Great Britain's standard for the national grid, no source means no proposal · chips and "Confirm all proposed values" · a disabled Save shows its reason as text · missing values never block, the result counts the assumed ones with a link · Save says that the result becomes out of date. In the data: points 1 to 4. The rest needs steps 1 and 2.

## Decided or found

- **Newest inputs:** `claude/reliability-network-spec` @feb140ca, issues 12 and 13 and `spec.md`. They win over older notes.
- **Store sentence:** what a store delivers during an outage is on time. It is a sentence beside the 30 days, no longer a choice (planning lead).
- **Data centre:** the project's rule is the field "Island limits in the optimisation" (Solver settings). It asks for 4 generators. With a second transformer they leave 0.04 (0.04 to 0.05) h/yr. I ran this with `repro/example_sets_exact.py` on `claude/integrated-design-p0` @e8eef065, 20,000 draws, one batch; `spec.md` does not have this row.
- **Full version:** 0.5 h/yr from the load flow is added on the data centre, invented, to show that it can change the answer.
- **Microgrid, two goals with different outcomes:** the hospital's hours are part of the site's, so with the same limit the site cannot reach its goal while the hospital misses. The prototype shows it with a hospital goal of 1 h/yr and no second cable on offer. The hospital's own figures are invented. Tell the planning lead.
- **One home per value:** CO₂ limit and carbon-free target are already in today's goal editor, so they are edited here; CO₂ price and minimum renewable share are linked to Solver settings; a staged budget to Model horizon.
- **Hybrid plant and concentrator** end as "not decided" until wind, solar, crushers and mills have failure data.

## Campus diagram: answer of switches (3)

The input shape works, with these changes. **Already in `oneline.tsx`:** a position is a word (`open`, `closed`, or the board a transfer switch stands on); a transfer switch feeds a board and has three positions; ring and boards on different rows. **Still to add:**

- An element can have two states at once, and a switch itself can be `out`.
- Two states for `position_fault_levels`: `above_rating` (board or switch) and `not_judged` (rating missing, or combination not calculated). Neither may look like a pass.
- Series capacitor as a branch; a grid connection that is itself a normally open tie; names of interlocks, for the editor.

It agrees to build `CampusOneLine.tsx` in its slice 8, with the state input from the start. That slice waits for slice 7 and UX. If the result page needs it earlier, whoever is first builds it to this input; the planning lead decides the order. Dead boards come with its slice 2b, fault levels per position with slice 3; neither is built.

## Who

UX (66) session_01G7qCuo5vSsVxFTLKPHe9qg · planning lead (5) session_01G7qCukqg8wM8dZ9Wzxkox9 · switches (3) session_01G7qCuk3E9iPVGXdVfbuZbH: answered, see “Campus diagram” below; send it the head sha of the next version. Its data model is `switches.md` on `claude/campus-switches-2` · P0's builder: session_01G7qCumcygiepC7zhDvnaNW does not take messages, so it has not heard of this version; ask the coordinator for the present one.

## Checks

`typecheck.sh`: 7 errors, all in `goal.tsx` and `main.tsx`. Build, walk-through, shots, screen reader: not run on this state.
