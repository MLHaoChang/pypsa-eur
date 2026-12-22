<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# MATPOWER export of the hub has zero load, no branches and no slack bus

Status: needs-triage
Severity: medium
Area: E2E 1, data centre, Guided (2026-12-22)

## What happened

Hand-off > Exports > MATPOWER on `eh_datacenter_staged`: every bus has Pd 0 and type 1, `mpc.branch` is empty, and generation is at half of Pmax. Nothing in the app or the file says loads and links were left out, so the file cannot be solved or trusted. E2E 6 owns exports: check for a duplicate.

## Cause

`routers/io.py` reads the static `p_set` column (the hub has time series) and writes Lines but not Links.

## Suggested fix

Take one named hour of the series and state what is not exported, or refuse with the reason.
