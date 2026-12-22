# 01 - The range counts an outage the runs hardly hold

Status: ready-for-human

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
   step). One more simulation, with an outage of the unit in every run, gives the sharp line: P x the upper end of
   its hours, after the other rare units' own lines went on that upper end. Largest line first, until the result is
   a pass or every line is sharp.
4. Upper end within the goal: pass. Otherwise not decided, naming the outages that hold it back and the runs needed.
   A fail and the expected value never change.
5. The same in `certification_verdict` and `lole_verdict`, there also on the arm "one more run as heavy as the
   heaviest". A loop's plan whose expected hours miss the goal is not simulated again.
6. A must-stay-on bus's drawn feeders keep their closed form, now under ten expected joint outages and not only at none.

The expected value is unbiased either way. What a unit's rare outages do to it is noise, which issue 34
(`.scratch/integrated-design/issues/`) removes.

## Cost

One more simulation per rare unit. 32 units, one store, 500 runs, 1,344 steps: 0.38 s, and 0.83 s for two more.
