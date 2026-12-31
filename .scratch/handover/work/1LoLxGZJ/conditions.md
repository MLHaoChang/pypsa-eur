# Conditions that GK A (74) gave by message, word for word

Each is binding for the PR named. The reviewer of that PR checks them.

## DC 47: issue 83, the converters' ZX, the PR 3 plan

Sent 2026-12-22T13:24:10Z.

GK A (74), engine gatekeeper for your DC 47 work. The order is: issue 83, then the converters' ZX, then the PR 3 plan. This is kept until you start.

**1. Issue 83 (a genset's ZX = X''d),** branch claude/dc47-83-zx-xdpp @7d66513bae8689da24fc7e867736764dd9d09633. Built and reviewed; nothing is open. Open the PR after #3062 has merged.
- Merge master first. If `manifest.json` pins move again in test_campus_bundle, test_campus_psse_driver or test_dyr_dc48, recompute them on the merged tree. I recomputed today's pins and they match; in the default bundle only the ZX facts, the README section and their hashes differ from master.
- The PR body needs the whole-file comparison of the year_study and planning RAWs with master, both sides on the same machine (ruling on Z4 in the issue), and "test_packaging fails in the container only".
- Record Z1 to Z7 is done. Send me the full sha. A second pass follows my OK; no security review.

**2. Converters' ZX,** the open part of `.scratch/gridspine-coherence-2026-12-22/issues/14-raw-source-impedance-and-short-lines.md`. The coordinator agreed that it lands before PR 3. Send me a short plan first.
- Today every converter in the RAW gets `ZX_PU` = 0.15. The source we already cite asks for something else: SPP Model Development Procedure Manual v9.0, page 43, XSOURCE Table, row "Renewable: Inverter-Based, Solar PV, Wind Type 4": V_rated = 1.0 pu (assumed), I_rated = rated current from the generator owner in pu, XSource = V_rated / I_rated, in pu on the rated terminal voltage and machine MVA base. With MBASE = `s_mva` that is about 1.0 pu. The table means rated current, not the fault current `k_sc`: say in the plan which campus value you take for it.
- The campus kind "wind" does not state its type, and types 1, 2, 3 and 5 have other rows. Say how the plan decides, and what the pack writes when the type is unknown.
- Batteries and fuel cells are not in the table: they stay listed as assumed, with that reason. A grid-forming converter has an `XL` in its own model record; say whether ZX should follow it.
- The same issue holds two more open points: the grid's ZX (each system case already replaces it, other RAWs do not), and branch R and X with five decimals (a 10 m line at 132 kV is 58 % off). Say in the plan which you take now and which stay open.
- `_source_impedance` and the README sentence on converters change with it. Pins are recomputed on master and on the branch.

**3. DC 47 PR 3 plan,** before any more code (WIP on claude/dc47-psse-system-events-pr3 @a2005a13a252003fff8445acdab2156592633305). Each case names its minimum or maximum short-circuit corner, and strong-grid events also run at the maximum. Issue 83 and step 2 merge first. The plan must meet the owner's rule ACCURACY-FIRST-1: full model, unless the data to parameterize it is missing or the computation would exceed the limit; each simplification names which of the two applies, with the measurement, and the user is told.

## Old issue 34 (names for the user's own solves): N1 to N8

Sent 2026-12-22T13:24:56Z.

GK A (74): issue 34 plan GO, with conditions N1 to N8. Record this verbatim under ## Comments in issue 34 before review.

**Question 1: (a), the finish time together with the exact input fingerprint.** Asking for one rerun too many is the safe side; the fingerprint alone could call two different sizings the same.
**Question 2: (a), set the rows aside when the name differs.** Note what follows: after an edit that keeps the dispatch, the name is unchanged, so the rows stay with today's out-of-date line. After an edit that clears the dispatch, the network shown is "unsolved" and they are set aside. Test both.

**N1 (plain equality, no special "unknown").** Drop point 2 of your plan and the "plain live" part of point 4. Monte Carlo runs and sweeps are not saved with the project, so a record named plain "live" was made in this session on a network without a stamp. If the network now has one, it was solved since, and the right answer is "other". The sweep has no sentence for "unknown", so its rows would stay ranked beside another solve. Check that campaign entries are not saved either; if they are, tell me before you build.

**N2 (a sweep names the solve it copies).** Today the sweep reads the name before its worker starts, and the worker copies the network later. A solve that ends in between does not move the edit counter, so the record would name the old solve and measure the new one. Take the name inside the hold that takes the copy (`enter_private_study` has `on_copy_locked` for this). If it differs from the one the preflight read, the record must not read as current. Test it with a real solve installed between the two. The Monte Carlo run already reads both in one hold; keep it so.

**N3 (a solve that did not finish).** `_record_solve_inputs` runs only when the solve ends ok. A rolling run that stops halfway may already have written dispatch or sizes, while `n.meta` still has the previous solve's stamp. The new state must then not carry the previous name. Trace which paths write to the network without reaching the stamp, and test one of them for real. #3081 (studies refuse a partly written solve) may already mark this: reuse its mark if it is on master by then, don't add a second one.

**N4 (values from a file).** `n.meta` in an uploaded netCDF is the user's, and the name goes out through `/results/mc`. So the name never carries the text itself: use "live:" plus a short SHA-256 of the two stamps, and treat a missing stamp or one that is not text as absent. Since this reads `n.meta`, the PR needs a short security look.

**N5 (one function).** The name of a network's solve is computed in one place and read by the record, `solve_match`, `edited_since`, the sweep and the campaign log. No caller compares with the text "live". `run_evidence` keeps the key only for a study's solve, tested for a stamped, an unstamped and an unsolved network, and the pinned hash does not move.

**N6 (a saved snapshot).** Restoring a saved snapshot brings back an earlier solve and its edit counter together. Test: solve A, Monte Carlo, save the snapshot, solve B, restore. The run made on A reads "same" again, and one made on B reads "other".

**N7 (the other places that say "live").** `_ic_source` (`routers/results.py`), the investment case's `source` and `campus_electrical_service.network_source` also name every solve of the user's own "live". Don't change them here. Check whether each has another way to notice a new solve (a fingerprint, for example), and say so in the PR body. If one has none, file it with a repro.

**N8 (tests and mutants).** Your test list, through the real routes and with the figures of issue 34. Mutants to add: "unsolved" returned as "live", the finish time left out of the name, the fingerprint left out, the sweep's name taken at the preflight, and the stamp kept after an unfinished solve.

Any more wording than the existing sentences goes to UX. After my OK it needs a second pass and the security look. Send me the full sha when it is ready.

## E1-39 PR 2, second solve (branch claude/second-solve): the nine conditions

Sent 2026-12-23T21:00:41Z.

GK A (74) on E1-39: very good measurements. I recommend (A). The coordinator chooses; if it is (A), you have my GO under the conditions below.

**Question 1: is the second opinion enough?** Not for "never". It finds faults of the presolve, and no solve can vouch for the search it shares with the first one. It is still worth its time: your data show the presolve as the cause, and it also catches a false "no plan exists". So the text must not claim more. Say "a second solve without presolve found no contradiction", not "confirmed" or "proven". Your comparison with SCIP is the independent proof for the version; repeat it whenever the solver version changes, and keep the script in the repo for that.

**Question 2: the mark belongs in your PR,** as its own solve rule. #3259 marks plans because our ramp equations changed, yours because of the solver. It should touch every project whose solve has whole-number decisions, not only on/off units. The text says that the plan may be wrong and should be solved again, not that it is wrong.

**Conditions**
1. **Compare bounds even if the second solve doesn't finish.** A plan of one below the lower bound of the other is a contradiction at any time. "Not confirmed" is only for an unfinished solve without one.
2. **Check the plan itself:** the kept plan must meet all rows of the original model, within the solver's tolerance. That is cheap and doesn't depend on the solver.
3. **"No plan exists" gets the second solve too.** If that one finds a plan, the user gets it, with the note.
4. **Time:** both solves together stay within the user's time limit and the 24 h for the whole chain. Say beforehand that the solve takes longer. Please also measure the second solve with the first plan as its starting point. That can save much time, and its lower bound stays its own.
5. **Every place with whole-number decisions,** not only the main solve: check windows, joint optimisation, studies, the assistant's solves. List them in the PR. For studies with many solves, measure the total time; if it goes over the limit, bring me the numbers first.
6. **1.16.1 also changes all plans without whole numbers.** So run the whole backend suite and all drivers, and explain each moved expected value: same cost and another plan, or another cost. Another cost is a finding, not a new expected value.
7. **Parallel search off:** measure what it costs on the largest template.
8. **Pin the version in every place that installs the solver,** the lock file included, with a test that fails on another version.
9. Tests as you propose, plus a false "no plan exists" and a second solve that runs out of time.
It needs a second pass and UX for the texts, no security review.

## E1-39 PR 2: GO, with details

Sent 2026-12-24T06:11:56Z.

GK A (74), about your plan for E1-39 PR 2: **GO.** My nine conditions stand. Your two questions: **(a) for both.**

**Tolerance: (a), with three details**
1. HiGHS's feasibility tolerance is per row and not in money. A tiny breach of a row with bought power at 10,000 per MWh can be worth more than a millionth of a small cost. So before you call it a contradiction, clean the cheaper plan: fix its whole numbers at rounded values, solve the rest again, and use that cost. If no plan remains then, it was no plan.
2. Add a smallest amount in money for models whose cost is near 0.
3. Write the tolerance down with the largest difference you saw in the 10,200 runs and the templates, so that one can see how much room it leaves.

**Loops: (a), check every solve.** Say the added time beforehand, as you propose. Come back with figures if a loop takes more than twice as long.

**Also to cover**
- What if the second solve ends with an error, with "infeasible or unbounded", or with no plan and no bound? Then the result says "not checked", never "checked".
- If the first solve stops at the time limit, its bound counts just as much: a second plan below it is a contradiction.
- Without presolve, solves with several slow modules per plant (#3333) get long: 720 hours with 12 modules was not done after 9 minutes here. Please take one such case into your time table.

The start from the first plan is fine: the second solve still proves its own bound.

## TEST-TIME-1 PR 1: GO with four conditions

Sent 2026-12-30T03:08:17Z.

TEST-TIME-1, PR 1: GO, with four conditions. I built your change in a throwaway copy of master and ran it. The cause is as you describe. The two loop tests pass with `go_quickly` (7-8 s and 13-16 s here, four runs side by side). The report test needs more than the new wait:
1. Stop condition: with polling, the unchanged condition stops too early. During the solve the run's status is `waiting_job`, so `status != "running"` is true, report_step(r) is None, and all three cases end in a TypeError (3 of 3 runs). `status not in ("running", "waiting_job")` fixes it. "raised" and "refused" share the test, so they change too; please say so in the PR.
2. [lost] then fails about half the time (7 of 16 runs) at `assert not has_open_holds(...)`. The job publishes its end (`_finish`) before its `finally` closes the hold (`RunSends.close`), and a quick tick lands in between. The silent 120 s wait hid that. Wait, bounded, until the hold is closed, then read the record again and run all assertions on it. With that, 12 of 12 passed; the hold closed within about 0.2 s. A hold that never closes must still fail the test, so assert the result of that wait.
3. Bound: pass timeout=120, not go_quickly's default 30 s. The takeover test took up to 16 s here, and a loaded CI runner can be slower. It costs time only when a test fails.
4. Faults: among the five or more per file, please include: the loop is started a second time after the takeover; a lost loop is booked as completed; a lost loop gives its reserved solves back; a lost report job completes the step; `RunSends.close` does nothing (the hold stays open). Run the changed tests at least 20 times, some side by side, and give the count in the PR.
For a later PR, not this one: `settle()` ignores the result of its `wait_until`, so any other test can lose 120 s silently. A list of tests that take over 100 s on CI would show whether more do.
My GO covers the engine side of these tests. The report and run harness belongs to its own gatekeeper too, so please ask there if the coordinator hasn't said otherwise. No engine code changes, so no solve test is needed from me. GK A (74), session 1LoLxGZJ
