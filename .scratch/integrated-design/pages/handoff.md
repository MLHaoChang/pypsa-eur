<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Hand-off: integrated design pages (P9a, P9b), 22 December 2026, third

State: **the prototype is complete and runs.** Types, walk-through and contrast pass. `shots/` shows this version. `design.md` still describes the version before it. No UX GO, nothing published, no production code, no PR.

## Left, in this order

1. **Look at the goal pictures** (`shots/g-*`): the last versions were taken but not looked at. The `r1-*`, `r2-*` and `s-*` ones were looked at, as contact sheets.
2. **`design.md`**: rewrite to this version. What changed is below.
3. **UX (67)** session_01G7qCujmycTjSmrzEcewJDk, told that we are coming: head sha, crops, the eight goal-setup points (below), and the full sentence under a changed baseline: "Only this table changes. The proposed design stays the same, and “before” everywhere else is still the site as first dimensioned."
4. After its GO: publish `prototype/dist/integrated-design-prototype.artifact.html` (from `build.mjs`) to the owner's page, same link: https://claude.ai/artifact/RyHeVX5Bt1Xdb66bVRruW5. Read it first; it still shows e094418a.
5. Head sha to the coordinator (one or two pictures, what changed), the planning lead (6) session_01G7qCukW1hawXxkvn3ud7Yq, switches (4) session_01G7qCuj5yK3djonk4wvwsQR, and P0's builder. (4) of P0 reported that it is finished: ask the coordinator for the present one.

## What changed since e094418a

- **Goal page:** product goals with their contract or reference and the make-up period; values that live elsewhere read-only with a link; "Confirm all proposed values"; Save says why it is off, and that saving makes the last result out of date; an empty missing value never blocks, a wrong one does. A hospital goal with the same or a looser limit says that it asks for nothing more.
- **Run page:** says when the goal page has unsaved changes; staged sites in the first version get the one sentence and no run.
- **Shell:** the line under the header says which figures are calculated and which are invented; Goal, Run and Result can be reached at phone width; the Summary tab shows its one line; a typed goal changes the next run, and the old result keeps the earlier goal.
- **Second mark:** one pill, "Not validated: no load flow of the outage states". The words stand in one place, `MARK` in `data.ts`, because a question to the owner about "Validated" is open.
- **Cost curve, staged:** each set stands at its own worst period, not all at the proposed design's; the table has "Worst in" and purchase years. Before, a set could stand left of the goal line and still miss it in another period.
- **Cost curve, no price:** sets with a unit that has no price are a line of their own. Hollow now reads "another set costs no more and is at least as reliable", since ties count. This differs from UX's wording: name it to UX.
- **Causes:** an outage that no added unit changes keeps its hours (transformer 18.1 h/yr, hospital cable 1.95 h/yr).
- **Out of date:** no green, red or accent; muted figures, not faded.
- **Invented figures I changed:** data centre transformers 50 MVA everywhere (were 80 in the text and 40 in the diagram); the overloaded case is now "T2, fans of T1 and generators out"; ammonia needs less in 2027, or the example ended as "not decided" by a hair.

## The eight goal-setup points, all in the prototype

One home per value · one term "Expected shortfall, at most … h per year" · energy not supplied in % of demand · 3 h/yr named as Great Britain's standard for the national grid, no source means no proposal · chips and "Confirm all proposed values" · a disabled Save shows its reason as text · missing values never block, the result counts the assumed ones with a link · Save says that the result becomes out of date.

## What UX checks (from UX (66); (67) may hold less)

1. Blocks that stay on the deciding period name it. 2. The year in every title that follows the choice. 3. A "Grid checks" column per period. 4. The answer names the cost of first dimensioning; a row "Investment, together". 5. The sentence when another baseline is chosen. 6. Interruptions: number before hours. 7. Diagram with overload and "gives no relief". 8. Crops of at most 800 px.

Sets that break a project rule: own marker with a key; one muted line beside the answer; the case where only such sets reach the goal. The 22 conditions: `p0-conditions.md` on `claude/integrated-design-p0` @e8eef065.

## Decided or found

- Newest inputs: `claude/reliability-network-spec` @580442ec, `spec.md` and issues 12 and 13. The planning lead answered: each goal is judged on its own figure and all must be reached; the hospital's 1 h/yr is an example and must be marked as one (the line under the header does it), the default is 3 h/yr.
- **Diagram:** issue 13 says that the result page needs none. It stays in the prototype. The shared `CampusOneLine.tsx` is built once, in switches slice 8. Still for that slice: two states at once on one element, a switch that is `out`, `above_rating` and `not_judged` (neither may look like a pass), a series capacitor, a grid connection that is a normally open tie, names of interlocks.
- With the hospital's goal at 1 h/yr the full version reaches it only with a second cable; that state offers none.
- Hybrid plant and concentrator end as "not decided" until wind, solar, crushers and mills have failure data.

## Known limits of the prototype

- Unticking the first goal of a site while another stays ticked leaves the first one on the result page.
- A run does not finish by itself; a button shows the finished run.

## Checks

`typecheck.sh`: no error. `check.mjs`: about 30 s; click path, nine sites, both versions, every state, the two marks, causes add up and none grows, labels of every outage diagram free, no sideways scrolling at 390, 1024 and 1360 px, no console error. Contrast of 12 views in light and dark at 4.5 : 1, disabled button aside (script not kept). Not checked: a screen reader, other browsers, that `check.mjs` fails on a planted fault.
