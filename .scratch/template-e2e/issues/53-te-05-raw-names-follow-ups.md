<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Raw-names follow-ups from te 05

Status: done (#2631 items 2-4; PR 2: Campus YAML form editor, claude/te-53-campus-yaml-form)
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

- 2026-12-13, PR 2: the Campus file panel has a Form/Text switch (`CampusFileForm.tsx`, `yaml@2.6.1` per YAML-DEP-1). Saving from the form rewrites the YAML, so comments in a hand-written file are lost; the Text view keeps the file as typed. The form reads a `{value, source}` number as a value plus a source choice. `roleNameProblems` now accepts a declared alias in either order.
