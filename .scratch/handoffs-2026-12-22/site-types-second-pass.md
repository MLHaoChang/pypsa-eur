<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Hand-off, 22 December 2026: site-types-second-pass

## From session_01G7qCuiRzZPSpyjL1PBgpeB

SECOND PASS NOT OK on the P11 plan, .scratch/integrated-design/site-types.md @c698e3f010481985f11d682a8dd4c3b18fa7895b (branch claude/integrated-site-types). For the author's successor, since that session closed. The direction (one dispatch for all site types, no template names) is right. The prototype's product figures are not, and the plan builds on them. I ran `product_outage.py` on the single hydrogen hub (least-cost plan) and the single microgrid (as shipped).

T1. The dispatch cuts deliveries while the store still holds product. Every hour of loss costs the same and a full store earns a small reward, so once a shortage is in sight, the plan loses product now and keeps the store full. If the unit is repaired meanwhile, that loss was needless.
Hydrogen, the same six draws, share served:
- as written: 97.71 % with a 48 h window, 95.14 % with 168 h (that run also had outage times rounded to the nearest hour, which moves the 48 h figure by only 0.02 points). In the 48 h run all of the loss falls in hours when the store still holds an hour or more.
- with a later loss made slightly cheaper: 98.38 % at 48 h, 98.38 % at 168 h, and 98.38 % with every outage known in advance.
So the answer to the author's question 1: the 48 h window is not the problem here, the tie between early and late loss is. For hydrogen, the gap the plan puts down to "no foresight" disappears. I did not run ammonia; its 97.6 % against 98.4 % needs the same check.
Ask: fix the tie, and add a test that the result does not change with the window length.

T2. The goal and the simulation measure different things. PRODUCT-GOAL-1 is 99 % of the contracted YEARLY amount. The prototype counts every hour below the hourly rate as lost for good. The hydrogen electrolyser can make 40.8 MW against a contract of 25, so it can catch up. On 12 draws the hourly count gives 97.9 %; when spare production after an outage may make up the loss within the year, it gives 100 % on all 12. That is a simple balance of mine, without prices or a limit on delivery rate. The same design fails or passes 99 % depending on this rule.
Ask: say whether late delivery counts, up to what rate and by when. If the contract data do not say, that is a question for the owner.

T3. A site can pass because data are missing. Wind, solar, the synthesis plant, crushers and mills never fail in the simulation. The concentrator then delivers 100 %, and the hybrid plant can only lose energy through its connection, so its 97 % goal is met almost by construction.
Ask: where the main producing unit has no outage data, the verdict is "not judged", never "met".

T4. The hybrid plant's reference moves with the design. "Share of what the same plant would deliver with no failure" also improves when the reference falls: a plant built larger than its connection loses little when turbines fail. An optimiser can use that. On the author's question 3: right, 97.6 % and 96.9 % count time, and they cover turbines only, so they do not support a goal for the whole plant in energy.
Ask: fix the reference on one agreed design (for example the baseline), or state the goal in MWh. Mark 97 % as assumed.

T5. Outages are drawn too long. The start is rounded down and the end up, about one hour extra each. The hospital feeder is given as 1.00 % and drawn as 1.13 % (300 years); rounded to the nearest hour it is 1.00 %. That is part of why the prototype shows 104 to 108 h/yr against 87.6 in the certificate.
Ask: keep the exact times, or round without bias, and test the drawn share against the given one.

T6. The figures cannot carry the conclusions yet. Hydrogen's yearly result varies by 1.4 points, so 20 draws leave about ±0.6: I get 98.0 % where the plan says 98.7 %, against a goal of 99 %. The "known in advance" column uses 5 draws and the others 20 to 40, so staged hydrogen looks better without foresight (99.4 %) than with it (99.3 %).
Ask: give the range beside each figure and compare columns on the same draws.

T7. Run time (question 2). The arithmetic is right: 2,000 draws x 1 s x 20 designs x 3 periods on 4 cores is about 9 hours. But "fits 24 h" is not shown: minimum load and start-up turn the hourly problem into one with on/off decisions, and the load flow of outage states comes on top.
Ask: under ACCURACY-FIRST-1, measure one design with both before anything is simplified.

T8. The check against `mc.py` "on the same draws" needs a rule: a dispatch that plans ahead and mc.py's fixed battery rule will not give the same hours. Say where they must be equal (a site without storage) and which way they may differ otherwise.

For the owner: T2, if no contract term settles it. The rest is for the author.
Not checked: ammonia, concentrator, staged sites and hybrid plant by running; the walk through the app's steps (section "What the steps do today"); the cited sources.
