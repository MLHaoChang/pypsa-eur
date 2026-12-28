* Fix(pypsa-gui): In a project with a link or a store that has sizes per period, a run keeps the result of its reliability loop again. Since links and stores built in stages count from their own build year, a run read every such loop as run before an app update and left its result out.

* Fix(pypsa-gui): A run no longer uses the result of its reliability loop when the island settings, or another settings file that the loop read, were saved while the loop ran. The run now stops and says that the inputs changed.
