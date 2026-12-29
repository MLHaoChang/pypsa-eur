* Fix(pypsa-gui): Changing the island settings, the applied frequency cuts or the campus frequency marks the optimisation out of date when it was solved with the island limits on. For such a solve from before this version the app can't tell, because it did not record these inputs: it says so and asks to run again.

* Fix(pypsa-gui): Exported files say when they are out of date: the investment case workbook on its About sheet, and a network exported as NetCDF, Excel or CSV in its meta data.
