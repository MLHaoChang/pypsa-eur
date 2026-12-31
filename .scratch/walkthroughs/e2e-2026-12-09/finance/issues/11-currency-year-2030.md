# IPP finance inputs show Currency year 2030 and price basis 'nominal'

Status: done (#3427); merged 2026-12-29, checked against master 2026-12-30
Severity: polish
Area: finance (e2e walkthrough 2026-12-09)

## What I saw

Step 7 (shot 02): 'Currency year 2030', financial close 2028, COD 2030. MONEY-YEAR-1 pins template cost rows to a 2025 money year.

## Why it matters

Unclear if 2030 is the intended case year for the template or a leftover; the headline says '2030 EUR'.

## Suggested fix

Check against `money-year` 01-03; if intended, say 'costs read as 2030 money' in the hint.
