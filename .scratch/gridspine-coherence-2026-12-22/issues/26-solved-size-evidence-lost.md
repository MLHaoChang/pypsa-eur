# 26: "Was this solved" loses links, and batteries solved at 0

Status: ready-for-agent
Blocked by: 01

Found by GK A (67) on 2026-12-22, on a small network solved, saved and reloaded.

`scr_gate._solved_assets` reads `p`, but links have `p0`, so links are never found. After a save and reload it also loses a battery solved at 0, because PyPSA does not save an all-zero series. The SCR gate uses it today, and the reactive-range check needs the same answer (False passes plan 2, condition M7).

Wanted: a size of 0 counts as solved only on positive evidence, for generators, storage and links, both in memory and after a save and reload. Without evidence it stays "not sized". One helper for the SCR gate and the reactive-range check.

Tests: each component type, solved at 0 and never solved, in memory and reloaded. Also reproduce the reactive case (91.7 against 96 Mvar), whose cause was read from the code only.
Reviews: engine gatekeeper, second pass.
