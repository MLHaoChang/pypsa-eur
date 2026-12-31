# E4-23: the simulation runs the site as a network (step 1 of 3)

The plan sent to GK A2 on 29 December, and GK A2's GO of 31 December with ten points. **Where the two differ, the ten points hold.** No code exists yet. It starts on the coordinator's word, not before 4 January 17:00Z, on the head of #3497.

The three steps, one PR each: (1) the simulation, for sites without loads that must stay on; (2) the same for sites with them, compared with today's pockets by enumeration, and only then do the pockets and `hub_parts` go; (3) the screening: single outages exactly, the rest as a named upper end.

GK A2's conditions of 29 December for all steps: room enough for every unit state (proof, or a flow per state); each part keeps its own battery energy, and #3485's rules on who helps first hold inside a part; branches also in `joint_outages`; project groups and maintenance windows apply to branches; a branch without repair time stops the run by name (as #3473); until step 2, sites with must-stay-on loads keep pockets and #3497's upper end, and no hour counts twice; no branch data gives the same result bit for bit; equal states are kept; the result says that switching counts as immediate and voltage isn't checked.

## GK A2's ten points (GO, 31 December)

1. Losses belong in step 1. An LP per lossy branch each hour = 2,000 draws x 8,760 h x 3 ms = 15 h. So: branches form a tree -> work losses out branch by branch; LP only for rings, or where units/batteries on both sides leave a choice. Test compares both on random trees. FIRST check whether today's inputs already raise the load by a link's losses: never twice.
2. Yes: most load now, then most energy left. And one last fixed tie rule (battery order of `connected.store_order`), so figures don't depend on solver version.
3. Yes, steps may land apart. Until step 3 the screening names the branches it leaves out and never says "reached" on its own; "missed" stays.
4. Proof in point 1 is right only without rings of lines/transformers. Two side by side ARE a ring: 1 MW and 2 MW with equal reactance carry 2 MW, not 3 (PyPSA: load 3, 1 not served; with x 0.1 and 0.05 all served). In a ring prove with the flows the reactances give in the worst state, else solve. `single_feeds._ring` finds rings. Add this pair as test, equal and unequal.
5. "At most its size": what the solve allows: size of that period (all building steps, `period_capacities`) x `s_max_pu`/`p_max_pu` of that hour. A branch sized exactly to its peak must not read short from rounding: same tolerance as for units, with a test.
6. Branch links = only electricity to electricity, by #3497's rule. Electrolyser / fuel cell stay as today.
7. The three parts of a step (who serves, held batteries, who helps first) must be the functions `mc` uses, called per part, no copy. Joint outages, failed starts, full/empty starts apply to branches too, or the result names what doesn't.
8. "What does this state serve?" = one function with clear input (branches out, units out, hour, stored energy). Issue 02 of `.scratch/reliability-network` will later judge the same states with AC load flow and must be able to replace it. One sampler for both.
9. The sentence also says: no load flow, so overload by reactive power isn't counted.
10. Above 24 h: upper end of #3497, result says "not decided" where that end misses the goal, never "missed".
Small sites: A and B right by hand (43.8; 0.219; 87.4; 43.8 h/yr). Add: point 4's pair; lossy one-way link with a battery on each side; a branch and the only engine behind it with one common cause.
BEFORE the run on the templates: send GK the count of flow problems and the time for one.

## The plan as sent

E4-23, plan of step 1 (network simulation, sites without loads that must stay on). No code yet.

**What it does.** Each link, line and transformer inside the site with outage data is drawn as a unit is (rate, repair time, step length, run-up). Each branch, with data or without, carries at most its size in that period and hour. New module `site_network.py`; `mc` and `mc_zonal` ask it once per step.

**Per step, for each set of branches that are out:**
1. The buses fall into parts. A part is one busbar only if the branches left in it have room for every unit state. Proof: for each connected group S of its buses, the ways into S carry at least min(highest load in S, highest supply outside S), batteries' discharge and charge included. Buses joined by a branch with room for everything are merged first, so few groups remain (limit 12 as in E4-29).
2. All of the site is one busbar: today's code runs, untouched.
3. Several busbars: today's dispatch runs per part, with that part's load, units, import and batteries. Energy stays with each battery. The rules on held batteries and on who helps first (#3485) hold inside each part; a battery that is cut off helps nobody else.
4. No proof: a flow problem per draw. First the units serve the most load, then batteries discharge, then what is left charges them. Lossless ways without a ring: maximum flow. Losses or a ring of lines: a linear problem with reactances. Without batteries in that part the answer is kept per (branches out, units out, hour).

**Elsewhere.** `rare_outages` and `joint_outages` take each branch as an item, with "what is short without it" from the same function. Project groups and windows may name branches. A branch with a rate and no repair time stops the run by name, as #3473. Once a branch is drawn, #3497's upper end leaves it out. Sites with must-stay-on loads keep pockets and #3497 until step 2. No branch data and room enough in every branch: bit for bit.

**Changed figures without any outage:** a branch that is too small with everything in service now shows a shortfall. That is "also branch size"; the result names the branch.

**Time.** Measured on a first look, then before the run: number of flow problems × time for one. Above 24 h: #3497's upper end, and the result says so. My estimate for 2,000 draws of a year, branches out 0.5 % of the time: about 90,000 problems of 3 ms, 5 minutes. Too small with everything in service and batteries on both sides is the bad case: hours.

**The result says:** switching counts as immediate, voltage isn't checked.

**Small sites, each against full enumeration** (every state fed to the per-step function gives the exact figure; the drawn one must lie within 4 standard errors):
- A. One transformer, q 0.005, load behind it: 43.8 h/yr.
- B. Two links for 2 MW, q 0.005 each: two of 2 MW 0.219 h; two of 1 MW 87.4 h; two of 2 MW, one switched off 43.8 h.
- C. Chain unit, line, load, line, load: the union of outages, not the sum.
- D. Ring of three lines with unequal reactances, one version with room after one outage and one without.
- E. A unit on each side of a branch: every combination of the three, the load on one side, then on both.
- F. Branch too small with all in service, two units before it, one behind.
- G. Battery behind the branch, and one before it: 8 steps, all paths of a two-state chain with q and repair time; branch out longer than the energy lasts.
- H. One-way link that loses 10 %, and the same link back.
- I. Import link with a grid unit behind it, then a branch to the load; the branch in one project group with a site unit.
- J. Two periods, the second branch built in the second.
- K. Steps of 3 h and of 15 minutes; a week that stands for the year (run-up).
- L. A maintenance window on a branch.
- M. The nine templates and five presets: before and after. None of the eight templates with a load has such a branch data, so I expect them bit for bit unless a branch is too small.

**Three questions:**
1. Losses inside a part: today the busbar has none. I propose that a lossy branch is never merged and goes to the linear problem. That is exact but slower. Is it right to include it in step 1 (it covers E4-34)?
2. In a flow problem several loads can be short in different ways with the same MW. For hours it doesn't matter; for batteries it can. I propose "most load now, then most energy left".
3. May steps 1 and 3 (screening) land apart, with the screening's sentence saying which branches it leaves out until then?
