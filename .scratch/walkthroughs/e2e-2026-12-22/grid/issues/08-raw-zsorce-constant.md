# RAW ZSORCE is 0 + j0.15 for every machine

Status: needs-triage; partly done (#3128), checked 2026-12-30; left: In the PSS/E export the grid and converter source impedances are still a fixed assumed value (gensets are fixed).
Severity: major
Review: GK A
Area: grid (e2e walkthrough 2026-12-22)

## Evidence

subagent, script in `repro/exports/`; not re-run by the walking session

## What is wrong

`raw_writer.py:505`. The .dyr and .seq carry the real x''d (case39: 0.0045-0.093). The 3000 MVA campus grid becomes 667 MVA. That PSS/E dynamics takes the source impedance from the RAW is from general knowledge, not run here.

## Fix

Pass a per-machine Z into write_raw. Golden files change. Send to GK A.
