<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-45 A standing plant that the solve does not enlarge is reported with an expansion

Status: duplicate of E1-22; already fixed in #3201 (commit b6b71a3976), waiting in batch 18
Rank: A proposed (wrong size shown without a warning); GK A confirms
Found by: second pass (18) (session_01G7qCuo2Nt1LAKgWndJ6jns), master, 2026-12-24

Staged plans with size limits per period. Example: a 10 MW plant at full power, up to 20 MW allowed in 2030 and in 2035 at a price too high to build. The solve builds 0 MW; the results say 10 MW built in 2030 and 20 MW in total. The cost of the solve is right.

Cause: `services/vintage_service.py`, about lines 821-870 ("Pass 2"): when the sizes come back as 0, the plant's peak power counts as new capacity; the standing capacity is not subtracted.

**Do:** 1. Count only the peak above the standing capacity (first ask why Pass 2 exists at all: a size of 0 from the solve is a result). 2. This case as a test, also for links and storage. 3. Name every later figure that reads the wrong size (investment case, reliability, reserve margin, exports), before and after. 4. All nine templates before and after. Search the open PRs first (#3177, #3201 and #3221 touch the same service).
