<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 15 Data-request workbook: `sheet_of` matches substrings

Status: needs-triage
Review: GK B
Blocked by: none
Size: S
Source: GK B (84) review of #2403 (DC 41), carried as non-blocking. Merged at ee252c02.
Confidentiality: SAGC-1. Generic engineering only.
Severity: minor

Paths are relative to `pypsa-gui/backend/`.

## Problem

`services/study_chain/data_request.py` `sheet_of` puts a ledger row on an asset-class sheet by testing words as substrings of the row's entity, item, label and key text. A short word such as `ups`, `pue` or `load` can match inside a longer, unrelated word, so a row lands on the wrong sheet (for example a row whose text merely contains "ups" goes to the battery sheet).

## Done when

- `sheet_of` matches whole words (or an explicit key list), not substrings, for the short tokens.
- A test lists rows whose text contains those tokens inside another word and pins the sheet each lands on.
- The per-class sheet routing in the workbook tests is unchanged for rows that match on a whole word.
