<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Upload the TSO contingency list: UI on the campus planning screen

Status: ready-for-agent
Model: claude-sonnet-5-5
Review: UX + GK B
Blocked by: GC-26 (the route)
Size: S
Type: task
Source: GC-26 plan (GK A2 (11) answer A: the UI control is a follow-up, one reviewer area per PR)

## What is left

GC-26 added `PUT/GET/DELETE /api/campus-electrical/{name}/contingency-list` (one `.con`, with its
`.conmap.csv` when the `.con` is marked, or one `.csv`) and the planning row's note. No screen calls the
route yet.

- An upload control beside the planning-criteria row (Grid readiness, connection): file, optional label
  map, remove. It shows the stored list's name and upload date.
- After upload, the report: matched count, and each unmatched or unsupported element with its line number
  and `reason_text`, so the user can fix the list before the run.
- Refusals show the route's `message` (it names the field and the next step); a 409 `campus_contingency_list_unreadable`
  offers remove.
- After an upload or removal the planning row reads "out of date" until the campus study reruns: say so
  beside the control.

## Done when

- A user uploads a list with one unmatched branch and sees its line and reason before running, then sees
  the same element on the planning row after the run.
