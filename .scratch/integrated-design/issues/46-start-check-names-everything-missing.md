<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 46 The start check of the run names everything that is missing, at once

Status: ready-for-agent once #3351 and #3365 are on master
Size: S
Review: GK app, UX
Blocked by: #3351, #3365

**Goal:** Before a start the user sees every missing input together, each with the place that fixes it. Today #3351 refuses with the first one it meets, and some only after the job has begun (`engine.read_site`).

## Conditions

1. One function that reads the saved project and changes nothing: `can_run(project) -> {ready, reasons: [{input, why, where, blocks}]}`. `where` is a place in the app that opens with one click.
2. **The reasons are those of this run.** They come from the same code that refuses at the start (`run.start`, `engine.refuse`, `engine.read_site`), not from a second list. Inputs only the sizing in rounds needs never block here.
3. `blocks` false: the run starts, but the answer can't be "reached" or a check stays open. Example: failure data that nobody entered.
4. Quick enough for a page: no solve, no draw. What only a calculation can find stays where it is.
5. Assumed values are not listed here; the result shows them with their source already (`inputs`).
6. Shown on the Run page, and the same answer for the assistant.

## Tests, each with a mutant that fails it

- A project with three things missing gives three reasons. Mutant: only the first.
- `ready` is true exactly when the start is accepted, on all nine templates and for each refusal by name.

## Templates (ALL-TEMPLATES-1)

Every template gets an answer. Staged sites, products and export: one reason each, until 39 and 41 open them.
