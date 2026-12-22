<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Integrated design: the goal setup (P9a) and the result page (P9b)

Design for review, 22 December 2026. Every figure in the prototype is invented. No production code yet.

**Open it:** `node .scratch/integrated-design/pages/prototype/build.mjs`, then open `prototype/dist/integrated-design-prototype.html`. The dark bar at the bottom switches state, version and arrangement; Guided/Expert and the theme are in the header. Shots: `shots/`.

- `b1-*`: the result page of the first slice (P0), all states.
- `b2-*`: the same page once the later packages are in.
- `a-*`: the goal, and the choice of run in Readiness and run.

## Where they sit

| Screen | Guided | Expert |
|---|---|---|
| Goal | Section 8, the Goal card, five parts one at a time | Section 8, Scenarios & optimisation, all five parts on one screen |
| Run | Section 9, Readiness and run | Section 9, and the header Run |
| Result | Results, new tab "Integrated design" after Summary | the same tab |

One goal is stored. Both modes edit it, and one sentence states it in the same words on all three screens ("Lowest investment with at most 3 h of shortfall a year and a grid connection of 60 MW").

## Result page, top to bottom

1. **Goal** in one sentence, with a link to change it.
2. **Answer:** what it costs and what it brings. Two separate marks: the reliability goal is reached or not, the design is validated or not. Below them, exactly what is missing for "validated", with a link where a field can fix it.
3. **Before and after:** as first dimensioned beside the upgraded design, with the goal per row.
4. **What to add:** units, cost, and the shortfall when that unit is left out. These effects do not add up, so they are never shown as shares.
5. **Cost against reliability:** the same axes as today's front chart (reliability across, cost up). Goal line, proposed point, 95 % range. Any point can be looked at; the page then says it is not the proposed design, and the grid checks say they did not run on it.
6. **Which outages cause the shortfall** (P2).
7. **Grid checks** with the control strategy: failed first, then not checked, then passed.

Every block ends with the engine its figures come from. Expert adds the 95 % ranges, a source per row and the table of all sets, open.

**Two arrangements.** A "in order" (recommended) answers cost and reliability first and suits both modes. B "curve first" makes the curve the way in; it suits comparing designs, but the before-and-after table drops below the fold.

## States

| State | What the page does |
|---|---|
| Not run yet | One sentence and one link to Readiness and run |
| Running | Step x of N, time so far and left, a bar only on the running step, finished figures already shown |
| Cancelled, failed | Which step, why, what is kept. Resume only once P8b saves parts; P0 says that Run again starts from the beginning |
| Out of date | What changed, which value the figures are for; figures dimmed, words readable |
| Goal not reached | The closest design is called "closest", never "proposed"; change the goal or offer more units |
| A grid check fails | Said in the headline, not only in the list |
| Quick estimate (P8b) | Marked beside the answer, never validated, grid checks left out |
| Read failed | The shared "Read failed" state, no new design |

## First slice (P0): what is on the page and what is not

On it: 1 to 5 and 7, not run, running, cancelled, failed, out of date, not reached. The verdict is always "Not validated"; the first reason is always that the load flow of the outage states is not part of the study.

Left out, not shown greyed: outages per year, outage hours of the critical load, block 6, quick estimate, resume, "Use this design".

**Needed from P0's stored result:** per design the units, investment, yearly cost, shortfall with its range, energy not supplied, CO₂; which design is proposed or closest; per check name, value, limit, state, engine, reason; per step state, times, reason; what changed since the run; draws, hours covered, engine per figure; the design version the checks ran on.

"With one fewer" needs that smaller set to be simulated. Where the search skipped it, the line is left out.

## Goal setup

1. **Cost:** investment (default) or lifetime cost, with one sentence on the difference.
2. **Reliability:** one or more. The site type proposes the values, each with its source, shown before it is ticked. Only the 3 h/yr exists in the app today, and not for a strong grid: there the field says that there is no proposal. The other proposed values are placeholders until P1 has sources.
3. **Sustainability** per campus; all off means none.
4. **Limits:** budget here; the grid connection is only shown, since section 3 owns it.
5. **Missing values:** only what the project does not say, prefilled, with the Assumed / Confirmed / Stated chips.

An index the simulation cannot give yet stands under "Not yet available" with the reason, without a field.

## Open points for UX

1. The money helper rounds to two figures, so € 11.8 m and € 12.3 m both read "€ 12 m". The prototype uses one decimal. Proposal: one decimal for this page, as the front chart's cost column does.
2. The new tab after Summary, or inside Summary? Proposal: its own tab.
3. The existing cost-against-reliability front stays where it is until P6 replaces it. Then one of the two has to go.

## Who builds what (proposal)

- P0's builder: the tab, blocks 1 to 5 and 7 and the P0 states, arrangement A.
- This session, after P1: the goal setup in both modes; after P2, P6 and P8b: block 6, quick estimate, resume, "Use this design".

## Not checked

The prototype ran in Chromium only, at 1360, 1024 and 390 px without sideways scrolling. No screen reader pass. The shell around the pages is a stand-in, not the app's own.
