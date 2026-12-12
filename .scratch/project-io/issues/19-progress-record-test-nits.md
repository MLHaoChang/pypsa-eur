<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 19 Test nits in the progress-record tests

Status: done
Model: claude-sonnet-5-5
Review: GK A
Blocked by: none
Size: XS
Source: GK A (53), optional nits from the project-io 13 review.

## Acceptance criteria

- [x] `_WatchedLock.blocked_or_done` has a deadline.
- [x] The race tests assert `not other[0].is_alive()` after the join.
- [x] `test_a_beat_during_a_tick_writes_the_newer_counts` is renamed to say what it pins.
- [x] The duplicated predicate in `blocked_or_done` is written once, and the heartbeat loop logs its traceback once per failure streak (re-armed on success).

## Likely files

`tests/gridspine/test_study_progress_record.py`.

## Added by review (GK A 53)

- [x] `status.py` treats `progress.{run,json}.<rand>.tmp` (a kill mid-write) as part of the pair (project-io 14).
