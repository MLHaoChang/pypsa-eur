# DGS import ignores ngnum, constant-Q machines, out-of-service terminals and couplers, and rating factors

Status: needs-triage
Severity: major
Review: GK A
Area: grid (e2e walkthrough 2026-12-22)

## Evidence

subagent, script in `repro/imports/dgs_probe.py`; not re-run by the walking session

## What is wrong

Nothing is listed in the report for: ElmGenstat/ElmSym `ngnum` (4 x 3 MW imports as 3 MW); `av_mode` constq imports as PV; `ElmTerm.outserv`; `ElmCoup.outserv` or an open StaSwitch in a coupler's cubicle (buses still merged); `ElmTr2.ratfac`, `ElmLne.fline`; a phase-shifting tap (`phitr`).

## Fix

Read them, and report any unread column of a mapped class so the next one is not silent.
