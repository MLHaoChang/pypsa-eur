<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 18 A read view of a project's import report

Status: needs-triage
Model: claude-sonnet-5-5
Review: GK B + UX
Blocked by: 05 S2
Size: S
Source: UX (46) on the project-io 05 S2 plan, note 6 (2026-12-12)

## Problem

A model import stores `import_report.json` in the new project: what was not carried, what was assumed, which suggestions were applied (with the values they replaced) and which were skipped. Nothing in the app shows it after the project is created; only the file and the create-time toast ("Project created · N suggestions applied") say what happened.

## Acceptance criteria

- [ ] An imported project shows its import report read-only, in the preview's plain words: Not carried, Assumed, Applied (suggested) with old → new values, and Suggestions skipped.
- [ ] A project that was not imported from a model shows nothing extra.

## Comments
