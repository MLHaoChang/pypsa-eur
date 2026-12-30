# The .docx investment section leaves out what the screen leads with

Status: needs-triage; partly done (#2512), checked 2026-12-30; left: The raw cost line is now labelled, but the Word report still lacks the power-contract price, storage cost, equity NPV, sensitivities and summary figures.
Severity: minor
Area: finance-2 (e2e walkthrough 2026-12-09)

## What I saw

IPP, evidence-only report from the Reports step, exported to .docx (Reports walk owns the builder; its folder is not merged yet, so this is for it to take or drop). Investment > Investment case has one table: project NPV after and before tax, IRR, payback, LCOE, 'Minimum DSCR: not established' (the screen says 'n/a: there is no debt', finance 05), compared-with, basis, horizon. Missing: the solved PPA price, LCOS, the caveats (PPA ends 2039, IRR not unique), the sensitivities even after the tornado ran, and the equity NPV (FIN-10). The Executive summary holds only disclosure paragraphs and no figure. Under 'Headline results' a plain paragraph reads 'cost_eur / total: -4,554,713'.

## Why it matters

The document is what an investor reads; the caveats that qualify its NPV and IRR are on the screen only.

## Suggested fix

Add the caveat sentences and the tornado to the section, put the NPV and IRR in the summary, and label the raw 'cost_eur / total' line. `services/reports/docx_writer.py` (Reports walk).

Shots: shots/05-ipp-tornado-light.small.png
