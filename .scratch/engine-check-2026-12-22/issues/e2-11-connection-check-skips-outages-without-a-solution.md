<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E2-11 The connection check passes without naming outages that have no solution

Status: fixed by #3140 (merged)
Rank: A
Size: S

**What.** An outage whose load flow finds no solution before the new site is connected is left out of the comparison. The check then says "pass" and "no new or worsened violation"; neither the row nor the table says that an outage was not judged. The capacity search leaves it out in the same way and gives a number.

A 110 kV bus feeds 190 MW over two 80 km lines; with one of them out there is no solution. A new 5 MW load next door: `connection` is "pass", 0 violations. Two of the six outages were not judged. Capacity: 29.4 MW, without a word on them.

The rule itself, no new and no worsened violation, is stated and sound. What is missing is that part of it was not checked. Outages that cut the grid in two are left out in the same way.

**Who sees it.** The connection check and the connection capacity of a grid study.

**Line.** `gridspine/static/capacity.py` (`_breaches`: `if not conv or isl: continue`), read by `connection.py:184` and `capacity_ac`. Same family as #3118 and #3125, which do not touch these files.

**Fix.** Return the outages left out, by reason. With one that has no solution before the site, the status is "incomplete", never "pass", and the detail names it; the capacity row carries it in `not_evaluated`. An outage that cuts the grid in two is named in a note.

**Test.** The case above gives "incomplete" and names both lines.
