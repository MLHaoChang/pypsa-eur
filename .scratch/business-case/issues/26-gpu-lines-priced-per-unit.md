<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 26 A GPU line is priced "EUR per unit"

Status: needs-triage
Review: UX
Size: S
Source: UX (49), seen in DC COH 19b (2)'s shots (.scratch/dc-template-coherence-2026-12-10/19b/shots/)

## What

The GPU-cloud preset's IT hardware line counts "GPUs added" but its price reads "35402 EUR per unit", while its note says "Price per GPU". There is no GPU unit token: adding one reaches the unit enum, the defaults pack's typed units and the `gpus_added` reader's unit (C5 unit guard), so DC COH 19b kept "unit".

## Acceptance

- The line reads "EUR per GPU" (a `GPU` unit token with the word "GPU" in `businessCaseModel.ts` units), with the pack, reader and unit guard updated.
- Guided and Expert shots of the line.
