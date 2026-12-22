# Reuse the network hash within one request or evidence capture

Status: needs-triage
Type: task

To say whether results are current, the app copies and hashes the whole network (`services/workflow_tools.py`, `_walk_digests`). One request does this up to 43 times, and one solve 24 times, on a network that has not changed in between.

## Measured, with trial patches

| | Before | After |
| --- | --- | --- |
| Job, 600 components | 40-42 s | 15 s |
| Job, 150 components | 11-12 s | 6 s |
| Workbook options, staged hydrogen | 3.8 s | 1.0 s |
| Workbook options, data centre | 2.5 s | 0.4 s |
| Evidence hash, staged hydrogen | 3.7 s | 1.8 s |
| Result reads, staged microgrid | 8.0 s | 6.1 s |
| Report build, staged microgrid | about 4.5 s | 2.6 s |

The template runs had identical results and the API response bodies were identical. The evidence files of the 150- and 600-component jobs were not compared.

`one_input_walk()` already does this for one pair of reads. Its guard compares shapes only, so it cannot see a value edited in place. Used more widely as it is, it could show stale results as current.

## Options (decided, see below)

1. **Reuse only within one request or capture, while holding the network's lock or checking its revision (recommended).** An edit can never fall inside the reuse.
2. Keep the hash across requests until the revision changes. Faster still, but every write path has to raise the revision, and one that forgets shows stale results as current.
3. Leave it as it is.

## Done when

- The hashes and saved evidence files are identical with and without reuse.
- A test edits a value in place at each point where reuse could span it, and sees the results marked out of date.

Size: M. Reviewer: GK B.

Source: `.scratch/performance-2026-12-22/README.md`.

## Comments

2026-12-22, owner decision FINGERPRINT-1: option 1. Reuse only within one request or one evidence capture.
