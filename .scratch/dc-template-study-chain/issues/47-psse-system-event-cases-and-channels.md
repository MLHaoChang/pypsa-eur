<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 47 PSS/E system-event cases and channels

Status: ready-for-agent
Model: claude-opus-5-5
Model tier: opus
Review: GK A
Blocked by: 07, 26
Size: L
Wave: W4
Source: DC study-chain gap assessment (owner, 2026-12-03); owner decision DC-CHAIN-ADD-1
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

Today the PSS/E pack tests plant compliance at the point of connection. A data-centre microgrid also needs system events. Add these event types to the script writer, each with its own dispatch-point case file:

- unit trip and BESS trip;
- load step and sub-second load playback (from 06 and 07);
- islanding by opening the connection branch;
- internal bus faults with clearing.

Add output channels for machine angle and speed, electrical and mechanical power, field voltage, bus frequency, and BESS P and Q.

## Acceptance

- Each event type produces a script that compiles (syntax test) and a case with its dispatch point
- Channel lists match the contract and appear in `manifest.json`
- A load-playback case reads the series from issue 07 and the file hash is in the manifest
- Existing battery cases are unchanged (golden test)
- Packs carry the chain fingerprint

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

`gridspine/handoff/psspy_scripts.py` (`EVENT_CALLS`, `CHANNEL_CALLS`), `test_battery.py`, `psse_pack.py`

## Guided / Expert surfaces

- Guided: not shown; case list reaches Guided through issue 28
- Expert: event list and channel list in the case view

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).
