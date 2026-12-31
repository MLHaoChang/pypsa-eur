# Electrolyser and synthesis as real machines

Status: ready-for-agent
Blocked by: #3416, 25, 76
Size: 3 PRs
Can start before the new pages: PR 3 once task 76 has set the efficiency; the others after 25

Package B4 of `../plan.md`, step 4 of its order. Builder track: **Process sites**. Led by: planning lead. Reviewed by: GK A2, SP18, Finance.

## What

Checked on master 01dbd662: the electrolyser runs from 0 to 100 % at one efficiency, without standby, and with 0.68 in the templates against 0.6217 in the library (task 76 removes the second value). The ammonia template leaves out the air separation, 0.33 MWh per tonne, and says so (`eh_ammonia.py:267`).

PR 1: smallest load, standby power, start time and efficiency at part load of an electrolyser, on the way #3416 plans process units.
PR 2: stack change after its running hours, as a cost and a stop in that year; compressor as its own load where the store's price doesn't hold it.
PR 3: air separation as electricity of the synthesis. Small, but it moves the result: the loop's own electricity rises by about 26 %.

## Done when

- 30 MW smallest load on a 150 MW electrolyser: no hour between 0 and 30 MW in plan or check.
- The hydrogen and ammonia templates before and after; to the owner first.
- The basis (lower or higher heating value) stands beside every efficiency.

## Takes in

"Electrolyser smallest load, standby, part load, stack change, compressor", "Air separation" of the template review

## Not in it

Pressure and temperature of loop and store (shown only; task 16 decides whether they are asked at all).
