<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 49 Read-back judgments for system events

Status: ready-for-agent
Model: claude-opus-5-5
Model tier: opus
Review: GK A
Blocked by: 47, ../../grid-compliance/issues/27-psse-pack-readback.md
Size: M
Wave: W5
Source: DC study-chain gap assessment (owner, 2026-12-03); owner decision DC-CHAIN-ADD-1
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

The read-back (`gridspine/readback`, GC-27, merged) gets judges for the system cases of issue 47:

- frequency nadir, rate of change of frequency and settling time;
- rotor angle: maximum angle separation and swing damping ratio;
- voltage recovery after load and unit events;
- EMT oscillation: band energy and damping.

Limits come from the study-basis record (issue 40) where it has them, and from public grid codes otherwise.

## Acceptance

- Hand-made result files for a pass and a fail give the expected verdicts (tests)
- Nadir and RoCoF match a closed-form swing example
- Damping ratio matches a known decaying sinusoid
- A missing channel is reported, not scored as a pass
- Existing judges stay green

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

`gridspine/readback/judge.py`, `benchmark.py`, `channels.py`

## Guided / Expert surfaces

- Expert: judgment table with margin per case
- Guided: verdict sentence per event

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).
