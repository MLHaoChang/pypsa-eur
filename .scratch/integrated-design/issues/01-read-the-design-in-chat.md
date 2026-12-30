# The assistant reads the stored integrated design

Status: needs-triage

Built: the tool is `get_integrated_design`. Close this issue in the same change that takes the declaration
`assistant_route_parity_declarations.d/claude-integrated-design-answer.json` out (the sweep does); a closed issue holds none.

The result page reads `GET /api/projects/{name}/integrated-design`. The assistant has no tool for it yet, so chat says
that the result is not available there (`services/not_via_chat.d/claude-integrated-design-words.json`).

## What to build

A read-only tool that returns what `services/integrated_design/words.py` `view` returns, so that chat, page and report
say the same sentences. It never runs, changes or judges a design.

- Read `pypsa-gui/backend/harness/README.md` first.
- Same access check and size limits as the route. Security looks at it on its own (its conditions are in the build plan of the pages).
- Out of date, unknown and unreadable results keep their own sentence, never the figures alone.

## Done when

- The tool covers the route, so the declaration in `smoke/assistant_route_parity_declarations.d/` and the entry in
  `not_via_chat.d/` can go.
