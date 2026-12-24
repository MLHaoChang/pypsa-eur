# A STATCOM is exported as a machine regulating 1.0 pu

Status: needs-triage
Severity: minor
Review: GK A
Area: grid (e2e walkthrough 2026-12-22)

## Evidence

subagent, script in `repro/exports/camp.py`; not re-run by the walking session

## What is wrong

`raw_writer.py:526,533`: QT/QB = +/- rating with an invented VS 1.00000; pandapower and the DGS hold its Q. MV2 1.0425 in pandapower, 1.0248 from the RAW. Only campuses with a hand-added statcom. Related: a bus with a gen and an sgen carries two different VS values (five case39 buses).

## Fix

QT = QB = QG unless it regulates. Send to GK A.
