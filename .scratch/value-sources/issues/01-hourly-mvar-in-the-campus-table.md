# 01 The campus table holds no Mvar per hour

Status: needs-triage

The campus file holds one power factor per load. A load whose stated reactive demand does not follow its MW (9.9 Mvar at 14 MW and still 9.9 Mvar at 7 MW) is therefore studied with too few Mvar at part load. PR 2 covers this with a check: the lower case takes the lowest power factor of the load's hours above 10 % of its peak, and the draft names the Mvar left out. The study itself still uses the value at the peak.

**Wanted.** A `q_mvar` per load and hour in `campus_hourly.csv`, used by every load flow of the study. The lower case then no longer varies such a load.

**Test.** A constant 9.9 Mvar with a load that drops from 14 to 7 MW: the exchange at the connection equals a direct load flow with 9.9 Mvar in both hours.

Asked for by GK GridSpine (12), 22 December 2026.
