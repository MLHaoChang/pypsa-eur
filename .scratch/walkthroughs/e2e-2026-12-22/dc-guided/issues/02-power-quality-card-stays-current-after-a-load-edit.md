<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Power-quality card says "Recorded: matches the current inputs" after the IT load changed

Status: ready-for-agent
Severity: major
Area: E2E 1, data centre, Guided (2026-12-22)

## What happened

Loads & demand on `eh_datacenter`: generate the load profile, Record check, set IT load 36 to 30 MW, Save. The browser sends no new power-quality GET. The card keeps "Pst 3.74" as worst limit and "Recorded". The API at that moment: `record_state` stale, `windows_state` stale, worst = harmonic current 5.46 % against 2 %.

## Cause

`powerQualityKey` (`api/studyChain.ts`) is in neither `ALL_NETWORK_KEYS` (`utils/projectActions.ts`) nor `COMPONENT_QUERY_ROOTS` (`utils/assetWrite.ts`), so no asset or load write refreshes it.

## Suggested fix

Add the key to those invalidations. Check that a write in flight does not turn the refetch into issue 03.
