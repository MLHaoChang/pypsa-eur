# Interruptions a year (integrated design, issue 04)

Session `session_01G7qCumu8HVeYLgwxhyGRNU`, builder. Written 31 Dec 2026, 10:25Z. The session ends after this note. Nothing is unpublished.

## Pull requests, all open, none merged

| PR | Branch | Head | State |
|---|---|---|---|
| #3314 count at one site | `claude/outage-frequency` | a2b5055dbb8ed428cb9cc5a9a1308151f129003c | all approvals are for older heads |
| #3328 grid areas, feeders | `claude/outage-frequency-areas` | 4c60dc85de63874bb9c56fbc56acf45d4e864f58 | the same |
| #3331 range, goal | `claude/outage-frequency-range` | d4ade06c922270c3bb2bac1c41e7ad303da83cef | the same |
| #3343 draw until the goal is decided | `claude/outage-frequency-draws` | 68b0d1ef6eb2452dd8a9abce34237fe872b428cb | old base, waits for #3331 |
| #3335 bad ends of switchgear, protection, cooling | `claude/bop-bad-ends` | e4ba17dec790b42f7a09721aceae2d7673b111ce | old base, follows #3656; nothing reads the values yet |

#3331 contains #3328, which contains #3314. Merge forward only, never rewrite history. The three hold #3484 @d44c4241 and #3485 @eac19439, both in master now.
Pushed 31 Dec at the coordinator's request, although the merge lead had asked to hold the push until #3636 (now #3656) is approved. So one more push each is needed for #3656.

## Next steps, in order

1. When the merge lead says that **#3656** (`claude/assumed-range-values-3`; replaces #3295 and #3636, both closed) is approved: merge it into #3314, then #3314 into #3328, then #3328 into #3331. Do not take 290baf48 or b73309a2 in. At #3656 @82082a04dff704eb549f88c6cc91b1854628264c all three merge without a text conflict (tried with `git merge-tree`; **no test was run on that join**). For `tests/shard_times.json` take #3656's file and add only the new tests.
2. Check by name that no test of either side is lost or renamed back.
3. Run the checks below. #3656 changes failure data, so the template counts may move: compare with and without the join, and send before and after to the coordinator if an example figure moves.
4. Push each branch once; update the PR texts.
5. Ask for renewals in one round, on all three: GK A2, second pass, UX (new sentence `GRID_LINK_CHANGES`), Security. Tell GK A2 and second pass that the runs reported for 49f0acfb may have used HiGHS 1.14.0 (corrected in #3331's text).
6. Then #3343 (join #3331), and #3335.

No engine revision is needed: no stored result changes. 17 and 18 are promised to #3385 and #3404. Those two come after this stack and are not to be merged into it.

## Known gap in #3331: planned maintenance or hourly limits on the connection to the grid area

If the grid can supply less than the connection can carry, the upper end can be **too low**. In the test's site one outage gives 4,380 interruptions a year, the upper end says 2,242. It is **named, not closed**: the period carries `GRID_LINK_CHANGES`, and no goal reads as reached. Test: `test_a_grid_that_fills_a_changing_link_in_part_is_named`; code: `unseen_outage.grid_link_changes`. To close it, bound the hours inside and outside the window apart. Not built, no issue filed yet.

## Checks on d4ade06c (HiGHS 1.16.1, 31 Dec)

- 199 of 199 related backend test files pass, also `tests/test_investment_case_tripwires.py`; `python smoke/template_parity_fixture.py` 0; `python tests/run_qa_drivers.py` 34 of 34.
- Counts of all nine templates unchanged. Search: 53,253 outages, none above the upper end.
- `scripts/coord/prepush.sh` passes; mapped backend tests and random order were cut off at 600 s with no failure. The batch's CI must cover the rest.
- Not run: `tests/test_template_names_in_engines.py` (the merge lead asks for it on the join with #3656); the full set on a2b5055d or 4c60dc85 alone.
- Scripts and how to run them: `.scratch/battery-turns/README.md` on `claude/battery-turns-search` @165f331bb219a72898ad22451b28ce09ff0ce0f9.

## Owed later, not started

- **First page that shows the count** needs a UX look. Before it: `BATTERY_CUT_OFF` names the battery and ends "The upper end leaves out the interruptions this can cause in outages too rare for the simulated years."; `EITHER_WAY` puts the advice last: "… The number of interruptions can be higher, or lower where a longer shortfall joins two into one. Join the parts, or study each one on its own." (UX on #3331).
- #3343: a test for the units that stand in each period (`shares_at` in `unseen_outage._parts_out`), asked by the second pass. Guide page `load.critical_load.md` (`claude/guide-critical-load` @b9a9a984bf, no PR): add UX's "Mark also what a critical load cannot run without, such as its cooling." and "The bus itself is not marked as critical, so the office is not critical."
- PR for `claude/template-measure` @09c063053959a2b2544e023162a7e6b9dc8f68c4 (measuring tool).
- E4-54 part b: ask "Can the other load be switched off automatically before the critical load?" (Yes, No, Not known); failed shedding 1 % assumed, bad end 6 %.
- Effects of known size: switchgear, protection, cooling faults, 3-minute setting. Until then no goal reads as reached.
- An interruption goal in the studies; the staged hydrogen hub again once reliability join b lands.
- Four tests owed after #3504 (no condition): `margin_words` gives one number where all periods have the same; the report names no deciding hour in a period without a margin; the solve's stored `reserve_margin` is the highest, not the dict; the check before the solve names the period's own margin when it can't be reached. Optional (UX): `SummaryTab.tsx` "none asked for" in a neutral tone.
- If #3324 (fuel tank) lands: `run_up.before_alone` and `stores` must count a tank like a battery.

## Files

New modules of this stack: `services/adequacy/outage_frequency.py`, `feeder_interruptions.py`, `outage_range.py`, `unseen_outage.py`. Shared with others: `mc.py`, `mc_zonal.py`, `run_up.py`, `demand.py`. `claude/outage-frequency-battery-order`, `-rare` and `-notes` are older side branches; the landing does not need them.
