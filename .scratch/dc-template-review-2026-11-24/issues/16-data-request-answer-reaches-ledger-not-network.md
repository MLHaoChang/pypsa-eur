<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 16 Data-request upload: an answer reaches the ledger but not the network

Status: needs-triage
Review: GK B
Blocked by: none
Size: S
Source: GK B (84) review of #2403 (DC 41), carried as non-blocking. Merged at ee252c02.
Confidentiality: SAGC-1. Generic engineering only.
Severity: minor

Paths are relative to `pypsa-gui/backend/`.

## Problem

An answer uploaded through the data-request workbook is written to the study-chain ledger (`eh_template.json`), but the network the model runs is not rebuilt from it. The Guided/Expert card then shows the client's value while a run still uses the earlier one.

## Done when

- Decide and record which is intended: rebuild or patch the network on upload, or mark the card row "in the ledger, not yet in the model" until the next rebuild.
- Whichever is chosen has a test that uploads a value and asserts what the card shows and what a run uses agree, or that the row says they do not.
- The harness-run and busy-lock refusals on upload stay as they are.
