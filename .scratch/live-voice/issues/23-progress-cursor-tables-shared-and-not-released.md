<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Progress cursor tables: one bound for all sessions, and no release when a session ends

Status: needs-triage
Type: task
Found by: live-voice 11e (#2166), known limits GK B accepted at review (see `11-nonblocking-monitoring.md`, 2026-11-30).

## What is wrong

`harness/job_adapters.py` keeps two bounded in-memory tables for the progress stream's
queue-job recovery: the per-session watch list and `_SERVED`, the per-session cursor
floor.

1. `_SERVED` has one bound across all sessions. A session with many jobs can evict
   another session's floor. That reader may then be served a cursor at or below one it
   was served before. The client's per-job guard drops it, so nothing wrong is shown,
   but the server no longer keeps the guarantee by itself.
2. When a chat session ends, its watch and floor entries stay until they age out of the
   bounded tables.

## What done looks like

- A session's floor entries are evicted only by that session's own churn (a per-session
  share, as the watch list already has), with a test where a second session's churn
  leaves the first session's floor in place.
- Ending a chat session releases its watch and floor entries, with a test.
- Or: GK B rules both limits acceptable for good, and this issue closes as `wontfix`.

## Comments
