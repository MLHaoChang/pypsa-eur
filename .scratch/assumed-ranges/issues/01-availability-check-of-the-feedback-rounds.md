# The availability check of the feedback rounds fails a plan that only the bad case fails

Status: ready-for-agent

The feedback rounds (`services/study_chain/feedback_template.py`, `Template.ram`) judge the availability target at the
bad end of the assumed failure data alone. A plan that reaches the target in the good case and misses it in the bad case
ends as "ram fails". The reliability check and the planning loops call that "not decided" (ASSUMED-RANGE-1).

The driver can't be started in the app yet. Before it can:

- Work the availability out at the good end too where the bad end misses the target.
- Reached at both ends: ok. Missed at both: "ram fails". Reached only in the good case: "not decided", with both figures
  and the machines whose data decide it (`services/adequacy/assumed_ranges.py`).
- The firm floor for the next round stays at the bad end.

Test: the data centre with a target of 99 %. Its site transformer, without a spare, is out 0.0283 x 3,311 h = 93.7 h a
year in the bad case (98.93 % at best) and 1/65 x 1,178.5 h = 18.1 h in the good case.
