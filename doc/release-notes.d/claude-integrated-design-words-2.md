* Fix(pypsa-gui): The page of the integrated design no longer says "It cannot be checked whether this result still fits the project" when another part of the page reads the project at the same moment. "Use this design" was missing until the page was opened again.

* Fix(pypsa-gui): The integrated design writes large energy amounts as plain numbers (12,300 MWh, not 1.23e+04) and names units, open grid connections and the settings for running without the grid in plain words. A design calculated before this update reads as out of date: run it again.
