# One default per parameter (found 31 December 2026 by the first-click reader)

Status: ready-for-agent

The default of the same parameter differs between the form, the schema and the catalogue: battery duration 4 / 6 / 1 hours, initial state of charge, cyclic operation. Who gets which depends on the way the unit was added. Read from the code, not yet traced into a solve.

1. List every parameter with more than one default (start with ../one-template-2026-12-30/review-2026-12-31/first-click/expected.tsv, 267 rows) and say which way of adding a unit uses which.
2. One place holds the default; form, schema, catalogue, templates and assistant read it. A test fails when a second one appears.
3. Which value stays is the owner's choice where results move: table old / new / effect on the ten templates to the coordinator first. Existing projects keep their stored values.
4. Second list: parameters the engines read that have no screen today: fast and spinning reserve times, `prm_*`, `process_uc`, `envelope_floors`, `lf_time_base`; and trade parameters not offered: hours up or down at the start, start-up ramps, highest build rate per year. The first group gets a place in the Expert pages (orders of the page lead); the second is a proposal, not part of this task.

## Checked on master 01dbd662 (31 December; traced in the code, not run)

New battery by way of adding: assistant and quick add 6 h, efficiency 0.9 (`models/schemas.py:529-534`, `routers/network.py:454`); form 4 h, 0.95 (`CreationForm.tsx:83-90`); both cyclic on. A file with blank cells probably gets PyPSA's 1 h, 1.0, cyclic off, 0 (importer not traced). The catalogue (`catalogue.py:122`) only SHOWS 1 h / 0 / off, it writes nothing. The initial charge "0.5" is 0.5 MWh, not 50 %, and has no effect while cyclic is on: show it in % of the capacity and only when it counts.
Proposal for the owner: 4 h everywhere (the library's price is for 4 h), efficiency from the library.
