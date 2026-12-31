# Cooling that stops in a transfer

Status: ready-for-agent
Blocked by: task 02 (fifth fault) and #3594, same file
Size: 2 PRs, plan first
Can start before the new pages: the plan and the sourced values now; code after the two named changes

Package B5 a of `../plan.md`, step 3 of its order. Builder track: **Reliability**. Led by: planning lead. Reviewed by: GK GridSpine, GK A2, SP18.

## What

Checked on master 01dbd662: the data centre's cooling is critical (`eh_templates.py:918`) and hangs on the medium-voltage bus without a UPS. In a transfer with a UPS bridge the model lets it run on; real chillers stop and need minutes to come back. The only trace of it is the largest load step (`gridspine/static/frequency.py`, E2).

1. A load can say: on the UPS or not, stops when the voltage is gone, comes back after x minutes. The cooling gets these as data; pumps and fans may be on the UPS while the chillers aren't.
2. A hall says how long it stands without cooling. The time comes with a source and a range; without one the check reads "not decided".
3. The check: gap in cooling = start of the engines + restart of the chillers, against that time. The chillers' return is a load step of its own after the IT load.
4. In the reliability run a gap longer than the hall stands counts as an outage of the IT load.
5. Back to the grid: the transfer back is named as a second event with its own gap, if it breaks.

## Done when

- Engines ready after 60 s, chillers back after 10 min, hall stands 5 min: fails, 6 min too long. With chillers on the UPS: passes. By hand.
- Both data centre templates before and after; a verdict that turns goes to the owner first.

## Takes in

"Cooling marked critical", "chiller restart", "transfer and re-synchronising" of the template review

## Not in it

Penalties of a service contract (owner: no cost per event for now).
