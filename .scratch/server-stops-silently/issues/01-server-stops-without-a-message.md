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
