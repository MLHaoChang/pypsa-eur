<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 68 — DC IT-load edit: two wording nits

Status: done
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

## Outcome

Part 2 done (read-only project: no Save note, the card's read-only line already says why). Part 1 not reproducible on master e8c9bfe0: no "site peak (IT load × PUE)" string exists in backend or frontend. The over-cap refusal is `eh_templates.py:1359` ("the {period} peak is N MW … above {describe(row)}") with `describe()` at `services/adequacy/site_peak.py:545`; neither names a PUE formula. No backend change, no GK B round (coordinator decision).
