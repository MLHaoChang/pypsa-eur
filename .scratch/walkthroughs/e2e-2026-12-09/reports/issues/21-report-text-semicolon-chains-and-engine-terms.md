<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Report text: "; " chains, engine terms and "not established — …"

Status: needs-triage (rechecked 2026-12-22: still present in part (read in code))
Review: UX
Size: S
Source: UX 2 (1) on #2535 (seen in the PDF shot `reports/shots/report-caveat-lines.small.png`)
Confidentiality: SAGC-1. Generic engineering only.

## What

Older report text still reads as engine output:

- "; " chains inside one sentence;
- engine terms: `single_period`, `strong_grid`, "class-B Link", "Pack hash" and "Assumptions hash";
- a table cell "not established — LCOH skipped…" (the headline LCOH cell keeps its em dash).

The full list is in UX 2 (1)'s comment on #2535.

## Where

`services/reports/evidence.py` (`_eh_disclosures`, `_not_established`, the headline cells) and the report fixtures that pin them. These lines feed `evidence_hash`, so changing them at collection moves every stored report's hash (MASTER-FIXTURE-IMMUTABLE-1): change them at assembly, as `_plain_line` does, or get an owner decision first.

## Why it matters

The client report should read as sentences, not as the engine's field names.
