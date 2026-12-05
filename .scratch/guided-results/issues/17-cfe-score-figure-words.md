<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 17 The CFE score has no figure_words entry

Status: ready-for-agent
Review: UX
Source: UX review of PR #2394 (guided-results 08).

## Problem

`ContractsRevenueTab.tsx` hard-codes `CFE_LABEL` ("Carbon-free energy (CFE) score") because `backend/services/figure_words.json` has no CFE entry.

## Fix

Add the entry to `figure_words.json` (name, unit, hint) and read it through `utils/figureWords.ts`; keep the two copies in step per that file's parity test.
