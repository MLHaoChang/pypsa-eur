# H2 hub walk 07: hydrogen cost card has no basis

Status: needs-triage
Recheck 2026-12-22 (f11b1555): partly fixed: the card says "per kg of hydrogen made"; the old card without a basis still shows beside it.
Severity: minor
Area: h2 (WALK-E2E-1, WALK-FIX-1: file for GR 11)

## What was seen

'Cost of hydrogen EUR 1.6/kg' (hub) and 'EUR 2.59/kg' (staged) are small standalone cards with no basis (which volume, period, what costs, discounted or not). The staged figure is 60 % higher with no explanation.

## Why it matters

A headline price with no basis cannot be compared with grey hydrogen or a quote.

## Suggested fix

Add the basis line and the delivered volume under the figure. GR 11 owns this.
