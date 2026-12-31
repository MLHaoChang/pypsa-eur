# 07: The finance step wears tanks and stockpiles by the battery curve

Status: done (#3213); merged 2026-12-25, checked against master 2026-12-30

Found while measuring issue 05. On master since DC45-DEGR-ON-1, whose decision names batteries only.

`finance_case.can_degrade` takes every StorageUnit and Store with a solved level. A Store with a price has one part, and `degradation.apply` lets it wear by `GENERIC_LFP`. In the staged ammonia example the hydrogen tank (`h2_storage`, carrier H2) gets a life of 12 years instead of its stated 30. An ore stockpile is open to the same.

- Money in the examples: none. Without it the ammonia and concentrator NPVs are equal to the cent, because the earlier purchase falls after the study ends. A longer study, or a tank bought early, would pay for a second tank.
- Fix: leave out a Store whose carrier is not a battery (`bess_roles.is_battery`). A StorageUnit without a carrier must keep wearing: `tests/test_bess_degradation.py` holds that rule, so the filter is for Stores or for a carrier that says something else.
- The key of a stored case changes only where a tank had one (`degradation_digest`).

For GK finance.

Status update, 22 December: fixed with issue 05 by the shared rule `bess_roles.cells_wear`. The hydrogen tank itself was never worn in the ammonia investment case (it is not on an electric bus); storage other than batteries on an electric bus was exposed.
