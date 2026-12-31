<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 24 The shared Load type is labelled "Data hall" on non-DC sites

Status: needs-triage; partly done (#3260), checked 2026-12-30; left: The Guided and Expert screenshots of a non-data-centre legend were not found.
Review: UX
Size: S
Source: UX (48) follow-up from the review of #2681 (Site 3D legend)

## What

`utils/assetTypes.ts:136` gives the `load` asset type the label "Data hall", and it matches plain Loads as well as data-centre Links. Site legends and lists on hospital, campus and microgrid sites therefore call an ordinary load a data hall.

## Acceptance

- The label reads "Data hall" only for the data-centre match and a plain word (e.g. "Load") elsewhere, or the type is split.
- A test covers a non-DC site; Guided and Expert shots of one non-DC legend.
