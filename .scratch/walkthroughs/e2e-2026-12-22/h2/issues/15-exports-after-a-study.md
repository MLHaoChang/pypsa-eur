# H2 and ammonia walk 15: exports after a study

Status: needs-triage
Severity: major
Evidence: seen live in the app for a; reproduced in-process by a code-review subagent; not seen live for b to e

## What was seen

(a) After a Guided study the project bundle ("Network + solve results ... full round-trip"), NetCDF, Excel and CSV hold no solve results, and nothing says so. All three Excel exports have the same file name. (b) Staged reports say no capacity or dispatch results were read. (c) The investment case export gives no out-of-date note after an edit. (d) The ammonia Excel has a 35-character sheet name; Excel allows 31. (e) Ammonia report has no ammonia cost row; battery charge and discharge print "not established".

## Where to look

(b) reports/network_chapters.py:276, results/dispatch_digest.py:154 (c) routers/results.py:3332 (d) routers/io.py _write_excel (e) reports/evidence.py:459, network_chapters.py:305.

## Repro

`../repro/`: rev-export/drive.py, rev-export/stale.py
