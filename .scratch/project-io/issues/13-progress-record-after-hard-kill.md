<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 13 After a hard kill, the dispatch progress record stays and its elapsed time keeps growing

Status: done
Model: claude-opus-5-5
Review: GK A
Blocked by: none
Size: M
Source: follow-up from 08, GK A review of #1816 (follow-up 1).

## Problem

08 writes a live `progress.json` (bound to the run by the nonce in `progress.run`) and removes both in `Progress.close()`, which runs when the run ends, whether it finished or failed. A hard kill (SIGKILL, OOM, container reclaimed) skips `close()`. Both files stay, the nonces still match, and `status.py` keeps overlaying the record on the running stage, so `elapsed_s` (now − `stage_started_at`) keeps growing for a run that is dead.

## Acceptance criteria

- [x] A record whose run is no longer alive is not overlaid: either a liveness bound (for example `updated_at` older than a stated limit while no queue job holds the project) or a check that the worker is alive.
- [x] A test leaves a record with a matching nonce and no live run, and the status shows no growing elapsed time.

## Likely files

`gridspine/drivers/status.py` (`_live_record`), `gridspine/drivers/progress.py`, the gridspine queue job in `pypsa-gui/backend`.

## Comments

GK A (52), plan GO with conditions (recorded verbatim):

R1. One writer at a time. Tick writes and heartbeat writes serialise on one lock in Progress. The heartbeat rebuilds the body from Progress's current state under that lock, never from a body cached at an earlier beat, so a beat can never roll the counts back past a tick. Every write is atomic (temp file plus os.replace). Test: a tick and a beat racing (beat forced between tick state and write) leave the newer counts on disk.
R2. Close vs beat. close() sets the closed flag under the same lock, stops and joins the thread (bounded), then removes the record. A beat checks the flag under the lock before writing, so no record ever re-appears after close. Test: after close(), wait more than 2 beats (monkeypatched small) and the record is still absent and the thread dead.
R3. A failed write does not stop the heartbeat. A transient failure (disk briefly full, a permission blip) would otherwise make a live long run read dead after 300 s. Log it, keep beating, and stop only on close or collection. Test: one write raises, and the next beat writes.
R4. Reader validation in `_live_record`. `updated_at` must be a finite real number: bool, NaN, inf and strings mean not overlaid (GK A (48) bool-as-int). A value more than STALE_AFTER_S in the future (a clock step) is also not overlaid. Pin the bound with literals, 299 s overlaid and 301 s not, never via the constant (GK A (33)).
R5. A stale record never yields elapsed_s or any live-only field. If the payload has a field the UI reads as "live" (a running timer, an ETA), check that it is absent too, and grep the backend and frontend readers of the overlay and list them in the body. The backend is unchanged, so confirm that no backend reader caches the overlay past its read.
R6. Weakref: when the Progress is collected without close, the thread exits within one beat, and the record is left for the bound to age out. Test that with gc.collect().
R7. Mutants on progress.py and status.py with the survivors listed. Keep the thread tests deterministic: event or condition based with a monkeypatched HEARTBEAT_S, never sleeps that count on timing.
