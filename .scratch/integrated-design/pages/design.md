<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Integrated design: the goal setup (P9a) and the result page (P9b)

Reviewed by UX (68) on 22 December 2026; rule and figures updated on 23 December. No production code yet.

**Open it:** `node .scratch/integrated-design/pages/prototype/build.mjs`, then `prototype/dist/integrated-design-prototype.html`. The dark bar at the bottom switches state, version and site type; Guided/Expert and the theme are in the header. Pictures: `shots/` (`r1-*` first version, `r2-*` full version, `s-*` other site types, `g-*` goal and run, `p-*` report part).

**Which figures are real:** the shortfall per set of the data centre, the microgrid and hydrogen (single) is calculated without load flow (`../spec.md` on `claude/reliability-network-spec`); the hospital's own figure is invented. The second transformer's price, about € 1.76 m, is an assumption from `cost-path.md`. The switchgear faults follow issue 01, condition 9. Everything else is invented. The line under the header says so per site.

**Two versions:** "first" is P0's page (data centre, one period). "Full" adds what P2, P4, P6, P8b and P10 bring.

## Where they sit

| Screen | Guided | Expert |
|---|---|---|
| Goal | Section 8, the Goal card, five parts one at a time | Section 8, Scenarios & optimisation, all five parts on one screen |
| Run | Section 9, Readiness and run | Section 9, and the header Run |
| Result | Results, tab "Integrated design" after Summary | the same tab |

One goal is stored. Both modes edit it, and one sentence states it in the same words on all three screens. Summary has one line with the two marks, a link and no figures.

## Result page, top to bottom

1. **Goal** in one sentence, with a link to change it.
2. **Answer** (RESULT-PAGE-1): two marks, then what it costs and what it brings, with the cost of first dimensioning. Several goals: a row each, judged on its own figure; all must be reached. Below a line: what stands under the second mark (next section).
3. **Period by period,** staged projects only: bought when, before, after, grid checks. One choice of period drives 4, 7, 8 and 9, and their titles name the year. It opens on the period furthest from the goal. No average.
4. **Before and after,** with the goal per row and a choice of baseline. The choice changes this table only, and the page says so.
5. **The proposed design adds:** units, year, cost, and what happens when that unit is left out. The effects do not add up, so they are never shown as shares.
6. **Cost against reliability:** goal line, proposed point, 95 % range. Any point can be looked at; the page then says that it is not the proposed design. Staged: each set stands at its own worst period.
7. **Which outages cause it** (P2). Each hour counts once. Lines add up to the total.
8. **The campus in an outage** (P4, P3b): the shared diagram.
9. **Grid checks** with the control strategy: failed first, then not checked, then passed. Checks without meaning for the site stand in one line with the reason.

## "Validated" (VALIDATED-1)

The word needs all of: goal reached, load flow of the outages done, grid checks passed, every step on the same design, nothing left out by the run. The same block stands in every state, in this order:

| Part | Content |
|---|---|
| **Missing for "validated"** | each reason, with a link where a field can fix it: no load flow; goal not reached or not decided; a grid check failed or not made, in **any** period; a week repeated for the year; outage states not judged or not checked; units without failure data; a unit without a price. With the word: one sentence on what ran |
| **Assumed** | names by kind, up to five each, then "and N more" and "Show all". A default the user keeps stays assumed |
| **Added to the upper end of the range** (a share: "Taken off the lower end of the range") | first the end of the simulation, then a row per effect with amount and source, then the end with these effects. The column adds up as printed. Several goals: a first and a last row each. A quick estimate says that it adds none |
| **Not covered by this result:** | five fixed lines, the words of `NOT_MODELLED` in P0's `contracts.py` (PR #3098). The last one changes when a common cause is counted. Three more only where they apply: two for a study with a must-stay-on bus (true once #3179 has landed), one for maintenance windows on hours that stand for the whole year (once #3190 has landed) |

