<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 51 Report: RAM basis, recommendations and deliverable-safe check

Status: ready-for-agent
Model: claude-sonnet-5-5
Model tier: sonnet
Review: GK B
Blocked by: 33
Size: M
Wave: W5
Source: DC study-chain gap assessment (owner, 2026-12-03); owner decision DC-CHAIN-ADD-1
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

Three report additions:

- a RAM-basis appendix: the method, workflow, interfaces and assumptions of the reliability work;
- a structured recommendations chapter: findings, ranked actions and open items, with numbers from the number audit;
- a check that no source code, scripts or detailed formulations reach the PDF.

## Acceptance

- The appendix appears in the template report and lists every RAM input and its source
- Recommendations cite only audited numbers (number-audit test)
- A report seeded with a code block or a formula fails the check with the offending section
- The check passes on the template report
- Existing chapter tests stay green

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

`services/reports/chapters.py`, `templates.py`, `number_audit.py`, `generator.py`

## Guided / Expert surfaces

- Guided: the chapters appear in the report list
- Expert: chapter selection and the check result

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).
