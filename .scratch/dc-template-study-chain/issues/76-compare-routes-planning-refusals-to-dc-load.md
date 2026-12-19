<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 76 Power-architecture compare reports a bad planning block as "no spec"

Status: needs-triage
Review: GK A
Size: S
Source: GK A (60)/(61) follow-up, unfiled until GK A (64)
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only.

## What

`dc_architecture.compare_project` wraps every `DcBackupError` from `dc_backup.project_spec` as kind `no_spec` on field `dc_load`, with the text "backup:" rewritten. `project_spec` also raises for a present but unreadable `planning` block (`_planning`, GK A (59) 4), and that refusal names its own field (`planning.*`). Compare then tells the user the project has no data-centre spec and points at the load, not the planning field. A `dc_load.spec` that fails `DataCentreLoadSpec.model_validate` escapes as a raw pydantic error.

## Acceptance

- A refusal from `project_spec` keeps `exc.field` and an `invalid` kind for a bad planning block; only the "not a data-centre project" case reads `no_spec` on `dc_load` (test for each; mutant that hard-codes the field is killed)
- An invalid `dc_load.spec` body is refused by name on `dc_load`, never a raw ValidationError (test)
- Every handler of the compare refusal is checked for the text that reaches the user (GK A (62) 2)
