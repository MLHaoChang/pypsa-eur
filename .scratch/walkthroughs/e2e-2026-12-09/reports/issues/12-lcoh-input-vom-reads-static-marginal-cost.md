# LCOH input VOM still reads the static marginal cost

Status: needs-triage
Severity: minor
Area: reports (follow-up of #2499)
Source: GK B (87) E2 on #2499

## What

lcoh.py and economics.py (~line 724) read the static marginal cost for input VOM; both must change together to use the time-varying price the report now uses elsewhere.
