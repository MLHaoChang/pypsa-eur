<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 87 The EMT pack's load playback and chain record can be out of date when the pack is shown or downloaded

Status: ready-for-agent
Review: GK A
Blocked by: 50 (PR-2)
Size: S
Source: GK A (69) W6 on DC 50 PR-2, 2026-12-22

## Problem

A campus run writes its PSS/E and EMT packs once. Since DC 50 PR-2 the EMT packs carry the load windows of the project's load profile and smoothing runs and cite a study-chain record. Making those runs again, or a stage again, does not mark the campus run out of date, and the listing and the download say nothing.

## Evidence

- `psse_status.json` of a run holds what its packs used: `emt_playback.hires_digest`, `emt_playback.smoothing_digest`, `chain_record.stage` and `chain_record.fingerprint` (`pypsa-gui/backend/services/emt_playback.py`). `playback/windows.csv` holds the two digests as well.
- `campus_electrical_service.psse_bundles` (listing) and `psse_bundle_zip` (download) read neither.

## Proposed fix

DC 50 PR-3 does it: the listing and the download compare the stored digests and the chain fingerprint with the project's current ones (`services.emt_playback` already reads both) and say when the packs' playback or record is out of date, as the harmonic filter note does (`harmonic_filter_freshness`). A pack is still served.

## Acceptance criteria

- [ ] After the load profile or the smoothing run is made again on other inputs, the listing says that the packs' playback is out of date; the zip says it too.
- [ ] After the cited stage is run again, or its record is out of date, both say so.
- [ ] A run from before DC 50 PR-2, and a project that is not a data centre, says nothing.
