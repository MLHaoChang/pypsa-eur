<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Integrated design: the goal setup (P9a) and the result page (P9b)

Design for review, 22 December 2026. Every figure in the prototype is invented. No production code yet.

**Open it:** `node .scratch/integrated-design/pages/prototype/build.mjs`, then open `prototype/dist/integrated-design-prototype.html`. The dark bar at the bottom switches state, version and site type; Guided/Expert and the theme are in the header. `check.mjs` walks through it, `typecheck.sh` checks its types. Shots: `shots/`.

- `b1-*`: the result page of the first slice (P0), all states. `b2-*`: the same page once the later packages are in.
- `s-*`: the result page for the other site types. `a-*`: the goal, and the choice of run in Readiness and run.

**Owner, 22 December (RESULT-PAGE-1):** the answer first. The arrangement "curve first" is gone.

## Where they sit

| Screen | Guided | Expert |
|---|---|---|
| Goal | Section 8, the Goal card, five parts one at a time | Section 8, Scenarios & optimisation, all five parts on one screen |
| Run | Section 9, Readiness and run | Section 9, and the header Run |
| Result | Results, new tab "Integrated design" after Summary | the same tab |

One goal is stored. Both modes edit it, and one sentence states it in the same words on all three screens.

## Result page, top to bottom

1. **Goal** in one sentence, with a link to change it.
2. **Answer:** what it costs and what it brings. Two marks: the goal is reached, not reached or not decided yet; the design is validated or not. Below them, what is missing for "validated", with a link where a field can fix it.
3. **Period by period,** staged projects only: what is bought when, before, after, goal. One choice of period drives blocks 4 and 7 and the grid checks. It opens on the period furthest from the goal. No average.
4. **Before and after,** with the goal per row and a choice of baseline.
5. **What to add:** units, purchase year, cost, and what is left when that unit is left out. These effects do not add up, so they are never shown as shares.
6. **Cost against reliability:** goal line, proposed point, 95 % range. In a staged project the figure is that of the period furthest from the goal. Any point can be looked at; the page then says it is not the proposed design.
7. **Which outages cause it** (P2). Each hour counts once, under the outages present when the shortfall began. Two kinds out together have a line of their own. Lines add up to the total; no start in time and switching over are lines of their own. Not judged and not checked stand below the total: they are only in the upper end of the range.
8. **The campus in an outage** (P4, P3b): the shared diagram.
9. **Grid checks** with the control strategy: failed first, then not checked, then passed. Checks without meaning for the site are named in one line with the reason.

## Rules for the figures

- **Goal reached** only when the whole range is within the goal, hours not judged and not checked included. **Not reached** when the whole range is above it. Otherwise **not decided yet**. The first slice has no load flow of the outage states, so the prototype never says "reached" there. Asked: the lead, question 1.
- **Baseline (BASELINE-1).** "As first dimensioned" by default; "exactly as it is today" and "bare site" can be chosen; the column carries its name. One without a figure says why ("without its own units nothing supplies this site"). The choice changes the comparison, never the proposed design. What first dimensioning itself buys has its own row. The answer, the periods and the causes always use "as first dimensioned". Asked: question 2.
- **Interruptions (SWITCHING-3).** Under the expected shortfall stand two rows, longer than 3 min and up to 3 min, each with hours and number per year. The limit is a value of the goal setup with its source (EN 50160). In the first slice the short ones and all numbers per year read "not judged" or "not counted yet", never 0. Asked: question 3.
- **No proposed goal:** the field says "No proposal", without a placeholder number. Only the 3 h/yr has a source today.

## Every site type

One set of components. `data.ts`, `goal.tsx`, `result.tsx` and `oneline.tsx` name no site type; they read facts, which only `sites.ts` fills (GENERIC-1).

| Site type | The goal counts | Counterpart of the critical load | What differs on the page |
|---|---|---|---|
| Data centre | shortfall, h/yr | critical load | - |
| Data centre, staged | the same, in each period | critical load | block 3, purchase years |
| Microgrid | shortfall, h/yr | hospital | no grid connection: two checks do not apply, "bare site" has no figure |
| Hydrogen | hydrogen not delivered, t/yr | hours below the contract | contract shown, choice whether the store may bridge, second group for the process load |
| Hybrid plant | export not delivered, MWh/yr | hours below the promised export | goals on load do not apply, and the page says so |
| Ammonia, staged | ammonia not delivered, t/yr | hours below the contract | as hydrogen, with periods; no island data is a check not made |
| Concentrator, staged | shortfall, h/yr | none | second group: concentrate not produced |

