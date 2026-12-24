<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-58 The island studies solve without line losses

Status: ready-for-agent (session_01G7qCujjHeZbTFZ2ns8JWbG, after #3369)
Rank: B (GK A)
Found by: GK A (74) while reviewing #3369, 2026-12-24; effect not measured

`island_survival._solve` and `island._default_solve` leave out the line losses even when the project has them switched on. #3369 names it without a reason. A missing loss makes the island look better supplied than it is.

**Do:** solve them with `services/solver/line_losses.py`. Only if a measurement shows that the study would take longer than the 24 hours allowed (RUNTIME-24H-1, ACCURACY-FIRST-1): keep them out and say so in the study's results.

**Tests:** an island with a long line serves less load with losses than without; a project with losses off unchanged; run time of the largest template before and after, in the PR.
