<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E6-22 The integrated run asks for firm cover when a single transformer is what misses the goal

Status: ready-for-agent (session_01G7qCujS1pzRwQcdFrePppF), with E6-18 PR 1 or as the first commit of PR 2
Rank: B proposed (the run ends "not converged" and names the wrong measure); GK A2 confirms
Found by: the same session, end to end on the data centre template with #3059 and E6-18 PR 1, 2026-12-24

The IT load hangs on one `site_transformer` (0.5 % outage rate, 72 h repair: 99.5 %). The goal is 99.966 %, the diagram gives 99.466 %, the supply side alone 99.9993 %. Each round the reliability check hands back 74.6 MW of firm cover, which the plan already has; nothing tightens and the run ends "not converged: round 2 tightened nothing". The user is never told that a second transformer feed is missing.

**Do:** when the supply block alone meets the goal, hand no firm cover on. Name the blocks that keep the goal out of reach with their availability and what would help (second feed, spare). The run then ends with that reason, not with "not converged". A goal out of reach for more than one reason names all of them; here the assumed "protection fails to trip" block is at 99.973 % by itself. Test: this template; one where cover really is missing; both at once.

**A second transformer alone doesn't reach the goal** (calculated by the finder with the template's own rates, 2026-12-24): 99.9633 % against 99.966 %, the supply block included; even a feed that never fails only just reaches it; next is the "protection fails to trip" block. So the result shows, beside the named measure, what the goal still misses after it.
