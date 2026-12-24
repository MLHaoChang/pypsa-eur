# Process walk 04: Renewables IPP: Guided Results never show the battery that the run sized, nor revenue by stream

Status: needs-triage (rechecked 2026-12-22 on f11b1555: still there; Guided Results name no battery size)
Severity: major
Area: process (WALK-E2E-1, WALK-FIX-1: file)

## What was seen

The template's job is 'size the battery and weigh PPA against merchant revenue'. After the run, Guided section 10 shows only 'Net revenue per year EUR 4.6 m', NPV and IRR (after the investment case). There is no 'Sized design' block (the other templates have one) and no battery power or energy. The battery size (32 MW new build) is only in Expert > Results > Summary > Key capacities. Revenue by stream and curtailment by cause (ipp issue 05) are only in Expert. Shots 31, 32.

## Why it matters

The developer's two questions (how big a battery, which revenue stream pays) have no answer on the Guided result page.

## Suggested fix

Show the Sized design block for the IPP (battery MW and MWh) and a revenue-by-stream line from the investment case. Files are the results readers (#2409), so filed.

Files: pages/results/SizedDesignTable.tsx, hubDesign/cards/ResultsCard.tsx
