# E1-64: a sized transformer with a type gets its impedance from the size that was entered

Status: ready-for-agent; partly done (#3501), checked 2026-12-30; left: A sized transformer with typed impedance is still held at its type rating in the baseline run and the integrated-design candidate run, a fixed-size one is still solved at the type rating, and an island check run before the fix can still read as current.
Severity: rank A (coordinator, 2026-12-29): a voltage check that fails can read as passed. Built in its own pull request.
Found: GK A2 in the review of #3488, 2026-12-29

## The fault

`built_rings._give` (`pypsa-gui/backend/services/solver/built_rings.py`) sets the impedance that belongs to a chosen size. For a transformer with a standard type it scales from the entered `s_nom`. The type's impedance belongs to the type's own rating times `num_parallel`, whatever was entered. So the impedance is wrong by the factor entered size / (type's rating × `num_parallel`).

It is right where the entered size is the type's rating times `num_parallel`. An entered size of 0 gives an impedance of almost 0.

## Who is reached

A project with a transformer that has a type, that a solve sizes, and whose entered size is not the type's rating.

- **Templates: none found.** No file of the services, routers, data or templates names a transformer type; only tests do.
- **Map and topology pages:** choosing a preset type enters its rating, so a new transformer is right until its size is edited (to 0, or to today's size).
- **Imported networks and bulk edits:** any size can stand beside a type.

Used by: the sizing of rings, the load flow after a solve (`as_built`), the myopic run and the fixed-size runs that call `fix` (`island_survival`, `process_uc`). The MATPOWER file is right since #3488: it sets `num_parallel` itself.

## Measured, type "40 MVA 110/20 kV"

**Cost.** 80 MW behind two parallel transformers, one of 40 MVA without a type and one with the type to be sized at 6,000 per MVA and year. Only the entered size differs:

| Entered (MVA) | Chosen (MVA) | Flow in the plan, typed / other (MW) | True flow at that size (MW) | Yearly cost of the transformer |
|---|---|---|---|---|
| 40 (right) | 44.8 | 40.0 / 40.0 | 40.0 / 40.0 | 0.27 M |
| 20 | 57.6 | 57.6 / 22.4 | 45.0 / 35.0 | 0.35 M (+29 %) |
| 10 | 68.8 | 68.8 / 11.2 | 48.5 / 31.5 | 0.41 M (+54 %) |
| 0 | 80.0 | 80.0 / 0.0 | 51.3 / 28.7 | 0.48 M (+79 %) |
| 100 | 112.0 | 40.0 / 40.0 | 57.1 / 22.9 | 0.67 M (+150 %) |

With the energy, the whole plan is 0.2 to 1.1 % dearer. The other transformer carries up to 29 MW more than the plan says, so one with a lower rating would be overloaded.

**Load-flow verdict.** One such transformer built at 80 MVA, with 72 MW and 34.9 MVAr behind it; no ring is needed:

| Entered (MVA) | Voltage at the 20 kV bus (pu) |
|---|---|
| 40 (right) | 0.939 |
| 10 | 0.987 |
| 0 | 1.000 |

With a lower limit of 0.95 the right answer fails and the shown one passes.

## Also found: a frozen size carries only the type's rating

PyPSA writes the type's rating over `s_nom` in every solve. So where a run holds a built transformer at its size (later periods of a period-by-period run, the check of whole units, the island check), one built at 70 MVA with a 40 MVA type carried 40 MW, also when the entered size was right. One that was not built carried 40 MW too. The same holds for a transformer of a fixed size that is not its type's rating: entered 80, it carries 40.

## The fix

For a transformer with a type: `num_parallel` = size / the type's rating. `impedance_sizes` then has to give the type's rating times `num_parallel` as today's size. Release note, and mark the results of the projects it reaches as out of date.
