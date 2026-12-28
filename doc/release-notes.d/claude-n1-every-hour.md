* Feat(pypsa-gui, gridspine): The N-1 screen and the purchases of a campus study are now checked at every hour of the solved network, not only at the selected critical hours. The N-1 table has one row per period and outage with the failing hours, the worst hour of each kind of failure and how many hours were judged. A study with fewer hours judged than the project has reads "incomplete", never "pass". Purchases are "passes with measures" only when the plant finally bought holds at every hour.

* Feat(pypsa-gui, gridspine): The joint optimisation optimises over a small set of hours, checks its choice at every hour, lets the worst failing hours join and chooses again. It says how many hours are in the set, and that the cost is optimal for those hours only. It stops after 5 rounds or one hour and then keeps the least-cost choice, itself checked at every hour.

* Fix(pypsa-gui): N-1 results, purchases and joint optimisations from before this change read as out of date; run the study again. Stopping a study while it buys now leaves the earlier result as it was.

* Fix(gridspine, pypsa-gui): Where buying more compensation does not change a voltage, the reason now says that the study switches compensation on for the reactive power at the connection point only.
