* Fix(pypsa-gui): In a staged project each investment period is now planned on its own. A plant whose typed years touch no period no longer runs, and the overview names it. Storage no longer carries energy from one period into the next. Ramp limits, start-ups and minimum up and down times no longer reach back to the last hour of the period before.

* Fix(pypsa-gui): A unit with a minimum up time is no longer forced to run in the first hours of a plan. Before, the app assumed that it had been started one hour earlier.
