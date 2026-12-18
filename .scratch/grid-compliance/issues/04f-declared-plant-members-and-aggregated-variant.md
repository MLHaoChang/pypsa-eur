<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# GC-04f: a declared plant with members, and its aggregated variant

Status: needs-triage
Type: task
Parent: `.scratch/grid-compliance/issues/04e-campus-declares-its-plant.md`
Gated: yes (GK A2, gridspine)
Depends on: GC-04e

## Why

GC-04e's `pcc.plant` declares one aggregated unit on one PoC transformer (GK A2 ruling G2).
It refuses `pcc.plant.members`, so a detailed plant (`psse_pack.Plant.members`, GC-04b)
cannot be declared from the campus. Aggregation (`ingest/aggregate.aggregate`) also refuses
a campus that declares a plant (G3). The plant names a detailed unit and transformer that the
aggregated model replaces. So `freeze(aggregated=True)` of such a campus is refused, and the
app freezes the detailed model only.

## What to build

1. `pcc.plant.members`: the detailed plant's converters, each a grid-following unit,
   resolved to `Plant(name, branch, members)`.
2. Carry a declared plant into the aggregated model: remap it to the aggregate unit and
   transformer that stand for it (`Aggregation.unit_map`), or define why it cannot be.

## Done when

- A campus that declares a detailed plant writes packs with one gain-shared REPCA1 per member.
- `freeze` (both variants) of a campus that declares a plant gives an aggregated spec that
  builds and names its plant, or refuses with a stated reason that a test pins.
