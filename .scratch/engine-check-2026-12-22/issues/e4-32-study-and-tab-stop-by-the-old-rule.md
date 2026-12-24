# E4-32: the hub study and the Reliability tab don't draw until a goal is decided

Status: ready-for-agent
Rank: A

The hub study's certificate and the Monte Carlo run on the Reliability tab stop once the mean is steady to 5 %, or at
2,000 draws, and hold that result against the goal. A plan close to the goal then depends on chance, as the sizing
loops' did before E4-27.

Use the loops' rule in both: `services/adequacy/enough_draws.py` (`PlanDraws`, passed to `mc.mc_adequacy` as `until`).
Neither has a goal in every case. Without one, today's rule stays. Before starting, check:

- `MAX_DRAWS` = 2,000 is written out in `eh_review.py`, `models/energy_hub.py`,
  `harness/catalogue_tools/adequacy_studies.py` and `campaign.py`.
- The capacity credit replays the tab's draws one by one (`elcc.baseline_key`), so it needs their number.
- The study keeps its own random numbers (`enough_draws.LOOP_STREAM` is for the loops only).
