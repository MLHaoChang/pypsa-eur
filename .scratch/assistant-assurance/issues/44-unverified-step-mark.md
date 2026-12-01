<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Task step mark for "done, not checked"

Status: ready-for-agent
Model: claude-sonnet-5-5
Review: UX + GK B
Blocked by: none
Size: M
Type: task
Source: issue 11 S2 (UX 36 deferred the step-level mark when it gave the S2 plan its GO)

## What is left

Issue 11 S2 marks a chat tool line "Done, not checked" (Guided) or "(done, not checked)" (Expert) when the tool's outcome is `unverified`, and the task view (`assistant_tasks._view`) carries `verified: false`, `unverified_steps` and a `verification` sentence. The task's step list in the frontend does not yet show which steps are unverified: a completed step whose tool has no independent read-back looks the same as a checked one.

Show that on each such step, with the same words and tooltip as the chat line (`activityWords.ts`, `TOOL_OUTCOME_TITLES`). Before building, tell UX 36 where the mark sits in the task panel, and take Guided and Expert shots.
