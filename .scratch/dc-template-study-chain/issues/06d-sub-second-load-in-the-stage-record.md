<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 06d Sub-second load in the stage record

Status: needs-triage
Review: GK A
Blocked by: 06-synthetic-sub-second-dc-load.md, 01-stage-record-and-chain-spine.md
Size: S
Source: DC chain 06 skipped follow-up, accepted by GK A at plan review (2026-12-03)
Confidentiality: SAGC-1. Public grid codes and generic engineering only.

## What

Stage 2 of the chain hands the synthetic sub-second series to 07 (smoothing) and 09 (views). Once the stage record (01) lands, record the 06 run in it: the manifest path, the inputs digest, the seed and the event hours, so a downstream stage reads a stale run as stale.

## Acceptance

- The stage-2 record names the 06 run and its digest; a changed spec marks it stale
