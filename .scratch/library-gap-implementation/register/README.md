<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Source-to-consumer register (LG-01)

Audited master: `3072b4f58e59f7367b89e1873585915521d61494` (2026-12-18). Not a runtime database; a generated, reviewed record.

- `build_register.py` (stdlib only) reads the packs, the EU reference, `common_items`, the research register, the clearances and the campus YAML, and writes `source-consumer-register.json` here and `../baseline/native-inventory.json`.
- Rebuild: `python3 .scratch/library-gap-implementation/register/build_register.py --root . --master <sha> --out .scratch/library-gap-implementation/register --inventory .scratch/library-gap-implementation/baseline/native-inventory.json` (add `--check` to fail on drift).
- Every consumer link names a code anchor and tests; the build fails if one no longer resolves.
- Status ladder, tracked per link and never summed: missing, benchmark_only, partial, reference_available, approved_apply, calibrated. `calibrated` is never assigned: passing software tests are not independent domain calibration.
- Admission: `common_shipped` needs a common clearance (or an in-repo adoption record) and a consumer; a source with no consumer or no rights record stays `research_only`. `shipped_rights_gap` marks a source a consumer already applies that has no clearance under its id or aliases; it is listed in `reconciliation_items` and is the owner's call. `common_shipped_partial` marks a source whose clearance carries a `scope` (the rows it covers): it stays in `reconciliation_items` for the rows it does not cover.
- Aliases: PR #491 keys appear as `prior_source_ids`. One key can cover two sources (`shared_aliases`). No PR #524 identifier exists on master, so none is recorded.
- Refresh policy and `detect_update`: a new edition becomes an `update_candidate`; pins and values never change by themselves.

Limits: `clearances_without_a_research_record` and `reconciliation_items` are open questions, not decisions. Per-project pins (`bundle_pins.py`) are runtime data and are not inventoried. No new values were ingested and no source rights were re-checked online.
