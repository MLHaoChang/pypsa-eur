<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 12 The campus draft drops or revives elements without listing them

Status: ready-for-agent
Size: M
Review: GK A
Source: GridSpine coherence review 2026-12-22, master f11b1555
Evidence: CONFIRMED: `repro/A/a3_campus.py`, `a4_more.py`, `repro/B/b3_draft.py`, `repro/D/t12_silent.py`
Related: `.scratch/grid-compliance/issues/01r` (the opposite direction)

## What

Not read and not in `skipped`: the Transformer component, shunts, a Store on an AC bus. A Link's AC output at `bus2` is described as "between non-electrical buses". Inactive elements are drafted live (fault level 34.3 against 21.2 kA with an inactive genset). When any Link touches the connection point, imports over Lines are not counted (10 MW read, 40 MW real). Shipped templates use Links and are not affected; every PSS/E and PowerFactory import is, because its transformers arrive as Transformers.

## Fix and acceptance

Slice 1: honour `active`, count every branch at the connection point, list everything not read, close the hourly balance or say by how much not. Slice 2: draft Transformers with their own x, r, taps and solved rating.

- [ ] An imported grid with transformers drafts and matches its source load flow (slice 2)
- [ ] Shipped templates draft byte-identical

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/` or `.scratch/`.

`gridspine/producers/campus.py:724-911, 1046-1053`
