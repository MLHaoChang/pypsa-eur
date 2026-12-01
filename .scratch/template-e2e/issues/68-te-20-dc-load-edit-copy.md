<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 68 — DC IT-load edit: two wording nits

Status: ready-for-agent
Model: claude-sonnet-5-5
Review: UX + GK B
Blocked by: none
Size: S
Impact: low
Templates: eh_datacenter(+staged) (DC set-up, IT load edit)
Found by: UX 36 review of #2162 (te 20 slice 1), 2026-11-30; not blocking

## What

1. The over-cap refusal names the limit as "site peak (IT load × PUE)", which reads as a formula, not as words.
2. On a read-only project the greyed Save button still carries "Rewrites… Undo restores it.", which describes an action the viewer cannot take.

## Suggested fix

1. Say the limit in words, for example "the site's peak draw (IT load times PUE)", with GK B's wording pass on backend strings.
2. On a read-only project, drop the rewrite/undo sentence or replace it with the read-only reason.
