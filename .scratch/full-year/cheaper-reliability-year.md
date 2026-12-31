# Ways to make the reliability year cheap without changing the answer

For the successor of task 85. No code here: each way names what it does, why the answer should stay, and what must be proven before it lands. Measured background: `README.md` beside this file.

Where the time goes: the search simulates each candidate set on outage draws. A batch is sized in cells, draws times modelled hours (`reliability.py:48`, 20,000 draws of a week). A year has 52 times the hours, so the same 20,000 draws a look cost about 52 times the cells. The confirmation draws 320,000.

## 1. Price only the hours around an outage

Draw the outages for the whole year as today, but simulate only the hours in which at least one unit is out, plus the hours after them until every store is back at the level it has without outages. In all other hours the set is in its no-outage state, which was solved once for the baseline and leaves nobody short.

- Why the answer stays: an hour with every unit in service and every store at its undisturbed level has the same shortfall as the baseline hour, which is zero or known. Summing only the disturbed hours gives the same total.
- Expected gain: with forced outage rates of a few per cent and repairs of hours to days, most hours of most draws are undisturbed.
- To prove:
  1. Equality, not closeness: on the same seed, hours short and energy short per draw are identical to today's full simulation, for every template and at least one set with batteries and one with a store that takes days to refill.
  2. The end of a disturbed stretch is found from the store levels, not from a fixed number of hours; a test with a store that needs longer than the longest repair.
  3. The baseline hour really is short of nothing, or its shortfall is added unchanged; a test with a site that is short without any outage.
  4. The ranges (the gamma interval) are computed from the same per-draw sums as today.

## 2. Stop early on sets that clearly fail or clearly pass

After each batch of a look, compute the range the look would report. If the whole range already lies on one side of the goal by more than what the remaining draws could move, stop drawing for this set in this look.

- Why the answer stays: only if the stopping rule is a valid sequential test. Looking at the range after every batch and stopping at the first clear one is not: it raises the chance of a wrong call above the stated 0.5 % a look.
- To prove:
  1. A stopping bound that keeps the stated chance of error at each look (`AT_A_LOOK`) and at the confirmation (`AT_THE_END`) over all batches together, for example by spending the error over the batches; with its source.
  2. A deterministic bound where one exists: the draws still to come can add at most "every hour short" and at least nothing, so a set whose sum so far already breaks the limit with all remaining draws at zero fails for certain. That part needs no statistics and can land first.
  3. The decided state of every set of every template is the same as without early stop on the same seeds; where it differs, the difference is within the stated error and is listed.
  4. Sets stay comparable: two sets still share the draws they both used (the common-draws property in the module's first lines).

## 3. Order the search so that few sets need the year at all

If more units never make the site shorter, a set that passes still passes with one more unit. Simulate from the cheapest sets upward and, when the goal is the cheapest passing set, skip every set that contains a confirmed passing set: it costs more and can't be chosen.

- Why the answer stays: the chosen set is the cheapest that passes; a dearer superset of a passing set is never chosen. The curves shown beside the answer would lose those points.
- To prove:
  1. That more units never raise the shortfall in this model (a held battery, a unit that needs room on the grid import, and a limit such as the fault level are the cases to check; where one can, the skip is off).
  2. That every figure the result page shows for a skipped set is either not shown or marked "not simulated", and the count "n of m sets simulated" says so.
  3. The same chosen set on every template as the full search.

## Not without changing the answer

- Fewer draws on the year, or typical weeks with weights: both change the range, and typical weeks lose long outages that span them. They are previews in the sense of FULL-YEAR-1 and would have to be marked.
- A longer budget alone: measured on the data centre, see the README.
