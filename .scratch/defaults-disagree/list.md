# Parameters with more than one default (task 89, PR 1)

Status: list for the owner's choice of values (PR 2)

Checked on master 01dbd662 (31 December 2026). The table is `disagreements()` of
`pypsa-gui/backend/services/asset_schema/new_unit_defaults.py`, the one place that now holds every value the app writes
for a new unit that is not the engine's; `tests/test_new_unit_defaults.py` pins the list. No value moved in PR 1.

## Who uses which

| Way of adding | Reads | Before PR 1 |
| --- | --- | --- |
| Assistant (`create_component`), any request that leaves a column out | `CLASS`, through the request schema; it can read all three tables (`get_asset_reference`, view `new_unit_defaults`) | literals in `models/schemas.py` |
| Creation form (palette, drag and drop, 3D site) | `FORM` of the palette item, else `CLASS` (`GET /api/network/new_unit_defaults`) | literals in `CreationForm.tsx` |
| Quick add on a bus | `WAYS["quick_add"]`, else `CLASS`; an empty duration is left out of the request | `|| 6` and others in `PropertiesPanel.tsx` |
| Connect dialog (map and diagram) | `WAYS["connect"]`, else `CLASS` | literals in `MapConnectDialog.tsx` and `TopologyCanvas.tsx` |
| File (Excel workbook, CSV, netCDF) with empty cells | nothing of the app: the engine's default | the same |
| Templates | their own values, written out in `project_templates/` | the same |

## The columns two ways fill differently

Stored units. "engine" is what a file with an empty cell gets.

| Column | engine | assistant and bare request | other ways |
| --- | --- | --- | --- |
| Line.length | 0.0 | 1.0 | 10.0: form line |
| Line.r | 0.0 | 0.0 | 0.01: quick_add; 0.3: form line |
| Line.s_nom | 0.0 | 0.0 | 100.0: quick_add, connect, form line |
| Line.x | 0.0 | 0.01 | 0.1: quick_add, connect; 3.0: form line |
| Link.committable | False | False | True: form process_unit |
| Link.efficiency | 1.0 | 1.0 | 0.7: form electrolyzer; 0.55: form fuel_cell; 3.5: form power_to_heat; 0.4: form chp |
| Link.efficiency2 | 1.0 | 1.0 | 0.4: form chp |
| Link.min_down_time | 0 | 0 | 8: form process_unit |
| Link.min_up_time | 0 | 0 | 24: form process_unit |
| Link.p_min_pu | 0.0 | 0.0 | 0.4: form process_unit |
| Link.p_nom | 0.0 | 0.0 | 100.0: form electrolyzer, form process_unit, form chp; 50.0: form fuel_cell, form power_to_heat |
| StorageUnit.efficiency_dispatch | 1.0 | 0.9 | 0.95: form battery, form psh, form hydrogen, form caes, form flywheel |
| StorageUnit.efficiency_store | 1.0 | 0.9 | 0.95: form battery, form psh, form hydrogen, form caes, form flywheel |
| StorageUnit.max_hours | 1.0 | 6.0 | 4.0: form battery; 24.0: form hydrogen; 12.0: form caes; 0.25: form flywheel |
| Store.e_cyclic | False | False | True: form thermal_storage |
| Store.e_nom | 0.0 | 0.0 | 100.0: form thermal_storage |
| Transformer.s_nom | 0.0 | 0.0 | 100.0: connect, form transformer |

The form enters a line's r and x per km: 0.03 and 0.3 Ω/km times 10 km.

## Class defaults that all app ways share but a file does not

| Column | engine (file with an empty cell) | app |
| --- | --- | --- |
| Bus.unit | '' | 'MW' |
| Line.carrier | '' | 'AC' |
| StorageUnit.cyclic_state_of_charge | False | True |
| StorageUnit.state_of_charge_initial | 0.0 | 0.5 |
| Transformer.x | 0.0 | 0.1 |

