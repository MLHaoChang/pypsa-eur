<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Hand-off: integrated design pages (P9a, P9b), 22 December 2026

State: `design.md` and `prototype/` as of f71f18d9. No production code, no PR. The answers below arrived after that version was drawn. **Where they differ from `design.md` or the prototype, they win.**

## Verdicts

- **Result page, first slice:** UX GO on 6d916ac0, given before the changes of f71f18d9. Conditions are with P0's builder.
- **Goal setup:** direction OK, no GO.
- **f71f18d9:** not reviewed by anyone.

## Start here: issues 12 and 13

On `claude/reliability-network-spec` @08b91470b177ab7219a944b083fc40de49bcd994, `.scratch/integrated-design/issues/`: 12 (goal page) and 13 (result page), each with a table per template. Not read by me. Take both to UX with the next version.

`spec.md` beside them has worked examples for data centre, microgrid and hydrogen with calculated figures. The prototype can use them instead of invented ones, labelled as method figures without load flow. The page must show two cases well:

- Data centre: the answer under the project's island rule is dearer than the cheapest set without it.
- Microgrid: all load reaches the goal with one unit, the hospital with none, because it hangs on one feeder. So two goals can have different outcomes; the prototype's answer and curve know only one counted figure.

## Next version: result page

1. **"Reached" (owner, GOAL-REACHED-1, relayed by planning lead 3).** The first slice may say "Reliability goal reached" when the whole 95 % range is within the goal and nothing is held back. Beside it: the network inside the site can still add shortfall. Second mark: "Not validated", first reason no load flow of the outage states. This replaces the prototype's "not decided yet" in the first slice. Change `outcome()` in `data.ts`, the answer block and `check.mjs`. "Certified" disappears. It changes a reviewed state: tell UX.
2. **Offered units.** A second site transformer on the data centre, a second hospital feeder on the microgrid. With one transformer about 44 h a year remain whatever else is added. The data-centre example has two transformers today: give it one, and offer the second.
3. **Island rule.** Sets that break a limit of the project stay on the curve, marked. Beside the answer stands the cheapest set without that rule.
4. "With one fewer" is available whenever such a set is on offer.
5. **States to add:** no upgrade needed; no goal set; an earlier result stays visible while a new run runs, is cancelled or fails; a project not covered yet gets one sentence, no figures, no run.
6. **UX conditions not in the prototype yet:** the baseline's name also in the chart; no green or red when out of date; "Closest design" as column heading when the goal is missed; "Goal 3 h/yr" in the chart; voltage in % in Guided; the "Back to the proposed design" button beside the status text, not inside it; no bar after a cancel; one linked line in Summary; "Interruptions up to 3 min" as label.
7. **Staged words** from the staged FMECA PR (session_01G7qCunLGsge9Q9rwqNKANJ), such as "Investment period 2035 is shown."
8. **Confirmed as drawn** (planning lead): up to three baselines, the default required, a reason for one not calculated; first dimensioning with units and cost on its own line; "not judged" as a state without a number, the limit between short and long with its source.

## Next version: goal setup

1. One home per value: site type, grid connection, CO₂ limit, carbon price and today's reliability goal already have fields. Link to them or move them; never two editors.
2. One term: "Expected shortfall, at most … h per year".
3. Energy not supplied in % of demand ("0.01 %"), not ‱.
4. 3 h/yr is Great Britain's standard for the national grid; the source line says so. No source for the site type means no proposal.
5. Chips from SOURCE-FLAG-1 (session_01G7qCujyeqDQWKBnjSUoCcv). "Confirm all proposed values".
6. A disabled "Save goal" shows its reason as text.
7. Missing values never block. The result says how many assumed values it used, with a link.
8. After a run, changing the goal makes the result out of date, and Save says so.
9. **Owner, PRODUCT-GOAL-1:** hydrogen, ammonia and concentrate start with 99 % of the contracted yearly amount, assumed and changeable. The prototype has typed amounts not delivered, and counts load hours at the concentrator.
10. **Owner, LATE-DELIVERY-1:** a delivery lost in an outage counts as delivered if it is made up within a month (an input, default 30 days). Hours below the contract stand beside it. The prototype has no such input; it only has the choice whether the store may bridge an outage. Settle with the planning lead whether that choice stays beside the new input.
11. Hybrid plant: 97 % of what it delivers without failures is proposed; the owner has not decided.

## Shared campus diagram

Proposal in `design.md` and `prototype/oneline.tsx`. **Not delivered:** the switches builder's session (session_01G7qCumJ87idXC3aNe7J4UB) was inactive. To ask its successor:

1. Do the fields match its data, dead boards and `position_fault_levels` included?
2. Who builds the component? Proposed: the switches package, slice 8, as `CampusOneLine.tsx` with the state input from the start; the result page uses it.
3. How should a transfer switch look?

## Read first

- `p0-contracts-review.md` on `claude/reliability-network-spec` @04715f89d9882f0b87f16ecbf061474315aef4b7.
- `site-types.md` on `claude/integrated-site-types` @6582d3c9d3ced50d9503b795546f657adcc91609.
- The end of `p0-plan.md` on `claude/integrated-design-p0` @e96b7cab15cc346a615617718c556bfb33d56450.

I have not read these three at these commits. Order of the site slices: microgrid, hybrid plant, hydrogen, ammonia, concentrator.

## Who

UX (64) session_01G7qCuiSTqehPvM8WzCxDBb · planning lead (3) session_01G7qCujLQEB3Fe12NXfvBLA · P0's builder: new, ask the coordinator.

## Checks

On f71f18d9: `prepush.sh` passed in full; `check.mjs` and `typecheck.sh` clean. Not checked: a screen reader, other browsers than Chromium.
