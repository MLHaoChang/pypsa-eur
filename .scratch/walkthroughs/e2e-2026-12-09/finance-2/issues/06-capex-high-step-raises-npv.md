# Tornado: Capex +15 % raises the NPV (both capex bars are green)

Status: needs-triage (rechecked 2026-12-22 on f11b1555: still there; cause found, see e2e-2026-12-22/ipp-finance 01); partly done (#3213), checked 2026-12-30; left: battery wear is now counted in sizing, but the sensitivity chart still does not say the plant is re-sized at each step.
Severity: minor
Area: finance-2 (e2e walkthrough 2026-12-09)

## What I saw

IPP, Investment case > Run sensitivities, all 10 steps finished. NPV by driver, base 13 m: 'Capex +15 %: 16 m (+3.2 m)' and 'Capex -15 %: 28 m (+15 m)'. Both ends lie above the base; every other driver has one red and one green end. The step re-solves the optimisation with the scaled cost (`ic_sensitivity.capex_step`), so the plant is re-sized, and a smaller plant can be worth more; the page says nothing of that. 'Red: below the base case, green: above' is the only legend.

## Why it matters

A finance reader reads 'higher capex, higher NPV' as a bug and stops trusting the chart.

## Suggested fix

Name the cause on the row ('the plant is re-sized: battery 40 MWh to 28 MWh') or add a no-resize variant. Needs a decision from the finance owner on what the capex driver should mean.

Shots: shots/05-ipp-tornado-light.small.png
