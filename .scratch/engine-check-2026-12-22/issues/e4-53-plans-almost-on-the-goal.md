# E4-53: a plan almost on its goal stays undecided at 256,000 draws

Status: needs-triage
Rank: C

`enough_draws.MAX_LOOP_DRAWS` ends the drawing at 256,000 draws. A plan within about 5 % of its goal can still be
undecided there. Seen on 25 December 2026:

- The hydrogen hub template with a goal of 2 h/yr: 1.96 ± 0.06 h/yr (by hand 1.91). It needs 1 to 4 million draws, at
  about 15 s for each 256,000.
- The staged concentrator template with its goal of 3 h/yr: 3.01 in 2030 and 2.97 to 3.00 in 2035. More draws hardly
  help there, as the plan sits on the goal. The plan as a whole misses in 2027.

To decide: a higher limit where the run time allows it (the owner accepts up to 24 h), with the expected time shown and
Stop. More looks need a wider range for each, so the factor 2.81 has to be worked out again.
