<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 01 The server stopped without a message during an investment case

Status: ready-for-agent (session_01G7qCum9vVyksz32ue6J6NF)
Rank: A until the cause is known. Seen once: run 51496372269, head 3a3cf702 (#3324), job "GUI owner journeys", 2026-12-24.

The page shows "The investment case could not finish" and "Network Error"; the server's log ends without an error. #3324 doesn't change how files are read. About 270 rounds of parallel requests didn't bring it back (another Python environment than CI).

**Ruled out:** an unlocked netCDF read in this journey. By reading, only `load_solved_network` reads without the lock, and its unlocked callers (stages of a campus run, `_write_island_tables`) don't run there. #3122 closes those, but doesn't explain this stop.

**Do**
1. Leave a trace: PYTHONFAULTHANDLER=1 for the test server (`pypsa-gui/frontend/scripts/composer-fixture.py`), and its exit code and signal in the journey's failure text. Consider the same for the real server start, written to the app's log.
2. Read backend.log of that run (artifact) for memory use, the last requests and the solver: a HiGHS solve in a thread, an out-of-memory kill and a native crash look the same from outside.
3. Run that journey's investment case repeatedly in CI's own environment (`.pixi/envs/test`) until it stops or 50 rounds pass; report the number.

## 24 December, 06:24Z: one cause found

The microgrid journey crashed in a local repeat with the crash trace on (segmentation fault, memory fine). Two requests read a netCDF file at the same moment; `control_strategy.py` `_without_grid` read it without the netCDF lock. Fixed by 81d97f9618, on master since 54f602ad5c. Both crashed heads (3a3cf702, a7b26249) lacked it.

Still open: whether the investment case's crash (#3324) is the same; 50 rounds with the fix; a guard in the tests that fails on any netCDF read or write outside the lock.

## 24 December, 06:27Z: the investment case's crash is the same

Reproduced on the version CI tested (the merge of #3324 with master e973d4e3), in 2 of 4 runs; the trace read points at the same line. The server died at the page's first click, before any solve, because the page also asks for the control strategy. The read without the lock was on master from 23 December until 54f602ad5c.

Still open: 25 rounds before and after the fix, the guard, the log and exit code of the test server, and switching off PyPSA's question to GitHub for its newest version, which it asks in the middle of a read.
