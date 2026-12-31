# The AC power flow's slack bus setting has no effect

Status: fixed (claude/ac-pf-slack-setting)
Severity: major
Review: GK B
Area: grid (e2e walkthrough 2026-12-22)

## Evidence

script, 2026-12-22, on `run_ac_pf_stage`: generators on buses a and b, a 50 MW + 20 Mvar load on b. With the setting empty, a or b, the flow uses slack bus a and V at b is 0.9532; with b as slack it would be 1.0.

## What is wrong

`_pick_ac_pf_slack_bus` writes the chosen bus to `buses.control`, which PyPSA overwrites from the generators (`find_bus_controls`). The flow uses the island's first Slack generator, or its first generator. Since the fix of issue 02 the results name the bus the flow used, so the setting visibly does nothing.

## Fix

Mark a generator on the chosen bus as Slack for the call, or refuse a bus without an active generator.
