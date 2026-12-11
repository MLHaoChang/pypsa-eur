<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Nine more undefined `text-*` colour classes lose their warn and ok colour

Status: done
Type: bug
Model: claude-sonnet-5-5
Review: UX
Size: S
Source: UX (45), follow-up to #2580 (issue 16); the KNOWN list in `textColour.guard.test.ts`

## What is wrong

Classes that index.css does not define compile to nothing, so the text keeps the inherited colour and warn / ok states lose their cue:

- `text-warning`: AssistantModelSettings, ChatAccess, LocalSettings, AssetCostsTable
- `text-ok`: ScenariosPanel (LocalSettings only mentioned it in a comment)
- `text-fg`: ProjectOpeningBanner
- `text-foreground`: Results
- `text-text-muted`: EnergizationTimeline, AssumptionsBehindResult

## Acceptance

- [x] Each is replaced by the defined token: `text-warn`, `text-success`, `text-text`, `text-muted`.
- [x] Each entry is removed from the guard's KNOWN list; the list is empty.
- [x] Before/after shots of one warn and one ok case (.small only).
