<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 60 Gas genset priced from gas-engine rows, not the OCGT's

Status: needs-triage; partly done (#3357), checked 2026-12-30; left: Before/after results are reported only for the data centre example, not every moved template, and the UK, US and Canadian price sets still price the gas genset as a gas turbine.
Review: GK A
Blocked by: 42
Size: S
Source: follow-up from issue 42 (simple-cycle gas turbine), GK A (45) plan condition G10
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only.

## What

The defaults pack's `gas-genset.investment.*` rows (overnight cost, FOM, lifetime, efficiency) are technology-data v0.14.0's `OCGT` rows (DEA sheet 52, open cycle gas turbine). Issue 42 adds `scgt.investment.*` from the same sheet, so the "reciprocating gas genset" and the simple-cycle gas turbine candidate share one capex and one full-load efficiency and differ only by the turbine's unit-commitment terms (minimum load, start cost, no-load fuel). A reciprocating genset should be priced from a gas-engine source (for example technology-data's gas engine rows or the DEA gas engine sheet) in a new pack version, with the templates' before/after results stated.

## Acceptance

- The genset rows cite a gas-engine source with its currency year; the OCGT rows stay with the gas turbine.
- Every template the change moves is listed with before/after results; pinned packs stay byte-equal.
