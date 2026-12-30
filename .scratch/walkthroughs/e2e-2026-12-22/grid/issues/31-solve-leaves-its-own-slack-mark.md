# A solve leaves its own Slack mark on a generator

Status: done (#3393); merged 2026-12-29, checked against master 2026-12-30
Severity: minor
Review: GK B
Area: grid (e2e walkthrough 2026-12-22)

## Evidence

`tests/test_ac_pf_slack_setting.py`, 2026-12-24: generator `ga` at PQ on bus `a`. After one run with the AC power flow its `control` is Slack, and the project keeps that.

## What is wrong

PyPSA marks the first generator of an island as its slack, and the mark stays in the project. From then on nobody can tell it from the user's own choice. With another slack bus chosen, the first run leaves the unit at PQ; the next run has it hold its bus voltage (PV) and says so in the log. The two runs give other voltages and Mvar.

## Wanted

A solve and a flow leave every generator's `control` as the user set it. Which generator balanced each island is a result, not an input.
