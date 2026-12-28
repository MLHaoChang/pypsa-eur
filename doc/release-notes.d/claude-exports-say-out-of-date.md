* Fix(pypsa-gui): More files say when they are out of date: the equipment schedule (a first sheet), the PSS/E, PowerFactory and planning-to-dynamics packages (`OUT_OF_DATE.txt` inside), the control-settings sheet (also when it cannot be checked), and charts saved as SVG or PNG (a line under the chart and in the file name).

* Fix(pypsa-gui): After a run that ended without a plan, the cost comparison no longer gives the earlier run's cost. It is withheld as out of date, like the other cost figures.
