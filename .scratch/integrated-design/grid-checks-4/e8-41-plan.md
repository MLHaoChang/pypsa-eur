<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E8-41: the control strategy and the loss that separates the site

Status: ready-for-agent

GK GridSpine (12) gave a GO with conditions, UX (68) gave the words, APPLY-LOSS-1 is decided. All three are below.

## What is left of the finding

The finding was measured before #3107 landed. On master (631971ac) a site with one grid transformer gets a proposal: `_strength` takes the fault level with every connection in service when each outage left cuts the bus off, a finite worst outage counts as before, and `cut_off` names the element. The page says: "The outage of GRID-MV-1 cuts bus HUB off from the grid. These settings are not checked for island operation." `test_a_run_with_one_connection_is_judged_from_the_table_the_study_wrote` holds this on a table the study wrote.

Left: that last sentence is fixed text. It stands there also when the same campus run holds an island check that covers the loss, and it does not say that the check failed.

## The rule as given, and one problem

Rule: the strategy is ready only if the island check covers this loss and passes; without island data it says "loss not judged"; never "validated" or "N-1 secure".

`state == "ready"` is what lets `apply` write the settings. The island check judges the settings in the campus file, so it sees the proposed ones only after they are applied and the study has run again. If "ready" needed the passed check, no proposal that changes a setting could ever be applied.

Proposal: `state` keeps its meaning ("this can be applied"), and the result of the loss gets a field of its own, which the page shows first.

## Build

New field `loss` in `proposal()`, `None` when no outage cuts a converter bus off, else `{"verdict", "reason", "outages"}`. The verdict is the first that holds:

| Case | Verdict |
|---|---|
| The campus file holds no island data, or the run no frequency check | not_judged |
| With the element out, a unit or load of the campus stays connected to the grid: the island check is for the whole site, not for a part | not_judged |
| The run's island check has only the planned scenario: the grid is left on purpose there, not lost | not_judged |
| The proposal changes a control of a unit: the check ran with the old settings | not_judged, "apply, then run the campus study again" |
| `campus_island_verdict.judge(run)` has a failure | fails |
| It has gaps or single results that are not judged | not_judged |
| `judge(run).passes` | passes |

- Reuse: `campus_island_verdict.judge` as it is, `_new_block` for "changes a control", the built campus net of the run for the connectivity question. No new judgement of frequency.
- With several separating outages the worst counts: fails, then not_judged, then passes.
- The ledger line and the page's sentence follow the verdict. "passes" reads as a screening result, with "screening" in the sentence.
- Readers: the page (`cutOffWords`), the chat tool's description, the route's docstring, the results view (`results_displayed`).

## Decided: APPLY-LOSS-1 (24 December 2026, under NIGHT-1; the owner can overrule it on the morning list)

The settings can be applied, and the verdict on the loss is shown. It fits ONE-TRAFO-1: with one transformer the strategy covers the connected case only. Conditions:

1. The verdict, with the transformer named, also stands on the card "Review the changes to apply" and in the chat tool.
2. If the proposal changes a control, the card also shows the verdict for the settings in use now, so that "not judged" hides neither a known fail nor a pass the user would give up. So `loss` gets a second verdict, `current`, from the last run's check.
3. There is no undo, and a battery that was made grid-forming stays so in the next proposal (rule R7). The card says that there is no undo and lists the old values. When the next study fails the loss, the page says so and shows the old values again. To build: the old values must outlive the next hub solve and study.
4. "Passes" is called a screening, never "N-1 secure" or "validated".

A restore button is not part of this. Built on `claude/batch-1222-79`, which holds the newest `control_strategy.py`.

## Tests first

