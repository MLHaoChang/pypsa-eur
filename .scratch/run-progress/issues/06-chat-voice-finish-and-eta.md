<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Slice 6: finish line in chat and voice; the estimate in the assistant's status tools

Status: done; PR A (#2167, the estimate in the status tools) and PR B (the chat and voice finish line, the ETA words on the tool row) merged
Type: task
Blocked by: none by code: #1550 and #1556 are merged and slices 01 (estimate route), 02, 02b and 03 are done. The clause "live-voice issue 11 owner agrees" has no owner-decisions.md row.

Spec: [../spec.md](../spec.md) §5 and §6 slice 6.

- When a run ends, chat appends one neutral line with the toast's words (no
  model turn); an active voice session says it once when idle.
- The assistant reads the run estimate (`GET /api/simulation/queue/{job_id}/estimate`,
  `services/run_estimate.py`) through `wait_for_job` and the status tools, not
  a new route tool. Until then the route's chat disposition is held by this
  issue (route parity `held-by-spec`).
- GK B 62 terms (issue 01 comments, (b)): the estimate and its basis after the
  verified-outcome block (#927 ordering); unknown stated as unknown, never 0 or
  blank; the ETA never changes poll intervals, timeouts or job state; the
  spoken line bounded like the other voice echoes; tool-schema, inventory and
  route-parity checks run. Its own plan to GK B.

## Audit (2026-11-28)

- 2026-11-28 audit: `services/run_estimate.py` and `GET /api/simulation/queue/{job_id}/estimate` are on master; no chat line, voice line or `wait_for_job` estimate exists yet. Question for the owner: may this slice start while live-voice 11's residual (queue/GridSpine families, D-I2, D-C1) is open? (1) Yes, it touches only the finish line and the status tools (Recommended); (2) wait for live-voice 11 to close. On option 1 set the Status to `ready-for-agent`, model opus, plan to GK B first (the GK B 62 terms above).

## Comments

- 2026-11-30: GK B (76) plan GO with changes: two PRs. PR A (backend): `run_estimate.for_queue_job` is the one source of the estimate route and of `wait_for_job` / `solve_queue_list` (`workflow_tools.queue_estimate`); only the open project's jobs read history; a failing read is logged and reads unknown with its reason; the list reads history once per (project, kind). The route's `held-by-spec` declaration is retired (a `service_matches` fragment now classifies it as served by `wait_for_job`). PR B (frontend, UX 35): the chat line and the voice line, after PR A merges.
- 2026-11-30: PR B (frontend, UX 36 GO 1–7): `components/runStatus/runChatLine.ts` appends the toast's `noticeText` as one muted system line when a notice is pushed (after the one-tab claim; no away summary, no replay) and speaks it once through the speech cleaner when a voice session is on; `RunEstimateLine.tsx` shows `estimate.words` and `estimate.basis` under the `wait_for_job` / `solve_queue_list` row. GK B 76 asks: (a) `etaText` under a minute; (b) the estimate route moves from the `log_feeds` row to a `served_by_tool: wait_for_job` fragment. Shots: `../shots-06/`.
