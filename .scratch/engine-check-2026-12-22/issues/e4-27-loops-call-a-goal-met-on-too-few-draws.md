# E4-27: a sizing loop calls a goal met on 500 draws, whether or not they decide it

Status: ready-for-agent (this PR)
Rank: A. Reviewer's ruling: GK A2 (14), 23 December 2026.

## What was wrong

Both sizing loops drew outages 500 times for each plan and held the result against the goal. For a plan close to the
goal, or one whose hours come from a rare outage, 500 draws are chance. On the shipped hydrogen hub, "met" at a goal of
2 h/yr rested on two sampled events (1.46 h/yr). It is 2.27 h/yr (1.97 to 2.56). With the sizes of the real rate (#3116) it is
1.66 h/yr, and the staged hub misses: 38.7 h, above 36.3, against 36, where
500 draws gave 32.0 h.

## What it does now

- It looks at a plan after 500, 1,000, 2,000, … 256,000 draws and stops at the first look that decides.
- "Reached" needs all of these: mean + 2.81 SE·√(goal/mean) at or below the goal, mean + one more draw as heavy as the
  heaviest at or below it, and at least 30 expected outages, in every period, of each unit, each shared failure and each set of parallel
  feeders of a load that must stay on.
- "Missed" needs mean − 2.81 SE above the goal.
- An outage too rare for 30 within 256,000 draws goes on the upper end instead (#3136).
- Undecided at 256,000 draws is "Not decided", with the range, the draws made and the draws it would take.
- 2.81 instead of 1.96 because ten looks at the same plan would otherwise be wrong more often than 5 %.

## The range shown

A loop shows the range that decides, not the usual 95 % one: from mean − 2.81 SE to the value held against the goal.
Drawing stops when an estimate looks good, so the 95 % range missed the true hours in up to 12 % of GK's plans, mostly
above; the deciding range missed in 0.2 %. A plan that misses has no upper end: it is settled early, before a rare, long
outage is drawn often enough, and such an outage could add hours. It is `lole_ci` of each iterate and `range_h` of the record. A loop from
before this change keeps its 95 % range and its name.

## Numbers of chance

A loop draws from its own sequence, `SeedSequence(seed, spawn_key=(2**32 - 2**21,))`. A study or Monte Carlo run with
the same seed uses keys 0, 1, 2, …, so the run that confirms a plan never repeats the draws that picked it. All plans
of one loop share their draws.

## Limits

- Two failures that matter only together, such as two transformers of the hub of which one is enough, are each drawn
  often enough, but the pair isn't counted. That is E4-04.
- A plan undecided slightly above the goal, with every solve spent, ends as "budget used up", not as "not decided":
  another solve may still reach the goal.
- The panel's figures stand still while an outage too rare to draw is simulated on its own (2,000 draws each).
- The hub study and the Reliability tab still stop by their old rule. That is E4-32.
- The line for feeders too rare to draw covers the hours in which their bus has load. It leaves out the hours in which
  the hub loses what a plant at that bus sends it. `critical_feeders` has the same gap; E4-37 fixes both in one place.
- The largest site measured (8,760 hours, 60 units, 100 batteries) takes about 8 h for one plan at the limit. A loop
  prices up to 8 plans, so the worst case for a loop is above 24 h; the panel shows the expected and the longest time
  of the plan in work, and Abort works while outages are drawn.