- **Shown once, as an example** (`r2-validated*`): the data centre with a full year, failure data for every unit and switchboards in two sections. The page says that no template gets the word as shipped. The states "goal reached", "no upgrade needed" and "only sets that break a rule" carry the same mark, since no template reads "reached" as shipped.
- A size in hours is no size for energy, for the number of interruptions or for a share. There the page says "Size known for hours only"; with goals of both kinds it names the goal first.
- Hours not judged and not checked have a row of their own in that list, so that the end can be added up.

## Rules for the figures

- **Goal reached** only when the whole range is within the goal. **Not reached** when the whole range is outside. Otherwise **not decided**. 
- **A unit without failure data** (planning lead, 23 December, as P0's records have it): the goal is never "reached". It is "not decided", or "not reached" where that is certain, and the units are named. An exception may come later. All nine templates have such units today.
- **Switchgear faults** stand on the upper end only, never on the mean, with repair around the clock: every connection of a board 0.103 h/yr, every breaker that alone feeds a load 0.30 h/yr. The amount depends on the set: data centre with a second transformer 2.342 h/yr and 0.103 more per added generator, microgrid 2.333 and 0.103 more per diesel set, 0.394 less with the second feeder; a battery with its own breaker 0.103. Protection trips, breaker failures and cooling come on top (planning lead, 23 December). So no number of generators reaches 3 h/yr. A line beside the answer says how much of the upper end they are. When they alone decide the answer, it adds that more units do not reduce them and a switchboard in two sections would.
- **Defaults:** 3 h/yr; 99 % of a contract; 97 % for the hybrid plant, of what the plant as first dimensioned would deliver without failures. All can be changed. A missed delivery counts when it is made up within 30 days.
- **A goal for a part of the site** with the same or a looser limit says that it asks for nothing more.
- **Baseline (BASELINE-1):** "As first dimensioned" by default. One without a figure says why.
- **Interruptions (SWITCHING-3):** longer than 3 min and up to 3 min apart, the number before the hours. In the first version what is not counted says so, never 0.
- **Sets that break a project rule:** a marker of their own with a key; one muted line beside the answer when such a set is cheaper; "not reached" when only such sets reach the goal.
- **No price is not free.** A sum names the unit without one, and such sets are a line of their own on the curve.
- **Hollow points** on the curve: "another set costs no more and is at least as reliable". Ties count: of two equal sets both stay filled, and the proposed one is never hollow.
- **Money:** one decimal from € 1 m up.

## Goal setup

Eight points of UX, all in the prototype:

1. One home per value. What lives elsewhere (grid connection, CO₂ price, budget per period, contract) is shown with a link.
2. One term: "Expected shortfall, at most … h per year".
3. Energy not supplied in % of demand.
4. 3 h/yr is named as Great Britain's standard for the national grid. No source means no proposal.
5. Chips Assumed, Confirmed, Stated, and "Confirm all proposed values".
6. A disabled Save shows its reason as text.
7. A missing value never blocks, a wrong one does. The result names the assumed ones, with a link.
8. Save says that the result becomes out of date.

An index the simulation cannot give yet stands under "Not yet available" with the reason, without a field.

A disabled button is grey with readable text (4.5 : 1 in both themes). The app's half-transparent one is not. In the dark theme, `index.css` sets the text colour of `.bg-accent` with a higher rank, so the disabled colours need `!`.

## Every site type

One set of components. `data.ts`, `goal.tsx`, `result.tsx` and `oneline.tsx` name no site type; they read facts, which only `sites.ts` fills (GENERIC-1).

| Site type | The goal counts | What differs |
|---|---|---|
| Data centre, single and staged | hours | staged: periods, purchase years |
| Microgrid, single and staged | hours, hospital by itself | no grid connection: two checks do not apply; the shared fuel store is counted and assumed |
| Hydrogen, single and staged | share of the contract | make-up period; a second group for the process load |
| Hybrid plant | share of the failure-free export | goals on load do not apply |
| Ammonia, staged | share of the contract | bought-in product is not counted |
| Concentrator, staged | hours, and share of the contract | two goals of different kinds, each with its own list of added effects |

## The report part (`report.tsx`, pictures `p-*`)

One chapter, "Integrated design", in what the app's report writer can do today: headings, paragraphs, bullets, plain tables with a caption, one picture on white. It goes into Word and PDF unchanged.

- **Same sentences as the page.** Both print what `answerOf` and `addedOf` return and write none of their own. In the app that has to be the backend, since the report is written there: the reader of the stored result returns the sentences, and page, report and assistant show them.
- **Order:** the marks as words, the answer with the goal table, what the design adds, cost against reliability, what the answer rests on (missing for "validated", not covered, added effects, every assumed input with value and source), causes, grid checks, source and time of the run.
- **What differs from the page:** a link becomes the name of the place in brackets. Every assumed input is listed, with no "and N more". Every period has its row in the goal table. A grid check that says the same in several periods is one row. The diagram of an outage stays out.
- **No figure without a current result.** Not run, running, cancelled, failed, out of date, only a quick estimate: one sentence, "Not established: …", as in the report's other chapters.
- Nothing is told by colour alone: the proposed set is black and labelled, a broken rule is a triangle.

## The shared campus diagram (`oneline.tsx`)

It draws what it is given and derives nothing. States are told by line style and a word, and stand below as a list. It is built once, in slice 8 of the switches builder. Still missing for that slice: two states at once on one element; a switch that is `out`; `above_rating` and `not_judged`, neither of which may look like a pass; a series capacitor; a grid connection that is a normally open tie; names of interlocks.

## States

| State | What the page does |
|---|---|
| Not run, no goal, not covered | one sentence, and one link where there is a next step |
| Running | step x of N, time so far and left, a bar only on the running step, finished figures already shown |
| Cancelled, failed | which step, why, what is kept. Resume only once P8b saves parts |
| Out of date | what changed; figures muted, no green, red or accent; words readable |
| Not decided | why, and a link where a field can fix it |
| Goal not reached | the best design is "closest", never "proposed"; what is left and why |
| A grid check fails | said in the headline |
| Quick estimate | marked beside the answer, never validated, grid checks left out |

## For the builders

The PRs and the fields by name are in `build-plan.md`.

- **From the stored result:** per figure the effects of known size with amount and source; the fixed list by id; what the run left out with a kind, not only a text; the hours the model covers and whether they are repeated; the source of every input, so that "Assumed" never reads a text.
- **Chart:** both axes need `allowDataOverflow`, and the cost axis starts just below 0. Otherwise the whiskers widen the axis, or the point without upgrades is cut in half.
- **Report and export** print the page's sentences, see "The report part".

## Open

- The exact switchgear hours and "no number of generators reaches 3 h/yr": GK A2 still confirms them. Until then the owner's page keeps the earlier figures.
- The fixed list may change with P0's constant ("a flood on the site"). The app takes the constant, never a copy of the words.
- The dashed "Example" box is for the prototype only.
- May an effect sized in hours only stand beside "Validated" when the goal is a share? With GK A2.

## Checked and not checked

- `typecheck.sh`; `check.mjs`, about 40 s: click path, nine sites, both versions, every state, the report part against the page sentence by sentence, the marks, the four parts under them, causes and added effects add up as printed, labels of every diagram, no sideways scrolling at 390, 1024 and 1360 px, no console error, contrast of the answer block and of the disabled Save in both themes. Five planted faults each made it fail: effects not added, kept defaults not counted as assumed, a line missing from the fixed list, a unit without failure data ignored, the switchgear line silent when it decides.
- **Not checked:** a screen reader; other browsers; the shell, which is a stand-in; the invented figures against any run.
- **Limits of the prototype:** unticking the first goal while another stays ticked leaves the first one on the result page. A run finishes by a button. A goal saved from the "Validated" example is not carried over to the data centre.
