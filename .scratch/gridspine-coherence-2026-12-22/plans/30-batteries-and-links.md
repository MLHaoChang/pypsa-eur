<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Plan for issue 30: the planning study models batteries, stores and links

Status: GO of GK GridSpine on 2026-12-22, option A for all five questions, with conditions E1 to E10 in issue 30. They hold where this plan differs. Slice 1 starts once PR 3077 is on master. Read on 8666ab44 (PR 3077).

## Result for the user

A project with a battery, a store or a process link runs through the whole study, and the element is in every result. An element at 0 MW is modelled too. What the study cannot model stays refused by name, with the missing value or the reason.

## What the code shows

1. **No template can enter the planning study yet, with or without this issue.** The study takes only a project with exactly the units of the 39-bus grid. All nine templates have other units and no Lines or Transformers. They need issue 23 (a real project's grid).
2. **Every template has Links between two AC buses, and their names say that they are not converters:** `grid_import`, `grid_export`, `site_transformer`, `hospital_feeder`, `subsea_tie`. The campus draft already makes them transformers or bus ties. Modelled as converters they would give wrong flows and fault levels.
3. **Carrier and connection both matter.** An electrolyser, a hydrogen store and a fuel cell are connected exactly like a battery made of a Store and two Links.
4. **Much can be reused.** Load flow, N-1 and fault levels already accept a static generator (`sgen`) with negative power. `wecc_generic.yaml` has a battery converter set (REGCA1 and REECC1).

Trial on the 39-bus grid: a 300 MW, 300 MVA battery added at BUS_16, renewables at 0 MW, one hour, today's code.

| Battery | Grid import, MW | N-1 severity, loss of G_BUS_33 | Fault level at BUS_16, max / min, MVA |
|---|---|---|---|
| none | 677.9 | 0 | 9845.6 / 7690.8 |
| charging 300 MW | 978.8 | 0.43 | 10205.6 / 7690.8 |
| idle | 677.9 | 0 | 10205.6 / 7690.8 |
| discharging 300 MW | 381.0 | 0 | 10205.6 / 7690.8 |

So leaving out the idle battery understates the maximum fault level by 360 MVA. The trial used the fault data of a renewable site (`k_sc`, `rx_sc`), not battery data.

## Design

**One list of elements.** A new module, `gridspine/producers/grid_elements.py`, turns each StorageUnit, Store and Link at a grid bus into a record: id, project name, bus, type, built MW, MVA, power factor, fault data, and the source of each value. It takes the grid as an argument and has no 39-bus names in it (GENERIC-1), so issue 23 can use it unchanged. It takes over `_unmapped_elements`. The typing rules by carrier (`CARRIER_KIND`, `LINK_SOURCE_KIND`) are shared with the campus draft, not copied.

| Type | Found by | In the study |
|---|---|---|
| Battery | StorageUnit; or a Store with charger and discharger Links, all of carrier "battery", on a bus of their own | one converter, power with sign |
| Converter source | Link from another carrier into a grid bus, such as a fuel cell | converter |
| Process load | Link from a grid bus into another carrier; further ports off the grid are ignored | load |
| Converter link | Link between two grid buses that the project states is a converter | converter at each end, one outage for both |
| Refused by name | AC link not stated as a converter; engine Link without machine data; Link with three or more grid buses; carrier without a type | none |

**Tables.** Each element gets rows in `dispatch.csv`: injection positive, charging or draw negative. `loads.csv` keeps the project's Loads only. `status` is 1 when the element is connected, also at 0 MW. It is 0 when it is switched off or outside its build years; it then has no fault contribution. An element built at 0 MW gets no row and is named in a note. The records go into `grid_elements.json` beside the tables, with their digests, and a reuse takes them over.

**Every stage.**

| Stage | Change |
|---|---|
| Load flow | `sgen` for converters, `load` for processes; `check_net_carries_hour` covers both |
| Ranking | registry kinds `storage`, `converter`, `process`; discharge counts as converter power; process draw counts as load; charging is in neither; results without such elements stay byte-identical |
| N-1 | one outage per element. An outage at 0 MW is listed and changes nothing |
| Short circuit | converters feed the maximum case, also when idle. The minimum case leaves them out, as today. A process load needs its share of directly connected motors |
| Strength | the converter's MVA counts at its bus |
| RAW and DYR | converter as a generator record with REGCA1 and REECC1 or REECA1; process as a load record; converter link as a VSC record |
| Panel and ledger | the "left out" note goes for each modelled type; the element table shows every value with its source |

**Values.** Each comes from the project if stated there, else from the study's own unit edits, else from a default labelled "assumed" and changeable in the panel. Defaults exist in the repository for the battery converter: power factor 0.95 gives MVA from MW, and `k_sc`, `rx_sc` and the dynamic set are there. No default exists for the motor share of a process, or for the data of a converter link: the study asks for these and refuses by name until they are given.

**Names.** PSS/E allows 12 characters, and `bess_smoothing_new` has 18. Each element gets a short id. The panel and the ledger show it beside the project's name.

## Slices, one PR each

1. **Element list, no change for the user.** The module, the shared typing rules, the record file. The refusal of PR 3077 now reads from it. Test: all nine templates, built by their own builders, every StorageUnit, Store and Link typed or refused with its reason.
2. **Batteries as StorageUnits, through every stage, idle included.** Lifts the refusal for them. Panel table.
3. **Batteries as Store and Links, and converter sources.**
4. **Process loads.**
5. **Converter links between two grid buses.**

Slices 2 to 5 need UX for the panel; 1 and 2 need Security, for the new file that a project bundle can bring. If slice 2 passes about 1,500 lines, the panel table becomes its own PR, and the refusal is lifted only in that one.

## Tests, written first

- For each type: charging or drawing, supplying, idle, switched off, outside its build years, built at 0 MW. Each is solved in PyPSA, saved and loaded again.
- Balance: grid import equals the plan's import plus losses, with and without the element. The case from issue 10 (800 MW battery, 244 against 870 MW) is the first failing test.
- Fault level: the idle battery's contribution checked against a hand calculation. Charging, idle and discharging give the same level.
- N-1: the outage of a charging battery equals a load flow without it.
- RAW and DYR read back with the repository's own parsers: bus, MW, MVA, status.
- The plain 39-bus study stays byte-identical, from a project and generated.
- A reuse, a reuse of a reuse, and a record file that is edited, missing or of another shape.
- The nine templates through the element list now. Through the whole study with issue 23, where that test is an acceptance point.
- Run time of a full year with ten elements, measured before and after (RUNTIME-24H-1).
- Mutants on every changed module.

## Questions for the gatekeeper

1. **Nine templates.** A (recommended): issue 30 proves the element list on all nine, and the whole chain on the 39-bus grid; the whole chain on the nine becomes an acceptance point of issue 23. B: issue 30 waits for issue 23.
2. **Links between two AC buses.** A (recommended): refused unless the project states that the link is a converter, with a message that says why; transformers and feeders come with issue 23. B: every such link counts as a converter.
3. **Reactive power of a converter in the load flow.** A (recommended): a fixed power factor, 1.0 unless stated, labelled as assumed. This is how the renewable sites are treated today. Voltage control with reactive limits follows as its own slice, because N-1 then has to respect the limits. B: voltage control already in slice 2. This is more accurate, but it needs a control mode that no project states today.
4. **Grid-forming batteries in the strength ratio.** A (recommended): every battery counts as a converter that needs strength, with a note. This is the cautious side. B: a battery stated as grid-forming does not count.
5. **An old study that left out an idle battery.** A (recommended): it keeps its note, which gains the sentence "Run the study again to include it". Its freshness does not change, because its inputs did not. B: it reads "stale".
