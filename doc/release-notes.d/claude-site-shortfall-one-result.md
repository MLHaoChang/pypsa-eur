* **PyPSA Studio: a reliability goal reads "met" only when everything that can fail is counted.** The Monte Carlo run on the Reliability tab and both sizing loops now count the same outages as the energy hub study: the grid's own units, and the feeders of loads that must stay on. Before, they could call a goal met that the plan misses. On the data centre template, with a goal of 1 h/yr, they said "met"; the site transformer alone is out for 43.8 h/yr. The COPT screening adds the feeders too.

  - If a load can't be fully supplied without a line, transformer or link whose outages are counted nowhere yet, nothing says "met", and the verdict names it. A second cable that is too small or switched off is no replacement. A feed without outage data is named beside the verdict.
  - A sizing loop doesn't start when feeders alone keep the goal out of reach. It says which ones. When it finds no plan but could build supply that it doesn't count, it reads "not decided".
  - On a project with common-cause groups, both loops read "not decided", because they don't count the groups yet. The Monte Carlo run does.
  - The cost, reliability and CO₂ front names the feeders that its shortfalls leave out.
  - **Run the Monte Carlo run and the loops again:** their figures can be higher than before. A "met" that an assistant run stored earlier no longer counts if such outages were left out.
  - Capacity credits don't count these outages yet, and a line above their table says so.
