<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 26 Hybrid plant passes reactive power by the wrong rule

Status: in work, session_01G7qCuj1UCV7NZLFLZLfH88, after 23
Size: S
Review: GK GridSpine, second pass
Blocked by: -
Found by GK GridSpine (7), 22 December 2026, master 05ac647bcb3a6a3323a5d8cd3b23f4e810d82055; it ran the case, I did not.

`pcc_reactive` reads "pass" with 0 Mvar on the hybrid plant, against DCC Art. 15(1)(a), a limit on the exchange of demand sites. A generating plant must be able to deliver a reactive range.

- Until that check exists, the row reads "not judged" with the reason on a site that is a generating plant. Never "pass".
- The class comes from data, not from the template name.
- The check of the range itself is part of issue 09.

**Tests:** a demand site as today; a generating plant is never passed by the demand rule.

The PR carries the table of all nine templates, before and after.

## Conditions of GK GridSpine (7), GO for a builder

1. Rule for the class: a site with no electrical load of its own, charging of storage aside, is a generating plant at its connection. Never decided by "exports more than it imports". The user can change it; `site_facts.py` takes over the same rule.
2. The result names "peak |import|" as the basis of its 70 MW on the hybrid plant, where 70 MW is the export. Correct the wording in the same PR.
