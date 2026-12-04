<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# GC-28: derive or check plant ratings against the campus once it names its plant

Status: done
Model: claude-opus-5-5
Review: GK A
Blocked by: grid-compliance 04e
Size: M
Type: task
Parent: `.scratch/grid-compliance/issues/13-pack-manifest-ratings.md` (GK A R5, ruling A)
Gated: yes (GK A, gridspine)

## Why

Since GC-13 a pack's `rated_mw` and `rated_mva` are stated by the caller with a required
`rating_source`. The pack's `campus_data_hash` proves which campus run the pack was built from,
not that the ratings are that campus's values. The campus description does not name its plant:
it has per-unit `p_mw` and `s_mva` and the connection capacity `pcc.p_connection_mw`, and a
plant's rated output can legitimately exceed that capacity (export limiting). So no rating can be
derived from the campus or checked against it without defining "the plant" first.

## What to build

1. The campus description names the plant whose ratings the packs use: its units, or a stated
   rated MW and MVA with a source.
2. The pack writers take the ratings from there. Otherwise `judge_pack_results` checks a pack's
   ratings against them, naming both.

## Done when

- A pack whose ratings are not its campus's stated plant ratings is refused or flagged, and a test
  covers it.

## Done (2026-12-04, PR on `claude/gc-28-plant-ratings`)

- Item 1 was GC-04e's: `pcc.plant.unit` names the plant, and that unit's `p_mw` and `s_mva`
  are tagged values with sources. No second declaration was added.
- `test_battery.plant_ratings(campus, campus_data_hash)` gives the plant's ratings. The rating
  source names the unit and both sources. A campus with no plant gives None.
  `test_battery.check_plant_ratings` refuses other ratings with exact equality, naming both and
  giving a next step.
- The study writes the packs (`campus_study.psse_campus`). It rates every bundle's PSS/E and EMT
  pack from the declared plant, bound to the run's `run_data_hash`. A campus with no plant
  writes unrated packs, as before.
- Both pack writers refuse other ratings before writing anything. `judge_pack_results` checks a
  rated pack against the run's own `campus.yaml`, never the project campus edited since. On a
  mismatch it refuses and writes nothing; through the GUI route this is a 422. A rated pack's
  judgment header gets `plant_ratings`: "match campus plant <unit>" or "not checked: this campus
  does not declare its plant". GET /judgment serves it. An unrated pack's judgment is unchanged.
- A rated legacy pack whose run campus declares a plant with other ratings is now refused
  (ruling A).
- Tests: `tests/gridspine/test_plant_ratings.py` and
  `pypsa-gui/backend/tests/test_campus_judgment_plant.py`.
