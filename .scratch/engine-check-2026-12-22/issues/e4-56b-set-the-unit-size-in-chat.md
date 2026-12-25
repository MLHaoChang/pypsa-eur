# The assistant reads and sets the unit size of a plant

Status: needs-triage

The form of a generator or a Link reads `GET /api/simulation/unit_size/{component}/{name}` and saves with
`PUT /api/simulation/unit_size/{component}/{name}` (E4-56). The assistant has no tool for either yet.

## What to build

A tool that reads the size with its source and sets it through the edit card, which shows the size before and after.

- Read `pypsa-gui/backend/harness/README.md` first.
- The answer's `problem` (two entered sizes that differ) is said in the same reply.

## Done when

- The tool covers both routes, so the declarations in `smoke/assistant_route_parity_declarations.d/` can go,
  and with them item 16 of `.scratch/expert-catalogue/issues/14-exp-cat-04-follow-ups.md`, which holds the routes.
