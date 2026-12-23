<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-47 The sizing loop says a goal can't be reached although a spare unit might reach it

Status: ready-for-agent (measure first; the remedy follows issue 37)
Rank: A proposed, GK A2 decides
Found by: the failure-data builder (session_01G7qCujivZVhezLxTxntsGc), 2026-12-23

A site built by the assistant's site flow: hospital, 6 MW peak in 2030, 12 MW grid connection, three 2 MW diesels, solar, battery, goal 2 h a year. With the sourced failure data (20,000 draws a case): good case 0.25 h (0.04 to 0.45), bad case 16 h (12 to 20). The verdict "not decided" is right.

The sizing loop then reports that the goal can't be reached. It only tightens the limit on unserved energy, and the plan already has none on paper, so it never tries a spare unit. The statement is wrong if one more diesel, or a spare transformer, reaches the goal.

**Do:**

1. Measure this site with 4 and 5 diesels, with a second transformer, and with both, at good and bad case, with ranges.
2. Until the loop can add units: say "this loop can't reach it; it doesn't try spare units", and name what stands in the way.
3. Then use the investment search of the integrated design (issue 37: least cost that reaches the goal) for sites of the site flow as well, instead of a rule "always one spare".

**Done when:** no text claims a goal is out of reach unless every allowed addition was tried; the hospital gets the cheapest design found to reach the goal, with its extra cost, or a true "not decided".
