# H2 and ammonia walk 02: front skipped silently

Status: ready-for-agent
Severity: major
Evidence: seen live in the app

## What was seen

eh_h2_hub, Results, Run the front: the study ends "done", the tile says "Not run yet" again. The reason sits only in report.pipeline.stages: front skipped, "The reserve margin cannot price 1 asset(s) ... grid_supply". The re-run also turns the investment case "Out of date: The inputs changed since the case ran", though no input changed (the study run id did). The skip note also says the lever was "chosen by the user"; the user chose nothing.

## Where to look

pypsa-gui/frontend/src/pages/hubDesign/cards/FrontTile.tsx only looks at study.status === failed: show the front stage note when it is skipped or failed. Separately: chapters.ts reason text, and an outage rate for grid_supply in the template.
