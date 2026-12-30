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
