# Process walk 12: two other arbitrage messages still contradict the reworded warning

Status: needs-triage (rechecked 2026-12-22 on f11b1555: still there, by reading)
Severity: minor
Area: process (WALK-E2E-1, WALK-FIX-1: file; from GK review of #2455)

## What was seen

#2455 reworded `commercial.arbitrage_loop_via_storage` (grid charging can be intended). Two other messages for the same finding keep the old stance:

1. The post-run disclosure `tariff_export_exceeds_import_via_storage` (`services/study/report.py:319`, `frontend/src/utils/decisionVocabulary.ts:608`, kept equal by a parity test) says the battery's value is overstated.
2. The network-only path `_raw_cross_hour` (`services/commercial/preflight.py:676-685`) still ends 'if the tariff really pays this, the result is real'.

## Why it matters

The IPP user sees 'this is intended' before the run and 'your battery value is overstated' after it.

## Suggested fix

Reword both in the same terms as #2455: say the battery earns the spread between hours, that this is intended for a battery meant to earn from price spreads, and how to limit grid charging. Change report.py and decisionVocabulary.ts together (parity test). Engine files, GK B.

Files: services/study/report.py, frontend/src/utils/decisionVocabulary.ts, services/commercial/preflight.py
