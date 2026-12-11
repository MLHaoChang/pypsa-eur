<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# UX items carried from UX (42)'s reviews of #2415 and #2444

Status: done
Type: polish (UI, assets)
Review: UX
Found by: UX (42), carried forward; ticketed by the coordinator 2026-12-09.

## Items

- Link editor (#2415): `efficiency2` shows as 100 % when the link has no `bus2`. Hide the field when `bus2` is empty.
- View-only badge (#2444): it uses the warn tone; view-only is a state, not a warning, so use the neutral tone.
- Screenshots (#2444): `*.small.small.png` duplicates were committed; remove them.

## Resolution

View-only badge (already the neutral tone on master) and the `*.small.small.png` duplicates (none tracked on master) were done before this issue was picked up. `efficiency2`..`4` now hide until the matching bus is set (`catalogue/fieldConditions.ts`).
