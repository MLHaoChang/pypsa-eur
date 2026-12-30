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

## The run

The Run page starts a design, asks where it is and stops it: `POST /api/projects/{name}/integrated-design/run`,
`GET /api/projects/{name}/integrated-design/run` and `POST /api/projects/{name}/integrated-design/run/abort`. Chat says
that a design cannot be started there (`services/not_via_chat.d/claude-integrated-design-run.json`).

- One tool that reads where the run is, and one that starts or stops it after the user approved it on a card: a run
  can take half an hour, and a stopped one keeps nothing.

## Use this design

`GET /api/projects/{name}/integrated-design/take` lists what the design changes in the project, and
`POST /api/network/integrated-design/take` puts exactly that list in. A tool shows the list on the approval card and
sends its `seen` back; it is one undo step of its own, so the chat's step before a write must not come on top.

## Done when

- The tools cover all seven routes, so the declarations in `smoke/assistant_route_parity_declarations.d/` and the entries
  in `not_via_chat.d/` can go.
