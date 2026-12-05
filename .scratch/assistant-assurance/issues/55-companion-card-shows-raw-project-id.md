<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Companion card header shows the raw project id

Status: ready-for-agent
Review: UX
Blocked by: none
Size: S
Type: task
From: UX (41)'s OK on #2387 (AA 54), follow-up, not blocking.

## Problem

The companion card's header line reads "Project: 7b0cf8f3-…" (`CompanionOutcome.tsx`, `answer.project_id`). That is a raw id in a user row, which breaks #1332 (no ids in user rows).

## Scope

Show the project's name instead of its id (fall back to no project line when the name is unknown). Shots in light and dark.
