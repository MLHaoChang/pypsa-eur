* Fix(gridspine): The island's minimum fault current and its phase relays are now calculated with every source together. Before, the relay check added each genset's current as if it were the only source, and counted a converter's whole current at the fault, although part of it flows back into the gensets. A relay could read "sees the fault" when it does not: with two 12.5 MVA gensets, a 40 MVA battery and a 5 km cable it now sees 3.61 kA instead of 4.28 kA, and 3.75 kA are needed. With one genset and no converter nothing changes.

* Fix(gridspine): A current that flows through an island relay away from the fault no longer counts as seeing the fault, and the row says when the direction cannot be judged (a branch in a loop). A time-delayed relay whose genset has no island data reads "not calculated" instead of ending the study.

* Fix(pypsa-gui): A campus study whose island fault currents were calculated the old way is marked as out of date, so it is run again.