## A new battery, by way (the four-ways test)

| Way | max_hours | efficiency (store, dispatch) | cyclic | initial charge |
| --- | --- | --- | --- | --- |
| Assistant | 6 | 0.9, 0.9 | on | 0.5 MWh |
| Quick add | 6 | 0.9, 0.9 | on | 0.5 MWh |
| Form | 4 | 0.95, 0.95 | on | 0.5 MWh |
| File with empty cells (run, not only read) | 1 | 1.0, 1.0 | off | 0 |

The initial charge is in MWh, not a share, and has no effect while cyclic is on.

## Found beside the list, not changed in PR 1

- The catalogue (`asset_schema/catalogue.py`, `_default_of`) shows the engine's default as "Built-in default". That
  is what an emptied entry of an existing unit stands for, not what a new unit gets (max_hours: 1 h shown, 6 h
  written).
- The transformer's voltage-step presets are held three times: `services/transformer_rules.py`
  (`_TRANSFORMER_PRESETS`), `CreationForm.tsx` (`DEPENDENT_DEFAULTS`) and `TopologyCanvas.tsx`. The heat pump's
  efficiency by type (1.0, 3.5, 4.5) is held in `CreationForm.tsx` only.
- The form's starting values of a technology (electrolyser 0.70, fuel cell 0.55, CHP 0.4 and 0.4, the process unit's
  commitment) are not known to the assistant: it adds a Link with efficiency 1.0.
- Templates write their batteries' duration and efficiency themselves (0.25 to 6 h; 0.938 to 0.95, read in
  `project_templates/`, not run); none reads a default.

## After PR 2 (the owner's answers: 4 hours everywhere, efficiency from the library, saved projects unchanged)

A new battery, with nothing entered:

| Way | max_hours | efficiency (store, dispatch) | cyclic | initial charge |
| --- | --- | --- | --- | --- |
| Assistant | 4 | from the library (0.96, 0.96 today) | on | 0.5 MWh |
| Quick add | 4 | same | on | 0.5 MWh |
| Form | 4 | same | on | 0.5 MWh |
| File, empty cells of a column the file has | 4 | same | on | 0.5 MWh |
| File, column missing | 1 | 1.0, 1.0 | off | 0 |

- The efficiency is read when the unit is made: the square root of the library's row
  `battery.round_trip_efficiency` (0.9216 today, AC to AC, inverter there and back), so charging and discharging
  together give the library's figure. The unit's entry says which pack and row it came from.
- What counts as a battery: the carrier is one the app's battery rules name (battery, Li-ion, BESS and the like), or
  it is empty or an electricity carrier of the bus (AC, DC, electricity), which is what the quick add sends. Any
  other carrier (hydro, H2, PHS, air, flywheel, heat) keeps 6 h and 0.9, 0.9, or the form's value for that type.
- A file: only an empty cell of a column the file has is filled, by the unit's carrier; a cell with a value, 0
  included, is never touched. A column the file lacks keeps the engine's value, because the engine's own export
  leaves a column out when every unit holds the engine's default; the import report says for how many units and how
  to get the app's values. The report lists every filled cell.
- A saved project, a template and an edit of an existing unit are not touched.
- The initial charge still reads in MWh. Reading it in % of the capacity is task 89 part 3 (order
  `89-part-3-initial-charge-in-percent.md` on `claude/merge-batches-list`; a first version is on the branch
  `claude/initial-charge-in-percent`), to be built with the unit's card in the new design.

Still open, not changed:

- A new unit's initial charge is 0.5 MWh, which reads as 1.25 % of a 10 MW, 4 h battery; it has no effect while
  cyclic is on (the start value of a new unit). It looks like it was meant as a half.
- The quick add and the connect dialogs label a line's r and x "pu", but the value is stored in ohm: at 110 kV the
  line is about 120 times stiffer than the label says (found by the GK A2 review of PR 1).
- The other points of "Found beside the list" above.
