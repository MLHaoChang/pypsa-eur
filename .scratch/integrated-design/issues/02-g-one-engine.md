<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 02 G: one engine for every site type

Status: ready-for-agent; G0 to G2 in work
Size: S to M, about ten PRs
Review: per PR, see `../generic.md`
Blocked by: G3: #3059. G7: UX

**Goal:** The engine asks for facts of the site, never for a template name.

**Files:** `services/site_facts.py` (new) and the files of `../generic.md`.

## Conditions

1. Split G0 to G7, order and reviewers: `../generic.md`.
2. The names of subjects and indices are those of `contracts.INDICES`.
3. G1 only stores the proposed goals; no page or engine shows a new goal yet.

## Tests, each with a mutant that fails it

- Before and after on all nine templates, byte-identical except where the PR lists the change.
- The guard test: a new template name in engine code fails.

## Templates (ALL-TEMPLATES-1)

The PR carries this table with *works* (test), *does not apply* (reason) or *missing* (issue).

| Template | Expected here |
|---|---|
| Data centre | facts complete; figures unchanged |
| Data centre, staged | facts complete; figures unchanged |
| Microgrid | facts complete; export load model changes (G2) |
| Microgrid, staged | facts complete; export load model changes (G2) |
| Hybrid plant | facts complete; export load model changes (G2) |
| Hydrogen | facts complete; export load model changes (G2) |
| Hydrogen, staged | facts complete; export load model changes (G2) |
| Ammonia, staged | facts complete; export load model changes (G2) |
| Concentrator, staged | facts complete; export load model changes (G2) |
