# One default per parameter (found 31 December 2026 by the first-click reader)

Status: ready-for-agent

The default of the same parameter differs between the form, the schema and the catalogue: battery duration 4 / 6 / 1 hours, initial state of charge, cyclic operation. Who gets which depends on the way the unit was added. Read from the code, not yet traced into a solve.

1. List every parameter with more than one default (start with ../one-template-2026-12-30/review-2026-12-31/first-click/expected.tsv, 267 rows) and say which way of adding a unit uses which.
2. One place holds the default; form, schema, catalogue, templates and assistant read it. A test fails when a second one appears.
3. Which value stays is the owner's choice where results move: table old / new / effect on the ten templates to the coordinator first. Existing projects keep their stored values.
4. Second list: parameters the engines read that have no screen today: fast and spinning reserve times, `prm_*`, `process_uc`, `envelope_floors`, `lf_time_base`; and trade parameters not offered: hours up or down at the start, start-up ramps, highest build rate per year. The first group gets a place in the Expert pages (orders of the page lead); the second is a proposal, not part of this task.
