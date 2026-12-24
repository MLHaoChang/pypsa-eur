# AC power flow counts switched-off shunts and lets a switched-off generator hold its bus voltage

Status: fixed (the PR of this branch)
Severity: major
Review: GK B
Area: grid (e2e walkthrough 2026-12-22)

## Evidence

walk, script on the network the live import created

## What is wrong

`n.pf()` reads every shunt and every PV generator whatever `active` says. `tricky.raw` (a 300 Mvar shunt with STATUS 0): LV B 1.303 pu, against 0.962 from an independent Ybus Newton solve; without the dead shunt the two agree to 5e-10. The study's own case39 hour-19 RAW: BUS_37's only regulating machine is off, yet the bus is held at 1.000 instead of 1.0079. The app's AC stage calls the same function (`services/solver/pf_seed.run_pf`); the wrong figure was not read from the app's results tab, because Run was infeasible first (issue 01).

## Fix

`services/solver/inactive_parts.py::without_inactive`, around `lpf()` and `pf()` in `run_pf`. It also covers switched-off links, whose set point PyPSA counted, and an island whose generators are all off (`refuse_unserved`).

## Comments

GK B's conditions (GO, W1-W10) are in issue 01.
