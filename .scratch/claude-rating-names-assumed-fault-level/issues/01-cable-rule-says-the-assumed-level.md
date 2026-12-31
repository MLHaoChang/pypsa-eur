# The cable short-circuit rule says when it rests on an assumed fault level

Status: ready-for-agent

Finding E6-24, the part left open by #3392.

## What is missing

A cable is chosen for the short circuit at the highest grid fault level (the cable rule of #3239). Where that level is assumed, not stated, the chosen cable stands on the same assumption as a switchgear rating. #3392 says so for switchgear and switches. A cable row says nothing yet.

## Done when

- A cable that is chosen or passes at an assumed highest grid fault level says so, in the equipment schedule and in the purchase table, in the words #3392 uses for switchgear.
- It names up to which level the cable still stands, or that the calculation did not settle. A cable without a settled figure never reads as one that stands at any level (`fault_level_assumed.UNSETTLED_COLUMN`).
- The count for grid readiness includes such a cable.
- A stated level leaves the cable rows as they are.

## Where

- `gridspine/static/fault_level_assumed.py` (the rule and its sentences)
- `gridspine/static/campus_invest.py` (`_cable_ith`, the cable need)
- `pypsa-gui/backend/services/equipment_schedule.py`

## Comments
