<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Raw-names follow-ups from te 05

Status: in-progress (PR 1: items 2-4, claude/te-53-raw-names-scan; PR 2: Campus YAML form editor)
Model: claude-sonnet-5-5
Review: UX
Blocked by: none
Size: M
Type: task
Source: te 05 hand-off (filed 2026-11-28 from the coordinator's follow-up lists)

## What is left

- A YAML form editor for the Campus YAML case (the raw-names scan cannot reach a free-text YAML editor).
- About 40 allow-listed rows in the raw-names scan belong to expert-catalogue 03 (comment added there).
- A rendered-panel scan: today's scan reads source strings, not what a panel renders.
- Alias roles: roles that share a display name need an alias rule.

## Comments

- 2026-12-12, PR 1: the 38 allow rows are reworded in source and deleted (`uiCopyGuard.allow.json` is `[]`); `renderedFindings` scans a rendered panel (Period economics first; the rendered scan caught a literal `{carrier}` in a `<code>` tag); `roleNameProblems` / `ROLE_ALIASES` in `plainNames.ts` is the alias rule. The Campus YAML form editor is the second PR.
