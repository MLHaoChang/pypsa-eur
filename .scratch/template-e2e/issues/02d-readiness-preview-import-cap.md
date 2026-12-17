<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 02d — The Energy Hub readiness preview still assumes the 50 MW pack cap

Status: done
Model: claude-opus-5-5
Review: GK A
Blocked by: 02c (#1772, merged)
Size: S

Raised by GK A 32 on #1772 (02c). Follow-up to 02c.

## Problem

After 02c, a weak-grid study started from chat or `POST /api/results/eh_study` runs on the
network's connection limit. `GET /eh_readiness` without an import cap still previews the
pack's 50 MW constant, so the preview can disagree with the study it precedes.

## Wanted

- The readiness preview takes the network's connection limit as the study does
  (`flow_service.import_capacity`), or says plainly that the network fixes none.
- A test that a 45 MW network previews 45 MW, by route and by chat if chat reaches it.

## Notes

Out of scope for 02c by its plan. Engine-adjacent (`eh_study_runner` area): plan to GK A.

## Plan verdict (GK A 57): GO, with conditions

The behaviour change is approved: a weak-grid preview on a network that fixes no
limit 422s with the study's own CAP_* sentence.

- P1, one source: `eh_study_runner.network_import_overrides` holds the refusals
  and the fill; `_with_network_import_cap` and the route both call it, then build
  the pack through `apply_pack_overrides(..., raise_http=True)`. The study tests
  (`test_eh_study_import_cap`, `test_import_capacity_p_max_pu`) pass unedited.
- P2, the pack and not only the label: the 45 MW preview shows 45 wherever the
  readiness reads the cap, or the PR body says nothing reads it beyond the echo.
- P3, the gate: the route fills on exactly the study's condition
  (`pack.import_overlay.import_p_nom_mw is not None`); strong_grid's whole
  response stays master's, pinned by a whole-dict comparison.
- P4, the snapshot: `import_capacity` reads the private snapshot the preview is
  built from; `import_capacity` still takes no PyPSAService lock.
- P5, chat: `get_eh_readiness` passes the 422s through with an existing error
  kind; chat tests for the no-limit and mismatched-cap refusals; the catalogue
  description names the import-cap refusal; `test_tool_error_kind_manifest` and
  the inventory `--check` pass at the head.
- P6, frontend: no UX review unless a frontend file changes.
- P7: mutants on the extracted function and the route hook, table in the PR body.
