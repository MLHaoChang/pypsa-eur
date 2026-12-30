* Change(pypsa-gui): The value that equipment still has at the end of the study now uses the real rate that sizing uses, in the prices of the last study year. The NPV without this value always stands beside the NPV: in Results, on the hub cards, in the report, in Excel and in the assistant. The cost of electricity (LCOE) and of storage (LCOS) credit the same value, so they fall a little. Run a stored investment case again to get both figures.

* Fix(pypsa-gui): An investment case without a stated inflation no longer reads it as 0 for this value; it says that the inflation is missing.
