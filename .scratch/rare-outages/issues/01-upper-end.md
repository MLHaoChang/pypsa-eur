# 01 - The range counts an outage the runs hardly hold

Status: ready-for-agent; partly done (#3136), checked 2026-12-30; left: A reliability run can still report no shortfall when it takes two rare outages happening together.

## What was wrong

One run of the reliability simulation holds the modelled week or weeks. A grid connection that fails once in 27.6
years and is out for 509 h then shows up in 0.279 % of the runs: 5.6 of 2,000, 1.4 of 500. A study that drew none
reported a range that ends far under the true value, and could call a goal met.

## The rule (`services/adequacy/rare_outages.py`)

1. For every unit, common-cause event, grid-side unit and common-mode event the runs draw: P, the exact chance that
   one run holds an outage of it, per period, with the real step lengths.
2. Runs x P under 10: the outage is drawn too rarely. Its line goes on the upper end of the range: q x the hours
   without a store on either side, P x the hours with one. Several lines add up, capped at the period.
3. That line is a bound no store lowers, so it can be far too high (258 h/yr on the generic site, 0.55 after this
   step). Until the result is a pass, the study simulates again. With several rare units: once with an outage of all
   of them in every run, which bounds each line whichever others are out too (only with no store, one, or stores of
   the same power, energy and efficiency: otherwise one more outage can shorten a later shortfall). Then each alone, largest line first,
   with the lines of those still to come on that run's upper end, so a joint outage counts once and is never lost.
   Line = P x the upper end of those hours.
4. Upper end within the goal: pass. Otherwise not decided, naming the outages that hold it back and the runs needed.
   A fail and the expected value never change.
5. The same in `certification_verdict` and `lole_verdict`, there also on the arm "one more run as heavy as the
   heaviest". A loop's plan whose expected hours miss the goal is not simulated again; the reliability check, whose
   range the user reads, is.
6. A must-stay-on bus's drawn feeders keep their closed form, now under ten expected joint outages (the exact
   chance that all are out in one step with load) and not only at none.

The expected value is unbiased either way. What a unit's rare outages do to it is noise, which issue 34
(`.scratch/integrated-design/issues/`) removes.

## Cost

At most one more simulation per rare unit, plus one when there are several. 32 units, one store, 500 runs, 1,344 steps: 0.38 s, and 0.83 s for two more.

## What still gives a false "pass"

P is the chance of an outage at any hour, per unit. In two cases the study still says "pass" where it must not, as
it did before:

- **A. An outage drawn often enough over the year that matters only in part of it.** 8,760 h, 500 runs, goal
  0.1 h: a sure 60 MW beside a 60 MW feeder (q 0.0012, 500 h repair), load 50 MW, and 100 MW in 400 h. 11 expected
  outages. True value 0.48 h. Seed 2 of 0 to 7 gives [0, 0] and "pass".
- **B. Two units, each drawn often enough, that matter only together.** Two of 100 MW (q 0.0057, 500 h), load
  100 MW, 500 runs, goal 0.1 h. 50 expected outages each. True value 0.285 h. Seeds 3, 4, 5 and 7 of 0 to 7 give
  [0, 0] and "pass".

E4-04 (the capacity table) closes both: it counts the hours short without batteries on 100,000 draws of their own,
which sees them whatever unit causes them.
