# The assistant reads and sets the goal of an integrated design

Status: needs-triage

The goal page reads `GET /api/projects/{name}/integrated-design/goal` and tries a change with
`POST /api/projects/{name}/integrated-design/goal/check`, which stores nothing. The assistant has no tool for either
yet, so chat says that the goal is not available there (`services/not_via_chat.d/claude-integrated-design-goal-page.json`).

## What to build

A tool that takes the same edits as the check and returns the page's sentence, problem and `patch`; the change is then
stored through `update_solver_config` with that patch, so the user approves it on the card that shows each value
(`services/integrated_design/goal_card.py`).

- Read `pypsa-gui/backend/harness/README.md` first.
- The assistant never writes the stored form by hand: `services/integrated_design/goal_page.py` makes it.
- A proposed value stays assumed; only the user confirms it.

## Done when

- The tool covers both routes, so the declarations in `smoke/assistant_route_parity_declarations.d/` and the entry in
  `not_via_chat.d/` can go.
