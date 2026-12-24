* Feat(gridspine): The load flow, the transformer sizing, the reactive power, the tap search and the compliance check of a campus know its switches: buses that a closed switch joins count as one, and an hour in which a load has no way to the grid fails by name and is never read as a pass. The current of a switch is not calculated yet, and its check says so. The studies and the save still refuse a campus file with switches.

* Fix(gridspine): A bus voltage that is no number fails the voltage check and no longer hides a worse bus behind it.
