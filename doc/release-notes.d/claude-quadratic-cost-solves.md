* Fix(pypsa-gui): A plan with a quadratic cost is solved again where HiGHS 1.16.1 ended it with "Solve error" or did not
  finish. HiGHS first solves such a plan without the tiny extra term that it adds by default, and with it if that ends
  with an error. A value set for that solver option stays, plans without a quadratic cost are solved as before, and
  stored results stay up to date.
