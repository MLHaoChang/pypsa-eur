# Try four test workers per CI shard

Status: needs-triage
Type: task

Each shard starts 2 test workers. `-n auto` counts physical cores, and GitHub's standard runners for public repositories are documented as having 4 virtual CPUs. The two workers were busy about 95% of the time in 64 shard runs.

The gain is unknown: two threads on one core share its capacity, and some tests start their own processes.

## What to do

On a trial branch, run the full suite once with `-n logical` and once as it is, and compare time, memory and failures. Adopt it only if the slowest shard gets clearly faster and nothing new fails.

## Done when

- The numbers of both runs are recorded here, with a decision.

Size: S. Risk: memory (16 GB for four workers), and tests that depend on timing.

Source: `.scratch/performance-2026-12-22/README.md`.
