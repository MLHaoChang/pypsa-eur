# Run solves outside the API process

Status: needs-triage
Type: task

A solve runs as a thread in the API process. While it runs, everyone else waits.

## Measured

| | Idle | Another project solving |
| --- | --- | --- |
| Light requests | about 110-140/s | about 18-23/s |
| Slowest 5% at 50 clients | 0.6 s | 13.2 s |

With 50 clients reading results of the project being solved, its solve slowed from about 21 to 83 s.

The likely cause is Python's global lock. That is inferred from stalls and stack samples, not proven.

## What to do first

Solve in a child process as an experiment, and measure how much of the 139 requests/s comes back. Do issues 03 and 04 first: they shorten the Python part of a solve, which is what blocks others.

## To design

Cancelling, live logs, handing the result back, and memory: a solve of 8,760 hours peaked at 1.6 GB in the process.

## Done when

- Results are identical to the in-process solve.
- With another project solving, light requests keep at least 80% of their idle rate.

Size: L. Worth it only if several people share one server.

Source: `.scratch/performance-2026-12-22/README.md`.
