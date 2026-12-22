* Fix(pypsa-gui): Sizing now counts the wear of battery cells. The finance step always replaced cells when their use had worn them out, but sizing assumed they last their stated life, 25 years in the examples. Sizing now charges the earlier replacement by use, with the same wear curve, so batteries become smaller where they are cycled hard. New hybrid plant and hydrogen hub projects get no battery; the concentrator's becomes smaller. The charge is not a payment and never enters the bill or the investment case.

* Feat(pypsa-gui): Under a battery's size, Results say how long its cells last with the solved use and what sizing counted for it. They also say when the battery may be too small because of shallow cycles, when its own running cost may count wear twice, and when its wear could not be counted because the cells have no cost and life of their own.

* Change(pypsa-gui): Saved projects keep their results until you solve again. The first solve that counts wear shows the battery's size before. If you made a project from the hybrid plant example earlier, its battery still has a running cost of 2 EUR/MWh for wear: set it to 0, or wear is counted twice.

* Fix(pypsa-gui): Only batteries wear by the battery curve. The investment case applied it to tanks and other storage on an electric bus too, so a stored investment case with such storage is marked out of date.
