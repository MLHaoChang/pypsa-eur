<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 05e Model or remove the three disclosed-only DC spec fields, and multi-genset support

Status: in-progress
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

## Comments

GK A (52), GO on removal of the three fields and on limiting to one genset, with conditions (recorded verbatim):

- H1. Template byte-identity: load `eh_templates` by path, `write_sidecars` for every TEMPLATE_META id into a temp dir, and filecmp each file against `project_templates/<id>/`. The committed DC templates carry none of the keys, so this must pass unchanged. Pin `meta_block(spec)` for a spec without the keys against a literal taken on master, not the code's own dump.
- H2. Write path vs stored-read path. On a NEW write (route, chat apply, template create), a removed key or more than one genset is refused by name: a 422 or ContractError naming the field. Only the stored-read path tolerates and drops the keys. Test both directions.
- H3. Multi-genset legacy is disclosed, not silently truncated: a stored spec with more than one genset loads with the first and keeps a ledger/readiness note naming how many are not modelled, only for such legacy specs (specs with 0 or 1 genset byte-identical). Test with a stored 2-genset spec.
- H4. Readers: grep every reader of `gensets`, `power_mw`, `fuel_price_ref`, `workload_shift_window_h` across backend, frontend, chat tools, asset schema, exports/workbooks; list them in the PR body with what each does after the change. Every reader of `gensets[0]` behaves the same as on master for a 1-genset spec.
- H5. Fingerprints: if any of these fields reach `_network_input_fingerprint`, the investment-case digest or a stamp, state it. A spec without them leaves those digests unchanged (test).
- H6. Run the native template check, test_dc_workload_wiring, the dc_backup and dc_architecture tests, and test_packaging_requirements if imports change. Report the mutant survivors in the body.
- "Hash as before" means a stored spec WITHOUT the removed keys hashes and dumps byte-identically to master; a spec WITH them may move (over-reporting staleness is acceptable). Loading never rewrites a stored file.

Build note: `workload_shift_window_h: null` is still emitted in the dump (before `gensets`), since a spec stored without it dumped it as null. Tests pin the master hash.
