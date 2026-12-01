<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 65 — Grid study pack fields: show the pack's own values

Status: ready-for-agent
Model: claude-sonnet-5-5
Review: UX + GK B
Blocked by: none
Size: M
Impact: low
Templates: all Energy Hub templates (Expert Grid study panel)
Found by: UX 35 review of #2160 (te 20 slice 3), 2026-11-30

## What

In the Expert Grid study panel (`EhReferenceDesignPanel.tsx`), a blank pack field shows an Assumed chip. Only Budget (LP solves) shows the pack's real value as its placeholder ("30 solves"). Import cap, import energy, MC seed, DSR buses and the four lever selects show the word "pack value", because the client does not have those values.

## Suggested fix

Send the archetype pack's own values with their units to the panel (from the readiness read, or a small pack-defaults read), so each placeholder shows the real figure and unit, for example "40 MW".
