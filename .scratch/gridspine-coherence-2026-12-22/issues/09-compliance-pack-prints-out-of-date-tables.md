<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 09 The grid-compliance pack prints an out-of-date study without saying so

Status: ready-for-agent
Size: S
Review: GK A + GK B
Source: GridSpine coherence review 2026-12-22, master f11b1555
Evidence: CONFIRMED, re-run by the review for GC-08: `repro/E/test_e6.py`. GC-07 is READ-ONLY
Related: ../../walkthroughs/e2e-2026-12-22/dc-expert/issues/36 (the readiness rows)

## What

After the campus file and network changed, the study read stale, but the pack listed GC-08 as `present` with identical tables and no wording in the document or manifest. The pack is a submission document.

## Fix and acceptance

Give the sources an `out_of_date` state and print it in the caption and the manifest.

- [ ] Stale GC-07 and GC-08 sources are marked in the document and the manifest
- [ ] A fresh pack is unchanged

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/` or `.scratch/`.

`services/grid_compliance/ssti_source.py`, `judgment_source.py:70`, `pack.py:330`, `services/adequacy/grid_readiness.py:3385`
