<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 17 Later checks and exports use the campus from before reinforcement

Status: needs-triage
Size: S (label) / L (rerun)
Review: GK A
Source: GridSpine coherence review 2026-12-22, master f11b1555
Evidence: CONFIRMED for short circuit: `repro/B/test_b4.py`. The other readers are READ-ONLY
Related: ../../walkthroughs/e2e-2026-12-22/dc-expert/issues/07 (the schedule against the purchase) is being fixed by the Expert audit session

## What

The investment step writes `campus_invested.yaml`, and nothing reads it back. Island short circuit, frequency, strength, SSTI, harmonics and both export packs use the transformers from before the purchase. IT-bus fault level on the template: 19.4 against 20.5 kA.

## Fix and acceptance

Label the affected outputs "before reinforcement" now. Then run the later screens and the packs on the invested campus.

- [ ] Every later output names which campus it used

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/` or `.scratch/`.

`services/campus_electrical_service.py:2700`, `gridspine/drivers/campus_study.py:1045`
