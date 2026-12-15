<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 06b Expert settings route for the sub-second load

Status: in-progress
Review: GK B
Blocked by: 06-synthetic-sub-second-dc-load.md
Size: S
Source: DC chain 06 skipped follow-up, accepted by GK A at plan review (2026-12-03)
Confidentiality: SAGC-1. Public grid codes and generic engineering only.

## What

Issue 06 ships `models/dc_hires_spec.HiresLoadSettings` (resolution, seed, windows and shape terms) and `services/dc_hires_load` (`generate_windows`, `store_windows`, `load_windows`), but no route or Expert form. Expose the settings on the Expert surface ("Resolution, seed and window settings") with a route that generates and stores the windows for a project, and reads them back through `load_windows` with the current `inputs_digest`, so a stale run shows as stale.

## Acceptance

- A route accepts `HiresLoadSettings` (seed required) and stores a run under `<project>/dc_hires/`
- The read route answers "stale" when the spec or settings changed since the run
- Route-parity and write-lock fragments as the steward skill lists
- 06b must also add the "Generate the load profile" button and the Expert edit controls (which mark the run out of date) to the 09 `LoadSmoothingCard` (coordinator decision 2026-12-15; 09 ships the card read-only).
- When Generate lands, restore the stale lines to "…Run again to see the figures." (rule ag) and give not-run its action sentence and button (UX 49, on #2737).
- Follow-up from 09: the backend 409 messages (`STALE_WORDS`, `NONE_WORDS` in `services/solver/load_smoothing_view.py`) still say "Run again…". The card does not show them; align them when Generate lands.
- Follow-up from 09: the Expert surface does not show the workload mix, because it lives in the load spec, not the 06 or 07 settings. Show it once the settings route exposes the spec.
- Follow-up from 09: the Expert "load series" download is the thinned series (at most 2000 points a window), not the full-resolution one. Offer a full-resolution download if users need it.

## Comments

Plan GO by GK B (98), 2026-12-15. PR1 (backend): settings routes, Generate, currency from the project's inputs. PR2 (card): Generate button, Expert edits, stale and not-run lines, workload mix; blocked by 07c so no edit control ships before compare agrees with the view. The 409 wording (`STALE_WORDS`, `NONE_WORDS`) already says "Run again…" / "Generate it…" and stands now that Generate exists. The full-resolution download is filed as 06e.
