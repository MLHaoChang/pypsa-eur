# State note: builder, tasks 89 and 84

- Role: builder (library track, then process sites). Session `session_01G7qCujLkZpVCUUQD9oz9dA`. Updated 31 December 2026.
- Orders: `.scratch/integrated-tool-2026-12-31/issues/89-one-default-per-parameter.md`, `84-a-missed-product-costs-its-own-price.md`, `.scratch/defaults-disagree/spec.md` (this branch).

## Tasks and PRs

- Task 89, PR 1 of 2 (no value moves): branch `claude/one-default-per-parameter`, head `dcd7acbb18b8330dfa0350c778fe5a5b7c653f6e`. PR #3629, open; CI runs on that head. An independent review found no changed value; its findings are fixed in the third commit (pinned values, tighter guards, failure messages). Review asked of GK app 2 (stored, session had not started), GK A2, SP20, and Security's word; no verdict yet.
- Task 89, PR 2 (the owner's values, LIBRARY-BATTERY-3): not started. Planned branch `claude/new-battery-four-hours`, built on PR 1.
- Task 84 (MISSED-HYDROGEN-1): not started. Blocked by #3295 or #3231, whichever changes `pypsa-gui/backend/project_templates/eh_staged_hubs.py` first; both were open at 07:30 UTC.

## Done (task 89, PR 1)

- `pypsa-gui/backend/services/asset_schema/new_unit_defaults.py` is the one place: `CLASS` (request schema, so the assistant and any request), `FORM` (palette items of the creation form), `WAYS` (quick add on a bus, connect dialogs), `disagreements()`.
- `models/schemas.py` reads it (`_new(cls, col)`); `GET /api/network/new_unit_defaults` serves it; the assistant reads it with `get_asset_reference`, view `new_unit_defaults`.
- Frontend: `hooks/useNewUnitDefaults.ts`, `hooks/useConnectDefaults.ts`; `CreationForm.tsx`, `PropertiesPanel.tsx` (AddForm), `MapConnectDialog.tsx` and `TopologyCanvas.tsx` (NewConnectionDialog) hold no number of their own.
- `tests/test_new_unit_defaults.py` (28 tests): guards against a second copy, the pinned list of 17 disagreeing columns, and the same new battery by form, assistant, quick add and a workbook with empty cells.
- The list for the owner: `.scratch/defaults-disagree/list.md` on the PR branch. Release note: `doc/release-notes.d/claude-one-default-per-parameter.md`.

## Unpublished

Nothing: all three commits are pushed.

## Next step

1. Drive the CI of #3629 (prepush passed; two long steps were cut at 600 s without a failure).
2. Before asking for the OKs: the `mp-code-review` skill against the issue file, and `scripts/coord/mutants.py` on `new_unit_defaults.py` against its test.
3. Review requests for 89: GK app 2 `session_01G7qCunpPJbfzHXKStW8CGd`, GK A2 `session_01G7qCukHXsgV2UEkGxhWdJd`, SP20 `session_01G7qCukVYvwPT5cwPsYX8X8`. The PR adds a read route and edits `harness/catalogue.py`: ask Security whether a review is needed.
4. PR 2: StorageUnit duration 4 h in `CLASS`; efficiency read from the library at the time of the request (key `battery.power.efficiency` of `services/library/defaults_pack`, never copied; session `session_01G7qCummeaVkKLjxZdT9vfc` is changing the values); the battery's own row in `FORM` goes; a file's empty cells get the class's values; the initial charge shown in % of the capacity (UX reviewer). The old/new table goes to the coordinator before anything is live. Stored projects keep their values.
5. Task 84 when its blocker has merged.

## Findings not on GitHub yet

- A workbook with empty cells gives a battery the engine's values: 1 h, efficiency 1.0 and 1.0, cyclic off, initial charge 0 (run, in the four-ways test).
- The asset schema response (`GET /api/network/asset_schema/{component}`) is byte-pinned by `tests/test_catalogue_legacy_schema_pin.py`; that is why the values have their own route.
- A Link's `efficiency2` is an engine column only after some network had a second output, so a list built from the engine's defaults changed with the test order; `engine_defaults()` now names it.
- Not moved in PR 1: the transformer's voltage-step presets are held three times (`services/transformer_rules.py`, `CreationForm.tsx`, `TopologyCanvas.tsx`); the heat pump's efficiency by type is in the form only; the catalogue's "Built-in default" shows the engine's value (1 h), not what a new unit gets.
- Questions for the owner that PR 2's table will carry: the line's values (four ways, four sets), whether the assistant should use the form's starting values of a technology (electrolyser 0.70, fuel cell 0.55, CHP), the efficiency of the other storage types of the form, and whether the templates' batteries move.
- The library has no key for a battery's duration.
- Commit `94861f6c0` carries the harness's co-author line with the model name; a hook forbids amending, so it stays.

## Measurements

- `python -m pytest tests/test_new_unit_defaults.py tests/test_lv08_b1_network_topology_tools.py tests/test_assistant_control_matrix.py tests/test_route_chat_disposition.py tests/test_assurance_returned_shapes.py tests/test_assurance_contracts.py tests/test_tool_error_kind_manifest.py` (from `pypsa-gui/backend`, `/root/.venv-pypsa-gui/bin/python`): 175 passed.
- `npx vitest run` on the 61 test files naming the form, the panel, the dialogs or the canvases: 715 passed. `npx tsc --noEmit -p .`: clean.
- `scripts/coord/prepush.sh`, second run: ruff, tsc, contract pytest, route parity, control matrix, registry and the mapped frontend tests pass; the mapped backend tests were cut at 600 s without a failure; the random-order step was cut at 600 s without a failure.

## Files only this session should change now

`pypsa-gui/backend/services/asset_schema/new_unit_defaults.py`, `pypsa-gui/backend/tests/test_new_unit_defaults.py`, `pypsa-gui/frontend/src/hooks/useNewUnitDefaults.ts`, `pypsa-gui/frontend/src/hooks/useConnectDefaults.ts`, `pypsa-gui/frontend/src/test/fixtures/newUnitDefaults.json`.
