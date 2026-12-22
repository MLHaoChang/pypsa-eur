* Fix(pypsa-gui): Changing the island settings, the applied frequency cuts or the campus frequency marks the optimisation out of date when it was solved with the island limits on. Such a solve from before this version reads out of date once, because it did not record these inputs.

* Fix(pypsa-gui): Exported files say when they are out of date: the investment case workbook on its About sheet, and a network exported as NetCDF, Excel or CSV in its meta data.
