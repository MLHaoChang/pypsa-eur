<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 05e Model or remove the three disclosed-only DC spec fields, and multi-genset support

Status: ready-for-agent
Model: claude-sonnet-5-5
Review: GK A
Blocked by: none
Size: M
Source: GK A review of 05a (the fields are disclosed as ignored, not modelled).
Severity: minor

## Problem

05a made the assumptions ledger echo `workload_shift_window_h`, `GensetSpec.power_mw` and `GensetSpec.fuel_price_ref` as "ignored". No solve reads them. `dc_backup` also reads only `spec.gensets[0]`; later gensets are ignored whole (the ledger names their count).

## Acceptance criteria

- [ ] Each of the three fields is modelled (a solve or proof reads it, with a test) or removed from the schema (old stored specs still load and hash as before).
- [ ] Multi-genset support is modelled, or the schema is limited to one genset.
- [ ] The matching ledger rows leave `services/dc_load_profile.py` and `test_dc_workload_wiring.py`.
