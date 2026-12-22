<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Frequency cuts: a failed loop leaves nothing behind, and old cuts are not used silently (E8-34, E8-35, E8-39)

Status: E8-34 and E8-35 have a GO with conditions (GK GridSpine, 22 December, on f47e75d42c); E8-39 waits for one

Findings: `claude/engine-check-e8-loops` @a9b7d8280, issues `e8-34` and `e8-35`. A frequency cut is a minimum of inertia, headroom or droop gain that the campus run asks of the site's solve at one hour. The loop applies the cuts, solves the site again, runs the campus again, and repeats.

It starts after two open pieces that change the same file: #3095 ("all pass" while the campus still fails) and the branch for GridSpine 02 and 03 (the campus follows the solve). Its own PR, apart from the campus asset choice.

## E8-34: the loop fails, its cuts stay

**Today.** The loop writes its cuts, then solves. If the solve is infeasible, the cuts stay and every later solve is infeasible too. The proposal causes it: it offers 373 MW for a battery that may be 60 MW at most.

**Change**
1. **A failed solve in trial N puts back the project's files** from before that trial, the way a lost edit right does today (`_restore`). No result was saved, so nothing on disk was made from those cuts. If trials 1 to N-1 ended well, their cuts and their design stay, as they belong together.
2. **A failed campus run after a good solve keeps the cuts.** The saved design was made with them. The message says so.
3. **The message names the limit:** "Trial 1 has no feasible design: the battery may be 60 MW at most, and the cut at hour 12 needs 373 MW. The cuts of this trial were taken back." The reason comes from the estimate, not from the solver, which names no cause.
4. **The proposal knows the limits.** `cut_estimates` leaves out a unit that cannot grow that far. When no single unit is enough, it checks whether all of them at their limits are. Only if even that is too little is the cut marked "cannot be met", with the largest value the site can reach. The loop then does not start.

**Tests.** The finder's hub with the battery limited to 60 MW: plain solve 21,938 EUR, the loop, plain solve again 21,938 EUR, cuts file byte for byte as before. Failure in trial 2 keeps trial 1. Two units that only together meet a cut: it stays applicable.

## E8-35: cuts found for an earlier site

**Today.** Cuts are fixed numbers. When the load falls from 20 to 16 MW, they stay: 382.9 MW of battery and 47,642 EUR, against 262.5 MW and 35,602 EUR from a fresh start. The page doesn't say that they belong to an earlier site.

**Change**
1. **Each cut stores what it was found for:** the inputs that decide the frequency at that hour. These are the loads, the units with their typed limits and frequency data, the island settings and the campus file's typed values. **Sizes the solve chooses are left out**, or each trial would make its own cuts look old. #3081 records a solve's inputs; I use that record if it can leave out sizes.
2. **On a difference the solve doesn't use the cuts** and says so in its log, on the status card and on the cuts page: "6 frequency cuts were found for an earlier design and are not used. Run the loop again." They stay listed, with "Run the loop again" and "Take them back".
3. **The loop starts without old cuts.** Today it only ever tightens, so it would keep them.
4. **A cut from before this change has no record of its inputs.** It counts as "not known": it is used as today, with the note "It is not known which design these cuts were found for".
5. **Reports** that show the cuts carry the same note.

**Tests.** The finder's table: 16 MW after 20 MW gives the figures of a fresh start. A new size from the solve, a new name or a moved unit on the map does not make cuts old. A load that grows does. A second loop on its own result changes nothing, as for the reliability loops.

## E8-39: the end depends on the start

**Today.** For the same 20 MW site the loop ends at 382.9, 327.4 or 268.2 MW of battery (48,042, 42,489 or 36,571 EUR). The cuts are found for the design at that moment and never loosened. A small first battery asks for much, and the design keeps it.

**Change**
1. The loop starts from the design without its own earlier cuts (condition f below).
2. **When a design passes, or only failures without a cut are left, it goes on looking for a cheaper one.** It asks the campus run what the final design itself requires, replaces the cuts by those values, solves and checks again. It goes on while the design still passes the same checks and gets cheaper by more than the solver's gap.
3. Then it takes cuts back one by one, the dearest first, and keeps each removal that still passes the campus run.
4. The kept design is the cheapest one that passed, not the last one. The limit counts solves, and the result says which solves were left out.
5. **No claim of least cost.** A cut is found at one design and may exclude a cheaper one that also passes. Where the formula behind a cut depends on the design, the cut is not valid for every design. The result therefore reads "the cheapest design this search found". It says "least cost" only if every cut in force is shown to hold for all designs.

**Tests.** The three starts end within 1 % of each other. A grid of battery sizes on the same example, each checked by the campus run, gives the reference cost.

## Questions for GK GridSpine

1. **Old cuts: not used, or used with a note?** Without them, the next plain solve can give a design that fails the frequency check until the loop has run. With them, the design is too large. My proposal, as the coordinator's: not used, because the campus run then shows the failure openly, and an oversized design shows nowhere. The status card must carry the note, or the first case is hidden as well.
2. **Which inputs decide the frequency at an hour?** Is my list under E8-35, point 1, complete for all three kinds of cut?
3. **Point 4:** is "used, with a note" right for old projects, or should such cuts also be left out?
4. **E8-39:** which of the three kinds of cut hold for every design, so that the solve never excludes one that passes? For the others I propose steps 2 and 3.

## GK GridSpine's conditions on E8-34 and E8-35 (22 December)

**Inputs, two lists.** *A difference means not used:* snapshots, weightings, periods; load, availability and outage series; the grid connection's limit; which units exist and the sizes the user fixed; per unit control mode, inertia, droop, time constants, current limit, minimum load, start time, unit size, committed or not; frequency limits, scenarios, event settings, nominal frequency, UPS and critical loads; a version number of the engine's frequency rules (#3124 changes E1). *A difference means used, with a note that names it:* prices, costs, discount rate, CO2 settings, minimum and maximum sizes. *In neither:* sizes from the solve, and everything `refresh_ratings` writes, units it adds included. The solve's own record says "cuts not used". The note on cuts without a record also says that the design may be larger than needed.

**E8-34**
- a. Put back after every solve that does not complete, not only an infeasible one.
- b. Put back only what the loop wrote. If the cuts file is no longer the loop's own text, leave it and say so.
- c. "Cannot be met" must be a proof: every unit at its largest size and in its most favourable operation. Without such a bound the cut stays applicable. Tests: a cut that only redispatch meets, and one that only an idle genset meets.
- d. Name the cause only when that bound proves it. Otherwise: "no feasible design with these cuts; the cause is not known".

**E8-35**
- e. The record comes from the inputs of the campus run that proposed the cut. Refuse to start when that run is out of date.
- f. A first solve and campus run without the old cuts, not counted as a trial. If it fails, everything goes back.
- g. The loop also starts without old cuts when only the second list changed.
- h. List every caller of `load_applied_cuts`. Each result says whether cuts were used, and a comparison of a case with and one without says so.
- i. Other loops write minimum sizes: that does not drop the cuts. One test.
- j. After a solve that leaves cuts out, the earlier campus run is out of date.

**More tests:** time axis from 1 h to 3 h: not used; only a price changed: used, with a note; an edit between campus run and loop: refused; rule version changed: not used; the user takes a cut back during trial 2, which then fails: their change stays.
