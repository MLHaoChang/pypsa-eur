# Participants table and chips show raw ids and engine words

Status: needs-triage (rechecked 2026-12-22 on f11b1555: parties now read as names; the chips still use engine words); partly done, checked 2026-12-30; left: Participant names now read as words, but the status chips still use engine words such as 'ok', 'skipped' and 'Template: custom'.
Severity: minor
Area: finance (e2e walkthrough 2026-12-09)

## What I saw

Participants: 'capex_supplier (external)', 'om_contractor (external)', 'market (external)'; chips 'Bill: ok', 'Participants: ok', 'Value-flow balance: ok', 'Conservation: ok', 'Template: custom'. Gate chips on the case: 'Design: skipped', 'Dispatch modes: skipped', 'Tax equity: skipped'.

## Why it matters

RAW-NAMES-1; a reader meets underscored ids and engine vocabulary in the first table. Overlaps IB walk 08.

## Suggested fix

Party names come from the template ledger (backend); the chips are in `InvestmentTab.tsx`. Needs a decision on which words, and whether a skipped gate is shown at all.
