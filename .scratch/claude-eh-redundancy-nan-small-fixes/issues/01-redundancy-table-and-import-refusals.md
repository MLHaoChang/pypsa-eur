<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 01 — The redundancy table does not load; an import refusal names the server's folder

Status: done (#3084); merged 2026-12-22, checked against master 2026-12-30
Type: task

- `GET /api/results/eh_redundancy` answers 500 for an `eh_microgrid` study that ran the redundancy stage: the defaults pack leaves `battery.energy.fom_share` blank and the price disclosure held it as NaN.
- A refused DGS or PLEXOS import shows the temporary folder the upload was read from.
- `ram_exchange.constraints_out`'s guard against an empty run id has no test.

## Comments

GK A (72), 2026-12-22, PLAN GO with conditions:

**N1. `price_from_pack`:** only the returned dict changes. The test asserts that `inv_energy_fom_share` is None in the return and still NaN in the asset's column, and that `capital_cost`, `fom_cost` and the annual sum are exactly as on master. Keep the key in the dict: None says the pack gives no figure, and it must not become 0.

**N2. The route:** reuse `_finite` in `routers/results_displayed.py`, or move it to a shared place; don't write another. It returns a copy: the stored table and the project file stay as they were, and a test checks that. The route test uses a saved and reopened project with NaN in all four places (`options[3]`, `options[4]`, `selection.dominated[2]`, `[3]`) and one infinity, and also reads the table through the chat tool.

**N3. `parse_dgs`:** using the file name for `{path}` is not enough. The `({e})` in the "cannot be read" message holds the full path as well, so it needs `strerror` too. Test all three refusals: unreadable file, wrong encoding, and a bad line (`source=str(path)`).

**N4. PLEXOS `_read_zip`:** it catches `(zipfile.BadZipFile, OSError)` together, and `BadZipFile` has no `strerror`, so a plain swap turns a 422 into a 500. Split the two: `BadZipFile` keeps its own text. An OSError raised without an error number has `strerror` None, so give it plain words instead of printing "None". Test a damaged zip and an unreadable file, plus the other two PLEXOS places (the `.csv` size check and the `.xml` read).

**N5. Mutants:** one per changed guard, with the test that catches it, in the PR body.