Each row of the table; two separating outages with different verdicts; a transformer that is not at the grid connection and leaves a load on the grid side; a run made by the study itself, before and after apply and rerun; no separating outage gives `None` and the same payload as today; a proposal that is not ready carries `cut_off == []` (promised in #3107). Nine templates before and after.

## Questions to the gatekeeper

1. (Decided, APPLY-LOSS-1.) `state` stays "can be applied" and the loss has its own verdict. (The other way, a new state "ready, loss not judged" that `apply` also accepts, touches every reader of `state`.)
2. Do both `seamless` and `ups_bridged` cover the sudden loss of the transformer? I recommend yes: in the second the site goes dark on purpose and restarts on its gensets, and the check judges that restart. The sentence then says which of the two it was.
3. Does the loss of a transformer equal the opening of the grid connection for the frequency check, once nothing of the campus stays on the grid side? I recommend yes for a screening. The island load flow then still contains the lost transformer; if that matters to you, "passes" needs a condition on it.

## Words (UX (68), 24 December 2026)

After "The outage of GRID-MV-1 cuts bus HUB off from the grid.":

1. Passes: "The island screening of the last campus study passes for this loss."
2. Fails: "The island screening of the last campus study fails for this loss." and a link to the failing island result.
3. No island check: "This loss is not judged, because the last campus study has no island check. Add the island data in the campus file, then run the campus study again."
4. Settings change: "This loss is not judged for the proposed settings, because the last campus study ran with other ones. Apply them, then run the campus study again."
5. Only a part: "This loss is not judged. It cuts off only a part of the site, and the island check is for the whole site. The app has no check for this yet."
6. Planned scenario only: "This loss is not judged, because the last campus study checks only a planned separation, not a sudden loss." and the setting that adds it, by its name on the page.
7. Gaps: "This loss is not judged, because the island check could not judge everything." and a link to what is open.
8. Out of date (no passes or fails from it): "This loss is not judged, because the last campus study is out of date. Run it again."

On the card:

9. "With the settings in use now, the island screening passes / fails / is not judged for this loss." With "not judged", the reason from above follows.
10. "This can't be undone with one click. The table shows the values in use now; to go back, enter them again." Another text is needed if they cannot be entered by hand.

On the page, when the study after an apply fails:

11. "The island screening fails with the settings applied on 24 December. Before, it passed." (or "failed too", "was not judged"), then "The values before were:" and the table. So the kept record also holds the verdict from before the apply.

Guided: the verdict with reason and next step always; 9, 10 and the table of 11 too, where settings can be applied in Guided. Pictures for the PR: the card with a change of settings, and the page in case 11, one of them dark.

## GK GridSpine (12): GO with conditions, 24 December 2026

Both `seamless` and `ups_bridged` cover the sudden loss, and the sentence names which one. Seamless: the site keeps running. UPS-bridged: the site goes dark, the UPS carries only the loads behind it, and the gensets restart the rest. If the run checked both, the scenario the site is set up for counts, never the better one. Planned islanding alone is not judged.

The loss counts as the opening of the grid connection for the frequency part. The island load flow, faults and relays still contain the lost element, so:

1. Earthing: if the lost element, or something on its grid side, is the campus's earthing source, the verdict is "not judged" with that reason, also when the check passes.
2. "Nothing stays on the grid side" includes compensation, filters and earthing equipment.
3. A fail of the island check stays a fail in both cases.
4. An out-of-date run gives no verdict, neither for `loss` nor for `current`. Use the study's own check for that.
5. The connection was closed in at least one judged hour, else "not judged". While the island check does not judge every hour, "judged at the chosen hours only" stands beside "passes".
6. The sentence of a pass says what it does not cover: the fault that trips the transformer (voltage dip, ride-through).
7. The old values are recorded before the write, with the run they belong to. A second apply does not overwrite the first record with values that were proposed themselves.

Tests on top: a transformer that is the only earthing source; a capacitor bank on the grid side; a stale run; a run with both scenarios and different results; two applies in a row.

The old values can be entered by hand in the unit's Controls block (mode and every field, both modes). To check: a unit that had no control before.

## Comments
