* Fix(pypsa-gui): A plan with a quadratic cost is solved again where HiGHS 1.16.1 ended it with "Solve error" or did not
  finish. The tiny extra term that HiGHS adds to such a plan by default is now far smaller. A value set for that solver
  option stays, plans without a quadratic cost are solved as before, and stored results stay up to date.
