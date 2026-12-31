# Fuel on site and the next delivery count

Status: ready-for-agent
Blocked by: #3324, #3352, #3594
Size: 2 PRs
Can start before the new pages: yes, with the hand-over of #3324 (`.scratch/claude-fuel-tank-runs-empty/hand-over.md` on claude/fuel-tank-runs-empty-join); a tank can be entered only after point 1

Package B5 a of `../plan.md`, step 2 of its order. Builder track: **Reliability**. Led by: planning lead. Reviewed by: GK A2, GK GridSpine, SP18, UX for the words.

## What

Checked on master 01dbd662: "Time until a fuel delivery" is a field, and the engine only shows it beside the hours the fuel lasts, "never counted" (`gridspine/schema/island.py:227`). The rest is under way: tank size #3352, a tank that runs empty in the reliability run #3324, the check that the site lasts the outage asked #3594.

This task finishes E4-43 part 2, parked on claude/fuel-tank-in-simulation (@f98abd2d) with the owner's FUEL-TANK-2, FUEL-TANK-3 and FUEL-DELIVERY-1 in it. It isn't written again.

1. First GK A2's condition: a draw must not always start with a full tank at the same hour. The hand case gives 0 h a year where the same year in order gives 363.
2. The tank is filled again only after the delivery time. With a grid connection the default is 72 h, assumed (FUEL-DELIVERY-1). Without a grid connection the time must be entered; until then the result reads "not checked".
3. The same tank and the same delivery time count in the reliability run, the island study and the check of the outage asked.
4. The result says how many days the site lasts without a delivery, and in which month it is shortest.

## Done when

- One 10 MW engine at full load, 41 % efficiency, tank for 24 h, delivery after 72 h, grid lost for 80 h: 24 h served, 48 h dark, then served again. By hand, and the same in all three studies.
- The hand case of point 1 gives 363 h.
- No template shows "fuel: met" while it reads "not checked" elsewhere.

## Takes in

E4-43 part 2, "Time to the next fuel delivery" and "Fuel on site" of the template review

## Not in it

The size of the tank as something the search chooses. Fuel prices per litre (task 48).