**Facts the page needs per site:** what is counted (label, unit, digits), grid connected, exporting or absent, periods with weight, offered units, contract, tables by subject, checks that do not apply with the reason, control strategy, input values still missing. A site without a campus file shows the shared "Not yet available" state in blocks 8 and 9; that state is not drawn.

## The shared campus diagram (`oneline.tsx`)

For the switches editor (its slice 8, normal state) and this page (outage states). It draws what it is given and derives nothing.

- **Campus:** boards, sources, loads, branches (transformer, cable), switches with normal position and control.
- **State:** per element `in_service`, `out`, `no_supply`, `overloaded`, `not_served` or `interrupted`, with an optional word such as "interrupted 60 min"; and the switches that stand differently from normal.
- States are told by line style and a word, not by colour alone. The same changes stand below as a list, which is also the text for a screen reader.
- A position that does not hold its limits is shown and called "gives no relief".
- Rows of boards come from the number of branches below the top board; boards joined by a switch sit side by side.
- **Not drawn yet:** transfer switches, a ring of three or more boards, a switch between boards on different rows.

## States

| State | What the page does |
|---|---|
| Not run yet | One sentence and one link to Readiness and run |
| Running | Step x of N, time so far and left, a bar only on the running step, finished figures already shown |
| Cancelled, failed | Which step, why, what is kept. Resume only once P8b saves parts; P0 says that Run again starts from the beginning |
| Out of date | What changed, which value the figures are for; figures dimmed, words readable |
| Not decided yet | Why: no load flow of the outage states (first slice), or a range that crosses the goal |
| Goal not reached | The closest design is called "closest", never "proposed"; what is left and why more units do not help; change the goal or offer more units |
| A grid check fails | Said in the headline, not only in the list |
| Quick estimate (P8b) | Marked beside the answer, never validated, grid checks left out |
| Read failed | The shared "Read failed" state, no new design |

## First slice (P0): what is on the page and what is not

On it: 1, 2, 4, 5, 6 and 9, for the data centre in one period. The design is always "Not validated".

Left out, not shown greyed: 3, 7, 8, quick estimate, resume, "Use this design".

**Needed from P0's stored result, beyond `contracts.py` @40b6d1d1:** the meaning of the baseline, up to three baselines or the reason one has none, the cost of first dimensioning; an index that is not judged, with its reason; the limit between short and long with its source; what is left in the closest design and from which outage; what changed since the run.

**For the builder of the chart:** give both axes `allowDataOverflow`. The chart library otherwise widens the cost axis by the horizontal whiskers. It also clips, so let the cost axis start just below 0, or the point without upgrades is cut in half.

"With one fewer" needs that smaller set to be simulated. Where the search skipped it, the line is left out.

## Goal setup

1. **Cost:** investment (default) or lifetime cost, with one sentence on the difference.
2. **Reliability:** one or more, grouped by what they count. Goals without meaning for the site are not offered, and one line says why.
3. **Sustainability** per campus; all off means none.
4. **Limits:** budget here; the grid connection is only shown, since section 3 owns it.
5. **Missing values:** only what the project does not say, prefilled, with the Assumed / Confirmed / Stated chips.

An index the simulation cannot give yet stands under "Not yet available" with the reason, without a field.

## Open points for UX

1. The money helper rounds to two figures, so € 11.8 m and € 12.3 m both read "€ 12 m". Proposal: one decimal for this page, as the front chart's cost column does.
2. The new tab after Summary, or inside Summary? Proposal: its own tab.
3. The existing cost-against-reliability front goes when P6 lands: the new curve replaces it (lead).
4. The words "goal not decided yet" and "as first dimensioned".

## Who builds what

- P0's builder, after UX's OK: the tab, the blocks of the first slice and its states.
- The page builder: the goal setup after P1; blocks 3, 7 and 8, quick estimate, resume and "Use this design" after P2, P4, P6, P8b and P10.
- The diagram: with the switches builder; who writes the shared component is not agreed yet.

## Checked and not checked

- **Checked in Chromium:** the walk-through; for all seven sites that the causes add up and none grows with the upgrades; no console error and no sideways scrolling at 1360 px, and at 1024 and 390 px for the full version.
- **Not checked:** a screen reader; other browsers; the shell around the pages, which is a stand-in; the invented figures against any run.
