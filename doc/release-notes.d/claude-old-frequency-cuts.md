* Fix(pypsa-gui): Applied frequency cuts now record the site they were found for: its inputs, time steps, island
  data, campus file and the engine's rules. If any of these changes, the cuts stay in force, and every result, export
  and comparison that rests on them says so: the design may be larger than needed. A new search first solves and checks
  the site without the old cuts, after asking. For cuts from before this change it says that this is not known. Cuts
  found on other time steps are no longer applied, because each cut names its hour by position, and the result says how many
  were left out.
  A solve on fixed sizes keeps the cuts too: its result says so of the hours, not of the design.
