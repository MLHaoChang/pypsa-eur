<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Catalogue follow-ups from exp-cat 01

Status: needs-info; partly done, checked 2026-12-30; left: The field-label check exists; the typed range-flag row, the untested name variants and the database search are still loose ends.
Type: task
Review: UX 32 + GK B
Source: exp-cat 01 (4) hand-off; issues 10 and 11 already exist (filed 2026-11-28 from the coordinator's follow-up lists)

## What is left

- Slice 03: a `FIELD_LABELS` parity test (UX 32) and a typed range-flag row model.
- #2064: 8 un-run tail mutants of `template_display_names`; hybrid-backup and `phases=` builds are untested.
- The database was not grepped for range flags.
- GK-accepted residual phrasings hit the range-flag `not_via_chat` entry.

## Comments

Triage 2026-12-01: four loose items without acceptance criteria; split into separate issues or drop. Note: two files numbered 12 in this folder.
