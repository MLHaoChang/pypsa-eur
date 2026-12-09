<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 73 — Study panel "Levers" heading vs the glossary term

Status: needs-triage
Review: UX
Blocked by: none
Size: S
Type: task
From: UX (42)'s review of #2406 (te 66), follow-up, not blocking.

## Problem

The Expert Grid study panel's row heading reads "Levers" (`EhReferenceDesignPanel.tsx`). `pypsa-gui/CONTEXT.md` lists "lever" under _Avoid_ and prefers "Driver", though a Driver there means a Key parameter tested for robustness, so check that the meaning fits before renaming.
