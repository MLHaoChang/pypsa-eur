<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 66 — Grid study Levers row shows raw keys

Status: ready-for-agent
Model: claude-sonnet-5-5
Review: UX
Blocked by: none
Size: S
Impact: low
Templates: all Energy Hub templates (Expert Grid study panel)
Found by: UX 35 review of #2160 (te 20 slice 3), 2026-11-30; pre-existing

## What

The Levers row in the Expert Grid study panel (`EhReferenceDesignPanel.tsx`) labels its selects with the raw keys `storage_duration`, `import_cap`, `import_energy` and `redundancy`.

## Suggested fix

Use plain names, for example "Storage duration", "Import cap", "Import energy" and "Redundancy". Use the glossary terms where they exist.
