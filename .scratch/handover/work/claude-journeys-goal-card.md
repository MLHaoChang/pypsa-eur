# claude/journeys-goal-card (PR #3675)

Session `session_01G7qCumW1EjKMH9VUN6b8zK` (builder UVN6b8zK), closed in the owner's wrap-up of 31 December. The taker is named in `.scratch/handover/work/UVN6b8zK.md` on `claude/merge-batches-list`.

## Finding

The nightly template journeys (full mode) were red on master at "decide: save a goal of 2 h/yr in section 8". The app is not at fault. Commit 6d43e22f moved the allowed shortfall into the card "Goal of the integrated design"; its old places (Guided section 8, Expert solver settings) show the value and a link to the card. The scripts still typed into, or read, the old field.

## What is on the branch

- #3600 @a42376cb merged in (it lands first and changes the same script); no hand work.
- The repair of commit cf86fb68 (another session's, on #3656's branch, not landing there) taken over onto #3600's script: helpers in `template-journeys-lib.mjs` (`shownGoal`, `waitForGoal`, `saveGoal`, `openExpertGoal`), the three places in `smoke-guided.mjs`, gap 06 as two normal steps with each template's own limit, the reason of an open gap in the report. One line joined by hand: `eh_site` keeps #3600's `noSite` and the repair's `limit`.
- From this branch's first version: `saveGoal` waits for the card's check before it clicks (the Save button is disabled meanwhile, longer than a click waits on the staged concentrator), and the click and the wait for the stored answer start together.

## Proof

- First version of this branch (master 01dbd662): full mode, all ten templates, 10 of 10.
- This head: full mode, `eh_microgrid`, `eh_h2_hub` and `eh_concentrator_staged`: 3 of 3, 31 of 31 steps each. The second study run is still checked to use the 2 h a year; the Expert edit (3 h a year) is read back in Guided after a reload.
- `smoke-guided.mjs --phase P24` was run and stops at its first click, before it reaches the goal: `getByRole('button', { name: /Data Center Energy Hub/ })` matches two cards since the staged data centre exists. That line is master's own and is not touched here; no workflow runs this script. Its three changed places are checked for syntax only.

## Not done

1. `smoke-guided.mjs`: the template cards need an exact name (five places with `new RegExp(TEMPLATE_NAMES[...])`); then P24, P25 and P26 can prove the goal line.
2. The guided tour still points at the old field: `backend/data/guides/eh_fmea_guide.json` step 8 (`hub-goal-lole`); `test_guides.py` and `HubDesignPanel.flow.test.tsx` pin it.
3. A full ten-template run on this exact head (three were run).
4. Idea for the short mode, not built: run the save-and-show part of the goal step on one quick template (`eh_microgrid`, about 30 s) without the second study run. It needs no study and would have caught this fault in PR CI.

## Reviews

The three scripts are gate files (`scripts/coord/gate_files.py`): GK app, second pass (17) and Security on the exact head, then the owner's yes through the coordinator.
