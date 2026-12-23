* Fix(pypsa-gui): A campus's capacitor banks and reactors are now also tried with the inverters backed off. Before, a coarse step that fits only with less inverter reactive power was passed over, so a compliant campus could read "fail" at the grid connection, or more banks were priced than it needs.

* Fix(pypsa-gui): In the campus asset choice, one need without a product in the library no longer stops the others. The other needs are still met, and every check that fails at the end is listed. Nothing is bought for a check it does not help.

* Feat(pypsa-gui): The campus's joint optimisation also runs when the library has nothing for a need. That need keeps what the site has and is named, the rest is optimised together, and the design is marked as not complete. A search that stops early shows its design only when it was checked at every hour and is not dearer than the least-cost choice, marked "stopped early, not proven cheapest".

* Fix(gridspine): A campus study with a capacitor bank or reactor from before this change reads "out of date" and needs a new run, because its steps were chosen by the old rule.
