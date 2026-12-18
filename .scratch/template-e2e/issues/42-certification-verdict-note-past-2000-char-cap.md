<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 42 The `certification_verdict` note can run past the 2000-character cap

Status: done
Model: claude-opus-5-5
Review: GK A
Blocked by: none
Size: S
Source: GK A nit on #1927

## What

`certification_verdict` returns a `(verdict, note)` pair, and `bounded_verdict` in `critical_feeders` can append more text to the note. With many critical feeders the note can run past 2000 characters. The adequacy text cap is `MAX_TEXT_LEN = 2000` (`pypsa-gui/backend/services/adequacy/worksheet.py:35`, `asset_health.py:49`). On master 7677384a2 I found no check or trim on the verdict note. Confirm which cap #1927 meant, then trim or fold the note at that cap and add a test with many feeders.

## Where

`pypsa-gui/backend/services/adequacy/eh_study.py` (`certification_verdict`, line 463; its caller near line 611) and `pypsa-gui/backend/services/adequacy/critical_feeders.py` (`bounded_verdict`).

## Done (2026-12-11, branch claude/te-42-verdict-past-draws-cap)

- The cap #1927 meant is the MC's 2000-draw cap (`mc.MAX_DRAWS`), not the text length (GK A (50) confirmed). Nothing caps the note's length on output.
- `certification_verdict`'s below-floor note now ends "even 2000 draws (the most allowed) could not resolve it" when the fewest draws exceed `mc.MAX_DRAWS`; the figure comes from `MAX_DRAWS`. The ≤cap and zero-target texts and `bounded_verdict` are unchanged.
- Tests: `tests/test_energy_hub_certify.py` (past the cap, the 2000/2001 boundary), `tests/test_adequacy_critical_feeders_compose.py` (the chained sentence pinned whole).
