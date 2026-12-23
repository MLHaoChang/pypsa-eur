<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-30 The study report doesn't say that the plan's operating cost rests on partial starts

Status: needs-triage
Suggested rank: A
Found by: GK A, on master 4b07bcfc, 23 December

**What happens:** the hub study plans process units with linearised starts and stops, then checks the plan with real ones. On the shipped template `eh_ammonia_staged` that check is flagged for 2030: 4.40 m EUR operating cost with real starts and stops, against 0.91 m EUR in the plan, for the representative week. The study report doesn't mention it.

**Parts:**
1. The report states the check's result (builder of the CI PRs; short plan first, then GK A, second pass, UX).
2. Open: which figures use the plan's operating cost (investment case, cost of ammonia, least-cost choice), and what they are with real starts. If they change, should the plan itself use real starts and stops? The owner puts accuracy before speed and accepts up to 24 hours (ACCURACY-FIRST-1, RUNTIME-24H-1).

**Done when:** no figure that a user decides on rests on a flagged plan without saying so; nine templates before and after.
