<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 75 Persist the intent comparison record

Status: needs-triage
Review: GK B
Blocked by: 19
Size: M
Source: coordinator ruling on DC 19 PR 2 (persist or recompute the BESS requirement table)
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only.

## What

The intent comparison's job record (`services/compare/intent_jobs.py`) lives in memory, so a server restart loses it. With it go the BESS requirement table per intent (DC 19, `GET /api/projects/{name}/bess-requirement`, `get_bess_requirement`), the rows the comparison card polls, and the record a control-settings pick (`chosen_sheet.choose`) reads. Today the route answers `null`, and the chat tool answers no_data with "no intent comparison in this server session".

Persist the whole record (rows, inputs, fingerprint, sidecar digests, the stage-4 sources digest) in the project directory when the job finishes, and read it back when memory holds none. A table cannot be recomputed on read, because it needs the loop's solved sizes.

## Acceptance

- After a restart, the route, the polled comparison and a pick read the last finished comparison. The route's response shape is unchanged.
- The write goes through the project's write path: lock policy and write-surface fragments, view-only refused.
- `out_of_date` is unchanged: a persisted record is judged against the current network, sidecars and stage-4 sources.
- The no_data sentence changes only when nothing is stored.
