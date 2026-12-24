# Investment case headline amounts carry no unit or rounding

Status: done (rechecked 2026-12-22 on f11b1555: seen in the app)
Severity: polish
Area: finance (e2e walkthrough 2026-12-09)

## What I saw

Shot 05: 'Project NPV ... 12,888,498.92', cash flows to the cent, no EUR; the business case says '-433,248,563.10 EUR'. The header row says 'nominal basis, 2030 EUR'.

## Why it matters

Cents on a 25-year case are false precision; the unit is far from the figure.

## Suggested fix

Format with the case currency and round to thousands in `financeModel.ts` (NPV rows). Several tests pin the strings, so filed.
