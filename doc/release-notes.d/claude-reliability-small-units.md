* Fix(pypsa-gui): The generator outage screening split a unit whose size is not a whole number of MW between two points of a 1 MW table, so capacity that exactly covered the load could read as short (six units of 2.5 MW, five needed: 1,013 h a year instead of 287 h). It now adds up the real sizes. Fleets of whole-MW units keep their results.

* Feat(pypsa-gui): When a fleet has too many different sizes for an exact table (more than about 18), the screening says that it rounded them, shows the higher expected shortfall and names the range the true value lies in.

* Feat(pypsa-gui): The generator outage rows of an energy hub study from before this correction are marked out of date, unless its network shows that they cannot have changed.
