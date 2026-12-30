# Plan: results open with the answer (issue 01, RESULT-PAGE-1 layout A)

One order, Guided §10 and Expert Summary: **1 answer** (one sentence) · **2 shortfall vs goal** (the existing bar) · **3 what to buy** · **4 what it costs** · **5 still unproven** · **6 details** (below; assumptions one closed line).
Demo/assumed-data lines stay beside 1, never folded. Expert adds one supply-by-carrier chart beside 2 and keeps its cards below.
"Reached" = only a current study verdict `pass` on the goal it names: "Reliability goal reached". Never "certified" or "validated" (GOAL-REACHED-1). "Validated" stays on the integrated design's page.

## One sketch per state (1–5)
reached:      ✓ Reliability goal reached: 2.1 h/yr, goal 3 h/yr
              [bar: figure left of goal] · Buy: table · Costs: LCOE, total
              Unproven: checks not run / demo data
missed:       ✗ Reliability goal not reached: 44.4 h/yr, goal 3 h/yr
              [bar: figure right of goal] · "In this design" (never "Buy") · Costs of this design
              next step: the existing link (design options)
not decided:  ? Verdict not decided: <the reason the app already gives>
              [bar + range] · "In this design" · Costs · Unproven: what would decide it
not run:      No study has been run. [Go to Readiness]
              no bar, no verdict; solve-only figures labelled "In the dispatch solve"
out of date:  Out of date: inputs changed since this study. [Run again]
              no verdict word; old figures dimmed under "from the earlier run"

No goal set: "No reliability goal set" + link to set it.
No reliability verdict (eh_h2_hub, eh_h2_hub_staged, eh_ammonia_staged, eh_ipp_hybrid): 1 = product cost and output, shown once (IPP: net revenue, NPV, IRR); no bar; the existing "check instead" line under 5.

## Folds into 6
Assumptions ("N assumptions, M move the result"), risks, chapters, gaps, product detail, export row. Nothing is removed.

## With the integrated design (#3365 #3384 #3397 #3495)
Its own page is already answer-first and is not changed. §10 and Summary keep its one line (IntegratedDesignLine) under 1 and do not restate its verdict.

## Slices (each ≤1,500 changed lines)
1. One function for the five states and its sentence (from studyVerdictLine/headline); "Certified" → "Reliability goal reached" everywhere.
2. Guided §10 reorder and assumptions fold, incl. the four no-verdict templates.
3. Expert Summary: same top, supply chart, Adequacy card (study shortfall first; energy cap muted, never green beside a failed goal).

Left out: a figure for "was the hydrogen delivered" (needs a backend fact).

## Changes after review (UX: go with changes; planning lead: OK with changes). These override the text above.

**Words.** The integrated design's marks: "Reliability goal reached / not reached / not decided", "No reliability goal set"; "Goal missed" becomes "not reached". Name the figure and main cause, and the period if several: "Reliability goal not reached: expected shortfall 44.4 h/yr, goal 3 h/yr. Main cause: …". The answer names its own design ("This design: …"). No sample or test shows "Validated" as reachable.

**States, first match wins:** running · verdict unreadable / being read · out of date · not known whether current · no goal · verdict ("from the earlier solve" is a labelled verdict state). Out of date: today's cause sentence, button RUN_STUDY_ACTION, figures muted (not faded), no bar, no red/green. Not run: an optimisation's cost stays, labelled.

**Reached** always shows unfolded: "Not checked: whether the network inside the site can carry the power during outages." Green tick only if nothing beside it warns (no green on assumed or demo data; the line sits under the sentence). A current integrated "Not validated" line, or a failed grid check, stands directly under 1, by name. Feeder hours (e4-13): counted in 1 and 2 where reported; where not counted, said beside the answer (ask GK A2 which field).

**Order.** 3 is headed "What this design adds"; what stands already is listed apart; staged sites: worst period decides, purchases show their year. 4 then the cost curve; a failing product stays unfolded. 5 holds grid checks (failed or not run, by name) and what the study could not establish: five lines, then "and N more". CO2-limit refusal above 1; study chain under 5; report download and export never folded. Each figure once. Hubs with no verdict: "Whether the hydrogen (ammonia) was delivered is not checked."

**Layout A.** Range bar in 2, cost curve after 4, grid checks in 5; "before and after": only on the integrated design's page (left out here unless §10 has the data).

**Missed, next step:** the integrated design's goal page once on master.

**Order of work.** 1. Words PR (GOAL-REACHED-1; UX + GK A2). 2. §10, then Expert Summary, after #3365 and #3495. Pictures: reached, not reached, out of date, a hub without verdict; one dark; one study in both modes.
