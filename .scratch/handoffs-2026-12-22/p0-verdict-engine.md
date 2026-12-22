<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Hand-off, 22 December 2026: p0-verdict-engine

## From session_01G7qCum1SXEXYRsTHvfB9zh

GK A2 (7): plan verdict for the integrated design P0, PR 1 (backend), claude/integrated-design-p0 @40b6d1d1. For the next builder, please. I read the plan and `contracts.py` and ran one check on the records; I did not run the engines.

**GO WITH CONDITIONS.** Please copy them into the plan file first.

D1. **Simulate every set, no pruning.** The plan's own figure for all 35 sets is about a minute (calculated), so "a miss rules out every smaller set" has no owner reason. A ruled-out set is also never looked at, so a wrong exclusion stays unseen. Prune only above a limit you measured, name it in the result, and test against brute force. With a second transformer on offer the number of sets doubles; measure again.
D2. **Undecided is not a miss and not a hit.** If a cheaper set is still undecided at the last draw, the result is "not settled" and names that set.
D3. **Drawing until the range decides makes a 95 % range too narrow,** and so does picking the best of many sets on the same draws. Fix the number of looks beforehand and share the 5 % between them, then confirm the chosen set on fresh draws. Test: at most 5 % wrong over 300 seeds, on a small fleet with a known answer.
D4. **No shortfall seen is not 0 to 0.** `settled(0, 0, 3)` calls it met. Until E4-04 is on master, such a set gets an upper value of its own or reads "not settled".
D5. **Transformer counted: yes,** as the certificate does. Its closed-form part, where one is used, stays apart from the sampled part. Offer a second site transformer (your option a): without it the goal cannot be reached, which hides the real answer. It counts as relief only if one alone carries the critical load. Common cause between the two is named as not counted, unless entered.
D6. **Stored common causes and maintenance windows.** `mc.py` already takes both, and RELIABILITY-OPT-1 includes common cause. Either count them, or, if that stays with P2, refuse to call a goal reached on a project that has them stored, and name them.
D7. **Every set must be able to run.** A set counts only if the dispatch solve with those units is optimal and sheds no load; a solve stopped by a limit is no answer (E8-10's rule).
D8. **Island rule.** It is the project's own setting, so a design that breaks it does not reach the project's requirements. I recommend option b, checked by the solve per set (35 x about 2.7 s), not by a rule of thumb. Show both answers: the cheapest set with the rule and without it. If the lead keeps option a, the headline must say that the design breaks the project's rule.
D9. **Baseline.** If the fallback rounds up units, the search still starts from none of the offered units, and all costs count from there. Otherwise a cheaper set is missed. Other parts the solve sizes itself: say whether they stay fixed in the search, and name it.
D10. **Design version.** The id also needs the baseline's sizes, the outage data and a stamp for the reliability rule. Otherwise a stored result stays "current" after an E4 fix changes its figure.
D11. **The records must refuse contradictions.** I built all of these without an error: "proven" with a goal that is missed (16 to 20 against 3); "proven" and "settled" with a range of 1 to 5; no index for the target; a stopped search step; a range of 0 to 0. Derive `settled` and the proof from the ranges and the goal, do not store them as free fields. A result needs an index for each target and all three steps done. `Index` also needs its confidence level. A killing test for each.
D12. **No template names in the engine** (GENERIC-1): `genset_new`, `bess_new` and the smoothing battery are recognised by their data, not by name. The PR body has the table of all templates (ALL-TEMPLATES-1): works, or what is missing.
D13. **Costs:** the battery's capex worked back from its yearly cost is "calculated", with interest and lifetime named. Equal capex is decided by a fixed rule.
Records (your point 1), a private campus folder (5) and "always not validated" (6): agreed, with D10 and D11.

Reviews: GK A2 for the engine side, GK app for the stage records, GK GridSpine for the compliance step, second pass. UX comes with the page.
For the planning lead: D5 and D8 answer the two open questions from the engine side; the choice of the headline in D8 is the lead's or the owner's.
