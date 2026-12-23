# E4-48: the capacity credit still uses at most 2,000 draws

Status: needs-triage
Rank: B

The capacity credit (ELCC) on the Reliability tab compares runs with the same draws, so it keeps a simulation of its
own of at most 2,000 draws (`mc_loop_runner.start_mc`, `mc.MAX_DRAWS`); the panel says so. Since E4-32 the shortfall
above it draws up to 256,000. For a sound plan 2,000 draws may hold few shortfalls or none, and the credit is then
"unidentifiable" or rests on a handful of events.

To check: how much a credit moves between seeds at 2,000 draws on the nine templates, and what more draws cost (each
asset takes about ten runs).
