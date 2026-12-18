<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 20 UI text: engine keys in the import preview, straight quotes around names

Status: done
Model: claude-sonnet-5-5
Review: UX
Size: S
Source: UX (47) on project-io 05 S3 / #2664; `docs/agents/review-ux.md` (Wording and layout)

## Problem

1. The model-import preview's Assumed row showed the engine key `marginal_cost` where the field's label belongs.
2. “Delete 'Alpha'?” (ScenariosPanel, ProjectCardMenu) used straight quotes around a name, the repr style the review rules forbid.
3. The same `'${name}'` pattern appeared in many other toasts, dialogs and tooltips.

## Acceptance criteria

- [x] Assumed rows, and suggestion rows in the import preview, show the catalogue's field label for any engine key (`parameterWord`, tested); text that is not a key is kept as given.
- [x] The two delete confirmations use curly quotes “…”, and their tests follow.
- [x] Other user-visible `'${…}'` strings in `pypsa-gui/frontend/src` use curly quotes.

## Left as it was

- Lines passed to `appLog`, `console.*` and the import `logLine`: log text, not a UI string.
- `throw new Error` in `utils/assetTypes.ts`: a developer check at load time.
- `utils/projectActions.ts`: file of open PR #2671 (its only matches are log lines anyway).
- Site 3D files: owned by open PRs.
