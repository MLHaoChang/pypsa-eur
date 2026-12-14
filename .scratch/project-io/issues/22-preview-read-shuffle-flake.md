<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 22 test_model_import_preview_read fails under random test order

Status: ready-for-agent
Model: claude-sonnet-5-5
Review: GK B
Size: S
Type: bug
Source: AA (5) report, 2026-12-14 (found on #2717, reproduced on clean master)

## What

`tests/test_model_import_preview_read.py::test_a_failed_store_write_never_fails_the_preview` fails with "Failed: DID NOT RAISE HTTPException" when the prepush random-order step runs it after other files. It reproduces on clean `origin/master` with seeds 2501, 456 and 457078, so it fails prepush on every branch whose affected set includes the file. Not root-caused; likely shared state (a patched store writer, a cache or a module-level flag) left by an earlier test.

Reproduce from `pypsa-gui/backend`:

```
PYTEST_SHUFFLE_SEED=2501 PYTHONPATH=<repo>:<repo>/pypsa-gui/backend:<repo>/scripts/coord \
  python -m pytest -p no:cacheprovider -p pytest_shuffle \
  tests/test_dc_study_chain_read_tools.py tests/test_model_import_preview_read.py \
  tests/test_pg15_chat_writers_settle_the_run.py tests/test_provenance_graph_pins.py \
  tests/assurance_acceptance/test_p3_effect_map.py
```

Result on master: 1 failed, 230 passed (~2m50s).

## Acceptance

- [ ] The root cause is named (which earlier test leaves which state).
- [ ] The test passes under the three seeds above and in file order; the fix isolates the state rather than skipping or reordering the test.
